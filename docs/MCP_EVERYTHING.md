# Run a test MCP server

[MCP Everything](https://github.com/modelcontextprotocol/servers/tree/main/src/everything)
is the MCP project's own test server. Use it to check that the assistant can connect
to an MCP server and call its tools. It needs Docker and Git.

## Do not use the Docker Hub image

Checked on 2026-12-29, `mcp/everything:latest` was still a build from April 2025
(2025.4.25). It has no Streamable HTTP, which the assistant needs, and it fails in
misleading ways:

| Command in that image | What happens |
|---|---|
| `node dist/index.js streamableHttp` | The argument is ignored. The container runs and logs JSON messages, but nothing listens on the port |
| `streamableHttp` | `Cannot find module '/app/streamableHttp'` |

Build the image from the official source instead.

## Set it up

1. **Build the image.** Run this in a folder outside this repository:

   ```bash
   git clone --depth 1 -b v2.10.0 https://github.com/modelcontextprotocol/servers.git
   docker build -f servers/src/everything/Dockerfile -t mcp-everything-official:v2.10.0 servers
   ```

2. **Start it.** If you already have a container with this name, remove it first with
   `docker rm -f mcp-everything`.

   ```bash
   docker run -d --name mcp-everything -p 127.0.0.1:3001:3001 --cap-drop ALL \
     --security-opt no-new-privileges mcp-everything-official:v2.10.0 streamableHttp
   ```

   Keep `127.0.0.1:` in `-p`. The server asks for no sign-in, and without that part
   other devices on your network could reach it.

3. **Check that it listens.** `docker logs mcp-everything` should end with
   `MCP Streamable HTTP Server listening on 0.0.0.0:3001`. That address is the one
   inside the container; outside it, only this computer can connect.

4. **Add it to the assistant.** Open **Settings → MCP Servers → Add a server**, name
   it `everything` and paste `http://127.0.0.1:3001/mcp`. It needs no sign-in or token.

5. **Try it.** Ask "Use the get-sum tool to add 2 and 3."

The address is the same for a native and a Docker install of the assistant, because the
standard Docker setup uses the computer's own network. For the same reason, a container
name such as `http://mcp-everything:3001/mcp` does not work there.

## Check it without the assistant

A running container does not prove that the server answers. This does:

```bash
curl -s http://127.0.0.1:3001/mcp \
  -H 'content-type: application/json' \
  -H 'accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"check","version":"1"}}}'
```

The answer should contain `"name":"mcp-servers/everything"`.

## Good to know

- The adding tool is called `get-sum`. It was `add` in older versions, which now
  answers `Tool add not found`.
- The container does not start again after a reboot. Run `docker start mcp-everything`.
- To remove it, run `docker rm -f mcp-everything`, then remove the server in Settings.
