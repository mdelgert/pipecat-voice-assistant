# Clean-machine test plan

On a second Omarchy machine that has never had this project. Note pass or fail.

| # | Step | Expected |
|---|---|---|
| 1 | `scripts/preflight.sh` | Says what is missing; changes nothing |
| 2 | `./install.sh` | Asks before `sudo` and downloads; ends "Installed" |
| 3 | Run `install.sh` again | Succeeds quickly, no downloads |
| 4 | `./start.sh`, open the page | Connected; **no** microphone indicator in Chrome |
| 5 | Reload, reopen the tab, Back | Mic stays off |
| 6 | Start talking, ask something, talk over the reply | Spoken reply that stops |
| 7 | Mute; then Start talking, Disconnect | Indicator off within a second each time |
| 8 | Say nothing for 3 minutes | Turns off and says why |
| 9 | Start talking, lock the screen, unlock | Off, "because the screen locked"; stays off |
| 10 | Start talking, unplug the microphone | Off; no other device is opened |
| 11 | Add `mcp.json` from the example; ask the time | Uses the clock |
| 11a | Type a question, reload, pick the chat from history | It is there and carries on |
| 11b | Settings → Models: add a key for a remote provider, **Save and test**, choose it | Lists models; asks before sending the chat |
| 12 | `scripts/t3_token.sh issue`; ask about a thread | Reads it; a send, even if allowed on screen, is refused by T3 |
| 13 | With `--write`, ask it to send to a disposable thread; **Deny**, then **Allow once** | Nothing sent, then sent once |
| 14 | `./install.sh --service --launcher`, reboot | Backend up after login; mic off |
| 15 | `./uninstall.sh --purge` | Service, launcher, downloads, settings, keys, chats and sign-in gone |

Steps 4–7, 11a, 11b and the confirmation flow are covered by scripts with a fake
microphone and provider; 8–10 with a short timeout, a simulated lock and a simulated unplug.
Steps 11–15 on a clean machine and any other GPU are untested.
