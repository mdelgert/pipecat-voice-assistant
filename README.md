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
./start.sh          # then open http://localhost:7860 — it connects by itself
```

`install.sh` needs a working NVIDIA driver. It installs any missing packages
(`uv`, `ollama-cuda`, `curl`, `git`, `nodejs`, `npm`) and starts Ollama only after asking. It then
pulls `qwen3.5:4b`, creates `server/.venv` from `uv.lock`, and downloads about
1.9 GB of speech models into `models/`, and builds the web client. A headset avoids the bot hearing itself.

## Run

| Command | Effect |
|---|---|
| `./start.sh` | Start in the background (`PORT=7861 ./start.sh` for another port) |
| `./stop.sh` | Stop and free Whisper's GPU memory (Ollama unloads Qwen itself) |
| `./update.sh` | Pull the latest commit, sync locked dependencies, rebuild the client, restart if running |
| `tail -f logs/bot.log` | Watch transcripts, latency and errors |
| `./tests/run.sh` | End-to-end voice test against the running bot (needs Google Chrome) |
| `./tests/run.sh ui` | Test the web client: controls, voice setting, permission fallbacks |
| `./tests/run.sh t3` | Test T3 mode: screen, modes, pinning (restarts the bot; use a throwaway `T3_STATE_DIR`) |
| `T3_STATE_DIR=/tmp/x PORT=7866 ./tests/run.sh follow` | Test Follow T3 with a stand-in window title (from a checkout with no bot running) |
| `server/.venv/bin/python tests/test_units.py` | Selection and spoken-text checks |
| `./scripts/build_client.sh` | Rebuild the web client after editing `client/src/`; reload the page |

There is no autostart.

## T3 mode

`VOICE_MODE=t3` swaps the local model for a thread in the
[T3 Code](https://t3.codes) server on this computer. Speech recognition and
synthesis stay local, Qwen and Ollama are not used, and the same page is served.

```bash
VOICE_MODE=t3 PORT=7862 ./start.sh   # then open http://localhost:7862
./stop.sh                            # also revokes the token
```

It needs T3 Code running with the `t3` command on `PATH`, at least one earlier
"No project" thread, and the Claude provider. No setup or token pasting: the bot
issues its own session with `t3 auth session issue`.

**The model is not local.** What you say (as text) and the replies go to the
thread's model provider, and are kept in T3's history. If T3 Connect is on, you
can read the thread from your other devices through T3's relay. The bot itself
talks only to `127.0.0.1`.

| Part | How it works |
|---|---|
| Transport | T3's WebSocket `/ws`, orchestration protocol 2, `orchestration.subscribeThread` with text deltas |
| Streaming | T3 releases text a paragraph at a time (at most about every 0.8 s), so the thread is asked to put each sentence in its own paragraph |
| Interruption | Stops playback and sends `run.interrupt` for the running turn |
| History | A dedicated "Voice assistant" thread, reused across restarts; its id is in `~/.local/state/pipecat-voice-assistant/t3-thread.json`. Delete that file for a new thread |
| Credential | Scopes `orchestration:read` and `orchestration:operate`, 12 h lifetime, held in memory, revoked by `stop.sh`. These scopes can operate any thread, not just this one |
| Retries | A resend reuses the command id, so a dropped connection doesn't repeat a turn |

### Which conversation

The page shows one waveform, the attached conversation's title, and **Mute**,
**Reconnect** and **Settings**. There is no transcript; read it in T3. Tap the
waveform to stop the reply.

| Settings → Conversation | What speech does |
|---|---|
| Dedicated voice thread (default) | The bot's own thread, in Chat or Developer mode |
| Follow T3 | Goes to the thread you have open in T3, with **its own permissions** |
| A pinned thread | Is sent to that thread, which runs with **its own permissions**, possibly full access |

Pinning asks for confirmation, once until the bot restarts. The bot only sends
messages to a pinned thread and interrupts the turns it started itself: it never
writes to that thread's folder, detaches its session or changes its settings.
Chat and Developer don't apply to it. It gets no voice-style priming, so replies
can be longer and start later.

- The attachment survives **Reconnect** and restarts. After a restart, nothing is
  sent until you confirm again.
- Speech started before the attachment changed is not sent.
- Switching stops the audio and leaves the old turn running. So does closing the
  page while a thread is pinned.
- A thread that is archived or deleted shows **Conversation unavailable**, with
  **Attach elsewhere** or **Start fresh** (a new dedicated thread). Nothing is
  redirected.

**Follow T3** attaches to whichever thread you open in the T3 desktop app, with
its own permissions (a subagent's thread counts as its parent). T3 has no
"selected thread" to read, so the bot combines two signals: which thread was last
opened, and the title of your most recently focused T3 window (from Hyprland, so
it needs Hyprland). When they can't be reconciled the page says **Not sure where
you are** and nothing is sent: on a new draft or settings page, when several
threads could match, or with no T3 window (T3 in a browser). Speech begun while
unsure, or before a switch, is not sent. You can't start a new thread by voice.

Tested live with one T3 window; several windows and pop-outs were not. The
signals are internal to T3 and an update could break them.
`tests/selection_probe.py` logs them while you click around:

```bash
server/.venv/bin/python tests/selection_probe.py   # Ctrl-C to stop
```

It is read-only and writes `logs/selection-probe.log`, which holds thread titles.

### Chat and Developer mode

These apply to the dedicated thread only, under **Settings → Mode**. Every
connection starts in **Chat**: the thread has no tools. The line under the title
shows what the server has confirmed.

**Developer** gives the dedicated thread its normal tools. It is off unless the server was
started with `T3_ALLOW_TOOLS=1`, and then still asks for confirmation each time:

```bash
T3_ALLOW_TOOLS=1 VOICE_MODE=t3 PORT=7862 ./start.sh
```

(Before this version, `T3_ALLOW_TOOLS=1` turned tools on by itself. Now it only
allows the switch.)

**Treat Developer as full access to your account.** A provider configured with
`--dangerously-skip-permissions` runs commands without asking, and a misheard
sentence would be one of those commands. For the same reason Chat does not rely
on T3's approval mode: it writes Claude Code deny rules for every tool into the
thread's folder. The rules cover the tools known when this was written; a tool
added later by Claude Code would not be denied.

- Switching stops the running turn and detaches the thread's provider session,
  because a live session keeps the rules it has when rules are lifted. T3 resumes
  the same conversation in a new process: thread and history are kept, and both
  modes share them.
- The mode belongs to the server, not the tab: Developer switched on in one tab
  applies to every open tab, and each of them shows it.
- The server returns to Chat when you end the call, reload, reconnect or close
  the page, and on `./stop.sh`. Connecting from a second tab does too.
- Something started in Developer (a background process, a changed file) stays.
  Going back to Chat doesn't undo it.
- If the bot is killed while in Developer, the thread keeps its tools until the
  next `./start.sh` or `./stop.sh`.

| Variable | Default |
|---|---|
| `T3_MODEL` | `claude-sonnet-5-6` (applies when the thread is created; change it in T3 afterwards) |
| `T3_URL` | `http://127.0.0.1:3773` (loopback only) |
| `T3_STATE_DIR` | `~/.local/state/pipecat-voice-assistant` |
| `T3_ALLOW_TOOLS` | unset (`1` allows Developer mode) |

Measured on one run each, synthesized speech in headless Chrome: end of speech to
audible reply 1.2–2.3 s for short questions, 3.4–3.8 s for a story request that
was split in two; bot silent 0.4–0.55 s after the user started talking; T3 turn
reported interrupted 0.3–0.5 s after that.

Limitations:

- The protocol is T3's internal one, tested with T3 Code 0.1.17. An update can
  break it.
- With T3's response streaming set to `turn` instead of `paragraph`, nothing is
  spoken until the whole reply is ready.
- An interrupted reply may continue on screen in T3 a little past what you heard.
- A pause mid-sentence can send T3 two messages, the first one interrupted.
- The thread starts with a visible message asking for short spoken replies. If
  T3 compacts a long history, the model may drift from that style.
- Questions or approval requests can't be answered by voice; answer them in T3.

`./tests/run.sh` works against a T3 mode instance too, and adds test messages to
the voice thread. `./tests/run.sh ui` tests local mode's screen.

## Web client

This describes local mode; [T3 mode](#which-conversation) has its own screen.

The page connects as soon as it loads. The transcript fills the page; below it
are three dots that move with the bot's voice, one line saying what is happening
(listening, hearing you, thinking, speaking), and a box to type in instead of
talking. An interrupted sentence ends in "…". The transcript follows new text
only while you are at the bottom.

| Control | Effect |
|---|---|
| Microphone | Mutes: the browser stops capturing, the server drops unfinished speech, and the call and history stay |
| **End call** / **Connect** | Ends or starts the session |
| **Stop speaking** | Interrupts the reply (in T3 mode, also the running turn) |
| **Events** | A drawer with connection and device details and a log to filter, pause or clear. It keeps the last 500 entries, in the page only, with tokens redacted and no transcript text |
| **Settings** | One of the English Kokoro voices, with a preview; stored in the browser. The mic is muted while a preview plays |

In T3 mode the Events log and device details are under
**Settings → Diagnostics**.

If the microphone is blocked or missing, the page still connects and says how to
fix it. If the browser holds back audio, clicking anywhere starts it.

## How it works

Browser microphone → WebRTC → VAD and end-of-turn → Whisper → Qwen → Kokoro →
browser speaker.

| Part | Setting |
|---|---|
| Transport | Pipecat SmallWebRTC, bound to 127.0.0.1:7860 |
| UI | Own client in `client/`, built on `@pipecat-ai/client-js` and `small-webrtc-transport`, served at `/client` |
| VAD | Silero defaults: confidence 0.7, start 0.2 s, stop 0.2 s, min volume 0.6 |
| End of turn | Smart Turn v3 defaults: 3 s silence fallback, 500 ms pre-speech, 8 s max segment |
| Interruption | Pipecat default: user speech cancels the reply and playback |
| Speech to text | faster-whisper `large-v3-turbo`, CUDA, `int8_float16`, language `en` |
| LLM | Ollama `qwen3.5:4b` through `/v1`, `reasoning_effort: none` (thinking off) |
| Prompt | `SYSTEM_PROMPT` in `server/bot.py`: short spoken-style replies |
| Text to speech | Kokoro ONNX on the CPU, voice `af_heart`, speed 1.0; selectable in Settings |
| Greeting | The bot greets you when the client connects |

Optional overrides are in `server/.env.example`.

**Ollama.** The bot uses Ollama's own settings and changes none of them. The
baseline machine ran Ollama 0.40.19 with `OLLAMA_CONTEXT_LENGTH=32768`; a
different context length changes GPU memory use. The bot asks Ollama to keep the
model loaded for 10 minutes when a session starts. `start.sh` expects Ollama on
`127.0.0.1:11434`.

**MCP.** There is no MCP or tool-calling integration in the local mode.

## Network and privacy

Audio, text and models stay on the computer at run time, and the page loads and
contacts nothing but the local server (enforced by a Content-Security-Policy), so
it works without internet access. Installing and updating download packages and
models.

The client uses its own small microphone manager (`client/src/media.js`) instead
of the SDK's default, which downloads a script from Daily's servers. Python
package telemetry from Hugging Face is turned off, as is ONNX Runtime's, which
otherwise reports to `mobile.events.data.microsoft.com` (`ORT_DISABLE_TELEMETRY=1`,
set in `env.sh` and `bot.py`). v0.1.0 did not turn that off.

There is no authentication. Keep it bound to localhost. Requests whose `Host` is
not a loopback name, or that come from another site's page, are refused.

This section describes the default local mode; [T3 mode](#t3-mode) sends text to
a cloud model.

## Measurements

Synthesized speech in headless Chrome on an RTX 5080. The table is the v0.1.0
baseline (stock client, three runs). One run with this client gave 0.94–1.1 s for
short questions, 2.6 s for the story and 0.51 s to interrupt.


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
- A sentence appears in the transcript once it has been spoken.
- There is no microphone or speaker picker; the browser's defaults are used.
- The transcript is not saved, and a new session starts a new conversation.
- A session stays open until you end it or close the page, even when idle.
- A preview can be picked up by the assistant if the mic is unmuted during it.
- Tested in Chrome only.
- One Whisper model is shared by all tabs; it isn't meant for several users.
- Changing language needs a code change in `server/bot.py` and a matching voice.

## Versions and provenance

This is an independent repository, not a fork. It contains no upstream source
tree and no patches: all behaviour changes are subclasses, routes and middleware
in `server/bot.py`, and the web client in `client/`.

| Component | Pinned by |
|---|---|
| Template | `pipecat init quickstart` from Pipecat 1.19.0, then rewritten for local services |
| Web client packages (`client-js` 1.20.0, `small-webrtc-transport` 1.12.1) | `client/package-lock.json` |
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
