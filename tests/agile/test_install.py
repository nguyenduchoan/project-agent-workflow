"""Exercise the independent installer through its CLI in disposable Git repositories."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from .support import GitCase, INIT, ROOT, SKILL, isolated_env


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

    def launch(self, *args, cwd=None, ok=True):
        result = subprocess.run([str(ROOT / "install-agile.sh"), *args], cwd=cwd or self.root, env=self.env,
                                text=True, capture_output=True)
        self.assertEqual(result.returncode == 0, ok, result.stderr + result.stdout)
        return result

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

    def test_launcher_from_target_and_fresh_clone_needs_no_reinstallation(self):
        (self.root / "AGENTS.md").unlink()
        self.commit(self.root, "no project guides yet")
        args = ("--repo", ".", "--guides", "--lang", "vi", "--claude")
        before = self.snapshot()
        self.launch(*args, "--check", ok=False)
        result = self.launch(*args, "--dry-run")
        self.assertIn("+ AGENTS.md", result.stdout)
        self.assertIn("+ CLAUDE.md", result.stdout)
        self.assertEqual(before, self.snapshot())
        installed = self.launch(*args)
        self.assertIn("$agile-agent-workflow", installed.stdout)
        for name, host in (("AGENTS.md", ".agents"), ("CLAUDE.md", ".claude")):
            text = (self.root / name).read_text(encoding="utf-8")
            self.assertIn("trợ lý lập trình", text)
            link = host + "/skills/" + SKILL.name + "/SKILL.md"
            self.assertIn("(" + link + ")", text)
            self.assertTrue((self.root / link).is_file())
        self.assertFalse((self.root / ".agents/skills/project-agent-workflow").exists())
        self.commit(self.root, "share project setup")
        clone = self.base / "second checkout"
        self.git("clone", "-q", str(self.root), str(clone), cwd=self.base)
        self.launch(*args, "--check", cwd=clone)
        self.run_script(clone / ".agents/skills" / SKILL.name / "scripts/workflow.py", "check", cwd=clone)
        self.assertEqual(self.git("status", "--porcelain", cwd=clone), "")

    def test_launcher_preserves_existing_guides_and_target_paths_with_spaces(self):
        self.write(self.root, "CLAUDE.md", "# Team guidelines\n")
        before = self.snapshot()
        args = ("--repo", self.root.name, "--guides", "--claude")
        output = self.launch(*args, cwd=self.base).stdout
        self.assertIn("Preserved", output)
        self.assertTrue(before.items() <= self.snapshot().items())
        installed = self.snapshot()
        self.launch(*args, "--check", cwd=self.base)
        self.launch(*args, cwd=self.base)
        self.assertEqual(installed, self.snapshot())

    def test_check_reports_missing_and_modified_installation_without_repairing(self):
        args = ("--repo", ".", "--guides")
        self.launch(*args)
        self.assertFalse((self.root / "CLAUDE.md").exists())
        (self.skill / "references/integration.md").unlink()
        missing = self.snapshot()
        self.launch(*args, "--check", ok=False)
        self.assertEqual(missing, self.snapshot())
        self.launch(*args)
        self.write(self.skill, "SKILL.md", "Project customizations\n")
        changed = self.snapshot()
        self.launch(*args, "--check", ok=False)
        self.launch(*args, ok=False)
        self.assertEqual(changed, self.snapshot())

    def test_guides_are_opt_in_and_use_the_actual_legacy_location(self):
        (self.root / "AGENTS.md").unlink()
        custom = {"version": 1, "architecture_directory": "design", "task_directory": "work",
                  "legacy_markdown": ["README.md", "AGENTS.md"]}
        self.write(self.root, ".codex/workflow-policy.json", json.dumps(custom))
        self.init("--claude")
        for name in ("AGENTS.md", "CLAUDE.md"):
            self.assertFalse((self.root / name).exists())
        self.init("--guides")
        guide = (self.root / "AGENTS.md").read_text()
        self.assertIn("Agile Agent Workflow", guide)
        self.assertIn("(.codex/skills/agile-agent-workflow/SKILL.md)", guide)

    def test_guide_rejected_by_existing_policy_is_caught_before_writes(self):
        self.set_policy(commit=False)
        before = self.snapshot()
        self.launch("--repo", ".", "--guides", "--claude", ok=False)
        self.assertEqual(before, self.snapshot())
        self.launch("--repo", ".", "--claude")
        self.assertFalse((self.root / "CLAUDE.md").exists())

    def test_source_commands_from_version_one_use_the_new_package(self):
        old = ROOT / "agile-software-delivery/scripts"
        self.run_script(old / "init.py", "--guides")
        self.assertTrue((self.skill / "SKILL.md").is_file())
        self.assertFalse((self.root / ".agents/skills/agile-software-delivery").exists())
        self.run_script(old / "workflow.py", "check")

    def test_existing_old_skill_blocks_mixed_install_without_mutation(self):
        for host in (".agents", ".codex", ".claude"):
            with self.subTest(host=host):
                old = self.root / host / "skills/agile-software-delivery"
                self.write(old, "SKILL.md", "Keep the old project skill and all its customizations.")
                before = self.snapshot()
                for mode in ((), ("--dry-run",), ("--check",)):
                    output = self.launch("--repo", ".", "--guides", *mode, ok=False)
                    self.assertIn("agile-software-delivery", output.stderr)
                    self.assertEqual(before, self.snapshot())
                self.assertFalse(self.skill.exists())
                shutil.rmtree(old)

    def test_launcher_requires_target_and_stops_before_linked_guides(self):
        before = self.snapshot()
        self.launch("--guides", ok=False)
        self.launch("--repo", ".", "--check", "--dry-run", ok=False)
        self.launch("--repo", str(self.base), ok=False)
        outside = self.write(self.base, "outside.md", "unrelated")
        link = self.root / "CLAUDE.md"
        link.symlink_to(outside)
        self.launch("--repo", ".", "--guides", "--claude", ok=False)
        self.assertTrue(link.is_symlink())
        self.assertEqual(outside.read_text(), "unrelated")
        link.unlink()
        self.assertEqual(before, self.snapshot())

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
