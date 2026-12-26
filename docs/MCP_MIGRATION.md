# MCP voice assistant migration (branch `mcp-voice`)

Durable checklist. Update as work lands. Live V1 (port 7865, main checkout) is
not to be touched until the owner has done voice acceptance. No pushes.

## Stage 0: baseline
- [x] Commit the env.sh fix (03974d0), tag `v1.0.0-live-20261226`
- [x] Isolated worktree and venv, `pipecat-ai[mcp]`
- [x] T3 MCP accepts a CLI-issued `mcp-client` token; read-only is enforced by T3; probe token revoked
- [ ] Local model picks tools reliably

## Stage 1: generic MCP
- [ ] Config + deny-by-default policy + on-screen confirmation
- [ ] Test server (bearer auth, slow tool, destructive tool) and a stdio time server

## Stage 2: T3 read-only
- [ ] Find and read a thread with no saved IDs

## Stage 3: T3 writes
- [ ] Confirmation-gated send/wait. Real write needs an operate-scoped token (owner approval); mock until then

## Stage 4: cleanup
- [ ] Remove T3 conversation code, simplify client, scripts, tests, docs
- [ ] Review pass

## Stage 5: cutover (owner only)
- [ ] Voice acceptance, cutover, rollback drill
