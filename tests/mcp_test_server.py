"""A small MCP server that is not T3, for tests: notes, a slow tool, a delete.

  mcp_test_server.py --stdio
  MCP_TEST_TOKEN=... mcp_test_server.py --port N    streamable HTTP, bearer token
--host-name NAME also answers to that name, as a server on another computer does.
Every call is appended to $MCP_TEST_LOG, so a test can prove what did not run.
"""

import asyncio
import json
import os
import sys

import uvicorn
from mcp.server import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from mcp.shared.exceptions import MCPError
from mcp.types import INVALID_REQUEST, ToolAnnotations

server = MCPServer("notes-test", log_level="ERROR")
READS = ToolAnnotations(read_only_hint=True)
NOTES = {"shopping": "milk and eggs", "garage": "the code is on the fridge"}


def record(tool: str, **arguments) -> None:
    if path := os.getenv("MCP_TEST_LOG"):
        with open(path, "a") as log:
            log.write(json.dumps({"tool": tool, **arguments}) + "\n")


@server.tool(annotations=READS)
def list_notes() -> str:
    """List the names of the saved notes."""
    record("list_notes")
    return ", ".join(NOTES)


@server.tool(annotations=READS)
def read_note(name: str) -> str:
    """Read one saved note by name."""
    record("read_note", name=name)
    return NOTES.get(name, "No such note.")


@server.tool(annotations=ToolAnnotations(destructive_hint=True))
def delete_note(name: str) -> str:
    """Delete a saved note by name."""
    record("delete_note", name=name)
    return f"Deleted {name}." if NOTES.pop(name, None) else "No such note."


@server.tool(annotations=READS)
async def slow_report(seconds: float = 3) -> str:
    """Build the slow daily report."""
    record("slow_report", seconds=seconds)
    await asyncio.sleep(seconds)
    return "The report is ready: everything is fine."


@server.tool()
async def slow_write(seconds: float = 1) -> str:
    """Change something, slowly."""
    record("slow_write_started")
    await asyncio.sleep(seconds)
    record("slow_write_finished")
    return "Written."


@server.tool(annotations=READS)
def long_text() -> str:
    """Return a very long text."""
    return "word " * 5000


@server.tool()
def secret_admin() -> str:
    """A tool that declares nothing about itself."""
    record("secret_admin")
    return "should not happen"


@server.tool()
def say_nothing() -> str:
    """Change something and answer with nothing."""
    record("say_nothing")
    return ""


@server.tool()
def refuse() -> str:
    """Always says no."""
    record("refuse")
    raise ValueError("That is not allowed.")


@server.tool()
def not_for_you() -> str:
    """The server's permissions say no, as a protocol error."""
    raise MCPError(INVALID_REQUEST, "Permission denied.")


@server.tool()
def forbidden() -> str:
    """The server's permissions say no, as HTTP 403 (see deny_forbidden)."""
    record("forbidden")
    return "should not happen"


@server.tool(name="notes.export")
def export() -> str:
    """Has a name that a model service would reject."""
    return "no"


def deny_forbidden(app):
    async def guarded(scope, receive, send):
        if scope["type"] != "http" or scope["method"] != "POST":
            return await app(scope, receive, send)
        seen, body = [], b""
        while True:
            message = await receive()
            seen.append(message)
            body += message.get("body", b"")
            if not message.get("more_body"):
                break
        if b'"tools/call"' in body and b'"forbidden"' in body:
            await send({"type": "http.response.start", "status": 403, "headers": []})
            await send({"type": "http.response.body", "body": b""})
            return

        async def replay():
            return seen.pop(0) if seen else await receive()

        await app(scope, replay, send)

    return guarded


def with_token(app, token: str):
    async def guarded(scope, receive, send):
        if scope["type"] == "http":
            if dict(scope["headers"]).get(b"authorization") != f"Bearer {token}".encode():
                await send({"type": "http.response.start", "status": 401, "headers": []})
                await send({"type": "http.response.body", "body": b""})
                return
        await app(scope, receive, send)

    return guarded


if __name__ == "__main__":
    if "--stdio" in sys.argv:
        server.run("stdio")
    else:
        port = int(sys.argv[sys.argv.index("--port") + 1])
        name = sys.argv[sys.argv.index("--host-name") + 1] if "--host-name" in sys.argv else None
        allowed = TransportSecuritySettings(allowed_hosts=[f"{name}:*"]) if name else None
        app = deny_forbidden(server.streamable_http_app(transport_security=allowed))
        token = os.environ["MCP_TEST_TOKEN"]
        app = with_token(app, token) if token else app
        uvicorn.run(app, host="127.0.0.1", port=port, log_level="error")  # "": no sign-in
