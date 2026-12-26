# Running with Docker Compose

An alternative to `./install.sh`, not a replacement: the same code and the same
page. It keeps Python, Node and the speech models out of the host.

## The host needs

- Linux. The container uses host networking, which Docker Desktop on macOS and
  Windows does not provide in the same way.
- An NVIDIA GPU and driver, and the
  [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html)
  with its CDI spec (`docker info` should list `cdi: nvidia.com/gpu=all`; if not,
  `sudo nvidia-ctk cdi generate --output=/etc/cdi/nvidia.yaml`).
- Docker with Compose v2.
- A language model: Ollama on the host, the optional Ollama container, or a
  provider set up in the page.

## Install

```bash
git clone git@github.com:mdelgert/pipecat-voice-assistant.git
cd pipecat-voice-assistant
docker compose up -d --build
docker compose logs -f voice      # first start downloads 1.9 GB of speech models
```

Then open <http://localhost:7860/client/>. It restarts with Docker until you stop
it.

Without Ollama on the host:

```bash
docker compose --profile ollama up -d --build
docker compose exec ollama ollama pull qwen3.5:4b
```

## Everyday

| Command | Effect |
|---|---|
| `docker compose up -d` / `stop` | Start / stop and free GPU memory |
| `docker compose logs -f voice` | The log |
| `docker compose exec voice scripts/password.sh set` | The sign-in ([remote use](REMOTE_ACCESS.md)) |
| `git pull && docker compose up -d --build` | Upgrade; settings, chats and models stay |
| `docker compose down` | Remove the containers, keeping the data |
| `docker compose down -v` | Also delete settings, keys, chats and models |

After an upgrade that goes wrong: `git switch --detach <the previous commit>`, then
`docker compose up -d --build`.

## Settings

Put overrides in a `.env` file beside `compose.yaml` and run `docker compose up -d`:

```
PORT=7861
VOICE_HOSTS=yourmachine.your-tailnet.ts.net
LLM_BASE_URL=http://127.0.0.1:11434/v1
```

The keys are those of [`config.env`](../config.env.example); that file also works
inside the container, at `/data/config/config.env`.

| Volume | Holds |
|---|---|
| `data` | `/data/config` (settings, keys, sign-in, MCP sign-ins) and `/data/chats` |
| `models` | The speech models |

It starts with its own empty settings and history; nothing is taken from a native
install. Both can be installed at once, but give them different ports.

## Networking

Host networking means `127.0.0.1` inside the container is this computer: the page
is served only here by default, and Ollama or an MCP server running on the host is
reached at its usual address. Other machines' services need `https`.

## What differs from native

- **Screen lock is not detected.** The idle timeout and the Mute button are what
  turn the microphone off.
- MCP servers that run a command run **inside the container**, which has `uvx` but
  not Node or your files. Run others on the host and connect by address.
- `scripts/t3_token.sh` is for the native install. Paste a token in Settings.

## Compared with native

Measured on one machine (RTX 5080, Ollama on the host), 2026-12-26, five spoken
turns each:

| | Native | Docker |
|---|---|---|
| Start to page ready (models present) | 3–4 s | about 3.7 s |
| First start, downloading models | minutes, with install | 38 s after a 1.5 minute build |
| Speech end to reply audio, median | 0.77 s | 0.77 s |
| GPU memory | 1.1 GB | 1.1 GB |
| Process memory | 1.5 GB | 2.7 GB |
| Disk | 3.2 GB packages + 1.9 GB models | 5.2 GB image + 1.9 GB models |

The extra process memory is not explained; `MALLOC_ARENA_MAX=2` recovered about a
third of a gigabyte in one try. Download and build times depend on the connection.

Not tried: the optional `ollama` service, a host without CDI, and voice from
another device into a container.
