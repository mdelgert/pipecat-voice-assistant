# Working on this repository

The standing workflow for agents. What Matthew asks for in a task wins over it.
It applies to this repository only.

## Hard rules

These three come before everything else in this file.

1. **One implementation thread at a time** in this repository. Before changing
   anything, check for an active one: running T3 threads, and open PRs or
   unfinished work belonging to another thread. A thread stays active until its
   work is finished or Matthew stops it. If one is active, queue behind it or
   decline, and tell Matthew plainly which thread is active. Read-only, research
   and audit tasks are exempt.
2. **The AMD GPU box (`l1`, Radeon AI PRO R9700) runs one copy** of the
   assistant, at c3.vessea.com, for Matthew's own use. Leave it running. Update it only when Matthew
   asks, and only with merged `master`. Apart from that, use the box only to
   validate inference, never as a test target. All functional testing happens in
   the Docker C2 environment, on the merged release: nothing is deployed to any
   copy before it is merged, and a release always goes to both C1 and C2.
3. **Every status update states** the branch name, the commit SHA, the C2 URL if
   deployed (otherwise "not deployed"), and the test results (or "not run", with
   the reason). Never claim work is done without these.

## Which kind of task

- **Read-only, research or audit:** change nothing. No branch or PR needed.
- **Implementation:** do every step below, through both deployments, without
  asking again for each one.

## Implementation

1. Check that no other implementation thread is active (hard rule 1), then
   branch from `origin/master` in your own worktree.
2. Make the change and run the tests that cover it (see below).
3. Commit, push, and open or update **one** PR for the task.
4. Bring the branch up to date with `master`, check it together with what has
   merged since you started, and get every CI, audit, CodeQL and dependency
   review check green. Fix what fails.
5. Merge the PR with a merge commit. Matthew's standing authorization covers
   this; no separate manual acceptance is needed.
6. Deploy the merged `master` commit to **both** C1 and C2, and verify both.
7. Report once: the commit on each copy, the URLs, the test results, what was
   not verified, and any blocker or bug filed.

**Stop and ask** only for a material test or security failure, a risk of losing
data or credentials, or another genuine blocker. File a minor defect that does
not block as a GitHub issue and carry on.

Never bypass a required check, branch protection or a security control. Merge
or deploy only work that its task has finished and tested.

A task is not done while C1 and C2 run different commits. Say which of these are
true, and claim no others: **implemented, committed, pushed, CI passed, merged,
deployed to C1, deployed to C2**.

A change to documentation only needs no tests beyond CI. It still goes to both
copies, so they stay on one commit.

## Design

Follow `docs/DESIGN.md`: in particular, every on/off setting is a switch.

## Tests

Functional testing, meaning trying the running application, happens on C2 once
the merged commit is deployed there. The suites below are automated checks, run
before merging; they do not replace it.

- `tests/ci.sh` is what CI runs. It needs no GPU or browser.
- `tests/run.sh [chat|ui|tools|mic|settings|access|remote]` needs the GPU, the
  local model and Chrome. Run the suites your change touches. Its default port is
  C2's, so use `TEST_PORT=7880 tests/run.sh <suite>`.
- After changing a lockfile, run `scripts/licenses.sh update` and commit the result. See
  `compliance/README.md`.
- While iterating, run the relevant part. Run `tests/ci.sh` once before pushing.
  Do not skip or weaken a check to get a pass.
- If a browser suite fails, run it on unchanged `master` before blaming or
  excusing your change.
- Test copies use temporary settings. Never point one at
  `~/.config/pipecat-voice-assistant`: it holds C1's sign-in.

## The two copies

Both are on one computer, behind a proxy on another. Check the ports and paths
before use, and if they differ, ask instead of reconfiguring.

| | C1 | C2 |
|---|---|---|
| URL | <https://c1.vessea.com/client/> | <https://c2.vessea.com/client/> |
| Runs | native, port 7861 | Docker, port 7862 |
| From | `~/.local/share/pipecat-c1` | Compose project `mcp-voice` |
| Service | user unit `pipecat-voice-assistant.service` | container `mcp-voice-voice-1` |
| Data | `~/.config/…` and `~/.local/share/pipecat-voice-assistant` | volume `mcp-voice_data` |

### Deploying

Deploy only merged `master`, to both copies, with the script:

```bash
scripts/deploy.sh                 # back up, update C1 and C2, verify; rolls back on failure
scripts/deploy.sh verify          # check both again; changes nothing
scripts/deploy.sh rollback DIR    # DIR: the backup folder it printed
```

It waits while a voice session is in progress, and backs up C1's two data folders,
C2's `mcp-voice_data` volume and C2's image under
`~/.local/share/pipecat-backups/` (mode 700). It updates C1 from
`~/.local/share/pipecat-c1` and builds C2 from the same checkout with
`-p mcp-voice`, which keeps C2's sign-in, settings and chats. It then checks that
both run the same commit, listen for other devices and ask a stranger to sign in.

Keep each copy's settings, credentials and data: never `down -v`, never delete a
volume or those folders. Do not print the `.env` file or the full
`docker compose config` output. Signed-in checks on C2 need Matthew's password:
if you cannot do them, report them as not verified and ask Matthew to check.

C1's port, hosts and trusted proxy are in the unit's drop-in,
`~/.config/systemd/user/pipecat-voice-assistant.service.d/network.conf`.

**Rollback** puts the earlier commit and image back and leaves the data alone.
Restore the backed-up data only if the older code cannot read the newer (the
Argon2id password file is one such case).

### The copy on l1

Compose project `pipecat-l1` in `~/.local/share/pipecat-l1` on `l1`, with the AMD
image, port 7860. It answers at <https://c3.vessea.com/client/>, through the same
proxy as C1 and C2, and asks for a sign-in. `scripts/deploy.sh` does not cover it,
and a task is done without it: it may be on an older commit than C1 and C2. Keep its
`.env`, volumes and firewall rules, as for the other copies.

## Cleanup

Delete a branch or worktree only if your task created it, nothing is uncommitted
or unmerged, and nothing runs from it.

## Secrets

The repository is public. Never commit, print or paste passwords, tokens, keys,
`.env`, `config.env`, `auth.json` or logs, including in PR text and reports.
