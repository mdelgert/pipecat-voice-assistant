---
name: pipecat-voice-assistant
description: Install, configure, update, diagnose or uninstall the Pipecat Voice Assistant (local speech to T3 Code or a local model) on Omarchy/Arch with an NVIDIA GPU. Use when asked to set up, fix, update or remove the voice assistant.
---

# Pipecat Voice Assistant

Everything is done by scripts in the repository. Run them; do not reproduce their
steps by hand, and do not edit them to get past a failure.

## Rules

- Never turn on the microphone, click **Start talking**, or confirm a conversation
  for the user. Those are theirs.
- Never set `T3_ALLOW_TOOLS`, write deny rules, or change T3 Code, Ollama or
  firewall settings.
- Never print tokens or ask the user to paste one. No step needs an API key.
- Ask before `sudo`, large downloads (about 5 GB), `--yes`, `--service` and `--purge`.
  `sudo` needs the user: if it prompts for a password, have them run the command.
- `logs/bot.log` holds what the user said. Quote only the error lines you need.

## Find the checkout

Look for the folder holding `install.sh`, `VERSION` and `server/mic.py`. If there is
none, the user needs access to the private repository and an SSH key on GitHub:

```bash
git clone --branch <tag> git@github.com:mdelgert/pipecat-voice-assistant.git
```

If the clone is refused, stop and say they need access. Do not look for another source.

## Install

1. `scripts/preflight.sh --mode t3` (or `local`). It changes nothing. Fix or explain
   each `FAIL` before going on.
2. Ask: T3 mode or local model; launcher entry; start at login.
3. `./install.sh --mode t3 [--port N] [--launcher] [--service]`. Without a terminal
   it needs `--yes`, which needs the user's agreement first.
4. `./start.sh`, then have the user open the printed address in Chrome.

## Configure

Settings are `KEY=value` lines in `~/.config/pipecat-voice-assistant/config.env`;
`config.env.example` lists them. Restart with `./stop.sh && ./start.sh`.

## Update

`./update.sh` on a branch, `./update.sh --ref <tag>` for a tagged install. If it
refuses because of local changes, show them and ask; do not discard them.

## Diagnose

1. `cat VERSION; git status --short; scripts/preflight.sh`
2. `scripts/service.sh status`, `curl -sf http://127.0.0.1:<port>/api/voices`
3. `grep -nE "ERROR|Traceback" logs/bot.log | tail -20`, or
   `journalctl --user -u pipecat-voice-assistant -n 50`

| Symptom | Likely cause |
|---|---|
| Port in use | Another instance; `--port` or `PORT=` |
| "Conversation unavailable" | The attached thread was archived; choose another in Settings |
| "Follow T3" unsure | No focused T3 desktop window, a draft page, or two threads with one title |
| Mic turns itself off | Idle timeout or screen lock; this is intended |
| T3 refused or protocol errors | T3 Code is not 0.1.17 |

## Uninstall

`./uninstall.sh` (add `--purge` only if the user wants settings gone too). Then, if
they ask, delete the checkout.
