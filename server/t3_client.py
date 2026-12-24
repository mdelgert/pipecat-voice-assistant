"""Talk to a thread on the T3 Code server running on this computer.

Uses T3's native WebSocket RPC (orchestration protocol 2), the only local route
found that streams a reply while it is being written; `/mcp` and `t3 thread`
return finished text. T3 releases text a paragraph at a time, so the thread is
asked to write one sentence per paragraph.

The bearer token is issued with `t3 auth session issue` with two scopes, is kept
in memory only. Never log it, or the ticket in the WebSocket URL.

The thread is in one of two tool modes. "chat" (the default) denies every tool;
"developer" removes the rules, and is possible only if the server was started
with T3_ALLOW_TOOLS=1. A new or removed rule set counts only once the provider
session has been detached, so a mode is reported only after that. T3 resumes the
same conversation in a new session on the next turn.

uvicorn can be killed before any exit hook runs, so the ids (not the tokens) of
issued sessions are written to logs/t3-sessions; stop.sh and the next start
revoke them.
"""

import asyncio
import json
import os
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import websockets
from loguru import logger

from selection import label, live, opened_at, parent_of_subagent, reconcile, t3_windows

STATE_DIR = Path(
    os.getenv("T3_STATE_DIR")
    or Path(os.getenv("XDG_STATE_HOME") or Path.home() / ".local/state") / "pipecat-voice-assistant"
)
THREAD_FILE = STATE_DIR / "t3-thread.json"  # the dedicated voice thread
ATTACH_FILE = STATE_DIR / "t3-attachment.json"  # present while another thread is pinned
# One per checkout, like logs/bot.pid, so instances don't revoke each other's.
SESSIONS_FILE = Path(__file__).resolve().parent.parent / "logs" / "t3-sessions"
# Holds the thread's folder while its rules may be lifted, so stop.sh can restore them.
DEVELOPER_FILE = SESSIONS_FILE.with_name("t3-developer")
# How long T3 and Hyprland must agree before "Follow T3" moves.
SETTLE = 0.75
UNSURE = "I'm not sure which conversation you're on, so I didn't send that."
# Turn items that are part of the conversation rather than tool use.
NOT_TOOLS = {"user_message", "assistant_message", "reasoning", "checkpoint", "compaction"}

TERMINAL = {"completed", "interrupted", "failed", "cancelled", "rolled_back"}

# Claude Code enforces deny rules even when its permission prompts are skipped,
# which T3 cannot be relied on to prevent. A voice thread needs no tools.
DENY_TOOLS = (
    "Agent Artifact ArtifactComments ArtifactData AskUserQuestion Bash CronCreate CronDelete "
    "CronList Edit EnterPlanMode EnterWorktree ExitPlanMode ExitWorktree Glob Grep LSP ListAgents "
    "ListMcpResourcesTool Monitor NotebookEdit PowerShell PublishPlugin PushNotification Read "
    "ReadMcpResourceDirTool ReadMcpResourceTool RemoteTrigger ReportFindings SavePlugin "
    "ScheduleWakeup SendMessage SendUserFile ShareOnboardingGuide Skill Task TaskOutput TaskStop "
    "ToolSearch WebFetch WebSearch Workflow Write mcp__*"
).split()

PRIMER = (
    "This thread is used by a voice assistant on my computer. My messages are transcribed from "
    "speech, so expect small transcription mistakes, and your replies are read aloud by a speech "
    "synthesizer while you write them. For the whole conversation: use plain spoken sentences "
    "with no markdown, lists, headings, code or emojis; keep answers to one to three short "
    "sentences unless I ask for more; and put a blank line after every sentence so that each "
    "sentence is its own paragraph. Reply to this message with just: Ready."
)


def deny_all(folder: Path) -> None:
    """Write the deny rules, and drop anything else in the folder that could run.

    A live session obeys an added rule at once. Whatever a developer session left
    in .claude (hooks, settings.local.json) or .mcp.json is removed. Raises if the
    rules could not be written.
    """
    if not folder.is_dir():
        raise T3Error("the voice thread's folder is missing")
    config = folder / ".claude"
    if config.is_symlink() or (config.exists() and not config.is_dir()):
        config.unlink()
    config.mkdir(exist_ok=True)
    rules = json.dumps({"permissions": {"deny": DENY_TOOLS}}, indent=1)
    temporary = config / "settings.json.new"
    temporary.unlink(missing_ok=True)
    temporary.write_text(rules)
    temporary.replace(config / "settings.json")
    # Only ever clear out a folder T3 made for a "No project" thread.
    if folder.parent.name == "scratch":
        for entry in config.iterdir():
            if entry.name == "settings.json":
                continue
            if entry.is_dir() and not entry.is_symlink():
                shutil.rmtree(entry)
            else:
                entry.unlink()
        (folder / ".mcp.json").unlink(missing_ok=True)
    if (config / "settings.json").read_text() != rules:
        raise T3Error("the tool rules did not stick")


class T3Error(Exception):
    """A problem talking to T3, with a message that is safe to log."""


def _new_id(kind: str) -> str:
    return f"{kind}:pipecat-voice:{uuid.uuid4()}"


def _splice(text: str, offset: int, chunk: str) -> str:
    """Apply a text delta. T3 counts offsets in UTF-16 units, as JavaScript does."""
    head = text.encode("utf-16-le")[: offset * 2].decode("utf-16-le", "ignore")
    return head + chunk


class T3Unsent(T3Error):
    """Nothing was sent; the message is fit to be spoken."""


class T3Client:
    """One connection, one attached thread, one reply at a time.

    The dedicated voice thread is the only one whose tool rules, session and
    mode are ever touched. A pinned thread is only sent messages: it runs with
    its own permissions.
    """

    scopes = ("orchestration:read", "orchestration:operate")

    def __init__(self):
        self.url = os.getenv("T3_URL", "http://127.0.0.1:3773").rstrip("/")
        if urlsplit(self.url).hostname not in ("127.0.0.1", "localhost", "::1"):
            raise SystemExit("T3_URL must be a loopback address")
        self.model = os.getenv("T3_MODEL", "claude-sonnet-5-6")
        # The server-side master switch for developer mode.
        self.developer_allowed = os.getenv("T3_ALLOW_TOOLS") == "1"
        self.mode = "unknown"  # until a switch has been confirmed
        self.listeners: set = set()  # called with (event name, data)
        self._version = 0  # bumped whenever T3 tells us something
        self._reported: dict[str, str] = {}
        self.thread_id: str | None = None  # the attached thread, once known
        self.pinned = self._saved(ATTACH_FILE)  # None: the dedicated thread
        self.follow = self._saved(ATTACH_FILE, "follow") is True
        # Why "Follow T3" can't say which conversation is meant; None when it can.
        self.uncertain: str | None = "looking" if self.follow else None
        self._candidate: tuple = (None, 0.0)  # what was last seen, and since when
        self.consented = False  # to sending speech to other threads, this mic session
        self._lockdowns = 0
        self.available = True
        self.generation = 0  # bumped when a reply must be left running
        self.title = ""  # "project / conversation", for the page's header
        self._token: str | None = None
        self._token_expires = 0.0
        self._ws = None
        self._reader: asyncio.Task | None = None
        self._requests: dict[str, asyncio.Queue] = {}
        self._count = 0
        self._subscription: str | None = None
        self._changed = asyncio.Event()
        self._synced = asyncio.Event()
        self._messages: dict[str, dict] = {}
        self._runs: dict[str, dict] = {}  # run id -> run
        self._pending_requests: set[str] = set()
        self._connecting = asyncio.Lock()
        self._reopening = asyncio.Lock()
        self._turn = asyncio.Lock()
        self._cancelling: set[asyncio.Task] = set()

    # ---------- authentication ----------

    def _cli(self, *args: str) -> str:
        t3 = shutil.which("t3")
        if not t3:
            raise T3Error("the t3 command is not on PATH")
        result = subprocess.run(
            [t3, "auth", "session", *args], capture_output=True, text=True, timeout=60
        )
        if result.returncode:
            raise T3Error(f"t3 auth session {args[0]} failed with exit code {result.returncode}")
        return result.stdout

    def _issue_token(self) -> None:
        out = self._cli(
            "issue",
            *(arg for scope in self.scopes for arg in ("--scope", scope)),
            "--ttl",
            "12h",
            "--label",
            "pipecat-voice",
            "--json",
        )
        try:
            session = json.loads(out[out.index("{") :])
            self._token = session["token"]
            SESSIONS_FILE.parent.mkdir(exist_ok=True)
            with SESSIONS_FILE.open("a") as file:
                file.write(session["sessionId"] + "\n")
        except (ValueError, KeyError):
            raise T3Error("could not read the session t3 issued") from None
        self._token_expires = time.monotonic() + 11 * 3600

    def emit(self, name: str, **data) -> None:
        """Tell listeners what is happening. Never pass what anyone said."""
        for listener in list(self.listeners):
            listener(name, data)

    def _set_mode(self, mode: str) -> None:
        self.mode = mode
        logger.info(f"T3 tool mode: {mode}")
        self.announce()

    def announce(self) -> None:
        """Tell listeners which thread is attached and what it may do."""
        self.emit(
            "mode",
            mode=self.mode,
            developerAllowed=self.developer_allowed,
            title=self.title,
            pinned=self.pinned,
            available=self.available,
            confirmed=self.consented or not (self.pinned or self.follow),
            follow=self.follow,
            uncertain=self.uncertain,
        )

    def clean_up(self) -> None:
        """After an earlier run that was stopped without stop.sh."""
        try:
            deny_all(Path(DEVELOPER_FILE.read_text()))
            DEVELOPER_FILE.unlink()
        except FileNotFoundError:
            pass
        except (OSError, T3Error) as error:
            logger.error(f"Could not restore the voice thread's tool rules: {error}")

    def revoke_old_sessions(self) -> None:
        """Revoke sessions left by an earlier run that was stopped without stop.sh."""
        try:
            sessions = SESSIONS_FILE.read_text().split()
        except OSError:
            return
        for session in sessions:
            try:
                self._cli("revoke", session)
            except (T3Error, OSError, subprocess.TimeoutExpired):
                logger.warning(f"Could not revoke T3 session {session}; it expires within 12 hours")
        SESSIONS_FILE.unlink()

    async def _ticket(self) -> str:
        for attempt in (1, 2):
            if not self._token or time.monotonic() > self._token_expires:
                await asyncio.to_thread(self._issue_token)
            async with httpx.AsyncClient(trust_env=False, timeout=10) as http:
                response = await http.post(
                    f"{self.url}/api/auth/websocket-ticket",
                    headers={
                        "authorization": f"Bearer {self._token}",
                        "x-t3-orchestration-protocol": "2",
                    },
                )
            if response.status_code == 401 and attempt == 1:
                self._token = None
                continue
            if response.status_code != 200:
                raise T3Error(f"T3 refused the connection (HTTP {response.status_code})")
            return response.json()["ticket"]

    # ---------- RPC ----------

    @property
    def connected(self) -> bool:
        return self._reader is not None and not self._reader.done()

    async def _open(self) -> None:
        if self.connected:
            return
        ticket = await self._ticket()
        url = f"{self.url.replace('http', 'ws', 1)}/ws?orchestrationProtocol=2&wsTicket={ticket}"
        try:
            self._ws = await websockets.connect(url, max_size=None, proxy=None, open_timeout=10)
        except Exception as error:
            # The exception text can contain the URL, and so the ticket.
            raise T3Error(f"T3 WebSocket failed: {type(error).__name__}") from None
        self._requests = {}
        self._synced.clear()
        self._reader = asyncio.create_task(self._read(self._ws))

    async def _read(self, ws) -> None:
        try:
            async for raw in ws:
                data = json.loads(raw)
                for message in data if isinstance(data, list) else [data]:
                    await self._receive(ws, message)
        except websockets.ConnectionClosed:
            pass
        except Exception as error:
            logger.error(f"T3 connection dropped: {type(error).__name__}")
        finally:
            for queue in self._requests.values():
                queue.put_nowait(("closed", None))
            self._changed.set()
            await ws.close()

    async def _receive(self, ws, message: dict) -> None:
        tag, request = message.get("_tag"), str(message.get("requestId"))
        if tag == "Chunk":
            await ws.send(json.dumps({"_tag": "Ack", "requestId": message["requestId"]}))
            queue = self._requests.get(request)
            for value in message["values"]:
                if queue:
                    queue.put_nowait(("value", value))
                elif request == self._subscription:
                    self._apply(value)
        elif tag == "Exit" and request in self._requests:
            self._requests[request].put_nowait(("exit", message["exit"]))
        elif tag == "Exit" and request == self._subscription:
            # The thread subscription ended; reconnect to get it back.
            await ws.close()
        elif tag == "Ping":
            await ws.send(json.dumps({"_tag": "Pong"}))

    async def _send_request(self, request: str, tag: str, payload: dict) -> None:
        frame = {"_tag": "Request", "id": request, "tag": tag, "payload": payload, "headers": []}
        try:
            await self._ws.send(json.dumps(frame))
        except websockets.ConnectionClosed:
            raise ConnectionError from None

    async def _call(self, tag: str, payload: dict, first_value: bool = False):
        """One RPC: its result, or for a stream its first value."""
        self._count += 1
        request = str(self._count)
        queue = self._requests[request] = asyncio.Queue()
        try:
            await self._send_request(request, tag, payload)
            kind, value = await asyncio.wait_for(queue.get(), 30)
            if kind == "closed":
                raise ConnectionError
            if kind == "value":
                if first_value:
                    await self._ws.send(json.dumps({"_tag": "Interrupt", "requestId": request}))
                return value
            if value.get("_tag") != "Success":
                raise T3Error(f"T3 rejected {tag}: {json.dumps(value)[:300]}")
            return value.get("value")
        finally:
            self._requests.pop(request, None)

    async def _dispatch(self, command: dict):
        return await self._call("orchestration.dispatchCommand", command)

    # ---------- thread state ----------

    def _report(self, key: str, status: str, name: str, **data) -> None:
        if self._reported.get(key) != status:
            self._reported[key] = status
            if len(self._reported) > 500:
                self._reported.pop(next(iter(self._reported)))
            self.emit(name, status=status, **data)

    def _apply(self, value: dict) -> None:
        kind = value.get("kind")
        self._version += 1
        if kind == "snapshot":
            projection = value["projection"]
            self._messages = {m["id"]: m for m in projection.get("messages", [])}
            self._runs = {r["id"]: r for r in projection.get("runs", [])}
        elif kind == "synchronized":
            self._synced.set()
        elif kind == "text-delta" and value.get("target") == "message":
            message = self._messages.get(value["id"])
            if message:
                message["text"] = _splice(message["text"], value["offset"], value["chunk"])
        elif kind == "event":
            event, payload = value["event"]["type"], value["event"].get("payload") or {}
            if event == "message.updated":
                self._messages[payload["id"]] = payload
            elif event.startswith("run.") and "userMessageId" in payload:
                self._runs[payload["id"]] = payload
                self._report(payload["id"], payload["status"], "t3 run")
            elif event == "turn-item.updated" and payload.get("type") not in NOT_TOOLS:
                # The type and status only: arguments and output can hold anything.
                self._report(
                    payload["id"], str(payload.get("status")), "t3 tool", type=payload["type"]
                )
            elif event.startswith("runtime-request."):
                if payload.get("status") == "pending":
                    self._pending_requests.add(payload["id"])
                else:
                    self._pending_requests.discard(payload.get("id"))
        self._changed.set()

    async def _subscribe(self) -> None:
        self._synced.clear()
        self._count += 1
        self._subscription = str(self._count)
        await self._send_request(
            self._subscription,
            "orchestration.subscribeThread",
            {
                "threadId": self.thread_id,
                "acceptTextDeltas": True,
                "acceptBoundedSnapshot": True,
                "requestCompletionMarker": True,
            },
        )
        await asyncio.wait_for(self._synced.wait(), 20)

    def _run_for(self, message_id: str) -> dict | None:
        return next((r for r in self._runs.values() if r.get("userMessageId") == message_id), None)

    async def _wait_change(self, timeout: float) -> None:
        self._changed.clear()
        try:
            await asyncio.wait_for(self._changed.wait(), timeout)
        except TimeoutError:
            pass

    # ---------- the attached thread ----------

    async def _shell(self) -> dict:
        value = await self._call("orchestration.subscribeShell", {}, first_value=True)
        return value.get("snapshot", value)

    @staticmethod
    def _find(shell: dict, thread_id: str | None) -> dict | None:
        return next((t for t in live(shell["threads"]) if t["id"] == thread_id), None)

    async def connect(self) -> None:
        """Connect and subscribe to the attached thread.

        The dedicated thread is created only when none has ever been saved. One
        that is archived, deleted or missing leaves `available` False.
        """
        async with self._connecting:
            if self.connected and self._synced.is_set():
                return
            try:
                await self._open()
                shell = await self._shell()
                target = self.pinned or self._saved(THREAD_FILE)
                thread = self._find(shell, target)
                if thread:
                    self.thread_id = target
                    self.title = label(thread, shell["projects"])
                    await self._subscribe()
                    self.available = True
                elif target:
                    self.thread_id, self.title, self.available = target, "", False
                else:
                    await self._create_thread(shell["projects"])
                    self.available = True
                self.announce()
            except (ConnectionError, TimeoutError, httpx.HTTPError) as error:
                await self._drop()
                raise T3Error(f"T3 is unreachable: {type(error).__name__}") from None
            except BaseException:
                await self._drop()
                raise

    async def _drop(self) -> None:
        self._synced.clear()
        if self._ws:
            await self._ws.close()

    @staticmethod
    def _saved(path: Path, key: str = "threadId"):
        try:
            return json.loads(path.read_text())[key]
        except (OSError, ValueError, KeyError):
            return None

    def _folder(self) -> Path:
        """The dedicated thread's folder: the only one rules are written to."""
        try:
            return Path(json.loads(THREAD_FILE.read_text())["folder"])
        except (OSError, ValueError, KeyError):
            raise T3Error("the voice thread's folder is unknown") from None

    async def check(self) -> None:
        """Notice that the attached thread was archived, deleted or renamed."""
        if not self.connected or not self.thread_id:
            return
        try:
            shell = await self._shell()
        except (ConnectionError, TimeoutError, T3Error):
            return
        thread = self._find(shell, self.thread_id)
        found = (bool(thread), label(thread, shell["projects"]) if thread else "")
        if found != (self.available, self.title):
            self.available, self.title = found
            if not thread:
                self._synced.clear()  # subscribe again if it comes back
            self.announce()

    async def threads(self) -> list[dict]:
        """Threads that can be pinned, last opened first."""
        await self.connect()
        shell = await self._shell()
        dedicated = self._saved(THREAD_FILE)
        found = [
            t
            for t in live(shell["threads"])
            if t["id"] != dedicated
            and (t.get("lineage") or {}).get("relationshipToParent") != "subagent"
        ]
        found.sort(key=lambda t: str(opened_at(t) or ""), reverse=True)
        return [{"id": t["id"], "label": label(t, shell["projects"])} for t in found[:50]]

    @property
    def target(self) -> tuple:
        """What speech heard now is meant for."""
        return (self.pinned, self.generation, self.uncertain is None)

    def revoke_consent(self) -> None:
        """Ask again before speech goes to a thread with its own permissions."""
        if self.consented:
            self.consented = False
            self.announce()

    def lock_down(self) -> None:
        """Deny the voice thread's tools at once, without stopping anything."""
        self._lockdowns += 1
        if self.mode == "developer" and THREAD_FILE.exists():
            deny_all(self._folder())
            self._set_mode("unknown")

    def release(self) -> None:
        """Stop following the reply in progress but leave its T3 turn running."""
        self.generation += 1

    async def _leave(self) -> None:
        """Unsubscribe, and take back Developer mode without stopping anything.

        Added rules bind a live session at once.
        """
        while self._cancelling:
            await asyncio.wait(self._cancelling)
        if self.mode != "chat" and THREAD_FILE.exists():
            deny_all(self._folder())
            self.mode = "unknown"
        if self.connected and self._subscription:
            await self._ws.send(
                json.dumps({"_tag": "Interrupt", "requestId": self._subscription})
            )
        self._subscription = None
        self._synced.clear()
        self._messages, self._runs, self._pending_requests = {}, {}, set()
        self.thread_id, self.title, self.available = None, "", True

    async def attach(self, thread_id: str | None, confirmed: bool = False) -> None:
        """Pin another thread, or with None return to the dedicated one."""
        if thread_id == self._saved(THREAD_FILE):
            thread_id = None
        if thread_id and not (confirmed or self.consented):
            raise T3Error("confirm before attaching to a thread with its own permissions")
        self.release()
        async with self._turn:
            if thread_id:
                await self.connect()
                if thread_id not in {t["id"] for t in await self.threads()}:
                    raise T3Error("that conversation is unavailable")
                self.consented = True
            self.follow, self.uncertain = False, None
            self._save_attachment(thread_id and {"threadId": thread_id})
            await self._go_to(thread_id)

    @staticmethod
    def _save_attachment(data: dict | None) -> None:
        if data:
            STATE_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
            ATTACH_FILE.write_text(json.dumps(data))
        else:
            ATTACH_FILE.unlink(missing_ok=True)

    async def _go_to(self, thread_id: str | None) -> None:
        """Change the attached thread; None is the dedicated one. Hold _turn."""
        await self._leave()
        self.pinned = thread_id
        await self.connect()
        if not thread_id and self.available and self.mode != "chat":
            await self._switch("chat")

    # ---------- following T3 ----------

    async def follow_t3(self, confirmed: bool = False) -> None:
        """Attach to whichever thread is selected in T3, from now on."""
        if not (confirmed or self.consented):
            raise T3Error("confirm before following threads with their own permissions")
        self.consented = True
        self.follow, self.uncertain, self._candidate = True, "looking", (None, 0.0)
        self._save_attachment({"follow": True})
        self.announce()

    async def _selected(self) -> tuple:
        """(thread id or None, why) from what T3 and Hyprland say right now."""
        if not self.connected:
            await self.connect()
        shell = await self._shell()
        windows = await asyncio.to_thread(t3_windows)
        guess = reconcile(shell["threads"], shell["projects"], windows)
        if not guess["confirmed"]:
            return None, guess["why"]
        return parent_of_subagent(guess["threadId"], shell["threads"]), guess["why"]

    async def follow_step(self) -> tuple | None:
        """Look once. Returns (attachment,) when it is time to move there."""
        selected, why = await self._selected()
        now = time.monotonic()
        if selected != self._candidate[0] or not self._candidate[1]:
            self._candidate = (selected, now)
        if not self.follow or now - self._candidate[1] < SETTLE:
            return None
        if selected is None:
            if self.uncertain != why:
                self.uncertain = why
                logger.info(f"Follow T3: unsure, {why}")
                self.announce()
            return None
        wanted = None if selected == self._saved(THREAD_FILE) else selected
        if wanted != self.pinned:
            return (wanted,)
        if self.uncertain:
            self.uncertain = None
            self.announce()
        return None

    async def move(self, thread_id: str | None) -> None:
        """Follow T3 to another thread. Call release() and stop the audio first."""
        async with self._turn:
            if not self.follow:
                return
            self.uncertain = None
            await self._go_to(thread_id)
            logger.info("Follow T3: moved")

    async def start_fresh(self) -> None:
        """A new dedicated thread, in Chat mode. The old one is left as it is."""
        self.release()
        async with self._turn:
            await self._leave()
            self.pinned, self.follow, self.uncertain = None, False, None
            ATTACH_FILE.unlink(missing_ok=True)
            THREAD_FILE.unlink(missing_ok=True)
            DEVELOPER_FILE.unlink(missing_ok=True)
            await self.connect()
            await self._switch("chat")

    async def reset(self) -> None:
        """What a new or closed connection does: the dedicated thread is in Chat."""
        if not self.pinned:
            await self.set_mode("chat")
            return
        async with self._turn:
            if self.mode != "chat" and THREAD_FILE.exists():
                deny_all(self._folder())  # nothing is stopped; applies at once
                self.mode = "unknown"
            await self.connect()
        await self.check()
        self.announce()

    # ---------- tool modes ----------

    async def set_mode(self, mode: str) -> None:
        """Switch between "chat" and "developer"; raise unless it is confirmed."""
        if mode not in ("chat", "developer"):
            raise T3Error("unknown mode")
        if self.pinned:
            raise T3Error("Chat and Developer apply to the dedicated thread only")
        if mode == "developer" and not self.developer_allowed:
            raise T3Error("developer mode is disabled on the server (T3_ALLOW_TOOLS)")
        async with self._turn:
            await self._switch(mode)

    async def _switch(self, mode: str) -> None:
        started = time.monotonic()
        lockdowns = self._lockdowns
        self._set_mode("unknown")
        folder = None
        try:
            if mode == "chat" and THREAD_FILE.exists():
                # First, and without needing T3: fail closed.
                deny_all(Path(json.loads(THREAD_FILE.read_text())["folder"]))
            while self._cancelling:
                await asyncio.wait(self._cancelling)
            await self.connect()
            if self.pinned or not self.available:
                raise T3Error("the voice thread is unavailable")
            folder = self._folder()
            await self._stop_runs()
            settings = folder / ".claude" / "settings.json"
            if mode == "developer":
                DEVELOPER_FILE.parent.mkdir(exist_ok=True)
                DEVELOPER_FILE.write_text(str(folder))
                settings.unlink(missing_ok=True)
            else:
                deny_all(folder)
            await self._detach()
            if mode == "developer" and settings.exists():
                raise T3Error("the tool rules are still there")
            if mode == "chat":
                deny_all(folder)  # again, now that no old session can write
                DEVELOPER_FILE.unlink(missing_ok=True)
            if mode == "developer" and lockdowns != self._lockdowns:
                raise T3Error("the microphone went off during the switch")
        except BaseException as error:
            if folder:
                deny_all(folder)  # fail closed
            if isinstance(error, (ConnectionError, TimeoutError, OSError)):
                raise T3Error(f"could not switch mode: {type(error).__name__}") from None
            raise
        self._set_mode(mode)
        self.emit("timing", step="mode switch", seconds=round(time.monotonic() - started, 2))

    async def _projection(self) -> dict:
        value = await self._call(
            "orchestration.subscribeThread",
            {"threadId": self.thread_id, "acceptBoundedSnapshot": True},
            first_value=True,
        )
        return value["projection"]

    async def _stop_runs(self) -> None:
        """Interrupt anything still running in the thread, whoever started it."""
        for attempt in range(20):
            active = [r for r in (await self._projection())["runs"] if r["status"] not in TERMINAL]
            if not active:
                return
            for run in active:
                queued = run["status"] == "queued"
                command = {
                    "type": "queued-run.cancel" if queued else "run.interrupt",
                    "commandId": _new_id("command"),
                    "threadId": self.thread_id,
                    "runId": run["id"],
                }
                if attempt % 6 == 0:
                    await self._dispatch(command)
            await asyncio.sleep(0.5)
        raise T3Error("a turn in the voice thread would not stop")

    async def _detach(self) -> None:
        """End the thread's provider session, so the next turn reads the rules afresh."""
        for attempt in range(20):
            sessions = (await self._projection())["providerSessions"]
            live = [s for s in sessions if s.get("status") not in ("stopped", "detached")]
            if not live:
                return
            if attempt % 6 == 0:
                for session in live:
                    await self._dispatch(
                        {
                            "type": "provider-session.detach",
                            "commandId": _new_id("command"),
                            "threadId": self.thread_id,
                            "providerSessionId": session["id"],
                            "reason": "voice tool mode change",
                        }
                    )
            await asyncio.sleep(0.5)
        raise T3Error("T3 did not detach the thread's session")

    async def _create_thread(self, projects: list[dict]) -> None:
        # A "No project" thread gets its own new, empty folder.
        scratch = next(
            (p for p in projects if str(p.get("workspaceRoot", "")).endswith("/scratch")), None
        )
        if not scratch:
            raise T3Error("T3 has no scratch project; create one scratch thread in T3 first")
        self.thread_id = _new_id("thread")
        launched = await self._call(
            "orchestration.launchThread",
            {
                "commandId": _new_id("command"),
                "creationSource": "web",
                "threadId": self.thread_id,
                "projectId": scratch["id"],
                "title": "Voice assistant",
                "modelSelection": {"instanceId": "claudeAgent", "model": self.model},
                "runtimeMode": "approval-required",
                "interactionMode": "default",
                "workspaceStrategy": {"type": "root"},
            },
        )
        folder = launched["projection"]["thread"].get("worktreePath")
        if not folder:
            raise T3Error("T3 did not give the voice thread its own folder")
        deny_all(Path(folder))
        self.title = label({"projectId": scratch["id"], "title": "Voice assistant"}, projects)
        await self._subscribe()
        async for _ in self._turn_text(PRIMER):
            pass
        STATE_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
        THREAD_FILE.write_text(json.dumps({"threadId": self.thread_id, "folder": folder}))
        logger.info(f"Created T3 voice thread {self.thread_id} in {folder}")

    # ---------- turns ----------

    async def reply(self, text: str, target: tuple | None = None):
        """Send what the user said; yield the reply's text as T3 releases it.

        `target` is what `self.target` was when the user started speaking.
        Closing or cancelling the generator early interrupts the T3 turn, unless
        release() was called.
        """
        async with self._turn:
            while self._cancelling:
                await asyncio.wait(self._cancelling)
            if target and target[:2] != self.target[:2]:
                raise T3Unsent("The conversation changed, so I didn't send that.")
            if self.follow:
                # Unsure when the speech began, or not looking at this thread now.
                selected, _ = await self._selected()
                attached = self.pinned or self._saved(THREAD_FILE)
                if (target and not target[2]) or self.uncertain or selected != attached:
                    raise T3Unsent(UNSURE)
            await self.connect()
            await self.check()
            if not self.available:
                raise T3Unsent("That conversation is unavailable, so I didn't send that.")
            if self.pinned and not self.consented:
                raise T3Unsent("Confirm the attached conversation first. I didn't send that.")
            if not self.pinned and self.mode != "chat" and self.mode != "developer":
                await self._switch("chat")  # never send a turn with unconfirmed tools
            async for chunk in self._turn_text(text):
                yield chunk

    async def _send(self, command: dict) -> None:
        # The same commandId on a retry is recognised by T3, so a turn cannot
        # be sent twice even if the connection dropped before T3 answered.
        for attempt in (1, 2, 3):
            try:
                await self._dispatch(command)
                return
            except (ConnectionError, TimeoutError):
                if attempt == 3:
                    raise T3Error("lost the connection to T3 while sending") from None
                await self._reconnect()

    async def _reconnect(self) -> None:
        async with self._reopening:
            if self.connected and self._synced.is_set():
                return  # someone else already did
            for delay in (0, 1, 2, 4, 8):
                await asyncio.sleep(delay)
                try:
                    await self._drop()
                    await self._open()
                    await self._subscribe()
                    logger.info("Reconnected to T3")
                    self.emit("t3 reconnected")
                    if self.mode == "developer":
                        # Back to chat: the rules apply at once, and the next
                        # turn detaches the session before anything is sent.
                        deny_all(self._folder())
                        self._set_mode("unknown")
                    return
                except (T3Error, ConnectionError, TimeoutError, httpx.HTTPError) as error:
                    logger.warning(f"T3 reconnect failed: {type(error).__name__}")
            raise T3Error("could not reconnect to T3")

    async def _turn_text(self, text: str):
        message_id = _new_id("message")
        command = {
            "type": "message.dispatch",
            "commandId": _new_id("command"),
            "threadId": self.thread_id,
            "messageId": message_id,
            "text": text,
            "attachments": [],
            "dispatchMode": {"type": "queue_after_active"},
            "createdBy": "user",
            "creationSource": "web",
        }
        # A task, so that an interruption can't abandon a half-made send.
        sending = asyncio.create_task(self._send(command))
        finished = False
        generation = self.generation
        yielded: dict[str, int] = {}
        warned = False
        idle_since, version = time.monotonic(), self._version
        started, first = time.monotonic(), True
        self.emit("t3 send", characters=len(text))
        try:
            await asyncio.shield(sending)
            while True:
                if generation != self.generation:
                    return  # the user moved on; the turn carries on in T3
                run = self._run_for(message_id)
                if run:
                    for message in list(self._messages.values()):
                        if message.get("role") != "assistant" or message.get("runId") != run["id"]:
                            continue
                        done = yielded.get(message["id"], 0)
                        if len(message["text"]) > done:
                            yielded[message["id"]] = len(message["text"])
                            if first:
                                first = False
                                seconds = round(time.monotonic() - started, 2)
                                self.emit("timing", step="first text from T3", seconds=seconds)
                            yield message["text"][done:]
                    if run["status"] in TERMINAL:
                        finished = True
                        if run["status"] == "failed":
                            raise T3Error("the T3 turn failed")
                        return
                if self._pending_requests and not warned:
                    warned = True
                    yield "T3 is waiting for your approval or answer. Please respond in T3.\n\n"
                if not self.connected:
                    await self._reconnect()
                    continue
                if version != self._version:
                    idle_since, version = time.monotonic(), self._version
                if time.monotonic() - idle_since > 120:
                    finished = bool(self.pinned)  # not ours to stop for being slow
                    raise T3Error("T3 sent nothing for two minutes")
                await self._wait_change(1)
        finally:
            if not finished and generation == self.generation:
                task = asyncio.create_task(self._cancel(message_id, sending))
                self._cancelling.add(task)
                task.add_done_callback(self._cancelling.discard)

    async def _cancel(self, message_id: str, sending: asyncio.Task) -> None:
        """Stop the T3 turn that answers message_id, and wait until it has stopped."""
        started = time.monotonic()
        try:
            await sending
        except T3Error:
            pass  # it may still have arrived, so look for the run anyway
        asked = None
        while time.monotonic() - started < 15:
            run = self._run_for(message_id)
            if run and run["status"] in TERMINAL:
                seconds = round(time.monotonic() - started, 2)
                logger.info(f"T3 turn {run['status']} {seconds}s after barge-in")
                self.emit("timing", step=f"turn {run['status']} after barge-in", seconds=seconds)
                return
            queued = bool(run) and run["status"] == "queued"
            if run and asked != queued:  # once, and again if a queued run starts
                asked = queued
                command = {
                    "type": "queued-run.cancel" if queued else "run.interrupt",
                    "commandId": _new_id("command"),
                    "threadId": self.thread_id,
                    "runId": run["id"],
                }
                if not queued:
                    command["reason"] = "voice interruption"
                try:
                    await self._dispatch(command)
                except (T3Error, ConnectionError, TimeoutError) as error:
                    logger.warning(f"T3 cancel failed: {type(error).__name__}")
                    asked = None
            if not self.connected:
                try:
                    await self._reconnect()
                except T3Error:
                    break
            await self._wait_change(0.5)
        logger.error("Could not confirm that the T3 turn stopped; check the voice thread in T3")


if __name__ == "__main__":
    # `t3_client.py lock`, for stop.sh: restore the deny rules without T3's help.
    if sys.argv[1:] == ["lock"] and DEVELOPER_FILE.exists():
        deny_all(Path(DEVELOPER_FILE.read_text()))
        DEVELOPER_FILE.unlink()
