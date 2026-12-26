"""The page and its API: chats, providers, tool servers and voices.

guard.py decides who gets this far. No GPU or model is needed to import this.
"""

from fastapi import HTTPException, Request, Response
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from llm import test_provider
from mcp_config import ConfigError
from mcp_tools import discover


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


def add_api(app, store, providers, servers) -> None:
    @app.exception_handler(ConfigError)
    async def refused(request, error):
        return JSONResponse({"detail": str(error)}, status_code=400)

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
        providers.save(key, await _body(request))
        return listing()

    @app.delete("/api/providers/{key}")
    async def remove_provider(key: str):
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

    @app.put("/api/tools/{name}")
    async def save_server(name: str, request: Request):
        servers.save(name, await _body(request))
        return await list_servers()

    @app.delete("/api/tools/{name}")
    async def remove_server(name: str):
        servers.remove(name)
        return await list_servers()

    @app.post("/api/tools/{name}/test")
    async def check_server(name: str, request: Request):
        await _body(request)
        tools, problem = await discover(servers.server(name))
        return {"tools": tools, "problem": problem}


def add_page(app, folder, voices: list[str], default: str, idle: int, preview, auth) -> None:
    """Serve our web client and the voice list.

    Must run before the Pipecat runner's main(): the first route that matches
    wins, so our /client replaces the runner's prebuilt one.
    """

    @app.get("/api/voices")
    async def list_voices():
        return {"voices": voices, "default": default, "idleSeconds": idle,
                "signedIn": auth.enabled}

    @app.get("/api/voices/{voice}/preview")
    async def voice_preview(voice: str):
        if voice not in voices:
            raise HTTPException(404)
        return Response(await preview(voice), media_type="audio/wav")

    if not (folder / "index.html").is_file():
        raise SystemExit("Web client not built: run scripts/build_client.sh")
    app.mount("/client", StaticFiles(directory=folder, html=True))
