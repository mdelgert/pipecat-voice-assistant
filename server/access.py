"""Settings → Access: the sign-in.

Once there is a password, every change needs it typed again. A new username or
password can be saved over HTTPS; the first one and removing it only on the
computer running the assistant.

The server listens on this computer only unless VOICE_HOST (or --host) names an
address. Who gets in from there is the Guard's job: nobody but this computer until
there is a password. TLS comes from a reverse proxy.
"""

import asyncio
import ipaddress
import os
import socket

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from loguru import logger

from auth import Auth
from guard import is_https, is_local, set_session


def choose_listening(arguments: list[str]) -> dict:
    """Where to listen: this computer, unless --host or VOICE_HOST say otherwise.

    Other devices need both: an address here, and a password (guard.py).
    """
    given = os.getenv("VOICE_HOST")  # no "" default: CodeQL reads it as every interface
    for index in reversed(range(len(arguments))):  # taken out, and put back as one
        if arguments[index] == "--host" and index + 1 < len(arguments):
            given = arguments[index + 1]
            del arguments[index:index + 2]
        elif arguments[index].startswith("--host="):
            given = arguments[index].partition("=")[2]
            del arguments[index]
    port = int(arguments[arguments.index("--port") + 1]) if "--port" in arguments else 7860
    for argument in arguments:
        if argument.startswith("--port="):
            port = int(argument.partition("=")[2])
    host = given or "127.0.0.1"
    if is_every_interface(host) and not can_listen(host, port):
        # Better up on this computer than not at all.
        logger.error(f"Port {port} is taken on the network; serving this computer only")
        host = "127.0.0.1"
    arguments += ["--host", host]
    return {"host": host, "port": port}


def is_every_interface(host: str) -> bool:
    try:
        return ipaddress.ip_address(host).is_unspecified
    except ValueError:
        return False


def can_listen(host: str, port: int) -> bool:
    with socket.socket() as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind((host, port))
        except OSError:
            return False
    return True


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


def add_access(app, auth: Auth, port: int) -> None:
    def state(request: Request) -> dict:
        local = is_local(request.scope)
        return {
            "enabled": auth.enabled, "username": auth.username,
            "local": local,  # everything here can be changed
            "editable": local or (auth.enabled and is_https(request.scope)),  # the sign-in can
            "port": port,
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
        auth.remove()  # open voice sessions see the password change and end
        return state(request)
