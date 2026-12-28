"""Who may reach the server. One gate in front of every page, API and socket.

Without a password only this computer gets in. With one, every request needs a
signed-in session, wherever it comes from. Other websites are turned away either
way. The sign-in page lives here so nothing else has to be open to strangers.
"""

import asyncio
import html
import ipaddress
import os
from urllib.parse import parse_qs, urlsplit

from loguru import logger
from starlette.requests import cookie_parser
from starlette.responses import HTMLResponse, RedirectResponse, Response

from auth import SESSION_SECONDS, Auth, is_loopback
from mcp_config import LOOPBACK

CSP = (b"default-src 'self'; img-src 'self' data:; media-src 'self' blob:; "
       b"frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
HEADERS = [(b"content-security-policy", CSP), (b"cache-control", b"no-store"),
           (b"x-content-type-options", b"nosniff"),
           # Not "no-referrer": that makes browsers send "Origin: null" with our own forms.
           (b"referrer-policy", b"same-origin")]
FORWARDED = (b"x-forwarded-for", b"x-forwarded-host", b"forwarded", b"x-real-ip")
MAX_FORM = 4096
# The colours of client/src/style.css, which a stranger may not fetch.
STYLE = """body{margin:0;min-height:100dvh;display:grid;place-items:center;background:#0d101a;
color:#eceef7;font:16px/1.5 system-ui,sans-serif;color-scheme:dark}
form{width:min(20rem,90vw);display:grid;gap:12px}h1{font-size:1.1rem;margin:0}
input,button{font:inherit;color:inherit;border-radius:10px;min-height:44px;padding:8px 12px;
border:1px solid #5f678a;background:#121623}button{background:#5433ee;border-color:#5433ee;
color:#fff;cursor:pointer}button:hover{background:#4527d3}
:focus-visible{outline:2px solid #a996ff;outline-offset:2px}p{margin:0;color:#ff848a}"""
PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Sign in</title>
<link rel="stylesheet" href="/login.css"></head><body>
<form method="post" action="/login"><h1>Voice assistant</h1>{message}
<input name="username" autocomplete="username" autocapitalize="none" placeholder="Username"
 aria-label="Username" required>
<input name="password" type="password" autocomplete="current-password" placeholder="Password"
 aria-label="Password" required>
<button>Sign in</button></form></body></html>"""


def allowed_names() -> set[str]:
    return {n.strip().lower() for n in os.getenv("VOICE_HOSTS", "").split(",") if n.strip()}


def is_address(name: str) -> bool:
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        return False


def cookie_name(headers: dict) -> str:
    # Cookies are shared between ports, so two copies need two names.
    port = urlsplit(f"//{headers.get(b'host', b'').decode('latin-1')}").port
    return f"voice_session_{port or 'web'}"


def set_session(response: Response, scope, auth: Auth, version: str) -> None:
    """Sign this browser in: a cookie scripts can't read, marked Secure on https."""
    headers = dict(scope["headers"])
    address = (scope.get("client") or ("unknown",))[0]
    # A browser on https says so in Origin, even when a proxy ends the TLS.
    secure = scope.get("scheme") == "https" or headers.get(b"origin", b"").startswith(b"https://")
    response.set_cookie(cookie_name(headers), auth.sign_in(address, version),
                        max_age=SESSION_SECONDS, httponly=True,
                        samesite="lax",  # sent when a sign-in page sends the browser back
                        secure=secure)


def is_local(scope) -> bool:
    """A browser on this computer, using its localhost address, with no proxy between."""
    headers = dict(scope["headers"])
    host = headers.get(b"host", b"").decode("latin-1")
    return (is_loopback((scope.get("client") or ("",))[0])
            and (urlsplit(f"//{host}").hostname or "") in LOOPBACK
            and not any(h in headers for h in FORWARDED))


def is_https(scope) -> bool:
    """Encrypted from the browser. TLS ends here, or at a proxy listed in
    FORWARDED_ALLOW_IPS: only then does the scheme follow X-Forwarded-Proto."""
    origin = dict(scope["headers"]).get(b"origin")
    return scope.get("scheme") == "https" and (origin is None or origin.startswith(b"https://"))


class Guard:
    def __init__(self, app, auth: Auth, on_sign_out=None):
        self.app, self.auth, self.on_sign_out = app, auth, on_sign_out

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        scope["voice.auth"] = self.auth  # for the routes that ask for the password again

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                message = {**message, "headers": [*message["headers"], *HEADERS]}
            await send(message)

        out = send_with_headers if scope["type"] == "http" else send
        headers = dict(scope["headers"])

        async def refuse(response: Response):
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 1008})
            else:
                await response(scope, receive, send_with_headers)

        if not self.same_origin(headers):
            return await refuse(Response("Forbidden", status_code=403))
        if not self.auth.enabled:
            client = (scope.get("client") or ("",))[0]
            if not is_loopback(client) or any(h in headers for h in FORWARDED):
                return await refuse(Response(
                    "Set up a sign-in first: Settings, Access, on the computer running this", status_code=403))
            return await self.app(scope, receive, out)

        path, method = scope.get("path", ""), scope.get("method", "GET")
        if scope["type"] == "http":
            if path == "/login.css":
                return await refuse(Response(STYLE, media_type="text/css"))
            if path == "/login":
                return await refuse(await self.login(scope, receive, headers))
            if path == "/logout" and method == "POST":
                return await refuse(await self.logout(headers))
        if not self.auth.signed_in(self.token(headers)):
            if method == "GET" and path in ("/", "/client", "/client/"):
                return await refuse(RedirectResponse("/login", status_code=303))
            return await refuse(Response('{"detail": "Sign in"}', status_code=401,
                                         media_type="application/json"))
        await self.app(scope, receive, out)

    def same_origin(self, headers: dict) -> bool:
        host = headers.get(b"host", b"").decode("latin-1")
        try:
            parts = urlsplit(f"//{host}")
            name, _ = (parts.hostname or "").lower(), parts.port  # a bad port raises
        except ValueError:
            return False
        # A name we don't know could be another site's, pointed here (DNS rebinding).
        # An address can't be, but is only served once there is a password.
        known = name in LOOPBACK or (
            self.auth.enabled and (is_address(name) or name in allowed_names()
                                   or name in self.auth.network()["names"]))
        if not known:
            return False
        origin = headers.get(b"origin")
        if origin is None:
            return True
        try:
            return urlsplit(origin.decode("latin-1")).netloc == host
        except ValueError:
            return False

    def token(self, headers: dict) -> str | None:
        # Lenient on purpose: another app's odd cookie on this host must not hide ours.
        jar = cookie_parser(headers.get(b"cookie", b"").decode("latin-1"))
        return jar.get(cookie_name(headers))

    async def login(self, scope, receive, headers) -> Response:
        def page(message: str = "", status: int = 200) -> Response:
            note = f"<p role='alert'>{html.escape(message)}</p>" if message else ""
            host = headers.get(b"host", b"").decode("latin-1")
            name = urlsplit(f"//{host}").hostname or ""
            if scope.get("scheme") == "http" and is_address(name) and name not in LOOPBACK:
                note += "<p>Not encrypted: others on this network could read the password.</p>"
            return HTMLResponse(PAGE.replace("{message}", note), status_code=status)

        if scope["method"] != "POST":
            return page()
        body = b""
        while True:
            message = await receive()
            body += message.get("body", b"")
            if len(body) > MAX_FORM:
                return page("That was too long.", 413)
            if not message.get("more_body"):
                break
        address = (scope.get("client") or ("unknown",))[0]
        if wait := self.auth.wait_seconds(address):
            return page(f"Too many attempts. Try again in {wait // 60 + 1} minutes.", 429)
        form = parse_qs(body.decode("utf-8", "replace"))
        username, password = (form.get(k, [""])[0] for k in ("username", "password"))
        self.auth.failed(address)  # counted before hashing, so a burst can't slip through
        version = await asyncio.to_thread(self.auth.check_password, username, password[:1000])
        if not version:
            logger.warning(f"A sign-in from {address} failed")
            return page("That username or password is wrong.", 401)
        logger.info(f"Signed in from {address}")
        response = RedirectResponse("/client/", status_code=303)
        set_session(response, scope, self.auth, version)
        return response

    async def logout(self, headers) -> Response:
        token = self.token(headers)
        if self.auth.signed_in(token):
            self.auth.sign_out(token)
            if self.on_sign_out:
                await self.on_sign_out()  # end the voice connection too
        response = RedirectResponse("/login", status_code=303)
        response.delete_cookie(cookie_name(headers))
        return response
