"""One username and password, and the sessions signed in with them. Standard library only.

    scripts/password.sh set | remove | status

The password is stored as a salted scrypt hash and each session as a hash of its
token, in files only the owner can read. Setting a password signs everyone out.
"""

import getpass
import hashlib
import hmac
import ipaddress
import json
import secrets
import sys
import time
from pathlib import Path

from settings import config_dir, write_private

MIN_PASSWORD = 10
SESSION_SECONDS = 30 * 24 * 3600
SCRYPT = {"n": 2**15, "r": 8, "p": 1, "maxmem": 64 * 1024 * 1024}
ATTEMPTS, WINDOW = 5, 15 * 60  # failures per address before it must wait
ATTEMPTS_EVERYONE = 50  # and across all addresses, which may be spoofed


def is_loopback(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return address == "localhost"
    return (getattr(ip, "ipv4_mapped", None) or ip).is_loopback


def _hash(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, **SCRYPT)


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Auth:
    def __init__(self, folder: Path | None = None, clock=time.time):
        self.folder = folder or config_dir()
        self._clock = clock
        self._failures: dict[str, list[float]] = {}

    @property
    def _file(self) -> Path:
        return self.folder / "auth.json"

    @property
    def _sessions(self) -> Path:
        return self.folder / "sessions.json"

    @property
    def enabled(self) -> bool:
        """A damaged file still counts: better locked out than open."""
        return self._file.exists()

    def stamp(self) -> int:
        """Changes when the password does."""
        try:
            return self._file.stat().st_mtime_ns
        except OSError:
            return 0

    @property
    def username(self) -> str:
        try:
            return str(json.loads(self._file.read_text())["username"])
        except (OSError, ValueError, KeyError, TypeError):
            return ""

    # ---------- network ----------

    @property
    def _network(self) -> Path:
        return self.folder / "network.json"

    def network(self) -> dict:
        """Who may connect, as chosen in Settings. Nothing saved: this computer only."""
        try:
            saved = json.loads(self._network.read_text())
            return {"lan": saved.get("lan") is True,
                    "names": [str(n).lower() for n in saved.get("names", [])]}
        except (OSError, ValueError, AttributeError, TypeError):
            return {"lan": False, "names": []}

    def save_network(self, lan: bool, names: list[str]) -> None:
        write_private(self._network, json.dumps({"lan": lan, "names": names}))

    # ---------- password ----------

    def set_password(self, username: str, password: str) -> None:
        username = username.strip()
        username.encode()  # refuse text that could never be compared (a ValueError)
        if not username or len(username) > 100:
            raise ValueError("Enter a username")
        if len(password) < MIN_PASSWORD:
            raise ValueError(f"Use a password of at least {MIN_PASSWORD} characters")
        salt = secrets.token_bytes(16)
        self._sessions.unlink(missing_ok=True)
        write_private(self._file, json.dumps({
            "username": username, "salt": salt.hex(), "hash": _hash(password, salt).hex()}))

    def remove(self) -> None:
        # Network access goes too, or a later password would silently reopen it.
        self._network.unlink(missing_ok=True)
        self._sessions.unlink(missing_ok=True)
        self._file.unlink(missing_ok=True)

    def _salt(self) -> str:
        try:
            return str(json.loads(self._file.read_text())["salt"])
        except (OSError, ValueError, KeyError, TypeError):
            return ""

    def check_password(self, username: str, password: str) -> str:
        """The password's version if both are right, else ''. Pass it to sign_in."""
        try:
            saved = json.loads(self._file.read_text())
            salt, expected = bytes.fromhex(saved["salt"]), bytes.fromhex(saved["hash"])
            name, version = saved["username"], saved["salt"]
        except (OSError, ValueError, KeyError, TypeError):
            return ""
        # Hash whether or not the name is right, so timing does not tell.
        right = hmac.compare_digest(_hash(password, salt), expected)
        right = hmac.compare_digest(username.strip().encode(), name.encode()) and right
        return version if right else ""

    # ---------- guessing ----------

    def wait_seconds(self, address: str) -> int:
        """How long this address must wait before trying again, or 0."""
        now = self._clock()
        for key in list(self._failures):
            self._failures[key] = [t for t in self._failures[key] if now - t < WINDOW]
            if not self._failures[key]:
                del self._failures[key]
        mine = self._failures.get(address, [])
        # Strangers guessing from many addresses must not lock out the owner at home.
        everyone = [] if is_loopback(address) else sorted(
            t for times in self._failures.values() for t in times)
        if len(mine) >= ATTEMPTS:
            return int(mine[-ATTEMPTS] + WINDOW - now) + 1
        if len(everyone) >= ATTEMPTS_EVERYONE:
            return int(everyone[-ATTEMPTS_EVERYONE] + WINDOW - now) + 1
        return 0

    def succeeded(self, address: str) -> None:
        self._failures.pop(address, None)

    def failed(self, address: str) -> None:
        self._failures.setdefault(address, []).append(self._clock())

    # ---------- sessions ----------

    def _load(self) -> dict:
        try:
            sessions = json.loads(self._sessions.read_text())
            now, salt = self._clock(), self._salt()
            # One made with an earlier password is dead, however it got written.
            return {k: v for k, v in sessions.items() if v[0] > now and v[1] == salt}
        except (OSError, ValueError, AttributeError, TypeError, KeyError, IndexError):
            return {}

    def sign_in(self, address: str, version: str) -> str:
        self._failures.pop(address, None)
        token = secrets.token_urlsafe(32)
        sessions = self._load()
        sessions[_digest(token)] = [self._clock() + SESSION_SECONDS, version]
        write_private(self._sessions, json.dumps(sessions))
        return token

    def signed_in(self, token: str | None) -> bool:
        return bool(token) and self.enabled and _digest(token) in self._load()

    def sign_out(self, token: str | None) -> None:
        sessions = self._load()
        if token and sessions.pop(_digest(token), None) is not None:
            write_private(self._sessions, json.dumps(sessions))


def main(arguments: list[str]) -> int:
    auth = Auth()
    command = arguments[0] if arguments else ""
    if command == "status":
        print("A password is set." if auth.enabled else "No password: this computer only.")
        return 0
    if command == "remove":
        auth.remove()
        print("Password removed. Only this computer can use the page.")
        return 0
    if command != "set":
        print("Usage: scripts/password.sh set [--stdin] | remove | status")
        return 2
    try:
        if "--stdin" in arguments:  # two lines: username, password
            username, password = sys.stdin.readline().strip(), sys.stdin.readline().rstrip("\n")
        else:
            username = input("Username: ")
            password = getpass.getpass("Password: ")
            if password != getpass.getpass("Again: "):
                print("The passwords differ.")
                return 1
        auth.set_password(username, password)
    except (ValueError, EOFError, KeyboardInterrupt) as error:
        print(error or "Cancelled.")
        return 1
    print("Password set. Everyone has to sign in again.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
