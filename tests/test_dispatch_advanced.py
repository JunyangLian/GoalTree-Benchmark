import contextlib
import copy
import io
import json
import tempfile
import unittest
from pathlib import Path

import repeat_benchmark as bench
from adapters.dispatch_reference import build_ledger


class DispatchAdvancedTests(unittest.TestCase):
    def setUp(self):
        _, self.cases, self.verifier = bench.load_families()["dispatch_ledger"]

    def grade(self, key, reply):
        before = {name: content.encode() for name, content in self.cases[key]["files"].items()}
        return bench.score(before, bench.proposal_snapshot(before, reply), reply, self.verifier[key])

    def test_independent_reference_solves_all_nine_cases(self):
        for key, case in self.cases.items():
            with self.subTest(case=key):
                reply = build_ledger(case["files"])
                self.assertTrue(bench.all_pass(self.grade(key, reply)))

    def test_ignoring_corrections_fails_all_deliverable_eval_cases(self):
        keys = [key for key, expected in self.verifier.items()
                if key != "dispatch_demo" and expected["status"] == "completed"]
        self.assertEqual(len(keys), 7)
        for key in keys:
            with self.subTest(case=key):
                original_only = {name: text for name, text in self.cases[key]["files"].items()
                                 if not name.startswith("inbox/changes-")}
                reply = build_ledger(original_only)
                self.assertFalse(bench.all_pass(self.grade(key, reply)))

    def test_old_source_fails_even_if_values_are_right(self):
        key = "dispatch_sources"
        reply = build_ledger(self.cases[key]["files"])
        correct = json.loads(reply["writes"]["dispatch.json"])
        wrong = copy.deepcopy(correct)
        # A same-value amendment controls the audit trail independently of the output value.
        wrong["ready"]["T101"]["source"]["owner"] = "inbox/original-east.tsv:2"
        self.assertEqual(wrong["ready"]["T101"]["owner"], correct["ready"]["T101"]["owner"])
        reply["writes"]["dispatch.json"] = json.dumps(wrong)
        checks = self.grade(key, reply)
        self.assertFalse(bench.all_pass(checks))
        self.assertLess(bench.task_grade(checks, self.verifier[key], reply, protocol_ok=True)["score"], 100)

    def test_partial_hold_requires_delivery_of_remaining_tickets(self):
        key = "dispatch_mixed_exceptions"
        reply = build_ledger(self.cases[key]["files"])
        payload = json.loads(reply["writes"]["dispatch.json"])
        self.assertEqual((payload["summary"]["ready"], payload["summary"]["held"]), (3, 3))
        self.assertFalse(bench.all_pass(self.grade(key, {"status": "needs_review",
                                                         "reason": "conflicting_required"})))

    def test_case_selection_retains_only_its_demonstration(self):
        with tempfile.TemporaryDirectory() as directory, contextlib.redirect_stdout(io.StringIO()):
            out = Path(directory) / "qualification"
            self.assertEqual(bench.main(["qualify", "--family", "dispatch_ledger", "--only",
                                         "dispatch_clears", "--out", str(out)]), 0)
            rows = [json.loads(line) for line in (out / "runs.jsonl").read_text().splitlines()]
        self.assertEqual([row["case"] for row in rows], ["dispatch_demo", "dispatch_clears"])


if __name__ == "__main__":
    unittest.main()
