"""An MCP server behind a small OAuth sign-in, for tests: metadata, dynamic client
registration, an authorization page, and tokens with PKCE.

    oauth_mcp_server.py PORT [--no-registration] [--authorize-at ORIGIN] [--ask]

--authorize-at advertises the approval page at another origin, as a server that
other devices can reach does. The test then plays that browser against this one.
--ask shows a page with an Approve link; without it, approval is given at once.
"""

import base64
import hashlib
import html
import secrets
import sys
from urllib.parse import urlencode

import uvicorn
from mcp.server import MCPServer
from mcp.types import ToolAnnotations
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse

port = int(sys.argv[1])
BASE = f"http://127.0.0.1:{port}"
codes: dict[str, tuple[str, str]] = {}  # code -> PKCE challenge, redirect_uri
tokens: set[str] = set()

server = MCPServer("oauth-test", log_level="ERROR")


@server.tool(annotations=ToolAnnotations(read_only_hint=True))
def who_am_i() -> str:
    """Say who is signed in."""
    return "The test user."


mcp_app = server.streamable_http_app()
PUBLIC = sys.argv[sys.argv.index("--authorize-at") + 1] if "--authorize-at" in sys.argv else BASE


async def app(scope, receive, send):
    if scope["type"] != "http":
        return await mcp_app(scope, receive, send)
    request = Request(scope, receive)
    path = request.url.path

    async def answer(response):
        await response(scope, receive, send)

    if path.startswith("/.well-known/oauth-protected-resource"):
        return await answer(JSONResponse(
            {"resource": f"{BASE}/mcp", "authorization_servers": [BASE]}))
    if path == "/.well-known/oauth-authorization-server":
        metadata = {
            "issuer": BASE, "authorization_endpoint": f"{PUBLIC}/authorize",
            "token_endpoint": f"{BASE}/token", "registration_endpoint": f"{BASE}/register",
            "response_types_supported": ["code"], "code_challenge_methods_supported": ["S256"],
            "grant_types_supported": ["authorization_code", "refresh_token"],
            "token_endpoint_auth_methods_supported": ["none"],
            "authorization_response_iss_parameter_supported": True}
        if "--no-registration" in sys.argv:
            del metadata["registration_endpoint"]
        return await answer(JSONResponse(metadata))
    if path == "/register":
        body = await request.json()
        return await answer(JSONResponse(
            {**body, "client_id": "test-client", "token_endpoint_auth_method": "none"}, 201))
    if path == "/authorize":
        query = request.query_params
        code = secrets.token_urlsafe(16)
        codes[code] = (query["code_challenge"], query["redirect_uri"])
        back = urlencode({"code": code, "state": query["state"], "iss": BASE})
        target = f"{query['redirect_uri']}?{back}"
        if "--ask" in sys.argv:
            return await answer(HTMLResponse(f'<a id="approve" href="{html.escape(target)}">Approve</a>'))
        return await answer(RedirectResponse(target, 302))
    if path == "/token":
        form = await request.form()
        verifier = str(form.get("code_verifier", ""))
        challenge = base64.urlsafe_b64encode(
            hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        # The same verifier, and exactly the redirect URI the approval was for.
        if codes.pop(str(form.get("code")), None) != (challenge, form.get("redirect_uri")):
            return await answer(JSONResponse({"error": "invalid_grant"}, 400))
        token = secrets.token_urlsafe(24)
        tokens.add(token)
        return await answer(JSONResponse(
            {"access_token": token, "token_type": "Bearer", "expires_in": 3600}))
    given = request.headers.get("authorization", "")
    if given.removeprefix("Bearer ") not in tokens:
        hint = f'Bearer resource_metadata="{BASE}/.well-known/oauth-protected-resource/mcp"'
        return await answer(JSONResponse(
            {"error": "invalid_token"}, 401, headers={"www-authenticate": hint}))
    await mcp_app(scope, receive, send)


uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
