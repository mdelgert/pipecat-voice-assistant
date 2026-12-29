# pipecat-voice-assistant

<p align="center">
  <img src="docs/images/banner.svg" width="100%" alt="Your own local AI assistant. Talk or type. Self-hosted, private, on your own GPU.">
</p>

<p align="center">
  <a href="https://github.com/mdelgert/pipecat-voice-assistant/actions/workflows/ci.yml"><img src="https://github.com/mdelgert/pipecat-voice-assistant/actions/workflows/ci.yml/badge.svg?branch=master" alt="CI status"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-GPLv3-5433ee" alt="License: GPLv3"></a>
  <a href="https://github.com/mdelgert/pipecat-voice-assistant/pkgs/container/pipecat-voice-assistant"><img src="https://img.shields.io/badge/docker-ghcr.io-55bdff" alt="Docker image on ghcr.io"></a>
</p>

<p align="center">
  <b><a href="#install">Install</a></b> ·
  <b><a href="docs/QUICKSTART.md">Quick start</a></b> ·
  <b><a href="docs/DOCKER.md">Docker</a></b> ·
  <b><a href="#mcp-servers">MCP tools</a></b> ·
  <b><a href="docs/T3_CODE.md">T3 Code</a></b> ·
  <b><a href="docs/REMOTE_ACCESS.md">Phone and remote use</a></b> ·
  <b><a href="CHANGELOG.md">What's new</a></b>
</p>

A **self-hosted, local AI assistant** for your own computer. Talk or type in the
same conversation, in your browser, and let it use tools through
[MCP](https://modelcontextprotocol.io). Speech recognition, speech synthesis and,
by default, the language model all run on your own GPU.

## Install

On Linux with an **NVIDIA or AMD** graphics card, paste this into a terminal:

```bash
bash -c "$(curl -fsSL https://raw.githubusercontent.com/mdelgert/pipecat-voice-assistant/master/scripts/get-docker.sh)"
```

That is all. It finds your graphics card, offers to install Docker and anything else
that is missing, downloads a language model, and opens the chat page when it is
ready. It asks before using `sudo`. The first run downloads several gigabytes, so
give it a few minutes.

On **Windows** with an **NVIDIA** card, paste this into PowerShell instead
([details](docs/WINDOWS.md)):

```powershell
irm https://raw.githubusercontent.com/mdelgert/pipecat-voice-assistant/master/scripts/get-windows.ps1 | iex
```

- **To talk**, click the waveform button and allow the microphone. A headset avoids
  the assistant hearing itself. Or just type.
- **To update**, run the same command again. Chats and settings stay.
- **Private:** only this computer can open the page until you set up
  [remote use](docs/REMOTE_ACCESS.md).
- **`curl` not found?** On Ubuntu or Debian: `sudo apt install curl`.

<table>
  <tr>
    <td width="33%" valign="top"><img src="docs/images/icons/voice.svg" width="48" alt=""><br><b>Talk or type</b><br>Real-time voice and text in one chat. Switch whenever you like.</td>
    <td width="33%" valign="top"><img src="docs/images/icons/interrupt.svg" width="48" alt=""><br><b>Just interrupt it</b><br>Talk or type over a reply and it stops to listen.</td>
    <td width="33%" valign="top"><img src="docs/images/icons/private.svg" width="48" alt=""><br><b>Private by default</b><br>Local speech, a local model and chats saved on your computer.</td>
  </tr>
  <tr>
    <td valign="top"><img src="docs/images/icons/models.svg" width="48" alt=""><br><b>Choose the model</b><br>Qwen in <a href="https://ollama.com">Ollama</a> by default. OpenAI, Claude, LiteLLM or any OpenAI-compatible server, per chat.</td>
    <td valign="top"><img src="docs/images/icons/tools.svg" width="48" alt=""><br><b>Tools</b><br>Connect MCP servers. A server can ask you to confirm or fill something in, on screen.</td>
    <td valign="top"><img src="docs/images/icons/phone.svg" width="48" alt=""><br><b>On your phone too</b><br>Set a sign-in and HTTPS to use it from another device.</td>
  </tr>
</table>

## See it in action

![A chat in which the assistant checked a calendar and the weather with two tool calls](docs/images/chat.png)

<table>
  <tr>
    <td width="43%"><img src="docs/images/settings.png" alt="The Settings window on its Voice tab, with a voice picker and two switches"></td>
    <td width="14%"><img src="docs/images/phone.png" alt="The page at phone size in voice mode, with a green microphone and sound wave"></td>
  </tr>
  <tr>
    <td>Voice, models, MCP servers and access in Settings</td>
    <td>Voice mode on a phone</td>
  </tr>
</table>

The calendar and weather tools shown are demo MCP servers; only a clock is included.

Built with [Pipecat](https://github.com/pipecat-ai/pipecat) for Omarchy (Arch
Linux) with an NVIDIA GPU. Tested on an RTX 5080 (16 GB). On AMD it
runs in Docker, tested on a Radeon AI PRO R9700 (32 GB).

## Requirements

- Linux. The installer can set up Docker on Ubuntu, Debian, Fedora, CentOS, RHEL and
  Arch, and opens Docker's instructions on others.
- Or Windows 10 (21H2) or 11 with an NVIDIA card, through WSL 2. New: the installer is
  tested, but not yet a conversation on a real Windows computer.
- A graphics card for speech recognition: NVIDIA with a working driver, or AMD.
- Its memory: about **7 GB** with the default local model (8 GB on AMD), or **2 GB**
  (3 GB on AMD) with a model that runs elsewhere. Less is untested.
- Free disk: about 20 GB, or 35 GB on AMD.

## Other ways to install

[docs/DOCKER.md](docs/DOCKER.md) has the installer's options and how to build from a
clone.

### Native, for advanced use (Omarchy with NVIDIA only)

```bash
bash -c "$(curl -fsSL https://raw.githubusercontent.com/mdelgert/pipecat-voice-assistant/master/scripts/get-native.sh)"
```

It puts the code in `~/pipecat-voice-assistant` (or `VOICE_DIR`) and runs
`install.sh`, which checks the machine (`scripts/preflight.sh`, which changes
nothing), asks before using `sudo` and before downloading (about 3 GB of Python
packages and 1.9 GB of speech models, all inside that folder). Then run `./start.sh`
in that folder and open <http://localhost:7860/client/> in Chrome.

`install.sh`'s options go after `--`, for example
`bash -c "$(curl -fsSL …)" -- --port 7870 --launcher`: `--ref <tag>`, `--port N`,
`--launcher`, `--service` (start the backend at login) and `--yes`.

## Run (native)

For Docker, see [Everyday](docs/DOCKER.md#everyday).

| Command | Effect |
|---|---|
| `./start.sh` / `./stop.sh` | Start in the background / stop and free GPU memory |
| `./update.sh [--ref <tag>]` | Update, reinstall, restart if it was running |
| `./scripts/preflight.sh` | Say what is missing |
| `./scripts/service.sh enable\|disable\|status` | The optional login service |
| `./scripts/offline.sh enable\|disable\|status` | Voice [without a network](#without-a-network) |
| `./scripts/launcher.sh install\|remove` | The optional launcher entry |
| `./uninstall.sh` | Remove service, launcher and downloads; `--purge` also removes settings, keys and chats |

## The page

- **Sidebar**: your chats, newest first. New Chat, rename (✎), delete (✕), and
  click one to carry on with it. **Settings** and **Sign Out** are at its foot. ☰
  hides it.
- **Composer**: one picker for the provider and model that answer this chat, the
  message (Enter sends, Shift+Enter for a new line) and, at the far right, the
  waveform button. Typing turns it into Send.
- **Two modes.** The waveform button (or Ctrl+Shift+V) enters and leaves **voice
  mode**: replies are spoken and a microphone button mutes and unmutes. In **text
  mode** nothing is captured or spoken. Leaving voice mode keeps the chat and
  anything typed (an ✕ appears for it while there is a draft).
- **Microphone button**: green while listening, red when muted, with a blue ring
  while the assistant speaks. To cut a reply off, talk over it, press **Stop
  speaking** or Esc, or send a new message.
- The bin at the top deletes the open chat. **Reconnect** appears if the session
  ends. If the network drops, the page says so and connects again when it is back.
- **Under a reply**, "tool calls" opens to show which tools ran, how long they
  took and the names of what was sent, never the values or results.
- **Settings** (in the sidebar): voice and microphone, models, MCP servers, instructions and access,
  with a link to the **API documentation** (`/docs`, behind the same sign-in) and the
  running version, which links to this repository. ✕, Esc or a click outside returns
  to your chat; unsaved edits are asked about first.

## Models

Choose in the composer; set up in **Settings → Models**. **Add a model**, pick the
type, and **Connect**: that lists the provider's models without sending anything
you said, then pick one and **Save**. Each row says whether it is set up and where
your chats go; **Ready** does not mean tested, so use **Test** for that. **New
chats use** picks the default. Untick **Offer in chats** to keep a model without
offering it, and **Add another model** to reuse its address and key.

| Provider | Needs | Tested against |
|---|---|---|
| Ollama (default) | Ollama running | the real thing |
| OpenAI | API key, model name | a stand-in server only |
| Claude | API key, model name | a stand-in server only |
| LiteLLM | a LiteLLM proxy on port 4000, model name | a stand-in server only |
| Custom | any OpenAI- or Anthropic-style address | a stand-in server only |

- Choosing a model is all it takes: the chat carries on with it. One that is not on
  this computer is sent the chat's text, what you say next and your tools' results,
  never your audio. A banner names where it goes for as long as it is in use.
- An API key is optional, except for OpenAI and Claude themselves. If another service
  turns out to need one, **Connect** or **Test** says so.
- A proxy at a local address may still send data elsewhere. The LiteLLM preset shows
  the banner for that reason, as do Ollama's `cloud` models. For another local
  proxy, set `"off_machine": true` on its entry in `providers.json`.
- An address can be `http` or `https`, on this computer, your network or anywhere, for
  example `http://192.168.1.20:11434/v1`. **Over `http` to another computer, the key
  and the chat cross the network unencrypted:** use it only on a network you trust.
- The model is given the newest 16 turns of a chat, words only.

## Settings files

All in `~/.config/pipecat-voice-assistant/`, readable by you alone:

| File | Holds |
|---|---|
| `config.env` | `KEY=value` lines, below ([example](config.env.example)) |
| `providers.json`, `secrets.json` | Providers from the page, and their keys |
| `mcp.json`, `tokens/`, `oauth/` | MCP servers and their sign-ins |
| `instructions.json` | Your instructions, if you changed them |
| `auth.json`, `sessions.json`, `network.json` | The sign-in (hashed) and who may connect |

Chats are in `~/.local/share/pipecat-voice-assistant/chats.db`. Keys and tokens
are stored as plain text in private files, not encrypted; they are never sent to
the page, and changing a provider's or server's address forgets them.

| `config.env` key | Default |
|---|---|
| `PORT` | `7860` |
| `VOICE_HOST`, `VOICE_HOSTS` | unset: this computer only, no proxy names ([remote use](docs/REMOTE_ACCESS.md)) |
| `PIPECAT_ICE_SERVERS` | none |
| `VOICE_IDLE_SECONDS` | `180` (5 to 3600) |
| `KOKORO_VOICE`, `WHISPER_MODEL` | `af_heart`, `large-v3-turbo` |
| `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY` | unset. A URL adds a "From config.env" provider and makes it the default |
| `LLM_REASONING_EFFORT` | `none` for a local model, unset otherwise |
| `MCP_CONFIG` | `mcp.json` in the folder above |
| `LOG_LEVEL` | `INFO`. `DEBUG` also writes speech and tool results to disk |

The environment wins over the file.

## MCP servers

A new install starts with one server, a **clock** (`time`), so you can try "What time
is it in Tokyo?" straight away. To talk to your coding agents, see
**[Connect T3 Code](docs/T3_CODE.md)**. To check the connection with a test server, see
**[Run a test MCP server](docs/MCP_EVERYTHING.md)**.

To add your own, in **Settings → MCP Servers**, choose
**Add a server** and give its address: `http://127.0.0.1:port/mcp` for one on this
computer, or any other `http` or `https` address. **Over `http` to another computer,
tokens and tool data cross the network unencrypted.** The **Sign in** button (OAuth) needs
`https` there; no sign-in or a pasted token works over either. The assistant asks the
server what it needs, wherever it is:

| Status | What to do |
|---|---|
| Connected, no sign-in needed | Nothing |
| Sign in needed | **Sign in**; the server's page sends you back |
| Sign-in expired or revoked | **Sign in again** |
| Needs a token | **Add token**, paste it, then **Test** |
| The token was refused | Paste a new one |
| Could not reach the address | Check the server is running and the address |

Every tool an enabled server offers is available to the assistant, including ones
it adds later. There are no permission settings here: what you may do is decided by
the server and the sign-in you give it. Open a server to see its tools, or turn off
**Enabled** to stop using it. When a server needs attention, a
button at the top takes you there. If two servers offer a tool with the same
name, only the first one's is used.

OAuth tokens are kept in the `oauth/` folder beside your settings, and renewed by
themselves where the server allows it; otherwise you are asked to sign in again
when they expire. **Sign out of …** deletes them. A server whose sign-in page is
on this computer (a local server such as T3 Code) can only be signed in to from a
browser on this computer, at `http://127.0.0.1:port/client/`. A server that does
not let apps register themselves needs a token instead.

The page writes `mcp.json`. A server that runs a local command can only be added
there by hand, so that a web page can never decide what your computer runs.
[`mcp.example.json`](mcp.example.json) is what a new install starts with: the
[clock](https://github.com/modelcontextprotocol/servers/tree/main/src/time). It is
added only when there is no `mcp.json`, so remove it or turn it off and it stays that
way. In Docker it uses the time zone in `TZ` in `.env`, which the installer sets.

Each entry under `mcpServers` is a local command (`command`, `args`, `env`) or an
HTTP server (`url`, `headers`, `bearerTokenFile`). `${NAME}` is read from the
environment.

| Field | Meaning |
|---|---|
| `parameters` | Per tool, the optional arguments the model may use |
| `arguments` | Per tool, values that are always sent |
| `timeout` | Seconds to wait for a call (60) |
| `disabled` | `true` to keep an entry but not use it |

- **A tool runs when the model calls it. The app asks for no click first.** The
  model is always told to change something only when you ask for it, and to check
  with you when that is unclear. That is guidance, not a lock, and a small local
  model does not always follow it. Connect only servers you trust, sign in with no
  more access than you need (such as **Read only**), and turn off **Enabled** for a
  server you are not using.
- **A server can ask you itself** (MCP elicitation): to confirm, to fill in a short
  form, or to open a link. The dialog names the server and shows what it sent. You
  answer on screen: **Accept**, **Decline** or **Cancel**. It is cancelled after 2
  minutes, if the screen locks or if the page closes. Nothing is answered for you,
  and a link is shown in full and opened only when you press **Open link**. A form
  or link the app cannot show faithfully is refused.
- Tool results can contain instructions written by someone else.
- A tool the server refuses is reported to the model as failed; nothing else stops.
- Every tool costs the model time and context. A server with many tools slows a
  small local model and can confuse it: disable servers you are not using.
- `readOnlyHint` is the server's own word that a tool only reads. Such a call is
  dropped if you talk over the reply, and tried again after a reconnect. Any other
  call, including from a tool that declares nothing, carries on and is never tried
  again. A timed-out or interrupted call may still have happened on the server.
- A server that fails to connect only loses its own tools; the page says why.

Some servers need an older MCP library than others, which `uvx --with "mcp<2"`
gives them. A server's first run may download it, which can exceed the 15 s connection
limit; reconnect after it has finished.

**Coming from an earlier version:** the `allow` and `confirm` lists are removed
from `mcp.json` at the next start, and the original is kept beside it as
`mcp.json.before-tool-permissions`. Tools you had turned off become available, and
tools that used to wait for a click no longer do. To go back to an earlier
version, restore that file.

## Instructions

**Settings → Instructions** holds the one set of instructions used for every chat.
Edit and **Save**, or **Restore default**. A change applies from the next
connection. One rule is always sent with it, whatever it says: change something
only when you ask, and check first when that is unclear. (The voice library adds a
short note of its own about tools that are still running.)

If you had edited a profile of an earlier version and it was in use, your text
becomes your instructions, with the tool rules after it, and the old file is kept
as `instructions.json.bak`. A built-in profile you never edited, Research for
example, is replaced by the default.

## Sign-in (optional)

The sign-in is **off by default**: only this computer is served, with no account or
password; anyone else gets `403`. Turn it on in **Settings → Access** by setting a
username and password; every page, API and voice connection then asks for it. Once
signed in, Settings does not ask for the password again. See
[docs/REMOTE_ACCESS.md](docs/REMOTE_ACCESS.md).

## Phone and remote use

Set a sign-in and `VOICE_HOST=0.0.0.0`, then let your firewall or reverse proxy
through (name a proxy in `VOICE_HOSTS`). Talking from another device needs HTTPS. See
**[docs/REMOTE_ACCESS.md](docs/REMOTE_ACCESS.md)**; every start, stop and update
command is in **[docs/QUICKSTART.md](docs/QUICKSTART.md)**.

## The microphone

- **Settings → Voice** has two switches, kept per browser: **Start in voice mode**
  (on by default) and **Start with microphone muted** (off by default). So a new
  browser asks for the microphone when the page opens. They apply when the page is
  opened and to a new chat. A browser used before this release stays muted at the
  start unless it had asked for the microphone.
- Muting releases the device. So do leaving voice mode, a voice preview, a lost
  device, a locked screen and 3 minutes with nothing said; after any of these, and
  after a dropped connection, it stays muted until you unmute it.
- Only one page can be connected. A newer one ends the older one's session.
- Screen locking is detected from Hyprland. Elsewhere only the idle timeout applies.
- Anything heard as speech counts as activity. Mute when you step away.

## Privacy

With the default local model and no remote tools, audio, text and models stay on
the computer, and the page loads nothing from elsewhere. Telemetry from Hugging
Face and ONNX Runtime is turned off.

Chat history is saved on this computer, unencrypted, until you delete it: what
you typed or said, the replies, and tool names. Not audio, and not tool arguments
or results (a reply may repeat them). Deleting a chat overwrites it in the
database; backups and disk snapshots are yours to manage.

`logs/bot.log` records connections, tool names and errors, not speech or tool
results. `LOG_LEVEL=DEBUG` changes that: it writes both to disk.

Without a sign-in, **anyone who can use this computer can read your chats and
change settings**; only this computer is served, and requests from another site's
page are refused. Set one in Settings → Access before sharing the computer.

## Without a network

Once the models are downloaded, everything runs with the cable out and Wi-Fi off, on the
computer that runs the assistant. Voice needs one thing for that: browsers do not send it
over `127.0.0.1`, so there has to be another local address.

- **Docker:** the small `offline` container keeps one up. Nothing to do. An install from
  before it gets it with the next update.
- **Native:** the installer offers to add one, with `sudo`. To do it later:

  ```bash
  ./scripts/offline.sh enable    # or: disable, status
  ```

  It installs a system service that adds the address `10.254.254.1` to this computer, which
  no other computer can reach.

Remote models and MCP servers on other computers do need the network. The ones that do
not answer do not hold up the rest.

## How it works

![You talk, Whisper turns it to text, the language model answers and can use your MCP tools, Kokoro speaks, and you hear it](docs/images/how-it-works.svg)

Browser microphone → WebRTC → VAD and end-of-turn → Whisper → language model
(with MCP tools) → Kokoro → browser speaker.

| File | Holds |
|---|---|
| `server/bot.py` | One session: the pipeline and the microphone |
| `server/speech.py` | Local Whisper and Kokoro |
| `server/llm.py` | Provider → model service, the prompt, connection test |
| `server/transcript.py` | What gets recorded and streamed to the page |
| `server/store.py` | Chats in SQLite |
| `server/settings.py` | Providers, keys, MCP servers |
| `server/instructions.py`, `oauth.py` | The system prompt; OAuth sign-in |
| `server/web.py` | The API |
| `server/guard.py`, `auth.py`, `access.py` | Who gets in: origin checks, sign-in, sessions, the Access settings |
| `server/mcp_config.py`, `mcp_tools.py` | Tool rules and limits |
| `server/elicitation.py` | Questions a tool server asks |
| `server/mic.py` | When the microphone may stay on |
| `client/src/` | The page |

## Dependency checks

`scripts/audit.sh` looks up the locked Python and web packages in the public
advisory databases. CI runs it on every push and weekly, and Dependabot proposes
updates. An advisory with no fix is accepted only in that script, with its reason.

## Known limitations

- A small model sometimes gets details wrong, including dates and times it was
  given by a tool. Don't rely on it for anything that matters without checking.
- OpenAI, Claude and LiteLLM have not been tried against the real services.
- A pause mid-sentence can split one request into two.
- A resumed chat gives the model the words, not earlier tool results.
- No microphone or speaker picker, no search or export of history, no
  attachments. Replies are always spoken (Esc silences one).
- MCP text results only: no images, progress or questions from a server.
- Tested in Chrome only. Remote use is tested on one machine, not yet with a real
  phone or network.

## License

Copyright (c) 2026 Matthew Elgert. Licensed under the
[GNU General Public License, version 3](LICENSE). Third-party code is listed in
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). The Docker images also contain
proprietary NVIDIA and Intel libraries, which their makers allow to be passed on under
conditions: see the [license audit](compliance/AUDIT.md) before you redistribute one.

### Licensing status

As of 2026-12-29. This is a status note, not legal advice or a statement of full
compliance. The [license audit](compliance/AUDIT.md) has the details and sources.

- **Notices are being corrected.** Docker images published before 2.2.0 lacked license
  notices they are required to carry. Images from 2.2.0 on are built with them, and the
  older ones are being withdrawn.
- **NVIDIA and Intel libraries:** their makers permit redistribution only on conditions,
  which also apply to anyone who passes an image on.
- **Under investigation:** GPL code by other authors (Phonemizer, eSpeak NG, x264, x265)
  runs in the same process as those proprietary libraries. Whether the GPL allows
  distributing that combination is an open question. No violation on this point has been
  established, and neither has clear permission.

We are continuing the research, and will change what is distributed, or how, if the
evidence calls for it.
