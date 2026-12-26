# pipecat-voice-assistant

A voice assistant for your own computer that can use tools through
[MCP](https://modelcontextprotocol.io). Speech recognition and speech synthesis
run locally, audio is real time in the browser, and you can talk over a reply to
stop it. The language model is any OpenAI-compatible server, by default Qwen in
[Ollama](https://ollama.com). The microphone is off until you click
**Start talking**.

Built with [Pipecat](https://github.com/pipecat-ai/pipecat) for Omarchy (Arch
Linux) with an NVIDIA GPU. Tested on an RTX 5080 (16 GB).

## Install

You need a working NVIDIA driver and access to this private repository.

```bash
git clone git@github.com:mdelgert/pipecat-voice-assistant.git && ./pipecat-voice-assistant/install.sh
```

`install.sh` checks the machine (`scripts/preflight.sh`, which changes nothing),
asks before using `sudo` and before downloading (about 3 GB of Python packages
and 1.9 GB of speech models, all inside the folder), and is safe to re-run. Then
run `./start.sh` and open <http://localhost:7860/client/> in Chrome. A headset
avoids the assistant hearing itself.

Options: `--ref <tag>`, `--port N`, `--launcher`, `--service` (start the backend
at login) and `--yes`.

## Run

| Command | Effect |
|---|---|
| `./start.sh` / `./stop.sh` | Start in the background / stop and free GPU memory |
| `./update.sh [--ref <tag>]` | Update, reinstall, restart if it was running |
| `./scripts/preflight.sh` | Say what is missing |
| `./scripts/service.sh enable\|disable\|status` | The optional login service |
| `./scripts/launcher.sh install\|remove` | The optional launcher entry |
| `./uninstall.sh` | Remove service, launcher and downloads; `--purge` also removes settings |

The page is a waveform with **Start talking** / **Mute**, **Disconnect**,
**Stop speaking** (or tap the waveform) and **Settings** (voice, diagnostics).
There is no transcript, and the conversation is forgotten when the page closes.

## Settings

`~/.config/pipecat-voice-assistant/config.env`, `KEY=value` lines; see
[`config.env.example`](config.env.example). The environment wins over the file.

| Key | Default |
|---|---|
| `PORT` | `7860` |
| `LLM_BASE_URL` | `http://127.0.0.1:11434/v1` (Ollama) |
| `LLM_MODEL` | `qwen3.5:4b` |
| `LLM_API_KEY` | none |
| `LLM_REASONING_EFFORT` | `none` for a local server, unset otherwise |
| `VOICE_IDLE_SECONDS` | `180` (5 to 3600) |
| `KOKORO_VOICE`, `WHISPER_MODEL` | `af_heart`, `large-v3-turbo` |
| `MCP_CONFIG` | `~/.config/pipecat-voice-assistant/mcp.json` |

A server that is not on this computer must use `https`, and receives what you say
(as text) and whatever your tools return.

## Tools

Without `mcp.json` the assistant only talks. Start from
[`mcp.example.json`](mcp.example.json), which has a clock and T3 Code:

```bash
cp mcp.example.json ~/.config/pipecat-voice-assistant/mcp.json
```

Each entry under `mcpServers` is a local command (`command`, `args`, `env`) or an
HTTP server (`url`, `headers`, `bearerTokenFile`). `${NAME}` is read from the
environment.

| Field | Meaning |
|---|---|
| `allow` | Tools that run without asking. Use it for reading only |
| `confirm` | Tools that run only after you click **Allow once** |
| `parameters` | Per tool, the optional arguments the model may use |
| `arguments` | Per tool, values that are always sent |
| `timeout` | Seconds to wait for a call (60) |
| `disabled` | `true` to keep an entry but not use it |

- **A tool that is not listed does not exist** for the model. A server with no
  listed tools is not contacted.
- The model does not get to decide what is safe, and neither do the server's own
  "read-only" hints. You do, by where you list a tool.
- The confirmation shows the tool and its arguments. Saying "yes" does nothing.
  It counts as **Deny** after 30 seconds, or if the microphone goes off (Mute,
  screen lock, idle) or the page closes.
- Tool results can contain instructions written by someone else. Keep anything
  that changes or sends something in `confirm`, and read the arguments.
- Every listed tool costs the model time and context. Keep it to a dozen or so.
- A call you approved carries on if you talk over the reply. A read is dropped.
  A timed-out or interrupted call may still have happened on the server.
- A server that fails to connect only loses its own tools; the page says why.

Some servers need an older MCP library than others: the example runs the clock
with `uvx --with "mcp<2"`. The first run downloads it, which can exceed the 15 s
connection limit; reconnect after it has finished.

### T3 Code

T3 is an ordinary entry. Sign in once, with T3 Code running and its `t3` command
installed:

```bash
scripts/t3_token.sh issue           # read-only: list, search and read threads
scripts/t3_token.sh issue --write   # also send to and interrupt threads
scripts/t3_token.sh revoke
```

The token lasts 30 days (`--ttl`), is kept in a file only you can read, and T3
itself refuses writes from a read-only one (the model is still offered the send
tool, so you may be asked before T3 says no). When it expires the page says
**t3: sign-in refused**; issue it again. It relies on T3 accepting a session for
the `mcp-client` subject, which works in 0.1.17 and is not a documented promise.

**With `--write`, treat a send as running a command.** Some T3 installs start
their agents with permission prompts off, so a message to a thread can do
anything that thread can.

Nothing about your conversations is tracked or saved. The model looks a thread up
when you mention it, and T3 returns finished text, so a long reply is heard only
when it is complete.

## The microphone

- Loading, reloading, going back, reconnecting and restarting the backend never
  request the microphone. **Start talking** is the only thing that does.
- It turns off, and releases the device, on **Mute**, **Disconnect**, leaving the
  page, a voice preview, a lost device, a locked screen, and after 3 minutes with
  nothing said. Nothing turns it back on but another click.
- Only one page can be connected. A newer one ends the older one's session.
- Screen locking is detected from Hyprland. Elsewhere only the idle timeout applies.
- Anything heard as speech counts as activity. Mute when you step away.

## Privacy

With the default local model and no remote tools, audio, text and models stay on
the computer, and the page loads nothing from elsewhere. Telemetry from Hugging
Face and ONNX Runtime is turned off.

`logs/bot.log` records connections, tool names and errors, not speech or tool
results. `LOG_LEVEL=DEBUG` changes that: it writes both to disk.

There is no authentication on the page. Keep it bound to localhost. Requests
whose `Host` is not a loopback name, or from another site's page, are refused.

## How it works

Browser microphone → WebRTC → VAD and end-of-turn → Whisper → language model
(with MCP tools) → Kokoro → browser speaker.

| File | Holds |
|---|---|
| `server/bot.py` | The pipeline, microphone gate and web routes |
| `server/llm.py` | The model, its prompt, and the 8-turn memory limit |
| `server/mcp_config.py` | Settings, confirmation and limits (standard library only) |
| `server/mcp_tools.py` | Pipecat's `MCPClient` with the rules around each tool |
| `server/mic.py` | When the microphone may stay on |
| `client/src/` | The page |

## Tests

| Command | Needs |
|---|---|
| `tests/ci.sh` | uv and npm: shell, install scripts, lint, unit, MCP and microphone tests |
| `tests/run.sh mic` | GPU, Chrome; starts its own bot |
| `tests/run.sh tools` | GPU, Chrome, model; a spoken delete needs a click |
| `tests/run.sh` / `tests/run.sh ui` | The running bot |
| `server/.venv/bin/python tests/llm_eval.py 3` | The model only: does it pick tools well? |

Run `llm_eval.py` before trusting a different model with tools.

## Known limitations

- A small model sometimes gets details wrong, including dates and times it was
  given by a tool. Don't rely on it for anything that matters without checking.
- A pause mid-sentence can split one request into two.
- There is no text input, microphone or speaker picker, or saved history.
- MCP text results only: no images, progress or questions from a server.
- Only a browser on the same computer can connect. Tested in Chrome only.
