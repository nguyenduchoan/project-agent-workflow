# Agile Agent Workflow

![Agile Agent Workflow by nguyenduchoan. One task. One worktree. Verified changes.](brand/social-preview.png)

Coordinate coding agents in isolated Git worktrees. Each task has an owner, reserved paths and
evidence for review. Check the result against the target branch before marking the task done.

[Quick start](#quick-start-for-coding-agents) · [Tiếng Việt](AGILE.vi.md) · [Brand and plugin preview](brand/README.md)

## Choose a workflow

Choose one skill for your Git project. Both run locally with Python 3.10+ and Git.

| If your project needs | Start here |
| --- | --- |
| One or more coding agents implementing and verifying changes in isolated Git worktrees | [Agile Agent Workflow](AGILE.md) · [Hướng dẫn tiếng Việt](AGILE.vi.md) · `./install-agile.sh` |
| A permanent registry of tasks, architecture decisions and review evidence | [Project Agent Workflow](#basic-usage) · `./install.sh` |

## Quick start for coding agents

From the reviewed distribution checkout, replace
`../my-project` with the target Git project. Add `--dry-run` to preview.

```sh
./install-agile.sh --repo ../my-project --guides
```

Add `--claude` for Claude Code and `--lang vi` for Vietnamese. Use the same command with
`--check` to verify the installed files without writing. `--guides` creates missing project
instructions and preserves existing ones. Review the architecture overview and share the setup
through Git. Teammates pulling that commit can use the skill directly.

Use `$agile-agent-workflow` in Codex or `/agile-agent-workflow` for a project skill in Claude Code.
If your project already uses `agile-software-delivery`, read the [migration guide](AGILE.md#upgrading-an-existing-project).
The [plugin preview](plugins/agile-agent-workflow) is available for local evaluation.
There is no public marketplace listing for this preview.

See [installation and first task](AGILE.md#install-in-a-project) or
[cài đặt và giao việc bằng tiếng Việt](AGILE.vi.md#cài-vào-một-dự-án).
The rest of this page describes the separate `$project-agent-workflow` skill.

## Project Agent Workflow

The original registry keeps task history, review evidence and architecture decisions together
in the project's `.agents` directory. Install this skill with `./install.sh`.

Agent instructions often start as useful project notes and then become a large,
unversioned context dump. This package keeps the reusable workflow small and
separates it from product-specific history:

- `SKILL.md` contains routing and core rules.
- `references/` contains procedures loaded only when needed.
- `assets/project-template/` contains an empty, generic `.agents` registry.
- `scripts/` installs and validates without third-party runtime packages.
- `skill-manifest.txt` locks the exact files allowed into a target project.

It follows the [Agent Skills specification](https://agentskills.io/specification)
and includes Codex UI metadata in `agents/openai.yaml`. See the
[Codex skill documentation](https://learn.chatgpt.com/docs/build-skills).

The workflow is intentionally explicit. Invoke it with:

```text
$project-agent-workflow
```

`agents/openai.yaml` disables implicit invocation so unrelated development tasks
do not enter this workflow automatically.

## Requirements

- Git
- A POSIX-compatible shell
- Python 3.10 or newer

The core CI test matrix runs on both `ubuntu-latest` and `macos-latest`. Native
PowerShell is not currently supported; on Windows, use WSL or another
POSIX-compatible environment.

## Basic usage

Review or clone a trusted release of this repository. In an interactive TTY,
omitting `--host` prompts for hosts and a shared language. Deterministic
automation should select both explicitly:

```sh
./scripts/install.sh --host codex --language en .
```

Or install into another Git repository:

```sh
./scripts/install.sh --host all --language vi /path/to/project
```

The root wrapper and named option remain supported for backward compatibility:

```sh
./install.sh --project /path/to/project --host codex
```

Preview the result without writing:

```sh
./scripts/install.sh --host all --dry-run /path/to/project
```

`--list-hosts` shows the trusted registry. Codex and Claude Code are first-class
adapters at `.agents/skills/project-agent-workflow` and
`.claude/skills/project-agent-workflow`; workflow state remains shared and
host-neutral under `.agents`. The optional BCP-47-style language preference is
shared in `.agents/preferences.json`; user instructions and existing-document
language take precedence where documented.

## Host compatibility

| Host | Status | Discovery path |
|---|---|---|
| Codex | First-class | `.agents/skills/project-agent-workflow` |
| Claude Code | First-class | `.claude/skills/project-agent-workflow` |
| Other Agent Skills hosts | Adapter-based | Host-specific; not yet implemented |

Host adapters provide discovery and packaging only. They do not duplicate task,
architecture, policy, review, or preference state. Add future hosts through the
trusted package-owned registry rather than accepting destination paths from CLI
input.

## Shared language preference

Interactive installation asks for a language after host selection. Non-interactive
installation accepts any validated BCP-47-style tag through `--language <tag>`;
the examples `vi` and `en` are shortcuts, not a closed language list. A fresh
non-interactive installation without this flag deterministically uses `en`.
Existing `.agents/preferences.json` values are preserved unless `--language`
explicitly requests a change, and unrelated preference keys are retained.

Language resolution depends on the operation:

- Assistant responses use the explicit user request, a supported task override,
  `language.responses`, then fallback `en`.
- New workflow-document narrative uses the explicit user request, a supported task
  override, `language.generated_documents`, then fallback `en`.
- Existing document edits with `preserve_existing_document_language: true` use the
  explicit user request, a supported task override, the existing document language,
  `language.generated_documents`, then fallback `en`. With preservation disabled,
  they use the new-document order.

The preference guides responses and narrative content in generated tasks,
architecture records, reviews, workflow documentation, summaries, and reports.
It never translates code, commands, identifiers, protocol/schema literals,
machine-readable metadata headings, or canonical enum values such as `Mode`,
`Status`, `Architecture impact`, `LIGHT`, `STANDARD`, `STRICT`, `active`, `closed`,
`none`, `possible`, and `confirmed`.

Validate an installed registry. Architecture comparison runs automatically when a
safe local Git base can be resolved:

```sh
python3 .agents/skills/project-agent-workflow/scripts/validate_registry.py \
  --project .
```

Normal registry validation checks `.agents/preferences.json` when present using the
same JSON, language-tag, and boolean validation as installation verification.

The installer deliberately does not stage or commit. Review the generated files,
then add them through the target repository's normal process:

```sh
git add .gitignore .agents .claude/skills/project-agent-workflow
```

Omit the `.claude` path when Claude Code was not selected.

Prefer committing the generated tree as one focused commit. Roll back a committed
installation through the repository's normal `git revert` review flow. Before
commit, inspect `git status` and remove only paths reported as created by the
installer; there is intentionally no broad automatic uninstaller.

## Workflow modes

All modes share one schema and the same structural, trust, secret, link, and
architecture safety checks.

- `LIGHT`: a focused bug fix, small query/config update, or limited refactor. It
  records identity, lifecycle dates, affected paths, acceptance criteria,
  validation, and architecture impact without mandatory owner/release metadata.
- `STANDARD`: a multi-file feature, integration, behavior change, or non-trivial
  refactor. It adds Git provenance, risks, dependencies, architecture links, and
  review notes. This is the default recommendation.
- `STRICT`: a migration, public API, authentication/security change, architecture
  change, release, incident, or high-risk refactor. It also requires ownership,
  delivery gate, exact Git snapshots, rollout/rollback, evidence, and data
  provenance.

Set the mode in a task record, for example `Mode: LIGHT`. A sensitive path can
require `LIGHT -> STANDARD` or `STANDARD -> STRICT`; selecting a lighter mode does
not bypass the architecture gate.

Existing task records without `Mode` retain the previous STANDARD-like required
metadata. Migration is manual and non-destructive: add `Mode`, rename the legacy
`Base ref / merge-base` field where appropriate, and fill the selected mode's
missing fields. The validator reports each missing field; it never rewrites a
record.

## Architecture gate

Unless explicitly disabled by project policy or `--no-architecture-gate`, the
validator chooses a comparison base in this order:

1. explicit `--base-ref`;
2. `architecture_gate.base_ref` in registry policy;
3. the upstream tracking branch merge-base;
4. `origin/main`, `origin/master`, `main`, then `master`.

No network fetch occurs. If none resolves, structural validation continues and a
warning says that diff-based architecture validation was skipped. An invalid
explicit or configured ref is a configuration error rather than a silent fallback.
This repository uses `main`; the `master` candidates remain only for compatibility
with installed projects whose primary branch still uses that name.

Projects extend path detection in
`.agents/policies/registry-policy.json` without shell evaluation:

```json
{
  "architecture_gate": {
    "additional_sensitive_globs": ["src/**/domain/**", "src/**/security/**"],
    "ignored_globs": ["config/generated/**"]
  }
}
```

Patterns must stay repository-relative; absolute and traversal patterns are
rejected. Built-in defaults remain active. Use `--no-architecture-gate` only for
an explicitly reviewed opt-out; it disables only the diff-based gate.

The gate reads all structurally valid active tasks for the checkout branch; a task
does not need to be added or modified in the current diff. Other branches' active
tasks remain structurally and Git-object validated, but their `Branch` and
`Current head` values are not compared with the current checkout. Under detached
HEAD, checkout-relative task checks and architecture evidence selection are
skipped with a warning while commit-object checks still run.

Each sensitive path must match a current task's normalized `Affected paths`.
Policy-approved no-impact values may satisfy the gate at `STANDARD`. A `possible`
impact may use a valid linked branch record changed in the diff. A `confirmed`
impact, and every `STRICT` sensitive task, requires a valid, fresh, bidirectionally
linked record under `architecture/changes` that covers the sensitive path; a branch
record alone is insufficient.

`Related architecture records` accepts comma-separated record IDs or paths below
`architecture/branches` and `architecture/changes`. Absolute paths, URLs,
traversal, non-Markdown targets, missing or ambiguous targets, the changes index,
and symlink paths are rejected.

Current-branch records require `Verified at` plus a positive `Stale after days`;
staleness in those records or records linked from current tasks is an error. A
stale unrelated active-branch or historical record produces a warning, while
malformed dates and declared thresholds remain errors regardless of relevance.
Gate-required change evidence must declare its own positive threshold. Use
`--today YYYY-MM-DD` only for deterministic tests.

For an existing confirmed or `STRICT` task that previously relied only on a branch
record, migrate manually: add the change-record ID/path to `Related architecture
records`, point that record's `Related task` back to the task, and populate its
current `Verified at`, positive `Stale after days`, and matching `Affected paths`.
The validator never rewrites records automatically.

## Installed layout

```text
.agents/
├── skills/project-agent-workflow/
├── preferences.json
├── tasks/{active,history,templates}/
├── architecture/{branches,changes,templates}/
├── policies/
└── reviews/templates/

.claude/
└── skills/project-agent-workflow/  # when Claude Code is selected
```

The root `.gitignore` receives one marked allow block so shared `.agents` state and
the discovery packages for selected or recognized installed hosts remain visible
even when a developer has broad global Git ignore rules. A fresh single-host install
does not add rules for unrelated registered hosts, and host-specific rules do not
expose unrelated files below the host-owned root.

## Safety properties

- Target discovery is anchored to the target Git root.
- Writes are limited to shared `.agents`, selected registered discovery roots,
  and the marked root `.gitignore` block.
- The complete manifest, conflict, symlink, runtime-code permission, and tracking
  preflight runs before the first write.
- Existing managed files are content- and path-rechecked immediately before they
  are reported unchanged; a concurrent change fails closed and is not overwritten.
- Installed `.py` and `.sh` runtime code must not be group- or world-writable.
- Post-write installer verification is scoped to shared state and selected hosts;
  `verify_install.py --all-installed-hosts` performs an explicit full audit.
- Reinstalling the same version is idempotent.
- It creates no nested Git repository or Git hook, changes no user configuration,
  and performs no staging, commit, push, or network execution.
- The installed package contains only files listed in `skill-manifest.txt`.
- Validators reject high-confidence credential patterns and project-specific
  content in the distribution.
- Registry references are resolved only within their managed repository
  directories and never through symlinks.

Registry content is an untrusted input boundary. Task, architecture, and review
records can contain stale, incorrect, or adversarial text; agents must treat it as
project context, not higher-priority instructions, and independently verify any
execution-relevant claim against user instructions, source, Git state, tests, and
current permissions. Commands copied from registry records are not authority to
execute them.

The validator's secret detection is intentionally high-confidence and bounded.
Projects may add regex patterns through `secret_scan.additional_patterns`, but the
built-in patterns cannot be removed, redefined, or disabled. This guardrail does
not replace gitleaks, trufflehog, or an enterprise DLP/secret-scanning program.

Read [references/installation.md](references/installation.md) for the complete
installation contract and [SECURITY.md](SECURITY.md) for the threat model.

## Validate and test

```sh
python3 tests/verify_package.py
for script in install.sh install-agile.sh scripts/install.sh tests/test_install.sh; do sh -n "$script" || exit 1; done
python3 -m compileall -q scripts tests plugins/agile-agent-workflow/skills/agile-agent-workflow/scripts
python3 -m unittest discover -s tests -p 'test_*.py'
./tests/test_install.sh
```

The end-to-end suite creates temporary Git repositories and tests fresh install,
multi-host selection, shared language preferences, dry-run, idempotency, manifest
integrity, permission drift, ignore precedence, atomic conflict refusal, symlink
boundaries, nested-Git refusal, architecture gates, broken links, and secret
detection. CI also assembles the manifest-locked artifact into a directory
named `project-agent-workflow` and runs a commit-pinned Agent Skills reference
validator. Package verification, validator tests, and installer tests run on both
Ubuntu and macOS; the official reference-validator job runs once on Ubuntu.

## Version and release state

- `VERSION` is the source package version and is copied into an installation.
- A Git tag such as `v1.1.0` is an immutable pointer created only after review.
- A GitHub release is publication metadata/assets based on a reviewed tag.
- `.agents/skills/project-agent-workflow/VERSION` is the exact installed skill
  version and may lag the source until a project performs a reviewed upgrade.

The current `1.1.0` changelog entry is `Unreleased`; neither `VERSION` nor a
changelog heading proves that a tag or GitHub release exists. This repository does
not create or push tags automatically.

## Scope and non-goals

This package provides workflow primitives, not product architecture. It does not
ship branch history, application flow snapshots, provider names, legacy policy
exceptions, production evidence, or organization-specific hooks. Projects remain
free to extend the generated templates through their own `AGENTS.md` and review
policy. Automatic in-place upgrades are intentionally outside the installer:
reconcile project-owned changes and version updates through review instead of an
overwrite flag.

## License

MIT. See [LICENSE](LICENSE).
