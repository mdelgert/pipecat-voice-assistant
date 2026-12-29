"""Settings the page can edit: model providers and MCP servers. Standard library only.

Files live in the config directory, readable by the owner alone. A key or token
goes in and is never read back out to the page. Changing the address a secret is
sent to forgets the secret.
"""

import json
import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from mcp_config import LOOPBACK, ConfigError, parse_server

APP = "pipecat-voice-assistant"
PROVIDER_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")
SERVER_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,39}")
KINDS = ("openai", "anthropic")

# Services known to refuse a request without a key. Any other address may need none.
NEEDS_KEY = ("api.openai.com", "api.anthropic.com")

# off_machine: a proxy at a local address may still send everything elsewhere, so a chat
# with it is marked remote. The page does not edit it; providers.json and this preset do.
PRESETS = {
    "ollama": {"name": "Ollama", "kind": "openai",
               "base_url": "http://127.0.0.1:11434/v1", "model": "qwen3.5:4b"},
    "openai": {"name": "OpenAI", "kind": "openai",
               "base_url": "https://api.openai.com/v1", "model": ""},
    "anthropic": {"name": "Claude", "kind": "anthropic",
                  "base_url": "https://api.anthropic.com", "model": "claude-sonnet-5-6"},
    "litellm": {"name": "LiteLLM", "kind": "openai", "base_url": "http://127.0.0.1:4000/v1",
                "model": "", "off_machine": True},
}


def config_dir() -> Path:
    base = os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(os.getenv("VOICE_CONFIG_DIR") or Path(base) / APP)


def data_dir() -> Path:
    base = os.getenv("XDG_DATA_HOME") or Path.home() / ".local/share"
    return Path(os.getenv("VOICE_DATA_DIR") or Path(base) / APP)


def mcp_path() -> Path:
    return Path(os.getenv("MCP_CONFIG") or config_dir() / "mcp.json")


def write_private(path: Path, text: str) -> None:
    """Replace a file in one step, readable by the owner alone."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=".new-")  # mode 0600
    try:
        with os.fdopen(handle, "w") as file:
            file.write(text)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text())
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        # Refuse to go on, so that saving can't overwrite a file with a typo in it.
        raise ConfigError(f"{path.name} can't be read; fix or remove it") from None
    if not isinstance(data, dict):
        raise ConfigError(f"{path.name} is not a settings file")
    return data


def _write_json(path: Path, data: dict) -> None:
    write_private(path, json.dumps(data, indent=2) + "\n")


def origin(url: str) -> str:
    parts = urlsplit(url)
    port = parts.port or (443 if parts.scheme == "https" else 80)
    return f"{parts.scheme}://{parts.hostname}:{port}"


def check_url(url) -> str:
    if not isinstance(url, str) or len(url) > 500:
        raise ConfigError("Enter an http(s) address")
    url = url.strip().rstrip("/")
    try:
        parts = urlsplit(url)
        _ = parts.port
    except ValueError:
        raise ConfigError("Enter an http(s) address") from None
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ConfigError("Enter an http(s) address")
    if "$" in url:  # mcp.json expands ${NAME} from the environment; the page may not
        raise ConfigError("An address entered here can't contain $")
    if parts.username or parts.password or parts.query or parts.fragment:
        raise ConfigError("Put keys in the key field, not in the address")
    if parts.scheme == "http" and parts.hostname not in LOOPBACK:
        raise ConfigError("Plain http is only for this computer; use https")
    return url


@dataclass
class Provider:
    id: str
    name: str
    kind: str
    base_url: str
    model: str
    off_machine: bool
    key: str  # never leaves the server
    enabled: bool = True
    saved: bool = False  # has settings of its own in providers.json

    @property
    def offered(self) -> bool:
        """Set up and switched on, so chats may use it."""
        return self.enabled and not self.problem

    @property
    def local(self) -> bool:
        """Whether chats stay on this computer: a local address, not marked off_machine."""
        return (
            urlsplit(self.base_url).hostname in LOOPBACK
            and not self.off_machine
            and not self.model.endswith("cloud")  # Ollama's hosted models
        )

    @property
    def origin(self) -> str:
        return origin(self.base_url)

    @property
    def needs_key(self) -> bool:
        return urlsplit(self.base_url).hostname in NEEDS_KEY

    @property
    def problem(self) -> str:
        if not self.model:
            return "No model chosen"
        if not self.key and self.needs_key:
            return "No API key saved"
        return ""

    def public(self) -> dict:
        return {
            "id": self.id, "name": self.name, "kind": self.kind, "base_url": self.base_url,
            "model": self.model, "off_machine": self.off_machine, "has_key": bool(self.key),
            "local": self.local, "origin": self.origin, "problem": self.problem,
            "needs_key": self.needs_key,
            "enabled": self.enabled, "offered": self.offered, "saved": self.saved,
            "builtin": self.id in PRESETS or self.id == "env",
        }


class Providers:
    def __init__(self, folder: Path | None = None):
        self.folder = folder or config_dir()

    @property
    def _file(self) -> Path:
        return self.folder / "providers.json"

    @property
    def _secrets(self) -> Path:
        return self.folder / "secrets.json"

    def _presets(self) -> dict:
        """The built-ins, adjusted by LLM_* from config.env or the environment."""
        presets = {key: dict(value) for key, value in PRESETS.items()}
        url, model = os.getenv("LLM_BASE_URL"), os.getenv("LLM_MODEL")
        if url:
            presets = {"env": {"name": "From config.env", "kind": "openai", "base_url": url,
                               "model": model or ""}, **presets}
        elif model:
            presets["ollama"]["model"] = model
        return presets

    def all(self) -> dict[str, Provider]:
        saved = _read_json(self._file).get("providers", {})
        secrets = _read_json(self._secrets)
        merged = self._presets()
        for key, entry in saved.items():
            if PROVIDER_ID.fullmatch(key) and isinstance(entry, dict):
                merged[key] = {**merged.get(key, {}), **entry}
        result = {}
        for key, entry in merged.items():
            try:
                base_url = check_url(entry.get("base_url"))
                if entry.get("kind") not in KINDS:
                    continue
            except ConfigError:
                continue
            stored = secrets.get(key) or {}
            secret = stored.get("key", "") if stored.get("origin") == origin(base_url) else ""
            # The key in the environment belongs to the address given with it.
            url = os.getenv("LLM_BASE_URL")
            if not secret and key == "env" and url and origin(url) == origin(base_url):
                secret = os.getenv("LLM_API_KEY", "")
            result[key] = Provider(
                # Earlier releases saved Ollama under a longer name.
                id=key, kind=entry["kind"],
                name=str(entry.get("name") or key).replace("Ollama (this computer)", "Ollama"),
                base_url=base_url, model=str(entry.get("model") or ""),
                off_machine=bool(entry.get("off_machine")), key=secret,
                enabled=entry.get("enabled") is not False,
                saved=key in saved,
            )
        return result

    def default(self) -> str:
        known = self.all()
        chosen = _read_json(self._file).get("default")
        for key in (chosen, "env", "ollama", *known):
            if key in known and known[key].offered:
                return key
        return "ollama"

    def get(self, key: str | None) -> Provider:
        known = self.all()
        return known.get(key) or known[self.default()]

    def save(self, key: str, fields: dict) -> Provider:
        if not PROVIDER_ID.fullmatch(key):
            raise ConfigError("The id may hold lowercase letters, digits and dashes")
        known = self.all()
        old = known.get(key)
        data = _read_json(self._file)
        entry = data.setdefault("providers", {}).setdefault(key, {})
        for name in ("name", "model"):
            if name in fields:
                value = fields[name]
                if not isinstance(value, str) or len(value) > 200:
                    raise ConfigError(f"{name} is too long")
                entry[name] = value.strip()
        if "kind" in fields or not old:
            kind = fields.get("kind", "openai")
            if kind not in KINDS:
                raise ConfigError("Unknown kind of provider")
            entry["kind"] = kind
        for name in ("off_machine", "enabled"):
            if name in fields:
                entry[name] = bool(fields[name])
        if "base_url" in fields or not old:
            entry["base_url"] = check_url(fields.get("base_url"))
        base_url = entry.get("base_url") or old.base_url
        secrets = _read_json(self._secrets)
        secret = fields.get("key")
        # Another model from the same service: its key, but only to the same address.
        source = known.get(fields.get("key_from"))
        if not secret and source and source.key and source.origin == origin(base_url):
            secret = source.key
        if secret:
            if not isinstance(secret, str) or len(secret) > 1000 or not secret.strip().isascii():
                raise ConfigError("That does not look like a key")
            secrets[key] = {"key": secret.strip(), "origin": origin(base_url)}
        elif fields.get("forget_key") or (
            key in secrets and secrets[key].get("origin") != origin(base_url)
        ):
            secrets.pop(key, None)
        _write_json(self._secrets, secrets)
        if fields.get("default"):
            data["default"] = key
        _write_json(self._file, data)
        return self.all()[key]

    def remove(self, key: str) -> None:
        """Delete a custom provider, or put a built-in one back as it was."""
        data = _read_json(self._file)
        data.get("providers", {}).pop(key, None)
        if data.get("default") == key:
            del data["default"]
        _write_json(self._file, data)
        secrets = _read_json(self._secrets)
        if secrets.pop(key, None) is not None:
            _write_json(self._secrets, secrets)


# What a new install starts with, as in mcp.example.json: a clock, which only reads.
DEFAULT_SERVERS = {"time": {"command": "uvx", "args": ["mcp-server-time==2026.12.25"]}}
RETIRED = ("allow", "confirm")  # the per-tool permission lists of earlier versions


class ToolServers:
    """Edit mcp.json. A server that runs a command can only be defined in the file:

    letting a web page say what to execute would hand it this computer.
    """

    def __init__(self, path: Path | None = None):
        self.path = path or mcp_path()

    def _data(self) -> dict:
        data = _read_json(self.path)
        if not isinstance(data.setdefault("mcpServers", {}), dict):
            raise ConfigError(f"{self.path.name} is not a settings file")
        return data

    def _token_file(self, name: str) -> Path:
        return self.path.parent / "tokens" / name

    def entry(self, name: str) -> dict:
        entry = self._data()["mcpServers"].get(name)
        if not isinstance(entry, dict):
            raise ConfigError("No such server")
        return entry

    def server(self, name: str):
        """The server as configured, ready to connect to."""
        return parse_server(name, self.entry(name))

    def add_default(self) -> bool:
        """Start a new install with the clock. A file that exists, even one with no
        servers left in it, or one named in MCP_CONFIG, is the owner's choice."""
        if self.path.exists() or os.getenv("MCP_CONFIG"):
            return False
        _write_json(self.path, {"mcpServers": DEFAULT_SERVERS})
        return True

    def migrate(self) -> list[str]:
        """Take the retired per-tool lists out of the file, keeping the original beside it.

        Returns the servers that had them. A file that cannot be read is left alone.
        An earlier version given the new file offers no tools.
        """
        if not self.path.exists():
            return []
        data = self._data()
        entries = {n: e for n, e in data["mcpServers"].items()
                   if isinstance(e, dict) and any(key in e for key in RETIRED)}
        if not entries:
            return []
        backup = self.path.with_name(f"{self.path.name}.before-tool-permissions")
        if not backup.exists():
            write_private(backup, self.path.read_text())
        for entry in entries.values():
            for key in RETIRED:
                entry.pop(key, None)
        _write_json(self.path, data)
        return list(entries)

    def list(self) -> list[dict]:
        result = []
        for name, entry in self._data()["mcpServers"].items():
            if not isinstance(entry, dict):
                continue
            token = entry.get("bearerTokenFile")
            result.append({
                "name": name,
                "url": entry.get("url"),
                # Not its arguments, which may hold a token written there by hand.
                "command": str(entry["command"]) if entry.get("command") else None,
                "enabled": not entry.get("disabled"),
                "oauth": entry.get("auth") == "oauth",
                "has_token": bool(
                    token and Path(os.path.expandvars(token)).expanduser().is_file()
                ) or bool(entry.get("headers")),
            })
        return result

    def save(self, name: str, fields: dict) -> None:
        if not SERVER_NAME.fullmatch(name):
            raise ConfigError("The name may hold letters, digits, dashes and underscores")
        data = self._data()
        new = name not in data["mcpServers"]
        entry = data["mcpServers"].setdefault(name, {})
        if fields.get("url") is not None:
            if entry.get("command"):
                raise ConfigError("This server runs a command; edit mcp.json to change it")
            url = fields["url"]
            if url != entry.get("url"):
                url = check_url(url)
                old = entry.get("url")
                if old and origin(old) != origin(url):
                    # Never send a sign-in to an address it was not given for.
                    entry.pop("headers", None)
                    entry.pop("bearerTokenFile", None)
                    entry.pop("auth", None)
                    self._token_file(name).unlink(missing_ok=True)
                entry["url"] = url
        elif new:
            raise ConfigError("Enter the server's address")
        if "enabled" in fields:
            if fields["enabled"]:
                entry.pop("disabled", None)
            else:
                entry["disabled"] = True
        token = fields.get("token")
        if token:
            if not entry.get("url"):
                raise ConfigError("Only a server with an address takes a token")
            if not isinstance(token, str) or len(token) > 4000 or not token.strip().isascii():
                raise ConfigError("That does not look like a token")
            write_private(self._token_file(name), token.strip() + "\n")
            entry["bearerTokenFile"] = str(self._token_file(name))
            entry.pop("auth", None)  # the pasted token replaces an OAuth sign-in
        elif fields.get("forget_token"):
            entry.pop("auth", None)
            entry.pop("bearerTokenFile", None)
            entry.pop("headers", None)
            self._token_file(name).unlink(missing_ok=True)
        _write_json(self.path, data)

    def signed_in_with_oauth(self, name: str, url: str) -> None:
        """Use the OAuth sign-in from now on, unless the address changed meanwhile."""
        data = self._data()
        entry = data["mcpServers"].get(name)
        if not isinstance(entry, dict) or entry.get("url") != url:
            raise ConfigError("The server changed while you were signing in")
        entry["auth"] = "oauth"
        entry.pop("headers", None)
        entry.pop("bearerTokenFile", None)
        self._token_file(name).unlink(missing_ok=True)
        _write_json(self.path, data)

    def remove(self, name: str) -> None:
        data = self._data()
        if data["mcpServers"].pop(name, None) is None:
            raise ConfigError("No such server")
        _write_json(self.path, data)
        if SERVER_NAME.fullmatch(name):
            self._token_file(name).unlink(missing_ok=True)
