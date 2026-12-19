# Policy, Markdown rules and registry

Read this when you change `.agents/workflow-policy.json` (0.x repositories: `.codex/workflow-policy.json`), when
`check` rejects a Markdown file, or when you need to know where the helper keeps state.

## Policy file

The policy is committed with the code, so every branch carries the rules it was written under. New installations use warning mode. Here is an example with enforcement enabled.

```json
{
  "version": 2,
  "language": "en",
  "architecture_directory": "docs/agile/architecture",
  "task_directory": "docs/agile/tasks",
  "task_template": "",
  "markdown": {
    "mode": "enforce",
    "required": ["AGENTS.md"],
    "allowed": ["AGENTS.md", "CLAUDE.md", "CHANGELOG.md", "docs/site/**", "**/README.md"],
    "legacy": ["docs/old-notes.md"],
    "forbidden_patterns": ["internal\\.example\\.com"]
  },
  "branches": { "kinds": ["feature", "fix", "hotfix", "chore", "spike"], "default_kind": "feature" },
  "risk": { "standard_paths": ["services/**/routes/**"], "strict_paths": ["public/schema/**"] },
  "integration": { "detect_squash": false },
  "prune": { "disposable": ["generated"] }
}
```

| Key | Meaning |
| --- | --- |
| `language` | `en` or `vi`: helper messages and new task records. `AGILE_LANG` overrides it per process. |
| `architecture_directory` | Durable architecture; `<dir>/overview.md` must exist. |
| `task_directory` | Open task records, one `<id>.md` each. |
| `task_template` | Optional repository path of a Markdown template; `{title}` and `{id}` are replaced. Keep `TODO(agile)` markers for the parts an agent must fill in: `prepare-close` refuses records that still contain them. The template must itself be an allowed Markdown path. |
| `markdown.mode` | `enforce` (errors), `warn` (report only) or `off` (no location or content rules). Task records are always validated. |
| `markdown.required` | Files that must exist. |
| `markdown.allowed` | Where new Markdown may live, besides the architecture and task directories. |
| `markdown.legacy` | Exemptions from optional Markdown rules. Task and architecture credential checks remain mandatory. |
| `markdown.forbidden_patterns` | Extra regular expressions (at most 50) that allowed Markdown must not match, such as internal hostnames. |
| `branches.kinds` | Allowed `start --kind` values; branches are `<kind>/<task-id>`. |
| `branches.default_kind` | Kind used when `start` gets no `--kind`. |
| `risk.standard_paths` | Additional paths requiring at least `STANDARD`. |
| `risk.strict_paths` | Additional paths requiring `STRICT`, even when `--mode light` is requested. |
| `integration.detect_squash` | Let `sync` close a task when a target commit carries exactly the task's files (squash, rebase, cherry-pick). |
| `prune.disposable` | Extra ignored directory names that pruning may delete with a closed worktree. |

Unknown keys inside `markdown`, `branches`, `risk`, `integration` and `prune` are errors, so typos do not silently weaken a
rule. Top-level keys the helper does not know are ignored.

### Path patterns

Risk lists extend built-in defaults with up to 100 patterns of 256 characters each.
They use the same repository-relative patterns as `allowed` and `legacy`. `*` matches within one path segment, `**` across
segments, `?` one character, and a trailing `/` means the whole directory. Brackets are literal, so a file named
`[TEST]notes.md` needs no escaping. A pattern without wildcards matches the path itself and everything below it.

### Version 1 policies

0.x repositories use version 1: `permanent_markdown` (exact paths that must exist and are allowed) and
`legacy_markdown` (exact paths exempt from optional content rules). The helper still reads them, and a version 1 file
may also carry the version 2 sections above. To migrate, move the lists into `markdown.required`/`allowed` and
`markdown.legacy`, then set `"version": 2`.

## What `check` enforces

- The policy and `<architecture_directory>/overview.md` exist in the snapshot.
- Task and architecture Markdown are checked for credential patterns even in `off` and `warn` modes.
- With Markdown rules enabled, every Markdown file is in the architecture or task directory, matches `allowed`, or matches `legacy`.
- Allowed, architecture and task Markdown contain no personal or absolute local paths (`/home/...`, `/Users/...`,
  `~/...`, `C:\...`) and match no `forbidden_patterns`. URLs are fine.
- Each task record parses, is named `<id>.md`, has an open status, and no two records share a branch or an active
  owner.
- Markdown inside a vendored copy of this skill (`.agents/skills/agile-software-delivery/`,
  `.codex/skills/agile-software-delivery/`, `.claude/skills/agile-software-delivery/`) is package content and is
  skipped.

`check` reads the working tree, `check --staged` the index and `check --ref <commit>` a commit; the policy always
comes from the same snapshot. Do not hide a tracked file with `.gitignore`; delete it in a cleanup commit.

Local evidence (prompts, logs, review notes) belongs in ignored paths: `.local/agent-runs/<task-id>/` or
`docs/agile/changes/`.

## Task record

The header is enclosed by `---` lines and has one JSON value per key per line. Use the generated
record as the starting point. Keep `id`, `branch`, `target`, `owner`, `scope`, optional `shared_paths`
and `depends_on` consistent with the assignment. Use `handoff` for ownership and `extend` to add paths.
The body describes the outcome, limits, acceptance criteria and evidence. A completed example
before calling `prepare-close` follows.

```markdown
---
id: "api-timeout"
title: "Limit request time"
owner: "writer-a"
branch: "feature/api-timeout"
target: "refs/remotes/origin/main"
status: "review"
mode: "STANDARD"
scope: ["src/client.py", "tests/test_client.py"]
depends_on: []
validation: "python3 -m unittest tests.test_client — PASS, 4 tests"
architecture: "unchanged: existing timeout contract is preserved"
---

- [x] A delayed response triggers the configured timeout.
- [x] A timely response still succeeds.
```

See [risk and architecture](decisions.md) for mode selection and the three extra fields for strict work.
Older task records without `mode` are read as `STANDARD`. Existing prepared tasks keep their prior
closure checks. `check --staged` and `check --ref HEAD` validate snapshot documentation. Use
`check --id ID --owner OWNER` in the assigned worktree for the effective risk level and scope.

Use `backlog` or `ready` for planned work and `in_progress` for assigned work.
Use `blocked` with the reason and next step. Mark `review` only after completing the checks.
The helper validates structure. A reviewer must still verify the truth of the evidence.

## Registry

Ownership lives outside the working tree in `<git-common-dir>/agent-workflow/registry.json`, shared by all
worktrees of one clone and never committed. Writes take an OS file lock (waiting up to `AGILE_LOCK_TIMEOUT`
seconds, default 30) and replace the file atomically. Each task keeps its scope, owner, branch, target, base,
timestamps and an event history (`status --all`). Finished tasks stay registered so IDs are never reused.

The registry coordinates one clone only. Independent clones must agree on owners through your issue tracker or
chat; `start` refuses a branch that already exists on a remote, which catches most duplicate claims after a
`sync` (fetch).

Never edit the registry to take ownership. If it is corrupted, keep a copy for inspection, repair the JSON
syntax, and re-check every open task against its worktree before continuing.
