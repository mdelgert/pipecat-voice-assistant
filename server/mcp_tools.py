"""Connect the configured MCP servers with Pipecat's MCPClient and gate their tools.

One connection per server per voice session. A server that fails only loses its
own tools. Tool arguments and results are never logged or sent to the page,
apart from the arguments shown in a confirmation question.
"""

import asyncio
import dataclasses
import time

import httpx
from loguru import logger
from mcp import StdioServerParameters
from mcp.client.session_group import StreamableHttpParameters
from pipecat.adapters.llm.schemas.function_schema import FunctionSchema
from pipecat.services.mcp_service import MCPClient

from mcp_config import ConfigError, Confirmations, Server, clip

CONNECT_TIMEOUT = 15
MAX_DESCRIPTION = 700  # long descriptions cost a small model time and context

DECLINED = "The user did not approve this, so nothing was done. Do not try again unless asked."
TIMED_OUT = "No answer in time. It may still be running or have happened; do not repeat it."


def _client(server: Server) -> MCPClient:
    if server.url:
        params = StreamableHttpParameters(url=server.url, headers=server.request_headers())
    else:
        params = StdioServerParameters(
            command=server.command, args=server.args, env=server.env or None
        )
    return MCPClient(
        server_params=params, tools_filter=server.tools, tools_arguments=server.arguments
    )


async def _refused(server: Server) -> bool:
    """Whether the server turns our credentials away. The SDK's error doesn't say."""
    try:
        async with httpx.AsyncClient(trust_env=False, timeout=5) as http:
            response = await http.post(server.url, headers=server.request_headers(), json={})
    except (httpx.HTTPError, ConfigError):
        return False
    return response.status_code in (401, 403)


def _gate(server: Server, tool: FunctionSchema, confirmations: Confirmations, emit):
    """The tool's handler, behind its rules."""
    call, needs_click = tool.handler, tool.name in server.confirm
    exposed = server.parameters.get(tool.name)

    async def handler(params):
        arguments = dict(params.arguments or {})
        if exposed is not None:
            keep = {*exposed, *tool.required}
            arguments = {k: v for k, v in arguments.items() if k in keep}

        async def report(status: str):
            logger.info(f"Tool {server.name}/{tool.name}: {status}")
            await emit({"type": "tool", "server": server.name, "tool": tool.name,
                        "status": status})

        if needs_click:
            await report("waiting for approval")
            if not await confirmations.ask(server.name, tool.name, arguments):
                await report("declined")
                await params.result_callback(DECLINED)
                return

        results = []

        async def collect(result, **kwargs):
            results.append(result)

        started = time.monotonic()
        await report("running")
        try:
            await asyncio.wait_for(
                call(dataclasses.replace(params, arguments=arguments, result_callback=collect)),
                server.timeout,
            )
            result, status = clip(results[-1] if results else ""), "finished"
        except TimeoutError:
            result, status = TIMED_OUT, "timed out"
        except Exception as error:  # the model must always get an answer
            logger.error(f"Tool {server.name}/{tool.name}: {type(error).__name__}")
            result, status = "The tool could not be called.", "failed"
        await report(f"{status} after {time.monotonic() - started:.1f}s")
        await params.result_callback(result)

    # Pipecat reads these. A change that was approved is not abandoned because
    # someone speaks: it carries on and its result arrives later.
    handler._pipecat_cancel_on_interruption = not needs_click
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

    def __init__(self, servers: list[Server], confirmations: Confirmations, emit):
        self._servers, self._confirmations, self._emit = servers, confirmations, emit
        self._clients: list[MCPClient] = []
        self.tools: list[FunctionSchema] = []
        self.status: list[dict] = []

    async def _connect(self, server: Server):
        try:
            client = _client(server)
            self._clients.append(client)
            schema = await asyncio.wait_for(client.tools(), CONNECT_TIMEOUT)
            return server, schema.standard_tools, ""
        except ConfigError as error:
            return server, [], str(error)
        except Exception as error:  # the text can hold URLs or headers
            logger.error(f"MCP {server.name}: {type(error).__name__}")
            refused = server.url and await _refused(server)
            return server, [], "sign-in refused" if refused else "could not connect"

    async def connect(self) -> list[FunctionSchema]:
        taken: set[str] = set()
        for server, tools, problem in await asyncio.gather(*map(self._connect, self._servers)):
            added = []
            for tool in tools:
                if tool.name in taken:
                    logger.warning(f"MCP {server.name}: {tool.name} is already provided; skipped")
                    continue
                taken.add(tool.name)
                gate = _gate(server, tool, self._confirmations, self._emit)
                added.append(_expose(server, tool, gate))
            missing = sorted(set(server.tools) - {t.name for t in tools})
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
        clients, self._clients = self._clients, []
        for result in await asyncio.gather(
            *(c.close() for c in clients), return_exceptions=True
        ):
            if isinstance(result, BaseException):
                logger.warning(f"MCP close: {type(result).__name__}")
