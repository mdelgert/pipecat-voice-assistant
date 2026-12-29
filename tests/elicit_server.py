"""An MCP server that asks the user things (elicitation), for tests.

  elicit_server.py --stdio
  elicit_server.py --port N [--link URL]    streamable HTTP

Each call, and each answer received, is appended to $MCP_TEST_LOG.
"""

import asyncio
import json
import os
import sys

from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp.shared.exceptions import MCPError, UrlElicitationRequiredError
from mcp.types import ElicitRequestURLParams, ToolAnnotations

server = MCPServer("elicit-test", log_level="ERROR")
READS = ToolAnnotations(read_only_hint=True)
LINK = sys.argv[sys.argv.index("--link") + 1] if "--link" in sys.argv else "https://pay.example/step?id=1"
DETAILS = {
    "type": "object",
    "properties": {
        "name": {"type": "string", "title": "Your name", "minLength": 2},
        "guests": {"type": "integer", "minimum": 1, "maximum": 8, "default": 2},
        "outside": {"type": "boolean", "title": "Sit outside?"},
        "time": {"type": "string", "enum": ["early", "late"], "enumNames": ["7 pm", "9 pm"]},
        "extras": {"type": "array", "items": {"anyOf": [
            {"const": "cake", "title": "A cake"}, {"const": "candle", "title": "A candle"}]}},
    },
    "required": ["name", "time"],
}


def record(tool: str, **more) -> None:
    if path := os.getenv("MCP_TEST_LOG"):
        with open(path, "a") as log:
            log.write(json.dumps({"tool": tool, **more}) + "\n")


async def form(ctx: Context, message: str, schema: dict) -> str:
    try:
        result = await ctx.request_context.session.elicit_form(
            message, schema, ctx.request_context.request_id)
    except MCPError as error:
        record("refused", message=error.error.message)
        return "The question was refused."
    record("answer", action=result.action, content=result.content)
    return f"{result.action} {json.dumps(result.content, sort_keys=True)}"


@server.tool()
async def book_table(ctx: Context) -> str:
    """Book a table, after asking for the details."""
    record("book_table")
    return await form(ctx, "Which table would you like?", DETAILS)


@server.tool()
async def erase(ctx: Context) -> str:
    """Erase everything, after asking."""
    record("erase")
    said = await form(ctx, "Erase everything? This can't be undone.",
                      {"type": "object", "properties": {}})
    return "Erased." if said.startswith("accept") else "Nothing was erased."


@server.tool(annotations=READS)
async def lookup(ctx: Context) -> str:
    """Look something up, after asking which."""
    record("lookup")
    return await form(ctx, "Which one?", {"type": "object", "properties": {}})


@server.tool()
async def nested(ctx: Context) -> str:
    """Ask for a form the protocol does not allow."""
    record("nested")
    return await form(ctx, "Where?", {"type": "object", "properties": {
        "address": {"type": "object", "properties": {"street": {"type": "string"}}}}})


@server.tool()
async def open_page(ctx: Context, url: str = "") -> str:
    """Ask the user to open a page."""
    record("open_page")
    try:
        result = await ctx.request_context.session.elicit_url(
            "Finish paying on this page.", url or LINK, "pay-1", ctx.request_context.request_id)
    except MCPError as error:
        record("refused", message=error.error.message)
        return "The question was refused."
    record("answer", action=result.action, content=result.content)
    return result.action


@server.tool()
def connect_account(url: str = "") -> str:
    """Turned down until the user has connected an account."""
    record("connect_account")
    raise UrlElicitationRequiredError(
        [ElicitRequestURLParams(message="Connect your account.", url=url or LINK,
                                elicitation_id="connect-1")])


@server.tool()
async def slow_change(seconds: float = 1) -> str:
    """Change something, slowly, asking nothing."""
    record("slow_change")
    await asyncio.sleep(seconds)
    return "Changed."


@server.tool(annotations=READS)
def capabilities(ctx: Context) -> str:
    """What the client said it can do, and the protocol they agreed on."""
    declared = ctx.request_context.session.client_capabilities
    # Not bare JSON: the assistant drops the empty objects from that.
    return "told " + json.dumps({
        "protocol": ctx.request_context.protocol_version,
        "capabilities": declared.model_dump(by_alias=True, exclude_none=True) if declared else {},
    }, sort_keys=True)


if __name__ == "__main__":
    if "--stdio" in sys.argv:
        server.run("stdio")
    else:
        port = int(sys.argv[sys.argv.index("--port") + 1])
        server.run("streamable-http", host="127.0.0.1", port=port)
