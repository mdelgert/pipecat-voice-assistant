"""A minimal HTTPS reverse proxy for the remote test: TLS in, plain loopback out.

Usage: python3 tls_proxy.py LISTEN_PORT TARGET_PORT CERT KEY. Host and
Origin arrive as the browser sent them; X-Forwarded-Proto is added, as a real proxy does.
"""

import asyncio
import re
import ssl
import sys

listen, target, cert, key = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3], sys.argv[4]


# Browsers do not pipeline, so a request always starts a read.
REQUEST = re.compile(rb"\A[A-Z]+ [^\r\n]+ HTTP/1\.1\r\n")


async def copy(reader, writer, request=False):
    try:
        while data := await reader.read(65536):
            if request:
                data = REQUEST.sub(lambda m: m[0] + b"X-Forwarded-Proto: https\r\n", data)
            writer.write(data)
            await writer.drain()
    except (ConnectionError, ssl.SSLError):
        pass
    finally:
        writer.close()


async def handle(reader, writer):
    upstream_reader, upstream_writer = await asyncio.open_connection("127.0.0.1", target)
    await asyncio.gather(copy(reader, upstream_writer, True), copy(upstream_reader, writer))


async def main():
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    server = await asyncio.start_server(handle, "127.0.0.1", listen, ssl=context)
    async with server:
        await server.serve_forever()


asyncio.run(main())
