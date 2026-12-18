"""Cross-task coordination and recovery in throwaway repositories."""

import json
import shutil
import subprocess
import sys

from .support import workflow
from .test_workflow import WorkflowCase


class SharingTest(WorkflowCase):
    def test_exact_overlap_requires_both_declarations(self):
        self.write(self.root, "src/c.py", "C = 1\n")
        self.commit(self.root, "third fixture file")
        cases = [("src/a.py", False, False), ("src/b.py", True, False), ("src/c.py", False, True)]
        for index, (path, held_consent, new_consent) in enumerate(cases):
            with self.subTest(held_consent=held_consent, new_consent=new_consent):
                task_id = f"holder-{index}"
                self.start(task_id=task_id, owner=f"agent-{index}", scope=path,
                           shared_paths=(path,) if held_consent else ())
                before = self.claim_state()
                result = self.cli(*self.start_args(task_id="candidate", owner="agent-new", scope=path,
                                                   shared_paths=(path,) if new_consent else ()), ok=False)
                self.assertIn(f"task {task_id}: {path} ↔ {path}", result.stderr)
                self.assertEqual(self.claim_state(), before)
                self.assertFalse((self.root / ".local/worktrees/candidate").exists())

    def test_shared_file_admission_checks_every_pair_and_holder(self):
        shared = ("src/a.py",)
        first = self.start(shared_paths=shared)
        result = self.cli(*self.start_args(task_id="t2", owner="agent-b", shared_paths=shared),
                          "--scope", "src/b.py")
        second = self.root / json.loads(result.stdout)["worktree"]
        self.assertNotEqual(first, second)
        for root, task_id, owner, value in ((first, "t1", "agent-a", 2), (second, "t2", "agent-b", 3)):
            self.write(root, "src/a.py", f"A = {value}\n")
            self.cli("check", "--id", task_id, "--owner", owner, cwd=root)

        before = self.claim_state()
        result = self.cli(*self.start_args(task_id="t3", owner="agent-c", shared_paths=shared),
                          "--scope", "src/b.py", "--shared-path", "src/b.py", ok=False)
        self.assertIn("task t2: src/b.py ↔ src/b.py", result.stderr)
        self.assertEqual(self.claim_state(), before)
        self.start(task_id="t3", owner="agent-c", shared_paths=shared)

        self.write(first, "src/b.py", "B = 2\n")
        outside = self.cli("check", "--id", "t1", "--owner", "agent-a", cwd=first, ok=False)
        self.assertIn("Changes outside the task scope: src/b.py", outside.stderr)

    def test_shared_paths_are_normalized_and_resolved_literally_in_base(self):
        literal = ":(literal)src/đ runtime.py"
        literal_file = self.write(self.root, literal, "A = 1\n")
        executable = self.root / "src/b.py"
        executable.chmod(0o755)
        self.commit(self.root, "track literal path and executable")
        self.assertTrue(self.git("ls-tree", "main", "--", "src/b.py").startswith("100755 "))
        literal_file.unlink()
        result = self.cli(*self.start_args(scope=literal, shared_paths=("src//b.py", "./" + literal, literal)),
                          "--scope", "src/b.py")
        record = json.loads(result.stdout)
        expected = [literal, "src/b.py"]
        self.assertEqual(record["shared_paths"], expected)
        self.assertEqual(self.registry()["tasks"]["t1"]["shared_paths"], expected)
        root = self.root / record["worktree"]
        metadata, _ = workflow.parse_task((root / "docs/agile/tasks/t1.md").read_text())
        self.assertEqual(metadata["shared_paths"], expected)
        self.write(root, literal, "A = 2\n")
        self.cli("check", "--id", "t1", "--owner", "agent-a", cwd=root)

    def test_invalid_shared_paths_leave_no_claim(self):
        link = self.root / "src/link.py"
        link.symlink_to("a.py")
        self.git("add", "--", "src/link.py")
        self.git("update-index", "--add", "--cacheinfo", "160000," + self.git("rev-parse", "HEAD") + ",src/module")
        self.git("commit", "-m", "track symlink and gitlink")
        link.unlink()
        self.write(self.root, "src/link.py", "regular only in working tree\n")
        self.write(self.root, "src/new.py", "untracked\n")
        cases = [("src/a.py", "src/b.py", "exact"), ("src", "src", "regular file"),
                 ("src/link.py", "src/link.py", "regular file"), ("src/module", "src/module", "regular file"),
                 ("src/new.py", "src/new.py", "regular file"), ("src/a.py", "src/*.py", "glob"),
                 ("src/a.py", "/src/a.py", "relative"), ("src/a.py", "src/../a.py", "relative"),
                 ("C:/src/a.py", "C:/src/a.py", "relative")]
        before = self.claim_state()
        for scope, path, error in cases:
            with self.subTest(path=path):
                result = self.cli(*self.start_args(scope=scope, shared_paths=(path,)), ok=False)
                self.assertIn(error, result.stderr)
                self.assertEqual(self.claim_state(), before)
        covered = self.cli(*self.start_args(shared_paths=("src/a.py",)), "--scope", "src", ok=False)
        self.assertIn("directory", covered.stderr)
        self.assertEqual(self.claim_state(), before)
        self.assertFalse((self.root / ".local").exists())
        self.assertFalse((self.root / "docs/agile/tasks").exists())

    def test_invalid_registry_shared_paths_do_not_grant_consent(self):
        self.cli(*self.start_args(shared_paths=("src/a.py",)), "--scope", "src/new.py")
        data = self.registry()
        registry = self.root / ".git/agent-workflow/registry.json"
        candidate = self.start_args(task_id="t2", owner="agent-b", shared_paths=("src/a.py",))
        for corrupt in (None, "src/a.py", ["src/a.py", 7], ["src/a.py", "src/a.py"],
                        ["src/a.py", "src/b.py"], ["src/a.py", "src/new.py"]):
            with self.subTest(shared_paths=corrupt):
                data["tasks"]["t1"]["shared_paths"] = corrupt
                registry.write_text(json.dumps(data))
                before = self.claim_state()
                result = self.cli(*candidate, ok=False)
                self.assertIn("task t1: src/a.py ↔ src/a.py", result.stderr)
                self.assertEqual(self.claim_state(), before)

    def test_legacy_record_and_metadata_edit_do_not_grant_sharing(self):
        root = self.start()
        record = self.registry()["tasks"]["t1"]
        self.assertNotIn("shared_paths", record)
        before = self.claim_state()
        self.cli("check", "--id", "t1", "--owner", "agent-a", cwd=root)
        self.cli("status")
        self.assertEqual(self.claim_state(), before)

        self.task(root, shared_paths=["src/a.py"])
        check = self.cli("check", "--id", "t1", "--owner", "agent-a", cwd=root, ok=False)
        self.assertIn("shared_paths", check.stderr)
        self.cli("handoff", "--id", "t1", "--from-owner", "agent-a", "--to-owner", "agent-b", cwd=root, ok=False)
        candidate = self.start_args(task_id="t2", owner="agent-b", shared_paths=("src/a.py",))
        self.cli(*candidate, ok=False)
        self.assertEqual(self.claim_state(), before)

        self.task(root, shared_paths="src/a.py")
        malformed = self.cli("check", cwd=root, ok=False)
        self.assertIn("shared_paths", malformed.stderr)

    def test_claim_matches_versioned_backlog_and_ready_declarations(self):
        shared = ("src/a.py",)
        body = "\n- [ ] Preserve this acceptance criterion.\n"
        cases = (("t1", "agent-a", "feature/t1", "backlog", "start"),
                 ("t2", "agent-b", "legacy/ready", "ready", "adopt"))
        for task_id, _, branch, status, _ in cases:
            metadata = {"id": task_id, "title": "Existing " + status, "owner": "", "branch": branch,
                        "target": "refs/heads/main", "status": status, "scope": list(shared),
                        "shared_paths": list(shared), "depends_on": [], "validation": "", "architecture": ""}
            self.write(self.root, f"docs/agile/tasks/{task_id}.md", workflow.task_text(metadata, body))
        self.commit(self.root, "version shared backlog and ready tasks")
        self.git("checkout", "-b", "legacy/ready")
        before = self.claim_state()
        for task_id, owner, _, _, command in cases:
            result = self.cli(*self.start_args(task_id=task_id, owner=owner, command=command), ok=False)
            self.assertIn("shared_paths", result.stderr)
            self.assertEqual(self.claim_state(), before)
        for task_id, owner, _, status, command in cases:
            result = self.cli(*self.start_args(task_id=task_id, owner=owner, command=command, shared_paths=shared))
            root = self.root / json.loads(result.stdout)["worktree"]
            metadata, actual_body = workflow.parse_task((root / f"docs/agile/tasks/{task_id}.md").read_text())
            self.assertEqual(actual_body, body)
            self.assertEqual(metadata["title"], "Existing " + status)
            self.assertEqual(metadata["status"], "in_progress")
            self.assertEqual(metadata["shared_paths"], list(shared))

    def test_adopt_sharing_keeps_owner_branch_worktree_and_dependency_guards(self):
        shared = ("src/a.py",)
        self.start(shared_paths=shared)
        self.git("checkout", "-b", "legacy/new-file")
        self.write(self.root, "src/new.py", "created after the task base\n")
        self.commit(self.root, "add file on task branch")
        before = self.claim_state()
        invalid = self.start_args(task_id="t2", owner="agent-b", scope="src/new.py",
                                  shared_paths=("src/new.py",), command="adopt")
        result = self.cli(*invalid, ok=False)
        self.assertIn("regular file", result.stderr)
        self.assertEqual(self.claim_state(), before)

        self.git("checkout", "-b", "legacy/shared", "main")
        candidate = self.start_args(task_id="t2", owner="agent-b", shared_paths=shared, command="adopt")
        before = self.claim_state()
        result = self.cli(*candidate, "--depends-on", "t1", ok=False)
        self.assertIn("Dependency t1", result.stderr)
        busy = self.start_args(task_id="t2", shared_paths=shared, command="adopt")
        self.assertIn("Owner agent-a", self.cli(*busy, ok=False).stderr)
        self.assertEqual(self.claim_state(), before)

        self.write(self.root, "src/a.py", "A = 5\n")
        adopted = json.loads(self.cli(*candidate).stdout)
        self.assertEqual(adopted["shared_paths"], list(shared))
        self.assertEqual(adopted["branch"], "legacy/shared")
        self.assertEqual((self.root / "src/a.py").read_text(), "A = 5\n")
        self.cli("check", "--id", "t2", "--owner", "agent-b")

        duplicate = self.start_args(task_id="t3", owner="agent-c", shared_paths=shared, command="adopt")
        before = self.claim_state()
        self.assertIn("belongs to task", self.cli(*duplicate, ok=False).stderr)
        self.assertEqual(self.claim_state(), before)
        self.git("checkout", "-b", "legacy/other")
        before = self.claim_state()
        self.assertIn("worktree already belongs", self.cli(*duplicate, ok=False).stderr)
        self.assertEqual(self.claim_state(), before)

    def shared_merge_tasks(self):
        content = "LEFT = 1\n" + "\n" * 12 + "RIGHT = 1\n"
        self.write(self.root, "src/a.py", content)
        self.commit(self.root, "shared file with independent sections")
        shared = ("src/a.py",)
        first = self.start(shared_paths=shared)
        second = self.start(task_id="t2", owner="agent-b", shared_paths=shared)
        self.write(first, "src/a.py", content.replace("LEFT = 1", "LEFT = 2"))
        self.cli("check", "--id", "t1", "--owner", "agent-a", cwd=first)
        self.ready(first)
        self.cli("prepare-close", "--id", "t1", "--owner", "agent-a", cwd=first)
        self.commit(first, "finish first shared edit")
        blocked = self.cli(*self.start_args(task_id="t3", owner="agent-c"), ok=False)
        self.assertIn("task t1: src/a.py ↔ src/a.py", blocked.stderr)
        self.git("merge", "--ff-only", "feature/t1")
        self.cli("close", "--id", "t1", "--owner", "agent-a", cwd=first)
        return second, content

    def trial_merge(self, target_oid, task_oid):
        trial = self.root / ".local/integration"
        self.git("worktree", "add", "--detach", str(trial), target_oid)
        result = subprocess.run(["git", "-C", str(trial), "merge", "--no-commit", "--no-ff", task_oid],
                                text=True, capture_output=True, env=self.env)
        return trial, result

    def test_shared_edits_pass_behavior_check_on_exact_merge_result(self):
        second, content = self.shared_merge_tasks()
        self.write(second, "src/a.py", content.replace("RIGHT = 1", "RIGHT = 3"))
        self.cli("check", "--id", "t2", "--owner", "agent-b", cwd=second)
        self.ready(second, "t2")
        self.cli("prepare-close", "--id", "t2", "--owner", "agent-b", cwd=second)
        self.commit(second, "finish second shared edit")

        target_oid = self.git("rev-parse", "refs/heads/main")
        task_oid = self.git("rev-parse", "HEAD", cwd=second)
        trial, merge = self.trial_merge(target_oid, task_oid)
        self.assertEqual(merge.returncode, 0, merge.stdout + merge.stderr)
        self.assertEqual(self.git("rev-parse", "HEAD", cwd=trial), target_oid)
        self.assertEqual(self.git("rev-parse", "MERGE_HEAD", cwd=trial), task_oid)
        behavior = subprocess.run([sys.executable, "-B", "-c",
                                   "from runpy import run_path\nstate = run_path('src/a.py')\n"
                                   "assert (state['LEFT'], state['RIGHT']) == (2, 3)"],
                                  cwd=trial, text=True, capture_output=True, env=self.env)
        self.assertEqual(behavior.returncode, 0, behavior.stderr)
        tested_tree = self.git("write-tree", cwd=trial)
        self.git("merge", "--abort", cwd=trial)
        self.git("worktree", "remove", str(trial))

        self.assertEqual(self.git("rev-parse", "refs/heads/main"), target_oid)
        self.assertEqual(self.git("rev-parse", "HEAD", cwd=second), task_oid)
        self.git("merge", "--no-ff", "-m", "integrate second shared edit", task_oid)
        self.assertEqual(self.git("rev-parse", "HEAD^{tree}"), tested_tree)
        self.cli("close", "--id", "t2", "--owner", "agent-b", cwd=second)
        self.assertEqual(self.registry()["tasks"]["t2"]["status"], "done")

    def test_same_line_trial_merge_conflict_keeps_task_and_target_intact(self):
        second, content = self.shared_merge_tasks()
        self.write(second, "src/a.py", content.replace("LEFT = 1", "LEFT = 3"))
        self.commit(second, "candidate changing the same line")
        self.cli("check", "--id", "t2", "--owner", "agent-b", cwd=second)
        target_oid = self.git("rev-parse", "refs/heads/main")
        task_oid = self.git("rev-parse", "HEAD", cwd=second)
        before = self.claim_state()
        trial, merge = self.trial_merge(target_oid, task_oid)
        self.assertNotEqual(merge.returncode, 0)
        self.assertEqual(self.git("diff", "--name-only", "--diff-filter=U", cwd=trial), "src/a.py")
        self.git("merge", "--abort", cwd=trial)
        self.git("worktree", "remove", str(trial))
        self.assertEqual(self.claim_state(), before)
        self.assertEqual(self.git("status", "--porcelain", cwd=second), "")
        self.assertEqual(self.registry()["tasks"]["t2"]["status"], "in_progress")


class RecoveryTest(WorkflowCase):
    def test_adopt_release_with_two_missing_tasks_on_another_target(self):
        self.remote()
        detail, overview = "src/widget.py", "docs/agile/architecture/overview.md"
        for task_id, scope in (("ui", detail), ("docs", overview)):
            old = self.start(task_id=task_id, owner=task_id, scope=scope, base="origin/main")
            self.commit(old, "unfinished " + task_id)
            self.git("worktree", "remove", str(old))
        before = self.registry()["tasks"]
        self.git("branch", "release/test", "main")
        self.git("push", "-q", "-u", "origin", "release/test")
        # One branch reached main, but its task document is still present.
        self.git("merge", "--ff-only", "feature/ui")
        self.git("push", "-q", "origin", "main")
        checkout = self.root / ".local/worktrees/test"
        self.git("worktree", "add", str(checkout), "release/test")
        report = self.sync("--no-fetch")
        self.assertEqual({r["id"] for r in report["missing"]}, {"ui", "docs"})
        self.cli("adopt", "--id", "release-ui", "--owner", "writer", "--title", "Release",
                 "--base", "HEAD", "--target", "origin/release/test", "--scope", detail,
                 "--scope", overview, cwd=checkout)
        self.write(checkout, detail, "release change\n")
        self.write(checkout, overview, "# Release architecture\n")
        self.cli("check", "--id", "release-ui", "--owner", "writer", cwd=checkout)
        after = self.registry()["tasks"]
        self.assertEqual({key: after[key] for key in before}, before)
        self.assertEqual(after["release-ui"]["worktree"], ".local/worktrees/test")
        self.assertEqual(len(self.git("worktree", "list").splitlines()), 2)

    def test_scopes_follow_integration_target_but_owner_and_branch_stay_exclusive(self):
        self.remote()
        self.git("branch", "release/test", "main")
        first = self.start(scope="src", base="origin/main")
        args = self.start_args(task_id="t2", owner="agent-b", base="release/test")
        self.git("branch", "--unset-upstream", "main")
        self.cli(*args, "--target", "main", ok=False)
        self.git("branch", "--set-upstream-to=origin/main", "release/test")
        self.cli(*args, ok=False)
        self.git("branch", "--unset-upstream", "release/test")
        self.cli(*self.start_args(task_id="t3", base="release/test"), ok=False)
        self.cli("adopt", "--id", "busy", "--owner", "agent-b", "--base", "main",
                 "--target", "release/test", "--title", "Busy", "--scope", "other",
                 cwd=first, ok=False)
        self.cli(*args)
        self.assertEqual(len(self.registry()["tasks"]), 2)

    def test_release_stale_is_explicit_audited_and_never_satisfies_dependencies(self):
        root = self.start(scope="src")
        self.commit(root, "unfinished")
        args = ["release-stale", "--id", "t1", "--owner", "agent-a", "--reason", "Writer stopped"]
        self.cli(*args, ok=False)
        self.git("worktree", "remove", str(root))
        before = self.registry()
        self.sync("--no-fetch", "--prune")
        self.assertTrue(json.loads(self.cli("status").stdout)["tasks"]["t1"]["can_release"])
        self.cli(*self.start_args(task_id="t2", owner="agent-b"), ok=False)
        self.cli(*args[:4], "wrong", *args[5:], ok=False)
        self.cli(*args[:-1], "  ", ok=False)
        self.cli(*args, "--dry-run")
        self.assertEqual(self.registry(), before)
        self.cli(*args)
        released = self.registry()["tasks"]["t1"]
        self.assertEqual(released["status"], "released")
        self.assertEqual(released["previous_status"], "in_progress")
        self.assertEqual(released["release_reason"], "Writer stopped")
        self.assertNotIn("head", released)
        self.assertEqual(self.git("branch", "--list", "feature/t1"), "feature/t1")
        self.assertEqual(self.sync("--no-fetch")["missing"], [])
        self.cli(*self.start_args(), ok=False)
        self.cli(*self.start_args(task_id="t2"), "--depends-on", "t1", ok=False)
        self.cli(*self.start_args(task_id="t2"))

    def test_missing_path_alone_does_not_unlock_moved_or_locked_worktree(self):
        root = self.start()
        before = self.registry()
        moved = root.with_name("moved elsewhere")
        self.git("worktree", "move", str(root), str(moved))
        args = ["release-stale", "--id", "t1", "--owner", "agent-a", "--reason", "Gone"]
        self.cli(*args, ok=False)
        self.assertTrue(self.sync("--no-fetch")["warnings"])
        self.git("worktree", "move", str(moved), str(root))
        self.git("worktree", "lock", str(root))
        shutil.rmtree(root)
        self.cli(*args, ok=False)
        self.assertEqual(self.registry(), before)
        self.git("worktree", "unlock", str(root))
        self.cli(*args)
        self.assertIn("prunable", self.git("worktree", "list", "--porcelain"))

    def test_release_stale_refuses_reused_path_or_missing_task_file(self):
        root = self.start()
        before = self.registry()
        args = ["release-stale", "--id", "t1", "--owner", "agent-a", "--reason", "Gone"]
        (root / "docs/agile/tasks/t1.md").unlink()
        self.cli(*args, ok=False)
        self.git("worktree", "remove", str(root))
        self.write(root, "unrelated.txt", "keep me")
        self.cli(*args, ok=False)
        self.assertFalse(json.loads(self.cli("status").stdout)["tasks"]["t1"]["can_release"])
        self.assertEqual(self.registry(), before)
        self.assertEqual((root / "unrelated.txt").read_text(), "keep me")

    def test_sync_verifies_merged_closing_branch_after_worktree_removal(self):
        web = self.remote()
        root = self.start(base="origin/main")
        self.finish(root)
        self.git("push", "-q", "-u", "origin", "feature/t1", cwd=root)
        self.git("worktree", "remove", str(root))
        before = self.registry()
        self.assertEqual(self.sync()["closed"], [])
        self.web_merge(web, "feature/t1")
        (self.root / self.policy_path).unlink()
        self.assertTrue(self.sync("--dry-run")["closed"][0]["dry_run"])
        self.assertEqual(self.registry(), before)
        report = self.sync("--no-fetch", "--prune")
        self.assertEqual([t["id"] for t in report["closed"]], ["t1"])
        self.assertEqual(report["pruned"], [])
        task = self.registry()["tasks"]["t1"]
        self.assertEqual(task["status"], "done")
        self.assertEqual(task["head"], self.git("rev-parse", "feature/t1"))
        self.assertEqual(task["integrated_at"], self.git("rev-parse", "origin/main"))
        self.assertEqual(self.sync("--no-fetch")["closed"], [])

    def test_missing_worktree_does_not_bypass_close_evidence(self):
        root = self.start()
        self.finish(root)
        self.write(root, "src/b.py", "B = 2\n")
        self.commit(root, "outside scope after review")
        self.git("merge", "--ff-only", "feature/t1")
        self.git("worktree", "remove", str(root))
        for flags in (["--dry-run"], []):
            report = self.sync("--no-fetch", *flags)
            self.assertFalse(report["closed"])
            self.assertTrue(report["warnings"])
        self.git("branch", "-d", "feature/t1")
        self.assertFalse(self.sync("--no-fetch")["closed"])
        self.assertEqual(self.registry()["tasks"]["t1"]["status"], "closing")

    def test_sync_keeps_prunable_checkout_even_when_merged(self):
        root = self.start()
        self.finish(root)
        self.git("merge", "--ff-only", "feature/t1")
        self.write(root, "src/a.py", "A = 3\n")
        self.git("add", "--", "src/a.py", cwd=root)
        shutil.rmtree(root)
        report = self.sync("--prune", "--no-fetch")
        self.assertEqual(report["missing"][0]["worktree_state"], "prunable")
        self.assertFalse(report["closed"])
        self.assertFalse(report["pruned"])
        self.assertEqual(self.registry()["tasks"]["t1"]["status"], "closing")
        self.assertIn("prunable", self.git("worktree", "list", "--porcelain"))

    def test_failed_fetch_keeps_claims_even_if_cached_target_looks_integrated(self):
        self.remote()
        root = self.start(base="origin/main")
        self.finish(root)
        self.git("update-ref", "refs/remotes/origin/main", self.git("rev-parse", "HEAD", cwd=root))
        self.git("remote", "set-url", "origin", str(self.base / "unavailable.git"))
        before = self.registry()
        report = json.loads(self.cli("sync", "--prune", ok=False).stdout)
        self.assertTrue(report["warnings"])
        self.assertEqual(report["closed"], [])
        self.assertTrue(root.exists())
        self.assertEqual(self.registry(), before)

    def test_linked_task_directory_is_not_followed_during_start(self):
        outside = self.base / "other"
        outside.mkdir()
        (self.root / "docs/agile/tasks").symlink_to(outside, target_is_directory=True)
        self.commit(self.root, "linked directory")
        before = self.claim_state()
        self.cli(*self.start_args(), ok=False)
        self.assertEqual(list(outside.iterdir()), [])
        self.assertEqual(self.claim_state(), before)

    def test_unexpected_commit_in_review_survives_cleanup(self):
        result = json.loads(self.cli("review-open", "--id", "r1", "--ref", "main").stdout)
        review = self.root / result["worktree"]
        self.write(review, "src/a.py", "A = 7")
        self.commit(review, "work that needs preserving")
        commit = self.git("rev-parse", "HEAD", cwd=review)
        self.cli("review-close", "--id", "r1", ok=False)
        self.assertEqual(self.git("rev-parse", "HEAD", cwd=review), commit)
        self.assertIn("r1", self.registry()["reviews"])
