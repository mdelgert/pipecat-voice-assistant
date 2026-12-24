# Clean-machine test plan

On a second Omarchy machine that has never had this project. Note pass or fail,
and keep `scripts/preflight.sh` output and any errors.

## Before

- NVIDIA driver working (`nvidia-smi`); note the GPU and its memory.
- T3 Code 0.1.17 installed and running, Claude signed in, one "No project" thread.
- Access to the private repository; `ssh -T git@github.com` greets you.

## Install

| # | Step | Expected |
|---|---|---|
| 1 | Stop T3 Code, run `scripts/preflight.sh` | `FAIL  T3 Code is not running`; nothing changed |
| 2 | Start T3, run the one-line install from the README | Asks before `sudo` and downloads; ends "Installed" |
| 3 | `command -v ollama` | Unchanged by a T3-only install |
| 4 | Run `install.sh` again | Succeeds quickly, no downloads |
| 5 | `./start.sh`, open the page | Connected; **no** microphone indicator in Chrome |

## Microphone, by hand with a real microphone

| # | Step | Expected |
|---|---|---|
| 6 | Reload, reopen the tab, Back | Mic stays off; no indicator |
| 7 | Start talking, ask something | Indicator on; spoken reply; talking over it stops it |
| 8 | Mute; then Start talking, Disconnect | Indicator off within a second each time |
| 9 | Say nothing for 3 minutes | Turns off and says why |
| 10 | Start talking, lock the screen, wait 5 s, unlock | Off, "because the screen locked"; stays off |
| 11 | Start talking, unplug the microphone | Off; no other device is opened |
| 12 | Pin or follow a thread, reload, speak | "Confirm" shown; nothing reaches the thread |
| 13 | Follow T3 with two T3 windows | Goes to the focused window's thread, or says it is unsure |

## Service, update, removal

| # | Step | Expected |
|---|---|---|
| 14 | `./install.sh --service --launcher`, reboot | Backend up after login, even if T3 starts later; mic off |
| 15 | Launcher entry | Opens the page; mic off |
| 16 | With the service: lock the screen while talking | As step 10 |
| 17 | `./update.sh --ref <next tag>` | Updates and restarts; settings kept |
| 18 | `./uninstall.sh` | Service, launcher, downloads gone; T3 works as before |

## Optional: local mode

`./install.sh --mode local` installs Ollama if missing, pulls the model and answers
without T3.

## What has already been checked

On the development machine only: a fresh clone installed with empty uv, npm and
model caches (system packages, T3 Code and the driver were already there), and the
automated suites in the README ran against it. Steps 1–3, 5 in part, 6–8 and 12
are covered by scripts with a fake microphone. Steps 9–11 are covered with a short
timeout, a simulated lock and a simulated unplug. Steps 13–18 on a real boot,
`pacman` installing missing packages, and any other GPU are untested.
