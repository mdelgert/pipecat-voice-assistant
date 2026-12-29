"""Connect the configured MCP servers with Pipecat's MCPClient and offer their tools.

One connection per server per voice session. A server that fails only loses its
own tools. Tool arguments and results are never logged or sent to the page. A
server may ask the user something (elicitation); only the user answers.

A tool its server marks read-only may be cancelled by speech and tried again
after a reconnect. Any other, including one that declares nothing, never is.
"""

import asyncio
import contextvars
import dataclasses
import os
import re
import time
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

import httpx2
from loguru import logger
from mcp import StdioServerParameters
from mcp.client.session import ClientSession
from mcp.client.session_group import StreamableHttpParameters
from mcp.shared.exceptions import MCPError, UrlElicitationRequiredError
from mcp.types import (
    INVALID_PARAMS,
    INVALID_REQUEST,
    METHOD_NOT_FOUND,
    URL_ELICITATION_REQUIRED,
    CallToolResult,
    ElicitationCapability,
    ElicitRequestFormParams,
    ElicitResult,
    ErrorData,
    FormElicitationCapability,
    TextContent,
    UrlElicitationCapability,
)
from pipecat.adapters.llm.schemas.direct_function import tool_options
from pipecat.adapters.llm.schemas.function_schema import FunctionSchema
from pipecat.adapters.llm.schemas.tools_schema import ToolsSchema
from pipecat.services import mcp_service

from elicitation import Questions, Unsupported
from mcp_config import (
    ConfigError,
    Server,
    SignInUnreachable,
    clip,
    unencrypted,
)
from oauth import NEEDS_HTTPS

CONNECT_TIMEOUT = 15
MAX_DESCRIPTION = 700  # long descriptions cost a small model time and context
USABLE_NAME = re.compile(r"[A-Za-z0-9_-]{1,64}")  # one other name fails a model's whole request

TIMED_OUT = "No answer in time. It may still be running or have happened; do not repeat it."
UNKNOWN = "The connection failed. It may or may not have happened. Do not repeat it; check first."
FAILED = "The tool could not be called."
WRITE_GRACE = 30  # how long a closing session waits for a change to finish

# The library's error texts that mean the server dropped our session.
STALE_SESSION = ("Session not found", "Session terminated")
NO_CONTENT = "Done. The tool returned nothing."
ERRORED = "The tool reported an error: "
SIGNED_OUT = ("This server's sign-in is no longer accepted. Ask the user to sign in again "
              "under Settings, MCP servers.")
# Said for a call the server turned down until the user has done something at a link.
LINK_OPENED = ("Nothing was done. The server first needs the user to finish a step at a link, "
               "which they agreed to open. Ask them to say when they have finished.")
LINK_DECLINED = ("Nothing was done. The server needs the user to finish a step at a link, "
                 "which they did not open. Do not try again unless asked.")
LINK_UNUSABLE = ("Nothing was done. The server asked for a step at a link this app "
                 "cannot open.")
# A server's answers that mean it turned the call down, so nothing ran.
REFUSALS = (INVALID_REQUEST, INVALID_PARAMS, METHOD_NOT_FOUND)
# States in which only the user can get us back in.
NEEDS_USER = ("signin", "expired", "token", "refused")


PROTOCOL = "2025-06-18"
HELLO = {
    "jsonrpc": "2.0", "id": 1, "method": "initialize",
    "params": {"protocolVersion": PROTOCOL, "capabilities": {},
               "clientInfo": {"name": "voice-assistant", "version": "2"}},
}


class NotSignedIn(ConfigError):
    pass


@dataclasses.dataclass
class Outcome:
    """How a tool call ended, which the library's plain text result does not say."""

    status: str  # finished, errored (the server said no) or lost (no answer)
    text: str


# Both kinds of question this app can show: told to the server when connecting.
ELICITATION = ElicitationCapability(form=FormElicitationCapability(), url=UrlElicitationCapability())
# Pipecat makes the MCP session itself and has no way to hand it a callback, so the
# name it makes it by is wrapped. The callback travels with the connecting task.
# tests/mcp_elicitation.py fails if an upgrade stops this working.
_ON_QUESTION: contextvars.ContextVar = contextvars.ContextVar("on_question", default=None)


def _session(*args, **kwargs) -> ClientSession:
    if callback := _ON_QUESTION.get():
        kwargs.update(elicitation_callback=callback, elicitation_capabilities=ELICITATION)
    return ClientSession(*args, **kwargs)


mcp_service.ClientSession = _session


class Client(mcp_service.MCPClient):
    """Pipecat's client, answering with an Outcome and noting what only reads.

    Left alone it treats an empty result as a failure and a result the server
    marked as an error as a success, and drops the tools' annotations. With
    `questions`, it also lets the server ask the user.
    """

    read_only: frozenset[str] = frozenset()

    def __init__(self, server_params, tools_arguments: dict | None = None,
                 name: str = "", questions: Questions | None = None):
        super().__init__(server_params=server_params, tools_arguments=tools_arguments)
        # Our own references: the headers are replaced when a sign-in is renewed.
        self.params, self._fixed = server_params, tools_arguments or {}
        self._server, self._questions = name, questions

    async def _start_locked(self):
        token = _ON_QUESTION.set(self._elicit if self._questions else None)
        try:
            await super()._start_locked()
        finally:
            _ON_QUESTION.reset(token)

    async def _elicit(self, context, params):
        """A server's elicitation/create. The message and answers are never logged."""
        try:
            if isinstance(params, ElicitRequestFormParams):
                action, content = await self._questions.form(
                    self._server, params.message, params.requested_schema)
            else:
                action, content = await self._questions.link(
                    self._server, params.message, params.url), None
        except Unsupported as error:
            logger.warning(f"MCP {self._server}: a question this app cannot show")
            return ErrorData(code=INVALID_PARAMS, message=str(error))
        except Exception as error:
            logger.error(f"MCP {self._server}: question failed: {type(error).__name__}")
            action, content = "cancel", None
        logger.info(f"MCP {self._server}: question answered: {action}")
        return ElicitResult(action=action, content=content)

    async def _needs_link(self, refusal: MCPError) -> str:
        """The call was turned down until the user has been to a link: offer each one."""
        if not self._questions:
            return LINK_UNUSABLE
        try:
            asked = UrlElicitationRequiredError.from_error(refusal.error).elicitations
            if not asked:
                return LINK_UNUSABLE
            for one in asked:
                if await self._questions.link(self._server, one.message, one.url) != "accept":
                    return LINK_DECLINED
        except (AttributeError, TypeError, ValueError):  # an unusable link, or a malformed error
            return LINK_UNUSABLE
        return LINK_OPENED

    async def _open_session(self, *, as_owner: bool):
        """For a tool call, hand on a refusal as the server's answer, not a lost connection."""
        session = await super()._open_session(as_owner=as_owner)
        if not as_owner and "call_tool" not in vars(session):
            call_tool = session.call_tool

            async def answered(*args, **kwargs):
                try:
                    return await call_tool(*args, **kwargs)
                except MCPError as refusal:
                    said = refusal.error.message
                    if refusal.error.code == URL_ELICITATION_REQUIRED:
                        said = await self._needs_link(refusal)
                    elif refusal.error.code not in REFUSALS or any(
                            s in said for s in STALE_SESSION):
                        raise
                    return CallToolResult(
                        content=[TextContent(type="text", text=said)], is_error=True
                    )

            session.call_tool = answered
        return session

    async def _list_tools_helper(self, session, attach_handlers: bool = False):
        async def noting():
            found = await session.list_tools()
            self.read_only = frozenset(
                t.name for t in found.tools
                if t.annotations and t.annotations.read_only_hint is True
            )
            return found

        return await super()._list_tools_helper(
            SimpleNamespace(list_tools=noting), attach_handlers
        )

    async def _call_tool(self, function_name, arguments, result_callback):
        arguments = {**(arguments or {}), **self._fixed.get(function_name, {})}
        results, error = await self._run_tool(function_name, arguments)
        if error is not None:
            return await result_callback(Outcome("lost", error))
        text = self._results_text(function_name, results)
        failed = getattr(results, "is_error", getattr(results, "isError", False))
        await result_callback(Outcome("errored" if failed else "finished", text))


async def headers_for(server: Server, oauth) -> dict[str, str]:
    if not server.url:
        return {}
    headers = server.request_headers()
    if server.oauth:
        token = await oauth.token(server.url) if oauth else ""
        if not token:
            raise NotSignedIn(f"{server.name}: not signed in")
        headers["authorization"] = f"Bearer {token}"
    return headers


def _client(server: Server, headers: dict, env: dict | None = None,
            questions: Questions | None = None) -> Client:
    if server.url:
        params = StreamableHttpParameters(url=server.url, headers=headers)
    else:
        # A program is started without our environment; a clock needs the time zone.
        zone = {"TZ": os.environ["TZ"]} if os.getenv("TZ") else {}
        params = StdioServerParameters(
            command=server.command, args=server.args, env={**zone, **(env or {}), **server.env} or None
        )
    return Client(server_params=params, tools_arguments=server.arguments,
                  name=server.name, questions=questions)


def _pinned(server: Server) -> bool:
    """A uvx program of a set version: the one in uv's cache is the one it would download."""
    return (bool(server.command) and Path(server.command).name == "uvx"
            and any("==" in arg for arg in server.args))


async def _close(client: Client) -> None:
    try:
        await client.close()
    except Exception as error:
        logger.warning(f"MCP close: {type(error).__name__}")


async def _open(server: Server, headers: dict,
                questions: Questions | None = None) -> tuple[Client, ToolsSchema]:
    """Connect and ask for the tools.

    A pinned uvx program is first started from the cache alone. Left to itself uvx asks
    PyPI first, and with no network it keeps trying for longer than we wait.
    """
    for env in ([{"UV_OFFLINE": "1"}] if _pinned(server) else []) + [{}]:
        client = _client(server, headers, env, questions)
        try:
            return client, await asyncio.wait_for(client.tools(), CONNECT_TIMEOUT)
        except BaseException as error:
            await _close(client)
            if not env or not isinstance(error, Exception) or isinstance(error, TimeoutError):
                raise
            logger.info(f"MCP {server.name}: not downloaded yet")
    raise AssertionError("unreachable")


def _answer(state: str, detail: str, **more) -> dict:
    return {"state": state, "detail": detail, **more}


async def probe(server: Server, oauth=None) -> dict:
    """What the server wants from us: nothing, the sign-in we have, or one we lack.

    Says hello and runs nothing. It asks the server, whether local or remote.
    `state` is connected, signin, expired, token, refused, unreachable, error or
    command (a local program, which only a test can check).
    """
    if not server.url:
        return _answer("command", "Runs a command on this computer; test it to check")
    missing = None
    try:
        headers = await headers_for(server, oauth)
    except SignInUnreachable:
        return _answer("unreachable", "Could not reach its sign-in service")
    except ConfigError as error:  # nothing to send: still ask what it wants
        headers, missing = {}, error
    signed = any(k.lower() == "authorization" for k in headers)
    try:
        async with httpx2.AsyncClient(trust_env=False, timeout=8) as http:
            accept = {"accept": "application/json, text/event-stream"}
            # Streamed: an answer may be an event stream that never ends.
            async with http.stream("POST", server.url, headers={**headers, **accept},
                                   json=HELLO) as response:
                status = response.status_code
                challenge = response.headers.get("www-authenticate", "")
                session = response.headers.get("mcp-session-id")
            if session:
                await http.delete(server.url, headers={**headers, "mcp-session-id": session})
            if status < 300 and not missing:
                if server.oauth:
                    return _answer("connected", "Connected, signed in")
                return _answer("connected", "Connected, signed in with a token" if signed
                               else "Connected, no sign-in needed")
            if status >= 300 and status not in (401, 403):
                return _answer("error", f"The address answered HTTP {status}; is it an MCP server?")
            found = await _sign_in_offer(http, server.url, challenge)
    except httpx2.HTTPError:
        return _answer("unreachable", "Could not reach the address")
    if found and not found["register"]:
        return _answer("token", "Needs a token: this server does not let apps sign up")
    if unencrypted(server.url) and (server.oauth or found or "resource_metadata" in challenge):
        return _answer("refused", "The token was refused") if signed else _answer(
            "token", NEEDS_HTTPS)
    if server.oauth:
        return _answer("expired", "Sign-in expired or revoked",
                       signin_at=(found or {}).get("signin_at", ""))
    if found or "resource_metadata" in challenge:
        return _answer("signin", "Sign in needed", signin_at=(found or {}).get("signin_at", ""))
    if isinstance(missing, ConfigError):
        return _answer("token", "Needs a token: the saved one is missing")
    return _answer("refused", "The token was refused") if signed else _answer(
        "token", "Needs a token")


async def _json_at(http, url: str) -> dict | None:
    try:
        response = await http.get(url)
        data = response.json() if response.status_code == 200 else None
    except (httpx2.HTTPError, httpx2.InvalidURL, ValueError):
        return None
    return data if isinstance(data, dict) else None


async def _sign_in_offer(http, url: str, challenge: str) -> dict | None:
    """The OAuth sign-in a server advertises: where, and whether we may register."""
    parts = urlsplit(url)
    base = f"{parts.scheme}://{parts.netloc}"
    named = re.search(r'resource_metadata="([^"]+)"', challenge)
    resource = None
    for address in ([named[1]] if named else []) + [
        f"{base}/.well-known/oauth-protected-resource{parts.path}",
        f"{base}/.well-known/oauth-protected-resource",
    ]:
        resource = await _json_at(http, address)
        if resource:
            break
    servers = (resource or {}).get("authorization_servers") or [base]
    issuer = urlsplit(str(servers[0]))
    root, path = f"{issuer.scheme}://{issuer.netloc}", issuer.path.rstrip("/")
    for address in (f"{root}/.well-known/oauth-authorization-server{path}",
                    f"{root}{path}/.well-known/openid-configuration"):
        metadata = await _json_at(http, address)
        if metadata and metadata.get("authorization_endpoint"):
            return {"signin_at": str(metadata["authorization_endpoint"]),
                    "register": bool(metadata.get("registration_endpoint"))}
    return {"signin_at": "", "register": True} if resource else None


async def why(server: Server, oauth) -> dict:
    """Why a connection that failed did so, in the words used everywhere."""
    found = await probe(server, oauth)
    if found["state"] in ("connected", "command"):
        return _answer("error", "Could not connect")
    return found


async def discover(server: Server, oauth=None) -> tuple[list[dict], str]:
    """Every tool a server offers. Runs none of them."""
    client = None
    try:
        client, schema = await _open(server, await headers_for(server, oauth))
        return [
            {"name": t.name, "description": (t.description or "")[:300]}
            for t in schema.standard_tools
            if USABLE_NAME.fullmatch(t.name)
        ], ""
    except Exception as error:  # the text can hold URLs or headers
        logger.error(f"MCP {server.name}: {type(error).__name__}")
        return [], (await why(server, oauth))["detail"]
    finally:
        if client:
            await _close(client)


def _handler(server: Server, tool: FunctionSchema, read_only: bool, questions: Questions, emit,
             reconnect, writes: set, renewed, signed_out):
    """The tool's handler.

    Anything not marked read-only may change something: it runs in its own task,
    which nothing here (speech, a timeout, a closed page) cancels on the server
    half done, and it is never tried again.
    """
    call = tool.handler
    exposed = server.parameters.get(tool.name)

    # A change is not abandoned because someone speaks: it carries on and its
    # result arrives later.
    @tool_options(cancel_on_interruption=read_only)
    async def handler(params):
        arguments = dict(params.arguments or {})
        if exposed is not None:
            keep = {*exposed, *tool.required}
            arguments = {k: v for k, v in arguments.items() if k in keep}

        async def report(status: str):
            logger.info(f"Tool {server.name}/{tool.name}: {status}")
            # Argument names only: values and results stay out of the record.
            await emit({"type": "tool", "call": params.tool_call_id, "server": server.name,
                        "tool": tool.name, "status": status, "fields": sorted(arguments)})

        async def once() -> Outcome:
            results = []

            async def collect(result, **kwargs):
                results.append(result)

            await call(dataclasses.replace(params, arguments=arguments, result_callback=collect))
            return results[-1]

        async def run() -> tuple[str, str]:
            outcome = await once()
            if outcome.status == "lost":
                questions.drop(server.name)  # nothing is left to hear the answer
                if any(s in outcome.text for s in STALE_SESSION) or await renewed():
                    await reconnect()  # restarted, or its sign-in had expired
                    if read_only:
                        outcome = await once()
            if outcome.status == "lost":
                out = await signed_out()
                if not read_only:
                    return UNKNOWN, "failed"
                return SIGNED_OUT if out else FAILED, "failed"
            if outcome.status == "errored":
                return ERRORED + clip(outcome.text), "failed"
            return clip(outcome.text) if outcome.text else NO_CONTENT, "finished"

        started, asked = time.monotonic(), questions.waited(server.name)
        abandoned = False  # nobody is waiting for the answer any more

        def took(status: str) -> str:
            return f"{status} after {time.monotonic() - started:.1f}s"

        async def finish() -> tuple[str, str]:
            text, status = await run()
            if abandoned:  # a change outlived its session: record how it ended
                await report(took(status))
            return text, status

        await report("running")
        task = asyncio.create_task(finish())
        if not read_only:
            writes.add(task)
            task.add_done_callback(writes.discard)
        try:
            while not task.done():
                # Time the user spends on the server's question is not the server's.
                waiting = questions.waited(server.name) - asked
                left = server.timeout - (time.monotonic() - started - waiting)
                if left <= 0:
                    break
                await asyncio.wait({task}, timeout=left)
        except asyncio.CancelledError:
            if read_only:
                task.cancel()
                await report("cancelled")
            elif task.done() and not task.exception():
                await report(took(task.result()[1]))
            else:
                abandoned = True
            raise
        try:
            if task.done():
                result, status = task.result()
            else:
                result, status = TIMED_OUT, "timed out"
                if read_only:
                    task.cancel()
        except Exception as error:  # the model must always get an answer
            logger.error(f"Tool {server.name}/{tool.name}: {type(error).__name__}")
            result, status = FAILED if read_only else UNKNOWN, "failed"
        await report(took(status))
        await params.result_callback(result)
    return handler


def _expose(server: Server, tool: FunctionSchema, handler) -> FunctionSchema:
    properties = tool.properties
    exposed = server.parameters.get(tool.name)
    if exposed is not None:
        keep = {*exposed, *tool.required}
        properties = {k: v for k, v in properties.items() if k in keep}
    return FunctionSchema(
        name=tool.name,
        description=(tool.description or tool.name)[:MAX_DESCRIPTION],
        properties=properties,
        required=list(tool.required),
        handler=handler,
    )


class McpTools:
    """The tools of one voice session."""

    def __init__(self, servers: list[Server], questions: Questions, emit, oauth=None):
        self._oauth = oauth
        self._servers, self._questions, self._emit = servers, questions, emit
        self._clients: list[Client] = []
        self._writes: set[asyncio.Task] = set()  # changes still running
        self.tools: list[FunctionSchema] = []
        self.status: list[dict] = []

    async def _connect(self, server: Server):
        try:
            client, schema = await _open(
                server, await headers_for(server, self._oauth), self._questions)
            self._clients.append(client)
        except Exception as error:  # the text can hold URLs or headers
            logger.error(f"MCP {server.name}: {type(error).__name__}")
            return server, [], await why(server, self._oauth)
        hooks = (self._reconnector(server, client), self._renewal(server, client),
                 self._signed_out(server))
        tools = [(t, t.name in client.read_only, hooks) for t in schema.standard_tools]
        return server, tools, None

    def _renewal(self, server: Server, client: Client):
        """Whether the sign-in this connection was opened with has since been replaced.

        A failed call is only tried again then: otherwise it may have run already.
        """
        async def renewed() -> bool:
            if not server.oauth:
                return False
            try:
                now = await headers_for(server, self._oauth)
            except ConfigError:
                return False
            return now != client.params.headers

        return renewed

    def _signed_out(self, server: Server):
        """After a failed call: if only the user can get us back in, tell the page."""
        async def signed_out() -> bool:
            if not server.url:
                return False
            found = await probe(server, self._oauth)
            if found["state"] not in NEEDS_USER:
                return False
            for entry in self.status:
                if entry["name"] == server.name:
                    entry.update(state=found["state"], problem=found["detail"])
            await self._emit({"type": "servers", "servers": self.status})
            return True

        return signed_out

    def _reconnector(self, server: Server, client: Client):
        lock, done = asyncio.Lock(), [0]

        async def reconnect():
            before = done[0]
            async with lock:
                if done[0] != before:  # a call running beside this one already did
                    return
                logger.info(f"MCP {server.name}: reconnecting")
                try:
                    await client.close()
                    if server.oauth:  # the token may have been renewed
                        client.params.headers = await headers_for(server, self._oauth)
                    await asyncio.wait_for(client.start(), CONNECT_TIMEOUT)
                    done[0] += 1
                except Exception as error:
                    logger.error(f"MCP {server.name}: {type(error).__name__}")

        return reconnect

    async def connect(self, arrived=None) -> list[FunctionSchema]:
        """Connect to every server at once.

        `arrived` is awaited after each, with `tools` and `status` as they are by then: a
        slow server holds up nobody else's tools.
        """
        found: dict[str, tuple[list[FunctionSchema], dict]] = {}

        async def one(server: Server):
            found[server.name] = self._offer(*await self._connect(server))
            self._settle(found)
            if arrived:
                await arrived()

        async with asyncio.TaskGroup() as group:
            for server in self._servers:
                group.create_task(one(server))
        for offered, entry in found.values():
            logger.info(f"MCP {entry['name']}: {entry['tools']} tools {entry['problem']}".rstrip())
            if skipped := len(offered) - entry["tools"]:
                logger.warning(f"MCP {entry['name']}: skipped {skipped} already provided by another")
        return self.tools

    def _offer(self, server: Server, tools: list, failure: dict | None):
        """One server's usable tools, and its line of the status."""
        offered = []
        for tool, read_only, (reconnect, renewed, signed_out) in tools:
            if not USABLE_NAME.fullmatch(tool.name):
                logger.warning(f"MCP {server.name}: a tool with an unusable name was skipped")
                continue
            handler = _handler(server, tool, read_only, self._questions, self._emit,
                               reconnect, self._writes, renewed, signed_out)
            offered.append(_expose(server, tool, handler))
        return offered, {"name": server.name, "tools": len(offered),
                         "problem": failure["detail"] if failure else "",
                         "state": failure["state"] if failure else "connected"}

    def _settle(self, found: dict) -> None:
        """In the order of the settings: the first server there that has a name keeps it."""
        taken: set[str] = set()
        self.tools, self.status = [], []
        for server in self._servers:
            if server.name not in found:
                continue
            offered, entry = found[server.name]
            added = [tool for tool in offered if tool.name not in taken]
            taken.update(tool.name for tool in added)
            entry["tools"] = len(added)
            self.tools += added
            self.status.append(entry)

    async def close(self) -> None:
        if self._writes:
            logger.info(f"Waiting for {len(self._writes)} change(s) to finish")
            await asyncio.wait(set(self._writes), timeout=WRITE_GRACE)
        clients, self._clients = self._clients, []
        for result in await asyncio.gather(
            *(c.close() for c in clients), return_exceptions=True
        ):
            if isinstance(result, BaseException):
                logger.warning(f"MCP close: {type(result).__name__}")
