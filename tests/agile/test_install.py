"""Exercise the independent installer through its CLI in disposable Git repositories."""

import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest

from .support import GitCase, INIT, SKILL, isolated_env


class InstallTest(GitCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="agile install ")
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.env = isolated_env(self.base)
        self.root = self.base / "sample project"
        self.root.mkdir()
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.invalid")
        self.write(self.root, "README.md", "# Sample project\n")
        self.write(self.root, "AGENTS.md", "# Local conventions\n")
        self.commit(self.root, "baseline")
        self.skill = self.root / ".agents/skills" / SKILL.name

    def init(self, *args, ok=True):
        return self.run_script(INIT, *args, ok=ok)

    def snapshot(self):
        return {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob("*")
                if p.is_file() and ".git" not in p.parts}

    def test_dry_run_and_rerun_preserve_project_and_index(self):
        self.write(self.root, "README.md", "work in progress")
        self.git("add", "README.md")
        index = self.git("write-tree")
        self.write(self.root, "local.txt", "unrelated")
        before = self.snapshot()
        self.init("--dry-run", "--claude")
        self.assertEqual(self.snapshot(), before)
        self.init("--claude")
        after = self.snapshot()
        self.assertTrue(before.items() <= after.items())
        self.assertEqual(self.git("write-tree"), index)
        self.assertEqual(self.git("rev-list", "--count", "HEAD"), "1")
        self.init("--claude")
        self.assertEqual(after, self.snapshot())
        files = (SKILL / "skill-manifest.txt").read_text().splitlines()
        for destination in (self.skill, self.root / ".claude/skills" / SKILL.name):
            self.assertEqual(sorted(p.relative_to(destination).as_posix() for p in destination.rglob("*")
                                    if p.is_file()), files)
            for name in files:
                self.assertEqual((destination / name).read_bytes(), (SKILL / name).read_bytes())

    def test_vendored_helper_in_fresh_repository(self):
        self.init("--lang", "vi", "--kinds", "topic,urgent")
        policy = json.loads((self.root / self.policy_path).read_text())
        self.assertEqual(policy["branches"]["default_kind"], "topic")
        self.assertEqual(policy["language"], "vi")
        self.assertFalse((self.root / ".claude").exists())
        self.commit(self.root, "adopt")
        script = self.skill / "scripts/workflow.py"
        self.run_script(script, "check", "--ref", "HEAD")
        output = self.run_script(script, "start", "--id", "abc", "--title", "Change",
                                 "--owner", "dev", "--base", "main", "--scope", "src")
        task = json.loads(output.stdout)
        self.assertEqual(task["branch"], "topic/abc")
        self.assertTrue((Path(task["path"]) / task["document"]).is_file())
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_existing_policy_and_architecture_are_preserved(self):
        custom = {"version": 1, "architecture_directory": "design", "task_directory": "work",
                  "legacy_markdown": ["README.md", "AGENTS.md"]}
        old = self.write(self.root, ".codex/workflow-policy.json", json.dumps(custom))
        overview = self.write(self.root, "design/overview.md", "Real decisions\n")
        self.init("--lang", "vi", ok=False)
        self.init()
        self.assertEqual(old.read_text(), json.dumps(custom))
        self.assertEqual(overview.read_text(), "Real decisions\n")
        self.assertFalse(self.skill.exists())
        self.assertTrue((old.parent / "skills" / SKILL.name / "SKILL.md").is_file())
        self.assertFalse((self.root / "docs").exists())

    def test_preflight_checks_all_hosts_and_does_not_run_existing_code(self):
        module = self.root / ".claude/skills" / SKILL.name / "scripts/workflow.py"
        self.write(module.parent, module.name, "open('unexpected', 'w').close()\n")
        before = self.snapshot()
        self.init("--claude", ok=False)
        self.assertEqual(self.snapshot(), before)
        self.assertFalse(self.skill.exists())

    def test_linked_destination_or_gitignore_is_refused_before_changes(self):
        outside = self.base / "outside"
        outside.mkdir()
        for name in (".agents", "docs", ".gitignore"):
            with self.subTest(name=name):
                link = self.root / name
                link.symlink_to(outside)
                self.init(ok=False)
                self.assertEqual(list(outside.iterdir()), [])
                self.assertFalse(self.skill.exists())
                link.unlink()
        previous = self.write(outside, "existing", "kept")
        os.link(previous, self.root / ".gitignore")
        self.init(ok=False)
        self.assertEqual(previous.read_text(), "kept")
        self.assertFalse(self.skill.exists())

    def test_extra_files_never_ship_and_unsafe_sources_are_refused(self):
        src = self.base / "source" / SKILL.name
        shutil.copytree(SKILL, src)
        self.write(src, "local.txt", "never install")
        installer = src / "scripts/init.py"
        self.run_script(installer)
        self.assertFalse((self.skill / "local.txt").exists())
        original = self.snapshot()
        runtime = src / "scripts/workflow.py"
        runtime.chmod(0o777)
        self.run_script(installer, ok=False)
        runtime.chmod(0o755)
        module = src / "references/policy.md"
        module.unlink()
        module.symlink_to(self.root / "README.md")
        self.run_script(installer, ok=False)
        self.assertEqual(self.snapshot(), original)

    def test_manifest_traversal_and_duplicates_are_rejected(self):
        src = self.base / "source" / SKILL.name
        shutil.copytree(SKILL, src)
        manifest = src / "skill-manifest.txt"
        entries = manifest.read_text().splitlines()
        for extra in ("../secret", "references/../../secret.md", "SKILL.md", ".git/config"):
            manifest.write_text("\n".join(sorted(entries + [extra])) + "\n")
            self.run_script(src / "scripts/init.py", ok=False)
            self.assertFalse(self.skill.exists())

    def test_gitignore_keeps_original_bytes(self):
        ignore = self.root / ".gitignore"
        original = b"# caf\xe9\r\ncache/"
        ignore.write_bytes(original)
        self.init()
        self.assertTrue(ignore.read_bytes().startswith(original + b"\n"))
        for name in ("worktrees", "agent-runs", "reviews"):
            self.git("check-ignore", "-q", ".local/" + name + "/sample")


if __name__ == "__main__":
    unittest.main()
