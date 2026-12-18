# Coordinating writers and reviewers

A coordinator chooses concrete paths, target branches and owners. A writer changes one assigned
worktree. A reviewer can inspect it read-only or use a detached checkout. These are responsibilities
that one person can perform in sequence. Delegate only when permitted and useful.

## Reservation rules

| Situation | Decision |
| --- | --- |
| Same target, different files | Allow separate writers |
| Same target, directory and a child | Wait or narrow the directory claim before assigning work |
| Same target, exact file | Require explicit consent from every holder and the new task |
| Different integration targets | Allow overlapping scopes, reconcile changes when branches converge |
| Same task ID, branch or worktree | Refuse a duplicate reservation |
| Same owner | Finish writing or hand off first. A task in `closing` still holds its scope but frees its owner |

A local branch, its configured upstream and the corresponding `origin` branch are treated as aliases.
The comparison uses branch names, so two unrelated targets at the same commit can still proceed.
A lock coordinates the worktrees of one clone. Independent clones need a separate ownership agreement.
Fetching detects published task branches but cannot detect someone else's unpublished work.

## Share one file deliberately

For example, one change adds a timeout and the other adds a retry limit to separate sections of a
tracked client. From the main checkout, after syncing, use the following commands.

```sh
helper=.agents/skills/agile-software-delivery/scripts/workflow.py
python3 "$helper" start --id timeout --owner writer-a --title "Add a timeout" \
  --base main --target main --scope src/client.py --shared-path src/client.py --scope tests/test_timeout.py
python3 "$helper" start --id retries --owner writer-b --title "Limit retries" \
  --base main --target main --scope src/client.py --shared-path src/client.py --scope tests/test_retries.py
```

Each shared path must be a regular file in both base commits. Exclude parent directories from the scopes.
Symlinks, submodules, globs and new files cannot be shared. Every other overlap remains blocked.
The optional `shared_paths` field is sorted and unique. Older records without it grant no consent.
When claiming a versioned `backlog` or `ready` task, match its declaration exactly.

Test each branch and the combined result. Use the hosting platform's merge-result checks or a disposable
detached Git worktree at the exact target commit. In that worktree, use `git merge --no-commit --no-ff`
with the candidate commit and run the relevant behavioral tests. Record both commit IDs. If the merge
conflicts, tests fail or either commit changes, keep the task open and resolve or repeat verification.
Abort the trial merge and remove only the clean disposable worktree. Never force a cleanup.

## Handoff, dependencies and review

- Pass each writer its returned absolute `path`. For tools that reset the current directory use
  `git -C <path>` and the helper's `--repo <path>` before the subcommand.
- Stop the previous writer. Record remaining work, limits and evidence in the task. From its worktree
  run `handoff --id api-timeout --from-owner writer-a --to-owner writer-b` and check as the new owner.
- For work that requires a completed change, use `--depends-on <id>`. A published `backlog` or `ready`
  record can preserve criteria while waiting. The local registry verifies integration and base ancestry.
- `review-open --id review-42 --ref origin/feature/api-timeout` creates a detached checkout under
  `.local/reviews/`. Keep it read-only. `review-close --id review-42` removes a clean checkout.
