"""Record the conversation as it happens, and show it on the page.

Two processors share one Recorder. `Hear` sits before the model, so a typed and
a spoken turn are recorded at the same point. `Reply` sits after it and streams
the answer. Tool calls are attached to the reply that made them.
"""

import asyncio

from loguru import logger
from pipecat.frames.frames import (
    Frame,
    InterruptionFrame,
    LLMConfigureOutputFrame,
    LLMContextFrame,
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    LLMMessagesAppendFrame,
    LLMTextFrame,
    TTSAudioRawFrame,
    UninterruptibleFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

from mcp_config import trim_history

HISTORY_TURNS = 16  # how much of a chat the model is given
HISTORY_CHARACTERS = 24000


def past_messages(messages: list[dict]) -> list[dict]:
    """A stored chat as the model's context: the words only, newest turns."""
    said = [{"role": m["role"], "content": m["text"]} for m in messages if m["text"].strip()]
    said = trim_history(said, HISTORY_TURNS)
    while len(said) > 1 and sum(len(m["content"]) for m in said) > HISTORY_CHARACTERS:
        said = said[1:]
    while said and said[0]["role"] != "user":
        said = said[1:]
    return said


class Recorder:
    """Write one session's messages to the store and tell the page about them.

    `chat` is None until something is said, so opening the page leaves no empty chats.
    """

    def __init__(self, store, notify, chat: str | None, provider, consent: str | None):
        self._store, self._notify, self._provider = store, notify, provider
        self._consent = consent
        self.chat = chat
        self._reply: dict | None = None  # the answer being built
        self._calls: dict[str, dict] = {}  # tool call id -> the message that made it
        self._streaming = False
        self.heard = asyncio.Event()  # set as each user turn is recorded

    async def _send(self, payload: dict):
        try:
            await self._notify(payload)
        except Exception as error:  # the page may be gone; the record still matters
            logger.debug(f"Could not tell the page: {type(error).__name__}")

    async def user(self, text: str):
        self._reply = None
        if self.chat is None:
            chat = self._store.create(text, self._provider.id)
            self.chat = chat["id"]
            self._store.use(self.chat, self._provider.id, self._consent)
            await self._send({"type": "chat", "chat": chat})
        key = self._store.add(self.chat, "user", text)
        if key:
            await self._send({"type": "message", "message": {
                "id": key, "chat": self.chat, "role": "user", "text": text, "activity": []}})
        self.heard.set()

    def _current(self) -> dict | None:
        """The reply in progress, stored when it first has something in it."""
        if self._reply is None and self.chat:
            model = {"provider": self._provider.name, "model": self._provider.model}
            key = self._store.add(self.chat, "assistant", "", **model)
            if key:
                self._reply = {"id": key, "chat": self.chat, "role": "assistant", "text": "",
                               "activity": [], "note": None, **model}
        return self._reply

    async def _save(self, message: dict):
        self._store.update(message["id"], message["text"], message["activity"], message["note"])
        await self._send({"type": "message", "message": message})

    def start(self):
        self._streaming = True
        self._gap = True  # a second response in one answer starts a new sentence

    async def text(self, text: str):
        reply = self._current() if text else None
        if not reply:
            return
        if self._gap and reply["text"] and not reply["text"][-1].isspace():
            text = " " + text.lstrip()
        self._gap = False
        first = not reply["text"]
        reply["text"] += text
        if first:
            await self._send({"type": "message", "message": reply})
        else:
            await self._send({"type": "delta", "id": reply["id"], "text": text})

    async def end(self):
        self._streaming = False
        if self._reply:
            await self._save(self._reply)
        await self._send({"type": "reply-done"})  # nothing may be spoken to say so

    async def interrupted(self):
        if self._streaming and self._reply:
            self._reply["note"] = "stopped"
        self._streaming = False
        if self._reply:
            await self._save(self._reply)

    async def problem(self, text: str):
        reply = self._current()
        if reply:
            reply["note"] = text
            await self._save(reply)

    async def tool(self, call: str, server: str, tool: str, status: str, fields: list[str]):
        # A late result belongs to the message that asked, not the newest one.
        message = self._calls.get(call) or self._current()
        if not message:
            return
        self._calls[call] = message
        entry = next((a for a in message["activity"] if a["call"] == call), None)
        if not entry:
            entry = {"call": call, "server": server, "tool": tool, "fields": fields}
            message["activity"].append(entry)
        entry["status"] = status
        await self._save(message)


class TypedTurns:
    """Typed messages, one at a time: each cuts off the reply, as speaking over it does."""

    def __init__(self, recorder: Recorder, user_aggregator, worker):
        self._recorder, self._user, self._worker = recorder, user_aggregator, worker
        self._one = asyncio.Lock()

    async def say(self, text: str):
        async with self._one:
            await self._user.broadcast_interruption()
            await self._worker.flush_pipeline()  # the partial reply goes in first
            self._recorder.heard.clear()
            await self._worker.queue_frames(
                [LLMMessagesAppendFrame([{"role": "user", "content": text}], run_llm=True)]
            )
            try:  # until it is recorded, another interruption could drop it
                await asyncio.wait_for(self._recorder.heard.wait(), 5)
            except TimeoutError:
                logger.warning("A typed message did not reach the model")


class Hear(FrameProcessor):
    """Record each new user turn on its way to the model."""

    def __init__(self, recorder: Recorder, blocked: bool = False):
        super().__init__()
        self._recorder, self._blocked = recorder, blocked
        self._last = None

    def already(self, messages: list):
        """Messages loaded from history are not new."""
        self._last = messages[-1] if messages else None

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        # Seen here, before the model: it ends its response before passing this on.
        if isinstance(frame, InterruptionFrame):
            await self._recorder.interrupted()
        if isinstance(frame, LLMContextFrame) and self._blocked:
            return  # whatever asked, nothing reaches a model that wasn't agreed to
        if isinstance(frame, LLMContextFrame) and direction == FrameDirection.DOWNSTREAM:
            messages = frame.context.get_messages()
            newest = messages[-1] if messages else None
            if (
                isinstance(newest, dict)
                and newest.get("role") == "user"
                and newest is not self._last
                and isinstance(newest.get("content"), str)
            ):
                self._last = newest
                await self._recorder.user(newest["content"].strip())
            kept = trim_history(messages, HISTORY_TURNS)
            if len(kept) < len(messages):
                frame.context.set_messages(kept)
        await self.push_frame(frame, direction)


class Reply(FrameProcessor):
    """Stream the model's answer to the page and the store."""

    def __init__(self, recorder: Recorder):
        super().__init__()
        self._recorder = recorder

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, LLMFullResponseStartFrame):
            self._recorder.start()
        elif isinstance(frame, LLMTextFrame):
            await self._recorder.text(frame.text)
        elif isinstance(frame, LLMFullResponseEndFrame):
            await self._recorder.end()
        await self.push_frame(frame, direction)


class SpeakFrame(LLMConfigureOutputFrame, UninterruptibleFrame):
    """Whether later replies are spoken; it must survive an interruption."""


class SpeechGate(FrameProcessor):
    """Text mode sends no speech, even for a reply that was already being spoken.

    It sits after the speech service. Replies started in text mode are not
    synthesized at all (SpeakFrame); this stops the rest of an earlier one. The
    words still reach the context.
    """

    def __init__(self, speak: bool = True):
        super().__init__()
        self.speak = speak

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, TTSAudioRawFrame) and not self.speak:
            return
        await self.push_frame(frame, direction)
