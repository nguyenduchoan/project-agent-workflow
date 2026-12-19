# Integration and continuous checks

Run the examples from a project checkout with `helper` set as in [the task lifecycle](lifecycle.md).
Use a branch and remote appropriate to the project. For a fork, use `upstream/main` as the base and
target and push the task branch to the authorized fork. The helper never pushes changes or opens
review requests.

## Evidence required to close a task

| Integration method | Action after integration | Evidence |
| --- | --- | --- |
| Merge commit or fast-forward | `sync` for web merges or `close --id ID --owner OWNER` in the task worktree for local merges | Task commit is an ancestor of the target |
| Squash, rebase or cherry-pick | Review the result, then `close --id ID --owner OWNER --merged-as COMMIT` | Target contains the supplied commit and its task files match |
| Manually resolved changes | After authorized inspection of the patch and tests, add `--manual` to the preceding command | Records a human decision when exact file contents differ |

An exact content match alone cannot prove which review was merged. Automatic content detection is off by
default. Projects that accept that trade-off can set `integration.detect_squash` to `true`. The helper
searches up to 200 relevant target commits. Keep manual review for ambiguous matches.

Use `check --id ID --owner OWNER` after updating a branch from its target. When sharing files, test
the [combined result](multi-agent.md) as well as the individual changes. Check the staged files and
committed result. If a task record was tracked, include its deletion from `prepare-close`. Review the
generated description for private information before sharing it.

`sync` fetches the relevant remotes, attempts safe fast-forwards of local targets and checks closing
tasks. The task tree must be clean, changes must stay in scope and the task record must be absent on
both sides. A missing checkout requires stronger [recovery checks](troubleshooting.md).
Use `--dry-run --no-fetch` to preview using current refs. `--dry-run` by itself still fetches.
A fetch failure stops synchronization before closure or cleanup. Retry after checking the remote. `--prune` is optional and
uses non-forced removal only for newly closed work.

## Continuous integration

In a checkout of the commit under review, run the following alongside the project's build and tests.

```sh
python3 .agents/skills/agile-software-delivery/scripts/workflow.py check --ref HEAD
```

This checks the documentation policy in that commit. Ownership and uncommitted file checks require
the local worktree registry. Use the project's existing job and trusted runner settings. Treat
executing any helper from a proposed change like executing that project's other unreviewed code.
Keep credentials out of untrusted jobs. Require the checks through the hosting platform if needed.
