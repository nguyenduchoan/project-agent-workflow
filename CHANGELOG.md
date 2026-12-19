# Changelog

All notable changes are recorded here. Versions follow Semantic Versioning.

## Agile Agent Workflow 2.0.0 - Unreleased

- Changed the skill ID to `agile-agent-workflow` and added a shared plugin package for Codex and
  Claude Code. The project launcher remains `./install-agile.sh`.
- Preserved the earlier source checkout commands. Installations using `agile-software-delivery`
  require an [explicit upgrade](AGILE.md#upgrading-an-existing-project). No existing copy is replaced.
- Added the brand mark, social preview and local validation checks. The original
  `project-agent-workflow` package retains its own name, version and installation process.

## Coding Agent Workflow 1.3.0 - Unreleased

- Renamed the display title to Coding Agent Workflow. Kept the skill ID `agile-software-delivery`,
  installation paths and existing policy formats.
- Added `./install-agile.sh`, an optional `--guides` flag for missing project instructions and
  a read-only `--check` for installations. Added a fresh-clone test for teams sharing setup in Git.

## Agile Software Delivery 1.2.0 - Unreleased

- Combined risk-based delivery and credential checks with the existing worktree lifecycle.
  Added `--mode` to `start` and `adopt`, optional `risk.standard_paths` and `risk.strict_paths`
  in the policy, and automatic escalation from the scope and actual changes.
- Added compact tasks for narrow changes, strict rollout and rollback evidence for high-risk work,
  integration-time rechecks and focused guidance independent of model or hosting service.
- Added `extend` to reserve additional paths on the same task with ownership, conflict and risk checks.
- Open tasks without `mode` use `STANDARD`. Earlier prepared reservations keep their closure rules.
  Both installers and the root package version remain independent.

## 1.1.0 - Unreleased

- Added the independently installable Agile Software Delivery skill with
  English and Vietnamese guidance, configurable task policies, target-aware
  file reservations, explicit shared files and missing-worktree recovery.
  Its manifest and tests are separate from the root runtime.

- Disabled implicit skill invocation and documented explicit
  `$project-agent-workflow` usage.
- Added automatic architecture-base resolution, explicit opt-out, configurable
  sensitive paths, and deterministic stale-record enforcement.
- Added semantic Git metadata and safe related-task reference validation.
- Added `LIGHT`, `STANDARD`, and `STRICT` workflow modes with risk-based mode
  escalation while preserving legacy STANDARD-like task records.
- Added bounded project-specific secret patterns while making all built-in
  high-confidence checks mandatory and immutable through policy.
- Added Agent Skills compatibility metadata, manifest-assembled official
  validation in CI, focused validator tests, and release/version guidance.
- Strengthened installer manifest preflight with duplicate and traversal
  regression tests.
- Removed the undocumented `.mb` scanning suffix and added regression coverage.
- Scoped stale-record errors and checkout-relative Git checks to current work while
  preserving structural validation across active branches and history.
- Hardened architecture evidence discovery, affected-path matching, safe
  task-to-record links, confirmed/STRICT change-record requirements, and freshness
  checks without requiring task files to change in every sensitive diff.
- Added Ubuntu/macOS coverage for the portable core CI test job and aligned Python
  command and primary-branch documentation with actual behavior.
- Modularized the registry validator into Git, path/glob, policy, record,
  architecture, secret, and finding modules without changing V2 workflow rules.
- Added a generic trusted host registry with Codex and Claude Code adapters,
  interactive multi-select, repeatable `--host`, `--host all`, host listing,
  atomic multi-host preflight, and deterministic no-TTY behavior.
- Added shared host-neutral BCP-47-style language preferences, safe preservation
  and explicit update behavior, segment-aware glob semantics, and managed
  executable permission checks.

## 1.0.0 - 2026-09-04

- Added the repository-scoped Agent Skill and generic `.agents` registry template.
- Added a one-command, fail-closed installer with dry-run and idempotent reinstall.
- Added parent Git tracking rules, registry validation, package verification, and
  end-to-end security and lifecycle tests.
- Added open-source contribution, security, license, and CI metadata.
