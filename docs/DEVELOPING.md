# Developing

## The loop

1. Work on a branch, never on the running checkout. A second folder is easiest:
   `git worktree add ../voice-dev <branch>`, then `./install.sh` in it.
2. Make one change that can be checked on its own. Add or change its test.
3. `tests/ci.sh`. For anything in the page, audio or the model, also the browser
   tests below.
4. Review the diff as if someone else wrote it. Delete what the change made
   unused: code, settings, docs and tests.
5. `tests/check_push.sh` scans what is about to be published.
6. Commit, then push. No force pushes. Merging to `master` and switching the live
   assistant over are the owner's decisions.

## Tests

| Command | Needs | Checks |
|---|---|---|
| `tests/ci.sh` | uv, npm | shell, install scripts, lint, unit, MCP, chats/settings/models against fake servers, microphone media |
| `tests/run.sh chat` | GPU, local model, Chrome | typing, talking, history, model switching, consent, tools, reconnect, narrow window |
| `tests/run.sh mic` | GPU, Chrome | the microphone is off unless clicked |
| `tests/run.sh tools` | GPU, model, Chrome | a spoken delete needs a click |
| `tests/run.sh ui` | GPU, model, Chrome | voice setting, permissions, fallbacks |
| `tests/run.sh` | GPU, model, Chrome | a voice conversation, with timings |
| `server/.venv/bin/python tests/llm_eval.py 3` | the default model | does it pick tools well? |

Browser tests start their own bot on port 7862 (`TEST_PORT`) with empty settings
and history. `tests/fake_llm.py` stands in for remote providers, so no test makes
a paid or outside call. Screenshots go to `logs/e2e/`.
