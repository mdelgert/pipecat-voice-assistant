"""The page and its API: chats, providers, tool servers and voices.

guard.py decides who gets this far. No GPU or model is needed to import this.
"""

import hashlib
import html
import os
import subprocess
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import HTTPException, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from access import reauthenticate
from guard import cookie_name, is_https, is_local
from instructions import Instructions
from llm import test_provider
from mcp_config import LOOPBACK, ConfigError
from mcp_tools import discover, probe


def app_version(root: Path = Path(__file__).resolve().parent.parent) -> str:
    """The release, and the commit: from a git checkout, or written into the image."""
    release = (root / "VERSION").read_text().strip()
    if not (root / ".git").exists():  # a container, or a copy of the files
        built = os.getenv("VOICE_COMMIT", "")[:7]
        return f"{release} ({built})" if built else release
    try:
        commit = subprocess.run(["git", "-C", str(root), "rev-parse", "--short", "HEAD"],
                                capture_output=True, text=True, timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return release
    return f"{release} ({commit})" if commit else release


async def _body(request: Request) -> dict:
    if request.headers.get("content-type", "").split(";")[0] != "application/json":
        raise HTTPException(415)
    try:
        body = await request.json()
    except ValueError:
        raise HTTPException(400) from None
    if not isinstance(body, dict):
        raise HTTPException(400)
    return body


async def _protect(request: Request, body: dict | None = None, command: bool = False,
                   what: str = "MCP servers") -> None:
    """Before an MCP server, its sign-in, a model or the instructions change. On this
    computer the session is enough; from anywhere else it takes HTTPS and the password
    again, and a server that runs a command here is left alone."""
    auth = request.scope.get("voice.auth")  # set by guard.py
    if not auth or not auth.enabled or is_local(request.scope):
        return  # without a password, guard.py lets only this computer in
    if not is_https(request.scope):
        raise HTTPException(403, f"Change {what} over https, or on the computer running "
                                 "the assistant")
    if command:
        raise HTTPException(403, "This server runs a command; change it on the computer "
                                 "running the assistant")
    body = await _body(request) if body is None else body
    await reauthenticate(request, auth, body.get("current"))


def _session_id(request: Request) -> str:
    """Which browser this is, so only the one that started a sign-in can finish it."""
    headers = dict(request.scope["headers"])
    jar = request.cookies.get(cookie_name(headers), "local")
    return hashlib.sha256(jar.encode()).hexdigest()


def add_api(app, store, providers, servers, instructions=None, oauth=None) -> None:
    instructions = instructions or Instructions(providers.folder)

    @app.exception_handler(ConfigError)
    async def refused(request, error):
        return JSONResponse({"detail": error.message}, status_code=400)

    def found(chat_id: str) -> dict:
        chat = store.chat(chat_id)
        if not chat:
            raise HTTPException(404)
        return chat

    @app.get("/api/chats")
    async def chats():
        return {"chats": store.chats()}

    @app.get("/api/chats/{chat_id}")
    async def chat(chat_id: str):
        return {**found(chat_id), "messages": store.messages(chat_id)}

    @app.patch("/api/chats/{chat_id}")
    async def rename(chat_id: str, request: Request):
        title = (await _body(request)).get("title")
        if not isinstance(title, str) or not title.strip():
            raise HTTPException(400)
        found(chat_id)
        store.rename(chat_id, title)
        return found(chat_id)

    @app.delete("/api/chats/{chat_id}")
    async def delete(chat_id: str):
        if not store.delete(chat_id):
            raise HTTPException(404)
        return {}

    def listing() -> dict:
        return {"default": providers.default(),
                "providers": [p.public() for p in providers.all().values()]}

    @app.get("/api/providers")
    async def list_providers():
        return listing()

    @app.put("/api/providers/{key}")
    async def save_provider(key: str, request: Request):
        fields = await _body(request)
        await _protect(request, fields, what="models")
        providers.save(key, fields)
        return listing()

    @app.delete("/api/providers/{key}")
    async def remove_provider(key: str, request: Request):
        await _protect(request, what="models")
        providers.remove(key)
        return listing()

    @app.post("/api/providers/{key}/test")
    async def check_provider(key: str, request: Request):
        await _body(request)
        known = providers.all()
        if key not in known:
            raise HTTPException(404)
        return await test_provider(known[key])

    @app.get("/api/tools")
    async def list_servers():
        return {"servers": servers.list(), "file": str(servers.path)}

    def address(name: str) -> str | None:
        """The address its tokens are kept under, with any ${VAR} filled in."""
        try:
            return servers.server(name).url
        except ConfigError:
            return None

    async def forget_oauth(name: str, url: str | None):
        """Delete tokens this server stops using, unless another one shares them."""
        shared = any(s["oauth"] and s["name"] != name and address(s["name"]) == url
                     for s in servers.list())
        if oauth and url and not shared:
            await oauth.forget(url)

    def runs_command(name: str) -> bool:
        return any(s["name"] == name and s["command"] for s in servers.list())

    def uses_oauth(name: str) -> bool:
        return any(s["name"] == name and s["oauth"] for s in servers.list())

    @app.put("/api/tools/{name}")
    async def save_server(name: str, request: Request):
        fields = await _body(request)
        await _protect(request, fields, runs_command(name))
        old = address(name) if uses_oauth(name) else None
        servers.save(name, fields)
        if old and (not uses_oauth(name) or address(name) != old):
            await forget_oauth(name, old)
        return await list_servers()

    @app.delete("/api/tools/{name}")
    async def remove_server(name: str, request: Request):
        await _protect(request, command=runs_command(name))
        old = address(name) if uses_oauth(name) else None
        servers.remove(name)
        await forget_oauth(name, old)
        return await list_servers()

    @app.post("/api/tools/{name}/test")
    async def check_server(name: str, request: Request):
        await _body(request)
        server = servers.server(name)
        status = await probe(server, oauth)
        tools, problem = await discover(server, oauth)
        if not problem and status["state"] == "command":
            status = {"state": "connected", "detail": "Running on this computer"}
        return {"tools": tools, "problem": problem, "status": status}

    @app.get("/api/tools/{name}/status")
    async def server_status(name: str):
        try:
            server = servers.server(name)
        except ConfigError as error:
            return {"status": {"state": "error", "detail": error.message}}
        return {"status": await probe(server, oauth)}

    @app.post("/api/tools/{name}/signin")
    async def sign_in(name: str, request: Request):
        await _protect(request, await _body(request))
        server = servers.server(name)
        origin = request.headers.get("origin")  # guard.py checked it names this page
        if not oauth or not server.url or not origin:
            raise ConfigError("This server has no sign-in page")
        here = is_local(request.scope)
        if not here and not is_https(request.scope):
            raise ConfigError("Sign in over https, or on the computer running the assistant.")
        url = await oauth.start(server.url, origin, _session_id(request),
                                {"server": name, "url": servers.entry(name)["url"]})
        if not here and urlsplit(url).hostname in LOOPBACK:
            port = (request.scope.get("server") or ("", ""))[1]
            raise ConfigError(
                "This server signs you in on the computer running the assistant. Open "
                f"http://127.0.0.1:{port}/client/ in a browser there and sign in; "
                "your other devices then use that sign-in.")
        return {"url": url}

    @app.get("/api/oauth/{issuer}/callback")
    async def signed_in(issuer: str, request: Request):
        try:
            if not oauth:
                raise ConfigError("Sign-in is not available")
            data = await oauth.finish(str(request.url), _session_id(request))
            servers.signed_in_with_oauth(data["server"], data["url"])
        except ConfigError as error:
            return HTMLResponse(f"<p>{html.escape(error.message)}</p>"
                                "<p><a href='/client/'>Back to the assistant</a></p>", 400)
        return RedirectResponse("/client/?settings=tool-servers", status_code=303)

    @app.get("/api/instructions")
    async def list_instructions():
        return instructions.listing()

    @app.put("/api/instructions")
    async def save_instructions(request: Request):
        fields = await _body(request)
        await _protect(request, fields, what="instructions")
        instructions.save(fields)
        return instructions.listing()

    @app.delete("/api/instructions")
    async def reset_instructions(request: Request):
        await _protect(request, what="instructions")
        instructions.reset()
        return instructions.listing()


DOCS_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>API documentation</title><link rel="icon" href="client/icon.png">
<link rel="stylesheet" href="client/swagger-ui.css"></head><body><div id="swagger-ui"></div>
<script src="client/swagger-ui-bundle.js"></script><script src="client/docs.js"></script>
</body></html>"""


def add_docs(app) -> None:
    """Replace FastAPI's /docs, which needs a CDN and an inline script, with our own.

    The runner creates the app, so its route exists already. Guard covers this one too.
    """
    taken = ("/docs", "/docs/oauth2-redirect")  # the API has no OAuth2 to return from
    app.router.routes[:] = [r for r in app.router.routes if getattr(r, "path", None) not in taken]

    @app.get("/docs", include_in_schema=False)
    async def docs():
        return HTMLResponse(DOCS_PAGE)


def add_page(app, folder, voices: list[str], default: str, idle: int, preview, auth) -> None:
    """Serve our web client and the voice list."""

    add_docs(app)
    version = app_version()  # what is running, not what was pulled since

    @app.get("/api/voices")
    async def list_voices():
        return {"voices": voices, "default": default, "idleSeconds": idle, "version": version,
                "signedIn": auth.enabled, "username": auth.username if auth.enabled else ""}

    @app.get("/api/voices/{voice}/preview")
    async def voice_preview(voice: str):
        if voice not in voices:
            raise HTTPException(404)
        return Response(await preview(voice), media_type="audio/wav")

    if not (folder / "index.html").is_file():
        raise SystemExit("Web client not built: run scripts/build_client.sh")
    app.mount("/client", StaticFiles(directory=folder, html=True))
