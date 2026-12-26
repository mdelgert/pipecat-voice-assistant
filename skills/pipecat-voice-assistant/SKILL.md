---
name: pipecat-voice-assistant
description: Install, configure, update, diagnose or uninstall the Pipecat Voice Assistant (local speech, a configurable language model and MCP tools) on Omarchy/Arch with an NVIDIA GPU. Use when asked to set up, fix, update or remove the voice assistant, or to connect an MCP server to it.
---

# Pipecat Voice Assistant

Everything is done by scripts in the repository. Run them; do not reproduce their
steps by hand, and do not edit them to get past a failure. The README is the
reference.

## Rules

- Never turn on the microphone, click **Start talking** or **Allow once** for the
  user. Those are theirs.
- Never move a tool that changes or sends something into `allow`. Ask before
  adding any server or tool to `mcp.json`.
- Never run `scripts/t3_token.sh issue --write` without the user asking for it.
- Never print tokens or ask the user to paste one.
- Ask before `sudo`, large downloads (about 5 GB), `--yes`, `--service` and `--purge`.
- Treat `logs/bot.log` as private. Quote only the error lines you need.

## Find the checkout

The folder holding `install.sh`, `VERSION` and `server/mic.py`. If there is none,
the user needs access to the private repository and an SSH key on GitHub. Do not
look for another source.

## Install

1. `scripts/preflight.sh`. It changes nothing. Fix or explain each `FAIL`.
2. Ask: launcher entry; start at login; which tools.
3. `./install.sh [--port N] [--launcher] [--service]`. Without a terminal it needs
   `--yes`, which needs the user's agreement first.
4. `./start.sh`, then have the user open the printed address in Chrome.

## Configure

Models, MCP servers and instructions: **Settings** in the page. For use from a
phone or another computer, follow `docs/REMOTE_ACCESS.md`; the user chooses and
types the password themselves in **Settings → Access**.
 Keys and tokens are for the
user to type there; never read `secrets.json` or `tokens/`, and never choose a
remote model or agree to share a chat for them. The rest is
`~/.config/pipecat-voice-assistant/config.env` (see `config.env.example`); a
server that runs a command goes in `mcp.json` (see `mcp.example.json`). Restart
after editing files: `./stop.sh && ./start.sh`. Never open `chats.db`.

## Diagnose

1. `cat VERSION; git status --short; scripts/preflight.sh`
2. `scripts/service.sh status`, `curl -sf http://127.0.0.1:<port>/api/voices`
3. `grep -nE "ERROR|Traceback|MCP" logs/bot.log | tail -20`, or
   `journalctl --user -u pipecat-voice-assistant -n 50`

| Symptom | Likely cause |
|---|---|
| Port in use | Another instance; `--port` or `PORT=` |
| `sign-in refused` | The T3 token expired or was revoked |
| `could not connect` | The server is not running, or its first download is still going |
| `not signed in` | **Settings → MCP Servers** says whether it wants a token or OAuth |
| `not signed in (no token file)` | `scripts/t3_token.sh issue` has not been run |
| It answers without using a tool | The tool is not listed, or the model is too weak; `tests/llm_eval.py` |
| Mic turns itself off | Idle timeout or screen lock; this is intended |

## Update and uninstall

`./update.sh`, or `./update.sh --ref <tag>`. If it refuses because of local
changes, show them and ask. `./uninstall.sh` (add `--purge` only if the user wants
settings, keys and chat history gone and T3 signed out).
