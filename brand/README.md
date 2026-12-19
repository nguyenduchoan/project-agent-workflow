# Agile Agent Workflow

![Agile Agent Workflow](social-preview.png)

**One task. One worktree. Verified changes.**

Agile Agent Workflow gives coding agents a shared way to reserve files, implement changes in
separate Git worktrees and leave evidence for review. The publisher is
[nguyenduchoan](https://github.com/nguyenduchoan). Use the full product name in listings.
The stable plugin and skill identifier is `agile-agent-workflow`.

## Identity

| Asset | Usage |
| --- | --- |
| [Vector mark](../plugins/agile-agent-workflow/skills/agile-agent-workflow/assets/mark.svg) | The A is crossed by a check mark ending in a Git node. Keep the square proportions. |
| [512 × 512 icon](../plugins/agile-agent-workflow/skills/agile-agent-workflow/assets/logo.png) | The same icon appears in both plugin manifests. |
| [1280 × 640 cover](social-preview.png) | Preview card for sharing the project. Keep the publisher line legible. |
| Colors | Ink `#0B1D31`, mint `#41E3BA` and white `#F7F9FE`. |

## Local preview

Use [the project installer](../AGILE.md#install-in-a-project) for a team sharing its setup in Git.
For a plugin trial, start from a clean checkout and inspect the
[plugin folder](../plugins/agile-agent-workflow). Both hosts use the very same skill and helper.
Loading a plugin does not initialize your project. Project setup is a separate, explicit operation.

- **Claude Code** reads the [Claude manifest](../plugins/agile-agent-workflow/.claude-plugin/plugin.json).
  Run `claude plugin validate --strict ./plugins/agile-agent-workflow` and use
  `claude --plugin-dir ./plugins/agile-agent-workflow` to try a session.
  The full plugin command is `/agile-agent-workflow:agile-agent-workflow`.
  See [Claude Code plugin commands](https://code.claude.com/docs/en/skills).
- **Codex** reads the [portable manifest](../plugins/agile-agent-workflow/plugin.json).
  Point a local test catalog at `./plugins/agile-agent-workflow` following the
  [OpenAI packaging guide](https://developers.openai.com/plugins/build/plugins).
  The plugin needs a local Git checkout, Python and file access. It declares
  [local execution](https://developers.openai.com/plugins/deploy/desktop-only).
  Use `$agile-agent-workflow` to invoke the skill.

To make an archive from the reviewed commit, run this from the repository root.
The output contains only the plugin tree. Choose a new filename to preserve prior builds.

```sh
git archive --format=zip --output=../agile-agent-workflow-preview.zip HEAD:plugins/agile-agent-workflow
```

## Before a public listing

Collect feedback on setup, concurrent edits and evidence quality in disposable projects.
Check the paths on macOS and Linux. Retest an existing installation and a fresh clone.
Confirm the public documentation links, publisher details, support channel and privacy information
for the intended release. Verify the archive and review the current submission requirements for each
directory. The repository preview is independent of approval or publication by either host.
