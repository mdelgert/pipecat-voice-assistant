"""Settings → Access: the sign-in and who on the network may connect.

Once there is a password, every change needs it typed again. A new username or
password can be saved over HTTPS; the first one, removing it and network access
only on the computer running the assistant. Opening to the network needs a
sign-in first and restarts the server, which is what changes where it listens.
"""

import asyncio
import re
import secrets
import socket

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

from auth import Auth
from guard import is_https, is_local, set_session

HOSTNAME = re.compile(r"(?=.{1,253}$)[a-z0-9-]+(\.[a-z0-9-]+)*")


def lan_address() -> str:
    """This computer's address on its usual network. Sends nothing."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("192.0.2.1", 9))  # a documentation address: only picks a route
            return probe.getsockname()[0]
    except OSError:
        return ""


async def reauthenticate(request: Request, auth: Auth, current) -> None:
    """The password again, counted against the same limit as signing in."""
    client = request.client.host if request.client else "unknown"
    if wait := auth.wait_seconds(client):
        raise HTTPException(429, f"Too many attempts. Try again in {wait // 60 + 1} minutes")
    current = str(current or "")[:1000]
    if not current:
        raise HTTPException(400, "Enter your current password")
    auth.failed(client)  # before hashing, so a burst can't slip through
    if not await asyncio.to_thread(auth.check_password, auth.username, current):
        raise HTTPException(400, "The current password is wrong")
    auth.succeeded(client)


def add_access(app, auth: Auth, listening: dict, restart) -> None:
    """listening: {"lan": bool, "port": int, "fixed": bool} for this run."""
    pending: set[asyncio.Task] = set()
    started = secrets.token_hex(4)  # tells the page that a restart has happened

    def state(request: Request, **more) -> dict:
        saved = auth.network()
        address = lan_address()
        local = is_local(request.scope)
        return {
            "enabled": auth.enabled, "username": auth.username,
            "local": local,  # everything here can be changed
            "editable": local or (auth.enabled and is_https(request.scope)),  # the sign-in can
            "lan": saved["lan"], "names": saved["names"],
            "listening": listening["lan"], "fixed": listening["fixed"], "port": listening["port"],
            "address": f"http://{address}:{listening['port']}/client/" if address else "",
            "started": started,
            **more,
        }

    async def change(request: Request, remote: bool = False) -> dict:
        """The body of a change. remote: also allowed from elsewhere, over HTTPS."""
        if not is_local(request.scope):
            if not remote:
                raise HTTPException(403, "Change this on the computer running the assistant")
            if not (auth.enabled and is_https(request.scope)):
                raise HTTPException(403, "Change this over https, or on the computer running "
                                         "the assistant")
        if request.headers.get("content-type", "").split(";")[0] != "application/json":
            raise HTTPException(415)
        try:
            body = await request.json()
            assert isinstance(body, dict)
        except (ValueError, AssertionError):
            raise HTTPException(400) from None
        if auth.enabled:
            await reauthenticate(request, auth, body.get("current"))
        return body

    def apply() -> bool:
        """Restart if the saved choice is not how we are listening now."""
        if listening["fixed"] or (auth.network()["lan"] and auth.enabled) == listening["lan"]:
            return False
        task = asyncio.create_task(restart())
        pending.add(task)
        return True

    @app.get("/api/access")
    async def read(request: Request):
        return state(request)

    @app.put("/api/access/password")
    async def set_password(request: Request):
        body = await change(request, remote=True)
        username, password = str(body.get("username") or ""), str(body.get("password") or "")
        try:
            await asyncio.to_thread(auth.set_password, username, password[:1000])
        except ValueError as error:
            raise HTTPException(400, str(error)) from None
        # Everyone was signed out, this page too; keep it in.
        version = await asyncio.to_thread(auth.check_password, auth.username, password[:1000])
        response = JSONResponse(state(request))
        set_session(response, request.scope, auth, version)
        return response

    @app.delete("/api/access/password")
    async def remove_password(request: Request):
        await change(request)
        auth.remove()  # and with it any network access
        return state(request, restarting=apply())

    @app.put("/api/access/network")
    async def set_network(request: Request):
        body = await change(request)
        if not auth.enabled:
            raise HTTPException(400, "Set a username and password first")
        lan, names = body.get("lan") is True, body.get("names", [])
        if not isinstance(names, list) or len(names) > 10:
            raise HTTPException(400, "Too many names")
        names = [str(n).strip().lower() for n in names if str(n).strip()]
        if bad := [n for n in names if not HOSTNAME.fullmatch(n)]:
            raise HTTPException(400, f"{bad[0][:60]} is not a host name (no https://, no port)")
        auth.save_network(lan, names)
        return state(request, restarting=apply())
