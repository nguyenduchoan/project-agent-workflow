# Agile Software Delivery

[Tiếng Việt](AGILE.vi.md) · [Agent instructions](agile-software-delivery/SKILL.md) · [MIT license](agile-software-delivery/LICENSE)

Use this independent skill to reserve files, assign Git worktrees, check acceptance evidence and
reconcile integrated work. It works from the command line with Git and the Python standard library.
No hosted coordination service or global configuration is required.

## Choose a workflow

| Decision | Project Agent Workflow | Agile Software Delivery |
| --- | --- | --- |
| Best fit | Long-lived review and architecture records | Concurrent implementation in isolated worktrees |
| Main checks | Risk, architecture impact, evidence, freshness and sensitive text | Ownership, scope, document policy, completion and Git integration |
| Trade-off | More records to maintain. No automatic writer worktree allocation | Local coordination only. Teams must agree on ownership across clones |
| History | Active and historical records under `.agents/` | Open records under `docs/agile/tasks/`, decisions in the overview, completed work in Git and code review |
| Entry point | `./install.sh` | `agile-software-delivery/scripts/init.py` |

Choose one primary workflow. The packages have independent manifests, installers and record formats.
Installing one leaves the other's records alone. Teams that need both should define which tool owns
each responsibility and reconcile document policies before adoption.

## Install in a project

Use Python 3.10+ and Git supporting `git worktree list --porcelain -z` on Linux or macOS.
Review the source at a pinned commit. From the distribution checkout, substitute an existing Git
project for `../my-project`. Preview all destinations before writing.

```sh
python3 agile-software-delivery/scripts/init.py --repo ../my-project --dry-run
python3 agile-software-delivery/scripts/init.py --repo ../my-project
```

The installer copies only the Agile manifest into `.agents/skills/agile-software-delivery/`.
Use `--claude` to also install under `.claude/skills/`. An existing `.codex/workflow-policy.json`
keeps the legacy layout. The installer creates a policy and architecture overview when absent and
appends missing ignore entries for working data. Project instructions and user settings remain intact.
The installer refuses conflicting files before writing. Review any existing package differences manually.

| Setting for new projects | Default | Example |
| --- | --- | --- |
| Record and message language | English | `--lang vi` |
| Allowed branch prefixes | `feature,fix,hotfix,chore,spike` | `--kinds topic,hotfix` |
| Markdown policy | Warn about unexpected paths or content | `--markdown enforce` |
| Squash matching | Off | Set `integration.detect_squash` in the [policy](agile-software-delivery/references/policy.md) after review |

Inspect `git status --short` in the project. Describe the real system in the overview and commit
the reviewed setup to the intended base before starting a task. The installer never stages, commits
or pushes. It does not install Git hooks or change discovery settings outside the selected checkout.

## First task

Run these commands in the target project. Substitute real files and a real branch.
Local-only projects can use `main` for both branch arguments and `sync --no-fetch`.

```sh
helper=.agents/skills/agile-software-delivery/scripts/workflow.py
python3 "$helper" sync
python3 "$helper" status --format text
python3 "$helper" start --id api-timeout --owner dev-a --title "Limit request time" \
  --base origin/main --target origin/main --scope src/client.py --scope tests/test_client.py
```

Work in the returned `path`. Fill in the returned `document`, run project checks and record the
results. Use `check --id api-timeout --owner dev-a` to verify the assignment. When acceptance criteria
are met, set the record to `review`. `prepare-close` checks evidence, removes the open record and
produces a proposed review description. Review and commit the changes, including any tracked record
deletion. After a web merge run `sync` to check integration. For the full sequence see the
[skill](agile-software-delivery/SKILL.md).

- [Parallel changes and handoffs](agile-software-delivery/references/multi-agent.md) cover
  target aliases, mutual file sharing with `--shared-path` and testing a trial merge.
- [Integration](agile-software-delivery/references/integration.md) covers forks, local merges,
  squash verification and CI.
- [Recovery](agile-software-delivery/references/troubleshooting.md) explains missing worktrees,
  `release-stale` and safe cancellation.

## Upgrade an existing copy

Compare the files in [the Agile manifest](agile-software-delivery/skill-manifest.txt) with the
existing skill in a review branch. Resolve intentional customizations and review old files separately.
Keep project policy, architecture, tasks and Git registry in place. Version 1 policies and records
without `shared_paths` remain valid. Coordinate the upgrade of all helpers using the same registry
before relying on the new reservation rules. Use `check --ref HEAD` after committing the reviewed
upgrade. Roll back through Git after reconciling active assignments.
