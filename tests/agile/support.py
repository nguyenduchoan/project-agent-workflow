"""Shared fixtures: every test runs in disposable Git repositories and never touches the caller's repo."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SKILL = ROOT / "plugins/agile-agent-workflow/skills/agile-agent-workflow"
SCRIPTS = SKILL / "scripts"
WORKFLOW = SCRIPTS / "workflow.py"
INIT = SCRIPTS / "init.py"
sys.path.insert(0, str(SCRIPTS))

import workflow  # noqa: E402

V2_POLICY = {
    "version": 2,
    "architecture_directory": "docs/agile/architecture",
    "task_directory": "docs/agile/tasks",
    "markdown": {"required": ["AGENTS.md"], "allowed": ["AGENTS.md"], "legacy": ["README.md"]},
}


def isolated_env(base):
    """Ignore the developer's global/system Git configuration and pin the helper language."""
    config = Path(base) / "gitconfig"
    config.touch()
    env = dict(os.environ, GIT_CONFIG_GLOBAL=str(config), GIT_CONFIG_NOSYSTEM="1", AGILE_LANG="en",
               AGILE_LOCK_TIMEOUT="5", GIT_TERMINAL_PROMPT="0")
    env.pop("GIT_DIR", None)
    env.pop("GIT_WORK_TREE", None)
    return env


class GitCase(unittest.TestCase):
    policy_path = ".agents/workflow-policy.json"
    policy = V2_POLICY

    def setUp(self):
        workflow.set_language("en")
        self.temporary = tempfile.TemporaryDirectory(prefix="agile-test-")
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name).resolve()
        self.env = isolated_env(self.base)
        self.root = self.base / "repo"
        self.root.mkdir()
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "Workflow Test")
        self.git("config", "user.email", "workflow@example.invalid")
        self.write(self.root, self.policy_path, json.dumps(self.policy, indent=2))
        self.write(self.root, ".gitignore", ".local/\ndocs/agile/changes/\n")
        self.write(self.root, "AGENTS.md", "# Fixture instructions\n")
        self.write(self.root, "README.md", "# Existing documentation\n")
        self.write(self.root, "docs/agile/architecture/overview.md", "# Architecture\n")
        self.write(self.root, "src/a.py", "A = 1\n")
        self.write(self.root, "src/b.py", "B = 1\n")
        self.extra_fixture()
        self.commit(self.root, "baseline")

    def extra_fixture(self):
        pass

    def git(self, *args, cwd=None, check=True):
        result = subprocess.run(["git", "-c", "commit.gpgsign=false", "-C", str(cwd or self.root), *args],
                                text=True, capture_output=True, env=self.env)
        if check:
            self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip() if check else result

    def write(self, root, name, content):
        path = Path(root) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def commit(self, root, title):
        # All paths belong to this disposable fixture, including intentional deletions.
        paths = self.git("ls-files", "--cached", "--others", "--exclude-standard", "-z", cwd=root).split("\0")
        paths = list(dict.fromkeys(p for p in paths if p))
        if paths:
            self.git("--literal-pathspecs", "add", "-A", "--", *paths, cwd=root)
        self.git("commit", "-q", "--allow-empty", "-m", title, cwd=root)

    def run_script(self, script, *args, cwd=None, ok=True, env=None):
        result = subprocess.run([sys.executable, "-B", str(script), "--repo", str(cwd or self.root), *args],
                                text=True, capture_output=True, env=env or self.env)
        if ok:
            self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        else:
            self.assertNotEqual(result.returncode, 0, result.stdout)
        return result

    def cli(self, *args, cwd=None, ok=True, env=None):
        return self.run_script(WORKFLOW, *args, cwd=cwd, ok=ok, env=env)

    def set_policy(self, commit=True, **changes):
        policy = json.loads(json.dumps(self.policy))
        policy.update(changes)
        self.write(self.root, self.policy_path, json.dumps(policy, indent=2))
        if commit:
            self.commit(self.root, "policy change")
        return policy
