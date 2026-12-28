# Working on this repository

The standing workflow for agents. What Matthew asks for in a task wins over it.
It applies to this repository only.

## Which kind of task

- **Read-only, research or audit:** change nothing. No branch or PR needed.
- **Implementation:** follow the steps below without asking for each one.

## Implementation

1. Branch from `origin/master` in your own worktree. Check open PRs and other
   worktrees for overlapping work, and say what overlaps.
2. Make the change and run the tests that cover it (see below).
3. Commit, push, and open or update **one** PR for the task.
4. Wait for GitHub CI and fix what fails.
5. Put a working copy on C2 for acceptance testing.
6. Report: the exact URL, branch and commit, test results, and deployment status.
7. **Stop.** Merging and releasing to C1 need Matthew's approval.

A task is not done until Matthew can test it. If that is not possible, name the
blocker. Say which of these are true, and claim no others: **implemented,
committed, pushed, CI passed, test deployed, released**.

A change to documentation only needs no tests beyond CI and no deployment.

## Tests

- `tests/ci.sh` is what CI runs. It needs no GPU or browser.
- `tests/run.sh [chat|ui|tools|mic|settings|access|remote]` needs the GPU, the
  local model and Chrome. Run the suites your change touches. Its default port is
  C2's, so use `TEST_PORT=7871 tests/run.sh <suite>`.
- While iterating, run the relevant part. Run `tests/ci.sh` once before pushing,
  not after every edit. Do not skip or weaken a check to get a pass.
- If a browser suite fails, run it on unchanged `master` before blaming or
  excusing your change.

## The two copies

Both are on one computer, behind a proxy on another. Ports and paths are as of
2026-12-28: check them before use, and if they differ, ask instead of
reconfiguring.

| | C1: stable | C2: acceptance testing |
|---|---|---|
| URL | <https://c1.vessea.com/client/> | <https://c2.vessea.com/client/> |
| Runs | native, port 7861 | Docker, port 7862 |
| From | `~/.t3/worktrees/pipecat-voice-assistant/connect-and-cleanup` | Compose project `mcp-voice` |
| Code | `master`, after approval | the branch under test |

Despite its name, the user service `pipecat-mcp-test.service` is C1.

### Deploying to C2

C2 holds **one** branch at a time.

1. Check that it is free: `docker ps`, and every open PR's "Test deployment"
   line. If another PR holds C2 and is not yet merged, closed or released by
   Matthew, do not overwrite it. Say so and ask.
2. Claim it by writing `Test deployment: C2, <commit>, <date>` in your PR.
   C2's Settings shows no commit, so this line is the record.
3. From your worktree, with the commit checked out and no local changes:

   ```bash
   env_file=~/.t3/worktrees/pipecat-voice-assistant/mcp-voice/.env
   docker compose -p mcp-voice --env-file "$env_file" up -d --build
   ```

   `-p mcp-voice` keeps C2's sign-in, settings and chats. Without it Compose makes
   a new, empty copy named after your folder. Do not print the `.env` file or the
   full `docker compose config` output.
4. Check it: `docker ps` shows the container healthy, and
   `curl -s -o /dev/null -w '%{http_code}\n' https://c2.vessea.com/client/`
   answers `303` or `401`. `502` means nothing is serving.

When the PR is finished with, change the line to `Test deployment: released`.

If your change converts stored data (settings, sign-in, chats), say so before
deploying: going back to older code may not read it.

**Rollback:** the same `up -d --build` command from a checkout of the previous
good commit. Never `down -v`, which deletes the data.

### Releasing to C1

Only with Matthew's approval, green CI, and no voice session in progress.
After the PR is merged, in C1's folder:

```bash
git status --short             # must be empty
git rev-parse --short HEAD     # note it: this is the rollback commit
git fetch origin && git merge --ff-only origin/master
(cd server && uv sync --frozen --no-dev)
scripts/build_client.sh
systemctl --user restart pipecat-mcp-test.service
```

Then check the C1 URL answers, and that Settings shows the new commit. Do not use
`./update.sh` here: it would restart without the service's port and proxy
settings. The service is transient, so it is gone after a reboot; if it is
missing, ask.

**Rollback:** `git switch --detach <rollback commit>`, then the last three
commands again. Return to the branch before the next release.

## Merging and cleanup

- `master` is not protected, so nothing enforces this: do not merge or push to it
  without approval.
- After a merge, delete the branch and worktree only if your task created them,
  nothing is uncommitted or unmerged, and nothing is running from the worktree.
  Never remove the worktrees C1 or C2 use.

## Secrets

Never commit, print or paste passwords, tokens, keys, `.env`, `config.env`,
`auth.json` or logs, including in PR text and reports.
