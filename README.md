# pipecat-voice-assistant

A voice assistant that runs its speech recognition, language model and speech
synthesis on your own computer: real-time audio in the browser, voice activity
detection, and interruption (talk over it and it stops). No API keys.

Built with [Pipecat](https://github.com/pipecat-ai/pipecat) for Omarchy (Arch
Linux) with an NVIDIA GPU. Baseline verified on an RTX 5080 (16 GB).

## Install

```bash
git clone git@github.com:mdelgert/pipecat-voice-assistant.git
cd pipecat-voice-assistant
./install.sh
./start.sh          # then open http://localhost:7860/client and click Connect
```

`install.sh` needs a working NVIDIA driver. It installs any missing packages
(`uv`, `ollama-cuda`, `curl`, `git`) and starts Ollama only after asking. It then
pulls `qwen3.5:4b`, creates `server/.venv` from `uv.lock`, and downloads about
1.9 GB of speech models into `models/`. A headset avoids the bot hearing itself.

## Run

| Command | Effect |
|---|---|
| `./start.sh` | Start in the background (`PORT=7861 ./start.sh` for another port) |
| `./stop.sh` | Stop and free Whisper's GPU memory (Ollama unloads Qwen itself) |
| `./update.sh` | Pull the latest commit, sync locked dependencies, restart if running |
| `tail -f logs/bot.log` | Watch transcripts, latency and errors |
| `./tests/run.sh` | End-to-end test against the running bot (needs Google Chrome) |

There is no autostart.

## How it works

Browser microphone → WebRTC → VAD and end-of-turn → Whisper → Qwen → Kokoro →
browser speaker.

| Part | Setting |
|---|---|
| Transport | Pipecat SmallWebRTC, bound to 127.0.0.1:7860 |
| UI | Stock Pipecat prebuilt client at `/client` (`pipecat-ai-prebuilt` 1.7.0), not modified or vendored |
| VAD | Silero defaults: confidence 0.7, start 0.2 s, stop 0.2 s, min volume 0.6 |
| End of turn | Smart Turn v3 defaults: 3 s silence fallback, 500 ms pre-speech, 8 s max segment |
| Interruption | Pipecat default: user speech cancels the reply and playback |
| Speech to text | faster-whisper `large-v3-turbo`, CUDA, `int8_float16`, language `en` |
| LLM | Ollama `qwen3.5:4b` through `/v1`, `reasoning_effort: none` (thinking off) |
| Prompt | `SYSTEM_PROMPT` in `server/bot.py`: short spoken-style replies |
| Text to speech | Kokoro ONNX on the CPU, voice `af_heart`, speed 1.0 |
| Greeting | The bot greets you when the client connects |

Optional overrides are in `server/.env.example`.

**Ollama.** The bot uses Ollama's own settings and changes none of them. The
baseline machine ran Ollama 0.40.19 with `OLLAMA_CONTEXT_LENGTH=32768`; a
different context length changes GPU memory use. The bot asks Ollama to keep the
model loaded for 10 minutes when a session starts. `start.sh` expects Ollama on
`127.0.0.1:11434`.

**MCP.** There is no MCP or tool-calling integration in this version.

## Network and privacy

Audio, text and models stay on the computer at run time. The exceptions:

- The stock client downloads Daily's media-device script from `c.daily.co` (or
  its fallback domains) each time the page loads, so **the page needs internet
  access**. That script is not pinned by this repository.
- Installing and updating download packages and models.

`bot.py` adds a Content-Security-Policy that blocks the client's Sentry
telemetry, and removes its request for Google's STUN server. Python package
telemetry from Hugging Face is turned off.

There is no authentication. Keep it bound to localhost.

## Baseline measurements

Three test runs with synthesized speech in headless Chrome on an RTX 5080:

| Measure | Median |
|---|---|
| Short question: end of speech to reply audible in the browser | 0.95 s |
| Long story request, same measure | 2.1 s |
| Interruption: start of speech to bot silent | 0.56 s |
| GPU memory: Whisper / Qwen | 1.1 GB / 4.9 GB |

Real microphone and speaker delay was not measured.

## Known limitations

- A pause mid-sentence can split one request into two and confuse the reply.
- Only a browser on the same computer can connect.
- One Whisper model is shared by all tabs; it isn't meant for several users.
- Changing language needs a code change in `server/bot.py` and a matching voice.

## Versions and provenance

This is an independent repository, not a fork. It contains no upstream source
tree and no patches: all behaviour changes are subclasses and middleware in
`server/bot.py`.

| Component | Pinned by |
|---|---|
| Template | `pipecat init quickstart` from Pipecat 1.19.0, then rewritten for local services |
| Python 3.11.18 | `server/.python-version` |
| Python packages (`pipecat-ai` 1.19.0) | `server/uv.lock` |
| Whisper model revision | `scripts/fetch_models.sh` |
| Kokoro model files (SHA-256) | `scripts/kokoro.sha256` |
| Qwen 3.5 4B | Tag only; `install.sh` warns if the ID differs from `e0b8c85c75aa` |

To upgrade Pipecat: `cd server && uv lock --upgrade-package pipecat-ai &&
uv sync --no-dev`, restart, run `./tests/run.sh`, then commit `uv.lock`.

## Uninstall

`./stop.sh`, then delete the folder. uv's shared cache and the Ollama model stay;
remove them with `uv cache prune` and `ollama rm qwen3.5:4b` if unused.
