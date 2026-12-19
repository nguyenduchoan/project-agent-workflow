# Project setup and task lifecycle

## Select the installed copy

Use Python 3.10+ on Linux or macOS with Git supporting `git worktree list --porcelain -z`.
Find `.agents/workflow-policy.json` or the legacy `.codex/workflow-policy.json` in the target.
Use the corresponding `<layout>/skills/agile-agent-workflow/scripts/workflow.py`.
Older projects may use `<layout>/skills/agile-software-delivery/`. Follow the copy that the
project tracks. Coordinate upgrades separately from feature work. Never add a second reservation
or replace an earlier skill to complete a task.
Keep one reviewed helper version across worktrees. For the original Project Agent Workflow
registry alone, follow its existing project rules. Avoid creating a second task for the same change.

If the project already tracks its setup, use the installed skill and run its `workflow.py check`.
Install only if requested. From the distribution checkout preview the target, then apply the reviewed
plan without `--dry-run`. Add `--lang vi` for Vietnamese records and `--claude` for a Claude Code copy.
With `--guides` the installer creates missing project instructions and preserves existing ones.

```sh
./install-agile.sh --repo ../my-project --guides --dry-run
./install-agile.sh --repo ../my-project --guides
./install-agile.sh --repo ../my-project --guides --check
```

For a plugin or standalone skill, locate `scripts/init.py` next to this `SKILL.md`. Run it with
`python3` and the same arguments, using an absolute `--repo` for the requested project. Loading
the plugin alone creates no project files. Use one reviewed version for setup and verification.

Review the policy and fill the architecture overview from real code. The base commit must already
contain the setup. Commit it when authorized or use the project's review process to integrate it first.
When setup is outside the request, use the repository's existing contribution process.

## Assign

From the target project root, substitute the actual paths, owner and branches. Use `sync --no-fetch`
and `main` for both branch arguments in a local-only project. For an offline preview use
`sync --dry-run --no-fetch`. If fetching fails, verify the target using fresh refs before relying on it.

```sh
helper=.agents/skills/agile-agent-workflow/scripts/workflow.py
python3 "$helper" sync
python3 "$helper" status --format text
git status --short
git worktree list --porcelain
python3 "$helper" start --id api-timeout --owner writer-a --title "Limit request time" \
  --base origin/main --target origin/main --mode standard \
  --scope src/client.py --scope tests/test_client.py
```

Use a unique ID and a free owner. Include architecture paths in the scope if a contract might change.
For an existing branch, use `adopt` inside its worktree with the actual fork point as `--base`.
A dependency needs `--depends-on ID` and a base containing its proven integration.
The result includes the assigned `path`, `document`, `mode` and any `risk_paths`.

## Work and review

From the assigned worktree, use the same relative helper path. Replace task placeholders with
testable criteria and the intended outcome. Preserve assignment metadata. See
[policy and record format](policy.md).

```sh
python3 "$helper" check --id api-timeout --owner writer-a
```

If the agreed outcome also requires a new path, reserve it in this worktree before editing it.
For example, a timeout that changes a public guarantee needs an architecture update.

```sh
python3 "$helper" extend --id api-timeout --owner writer-a --scope docs/agile/architecture/overview.md
```

Repeat `--scope` for each added path. The helper checks all reservations and recalculates risk.
It retains existing scope, sharing decisions and notes. Extending a task in `review` returns it to
`in_progress`. Refresh the evidence before review. A task in `closing` cannot be extended.
Coordinate any conflict. Split unrelated work and keep the user's original limits.

Record validation commands and actual results. Check only completed criteria. Fill in `architecture`
and any [strict evidence](decisions.md). When ready, set `status` to `"review"` and rerun the check.
The helper verifies ownership, scope and documentation. Run the project's tests separately.
For unfinished work keep the record open with remaining checks, decisions and the next concrete step.

## Prepare and integrate

```sh
python3 "$helper" prepare-close --id api-timeout --owner writer-a
```

This checks evidence, saves or prints the review draft and removes the open record. The reservation
remains in `closing`. Include the deletion if the record was tracked. Check the staged documentation
with `check --staged` and committed documentation with `check --ref HEAD`. After web integration run
`sync`. After an authorized local merge run `close --id api-timeout --owner writer-a` in the task
worktree. Verify the result with `status --all`. See [integration](integration.md) for other methods.
