# Version 2: status, cutover and rollback (branch `mcp-voice`)

Durable checklist. Update as work lands. Live V1 (port 7865, main checkout) is
not to be touched until the owner has done voice acceptance. No pushes.

## Stage 0: baseline
- [x] Commit the env.sh fix (03974d0), tag `v1.0.0-live-20261226`
- [x] Isolated worktree and venv, `pipecat-ai[mcp]`
- [x] T3 MCP accepts a CLI-issued `mcp-client` token; read-only is enforced by T3; probe token revoked
- [x] `qwen3.5:4b` picks tools reliably (`tests/llm_eval.py`, 24/24 over 3 rounds)

## Stage 1: generic MCP
- [x] Config + deny-by-default policy + on-screen confirmation
- [x] Test server (bearer auth, slow tool, destructive tool) and a stdio time server

## Stage 2: T3 read-only
- [x] Find and read a thread with no saved IDs (real T3, read-only token, 1.8 s, token revoked)

## Stage 3: T3 writes
- [x] Confirmation-gated send against `tests/fake_t3.py`
- [ ] Real send to a disposable thread: needs `scripts/t3_token.sh issue --write` (owner only)

## Stage 4: cleanup
- [x] Remove T3 conversation code, simplify client, scripts, tests, docs
- [x] Review pass: 6 defects in the MCP layer fixed, each with a regression test
- [x] Empty model reply after a tool result (seen 1 in 15 to 1 in 30 on one eval
  case, cause unknown, not reproduced in 90 further runs): asked once more, then
  "Sorry, I didn't get an answer"

Known and left as is:

- The late result of a confirmed tool reaches the model as a `user` message, so
  text from a server arrives with more authority than it should. Any further
  change still needs a click.
- The small model can still get a detail such as a date wrong.

## Stage 5: one chat for typing and talking

- [x] Chats in local SQLite; history panel with new, resume, rename, delete
- [x] Provider per chat (Ollama, OpenAI, Claude, LiteLLM, custom), consent for remote
- [x] MCP servers added, tested and permitted from the page
- [x] Review pass: a fresh reviewer found 9 defects and 4 smaller ones, all fixed
  (error text and tool arguments reaching logs, a key following a new address,
  `${VAR}` accepted from the page, typed-message ordering, lost tool outcomes and
  a consent bypass, among others)
- [ ] OpenAI, Claude, LiteLLM against the real services (only stand-ins so far)

## Stage 6: cutover (owner only)

- [ ] Voice acceptance, cutover, rollback drill

## Try it first, beside the live assistant (port 7861)

```bash
cd ~/.t3/worktrees/pipecat-voice-assistant/mcp-voice
cp -n mcp.example.json ~/.config/pipecat-voice-assistant/mcp.json
PORT=7861 ./start.sh             # http://localhost:7861/client/
./stop.sh
```

To use T3, add [`docs/examples/mcp-t3.json`](examples/mcp-t3.json) to that file,
run `scripts/t3_token.sh issue` first (read-only; `--write` to test a
send) and `scripts/t3_token.sh revoke` afterwards. This build keeps its own chats
and settings, which V1 ignores.

With `--write`, send only to a thread made for the test: an approved send can run code.

## Cutover

Stop with the old scripts before merging, so V1 revokes its own T3 sessions.

```bash
cd ~/source/pipecat-voice-assistant
./stop.sh && systemctl --user stop pipecat-v1-live
git merge --ff-only mcp-voice
(cd server && uv sync --frozen --no-dev)
scripts/build_client.sh
cp -n mcp.example.json ~/.config/pipecat-voice-assistant/mcp.json
# For T3: merge docs/examples/mcp-t3.json into mcp.json, then
scripts/t3_token.sh issue        # or: issue --write
systemd-run --user --unit=pipecat-v1-live --collect --service-type=oneshot \
  --remain-after-exit --working-directory="$PWD" "$PWD/start.sh"
```

## Rollback

Revoke first: the token script does not exist in V1. V1 needs T3 0.1.17.

```bash
cd ~/source/pipecat-voice-assistant
./stop.sh; systemctl --user stop pipecat-v1-live
scripts/t3_token.sh revoke
git switch --detach v1.0.0-live-20261226
(cd server && uv sync --frozen --no-dev)
scripts/build_client.sh
systemd-run --user --unit=pipecat-v1-live --collect --service-type=oneshot \
  --remain-after-exit --working-directory="$PWD" "$PWD/start.sh"
```
