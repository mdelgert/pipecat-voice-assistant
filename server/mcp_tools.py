"""Connect the configured MCP servers with Pipecat's MCPClient and gate their tools.

One connection per server per voice session. A server that fails only loses its
own tools. Tool arguments and results are never logged or sent to the page,
apart from the arguments shown in a confirmation question.
"""

import asyncio
import dataclasses
import time
from urllib.parse import urlsplit

import httpx2
from loguru import logger
from mcp import StdioServerParameters
from mcp.client.session_group import StreamableHttpParameters
from pipecat.adapters.llm.schemas.direct_function import tool_options
from pipecat.adapters.llm.schemas.function_schema import FunctionSchema
from pipecat.services.mcp_service import MCPClient

from mcp_config import ConfigError, Confirmations, Server, SignInUnreachable, clip

CONNECT_TIMEOUT = 15
MAX_DESCRIPTION = 700  # long descriptions cost a small model time and context

DECLINED = "The user did not approve this, so nothing was done. Do not try again unless asked."
TIMED_OUT = "No answer in time. It may still be running or have happened; do not repeat it."
UNKNOWN = "The connection failed. It may or may not have happened. Do not repeat it; check first."
FAILED = "The tool could not be called."
WRITE_GRACE = 30  # how long a closing session waits for an approved change to finish

# Pipecat's MCPClient hands errors to the model as ordinary results.
CLIENT_ERROR = ("Error calling MCP tool ", "Sorry, could not call the MCP tool")
STALE_SESSION = ("Session not found", "Session terminated")


PROTOCOL = "2025-06-18"
HELLO = {
    "jsonrpc": "2.0", "id": 1, "method": "initialize",
    "params": {"protocolVersion": PROTOCOL, "capabilities": {},
               "clientInfo": {"name": "voice-assistant", "version": "2"}},
}


class NotSignedIn(ConfigError):
    pass


async def headers_for(server: Server, oauth) -> dict[str, str]:
    if not server.url:
        return {}
    headers = server.request_headers()
    if server.oauth:
        token = await oauth.token(server.url) if oauth else ""
        if not token:
            raise NotSignedIn(f"{server.name}: not signed in")
        headers["authorization"] = f"Bearer {token}"
    return headers


def _client(server: Server, headers: dict, everything: bool = False) -> MCPClient:
    if server.url:
        params = StreamableHttpParameters(url=server.url, headers=headers)
    else:
        params = StdioServerParameters(
            command=server.command, args=server.args, env=server.env or None
        )
    return MCPClient(
        server_params=params,
        tools_filter=None if everything else server.tools,  # None: list them all
        tools_arguments=server.arguments,
    )


async def probe(server: Server, oauth=None) -> dict:
    """What the server wants from us: nothing, the sign-in we have, or one we lack.

    Says hello and runs nothing. `state` is connected, token, oauth, unreachable,
    error or command (a local program, which only a test can check).
    """
    def answer(state: str, detail: str) -> dict:
        return {"state": state, "detail": detail}

    if not server.url:
        return answer("command", "Runs on this computer; test it to check")
    try:
        headers = await headers_for(server, oauth)
    except SignInUnreachable:
        return answer("unreachable", "Could not reach its sign-in service")
    except NotSignedIn:
        return answer("oauth", "Sign in needed (OAuth)")
    except ConfigError:
        return answer("token", "Sign in needed: the token is missing")
    signed = any(k.lower() == "authorization" for k in headers)
    try:
        async with httpx2.AsyncClient(trust_env=False, timeout=8) as http:
            accept = {"accept": "application/json, text/event-stream"}
            # Streamed: an answer may be an event stream that never ends.
            async with http.stream("POST", server.url, headers={**headers, **accept},
                                   json=HELLO) as response:
                status = response.status_code
                challenge = response.headers.get("www-authenticate", "")
                session = response.headers.get("mcp-session-id")
            if session:
                await http.delete(server.url, headers={**headers, "mcp-session-id": session})
            if status < 300:
                if server.oauth:
                    return answer("connected", "Connected, signed in with OAuth")
                return answer("connected", "Connected, signed in" if signed
                              else "Connected, no sign-in needed")
            if status not in (401, 403):
                return answer("error", f"The address answered HTTP {status}; is it an MCP server?")
            if server.oauth or "resource_metadata" in challenge or await _offers_oauth(
                    http, server.url):
                return answer("oauth", "Sign in needed (OAuth)")
            return answer("token", "The token was refused" if signed else "Sign in needed: a token")
    except httpx2.HTTPError:
        return answer("unreachable", "Could not reach the address")


async def _offers_oauth(http, url: str) -> bool:
    parts = urlsplit(url)
    base = f"{parts.scheme}://{parts.netloc}"
    for path in (f"/.well-known/oauth-protected-resource{parts.path}",
                 "/.well-known/oauth-protected-resource",
                 "/.well-known/oauth-authorization-server"):
        response = await http.get(base + path)
        if response.status_code == 200 and response.headers.get("content-type", "").startswith(
                "application/json"):
            return True
    return False


async def discover(server: Server, oauth=None) -> tuple[list[dict], str]:
    """Every tool a server offers, for choosing permissions. Runs none of them."""
    client = None
    try:
        client = _client(server, await headers_for(server, oauth), everything=True)
        schema = await asyncio.wait_for(client.tools(), CONNECT_TIMEOUT)
        return [
            {"name": t.name, "description": (t.description or "")[:300]}
            for t in schema.standard_tools
        ], ""
    except ConfigError as error:
        return [], str(error)
    except Exception as error:
        logger.error(f"MCP {server.name}: {type(error).__name__}")
        refused = server.url and await _refused(server, oauth)
        return [], "sign-in refused" if refused else "could not connect"
    finally:
        if client:
            try:
                await client.close()
            except Exception as error:
                logger.warning(f"MCP close: {type(error).__name__}")


async def _refused(server: Server, oauth) -> bool:
    """Whether the server turns our credentials away. The SDK's error doesn't say."""
    try:
        async with httpx2.AsyncClient(trust_env=False, timeout=5) as http:
            headers = await headers_for(server, oauth)
            response = await http.post(server.url, headers=headers, json={})
    except (httpx2.HTTPError, ConfigError):
        return False
    return response.status_code in (401, 403)


def _gate(server: Server, tool: FunctionSchema, confirmations, emit, reconnect, writes: set,
          renewed):
    """The tool's handler, behind its rules.

    An approved change runs in its own task: nothing that happens here (a closed
    page, a timeout) cancels it on the server half done. It is never retried.
    """
    call, needs_click = tool.handler, tool.name in server.confirm
    exposed = server.parameters.get(tool.name)

    # A change that was approved is not abandoned because someone speaks: it carries
    # on and its result arrives later.
    @tool_options(cancel_on_interruption=not needs_click)
    async def handler(params):
        arguments = dict(params.arguments or {})
        if exposed is not None:
            keep = {*exposed, *tool.required}
            arguments = {k: v for k, v in arguments.items() if k in keep}

        async def report(status: str):
            logger.info(f"Tool {server.name}/{tool.name}: {status}")
            # Argument names only: values and results stay out of the record.
            await emit({"type": "tool", "call": params.tool_call_id, "server": server.name,
                        "tool": tool.name, "status": status, "fields": sorted(arguments)})

        if needs_click:
            await report("waiting for approval")
            try:
                approved = await confirmations.ask(server.name, tool.name, arguments)
            except asyncio.CancelledError:
                await report("cancelled")
                raise
            if not approved:
                await report("declined")
                await params.result_callback(DECLINED)
                return

        async def once() -> str:
            results = []

            async def collect(result, **kwargs):
                results.append(result)

            await call(dataclasses.replace(params, arguments=arguments, result_callback=collect))
            return str(results[-1]) if results else ""

        async def run() -> tuple[str, str]:
            text = await once()
            if text.startswith(CLIENT_ERROR) and (
                    any(s in text for s in STALE_SESSION) or await renewed()):
                await reconnect()  # restarted, or its sign-in had expired
                if not needs_click:
                    text = await once()
            if text.startswith(CLIENT_ERROR):
                return (UNKNOWN if needs_click else FAILED), "failed"
            return clip(text), "finished"

        started = time.monotonic()
        abandoned = False  # nobody is waiting for the answer any more

        def took(status: str) -> str:
            return f"{status} after {time.monotonic() - started:.1f}s"

        async def finish() -> tuple[str, str]:
            text, status = await run()
            if abandoned:  # an approved change outlived its session: record how it ended
                await report(took(status))
            return text, status

        await report("running")
        task = asyncio.create_task(finish())
        if needs_click:
            writes.add(task)
            task.add_done_callback(writes.discard)
        try:
            done, _ = await asyncio.wait({task}, timeout=server.timeout)
        except asyncio.CancelledError:
            if not needs_click:
                task.cancel()
                await report("cancelled")
            elif task.done() and not task.exception():
                await report(took(task.result()[1]))
            else:
                abandoned = True
            raise
        try:
            if done:
                result, status = task.result()
            else:
                result, status = TIMED_OUT, "timed out"
                if not needs_click:
                    task.cancel()
        except Exception as error:  # the model must always get an answer
            logger.error(f"Tool {server.name}/{tool.name}: {type(error).__name__}")
            result, status = UNKNOWN if needs_click else FAILED, "failed"
        await report(took(status))
        await params.result_callback(result)
    return handler


def _expose(server: Server, tool: FunctionSchema, handler) -> FunctionSchema:
    properties = tool.properties
    exposed = server.parameters.get(tool.name)
    if exposed is not None:
        keep = {*exposed, *tool.required}
        properties = {k: v for k, v in properties.items() if k in keep}
    return FunctionSchema(
        name=tool.name,
        description=(tool.description or tool.name)[:MAX_DESCRIPTION],
        properties=properties,
        required=list(tool.required),
        handler=handler,
    )


class McpTools:
    """The tools of one voice session."""

    def __init__(self, servers: list[Server], confirmations: Confirmations, emit, oauth=None):
        self._oauth = oauth
        self._servers, self._confirmations, self._emit = servers, confirmations, emit
        self._clients: list[MCPClient] = []
        self._writes: set[asyncio.Task] = set()  # approved changes still running
        self.tools: list[FunctionSchema] = []
        self.status: list[dict] = []

    async def _connect(self, server: Server):
        try:
            client = _client(server, await headers_for(server, self._oauth))
            self._clients.append(client)
            schema = await asyncio.wait_for(client.tools(), CONNECT_TIMEOUT)
            hooks = self._reconnector(server, client), self._renewal(server, client)
            return server, [(t, hooks) for t in schema.standard_tools], ""
        except ConfigError as error:
            return server, [], str(error)
        except Exception as error:  # the text can hold URLs or headers
            logger.error(f"MCP {server.name}: {type(error).__name__}")
            refused = server.url and await _refused(server, self._oauth)
            return server, [], "sign-in refused" if refused else "could not connect"

    def _renewal(self, server: Server, client: MCPClient):
        """Whether the sign-in this connection was opened with has since been replaced.

        A failed call is only tried again then: otherwise it may have run already.
        """
        async def renewed() -> bool:
            if not server.oauth:
                return False
            try:
                now = await headers_for(server, self._oauth)
            except ConfigError:
                return False
            return now != client._server_params.headers

        return renewed

    def _reconnector(self, server: Server, client: MCPClient):
        async def reconnect():
            logger.info(f"MCP {server.name}: reconnecting")
            try:
                await client.close()
                if server.oauth:  # the token may have been renewed
                    client._server_params.headers = await headers_for(server, self._oauth)
                await asyncio.wait_for(client.start(), CONNECT_TIMEOUT)
            except Exception as error:
                logger.error(f"MCP {server.name}: {type(error).__name__}")

        return reconnect

    async def connect(self) -> list[FunctionSchema]:
        taken: set[str] = set()
        for server, tools, problem in await asyncio.gather(*map(self._connect, self._servers)):
            added = []
            for tool, (reconnect, renewed) in tools:
                if tool.name in taken:
                    logger.warning(f"MCP {server.name}: {tool.name} is already provided; skipped")
                    continue
                taken.add(tool.name)
                gate = _gate(server, tool, self._confirmations, self._emit, reconnect,
                             self._writes, renewed)
                added.append(_expose(server, tool, gate))
            missing = sorted(set(server.tools) - {t.name for t, _ in tools})
            if missing and not problem:
                logger.warning(f"MCP {server.name}: not offered: {', '.join(missing)}")
                problem = "no listed tool is offered" if not added else ""
            self.tools += added
            self.status.append(
                {"name": server.name, "tools": len(added), "problem": problem}
            )
            logger.info(f"MCP {server.name}: {len(added)} tools {problem}".rstrip())
        return self.tools

    async def close(self) -> None:
        if self._writes:
            logger.info(f"Waiting for {len(self._writes)} approved change(s) to finish")
            await asyncio.wait(set(self._writes), timeout=WRITE_GRACE)
        clients, self._clients = self._clients, []
        for result in await asyncio.gather(
            *(c.close() for c in clients), return_exceptions=True
        ):
            if isinstance(result, BaseException):
                logger.warning(f"MCP close: {type(result).__name__}")
