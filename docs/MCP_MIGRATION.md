# MCP voice assistant migration (branch `mcp-voice`)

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

## Stage 5: cutover (owner only)
- [ ] Voice acceptance, cutover, rollback drill
