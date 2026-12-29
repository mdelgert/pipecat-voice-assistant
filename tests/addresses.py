"""Model services and MCP servers by name, over http and https, as in a Docker network.

    server/.venv/bin/python tests/addresses.py

"service.test" stands in for another computer: it is not a loopback name to the app, but
leads to test servers here. Needs openssl; makes no outside request.
"""

import asyncio
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "server"), str(HERE)]
for name in ("LLM_BASE_URL", "LLM_MODEL", "LLM_API_KEY", "MCP_CONFIG"):
    os.environ.pop(name, None)

import fake_llm  # noqa: E402
import httpcore2  # noqa: E402
from loguru import logger  # noqa: E402
from pipecat.processors.aggregators.llm_context import LLMContext  # noqa: E402

from elicitation import Questions  # noqa: E402
from llm import llm_service, test_provider  # noqa: E402
from mcp_config import ConfigError, load  # noqa: E402
from mcp_tools import McpTools, probe  # noqa: E402
from oauth import OAuth  # noqa: E402
from settings import Providers, ToolServers  # noqa: E402

logger.remove()
NAME, TOKEN = "service.test", "test-token-not-secret"
lookup, default_context = socket.getaddrinfo, httpcore2.default_ssl_context


def here(host, *args, **kwargs):
    return lookup("127.0.0.1" if host in (NAME, NAME.encode()) else host, *args, **kwargs)


socket.getaddrinfo = here


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start(script: str, port: int, *args, **env):
    process = subprocess.Popen([sys.executable, HERE / script, *map(str, args)],
                               env={**os.environ, **env})
    for _ in range(100):
        try:
            socket.create_connection(("127.0.0.1", port), 0.2).close()
            return process
        except OSError:
            time.sleep(0.1)
    raise AssertionError(f"{script} did not start")


def trust(certificate: Path | None):
    """Have the clients trust one more certificate; checking stays on."""
    def context(**kwargs):
        made = default_context(**kwargs)
        if certificate:
            made.load_verify_locations(certificate)
        return made

    httpcore2.default_ssl_context = context


async def ask(providers: Providers, kind: str, url: str):
    provider = providers.save("p", {"kind": kind, "base_url": url, "model": "fake-small",
                                    "key": fake_llm.KEY})
    assert provider.base_url == url and not provider.local
    found = await test_provider(provider)
    assert found["ok"], (url, found)
    said = await llm_service(provider).run_inference(
        LLMContext([{"role": "user", "content": "hello"}]))
    assert said == "Hi", (url, said)


async def use(servers: ToolServers, url: str):
    servers.save("notes", {"url": url, "token": TOKEN})
    found, problems = load(servers.path)
    assert not problems and found[0].url == url, problems
    status = await probe(found[0])
    assert status["state"] == "connected", (url, status)

    async def ignore(payload):
        pass

    session = McpTools(found, Questions(ignore, lambda: True), ignore)
    try:
        assert "read_note" in [t.name for t in await session.connect()], url
    finally:
        await session.close()


async def main(folder: Path):
    llm, mcp, oauth_port = free_port(), free_port(), free_port()
    llm_tls, mcp_tls = free_port(), free_port()
    cert, key = folder / "cert.pem", folder / "key.pem"
    subprocess.run(
        ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
         "-subj", f"/CN={NAME}", "-addext", f"subjectAltName=DNS:{NAME}",
         "-keyout", key, "-out", cert], check=True, capture_output=True)
    server = fake_llm.serve(llm)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    running = []
    try:
        running += [
            start("mcp_test_server.py", mcp, "--port", mcp, "--host-name", NAME,
                  MCP_TEST_TOKEN=TOKEN),
            start("tls_proxy.py", llm_tls, llm_tls, llm, cert, key),
            start("tls_proxy.py", mcp_tls, mcp_tls, mcp, cert, key),
            start("oauth_mcp_server.py", oauth_port, oauth_port),
        ]
        providers, servers = Providers(folder / "config"), ToolServers(folder / "mcp.json")

        await ask(providers, "openai", f"http://{NAME}:{llm}/v1")
        await ask(providers, "anthropic", f"http://{NAME}:{llm}")
        await use(servers, f"http://{NAME}:{mcp}/mcp")
        print("PASS  a model service and an MCP server on another computer work over http")

        provider = providers.save("p", {"kind": "openai", "key": fake_llm.KEY,
                                        "base_url": f"https://{NAME}:{llm_tls}/v1"})
        assert not (await test_provider(provider))["ok"]
        servers.save("notes", {"url": f"https://{NAME}:{mcp_tls}/mcp", "token": TOKEN})
        assert (await probe(load(servers.path)[0][0]))["state"] == "unreachable"
        print("PASS  over https an untrusted certificate is still refused")

        trust(cert)
        await ask(providers, "openai", f"https://{NAME}:{llm_tls}/v1")
        await ask(providers, "anthropic", f"https://{NAME}:{llm_tls}")
        await use(servers, f"https://{NAME}:{mcp_tls}/mcp")
        print("PASS  and with a trusted one both work over https")

        # OAuth keeps to https away from this computer, and says so.
        url = f"http://{NAME}:{oauth_port}/mcp"
        entry, oauth = {"url": url}, OAuth(folder / "oauth")
        for signed_in in ({}, {"auth": "oauth"}):
            servers.path.write_text(json.dumps({"mcpServers": {"a": {**entry, **signed_in}}}))
            status = await probe(load(servers.path)[0][0], oauth)
            assert status["state"] == "token" and "https" in status["detail"], status
        try:
            await oauth.start(url, "http://127.0.0.1:9", "browser", {})
            raise AssertionError("an OAuth sign-in started over plain http")
        except ConfigError as error:
            assert "https" in error.message
        servers.save("a", {"token": "wrong"})
        status = await probe(load(servers.path)[0][0], oauth)
        assert status["state"] == "refused", status
        print("PASS  an OAuth sign-in over http to another computer is refused, with the reason")
    finally:
        for process in running:
            process.kill()
        server.shutdown()


with tempfile.TemporaryDirectory() as temporary:
    asyncio.run(asyncio.wait_for(main(Path(temporary)), 90))
print("Address checks passed")
