#!/usr/bin/env python3
"""Integration tests in disposable Git repositories; never touch the caller's repo."""

import fcntl
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import workflow


SCRIPT = Path(__file__).with_name("workflow.py").resolve()


class WorkflowTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="agent-workflow-test-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name) / "repo"
        self.root.mkdir()
        self.git("init", "-b", "main")
        self.git("config", "user.name", "Workflow Test")
        self.git("config", "user.email", "workflow@example.invalid")
        policy = {
            "version": 1,
            "permanent_markdown": ["AGENTS.md"],
            "architecture_directory": "docs/agile/architecture",
            "task_directory": "docs/agile/tasks",
            "legacy_markdown": ["README.md"],
        }
        self.write(self.root, ".codex/workflow-policy.json", json.dumps(policy))
        self.write(self.root, ".gitignore", ".local/\ndocs/agile/changes/\n")
        self.write(self.root, "AGENTS.md", "# Fixture instructions\n")
        self.write(self.root, "README.md", "# Existing documentation\n")
        self.write(self.root, "docs/agile/architecture/overview.md", "# Architecture\n")
        self.write(self.root, "src/a.py", "A = 1\n")
        self.write(self.root, "src/b.py", "B = 1\n")
        self.commit(self.root, "baseline")

    def git(self, *args, cwd=None):
        result = subprocess.run(
            ["git", "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null",
             "-C", str(cwd or self.root), *args], text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def write(self, root, name, content):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        return path

    def commit(self, root, title):
        # All paths belong to this disposable fixture, including intentional deletions.
        paths = self.git("ls-files", "--cached", "--others", "--exclude-standard", "-z", cwd=root).split("\0")
        paths = list(dict.fromkeys(p for p in paths if p))
        if paths:
            self.git("add", "--", *paths, cwd=root)
        self.git("commit", "--allow-empty", "-m", title, cwd=root)

    def cli(self, *args, cwd=None, ok=True):
        result = subprocess.run([sys.executable, "-B", str(SCRIPT), "--repo",
                                 str(cwd or self.root), *args], text=True, capture_output=True)
        if ok:
            self.assertEqual(result.returncode, 0, result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0, result.stdout)
        return result

    def start_args(self, task_id="t1", owner="agent-a", scope="src/a.py", base="main"):
        return ["start", "--id", task_id, "--owner", owner, "--title", "Fixture task",
                "--base", base, "--scope", scope]

    def start(self, **kwargs):
        result = self.cli(*self.start_args(**kwargs))
        record = json.loads(result.stdout)
        return self.root / record["worktree"]

    def task(self, root, task_id="t1", **changes):
        path = root / "docs/agile/tasks" / (task_id + ".md")
        metadata, body = workflow.parse_task(path.read_text())
        metadata.update(changes)
        path.write_text(workflow.task_text(metadata, body))
        return path

    def ready(self, root, task_id="t1"):
        path = self.task(root, task_id, status="review",
                         validation="fixture-check: PASS (simulated acceptance in test)",
                         architecture="unchanged: fixture changes no contract")
        metadata, _ = workflow.parse_task(path.read_text())
        path.write_text(workflow.task_text(metadata, "\n# Fixture acceptance\n\n- [x] Verified fixture result.\n"))

    def registry(self):
        return json.loads((self.root / ".git/agent-workflow/registry.json").read_text())

    def remote(self):
        """Bare remote plus a separate clone that merges MRs the way a web UI does."""
        base = Path(self.temporary.name)
        origin, web = base / "origin.git", base / "web"
        self.git("init", "-q", "--bare", "-b", "main", str(origin), cwd=base)
        self.git("remote", "add", "origin", str(origin))
        self.git("push", "-q", "-u", "origin", "main")
        self.git("clone", "-q", str(origin), str(web), cwd=base)
        self.git("config", "user.name", "Web Merge", cwd=web)
        self.git("config", "user.email", "web@example.invalid", cwd=web)
        return web

    def finish(self, root, task_id="t1", owner="agent-a"):
        self.write(root, "src/a.py", "A = 2\n")
        self.ready(root, task_id)
        self.cli("prepare-close", "--id", task_id, "--owner", owner, cwd=root)
        self.commit(root, "finish " + task_id)

    def web_merge(self, web, branch, squash=False):
        self.git("pull", "-q", "--ff-only", "origin", "main", cwd=web)
        self.git("fetch", "-q", "origin", branch, cwd=web)
        if squash:
            self.git("merge", "-q", "--squash", "FETCH_HEAD", cwd=web)
            self.git("commit", "-q", "-m", "Squashed MR", cwd=web)
        else:
            self.git("merge", "-q", "--no-ff", "-m", "Merge branch '" + branch + "' into 'main'", "FETCH_HEAD", cwd=web)
        self.git("push", "-q", "origin", "main", cwd=web)

    def sync(self, *args, cwd=None):
        return json.loads(self.cli("sync", *args, cwd=cwd).stdout)

    def test_independent_tasks_share_registry_and_keep_dirty_main(self):
        self.write(self.root, "scratch.txt", "do not change")
        self.write(self.root, "src/b.py", "B = 99\n")
        before = self.git("status", "--porcelain")
        first = self.start()
        second = self.start(task_id="t2", owner="agent-b", scope="src/b.py")
        self.assertNotEqual(first, second)
        self.assertEqual(self.git("status", "--porcelain"), before)
        self.assertEqual((self.root / "src/b.py").read_text(), "B = 99\n")
        data = json.loads(self.cli("status", cwd=first).stdout)
        self.assertEqual(set(data["tasks"]), {"t1", "t2"})
        self.assertEqual(self.git("branch", "--show-current", cwd=second), "feature/t2")
        self.assertFalse(Path(data["tasks"]["t2"]["worktree"]).is_absolute())

    def test_wrong_owner_and_worktree_are_rejected(self):
        root = self.start()
        self.cli("check", "--id", "t1", "--owner", "agent-b", cwd=root, ok=False)
        self.cli("check", "--id", "t1", "--owner", "agent-a", ok=False)
        self.cli("check", "--id", "t1", "--owner", "agent-a", cwd=root)

    def test_scope_overlap_and_busy_owner_do_not_create_worktree(self):
        self.start(scope="src")
        self.cli(*self.start_args(task_id="t2", owner="agent-b"), ok=False)
        self.cli(*self.start_args(task_id="t3", owner="agent-a", scope="other"), ok=False)
        self.assertFalse((self.root / ".local/worktrees/t2").exists())
        self.assertFalse((self.root / ".local/worktrees/t3").exists())
        self.assertEqual(len(self.registry()["tasks"]), 1)

    def test_concurrent_duplicate_claim_has_exactly_one_owner(self):
        processes = [
            subprocess.Popen([sys.executable, "-B", str(SCRIPT), "--repo", str(self.root),
                              *self.start_args(owner=owner)],
                             text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            for owner in ("agent-a", "agent-b")
        ]
        results = [process.communicate(timeout=20) for process in processes]
        self.assertEqual(sum(process.returncode == 0 for process in processes), 1, results)
        self.assertEqual(len(self.registry()["tasks"]), 1)
        self.assertEqual(len(self.git("branch", "--list", "feature/t1").splitlines()), 1)

    def test_busy_registry_does_not_overwrite_state(self):
        root = self.start()
        before = (self.root / ".git/agent-workflow/registry.json").read_bytes()
        with (self.root / ".git/agent-workflow/registry.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.cli("handoff", "--id", "t1", "--from-owner", "agent-a",
                     "--to-owner", "agent-b", cwd=root, ok=False)
        self.assertEqual((self.root / ".git/agent-workflow/registry.json").read_bytes(), before)

    def test_handoff_invalidates_old_owner_and_updates_document(self):
        root = self.start()
        self.cli("handoff", "--id", "t1", "--from-owner", "wrong",
                 "--to-owner", "agent-b", cwd=root, ok=False)
        self.cli("handoff", "--id", "t1", "--from-owner", "agent-a",
                 "--to-owner", "agent-b", cwd=root)
        self.cli("check", "--id", "t1", "--owner", "agent-a", cwd=root, ok=False)
        self.cli("check", "--id", "t1", "--owner", "agent-b", cwd=root)
        metadata, _ = workflow.parse_task((root / "docs/agile/tasks/t1.md").read_text())
        self.assertEqual(metadata["owner"], "agent-b")

    def test_scope_checks_committed_changes_and_metadata_tampering(self):
        root = self.start()
        self.write(root, "src/b.py", "B = 2\n")
        self.commit(root, "outside scope")
        self.cli("check", "--id", "t1", "--owner", "agent-a", cwd=root, ok=False)
        self.task(root, scope=["src"])
        self.cli("check", "--id", "t1", "--owner", "agent-a", cwd=root, ok=False)

    def test_rename_cannot_hide_removal_outside_task_scope(self):
        root = self.start(scope="src/renamed.py")
        self.git("mv", "src/b.py", "src/renamed.py", cwd=root)
        self.commit(root, "rename from another task scope")
        self.cli("check", "--id", "t1", "--owner", "agent-a", cwd=root, ok=False)

    def test_backlog_task_can_start_without_losing_acceptance(self):
        metadata = {
            "id": "t1", "title": "Existing backlog", "owner": "",
            "branch": "feature/t1", "target": "refs/heads/main", "status": "backlog",
            "scope": ["src/a.py"], "depends_on": [], "validation": "", "architecture": "",
        }
        self.write(self.root, "docs/agile/tasks/t1.md",
                   workflow.task_text(metadata, "\n- [ ] Preserve this acceptance criterion.\n"))
        self.commit(self.root, "backlog")
        pending = json.loads(self.cli("status").stdout)["unregistered_tasks"]
        self.assertEqual(pending[0]["id"], "t1")
        root = self.start()
        content = (root / "docs/agile/tasks/t1.md").read_text()
        self.assertIn("Preserve this acceptance criterion.", content)
        actual, _ = workflow.parse_task(content)
        self.assertEqual(actual["owner"], "agent-a")
        self.assertEqual(actual["title"], "Existing backlog")
        self.write(root, "src/a.py", "A = 2\n")
        self.ready(root)
        self.cli("prepare-close", "--id", "t1", "--owner", "agent-a", cwd=root)
        self.commit(root, "complete versioned backlog task")
        self.git("merge", "--ff-only", "feature/t1")
        self.cli("close", "--id", "t1", "--owner", "agent-a", cwd=root)
        self.assertFalse((self.root / "docs/agile/tasks/t1.md").exists())

    def test_start_rejects_base_without_workflow_before_creating_worktree(self):
        self.git("checkout", "-b", "old-base")
        self.git("rm", ".codex/workflow-policy.json")
        self.commit(self.root, "old branch without workflow")
        self.git("checkout", "main")
        self.cli(*self.start_args(base="old-base"), ok=False)
        self.assertFalse((self.root / ".local/worktrees/t1").exists())

    def test_document_policy_rejects_duplicate_writer_or_branch(self):
        root = self.start()
        original, body = workflow.parse_task((root / "docs/agile/tasks/t1.md").read_text())
        for changes in ({"branch": "feature/t2"}, {"owner": "agent-b"}):
            metadata = dict(original, id="t2", **changes)
            self.write(root, "docs/agile/tasks/t2.md", workflow.task_text(metadata, body))
            self.cli("check", cwd=root, ok=False)

    def test_target_resurrecting_task_document_prevents_close(self):
        root = self.start()
        self.write(root, "src/a.py", "A = 2\n")
        self.ready(root)
        content = (root / "docs/agile/tasks/t1.md").read_text()
        self.cli("prepare-close", "--id", "t1", "--owner", "agent-a", cwd=root)
        self.commit(root, "prepare close")
        self.git("merge", "--ff-only", "feature/t1")
        self.write(self.root, "docs/agile/tasks/t1.md", content)
        self.commit(self.root, "task document resurrected during integration")
        self.cli("close", "--id", "t1", "--owner", "agent-a", cwd=root, ok=False)
        self.assertEqual(self.registry()["tasks"]["t1"]["status"], "closing")

    def test_adopt_existing_branch_preserves_dirty_files(self):
        self.git("checkout", "-b", "legacy/work")
        self.write(self.root, "src/a.py", "A = 5\n")
        result = self.cli("adopt", "--id", "legacy-task", "--owner", "agent-a",
                          "--title", "Legacy", "--base", "main", "--scope", "src/a.py")
        self.assertEqual(json.loads(result.stdout)["branch"], "legacy/work")
        self.assertEqual((self.root / "src/a.py").read_text(), "A = 5\n")
        self.assertEqual(self.git("branch", "--show-current"), "legacy/work")

    def test_cannot_adopt_integration_branch_as_its_own_task(self):
        self.cli("adopt", "--id", "t1", "--owner", "agent-a", "--title", "Wrong",
                 "--base", "main", "--scope", "src/a.py", ok=False)
        self.assertFalse((self.root / "docs/agile/tasks/t1.md").exists())

    def test_prepare_close_requires_acceptance_validation_and_architecture(self):
        root = self.start()
        self.cli("prepare-close", "--id", "t1", "--owner", "agent-a", cwd=root, ok=False)
        self.task(root, status="review")
        self.cli("prepare-close", "--id", "t1", "--owner", "agent-a", cwd=root, ok=False)
        self.ready(root)
        self.task(root, validation="")
        self.cli("prepare-close", "--id", "t1", "--owner", "agent-a", cwd=root, ok=False)
        self.task(root, validation="fixture PASS", architecture="updated: changed contract")
        self.cli("prepare-close", "--id", "t1", "--owner", "agent-a", cwd=root, ok=False)
        self.assertTrue((root / "docs/agile/tasks/t1.md").is_file())

    def test_full_lifecycle_requires_committed_cleanup_and_integration(self):
        root = self.start(base="HEAD")
        self.assertEqual(self.registry()["tasks"]["t1"]["target"], "refs/heads/main")
        self.write(root, "src/a.py", "A = 2\n")
        self.ready(root)
        self.cli("prepare-close", "--id", "t1", "--owner", "agent-a", cwd=root)
        self.assertFalse((root / "docs/agile/tasks/t1.md").exists())
        self.assertEqual(self.registry()["tasks"]["t1"]["status"], "closing")
        self.cli("close", "--id", "t1", "--owner", "agent-a", cwd=root, ok=False)
        self.commit(root, "finished task without its temporary document")
        self.cli("close", "--id", "t1", "--owner", "agent-a", cwd=root, ok=False)
        self.git("merge", "--ff-only", "feature/t1")
        self.cli("close", "--id", "t1", "--owner", "agent-a", cwd=root)
        self.assertEqual(self.registry()["tasks"]["t1"]["status"], "done")
        self.assertTrue(root.is_dir())  # No automatic destructive cleanup.
        self.assertFalse((self.root / "docs/agile/tasks/t1.md").exists())
        self.cli(*self.start_args(), ok=False)  # Closed IDs cannot be reused.

    def test_sync_closes_task_merged_on_web_and_prunes_without_force(self):
        web = self.remote()
        root = self.start(base="origin/main")
        self.finish(root)
        self.git("push", "-q", "-u", "origin", "feature/t1", cwd=root)
        report = self.sync()
        self.assertEqual([p["id"] for p in report["pending"]], ["t1"])
        self.assertIn("chờ merge", report["pending"][0]["reason"])
        self.web_merge(web, "feature/t1")
        report = self.sync("--prune")
        self.assertEqual([c["id"] for c in report["closed"]], ["t1"])
        self.assertEqual(self.registry()["tasks"]["t1"]["status"], "done")
        self.assertEqual(report["pruned"][0]["branch"], "feature/t1")
        self.assertFalse(root.exists())
        self.assertEqual(self.git("branch", "--list", "feature/t1"), "")
        self.assertEqual(self.sync()["closed"], [])  # Idempotent.

    def test_sync_fast_forwards_clean_local_target_before_closing(self):
        web = self.remote()
        root = self.start()
        self.finish(root)
        self.assertIn("chưa push", self.sync()["pending"][0]["reason"])
        self.git("push", "-q", "-u", "origin", "feature/t1", cwd=root)
        self.web_merge(web, "feature/t1")
        report = self.sync()
        self.assertEqual(report["fast_forwarded"][0]["branch"], "main")
        self.assertEqual(self.git("rev-parse", "main"), self.git("rev-parse", "origin/main"))
        self.assertEqual(self.registry()["tasks"]["t1"]["status"], "done")
        self.assertTrue(root.is_dir())  # Pruning stays opt-in.

    def test_sync_keeps_squash_merge_for_manual_reconciliation(self):
        web = self.remote()
        root = self.start(base="origin/main")
        self.finish(root)
        self.git("push", "-q", "-u", "origin", "feature/t1", cwd=root)
        self.web_merge(web, "feature/t1", squash=True)
        report = self.sync("--prune")
        self.assertEqual(report["closed"], [])
        self.assertIn("squash", report["pending"][0]["reason"])
        self.assertEqual(self.registry()["tasks"]["t1"]["status"], "closing")
        self.assertTrue(root.is_dir())

    def test_sync_dry_run_without_root_policy_and_hotfix_kind(self):
        web = self.remote()
        result = self.cli("start", "--id", "t1", "--owner", "agent-a", "--title", "Fixture hotfix",
                          "--kind", "hotfix", "--base", "origin/main", "--scope", "src/a.py")
        root = self.root / json.loads(result.stdout)["worktree"]
        self.assertEqual(self.git("branch", "--show-current", cwd=root), "hotfix/t1")
        self.finish(root)
        self.git("push", "-q", "-u", "origin", "hotfix/t1", cwd=root)
        self.web_merge(web, "hotfix/t1")
        (self.root / ".codex/workflow-policy.json").unlink()  # Main checkout may predate the workflow.
        report = self.sync("--dry-run")
        self.assertTrue(report["closed"][0]["dry_run"])
        self.assertEqual(self.registry()["tasks"]["t1"]["status"], "closing")

    def test_dependency_waits_for_close_and_base_containing_commit(self):
        root = self.start()
        args = self.start_args(task_id="t2", owner="agent-b", scope="src/b.py")
        self.cli(*args, "--depends-on", "t1", ok=False)
        self.write(root, "src/a.py", "A = 2\n")
        self.ready(root)
        self.cli("prepare-close", "--id", "t1", "--owner", "agent-a", cwd=root)
        self.commit(root, "completed dependency")
        self.git("merge", "--ff-only", "feature/t1")
        self.cli("close", "--id", "t1", "--owner", "agent-a", cwd=root)
        self.cli(*args, "--depends-on", "t1")

    def test_new_markdown_is_blocked_and_ignored_reports_stay_local(self):
        self.write(self.root, "docs/review-r99.md", "# Temporary review\n")
        self.cli("check", ok=False)
        (self.root / "docs/review-r99.md").unlink()
        self.write(self.root, "docs/agile/changes/test-run.md", "# Local evidence\n")
        self.cli("check")
        self.assertEqual(self.git("ls-files", "--others", "--exclude-standard"), "")

    def test_staged_check_uses_index_instead_of_clean_working_copy(self):
        root = self.start()
        path = self.task(root, status="done")
        self.git("add", "--", "docs/agile/tasks/t1.md", cwd=root)
        content = path.read_text().replace('status: "done"', 'status: "review"')
        path.write_text(content)
        self.cli("check", cwd=root)
        self.cli("check", "--staged", cwd=root, ok=False)

    def test_snapshot_policy_and_personal_paths_are_checked(self):
        self.write(self.root, "docs/agile/architecture/new.md", "# Architecture\n/home/example/report.md\n")
        self.cli("check", ok=False)
        (self.root / "docs/agile/architecture/new.md").unlink()
        self.write(self.root, "docs/unapproved.md", "# Unapproved\n")
        self.commit(self.root, "bad markdown")
        (self.root / "docs/unapproved.md").unlink()
        self.cli("check")  # Working tree deletion is valid.
        self.cli("check", "--ref", "HEAD", ok=False)  # Commit still contains it.

    def test_status_follows_task_state_without_changing_registry(self):
        root = self.start()
        self.task(root, status="blocked")
        before = (self.root / ".git/agent-workflow/registry.json").read_bytes()
        data = json.loads(self.cli("status").stdout)
        self.assertEqual(data["tasks"]["t1"]["status"], "blocked")
        self.assertEqual((self.root / ".git/agent-workflow/registry.json").read_bytes(), before)

    def test_invalid_id_and_path_escape_have_no_side_effects(self):
        self.cli(*self.start_args(task_id="../escape"), ok=False)
        self.cli(*self.start_args(scope="../outside"), ok=False)
        self.assertFalse((self.root / ".local").exists())
        self.assertFalse((self.root / "docs/agile/tasks").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
