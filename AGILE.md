# Agile Agent Workflow

[Tiếng Việt](AGILE.vi.md) · [Agent instructions](plugins/agile-agent-workflow/skills/agile-agent-workflow/SKILL.md) · [MIT license](plugins/agile-agent-workflow/skills/agile-agent-workflow/LICENSE)

Use `$agile-agent-workflow` in Codex or `/agile-agent-workflow` as a project skill in Claude Code.
Reserve files, assign Git worktrees and verify changes with one or more coding agents.
The tools also work from the command line with Git and the Python standard library.
No hosted coordination service or global configuration is required.

[Install](#install-in-a-project) · [Upgrade](#upgrading-an-existing-project) · [After pulling](#after-pulling-a-project) · [First task](#first-task) · [Plugin preview](brand/README.md)

## One task, proportional verification

Start with a goal, the constraints that must survive and the evidence that will convince a reviewer.
Let the agent investigate, choose an implementation and test its assumptions. One example is a public format change.

> Read both versions of the public event format. Existing producers must keep working.
> Show me a test for each version and for a malformed event. Prepare a review, without merging.

This change deserves `STRICT` even if it touches a single file with an ordinary name.
A small, reversible correction can use `LIGHT` and a focused regression check. Most changes use
`STANDARD`. The same skill works across models. It has no provider-specific settings or mandatory
delegation. See [risk and architecture](plugins/agile-agent-workflow/skills/agile-agent-workflow/references/decisions.md).

The Agile package combines the registry's risk levels and credential checks with worktree ownership
and integration evidence. A team can use these features from one installation and one task record.

## Choose a workflow

| Decision | Project Agent Workflow | Agile Agent Workflow |
| --- | --- | --- |
| Best fit | Long-lived review and architecture records | Concurrent implementation in isolated worktrees |
| Main checks | Risk, architecture impact, evidence, freshness and sensitive text | Risk, architecture impact, sensitive text, ownership, scope and Git integration |
| Trade-off | More records to maintain. No automatic writer worktree allocation | Local coordination only. Teams must agree on ownership across clones |
| History | Active and historical records under `.agents/` | Open records under `docs/agile/tasks/`, decisions in the overview, completed work in Git and code review |
| Entry point | `./install.sh` | `./install-agile.sh` |

Install Agile Agent Workflow alone for the combined workflow. The original package remains available for projects
that require a permanent registry, bidirectional record links and age-based validation. It has a
separate installer and record format. Existing records are never migrated implicitly.

## Upgrading an existing project

Version 2 uses `agile-agent-workflow` for both the skill and plugin. Existing
`agile-software-delivery` installations keep working with their original commands and files.
The new installer stops when it finds the old skill under `.agents`, `.codex` or `.claude`.

1. Finish or hand off ongoing work using the old helper. Agree on one version across worktrees.
2. On a separate upgrade branch, preserve local edits and compare the old and new manifests.
   Move the old skill copies out of the discovery directories after saving them for rollback.
   Keep the project policy, architecture, task records and local reservations in place.
3. Update explicit skill references in the policy, project guides and automation. Preview the
   installation below using your existing settings. Review the diff, then run `--check`.
4. Test a fresh clone before adopting the change. Revert the upgrade commit to restore the
   previous skill and references if needed. Avoid mixing versions in a shared checkout.

## Install in a project

Use Python 3.10+ and Git supporting `git worktree list --porcelain -z` on Linux or macOS.
If the project already contains the skill and policy, [check that installation](#after-pulling-a-project).
For a new installation, start in the target project. Clone this distribution beside it once.

```sh
git clone --single-branch --branch feature/open-agile-skill https://github.com/nguyenduchoan/project-agent-workflow.git ../project-agent-workflow
```

Review the source revision and use that checkout for all three commands. Run them from your project.

```sh
../project-agent-workflow/install-agile.sh --repo . --guides --dry-run
../project-agent-workflow/install-agile.sh --repo . --guides
../project-agent-workflow/install-agile.sh --repo . --guides --check
```

The first command previews changes. The second installs. The third compares installed files against
the distribution, checks the project policy and exits with a nonzero status if setup is incomplete.
It leaves customized guidance, architecture and policy intact. Keep the same options across all three steps.
The launcher runs `python3 plugins/agile-agent-workflow/skills/agile-agent-workflow/scripts/init.py` from the distribution with the supplied arguments.

The installer copies only the Agile manifest into `.agents/skills/agile-agent-workflow/`.
Use `--claude` to also install under `.claude/skills/`. An existing `.codex/workflow-policy.json`
keeps the legacy layout. The installer creates a policy and architecture overview when absent and
appends missing ignore entries for working data. Project instructions and user settings remain intact.
The installer refuses conflicting files before writing. Review any existing package differences manually.

| Setting for new projects | Default | Example |
| --- | --- | --- |
| Project guidance | Keep existing files | `--guides` creates missing `AGENTS.md` and, with `--claude`, `CLAUDE.md` |
| Record and message language | English | `--lang vi` |
| Allowed branch prefixes | `feature,fix,hotfix,chore,spike` | `--kinds topic,hotfix` |
| Markdown policy | Warn about unexpected paths or content | `--markdown enforce` |
| Squash matching | Off | Set `integration.detect_squash` in the [policy](plugins/agile-agent-workflow/skills/agile-agent-workflow/references/policy.md) after review |

Inspect `git status --short` in the project. Describe the real system in the overview and commit
the reviewed setup to the intended base before starting a task. The installer never stages, commits
or pushes. It does not install Git hooks or change discovery settings outside the selected checkout.

If a guide already exists, `--guides` preserves it. Review the link printed by the installer.
When appropriate, include a line like the following in your existing project instructions.

> For multi-step Git changes, use `$agile-agent-workflow` and read `.agents/skills/agile-agent-workflow/SKILL.md`.

## After pulling a project

Once the setup is tracked, a fresh clone of your project includes the skill. From that project,
review the installed code, then check it locally. No distribution checkout is needed.
For legacy projects with `.codex/workflow-policy.json`, substitute `.codex` for `.agents`.

```sh
python3 .agents/skills/agile-agent-workflow/scripts/workflow.py check
```

Ask an agent to use `$agile-agent-workflow`. If it does not discover skills automatically,
point it to the project's `SKILL.md` at the path above. Each clone has its own local reservations.

## First task

Run these commands in the target project. Substitute real files and a real branch.
Local-only projects can use `main` for both branch arguments and `sync --no-fetch`.

```sh
helper=.agents/skills/agile-agent-workflow/scripts/workflow.py
python3 "$helper" sync
python3 "$helper" status --format text
python3 "$helper" start --id api-timeout --owner dev-a --title "Limit request time" \
  --base origin/main --target origin/main --mode standard --scope src/client.py --scope tests/test_client.py
```

Work in the returned `path`. Fill in the returned `document`, run project checks and record the
results. Use `check --id api-timeout --owner dev-a` to verify the assignment. When acceptance criteria
are met, set the record to `review`. `prepare-close` checks evidence, removes the open record and
produces a proposed review description. Review and commit the changes, including any tracked record
deletion. After a web merge run `sync` to check integration. For the full sequence see the
[skill](plugins/agile-agent-workflow/skills/agile-agent-workflow/SKILL.md).

If the same change needs an additional file, reserve it before editing. For example, run
`python3 "$helper" extend --id api-timeout --owner dev-a --scope docs/agile/architecture/overview.md`
in the assigned worktree. This keeps the branch and existing notes, rechecks conflicts and risk, and
returns a task under review to active work. Update the evidence before requesting review again.

- [Parallel changes and handoffs](plugins/agile-agent-workflow/skills/agile-agent-workflow/references/multi-agent.md) cover
  target aliases, mutual file sharing with `--shared-path` and testing a trial merge.
- [Integration](plugins/agile-agent-workflow/skills/agile-agent-workflow/references/integration.md) covers forks, local merges,
  squash verification and CI.
- [Recovery](plugins/agile-agent-workflow/skills/agile-agent-workflow/references/troubleshooting.md) explains missing worktrees,
  `release-stale` and safe cancellation.

## Upgrade an existing copy

Compare the files in [the Agile manifest](plugins/agile-agent-workflow/skills/agile-agent-workflow/skill-manifest.txt) with the
existing skill in a review branch. Resolve intentional customizations and review old files separately.
Keep project policy, architecture, tasks and Git registry in place. Version 1 policies and records
without `shared_paths` or `mode` remain valid. Older open records default to `STANDARD`.
Existing prepared tasks retain their earlier closure requirements. Coordinate the upgrade of all helpers using the same registry
before relying on the new reservation rules. Use `check --ref HEAD` after committing the reviewed
upgrade. Roll back through Git after reconciling active assignments.
