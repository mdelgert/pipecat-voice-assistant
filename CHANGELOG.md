# Changelog

## Unreleased

- **No more Allow once click.** A tool of an enabled server runs when the model calls it,
  including one that changes, sends or deletes. The model is told to change something only
  when you ask, and to check when that is unclear; a small model does not always do so.
  Sign in with no more access than you need. `readOnlyHint` now only decides whether a
  call may be cancelled by speech and tried again.
- **Tool servers can ask you** (MCP elicitation, protocol 2025-11-25): a confirmation, a
  short form or a link to open, shown with the server's name. A call refused until you
  finish a step at a link offers that link.
- **Voice works with no network connected**, on the computer that runs the assistant. In
  Docker, a small `offline` container keeps a local address up, which WebRTC needs. The
  native installer offers a system service that does the same (`scripts/offline.sh`).
- **A voice connection that fails or drops** is shown: after 15 seconds instead of an
  endless "Connecting…", and after a few seconds instead of "Listening". The page connects
  again by itself when the network is back, with the microphone off.
- **Tool servers that do not answer** no longer hold up typing, or other servers' tools, for
  up to 15 seconds. The clock, and any `uvx` server with a pinned version, starts from the
  local cache first, so it works offline.
- **Model services and MCP servers can use `http` addresses** on other computers, such as
  `http://192.168.1.20:11434/v1`, not only `https`. Over `http`, keys, tokens and chats
  cross the network unencrypted. An OAuth sign-in to an MCP server there still needs
  `https`.

## 2.2.0 (2026-12-29)

- **Licenses:** a full [audit](compliance/AUDIT.md), complete third-party notices and an
  SBOM. The Docker images and the web page now carry the license texts they lacked. CI
  checks licenses on each pull request, in each image and weekly. Images from before 2.2.0
  lack required notices and are being withdrawn: use 2.2.0 or newer. See the
  [licensing status](README.md#licensing-status).
- **A voice connection that is never made** no longer leaves its session and network
  sockets open: it is given 60 seconds, then both are closed. A session that ends also
  always closes its connection.
- **One command to install** (`scripts/get-docker.sh`): it finds an NVIDIA or AMD card,
  offers to install Docker and NVIDIA's toolkit, sets up a language model, takes a free
  port and opens the page. New options: `--yes`, `--nvidia`, `--no-ollama`, `--no-open`.
- **Windows:** one PowerShell command (`scripts/get-windows.ps1`) sets the app up in an
  Ubuntu of its own in WSL 2, with shortcuts to start and stop it. NVIDIA only. See
  [Windows](docs/WINDOWS.md).
- **AMD:** Ollama can run in a container (`ollama` profile in `compose.amd.yaml`), so
  `--llm-url` is no longer required.
- **A clock is included:** without an `mcp.json`, one is made with the `time` MCP
  server. Remove it in Settings if you do not want it. In Docker, set `TZ`.
- New guide: [Connect T3 Code](docs/T3_CODE.md).
- **AMD GPUs:** the Docker image is tested on a Radeon AI PRO R9700, in a spoken
  conversation too. It now uses CTranslate2 4.9.5, the version the NVIDIA image has:
  about 30% faster there than 4.8.0, with 2.7 GiB of GPU memory instead of 1.6.
  `tests/gpu_speech.py` checks speech recognition on a GPU.
- **Adding a model:** an API key is asked for only where one is needed. An endpoint
  without one is ready as soon as it is saved, and one that wants a key says so.
- **All of a service's models** are in an ordinary list, in the add form and in each
  row. The old one showed only names matching the current model, and floated away
  from its field when scrolled.
- **Switching models** takes one step: the "Send this chat off this computer?" question
  is gone, and the chat reconnects by itself. The banner naming where a remote model
  sends the chat stays.
- The name of a custom endpoint is optional; its host is used.

## 2.1.0 (2026-12-28)

- **Settings no longer asks for the current password**, on any tab: being signed in
  is enough to change models, MCP servers, instructions and the sign-in, in the page
  and in the API (a `current` field is now ignored). From another device these
  changes still need HTTPS.
- `/docs` is dark, like the app, and `/openapi.json` carries the app's title and
  release.
- The version at the foot of Settings links to the repository.
- One-line installers: `scripts/get-native.sh` (Omarchy only) and
  `scripts/get-docker.sh`.
- Prebuilt images at `ghcr.io/mdelgert/pipecat-voice-assistant`, published for
  release tags.
- **Docker images** now use Python 3.14 and Node 26. The native install stays on
  Python 3.11. `huggingface-hub` is 2.8 and `rich` 15, with patch updates to others.
- **Tests:** the browser suites no longer depend on whether the screen is locked, and
  `tests/run.sh remote` approves an MCP server's OAuth sign-in over HTTPS.

## 2.0.0 (2026-12-28)

A generic voice assistant with MCP tools.

- **Fixed:** the conversation follows new messages and a reply as it grows.
  Scrolling up to read back holds your place.
- **Listening:** this computer only, unless `VOICE_HOST` says otherwise. **To keep
  using it from another device, set `VOICE_HOST=0.0.0.0`** (and a sign-in: without
  one only this computer is let in). The "Let other devices on my network connect"
  switch and the proxy name field are gone: use `VOICE_HOST`, `VOICE_HOSTS` and the
  firewall.
- **From another device, models and instructions** now need HTTPS and the current
  password to change, as MCP servers do.
- **Plain questions** are answered even with no tools: the default instructions no
  longer make the local model decline them or talk about tools.
- **Stopping** during a voice session takes a second, not 36 and a forced kill; the
  page says the assistant is stopping.
- **Reconnect** after the server ends a session no longer turns the microphone back on.
- **Ollama:** `install.sh` offers to start it with the computer.
- **Deploying:** `scripts/deploy.sh` updates the native and Docker copies on one
  computer with a backup, checks and rollback. Docker images carry their commit, and
  Settings shows it. CI now builds both images.
- **Ollama** is set up like any other provider. The "Sends data off this computer"
  switch is gone from model forms; consent behaves as before.
- **Text and voice modes**, switched at the far right of the composer. Text mode
  captures and speaks nothing. **New defaults:** the page starts in voice mode
  with the microphone on (both are switches in Settings → Voice); browsers used
  before stay muted at the start unless they had asked otherwise. Every on/off
  setting is now a switch.
- **New look:** navy and purple throughout, including the sign-in page. One
  composer holds the model picker, message, microphone and Send; the header has
  only the title and delete. Settings is in the sidebar. The microphone button
  shows ready, listening, speaking and muted, with a waveform. Replies are cut
  off with that button or Esc; there is no Disconnect button, and **Reconnect**
  appears when a session ends.
- **Dependencies** are scanned on every push and weekly (`scripts/audit.sh`), with
  Dependabot proposing updates. The unused `pipecat-ai[evals]` extra is gone.
- **Service:** `scripts/service.sh enable --boot` starts it with the computer and
  restarts it after a failure.
- **Password storage** is now Argon2id; an existing password keeps working and is
  converted the next time it is typed. See `docs/REMOTE_ACCESS.md` before going
  back to an earlier release.
- The page is served by the app's own routes on Uvicorn instead of Pipecat's
  development runner. A `.env` file is no longer read; use `config.env`.
- **API documentation:** `/docs` works (it was blank: the content security policy
  blocked its CDN files and inline script). Swagger UI is now served by the app
  itself, and Settings links to it. After updating, rebuild the client
  (`update.sh` does).
- **Settings:** the Diagnostics tab and its browser event log are removed; server
  logs are unchanged. Close is an ✕.
- **Version:** Settings shows the running release and, from a git checkout, its
  commit.
- **Remote use:** an optional username and password over every page, API and voice
  connection, set in **Settings → Access**; HTTPS reverse proxy setup in `docs/REMOTE_ACCESS.md`, and
  `docs/QUICKSTART.md` for native and Docker. A phone releases
  its microphone when locked or switched away from.
- **From another device:** over HTTPS and with the current password, a signed-in
  browser can change the username and password, and MCP servers and their
  sign-ins. Over plain HTTP from another device, MCP servers can no longer be
  changed. Network access and the first sign-in are still set on the computer.
- **Settings:** close by clicking outside, with unsaved edits asked about. An
  optional, off-by-default microphone on connect.
- Only models that are set up and switched on are offered in chats; a provider can
  have several.
- **MCP Servers** (was Tools): each shows whether it needs no sign-in, a token or
  OAuth; OAuth sign-in is new; offered tools are listed on opening.
- **Instructions:** one editable system prompt, with a default to restore. The
  earlier profiles are gone; an edited one in use is carried over and the old file
  kept. An unedited Requirements, Research or Execution choice becomes the default.
- **Models** are listed like MCP servers: add by type, connect, pick a model.
- MCP sign-in states say what to do next, a server that cannot register apps asks
  for a token, and a sign-in revoked mid-chat is reported. From a phone, a server
  whose approval page is on the computer says to sign in there, and no longer
  sends the phone to `127.0.0.1`. An empty tool result is
  no longer called a failure, and a refused write no longer counts as done.
- **Tool permissions are gone:** every tool of an enabled server is available,
  and the server and its sign-in decide what may be done. A tool the server does
  not declare read-only still needs a click. The `allow` and `confirm` lists are
  removed from `mcp.json` at start, with the original kept beside it.
- **Fixes:** no more stuck "Thinking…" after a model error; closing the chat list
  on phones; screen-lock muting when a computer opens the page by its network
  name; restart and stop wait for an approved change; sign-in codes are left out
  of the access log; logs are private and start over; keys are not sent over plain
  http by `start.sh`; `ANTHROPIC_AUTH_TOKEN`, `OPENAI_ORG_ID` and similar variables
  no longer reach the providers you enter.
- **Docker Compose** as an alternative to the native install (`docs/DOCKER.md`).
- `Dockerfile.amd` and `compose.amd.yaml` for AMD GPUs. **Experimental and
  untested on an AMD GPU:** the image builds and CPU checks pass, but speech
  recognition and a spoken conversation have never been run on one.
- One dark chat: type or talk, with a live transcript and the violet bars above
  the input. Royal blue accents.
- Chats are saved locally in SQLite, with a collapsible history panel: new,
  resume, rename, delete. Older versions saved nothing.
- Choose who answers in the header: Ollama, OpenAI, Claude, LiteLLM or a custom
  address, set up in Settings with a connection test. A remote one gets a chat
  only after you agree.
- Add, sign in to, test and permit MCP servers in Settings.
- A confirmation no longer needs the microphone on; it still needs a click, and a
  locked screen or closed page refuses it.
- An empty answer from the model is retried once, then admitted, never silent.
- Any OpenAI-compatible language model (`LLM_BASE_URL`, `LLM_MODEL`), local Qwen
  by default.
- MCP servers in `mcp.json`, deny by default, with on-screen confirmation for
  anything listed under `confirm`.
- **Removed:** T3 mode, the dedicated thread, Follow T3, pinned threads, Chat and
  Developer modes, and the private T3 WebSocket client. `VOICE_MODE`, `T3_*` and
  `OLLAMA_*` settings are ignored.
- The log no longer records speech or tool results.
- `LOG_LEVEL` can be set in `config.env` or for Compose.
- When Ollama does not have the chosen model, connecting says which
  `ollama pull` to run.
- `config.env` written by the installer is readable by you alone.
- Pipecat is held to 1.19.
- Licensed under GPL version 3.
- **Upgrading from an earlier candidate:** `scripts/t3_token.sh` and its example
  settings are removed. If you issued a token with it, revoke it with
  `t3 auth session revoke`.
- Documented: a proxy on another machine, the firewall rule it needs, and
  troubleshooting (`docs/REMOTE_ACCESS.md`).

## 1.0.0-rc.1 (candidate, not released)

### Microphone safety

- The microphone is off until **Start talking**: not on load, reload, Back,
  reconnect or backend restart.
- It releases on Mute, Disconnect, a voice preview, a lost device, a locked screen
  and after 3 idle minutes, enforced by the page and the server.
- Confirmations for threads with their own permissions last one session.
- One connected page at a time.

### Packaging

- `install.sh` options: T3-only without Ollama (the default), local, version pin,
  launcher, login service. Preflight, saved settings, `uninstall.sh`,
  `update.sh --ref`.
- A skill for AI coding agents, CI checks and a clean-machine test plan.

### Changed since the first T3 mode screen

- T3 mode's screen is now a waveform, the conversation's title, **Mute**,
  **Reconnect** and **Settings**: no transcript or text box. Events moved to
  Settings → Diagnostics. Local mode's screen is unchanged.
- A thread can be pinned, with confirmation. It keeps its own permissions; the
  bot's tool rules and modes stay with its dedicated thread.
- An archived or deleted conversation is reported, never replaced silently.
- Code blocks split across a streamed reply are no longer read aloud.
- **Follow T3**: speech goes to the thread open in the T3 desktop app, and to
  none when that is unclear.
- Fixed: stopping a reply that T3 was still writing only paused it.
- `tests/selection_probe.py` and `tests/run.sh follow`.

### Added

- Optional [T3 mode](README.md#t3-mode) (`VOICE_MODE=t3`): talk to a dedicated
  thread in the local T3 Code server, with streamed spoken replies and barge-in.
  The default local mode is unchanged.
- T3 mode: **Chat** (no tools, the default) and **Developer** modes. Developer
  needs `T3_ALLOW_TOOLS=1` on the server and a confirmation, and ends with the
  session. `T3_ALLOW_TOOLS=1` no longer turns tools on by itself.
- Events drawer with diagnostics, filter, pause and clear.
- Typing a message, and a **Stop speaking** button.
- `tests/run.sh t3`.

### Changed

- Conversation-first dark layout in T3 Code's colors, with an audio waveform and
  the Pipecat Playground's transcript layout.
- Muting now also discards speech the server had not finished processing.
- The server no longer ends a session after 5 idle minutes.
- Requests with a non-loopback `Host` or another site's `Origin` are refused.

## v0.2.0 (2026-12-24)

Minimal web UI on a fully local voice assistant.

### Added

- Own web client in `client/`, built on the Pipecat client SDK
  (`@pipecat-ai/client-js` 1.20.0, `small-webrtc-transport` 1.12.1).
- Connects on page load; still connects, and explains what to do, when the
  microphone is blocked or missing or the browser holds back audio.
- Voice activity status, mute, end/reconnect and a transcript that marks
  interrupted sentences.
- Settings with 28 English Kokoro voices, preview and a saved choice.
- `tests/run.sh ui` checks the controls, voice selection and permission fallbacks.

### Changed

- Replaces the stock Pipecat client at `/client`; video, metrics and logs are
  no longer shown.
- The page loads and contacts only the local server, so it no longer needs
  internet access to open.
- Installing and updating now need Node.js and npm to build the client.

### Fixed

- ONNX Runtime telemetry is disabled. It is on by default and sends data to
  Microsoft (`mobile.events.data.microsoft.com`), so **v0.1.0, and any install
  still running it, is not fully local**.

### Upgrading from v0.1.0

Run `./install.sh`, then `./start.sh`. From an existing checkout,
`git pull` first: v0.1.0's `update.sh` does not build the client.

### Not included

MCP or tool calling, and cloud models.

### Known limitations

See [Known limitations](README.md#known-limitations). Tested only in Chrome with
synthesized speech; a real microphone and speakers have not been measured.

## v0.1.0

Baseline: fully local Pipecat voice assistant with the stock Pipecat client.
