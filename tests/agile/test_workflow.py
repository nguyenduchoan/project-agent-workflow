#!/usr/bin/env python3
"""Integration tests for scripts/workflow.py in disposable Git repositories."""

import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
import unittest

from .support import GitCase, WORKFLOW, workflow


class WorkflowCase(GitCase):
    def start_args(self, task_id="t1", owner="agent-a", scope="src/a.py", base="main",
                   shared_paths=(), command="start"):
        args = [command, "--id", task_id, "--owner", owner, "--title", "Fixture task",
                "--base", base, "--scope", scope]
        for path in shared_paths:
            args.extend(("--shared-path", path))
        return args

    def start(self, **kwargs):
        result = self.cli(*self.start_args(**kwargs))
        record = json.loads(result.stdout)
        self.assertEqual(Path(record["path"]), self.root / record["worktree"])
        return self.root / record["worktree"]

    def doc(self, root, task_id="t1"):
        return Path(root) / "docs/agile/tasks" / (task_id + ".md")

    def task(self, root, task_id="t1", **changes):
        path = self.doc(root, task_id)
        metadata, body = workflow.parse_task(path.read_text(encoding="utf-8"))
        metadata.update(changes)
        path.write_text(workflow.task_text(metadata, body), encoding="utf-8")
        return path

    def set_body(self, root, body, task_id="t1"):
        path = self.doc(root, task_id)
        metadata, _ = workflow.parse_task(path.read_text(encoding="utf-8"))
        path.write_text(workflow.task_text(metadata, body), encoding="utf-8")

    def ready(self, root, task_id="t1"):
        self.task(root, task_id, status="review", validation="fixture-check: PASS (simulated acceptance in test)",
                  architecture="unchanged: fixture changes no contract")
        self.set_body(root, "\n# Fixture acceptance\n\n- [x] Verified fixture result.\n", task_id)

    def registry(self):
        return json.loads((self.root / ".git/agent-workflow/registry.json").read_text(encoding="utf-8"))

    def claim_state(self):
        registry = self.root / ".git/agent-workflow/registry.json"
        return (registry.read_bytes() if registry.exists() else None,
                self.git("for-each-ref", "--format=%(refname) %(objectname)", "refs/heads"),
                self.git("worktree", "list", "--porcelain"),
                self.git("status", "--porcelain", "--untracked-files=all"))

    def remote(self):
        """Bare remote plus a separate clone that merges PRs/MRs the way a web UI does."""
        origin, web = self.base / "origin.git", self.base / "web"
        self.git("init", "-q", "--bare", "-b", "main", str(origin), cwd=self.base)
        self.git("remote", "add", "origin", str(origin))
        self.git("push", "-q", "-u", "origin", "main")
        self.git("clone", "-q", str(origin), str(web), cwd=self.base)
        self.git("config", "user.name", "Web Merge", cwd=web)
        self.git("config", "user.email", "web@example.invalid", cwd=web)
        return web

    def finish(self, root, task_id="t1", owner="agent-a", path="src/a.py", content="A = 2\n"):
        self.write(root, path, content)
        self.ready(root, task_id)
        self.cli("prepare-close", "--id", task_id, "--owner", owner, cwd=root)
        self.commit(root, "finish " + task_id)

    def web_merge(self, web, branch, squash=False, source="origin"):
        self.git("pull", "-q", "--ff-only", "origin", "main", cwd=web)
        self.git("fetch", "-q", source, branch, cwd=web)
        if squash:
            self.git("merge", "-q", "--squash", "FETCH_HEAD", cwd=web)
            self.git("commit", "-q", "-m", "Squashed PR", cwd=web)
        else:
            self.git("merge", "-q", "--no-ff", "-m", "Merge branch '" + branch + "' into 'main'", "FETCH_HEAD",
                     cwd=web)
        self.git("push", "-q", "origin", "main", cwd=web)

    def sync(self, *args, cwd=None):
        return json.loads(self.cli("sync", *args, cwd=cwd).stdout)


class CoreTest(WorkflowCase):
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
            subprocess.Popen([sys.executable, "-B", str(WORKFLOW), "--repo", str(self.root),
                              *self.start_args(owner=owner)], env=self.env,
                             text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            for owner in ("agent-a", "agent-b")
        ]
        results = [process.communicate(timeout=30) for process in processes]
        self.assertEqual(sum(process.returncode == 0 for process in processes), 1, results)
        self.assertEqual(len(self.registry()["tasks"]), 1)
        self.assertEqual(len(self.git("branch", "--list", "feature/t1").splitlines()), 1)

    def test_busy_registry_does_not_overwrite_state(self):
        root = self.start()
        registry = self.root / ".git/agent-workflow/registry.json"
        before = registry.read_bytes()
        env = dict(self.env, AGILE_LOCK_TIMEOUT="0.3")
        with workflow.locked(self.root / ".git/agent-workflow/registry.lock"):
            result = self.cli("handoff", "--id", "t1", "--from-owner", "agent-a", "--to-owner", "agent-b",
                              cwd=root, ok=False, env=env)
        self.assertIn("Another agent", result.stderr)
        self.assertEqual(registry.read_bytes(), before)

    def test_lock_waits_for_short_contention(self):
        root = self.start()
        lock = self.root / ".git/agent-workflow/registry.lock"
        held = threading.Event()

        def hold():
            with workflow.locked(lock):
                held.set()
                time.sleep(0.6)

        thread = threading.Thread(target=hold)
        thread.start()
        held.wait(5)
        self.cli("handoff", "--id", "t1", "--from-owner", "agent-a", "--to-owner", "agent-b", cwd=root)
        thread.join()
        self.assertEqual(self.registry()["tasks"]["t1"]["owner"], "agent-b")

    def test_handoff_invalidates_old_owner_and_updates_document(self):
        root = self.start()
        self.cli("handoff", "--id", "t1", "--from-owner", "wrong", "--to-owner", "agent-b", cwd=root, ok=False)
        self.cli("handoff", "--id", "t1", "--from-owner", "agent-a", "--to-owner", "agent-b", cwd=root)
        self.cli("check", "--id", "t1", "--owner", "agent-a", cwd=root, ok=False)
        self.cli("check", "--id", "t1", "--owner", "agent-b", cwd=root)
        metadata, _ = workflow.parse_task(self.doc(root).read_text())
        self.assertEqual(metadata["owner"], "agent-b")
        events = [event["event"] for event in self.registry()["tasks"]["t1"]["events"]]
        self.assertEqual(events, ["start", "handoff"])
        self.assertIn("created_at", self.registry()["tasks"]["t1"])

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
        content = self.doc(root).read_text()
        self.assertIn("Preserve this acceptance criterion.", content)
        actual, _ = workflow.parse_task(content)
        self.assertEqual(actual["owner"], "agent-a")
        self.assertEqual(actual["title"], "Existing backlog")
        self.write(root, "src/a.py", "A = 2\n")
        self.ready(root)
        self.cli("prepare-close", "--id", "t1", "--owner", "agent-a", cwd=root)
        self.commit(root, "complete versioned backlog task")
        self.git("merge", "-q", "--ff-only", "feature/t1")
        self.cli("close", "--id", "t1", "--owner", "agent-a", cwd=root)
        self.assertFalse((self.root / "docs/agile/tasks/t1.md").exists())

    def test_start_rejects_base_without_workflow_before_creating_worktree(self):
        self.git("checkout", "-q", "-b", "old-base")
        self.git("rm", "-q", self.policy_path)
        self.commit(self.root, "old branch without workflow")
        self.git("checkout", "-q", "main")
        self.cli(*self.start_args(base="old-base"), ok=False)
        self.assertFalse((self.root / ".local/worktrees/t1").exists())

    def test_document_policy_rejects_duplicate_writer_or_branch(self):
        root = self.start()
        original, body = workflow.parse_task(self.doc(root).read_text())
        for changes in ({"branch": "feature/t2"}, {"owner": "agent-b"}):
            metadata = dict(original, id="t2", **changes)
            self.write(root, "docs/agile/tasks/t2.md", workflow.task_text(metadata, body))
            self.cli("check", cwd=root, ok=False)

    def test_target_resurrecting_task_document_prevents_close(self):
        root = self.start()
        self.write(root, "src/a.py", "A = 2\n")
        self.ready(root)
        content = self.doc(root).read_text()
        self.cli("prepare-close", "--id", "t1", "--owner", "agent-a", cwd=root)
        self.commit(root, "prepare close")
        self.git("merge", "-q", "--ff-only", "feature/t1")
        self.write(self.root, "docs/agile/tasks/t1.md", content)
        self.commit(self.root, "task document resurrected during integration")
        self.cli("close", "--id", "t1", "--owner", "agent-a", cwd=root, ok=False)
        self.assertEqual(self.registry()["tasks"]["t1"]["status"], "closing")

    def test_adopt_existing_branch_preserves_dirty_files(self):
        self.git("checkout", "-q", "-b", "legacy/work")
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
        self.assertTrue(self.doc(root).is_file())

    def test_full_lifecycle_requires_committed_cleanup_and_integration(self):
        root = self.start(base="HEAD")
        self.assertEqual(self.registry()["tasks"]["t1"]["target"], "refs/heads/main")
        self.write(root, "src/a.py", "A = 2\n")
        self.ready(root)
        self.cli("prepare-close", "--id", "t1", "--owner", "agent-a", cwd=root)
        self.assertFalse(self.doc(root).exists())
        self.assertEqual(self.registry()["tasks"]["t1"]["status"], "closing")
        self.cli("close", "--id", "t1", "--owner", "agent-a", cwd=root, ok=False)
        self.commit(root, "finished task without its temporary document")
        self.cli("close", "--id", "t1", "--owner", "agent-a", cwd=root, ok=False)
        self.git("merge", "-q", "--ff-only", "feature/t1")
        closed = json.loads(self.cli("close", "--id", "t1", "--owner", "agent-a", cwd=root).stdout)
        self.assertEqual(closed["integration"], "ancestry")
        self.assertEqual(self.registry()["tasks"]["t1"]["status"], "done")
        self.assertTrue(root.is_dir())  # No automatic destructive cleanup.
        self.assertFalse((self.root / "docs/agile/tasks/t1.md").exists())
        self.cli(*self.start_args(), ok=False)  # Closed IDs cannot be reused.

    def test_dependency_waits_for_close_and_base_containing_commit(self):
        root = self.start()
        args = self.start_args(task_id="t2", owner="agent-b", scope="src/b.py")
        self.cli(*args, "--depends-on", "t1", ok=False)
        self.write(root, "src/a.py", "A = 2\n")
        self.ready(root)
        self.cli("prepare-close", "--id", "t1", "--owner", "agent-a", cwd=root)
        self.commit(root, "completed dependency")
        self.git("merge", "-q", "--ff-only", "feature/t1")
        self.cli("close", "--id", "t1", "--owner", "agent-a", cwd=root)
        self.cli(*args, "--depends-on", "t1")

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
        self.cli(*self.start_args(task_id="bad.lock"), ok=False)  # Not a valid Git branch name.
        self.assertFalse((self.root / ".local").exists())
        self.assertFalse((self.root / "docs/agile/tasks").exists())
        self.assertFalse((self.root / ".git/agent-workflow/registry.json").exists())

    def test_version_flag(self):
        self.assertIn(workflow.__version__, self.cli("--version").stdout)

    def test_adopt_rejects_a_base_newer_than_the_fork_point(self):
        self.git("checkout", "-q", "-b", "legacy/work")
        self.write(self.root, "src/b.py", "B = 7\n")
        self.commit(self.root, "earlier out-of-scope work")
        args = ["adopt", "--id", "t1", "--owner", "agent-a", "--title", "Legacy", "--target", "main",
                "--scope", "src/a.py"]
        self.assertIn("merge-base", self.cli(*args, "--base", "HEAD", ok=False).stderr)
        self.cli(*args, "--base", "main")
        self.cli("check", "--id", "t1", "--owner", "agent-a", ok=False)  # The earlier commit is now visible.

    def test_unicode_line_separators_in_fields_keep_the_record_readable(self):
        result = self.cli("start", "--id", "t1", "--owner", "agent-a", "--title", "Fix login\u0085now",
                          "--base", "main", "--scope", "src/a.py")
        root = Path(json.loads(result.stdout)["path"])
        self.cli("check", "--id", "t1", "--owner", "agent-a", cwd=root)
        self.cli("handoff", "--id", "t1", "--from-owner", "agent-a", "--to-owner", "agent-b", cwd=root)


class LifecycleExtensionsTest(WorkflowCase):
    def test_merging_target_into_task_keeps_scope_and_sync_closes(self):
        web = self.remote()
        root = self.start(base="origin/main")
        self.write(root, "src/a.py", "A = 2\n")
        self.commit(root, "task change")
        self.git("pull", "-q", "--ff-only", "origin", "main", cwd=web)
        self.write(web, "src/b.py", "B = 3\n")
        self.commit(web, "another team")
        self.git("push", "-q", "origin", "main", cwd=web)
        self.git("fetch", "-q", "origin", cwd=root)
        self.git("merge", "-q", "--no-edit", "origin/main", cwd=root)
        self.cli("check", "--id", "t1", "--owner", "agent-a", cwd=root)
        self.ready(root)
        self.cli("prepare-close", "--id", "t1", "--owner", "agent-a", cwd=root)
        self.commit(root, "finish t1")
        self.git("push", "-q", "-u", "origin", "feature/t1", cwd=root)
        self.web_merge(web, "feature/t1")
        report = self.sync("--prune")
        self.assertEqual([item["id"] for item in report["closed"]], ["t1"], report)
        self.assertEqual(self.registry()["tasks"]["t1"]["status"], "done")

    def test_rebased_task_keeps_scope(self):
        root = self.start()
        self.write(root, "src/a.py", "A = 2\n")
        self.commit(root, "task change")
        self.write(self.root, "src/b.py", "B = 5\n")
        self.commit(self.root, "main moves on")
        self.git("rebase", "-q", "main", cwd=root)
        self.cli("check", "--id", "t1", "--owner", "agent-a", cwd=root)

    def test_rebased_or_merged_task_closes_after_a_fast_forward(self):
        for number, update in enumerate((["rebase", "-q", "main"], ["merge", "-q", "--no-edit", "main"])):
            task_id, path = "t" + str(number), "src/task" + str(number) + ".py"
            root = self.start(task_id=task_id, owner="agent-" + str(number), scope=path)
            self.write(root, path, "X = 1\n")
            self.commit(root, "task change")
            self.write(self.root, "src/b.py", "B = " + str(10 + number) + "\n")
            self.commit(self.root, "main moves on")
            self.git(*update, cwd=root)
            self.ready(root, task_id)
            self.cli("prepare-close", "--id", task_id, "--owner", "agent-" + str(number), cwd=root)
            self.commit(root, "finish")
            self.git("merge", "-q", "--ff-only", "feature/" + task_id)
            closed = json.loads(self.cli("close", "--id", task_id, "--owner", "agent-" + str(number),
                                         cwd=root).stdout)
            self.assertEqual(closed["status"], "done", update)

    def test_cancel_prune_keeps_a_detached_worktree(self):
        root = self.start()
        self.commit(root, "record")
        self.git("checkout", "-q", "--detach", cwd=root)
        self.write(root, "src/a.py", "A = 3\n")
        self.commit(root, "work on a detached HEAD")
        detached = self.git("rev-parse", "HEAD", cwd=root)
        report = json.loads(self.cli("cancel", "--id", "t1", "--owner", "agent-a", "--reason", "Dropped",
                                     "--prune").stdout)
        self.assertTrue(root.is_dir())
        self.assertTrue(any("not on branch" in warning for warning in report["warnings"]), report)
        self.assertTrue(self.git("branch", "--list", "feature/t1"))
        self.git("cat-file", "-e", detached)

    def test_untracked_work_survives_a_status_config_that_hides_it(self):
        self.git("config", "status.showUntrackedFiles", "no")
        root = self.start(scope="src")
        self.write(root, "src/a.py", "A = 2\n")
        self.ready(root)
        self.cli("prepare-close", "--id", "t1", "--owner", "agent-a", cwd=root)
        self.write(root, "src/helper.py", "uncommitted work\n")
        self.git("commit", "-qam", "finish tracked changes only", cwd=root)
        self.git("merge", "-q", "--ff-only", "feature/t1")
        report = self.sync("--prune", "--no-fetch")
        self.assertEqual(report["closed"], [], report)
        self.assertTrue((root / "src/helper.py").is_file())
        self.assertEqual(self.registry()["tasks"]["t1"]["status"], "closing")
        report = json.loads(self.cli("cancel", "--id", "t1", "--owner", "agent-a", "--reason", "Stop",
                                     "--prune").stdout)
        self.assertTrue((root / "src/helper.py").is_file(), report)

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root ignores file permissions")
    def test_prepare_close_survives_an_unwritable_evidence_folder(self):
        runs = self.root / ".local/agent-runs"
        runs.mkdir(parents=True)
        root = self.start()
        self.write(root, "src/a.py", "A = 2\n")
        self.ready(root)
        runs.chmod(0o500)
        self.addCleanup(runs.chmod, 0o700)
        output = json.loads(self.cli("prepare-close", "--id", "t1", "--owner", "agent-a", cwd=root).stdout)
        self.assertIn("Verified fixture result", output["pr_description_text"])
        self.assertEqual(self.registry()["tasks"]["t1"]["status"], "closing")

    def test_cancel_releases_scope_and_owner_but_keeps_work(self):
        root = self.start(scope="src")
        self.write(root, "src/a.py", "A = 9\n")
        self.cli("cancel", "--id", "t1", "--owner", "agent-b", "--reason", "x", ok=False)
        self.cli("cancel", "--id", "t1", "--owner", "agent-a", "--reason", "  ", ok=False)
        result = json.loads(self.cli("cancel", "--id", "t1", "--owner", "agent-a", "--reason", "Superseded").stdout)
        self.assertEqual(result["task"]["status"], "cancelled")
        self.assertEqual((root / "src/a.py").read_text(), "A = 9\n")
        self.start(task_id="t2", owner="agent-a", scope="src/a.py")
        self.cli("cancel", "--id", "t1", "--owner", "agent-a", "--reason", "again", ok=False)
        self.cli(*self.start_args(task_id="T1", owner="agent-c", scope="other"), ok=False)

    def test_cancel_prune_never_deletes_unmerged_work(self):
        root = self.start()
        report = json.loads(self.cli("cancel", "--id", "t1", "--owner", "agent-a", "--reason", "Not needed",
                                     "--prune").stdout)
        self.assertTrue(root.is_dir())  # The untracked task record keeps the worktree.
        self.assertTrue(report["warnings"])
        second = self.start(task_id="t2", owner="agent-b", scope="src/b.py")
        self.commit(second, "record only")
        report = json.loads(self.cli("cancel", "--id", "t2", "--owner", "agent-b", "--reason", "Dropped",
                                     "--prune").stdout)
        self.assertFalse(second.exists())
        self.assertIsNone(report["pruned"][0]["branch"])  # An unmerged commit keeps its branch.
        self.assertTrue(self.git("branch", "--list", "feature/t2"))

    def test_closing_task_frees_owner_but_keeps_scope(self):
        root = self.start()
        self.finish(root)
        result = self.cli(*self.start_args(task_id="t2", owner="agent-a", scope="src/a.py"), ok=False)
        self.assertIn("Scope held by task t1", result.stderr)
        self.start(task_id="t3", owner="agent-a", scope="src/b.py")

    def test_close_merged_as_after_squash_merge(self):
        web = self.remote()
        root = self.start(base="origin/main")
        self.finish(root)
        self.git("push", "-q", "-u", "origin", "feature/t1", cwd=root)
        self.web_merge(web, "feature/t1", squash=True)
        self.git("fetch", "-q", "origin", cwd=root)
        report = self.sync()
        self.assertIn("squash", report["pending"][0]["reason"])
        baseline = self.git("rev-parse", "origin/main~1")
        self.cli("close", "--id", "t1", "--owner", "agent-a", "--manual", cwd=root, ok=False)
        mismatch = self.cli("close", "--id", "t1", "--owner", "agent-a", "--merged-as", baseline, cwd=root, ok=False)
        self.assertIn("--manual", mismatch.stderr)
        closed = json.loads(self.cli("close", "--id", "t1", "--owner", "agent-a", "--merged-as", "origin/main",
                                     cwd=root).stdout)
        self.assertEqual(closed["integration"], "content")
        self.assertEqual(closed["integrated_at"], self.git("rev-parse", "origin/main"))

    def test_close_manual_integration_is_recorded(self):
        web = self.remote()
        root = self.start(base="origin/main")
        self.finish(root)
        self.git("push", "-q", "-u", "origin", "feature/t1", cwd=root)
        self.git("pull", "-q", "--ff-only", "origin", "main", cwd=web)
        self.write(web, "src/a.py", "A = 2  # resolved by hand\n")
        self.commit(web, "Hand-applied PR")
        self.git("push", "-q", "origin", "main", cwd=web)
        self.git("fetch", "-q", "origin", cwd=root)
        closed = json.loads(self.cli("close", "--id", "t1", "--owner", "agent-a", "--merged-as", "origin/main",
                                     "--manual", cwd=root).stdout)
        self.assertEqual(closed["integration"], "manual")

    def test_sync_detects_squash_when_enabled(self):
        self.set_policy(integration={"detect_squash": True})
        web = self.remote()
        root = self.start(base="origin/main")
        self.finish(root)
        self.git("push", "-q", "-u", "origin", "feature/t1", cwd=root)
        self.web_merge(web, "feature/t1", squash=True)
        report = self.sync("--prune")
        self.assertEqual(report["closed"][0]["integration"], "content", report)
        self.assertEqual(self.registry()["tasks"]["t1"]["integration"], "content")
        self.assertFalse(root.exists())

    def test_remote_branch_claim_blocks_start(self):
        web = self.remote()
        self.git("checkout", "-q", "-b", "feature/t1", cwd=web)
        self.write(web, "src/a.py", "A = 7\n")
        self.commit(web, "claimed in another clone")
        self.git("push", "-q", "origin", "feature/t1", cwd=web)
        self.git("fetch", "-q", "origin")
        result = self.cli(*self.start_args(base="origin/main"), ok=False)
        self.assertIn("remote origin", result.stderr)
        self.assertFalse((self.root / ".local/worktrees/t1").exists())

    def test_fork_workflow_fetches_the_target_remote(self):
        upstream, fork = self.base / "upstream.git", self.base / "fork.git"
        for bare in (upstream, fork):
            self.git("init", "-q", "--bare", "-b", "main", str(bare), cwd=self.base)
        self.git("remote", "add", "upstream", str(upstream))
        self.git("push", "-q", "upstream", "main")
        self.git("remote", "add", "origin", str(fork))
        self.git("push", "-q", "-u", "origin", "main")
        self.git("fetch", "-q", "upstream")
        root = self.start(base="upstream/main")
        self.finish(root)
        self.git("push", "-q", "-u", "origin", "feature/t1", cwd=root)
        maintainer = self.base / "maintainer"
        self.git("clone", "-q", str(upstream), str(maintainer), cwd=self.base)
        self.git("config", "user.name", "Maintainer", cwd=maintainer)
        self.git("config", "user.email", "maintainer@example.invalid", cwd=maintainer)
        self.git("fetch", "-q", str(fork), "feature/t1", cwd=maintainer)
        self.git("merge", "-q", "--no-ff", "-m", "Merge pull request", "FETCH_HEAD", cwd=maintainer)
        self.git("push", "-q", "origin", "main", cwd=maintainer)
        report = self.sync()
        self.assertEqual([item["id"] for item in report["closed"]], ["t1"], report)

    def test_branch_kinds_come_from_the_policy(self):
        self.set_policy(branches={"kinds": ["feature", "hotfix"], "default_kind": "feature"})
        self.cli(*self.start_args(), "--kind", "fix", ok=False)
        root = self.start()
        self.assertEqual(self.git("branch", "--show-current", cwd=root), "feature/t1")
        self.cli(*self.start_args(task_id="t2", owner="agent-b", scope="src/b.py"), "--kind", "hotfix")
        self.assertTrue(self.git("branch", "--list", "hotfix/t2"))

    def test_uppercase_ids_are_unique_case_insensitively(self):
        root = self.start(task_id="PCD-1")
        self.assertEqual(self.git("branch", "--show-current", cwd=root), "feature/PCD-1")
        result = self.cli(*self.start_args(task_id="pcd-1", owner="agent-b", scope="src/b.py"), ok=False)
        self.assertIn("already exists", result.stderr)

    def test_status_hides_terminal_tasks_and_survives_a_broken_record(self):
        first = self.start()
        self.finish(first)
        self.git("merge", "-q", "--ff-only", "feature/t1")
        self.cli("close", "--id", "t1", "--owner", "agent-a", cwd=first)
        second = self.start(task_id="t2", owner="agent-b", scope="src/b.py")
        self.doc(second, "t2").write_text("broken record\n")
        data = json.loads(self.cli("status").stdout)
        self.assertNotIn("t1", data["tasks"])
        self.assertEqual(data["hidden_terminal"], 1)
        self.assertIn("problem", data["tasks"]["t2"])
        full = json.loads(self.cli("status", "--all").stdout)
        self.assertIn("events", full["tasks"]["t1"])
        text = self.cli("status", "--format", "text").stdout
        self.assertIn("t2", text)
        self.assertIn("--all", text)

    def test_crlf_task_record_is_accepted_in_the_index(self):
        root = self.start()
        path = self.doc(root)
        path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
        self.git("add", "docs/agile/tasks/t1.md", cwd=root)
        self.cli("check", "--staged", cwd=root)
        self.cli("check", "--id", "t1", "--owner", "agent-a", cwd=root)

    def test_nested_unchecked_criteria_block_but_fenced_examples_do_not(self):
        root = self.start()
        self.write(root, "src/a.py", "A = 2\n")
        self.ready(root)
        self.set_body(root, "\n- [x] Done.\n  - [ ] Nested follow-up.\n")
        self.cli("prepare-close", "--id", "t1", "--owner", "agent-a", cwd=root, ok=False)
        self.set_body(root, "\n- [x] Done.\n1. [ ] Numbered follow-up.\n")
        self.cli("prepare-close", "--id", "t1", "--owner", "agent-a", cwd=root, ok=False)
        self.set_body(root, "\n- [x] Done.\n\n```markdown\n- [ ] example inside a fence\n```\n")
        self.cli("prepare-close", "--id", "t1", "--owner", "agent-a", cwd=root)

    def test_template_placeholders_block_prepare_close(self):
        root = self.start()
        self.write(root, "src/a.py", "A = 2\n")
        path = self.task(root, status="review", validation="unit: PASS", architecture="unchanged: no contract")
        text = path.read_text().replace("- [ ] TODO(agile): add verifiable criteria.", "- [x] Criterion met.")
        path.write_text(text)
        result = self.cli("prepare-close", "--id", "t1", "--owner", "agent-a", cwd=root, ok=False)
        self.assertIn("TODO(agile)", result.stderr)
        path.write_text(text.replace("TODO(agile): expected outcome", "Outcome: A becomes 2"))
        self.cli("prepare-close", "--id", "t1", "--owner", "agent-a", cwd=root)

    def test_prepare_close_writes_pr_description_as_local_evidence(self):
        root = self.start()
        self.write(root, "src/a.py", "A = 2\n")
        self.ready(root)
        output = json.loads(self.cli("prepare-close", "--id", "t1", "--owner", "agent-a", cwd=root).stdout)
        description = Path(output["pr_description"])
        self.assertEqual(description, self.root / ".local/agent-runs/t1/pr-description.md")
        text = description.read_text()
        for expected in ("# Fixture task", "Verified fixture result", "fixture-check: PASS",
                         "unchanged: fixture changes no contract", "Task `t1`"):
            self.assertIn(expected, text)
        self.cli("check")

    def test_custom_task_template_comes_from_the_base(self):
        self.write(self.root, "docs/agile/architecture/task-template.md", "\n# {title}\n\n- [ ] {id}: custom\n")
        self.set_policy(task_template="docs/agile/architecture/task-template.md")
        root = self.start()
        self.assertIn("t1: custom", self.doc(root).read_text())

    def test_review_worktree_open_and_close(self):
        output = json.loads(self.cli("review-open", "--id", "mr-1", "--ref", "main", "--owner", "qa").stdout)
        path = Path(output["path"])
        self.assertTrue(path.is_dir())
        self.assertEqual(self.git("rev-parse", "--abbrev-ref", "HEAD", cwd=path), "HEAD")
        self.assertIn("mr-1", json.loads(self.cli("status").stdout)["reviews"])
        self.cli("review-open", "--id", "MR-1", "--ref", "main", ok=False)
        self.write(path, "src/a.py", "changed\n")
        self.cli("review-close", "--id", "mr-1", ok=False)
        self.git("checkout", "--", "src/a.py", cwd=path)
        notes = self.write(path, "docs/agile/changes/review-notes.md", "Ignored local evidence\n")
        self.assertIn("docs/agile/changes", self.cli("review-close", "--id", "mr-1", ok=False).stderr)
        notes.unlink()
        self.cli("review-close", "--id", "mr-1")
        self.assertFalse(path.exists())
        self.cli("review-close", "--id", "mr-1", ok=False)


class SyncTest(WorkflowCase):
    def test_sync_closes_task_merged_on_web_and_prunes_without_force(self):
        web = self.remote()
        root = self.start(base="origin/main")
        self.finish(root)
        self.git("push", "-q", "-u", "origin", "feature/t1", cwd=root)
        report = self.sync()
        self.assertEqual([p["id"] for p in report["pending"]], ["t1"])
        self.assertIn("waiting for", report["pending"][0]["reason"])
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
        self.assertIn("not pushed", self.sync()["pending"][0]["reason"])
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
        (self.root / self.policy_path).unlink()  # The main checkout may predate the workflow.
        report = self.sync("--dry-run")
        self.assertTrue(report["closed"][0]["dry_run"])
        self.assertEqual(self.registry()["tasks"]["t1"]["status"], "closing")

    def test_prune_keeps_local_evidence_and_honours_custom_disposable(self):
        self.write(self.root, ".gitignore", ".local/\ndocs/agile/changes/\n*.secret\ntmp-build/\n")
        self.set_policy(prune={"disposable": ["tmp-build"]})
        web = self.remote()
        first = self.start(base="origin/main")
        self.finish(first)
        self.write(first, "keys.secret", "local only")
        self.git("push", "-q", "-u", "origin", "feature/t1", cwd=first)
        self.web_merge(web, "feature/t1")
        second = self.start(task_id="t2", owner="agent-b", scope="src/b.py", base="origin/main")
        self.finish(second, task_id="t2", owner="agent-b", path="src/b.py", content="B = 2\n")
        self.write(second, "tmp-build/out.txt", "rebuildable")
        self.git("push", "-q", "-u", "origin", "feature/t2", cwd=second)
        self.web_merge(web, "feature/t2")
        report = self.sync("--prune")
        self.assertEqual(sorted(item["id"] for item in report["closed"]), ["t1", "t2"], report)
        self.assertTrue(first.is_dir())
        self.assertTrue(any("keys.secret" in warning for warning in report["warnings"]), report)
        self.assertFalse(second.exists())


class MarkdownPolicyTest(WorkflowCase):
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
        path.write_text(path.read_text().replace('status: "done"', 'status: "review"'))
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
        self.cli("check", "--ref", "HEAD", ok=False)  # The commit still contains it.

    def test_urls_are_not_personal_paths(self):
        links = self.write(self.root, "docs/agile/architecture/links.md",
                           "# Links\n- https://example.com/Users\n- http://localhost:8080/api\n- s3://bucket/key\n"
                           "- https://docs.example.com/home/start\n- https://example.com/Users/profile\n")
        self.cli("check")
        for bad in ("C:\\Users\\dev\\notes.txt", "D:/work/notes.txt", "see ~/notes.txt", "/Users/dev/notes",
                    "file:///home/dev/notes", "/mnt/c/work/notes"):
            links.write_text("# Links\n" + bad + "\n")
            self.cli("check", ok=False)

    def test_globs_modes_and_forbidden_patterns(self):
        markdown = {"required": ["AGENTS.md"], "allowed": ["AGENTS.md", "docs/guides/**", "**/README.md"],
                    "legacy": ["README.md"], "forbidden_patterns": ["internal\\.example\\.com"]}
        self.set_policy(markdown=markdown)
        self.write(self.root, "docs/guides/setup/intro.md", "# Intro\nSee https://example.com/docs\n")
        self.write(self.root, "packages/x/README.md", "# Package\n")
        self.cli("check")
        self.write(self.root, "docs/notes.md", "# Notes\n")
        self.assertIn("docs/notes.md", self.cli("check", ok=False).stderr)
        (self.root / "docs/notes.md").unlink()
        self.write(self.root, "docs/guides/leak.md", "# Leak\nhttps://internal.example.com/x\n")
        self.assertIn("forbidden", self.cli("check", ok=False).stderr)
        (self.root / "docs/guides/leak.md").unlink()
        self.write(self.root, "docs/notes.md", "# Notes\n")
        self.set_policy(commit=False, markdown=dict(markdown, mode="warn"))
        self.assertIn("Warning", self.cli("check").stderr)
        self.set_policy(commit=False, markdown=dict(markdown, mode="off"))
        self.assertEqual(self.cli("check").stderr, "")

    def test_vendored_skill_markdown_is_package_content(self):
        self.write(self.root, ".agents/skills/agile-software-delivery/references/extra.md",
                   "Install into ~/.claude/skills\n")
        self.cli("check")

    def test_policy_validation_reports_clear_errors(self):
        for change in ({"markdown": {"mode": "strict"}}, {"markdown": {"allow": []}},
                       {"branches": {"kinds": ["Feature"]}}, {"version": 3}, {"task_directory": "/abs"},
                       {"integration": {"detect_squash": "yes"}}):
            self.set_policy(commit=False, **change)
            self.assertIn("Policy", self.cli("check", ok=False).stderr, change)

    def test_messages_follow_env_or_policy_language(self):
        env = dict(self.env, AGILE_LANG="vi")
        self.assertIn("Lỗi:", self.cli(*self.start_args(task_id="../x"), ok=False, env=env).stderr)
        self.set_policy(commit=False, language="vi")
        self.write(self.root, "docs/x.md", "# x\n")
        env = dict(self.env)
        env.pop("AGILE_LANG")
        self.assertIn("ngoài chính sách", self.cli("check", ok=False, env=env).stderr)


class LegacyLayoutTest(WorkflowCase):
    """Repositories bootstrapped by 0.x keep `.codex/` and a version 1 policy."""

    policy_path = ".codex/workflow-policy.json"
    policy = {
        "version": 1,
        "permanent_markdown": ["AGENTS.md", ".codex/skills/agile-software-delivery/SKILL.md"],
        "architecture_directory": "docs/agile/architecture",
        "task_directory": "docs/agile/tasks",
        "legacy_markdown": ["README.md"],
    }

    def extra_fixture(self):
        self.write(self.root, ".codex/skills/agile-software-delivery/SKILL.md", "---\nname: x\n---\n")

    def test_lifecycle_with_version_one_policy(self):
        root = self.start()
        self.finish(root)
        self.git("merge", "-q", "--ff-only", "feature/t1")
        self.cli("close", "--id", "t1", "--owner", "agent-a", cwd=root)
        self.assertEqual(self.registry()["tasks"]["t1"]["status"], "done")

    def test_version_one_lists_are_exact_paths(self):
        self.write(self.root, "docs/x.md", "# x\n")
        self.cli("check", ok=False)
        (self.root / "docs/x.md").unlink()
        (self.root / ".codex/skills/agile-software-delivery/SKILL.md").unlink()
        self.assertIn("required", self.cli("check", ok=False).stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
