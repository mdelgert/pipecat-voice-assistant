"""Questions an MCP server asks the user (elicitation). Standard library only.

Only the user answers: from the page, or not at all. No answer, a locked screen or
a closed page is "cancel". Nothing is filled in for them, and a link is never
opened or fetched here.
"""

import asyncio
import time
from collections import defaultdict
from contextlib import contextmanager
from urllib.parse import urlsplit

ANSWER_SECONDS = 120
MAX_MESSAGE = 4000  # longer can't be reviewed, so is refused
MAX_URL = 2048
MAX_FIELDS = 20
MAX_OPTIONS = 100
FORMATS = ("email", "uri", "date", "date-time")


class Unsupported(ValueError):
    """A request this app cannot show faithfully. The message is safe to send back."""


def _text(value, limit: int = 500) -> str:
    return value[:limit] if isinstance(value, str) else ""


def _number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _options(schema: dict) -> list[dict] | None:
    """The choices of an enum, titled or not. None: it is not one."""
    titled = schema.get("oneOf", schema.get("anyOf"))
    if isinstance(titled, list):
        pairs = [(o.get("const"), o.get("title")) if isinstance(o, dict) else (None, None)
                 for o in titled]
    elif isinstance(schema.get("enum"), list):
        names = schema.get("enumNames")
        names = names if isinstance(names, list) else []
        pairs = [(v, names[i] if i < len(names) else None) for i, v in enumerate(schema["enum"])]
    else:
        return None
    if not 0 < len(pairs) <= MAX_OPTIONS or not all(isinstance(v, str) for v, _ in pairs):
        raise Unsupported("Unsupported choices")
    return [{"value": v, "label": _text(label) or v} for v, label in pairs]


def _field(name: str, schema) -> dict:
    if not isinstance(schema, dict):
        raise Unsupported("Unsupported form field")
    kind = schema.get("type")
    field = {"name": name, "title": _text(schema.get("title")) or name,
             "description": _text(schema.get("description"), 1000)}
    bounds = ()
    if kind == "array":
        items = schema.get("items")
        options = _options(items) if isinstance(items, dict) else None
        if options is None:
            raise Unsupported("Unsupported form field: a list must be a choice")
        field |= {"type": "choices", "options": options}
        bounds = ("minItems", "maxItems")
    elif kind == "string" and (options := _options(schema)) is not None:
        field |= {"type": "choice", "options": options}
    elif kind == "string":
        field |= {"type": "text"}
        if schema.get("format") in FORMATS:
            field["format"] = schema["format"]
        bounds = ("minLength", "maxLength")
    elif kind in ("number", "integer"):
        field |= {"type": kind}
        bounds = ("minimum", "maximum")
    elif kind == "boolean":
        field |= {"type": "boolean"}
    else:
        raise Unsupported("Unsupported form field type")
    field |= {key: schema[key] for key in bounds if _number(schema.get(key)) is not None}
    # The server's suggestion, shown in the form for the user to keep or change.
    if "default" in schema and _fits(field, schema["default"]):
        field["default"] = schema["default"]
    return field


def fields(schema) -> list[dict]:
    """The form to draw, from the flat schema the protocol allows."""
    if not isinstance(schema, dict) or schema.get("type", "object") != "object":
        raise Unsupported("Unsupported form")
    properties = schema.get("properties", {})
    required = schema.get("required", [])
    if not isinstance(properties, dict) or not isinstance(required, list):
        raise Unsupported("Unsupported form")
    if len(properties) > MAX_FIELDS or any(name not in properties for name in required):
        raise Unsupported("Unsupported form")
    return [{**_field(name, value), "required": name in required}
            for name, value in properties.items()]


def _within(field: dict, size, low: str, high: str) -> bool:
    return field.get(low, size) <= size <= field.get(high, size)


def _fits(field: dict, value) -> bool:
    kind = field["type"]
    if kind == "boolean":
        return isinstance(value, bool)
    if kind in ("number", "integer"):
        if _number(value) is None or (kind == "integer" and value != int(value)):
            return False
        return _within(field, value, "minimum", "maximum")
    if kind == "text":
        return isinstance(value, str) and _within(field, len(value), "minLength", "maxLength")
    allowed = [o["value"] for o in field["options"]]
    if kind == "choice":
        return value in allowed
    return (isinstance(value, list) and all(v in allowed for v in value)
            and _within(field, len(value), "minItems", "maxItems"))


def content(form: list[dict], answers) -> dict | None:
    """What the user filled in, if it is what was asked for; None if not."""
    if not isinstance(answers, dict) or set(answers) - {f["name"] for f in form}:
        return None
    for field in form:
        if field["name"] not in answers:
            if field["required"]:
                return None
        elif not _fits(field, answers[field["name"]]):
            return None
    return {f["name"]: int(answers[f["name"]]) if f["type"] == "integer" else answers[f["name"]]
            for f in form if f["name"] in answers}


def link_host(url: str) -> str:
    """Whose page a link opens. Only web addresses, and none that disguise the host."""
    if not isinstance(url, str) or len(url) > MAX_URL or any(c <= " " or c == "\\" for c in url):
        raise Unsupported("Unsupported link")
    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:
        raise Unsupported("Unsupported link") from None
    if parts.scheme not in ("http", "https") or not host or "@" in parts.netloc:
        raise Unsupported("Unsupported link")
    return parts.netloc


class Questions:
    """One question on screen at a time, for one session.

    `notify` sends a message to the page. `armed` says whether anyone can be there
    to answer: not while the screen is locked.
    """

    def __init__(self, notify, armed, timeout: float = ANSWER_SECONDS):
        self._notify, self._armed, self.timeout = notify, armed, timeout
        self._pending: dict[str, tuple[str, asyncio.Future]] = {}
        self._one = asyncio.Lock()
        self._epoch = 0  # bumped by deny_all, which also cancels queued questions
        self._count = 0
        self._closed = False
        self._open = defaultdict(int)
        self._since: dict[str, float] = {}
        self._spent = defaultdict(float)
        self._closing: set[asyncio.Task] = set()

    def waited(self, server: str) -> float:
        """Seconds this server has spent waiting for the user: not the tool's time."""
        now = time.monotonic() - self._since[server] if self._open[server] else 0
        return self._spent[server] + now

    @contextmanager
    def _timing(self, server: str):
        if not self._open[server]:
            self._since[server] = time.monotonic()
        self._open[server] += 1
        try:
            yield
        finally:
            self._open[server] -= 1
            if not self._open[server]:
                self._spent[server] += time.monotonic() - self._since[server]

    async def form(self, server: str, message: str, schema) -> tuple[str, dict | None]:
        form = fields(schema)
        action, answers = await self._ask(server, message, {"mode": "form", "fields": form})
        if action != "accept":
            return action, None
        filled = content(form, answers)
        return ("accept", filled) if filled is not None else ("cancel", None)

    async def link(self, server: str, message: str, url: str) -> str:
        """Consent to open a page. "accept" does not mean the step there is done."""
        asked = {"mode": "url", "url": url, "host": link_host(url)}
        return (await self._ask(server, message, asked))[0]

    async def _ask(self, server: str, message: str, asked: dict):
        if len(message) > MAX_MESSAGE:
            raise Unsupported("The message is too long")
        cancelled = ("cancel", None)
        epoch = self._epoch
        with self._timing(server):
            async with self._one:
                if self._closed or epoch != self._epoch or not self._armed():
                    return cancelled
                self._count += 1
                key = f"question-{self._count}"
                answer = asyncio.get_running_loop().create_future()
                self._pending[key] = (server, answer)
                try:
                    await self._notify({"type": "question", "id": key, "server": server,
                                        "message": message, "seconds": self.timeout, **asked})
                    reply = await asyncio.wait_for(answer, self.timeout)
                    return reply if epoch == self._epoch and self._armed() else cancelled
                except TimeoutError:
                    return cancelled
                finally:
                    self._pending.pop(key, None)
                    # Shielded: the server may be withdrawing the question, which cancels us.
                    closed = asyncio.ensure_future(
                        self._notify({"type": "question-closed", "id": key}))
                    self._closing.add(closed)
                    closed.add_done_callback(self._closing.discard)
                    await asyncio.shield(closed)

    def answer(self, key, action, answers=None) -> None:
        """What the page sent. Anything but a known answer to an open question is nothing."""
        pending = self._pending.get(key) if isinstance(key, str) else None
        if pending and not pending[1].done() and action in ("accept", "decline", "cancel"):
            pending[1].set_result((action, answers))

    def drop(self, server: str) -> None:
        """Cancel this server's open question: its call has failed."""
        for name, future in list(self._pending.values()):
            if name == server and not future.done():
                future.set_result(("cancel", None))

    def deny_all(self) -> None:
        self._epoch += 1
        for _, future in list(self._pending.values()):
            if not future.done():
                future.set_result(("cancel", None))

    def close(self) -> None:
        """The page is gone: nothing more can be asked."""
        self._closed = True
        self.deny_all()
