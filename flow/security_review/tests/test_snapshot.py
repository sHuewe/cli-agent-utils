"""Offline Git snapshot and flow checkpoint regression tests."""
import asyncio
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

FLOW_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FLOW_DIR))
import snapshot
import validate_review


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.workspace = Path(self.temp.name)
        self.repo = self.workspace / "target"
        self.repo.mkdir()
        self.git("init")
        self.git("config", "user.name", "Review Test")
        self.git("config", "user.email", "test@example.invalid")
        for path, content in {
            "src/app.py": "print('COMMITTED_SOURCE')\n",
            "src/.env": "SENSITIVE_TEST_FIXTURE",
            "src/config.toml": "SENSITIVE_CONFIG",
            "tests/test_app.py": "TEST_SOURCE",
            "docs/security-report-ki/prior.md": "PRIOR_FINDING",
            "docs/security-review-followup.md": "PRIOR_FOLLOWUP",
            "docs/security.md": "security overview",
            "uv.lock": "LOCK_TEST",
        }.items():
            f = self.repo / path
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(content, encoding="utf-8")
        self.git("add", ".")
        self.git("commit", "-m", "fixture")

    def tearDown(self):
        self.temp.cleanup()

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.repo), *args], stderr=subprocess.PIPE)

    def test_blind_committed_snapshot(self):
        (self.repo / "src/app.py").write_text("DIRTY_SOURCE", encoding="utf-8")
        (self.repo / "src/untracked.py").write_text("UNTRACKED_SOURCE", encoding="utf-8")
        data = snapshot.snapshot({}, self.workspace)
        files = {f["path"]: f["content"] for f in data["files"]}
        self.assertEqual(set(files), {"src/app.py", "docs/security.md"})
        self.assertIn("COMMITTED_SOURCE", files["src/app.py"])
        self.assertEqual(data["manifest"]["commit"], self.git("rev-parse", "HEAD").decode().strip())
        self.assertEqual(data["snapshot_id"], snapshot.snapshot({}, self.workspace)["snapshot_id"])

    def test_patterns_and_scope(self):
        data = snapshot.snapshot({"include": ["**"], "exclude": ["uv.lock"]}, self.workspace)
        paths = {f["path"] for f in data["files"]}
        self.assertIn("tests/test_app.py", paths)
        self.assertNotIn("uv.lock", paths)
        self.assertNotIn("docs/security-report-ki/prior.md", paths)
        self.assertNotIn("docs/security-review-followup.md", paths)
        self.assertNotIn("src/.env", paths)
        self.assertNotIn("src/config.toml", paths)
        self.assertFalse(data["manifest"]["global_review"])

    def test_changed_commit_and_pinned_commit(self):
        first = snapshot.snapshot({}, self.workspace)
        (self.repo / "src/app.py").write_text("NEW_SOURCE", encoding="utf-8")
        self.git("add", ".")
        self.git("commit", "-m", "update")
        self.assertNotEqual(first["snapshot_id"], snapshot.snapshot({}, self.workspace)["snapshot_id"])
        self.assertEqual(first["snapshot_id"], snapshot.snapshot(
            {"ref": first["manifest"]["commit"]}, self.workspace)["snapshot_id"])

    def test_fail_closed_inputs_budget_and_paths(self):
        for inputs in ({"repo_path": ".."}, {"ref": "--help"}, {"include": ["missing/**"]},
                       {"run_id": "../bad"}, {"review_mode": "bogus"}, {"max_estimated_tokens": 10000}):
            with self.subTest(inputs=inputs), self.assertRaises((ValueError, OSError)):
                snapshot.snapshot(inputs, self.workspace)

    def test_git_symlink_blob_is_not_followed(self):
        # Build a symlink entry through the Git index; works even where Windows
        # does not grant filesystem symlink creation privileges.
        oid = subprocess.check_output(["git", "-C", str(self.repo), "hash-object", "-w", "--stdin"],
                                      input=b"/outside-secret").decode().strip()
        self.git("update-index", "--add", "--cacheinfo", "120000", oid, "src/link")
        self.git("commit", "-m", "symlink")
        data = snapshot.snapshot({}, self.workspace)
        self.assertNotIn("src/link", {f["path"] for f in data["files"]})
        self.assertIn({"path": "src/link", "reason": "not a regular Git blob"},
                      data["manifest"]["omitted_selected_paths"])

    def test_validator_rejects_stale_and_global_scope_mismatch(self):
        full = snapshot.snapshot({}, self.workspace)
        candidate = {"snapshot_id": full["snapshot_id"], "score": 90, "category": "D", "gate": "OPEN"}
        def verdict(data, review):
            return validate_review.validate({"output": review, "inputs": {"snapshot": data}})["valid"]
        self.assertTrue(verdict(full, candidate))
        self.assertFalse(verdict(full, dict(candidate, snapshot_id="0" * 64)))
        self.assertFalse(verdict(full, dict(candidate, category="C")))
        scope = snapshot.snapshot({"include": ["src/app.py"]}, self.workspace)
        self.assertFalse(verdict(scope, dict(candidate, snapshot_id=scope["snapshot_id"])))
        self.assertTrue(verdict(scope, dict(candidate, snapshot_id=scope["snapshot_id"],
                                            score=None, category=None, gate="NOT_ASSESSED")))

    def test_profile_selects_only_trusted_review_task(self):
        full = snapshot.snapshot({}, self.workspace)
        self.assertEqual(full["manifest"]["review_task"], "general-review.md")
        self.assertIn("Security Quality Score", full["review_task"])
        for profile, filename, expected in (
            ("pydantic", "pydantic-review.md", "Trust-Contract-Inventar"),
            ("filesystem", "filesystem-review.md", "Operationsmatrix"),
        ):
            with self.subTest(profile=profile):
                data = snapshot.snapshot({"profile": profile}, self.workspace)
                self.assertEqual(data["manifest"]["review_task"], filename)
                self.assertFalse(data["manifest"]["global_review"])
                self.assertIn(expected, data["review_task"])
                self.assertNotIn("Numerische Gesamtbewertung", data["review_task"])
                self.assertNotEqual(full["snapshot_id"], data["snapshot_id"])
                equivalent = snapshot.snapshot({"profile": profile, "review_mode": "ensemble"}, self.workspace)
                self.assertEqual(equivalent, data)

    @unittest.skipUnless(importlib.util.find_spec("cli_agent"), "cli-agent 1.2.0 not installed")
    def test_actual_runner_default_astra_only_pydantic(self):
        from cli_agent.workflows import flow as runner
        calls = []
        async def fake(options, *, dependencies=None):
            calls.append(options)
            self.assertEqual(options.model, "openai/gpt-6.2-astra")
            self.assertEqual(options.workspace_access, "none")
            self.assertFalse(options.tool_allowlist)
            data = json.loads(options.prompt.split("AUDIT_INPUT (JSON):\n", 1)[1])
            self.assertEqual(data["manifest"]["review_task"], "pydantic-review.md")
            self.assertIn("Trust-Contract-Inventar", data["review_task"])
            self.assertNotIn("Numerische Gesamtbewertung", data["review_task"])
            answer = json.dumps({"snapshot_id": data["snapshot_id"], "score": None, "category": None,
                                 "gate": "NOT_ASSESSED", "confidence": "Medium",
                                 "report_markdown": "review " * 25})
            options.output.write_text(answer, encoding="utf-8")
            return SimpleNamespace(answer=answer)
        root = FLOW_DIR.parents[1]
        flow = runner.load_flow(FLOW_DIR / "flow.toml", workspace=self.workspace, flow_root=root)
        inputs = {"profile": "pydantic", "run_id": "pydantic"}
        runner.validate_flow(flow, workspace=self.workspace, flow_input=inputs)
        with patch.object(runner, "run_once", fake):
            asyncio.run(runner.run_flow(flow, workspace=self.workspace, flow_input=inputs))
            self.assertEqual(len(calls), 1)
            out = self.workspace / "security-review" / "pydantic"
            self.assertTrue((out / "review-astra.json").exists())
            for name in ("review-sol.json", "review-opus.json", "consolidated.md"):
                self.assertFalse((out / name).exists())
            calls.clear()
            asyncio.run(runner.run_flow(flow, workspace=self.workspace, flow_input=inputs))
            self.assertFalse(calls)

    @unittest.skipUnless(importlib.util.find_spec("cli_agent"), "cli-agent 1.2.0 not installed")
    def test_real_runner_with_mock_model_calls(self):
        from cli_agent.workflows import flow as runner
        calls = []
        async def fake(options, *, dependencies=None):
            calls.append(options)
            self.assertEqual(options.workspace_access, "none")
            self.assertFalse(options.tool_allowlist)
            if options.response_format == "json":
                data = json.loads(options.prompt.split(
                    "AUDIT_INPUT (JSON):\n", 1)[1])
                self.assertNotIn("MOCK_FINDING", options.prompt)
                answer = json.dumps({"snapshot_id": data["snapshot_id"], "score": 90,
                                     "category": "D", "gate": "OPEN_WITH_FINDINGS", "confidence": "Medium",
                                     "report_markdown": "MOCK_FINDING " + ("fixture " * 25)})
            else:
                self.assertEqual(options.prompt.count("MOCK_FINDING"), 3)
                self.assertNotIn("COMMITTED_SOURCE", options.prompt)
                answer = "# Mock consolidation"
            options.output.write_text(answer, encoding="utf-8")
            return SimpleNamespace(answer=answer)
        root = FLOW_DIR.parents[1]
        flow = runner.load_flow(FLOW_DIR / "flow.toml", workspace=self.workspace, flow_root=root)
        runner.validate_flow(flow, workspace=self.workspace, flow_input={"review_mode": "ensemble"})
        with patch.object(runner, "run_once", fake):
            asyncio.run(runner.run_flow(flow, workspace=self.workspace, flow_input={"review_mode": "ensemble"}))
            self.assertEqual([x.model for x in calls], [
                "openai/gpt-6.2-sol", "anthropic/claude-opus-5.5", "openai/gpt-6.2-astra", "openai/gpt-6.2-sol"])
            calls.clear()
            asyncio.run(runner.run_flow(flow, workspace=self.workspace, flow_input={"review_mode": "ensemble"}))
            self.assertEqual(len(calls), 1)
            calls.clear()
            (self.repo / "src/app.py").write_text("CHANGED", encoding="utf-8")
            self.git("add", ".")
            self.git("commit", "-m", "changed")
            with self.assertRaisesRegex(Exception, "(?i)checkpoint|snapshot|validator"):
                asyncio.run(runner.run_flow(flow, workspace=self.workspace, flow_input={"review_mode": "ensemble"}))
            self.assertFalse(calls)


if __name__ == "__main__":
    unittest.main()
