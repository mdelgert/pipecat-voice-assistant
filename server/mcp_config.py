"""MCP server settings and the rules around tool calls. Standard library only.

The file is the usual {"mcpServers": {name: {...}}} shape. Each server is
either `command`/`args`/`env` (stdio) or `url` with `headers` or
`bearerTokenFile` (streamable HTTP). Nothing is callable unless it is listed:

  allow    run without asking (reads)
  confirm  run only after a click on screen (anything that changes something)
"""

import asyncio
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

LOOPBACK = ("127.0.0.1", "localhost", "::1")
VARIABLE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
MAX_RESULT = 6000  # characters of a tool result the model gets to read
MAX_REVIEW = 4000  # arguments longer than this can't be reviewed, so are refused


class ConfigError(Exception):
    """A problem in the settings, with a message that is safe to show."""


class SignInUnreachable(ConfigError):
    """The server's sign-in service did not answer, so whether we are signed in is unknown."""


@dataclass
class Server:
    name: str
    url: str | None = None
    command: str | None = None
    args: list[str] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)
    headers: dict[str, str] = field(default_factory=dict)
    token_file: Path | None = None
    oauth: bool = False  # signed in through the server's own sign-in page
    allow: list[str] = field(default_factory=list)
    confirm: list[str] = field(default_factory=list)
    parameters: dict[str, list[str]] = field(default_factory=dict)  # exposed to the model
    arguments: dict[str, dict] = field(default_factory=dict)  # fixed by us
    timeout: float = 60.0

    @property
    def tools(self) -> list[str]:
        return sorted({*self.allow, *self.confirm})

    def request_headers(self) -> dict[str, str]:
        """Read at connect time, so a renewed token needs no restart."""
        headers = dict(self.headers)
        if self.token_file:
            try:
                token = self.token_file.read_text().strip()
            except OSError:
                raise ConfigError(f"{self.name}: not signed in (no token file)") from None
            headers["authorization"] = f"Bearer {token}"
        return headers


def _expand(value: str, where: str) -> str:
    def replace(match):
        found = os.environ.get(match[1])
        if found is None:
            raise ConfigError(f"{where}: ${{{match[1]}}} is not set")
        return found

    return VARIABLE.sub(replace, value)


def _names(entry: dict, key: str, where: str) -> list[str]:
    value = entry.get(key, [])
    if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
        raise ConfigError(f"{where}: {key} must be a list of tool names")
    return value


def _per_tool(entry: dict, key: str, kind: type, where: str) -> dict:
    value = entry.get(key, {})
    if not isinstance(value, dict) or not all(isinstance(v, kind) for v in value.values()):
        raise ConfigError(f"{where}: {key} must map tool names to {kind.__name__}s")
    return value


def parse_server(name: str, entry: dict) -> Server:
    if not isinstance(entry, dict):
        raise ConfigError(f"{name}: must be an object")
    url, command = entry.get("url"), entry.get("command")
    if bool(url) == bool(command):
        raise ConfigError(f"{name}: needs exactly one of url or command")
    server = Server(
        name=name,
        allow=_names(entry, "allow", name),
        confirm=_names(entry, "confirm", name),
        parameters=_per_tool(entry, "parameters", list, name),
        arguments=_per_tool(entry, "arguments", dict, name),
        timeout=float(entry.get("timeout", 60)),
    )
    if url:
        parts = urlsplit(_expand(url, name))
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ConfigError(f"{name}: url must be http(s)")
        if parts.scheme == "http" and parts.hostname not in LOOPBACK:
            raise ConfigError(f"{name}: plain http is only for this computer")
        server.url = parts.geturl()
        server.oauth = entry.get("auth") == "oauth"
        server.headers = {k: _expand(v, name) for k, v in entry.get("headers", {}).items()}
        if entry.get("bearerTokenFile"):
            server.token_file = Path(_expand(entry["bearerTokenFile"], name)).expanduser()
    else:
        server.command = command
        server.args = [_expand(a, name) for a in entry.get("args", [])]
        server.env = {k: _expand(v, name) for k, v in entry.get("env", {}).items()}
    return server


def load(path: Path) -> tuple[list[Server], list[str]]:
    """The usable servers, and what was wrong with the others. No file: none."""
    try:
        data = json.loads(path.read_text())
        entries = data["mcpServers"].items()
    except FileNotFoundError:
        return [], []
    except (OSError, ValueError, KeyError, AttributeError):
        return [], [f"{path.name} is not a valid MCP settings file"]
    servers, problems = [], []
    for name, entry in entries:
        try:
            if isinstance(entry, dict) and entry.get("disabled"):
                continue
            server = parse_server(name, entry)
            if not server.tools:  # an empty filter would mean "everything" to the client
                raise ConfigError(f"{name}: no tools are listed in allow or confirm")
            servers.append(server)
        except ConfigError as error:
            problems.append(str(error))
        except (TypeError, ValueError, AttributeError):
            problems.append(f"{name}: invalid settings")
    return servers, problems


def _prune(value):
    """Drop empty fields, which cost the model time and context for nothing."""
    empty = (None, "", [], {})
    if isinstance(value, dict):
        return {k: p for k, v in value.items() if (p := _prune(v)) not in empty}
    if isinstance(value, list):
        return [_prune(v) for v in value]
    return value


def clip(value) -> str:
    text = value if isinstance(value, str) else json.dumps(value, default=str)
    try:
        text = json.dumps(_prune(json.loads(text)), ensure_ascii=False, separators=(",", ":"))
    except ValueError:
        pass  # plain text
    return text if len(text) <= MAX_RESULT else text[:MAX_RESULT] + " …[cut off]"


class Confirmations:
    """Ask on screen before a tool that changes something. One question at a time.

    `notify` sends a message to the page. `armed` says whether anyone can be there
    to answer: not while the screen is locked. No answer, a lock, Mute or a closed
    page all mean no.
    """

    def __init__(self, notify, armed, timeout: float = 30.0):
        self._notify, self._armed, self.timeout = notify, armed, timeout
        self._pending: dict[str, asyncio.Future] = {}
        self._one = asyncio.Lock()
        self._epoch = 0  # bumped by deny_all, which also refuses queued questions
        self._count = 0

    async def ask(self, server: str, tool: str, arguments) -> bool:
        epoch = self._epoch
        text = json.dumps(dict(arguments or {}), indent=1, ensure_ascii=False, default=str)
        if len(text) > MAX_REVIEW:
            return False
        async with self._one:
            if epoch != self._epoch or not self._armed():
                return False
            self._count += 1
            key = f"confirm-{self._count}"
            answer = self._pending[key] = asyncio.get_running_loop().create_future()
            try:
                await self._notify(
                    {"type": "confirm", "id": key, "server": server, "tool": tool,
                     "arguments": text, "seconds": self.timeout}
                )
                ok = await asyncio.wait_for(answer, self.timeout)
                return ok and epoch == self._epoch and self._armed()
            except TimeoutError:
                return False
            finally:
                self._pending.pop(key, None)
                await self._notify({"type": "confirm-closed", "id": key})

    def answer(self, key, ok) -> None:
        future = self._pending.get(key) if isinstance(key, str) else None
        if future and not future.done():
            future.set_result(ok is True)

    def deny_all(self) -> None:
        self._epoch += 1
        for future in self._pending.values():
            if not future.done():
                future.set_result(False)


def trim_history(messages: list, turns: int) -> list:
    """Keep the last `turns` user turns, cutting only where a user turn begins."""
    starts = [i for i, m in enumerate(messages) if isinstance(m, dict) and m.get("role") == "user"]
    return messages[starts[-turns] :] if len(starts) > turns else messages
