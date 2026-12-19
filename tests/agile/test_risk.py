"""Verify the same decisions on fresh installs, existing records and real Git changes."""

import ast
import json
from pathlib import Path
import unittest

from .support import ROOT, workflow
from .test_workflow import WorkflowCase


class GuardrailParityTest(unittest.TestCase):
    def test_portable_rules_cover_the_registry_defaults(self):
        # Independent distribution must not depend on the other skill at runtime.
        tree = ast.parse((ROOT / "scripts/registry/policy.py").read_text())
        rules = next(ast.literal_eval(node.value) for node in tree.body if isinstance(node, ast.Assign)
                     and node.targets[0].id == "BUILTIN_SECRET_PATTERNS")
        self.assertEqual(dict(rules), dict(workflow.BUILTIN_SECRET_PATTERNS))
        source = ROOT / "assets/project-template/.agents/policies/registry-policy.json"
        gate = json.loads(source.read_text())["architecture_gate"]
        strict = gate["mode_escalation"]["strict_sensitive_globs"]
        policy = workflow.Policy({"architecture_directory": "design", "task_directory": "work"}, "fixture")
        for pattern in gate["default_sensitive_globs"] + strict:
            path = pattern.replace("**", "pkg").replace("*", "Example")
            with self.subTest(path=path):
                self.assertIn(policy.path_mode(path), ("STRICT",) if pattern in strict else ("STANDARD", "STRICT"))


class RiskTest(WorkflowCase):
    def begin(self, *extra, scope="src/a.py"):
        result = json.loads(self.cli(*self.start_args(scope=scope), *extra).stdout)
        return Path(result["path"]), result

    def prepare(self, root, ok=True):
        return self.cli("prepare-close", "--id", "t1", "--owner", "agent-a", cwd=root, ok=ok)

    def evidence(self, root):
        self.task(root, risks="Old clients cannot read the new field.",
                  rollout="Test a canary reader first.", rollback="Disable the new writer.")

    def test_light_is_compact_and_requires_real_criteria(self):
        root, result = self.begin("--mode", "light")
        self.assertEqual(result["mode"], "LIGHT")
        self.assertEqual(result["risk_paths"], [])
        self.task(root, status="review", validation="fixture PASS", architecture="unchanged: spelling")
        self.prepare(root, ok=False)
        self.ready(root)
        output = json.loads(self.prepare(root).stdout)
        self.assertEqual(output["prepared_mode"], "LIGHT")
        self.assertNotIn("rollout", output)

    def test_standard_minimum_for_nested_config_and_optional_project_rules(self):
        self.set_policy(risk={"standard_paths": ["services/**/routes/*.py"]})
        root, result = self.begin("--mode", "light", "--scope", "services/v2/routes/a.py",
                                  scope="src/config/env.yml")
        self.assertEqual(result["mode"], "STANDARD")
        self.assertEqual(result["risk_paths"], ["services/v2/routes/a.py", "src/config/env.yml"])
        self.ready(root)
        self.prepare(root)

    def test_strict_scope_cannot_be_downgraded_and_exports_the_evidence(self):
        root, result = self.begin("--mode", "light", scope="src/auth")
        self.assertEqual(result["mode"], "STRICT")
        self.assertEqual(result["risk_paths"], ["src/auth"])
        self.write(root, "src/auth/rule.py", "ALLOW = False\n")
        self.ready(root)
        self.task(root, mode="LIGHT")
        before = self.registry()
        self.assertIn("rollback", self.prepare(root, ok=False).stderr)
        self.assertEqual(self.registry(), before)
        self.assertTrue(self.doc(root).exists())
        self.evidence(root)
        for value in ("FAIL", "SKIP", "PASS", "tests: FAIL, lint: PASS", "tests: NOT PASS"):
            self.task(root, validation=value)
            self.prepare(root, ok=False)
        self.task(root, validation="python3 -m unittest tests.test_rule — PASS")
        output = json.loads(self.prepare(root).stdout)
        self.assertEqual(output["prepared_mode"], "STRICT")
        review = Path(output["pr_description"]).read_text()
        for key in workflow.STRICT_FIELDS:
            self.assertIn(output[key], review)
        self.commit(root, "apply verified rule")
        self.git("merge", "--ff-only", "feature/t1")
        self.assertEqual(self.sync("--no-fetch")["closed"][0]["id"], "t1")

    def test_declared_semantic_risk_persists_through_handoff(self):
        root, result = self.begin("--mode", "strict")
        self.assertEqual(result["mode"], "STRICT")
        self.assertEqual(result["risk_paths"], [])
        self.cli("handoff", "--id", "t1", "--from-owner", "agent-a", "--to-owner", "agent-b", cwd=root)
        self.ready(root)
        self.assertIn("STRICT", self.cli("prepare-close", "--id", "t1", "--owner", "agent-b",
                                         cwd=root, ok=False).stderr)

    def test_check_and_prepare_follow_actual_diff_and_base_policy(self):
        self.set_policy(risk={"strict_paths": ["src/**/payments/*.py"]})
        root, _ = self.begin("--mode", "light", "--scope", self.policy_path, scope="src")
        policy = json.loads((root / self.policy_path).read_text())
        del policy["risk"]
        self.write(root, self.policy_path, json.dumps(policy))
        self.write(root, "src/lib/payments/change.py", "LIMIT = 5\n")
        self.ready(root)
        check = self.cli("check", "--id", "t1", "--owner", "agent-a", cwd=root)
        self.assertIn("STRICT", check.stdout)
        self.assertIn("src/lib/payments/change.py", check.stdout)
        self.prepare(root, ok=False)
        self.evidence(root)
        self.assertEqual(json.loads(self.prepare(root).stdout)["prepared_mode"], "STRICT")

    def test_renaming_out_of_a_sensitive_path_cannot_lower_risk(self):
        self.write(self.root, "src/db/migration/v1.sql", "SELECT 1;\n")
        self.commit(self.root, "baseline migration")
        root, _ = self.begin("--mode", "light", scope="src")
        self.git("mv", "src/db/migration/v1.sql", "src/v1.sql", cwd=root)
        self.ready(root)
        self.assertIn("STRICT", self.prepare(root, ok=False).stderr)

    def test_adopt_checks_preexisting_edits(self):
        self.git("checkout", "-b", "topic/change")
        self.write(self.root, "src/security/config.py", "LIMIT = 5\n")
        args = self.start_args(scope="src", command="adopt")
        output = json.loads(self.cli(*args, "--mode", "light").stdout)
        self.assertEqual(output["mode"], "STRICT")
        self.assertEqual(output["risk_paths"], ["src/security/config.py"])

    def test_unreviewed_escalation_after_preparation_keeps_reservation(self):
        root, _ = self.begin(scope="src")
        self.finish(root)
        self.write(root, "src/migrations/v1.sql", "SELECT 1;\n")
        self.commit(root, "unreviewed change")
        self.git("merge", "--ff-only", "feature/t1")
        for missing in (False, True):
            if missing:
                self.git("worktree", "remove", str(root))
            report = self.sync("--no-fetch")
            self.assertEqual(report["closed"], [])
            self.assertIn("STRICT", str(report["warnings"]))
            self.assertEqual(self.registry()["tasks"]["t1"]["status"], "closing")

    def test_updated_architecture_has_to_survive_until_integration(self):
        name = "docs/agile/architecture/overview.md"
        root, _ = self.begin("--scope", name)
        self.write(root, "src/a.py", "A = 2\n")
        self.write(root, name, "# New invariant\n")
        self.ready(root)
        self.task(root, architecture="updated: a changed invariant")
        self.prepare(root)
        self.git("restore", name, cwd=root)
        self.commit(root, "omit architecture change")
        self.git("merge", "--ff-only", "feature/t1")
        self.assertEqual(self.sync("--no-fetch")["closed"], [])

    def test_deleted_decision_cannot_count_as_an_architecture_update(self):
        name = "docs/agile/architecture/decision.md"
        self.write(self.root, name, "# Old decision\n")
        self.commit(self.root, "original decision")
        root, _ = self.begin("--scope", name)
        self.write(root, name, "# New decision\n")
        self.ready(root)
        self.task(root, architecture="updated: replacement decision")
        self.prepare(root)
        (root / name).unlink()
        self.commit(root, "delete decision after review")
        self.git("merge", "--ff-only", "feature/t1")
        self.assertEqual(self.sync("--no-fetch")["closed"], [])
        self.git("worktree", "remove", str(root))
        self.assertEqual(self.sync("--no-fetch")["closed"], [])

    def test_legacy_open_task_without_mode_remains_valid(self):
        root, _ = self.begin()
        path = self.doc(root)
        meta, body = workflow.parse_task(path.read_text())
        meta.pop("mode")
        path.write_text(workflow.task_text(meta, body))
        old = self.registry()
        old["tasks"]["t1"].pop("mode")
        (self.root / ".git/agent-workflow/registry.json").write_text(json.dumps(old))
        self.ready(root)
        self.assertEqual(json.loads(self.prepare(root).stdout)["prepared_mode"], "STANDARD")

    def test_invalid_policy_or_mode_fails_without_claiming_a_task(self):
        for rules in ({"foo": []}, {"strict_paths": "x"}, {"standard_paths": ["../oops"]},
                      {"strict_paths": ["/outside"]}, {"strict_paths": ["C:/data"]}):
            self.set_policy(commit=False, risk=rules)
            self.cli("check", ok=False)
        self.assertFalse((self.root / ".git/agent-workflow/registry.json").exists())


class ScopeExtensionTest(WorkflowCase):
    def extend(self, root, *paths, owner="agent-a", ok=True):
        args = [arg for path in paths for arg in ("--scope", path)]
        result = self.cli("extend", "--id", "t1", "--owner", owner, *args, cwd=root, ok=ok)
        return json.loads(result.stdout) if ok else result.stderr

    def test_add_architecture_without_restarting_or_losing_review_notes(self):
        root = self.start()
        self.write(root, "src/a.py", "A = 2\n")
        self.ready(root)
        self.task(root, architecture="updated: published interface", mode="STRICT",
                  risks="client compatibility", rollout="reader first", rollback="restore old interface")
        self.cli("prepare-close", "--id", "t1", "--owner", "agent-a", cwd=root, ok=False)
        before, notes = workflow.parse_task(self.doc(root).read_text())
        overview = "docs/agile/architecture/overview.md"
        new = self.extend(root, overview, overview)
        after, body = workflow.parse_task(self.doc(root).read_text())
        self.assertEqual(new["added"], [overview])
        self.assertEqual(new["scope"], [overview, "src/a.py"])
        self.assertEqual(new["mode"], "STRICT")
        self.assertEqual(after, dict(before, scope=new["scope"], status="in_progress"))
        self.assertEqual(notes, body)
        saved = self.registry()
        self.assertEqual(saved["tasks"]["t1"]["events"][-1]["event"], "extend")
        self.assertEqual(self.extend(root, overview)["added"], [])
        self.assertEqual(saved, self.registry())
        self.write(root, overview, "# API contract\n")
        self.cli("check", "--id", "t1", "--owner", "agent-a", cwd=root)
        self.task(root, status="review")
        self.cli("prepare-close", "--id", "t1", "--owner", "agent-a", cwd=root)
        self.extend(root, "src/b.py", ok=False)
        self.assertEqual(self.registry()["tasks"]["t1"]["status"], "closing")

    def test_new_risk_is_pinned_and_old_paths_remain_reserved(self):
        root = Path(json.loads(self.cli(*self.start_args(), "--mode", "light").stdout)["path"])
        result = self.extend(root, "src/auth/session.py", "tests/session.py")
        self.assertEqual(result["mode"], "STRICT")
        self.assertEqual(result["risk_paths"], ["src/auth/session.py"])
        metadata, _ = workflow.parse_task(self.doc(root).read_text())
        self.assertEqual(metadata["mode"], "STRICT")
        for key in workflow.STRICT_FIELDS:
            self.assertEqual(metadata[key], "")
        for path in result["scope"]:
            self.cli(*self.start_args("t2", "agent-b", scope=path), ok=False)
        self.ready(root)
        self.task(root, mode="LIGHT")
        self.cli("prepare-close", "--id", "t1", "--owner", "agent-a", cwd=root, ok=False)

    def test_rejected_extension_leaves_both_reservations_and_document_intact(self):
        root = self.start()
        other = self.start(task_id="t2", owner="agent-b", scope="src/b.py")
        before = self.registry(), self.doc(root).read_bytes()
        self.extend(root, "src/c.py", "src/b.py", ok=False)
        self.extend(root, "src", ok=False)
        self.extend(root, "../docs", ok=False)
        self.extend(root, "src/c.py", owner="agent-b", ok=False)
        self.extend(other, "src/c.py", ok=False)
        self.assertEqual(before, (self.registry(), self.doc(root).read_bytes()))
        self.finish(other, task_id="t2", owner="agent-b", path="src/b.py")
        self.extend(root, "src/b.py", ok=False)
        self.assertEqual(self.registry()["tasks"]["t1"]["scope"], ["src/a.py"])

    def test_extension_cannot_change_file_sharing_or_hide_manual_scope_edits(self):
        root = self.start(shared_paths=["src/a.py"])
        self.extend(root, "src", ok=False)
        self.start(task_id="t2", owner="agent-b", shared_paths=["src/a.py"])
        self.assertEqual(self.extend(root, "tests")["shared_paths"], ["src/a.py"])
        before = self.registry()
        self.task(root, scope=["src/a.py", "tests", "extra"])
        self.extend(root, "extra", ok=False)
        self.assertEqual(before, self.registry())


class SensitiveDataTest(WorkflowCase):
    def test_task_secrets_are_blocked_in_all_three_snapshots(self):
        self.set_policy(markdown={"mode": "off"})
        root = self.start()
        value = "ghp_" + "x" * 36
        self.task(root, validation=value)
        self.git("add", "--", "docs/agile/tasks/t1.md", cwd=root)
        for args in ((), ("--staged",)):
            error = self.cli("check", *args, ok=False, cwd=root).stderr
            self.assertIn("github-token", error)
            self.assertNotIn(value, error)
        self.commit(root, "synthetic fixture")
        path = self.doc(root)
        path.write_text(path.read_text().replace(value, "safe"))
        self.cli("check", cwd=root)
        self.assertIn("github-token", self.cli("check", "--ref", "HEAD", cwd=root, ok=False).stderr)

    def test_secret_in_title_or_review_never_creates_or_exports_it(self):
        value = "https://name:" + "fixture-only" + "@example.invalid"
        self.cli(*self.start_args(), "--title", value, ok=False)
        self.assertFalse((self.root / ".local/worktrees/t1").exists())
        root = self.start()
        self.ready(root)
        self.task(root, validation="fixture: " + value)
        error = self.cli("prepare-close", "--id", "t1", "--owner", "agent-a", cwd=root, ok=False)
        self.assertNotIn("fixture-only", error.stderr + error.stdout)
        self.assertTrue(self.doc(root).exists())
        self.assertFalse((self.root / ".local/agent-runs/t1/pr-description.md").exists())

    def test_legacy_architecture_document_is_protected_even_in_warning_mode(self):
        overview = "docs/agile/architecture/overview.md"
        self.set_policy(markdown={"mode": "warn", "legacy": [overview]})
        value = "Authorization: " + "Bearer " + "X" * 24
        self.write(self.root, overview, value)
        error = self.cli("check", ok=False).stderr
        self.assertIn("bearer-credential", error)
        self.assertNotIn(value, error)
