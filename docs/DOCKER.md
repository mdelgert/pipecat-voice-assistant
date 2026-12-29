# Running with Docker Compose

There are two images, built from the same code:

| GPU | Dockerfile | Compose file | Language model | Tested |
|---|---|---|---|---|
| NVIDIA | `Dockerfile` | `compose.yaml` | Ollama by default | Yes, RTX 5080 |
| AMD | `Dockerfile.amd` | `compose.amd.yaml` | Ollama by default | Yes, Radeon AI PRO R9700 |

For AMD, go to [AMD (ROCm)](#amd-rocm). The sections before it are for NVIDIA,
though the everyday commands, settings, volumes and networking apply to both (add
`-f compose.amd.yaml` to each `docker compose` command).

An alternative to `./install.sh`, not a replacement: the same code and the same
page. It keeps Python, Node and the speech models out of the host.

## The host needs

- Linux. The container uses host networking, which Docker Desktop on macOS and
  Windows does not provide in the same way. On Windows, [one command](WINDOWS.md)
  sets up a Linux for it.
- An NVIDIA GPU and driver, and the
  [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html)
  with its CDI spec (`docker info` should list `cdi: nvidia.com/gpu=all`; if not,
  `sudo nvidia-ctk cdi generate --output=/etc/cdi/nvidia.yaml`).
- Docker 28.3 or newer, with Compose v2.
- A language model: Ollama on the host, the optional Ollama container, or a
  provider set up in the page.

## Install from the published image

```bash
bash -c "$(curl -fsSL https://raw.githubusercontent.com/mdelgert/pipecat-voice-assistant/master/scripts/get-docker.sh)"
```

[`scripts/get-docker.sh`](../scripts/get-docker.sh) works through this list, asking
before each change and before any `sudo`:

1. Finds the graphics card. With both kinds it takes the NVIDIA one, because the AMD
   one is then usually inside the processor.
2. Installs Docker if it is missing (Docker's own script, or `pacman` on Arch), starts
   it and lets your user use it. On a system it cannot do this for, it opens Docker's
   instructions.
3. NVIDIA: installs the Container Toolkit. It does not install the graphics driver.
4. Uses Ollama if this computer has it, otherwise runs it in a container, and
   downloads the default model. An update never adds this to an install without it.
5. Takes the next free port if 7860 is in use, starts the app and opens the page.

It writes `compose.yaml` and
`.env` to `~/pipecat-voice-assistant-docker` (or `VOICE_DOCKER_DIR`), pulls the
image, starts it and waits for the page. Run it again to update: `.env` and the
volumes stay, and a replaced `compose.yaml` is kept as `compose.yaml.bak`. Run
`docker compose` commands in that folder. Options go after `--`:

| Option | Effect |
|---|---|
| `--yes` | Answer yes to every question |
| `--port N` | The port (default 7860, or the next free one) |
| `--amd`, `--nvidia` | The card to use, instead of the one found |
| `--tag 2.2.0` | A version instead of `latest`; it stays on later runs |
| `--ollama`, `--no-ollama` | Run Ollama in a container; or set up no language model |
| `--llm-url URL`, `--llm-model NAME` | Use another model server; or another Ollama model |
| `--no-open` | Do not open the page |

An install made from a clone under the same Compose project name
(`pipecat-voice-assistant`) keeps its volumes, and its `.env` is copied over. For
another name, set `VOICE_PROJECT`.

The images are `ghcr.io/mdelgert/pipecat-voice-assistant`:

| Tag | Is |
|---|---|
| `latest`, `latest-rocm` | The newest release (NVIDIA, AMD) |
| `X.Y.Z`, `X.Y` (and `-rocm`) | A release |
| `sha-<7 characters>` (and `-rocm`) | The commit it was built from |

[`publish.yml`](../.github/workflows/publish.yml) publishes them when a `v*` tag is
pushed. It can also be run by hand on `master`, optionally moving `latest`, so
`latest` may be ahead of the last release.

## Install from a clone

Builds the image here, for development or local changes.

```bash
git clone https://github.com/mdelgert/pipecat-voice-assistant.git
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
| Settings → Access in the page | The sign-in ([remote use](REMOTE_ACCESS.md)) |
| `git pull && docker compose up -d --build` | Upgrade; settings, chats and models stay |
| `docker compose down` | Remove the containers, keeping the data |
| `docker compose down -v` | Also delete settings, keys, chats and models |

Updating from before 2.0.0 and using it from other devices? Put
`VOICE_HOST=0.0.0.0` in `.env`.

After an upgrade that goes wrong: `git switch --detach <the previous commit>`, then
`docker compose up -d --build`.

## Settings

Put overrides in a `.env` file beside `compose.yaml` and run `docker compose up -d`:

```
PORT=7861
LLM_BASE_URL=http://127.0.0.1:11434/v1
TZ=Europe/Oslo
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

Host networking means `127.0.0.1` inside the container is this computer: Ollama or
an MCP server running on the host is reached at its usual address. Other machines'
services are reached by address or name, over `http` or `https`; `http` sends keys,
tokens and chats [unencrypted](../SECURITY.md#what-it-connects-to).

**Another container** is not found by its Docker name (`http://ollama:11434`) with host
networking: publish its port and use `127.0.0.1`. Docker names work if you change the
assistant to run on the same Docker network as that container instead.

**With no network connected**, voice in a browser on this computer still needs a local
address other than `127.0.0.1`. The `offline` service keeps one up: a container that only
sleeps (under 1 MB of memory), on an internal Docker network with no way out. It uses the
app's own image. Without it, voice works only while a network, or another container on a
Docker network, is up.

The page is served to this computer only. `VOICE_HOST=0.0.0.0` in `.env` serves
other devices too; without a sign-in only this computer is let in.

To reach it from other devices, including through a proxy on another machine, see
[the worked example](REMOTE_ACCESS.md#example-a-proxy-on-another-machine).

## What differs from native

- **Screen lock is not detected.** The idle timeout and the Mute button are what
  turn the microphone off.
- MCP servers that run a command run **inside the container**, which has `uvx` but
  not Node or your files. Run others on the host and connect by address.

## AMD (ROCm)

### The host needs

- Linux with the `amdgpu` kernel driver, so that `/dev/kfd` and `/dev/dri` exist.
  ROCm itself is inside the image; the NVIDIA Container Toolkit is not used.
- A card CTranslate2's ROCm build has code for. Only the Radeon AI PRO R9700
  (`gfx1201`) has been tried. Speech recognition took about 2.7 GiB of its memory.
- Docker with Compose v2, and about 17 GB of disk for the image plus 1.9 GB for
  the speech models.
- A language model: Ollama on this computer, the optional Ollama container (ROCm), or
  an OpenAI-compatible server, for example Strata. It must support tool calling for
  MCP servers to work.

### Install

The [installer](#install-from-the-published-image) does all of this. From a clone, put these in `.env` beside `compose.amd.yaml`:

```
RENDER_GID=<the number from: getent group render>
VIDEO_GID=<the number from: getent group video>
```

For a server other than Ollama, add `LLM_BASE_URL=http://127.0.0.1:<port>/v1` and
`LLM_MODEL=<the model name it serves>`.

`VIDEO_GID` defaults to 44, which is right on Debian and Ubuntu but not on Arch.
A server on another machine can use `http` (unencrypted) or `https`, and takes
`LLM_API_KEY` if it wants one. A server on this computer is sent `reasoning_effort: none`; if yours rejects that, add an empty
`LLM_REASONING_EFFORT=` line.

```bash
docker compose -f compose.amd.yaml up -d --build
docker compose -f compose.amd.yaml logs -f voice
```

### What runs where

| Part | NVIDIA image | AMD image |
|---|---|---|
| Speech recognition (faster-whisper) | GPU, CTranslate2 from `uv.lock` with CUDA libraries | GPU, official ROCm CTranslate2 4.9.5 wheel on ROCm 7.2.4 |
| Speech (Kokoro) | CPU | CPU |
| Voice and turn detection | CPU | CPU |
| Language model | Ollama or any provider | Ollama or any provider |

The app still asks for the device `cuda`: CTranslate2's ROCm build uses that name
for AMD GPUs.

**Only needs a different wheel or image:** CTranslate2 (ROCm wheel), the base
image, and how Docker passes the GPU in. The CUDA libraries (`nvidia-cublas`,
`nvidia-cudnn`, `nvidia-cuda-nvrtc`) are left out.

**NVIDIA only, with no AMD version:** the NVIDIA Container Toolkit, NVIDIA's
libraries and NIM services. This app does not use NIM. `./install.sh` and
`scripts/preflight.sh` check for NVIDIA, so on AMD use this image.

### Tested on a Radeon AI PRO R9700

One computer (Arch Linux, kernel 7.3), 2026-12-28, with `compose.amd.yaml` and
Whisper `large-v3-turbo` as `int8_float16`:

| | CTranslate2 4.9.5 (this Dockerfile) | 4.8.0 (images up to 2.1.0) |
|---|---|---|
| Load the models | 4.0 s | 4.2 s |
| Transcribe 2 to 4 s of speech, median of 40 | 169 ms | 242 ms |
| Longest of the 40 | 229–279 ms (two runs) | 287 ms |
| GPU memory at peak | 2.7 GiB | 1.6 GiB |

All 40 were right in each run. Repeat it with
[`tests/gpu_speech.py`](../tests/gpu_speech.py), which gives the command.

A spoken conversation also worked, with a synthetic voice in Chrome and
`qwen3.5:4b` in Ollama on the same card: five requests, each understood and
answered, the last one interrupting a reply. Replies were heard 1.2 to 1.4 s after
a short question (one run).

Not tried: any other AMD card, a real microphone, `get-docker.sh --amd` on this
card, and voice from another device.

To use another CTranslate2 release, change both `CT2_VERSION` and `CT2_SHA256` in
`Dockerfile.amd`.

## Compared with native

Measured on one machine (RTX 5080, Ollama on the host), 2026-12-26; five spoken
turns a run:

| | Native | Docker |
|---|---|---|
| Start to page ready (models present) | 3.0–4.1 s | 3.9 s |
| Speech end to reply audio, median | 0.75–0.95 s (three runs) | 0.82 s (one run) |
| GPU memory | 1.1 GB | 1.1 GB |
| Process memory | 1.6 GB | 2.6 GB |
| Disk | 3.2 GB packages + 1.9 GB models | 5.2 GB image + 1.9 GB models |

The first Docker start downloaded the models and was ready in 38 s, after a build of
about 1.5 minutes. The extra process memory is not explained;
`MALLOC_ARENA_MAX=2` recovered about a third of a gigabyte in one try.

Not tried: the optional `ollama` service, a host without CDI, and voice from
another device into a container.
