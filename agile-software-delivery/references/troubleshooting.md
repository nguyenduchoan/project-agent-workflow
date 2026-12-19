# Recovery

Run `status --format text` and `sync --dry-run --no-fetch` with the project's helper.
Check `git worktree list --porcelain`, the assigned owner, branch and target. A fetch failure stops synchronization. An offline preview uses existing local refs. Inspect local changes and the actual review before acting.

## Missing or moved worktree

1. If the worktree moved, is locked, has a reused path or appears on another branch, verify its
   location with the owner. Repair Git's registration when appropriate. A missing task document
   inside a live checkout is a separate problem. Preserve local changes and the index.
2. For a missing checkout, `sync` lists unresolved reservations under `missing`. A `prunable`
   registration may still contain staged work. The helper keeps it. Avoid sweeping unrelated
   registrations with a blanket cleanup command.
3. For a fully removed registration, `sync` can close a `closing` task from its retained local branch.
   The branch must contain the original base, have advanced, and be integrated by ancestry.
   The committed policy, scope and task deletion must pass, and both branches must remain stable.
   Squash detection is disabled for this recovery path.
4. To continue work, restore the original branch at the registered location after verifying that
   the path is free and the previous writer has stopped. For abandoned work, verify the owner,
   saved changes and reason first. Preview the following from the main checkout.

```sh
python3 .agents/skills/agile-software-delivery/scripts/workflow.py release-stale \
  --id api-timeout --owner writer-a --reason "Owner confirmed the checkout was removed" --dry-run
```

Remove `--dry-run` only after checking the preview. The local record becomes `released` and retains
its prior status, branch and reason. This command preserves Git data. It cannot establish integration,
satisfy a dependency or free the ID for reuse. Use `status --all` to audit terminal tasks.

## Other common cases

| Symptom | What to do |
| --- | --- |
| No policy on the base | Confirm the intended layout and get the reviewed setup onto that base. |
| Installer reports conflicting or ignored files | Compare the two packages, preserve customizations and review the project's ignore rules. The installer has no overwrite switch. |
| Branch already exists | Confirm ownership across clones, then use `adopt` inside the existing checkout. |
| Scope held by another task | Compare targets and upstream aliases. Coordinate a handoff or wait for integration. |
| Another writer holds the registry lock | Retry when the command finishes. `AGILE_LOCK_TIMEOUT` controls the wait in seconds. |
| Work outside scope | Inspect both sides of renames and untracked changes. Use [`extend`](lifecycle.md) for additional paths in the agreed task. Preserve unrelated work. |
| Incomplete evidence | Replace template placeholders, complete the criteria, and record actual validation and architecture impact. |
| Closing after a squash merge | Inspect the target commit and follow [integration](integration.md). |
| Abandon a live task | After coordination, `cancel --id ID --owner OWNER --reason REASON` releases the reservation and retains the worktree and branch. |
| Detached review contains changes | Preserve the changes and verify the original checkout before `review-close`. |

Use `handoff` to transfer active work. Never edit the registry to bypass a reservation.
