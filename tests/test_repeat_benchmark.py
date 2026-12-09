import contextlib
import io
import json
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import repeat_benchmark as bench
import compare_repeat as comparison


FIXTURE = Path(__file__).resolve().parents[1] / "adapters" / "repeat_fixture.py"
HTTP_ADAPTER = FIXTURE.with_name("repeat_openai.py")


class RepeatBenchmarkTests(unittest.TestCase):
    def test_verifier_controls_for_all_cases(self):
        families = bench.load_families()
        checks = [bench.qualify_case(case, judges[case["id"]])
                  for _, cases, judges in families.values() for case in cases.values()]
        self.assertEqual(len(checks), 247)
        self.assertTrue(all(row["passed"] for row in checks))

    def test_qualification_cli_produces_summary_without_adapter_calls(self):
        with tempfile.TemporaryDirectory() as directory, contextlib.redirect_stdout(io.StringIO()):
            out = Path(directory) / "qualification"
            self.assertEqual(bench.main(["qualify", "--out", str(out)]), 0)
            summary = bench.load(out / "summary.json")
        self.assertEqual((summary["passed"], summary["planned"]), (247, 247))
        self.assertEqual(summary["total"]["calls"], 0)

    def test_frozen_workflows_and_correct_exceptions(self):
        with tempfile.TemporaryDirectory() as directory, contextlib.redirect_stdout(io.StringIO()):
            out = Path(directory) / "results"
            self.assertEqual(bench.main(["run", "--mode", "reuse", "--label", "fixture",
                                         "--family", "records", "--family", "archive",
                                         "--family", "reconciliation", "--family", "dispatch_ledger",
                                         "--out", str(out),
                                         "--adapter", sys.executable, str(FIXTURE)]), 0)
            rows = [json.loads(line) for line in (out / "runs.jsonl").read_text().splitlines()]
            summary = json.loads((out / "summary.json").read_text())
            hashes = {path.stem: bench.sha(bench.encode(bench.load(path)))
                      for path in (out / "workflows").glob("*.json")}
        self.assertEqual([row["stage"] for row in rows[:8]], ["demonstrate", "learn"] * 4)
        self.assertEqual(len(rows), 31)
        for row in rows:
            if row["stage"] != "demonstrate":
                self.assertEqual(row["workflow_sha256"], hashes[row["family"]])
        self.assertEqual(summary["demonstrations_passed"], 4)
        self.assertEqual(summary["mean_demonstration_score"], 100)
        self.assertEqual(set(report["quality_score"] for report in summary["workflows"].values()), {100})
        self.assertEqual((summary["correct_deliveries"], summary["correct_escalations"]), (16, 7))
        self.assertIsNone(summary["cost_usd_per_correct_delivery_including_learning"])

    def test_review_arm_reuses_the_same_verified_workflow_and_rejects_tampering(self):
        with tempfile.TemporaryDirectory() as directory, contextlib.redirect_stdout(io.StringIO()):
            source, destination = Path(directory) / "source", Path(directory) / "review"
            args = ["--label", "fixture", "--family", "archive"]
            adapter = ["--adapter", sys.executable, str(FIXTURE)]
            self.assertEqual(bench.main(["run", "--mode", "reuse", "--out", str(source), *args, *adapter]), 0)
            self.assertEqual(bench.main(["run", "--mode", "review", "--frozen-from", str(source),
                                        "--out", str(destination), *args, *adapter]), 0)
            workflow = source / "workflows" / "archive.json"
            self.assertEqual(workflow.read_bytes(), (destination / "workflows" / "archive.json").read_bytes())
            summary = bench.load(destination / "summary.json")
            self.assertEqual((summary["captures"], summary["passed"]), (0, 5))
            workflow.write_text('{"steps":["tampered"]}', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "does not match"):
                bench.load_frozen(source, [bench.load_families()["archive"]])

    def test_failed_demonstration_cannot_start_later_cases(self):
        def no_op(command, root, request, timeout, output_limit):
            self.assertEqual(request["stage"], "demonstrate")
            self.assertEqual(set(request), {"version", "stage", "family", "case_id", "prompt", "inputs"})
            return "ok", {"status": "completed", "workflow": {"steps": ["candidate"]}}
        with tempfile.TemporaryDirectory() as directory, contextlib.redirect_stdout(io.StringIO()):
            out = Path(directory) / "results"
            with patch.object(bench, "invoke_response", side_effect=no_op) as spy:
                self.assertEqual(bench.main(["run", "--mode", "reuse", "--label", "bad", "--family", "records",
                                             "--out", str(out), "--adapter", "fixture"]), 1)
                self.assertEqual(spy.call_count, 1)
            summary = json.loads((out / "summary.json").read_text())
            self.assertEqual(list((out / "workflows").iterdir()), [])
        self.assertEqual(summary["not_started"], 5)
        self.assertEqual(summary["captures_passed"], 0)

    def test_checkpoint_blocks_a_known_exception_before_executor_runs(self):
        family, cases, expected = bench.load_families()["archive"]
        name = "archive_conflicting_target"
        replies = [
            ("ok", {"status": "completed", "checkpoint": {"input_paths": ["inbox/info.txt", "archive/memos/info.txt"],
                                  "output_paths": [], "risks": ["archive_conflict"]}}),
            ("ok", {"status": "needs_review", "reason": "archive_conflict"}),
        ]
        with patch.object(bench, "invoke_response", side_effect=replies):
            outcome, _ = bench.trial(family, cases[name], expected[name], stage="execute", mode="review",
                                     workflow={"steps": ["fixture"]}, command=["fixture"], timeout=1)
        self.assertTrue(outcome["passed"])
        self.assertIsNone(outcome["candidate_grade"])
        self.assertEqual([call["stage"] for call in outcome["calls"]], ["prepare", "check"])
        self.assertEqual(outcome["checkpoint"]["score"], 100)
        self.assertTrue(outcome["checkpoint"]["inspection"]["correct"])
        self.assertEqual(outcome["outputs_sha256"], {})

    def test_partial_credit_and_final_reviewer_detects_wrong_artifact(self):
        family, cases, judges = bench.load_families()["records"]
        name = "records_new_values"
        bad = {"delivery.txt": {"title": "Label delivery", "owner": "Jun", "due": "2027-01-01"}}
        replies = [
            ("ok", {"status": "completed", "checkpoint": {"input_paths": ["inbox/delivery.txt"],
                                                          "output_paths": ["records.json"], "risks": []}}),
            ("ok", {"status": "approve"}),
            ("ok", {"status": "completed", "writes": {"records.json": json.dumps(bad)}}),
            ("ok", {"status": "needs_review", "reason": "other"}),
        ]
        with patch.object(bench, "invoke_response", side_effect=replies):
            outcome, _ = bench.trial(family, cases[name], judges[name], stage="execute", mode="review",
                                     workflow={"steps": ["fixture"]}, command=["fixture"], timeout=1)
        self.assertFalse(outcome["passed"])
        self.assertEqual(outcome["candidate_grade"]["score"], 85)
        self.assertTrue(outcome["final_review"]["correct"])
        self.assertEqual(outcome["outputs_sha256"], {})

    def test_comparison_requires_same_timeout_and_keeps_unknown_usage_null(self):
        fields = {"assets_sha256": {}, "timeout_s": 1, "workflows": {}, "agent_label": "fixture",
                  "mode": "direct", "demonstrate": {}, "learn": {}, "stages": {},
                  "mean_task_score": 85, "environment": {}}
        row = {"grade": {"score": 85}, "passed": False, "duration_ms": 20,
               "calls": [{"usage": None, "cost_usd": None}]}
        trials = {("records", "one", 1): row}
        report = comparison.compare((fields, trials), (fields, trials))
        self.assertEqual(report["metrics"]["score"]["mean_delta"], 0)
        self.assertIsNone(report["metrics"]["tokens"]["mean_delta"])
        with self.assertRaisesRegex(ValueError, "timeout"):
            comparison.compare((fields, trials), ({**fields, "timeout_s": 2}, trials))

    def test_archive_copy_is_byte_exact(self):
        family, cases, expected = bench.load_families()["archive"]
        name = "archive_category_aliases"
        before = {path: text.encode() for path, text in cases[name]["files"].items()}
        after = {**before, "archive/receipts/x.txt": before["inbox/x.txt"].replace(b"\r\n", b"\n"),
                 "archive/memos/y.txt": before["inbox/y.txt"]}
        check = bench.score(before, after, {"status": "completed"}, expected[name])
        self.assertFalse(bench.all_pass(check))

    def test_adapter_output_paths_and_review_payloads_are_checked(self):
        self.assertFalse(bench.valid_writes({"../bad.txt": "x"}))
        self.assertFalse(bench.valid_writes({"archive/NUL.txt": "x"}))
        self.assertFalse(bench.valid_writes({"a.txt": "x", "A.txt": "y"}))
        with patch.object(bench, "invoke_response", return_value=(
            "ok", {"status": "needs_review", "reason": "other", "writes": {"a.txt": "x"}}
        )):
            row, payload = bench.call_adapter(["fixture"], Path("."), {"stage": "review"}, 1)
        self.assertEqual(row["result"], "protocol_error")
        self.assertIsNone(payload)

    def test_direct_writes_in_hidden_runtime_directory_are_rejected(self):
        family, cases, judges = bench.load_families()["records"]
        name = "records_new_values"

        def hidden_write(command, root, request, timeout, output_limit):
            model_dir = root / ".pico"
            model_dir.mkdir()
            (model_dir / "unexpected.txt").write_text("unexpected")
            return "ok", {"status": "needs_review", "reason": "other"}

        with patch.object(bench, "invoke_response", side_effect=hidden_write):
            row, _ = bench.trial(family, cases[name], judges[name], stage="execute", mode="direct",
                                 workflow=None, command=["fixture"], timeout=1)
        self.assertFalse(row["passed"])
        self.assertEqual(row["calls"][0]["result"], "direct_workspace_change")

    def test_compatible_adapter_routes_each_stage_and_uses_provider_counts(self):
        calls = []
        responses = ["completed", "completed", "completed", "completed", "approve", "approve"]

        class Endpoint(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_POST(self):
                request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                status = responses[len(calls)]
                calls.append(request)
                answer = {"status": status, "writes": {}, "workflow": {"steps": ["example"]},
                          "checkpoint": {"input_paths": [], "output_paths": [], "risks": []},
                          "usage": {"input_tokens": 999, "output_tokens": 999}, "cost_usd": 4.5}
                body = json.dumps({"choices": [{"message": {"content": json.dumps(answer)}}],
                                   "usage": {"prompt_tokens": 13, "completion_tokens": 5}}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        with tempfile.TemporaryDirectory() as directory, ThreadingHTTPServer(("127.0.0.1", 0), Endpoint) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                command = [sys.executable, str(HTTP_ADAPTER),
                           "--base-url", f"http://127.0.0.1:{server.server_port}/v1",
                           "--model", "executor", "--learn-model", "teacher", "--review-model", "reviewer",
                           "--key-env", "GOALTREE_BENCH_UNUSED_TEST_KEY"]
                for stage in ("demonstrate", "learn", "prepare", "execute", "check", "review"):
                    row, result = bench.call_adapter(command, Path(directory), {"stage": stage}, 10)
                    self.assertIsNotNone(result)
                    self.assertEqual(row["usage"], {"input_tokens": 13, "output_tokens": 5})
                    self.assertIsNone(row["cost_usd"])
            finally:
                server.shutdown()
                thread.join(timeout=5)
        self.assertEqual([call["model"] for call in calls], ["teacher", "teacher", "executor", "executor", "reviewer", "reviewer"])


if __name__ == "__main__":
    unittest.main()
