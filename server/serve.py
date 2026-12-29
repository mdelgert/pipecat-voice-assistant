"""The HTTP app behind Uvicorn: only the routes the page needs to start a voice session.

Used instead of pipecat.runner.run, which calls itself a development runner and also
serves telephony, raw WebSockets and file transfer. The WebRTC work is Pipecat's
documented SmallWebRTCRequestHandler; the two URL shapes are the ones its browser
transport expects.
"""

import json
import uuid
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from fastapi.responses import RedirectResponse
from pipecat.runner.types import SmallWebRTCRunnerArguments
from pipecat.transports.smallwebrtc.connection import IceServer
from pipecat.transports.smallwebrtc.request_handler import (
    SmallWebRTCPatchRequest,
    SmallWebRTCRequest,
    SmallWebRTCRequestHandler,
)


def ice_servers(value: str) -> list[dict]:
    """PIPECAT_ICE_SERVERS: URLs with commas between, or a JSON object or array."""
    text = value.strip()
    if text.startswith(("[", "{")):
        found = json.loads(text)
        found = found if isinstance(found, list) else [found]
    else:
        found = [url.strip() for url in text.split(",") if url.strip()]
    servers = [{"urls": entry} if isinstance(entry, str) else entry for entry in found]
    for server in servers:
        if (not isinstance(server, dict) or not server.get("urls")
                or set(server) - {"urls", "username", "credential"}):
            raise ValueError("PIPECAT_ICE_SERVERS: each server needs urls, and may have "
                             "username and credential")
    return servers


def run(app, on_stop: Callable[[], Awaitable[None]], **options) -> None:
    """Serve until told to stop, ending the voice session first.

    Uvicorn waits for running requests and their background tasks, and a session is
    one: left alone it would wait until the page hung up, or stop.sh killed us.
    """
    class Server(uvicorn.Server):
        async def shutdown(self, sockets=None):
            await on_stop()
            await super().shutdown(sockets)

    Server(uvicorn.Config(app, **options)).run()


VERSION = (Path(__file__).resolve().parent.parent / "VERSION").read_text().strip()


def create_app(run_session: Callable[..., Awaitable[None]], ice: str = "") -> FastAPI:
    """run_session is given the runner arguments of each new WebRTC connection."""
    servers = ice_servers(ice)
    handler = SmallWebRTCRequestHandler(
        ice_servers=[IceServer(**server) for server in servers] or None)
    started: dict[str, object] = {}  # session id -> what /start was sent with it

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        yield
        await handler.close()

    app = FastAPI(title="Voice assistant", version=VERSION, lifespan=lifespan,
                  docs_url=None, redoc_url=None)  # both need a CDN

    async def run(args: SmallWebRTCRunnerArguments):
        try:
            await run_session(args)
        finally:
            started.pop(args.session_id, None)

    @app.get("/")
    async def root():
        return RedirectResponse("/client/")

    @app.post("/start")
    async def start(request: Request):
        try:
            body = (await request.json()).get("body", {})
        except (ValueError, AttributeError):
            body = {}
        session_id = str(uuid.uuid4())
        started[session_id] = body
        ice_config = {"iceConfig": {"iceServers": servers}} if servers else {}
        return {"sessionId": session_id, **ice_config}

    @app.post("/sessions/{session_id}/api/offer")
    async def offer(session_id: str, offer: SmallWebRTCRequest, tasks: BackgroundTasks):
        if session_id not in started:
            raise HTTPException(404, "Invalid or not-yet-ready session_id")
        offer.request_data = offer.request_data or started[session_id]

        async def connected(connection):
            tasks.add_task(run, SmallWebRTCRunnerArguments(
                webrtc_connection=connection, body=offer.request_data, session_id=session_id))

        return await handler.handle_web_request(offer, connected)

    @app.patch("/sessions/{session_id}/api/offer")
    async def candidates(session_id: str, patch: SmallWebRTCPatchRequest):
        if session_id not in started:
            raise HTTPException(404, "Invalid or not-yet-ready session_id")
        await handler.handle_patch_request(patch)
        return {"status": "success"}

    return app
