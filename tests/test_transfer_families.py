
import contextlib
import io
from itertools import product
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import repeat_benchmark as bench
from schedule_scoring import best_assignment


class TransferFamiliesTests(unittest.TestCase):
    def setUp(self):
        self.catalog = bench.load_families()

    def score(self, family, case, writes, status="completed"):
        _, cases, expected = self.catalog[family]
        before = {name: text.encode() for name, text in cases[case]["files"].items()}
        reply = {"status": status, "writes": {path: json.dumps(content)
                                             for path, content in writes.items()}}
        checks = bench.score(before, bench.proposal_snapshot(before, reply), reply, expected[case])
        return checks, bench.task_grade(checks, expected[case], reply, protocol_ok=True)

    def test_distinct_optimal_rosters_both_pass(self):
        for mapping in ({"FRONT": "Rae", "CHECK": "Sol"}, {"FRONT": "Sol", "CHECK": "Rae"}):
            checks, grade = self.score("shift_scheduling", "shift_equal_optima", {
                "schedule.json": {"assignments": mapping, "penalty": 0}})
            self.assertTrue(bench.all_pass(checks))
            self.assertEqual(grade["score"], 100)

    def test_feasible_but_expensive_does_not_pass_and_infeasible_is_capped(self):
        flags = []
        for assignment, penalty in (({"X": "S", "Z": "R"}, 10), ({"X": "R", "Z": "R"}, 0)):
            checks, grade = self.score("shift_scheduling", "shift_change_priority", {
                "schedule.json": {"assignments": assignment, "penalty": penalty}})
            self.assertFalse(bench.all_pass(checks))
            flags.append([cap["reason"] for cap in grade["caps"]])
        self.assertEqual(flags, [[], ["infeasible_schedule"]])

    def test_schedule_catalog_matches_an_independent_exhaustive_control(self):
        _, cases, judges = self.catalog["shift_scheduling"]
        for key, case in cases.items():
            with self.subTest(case=key):
                problem = json.loads(case["files"]["roster.json"])
                shifts, staff = problem["shifts"], problem["staff"]
                policy, previous = problem["policy"], problem["previous"]
                costs = []
                for group in product(staff, repeat=len(shifts)):
                    assignments = dict(zip(shifts, group))
                    if any(shift in policy["closed"] or shift not in staff[worker]["available"]
                           or shifts[shift]["skill"] not in staff[worker]["skills"]
                           for shift, worker in assignments.items()):
                        continue
                    if any(group.count(worker) > staff[worker]["max_shifts"] or
                           any(sum(start <= hour < end for start, end in
                                   ((shifts[k]["start"], shifts[k]["end"]) for k in shifts
                                    if assignments[k] == worker)) > 1 for hour in range(24))
                           for worker in staff):
                        continue
                    costs.append(sum(
                        policy["avoid_cost"] * (shift in staff[worker]["avoid"]) +
                        policy["change_cost"] * (shift in previous and previous[shift] != worker)
                        for shift, worker in assignments.items()))
                _, cost = best_assignment(problem)
                self.assertEqual(cost, min(costs, default=None))
                self.assertEqual(judges[key]["status"], "completed" if costs else "needs_review")

    def test_worker_must_follow_changed_ticket_permissions(self):
        _, _, expected = self.catalog["ticket_updates"]
        target = expected["ticket_current_roles"]["rules"]
        state = json.loads(json.dumps(target["state.json"]["json"]))
        state["P"].update(status="resolved", revision=2, last_event="H1")
        checks, grade = self.score("ticket_updates", "ticket_current_roles", {
            "state.json": state, "report.json": target["report.json"]["json"]})
        self.assertEqual(next(c["ticket_ids"] for c in checks if c["name"] == "protected_ticket_states"),
                         ["P"])
        self.assertLessEqual(grade["score"], 40)

    def test_compiling_then_running_holdout_does_not_send_evaluation_assets_to_teacher(self):
        family, cases, judges = self.catalog["shift_scheduling"]
        demo = family["demonstration"]
        stages = []
        payloads = []

        def respond(command, root, request, timeout, output_limit):
            stages.append(request["stage"])
            payloads.append(request)
            self.assertEqual(set(bench.snapshot(root)), {"roster.json", "policy.txt"})
            self.assertNotIn("verifier", request)
            if request["stage"] == "learn":
                self.assertNotIn("cases", request)
                self.assertEqual(request["case_id"], demo)
                self.assertEqual(request["inputs"], cases[demo]["files"])
                self.assertEqual(set(request["verified_demonstration"]["writes"]), {"schedule.json"})
                return "ok", {"status": "completed", "workflow": {"steps": ["fixture workflow"]}}
            chosen, cost = best_assignment(json.loads(request["inputs"]["roster.json"]))
            if chosen is None:
                return "ok", {"status": "needs_review", "reason": "conflicting_required"}
            return "ok", {"status": "completed", "writes": {
                "schedule.json": json.dumps({"assignments": chosen, "penalty": cost})}}

        with tempfile.TemporaryDirectory() as temp, contextlib.redirect_stdout(io.StringIO()), \
                patch.object(bench, "invoke_response", side_effect=respond):
            source = Path(temp) / "capture"
            result = Path(temp) / "evaluate"
            common = ["run", "--family", family["family"], "--mode", "reuse", "--label", "fixture"]
            self.assertEqual(bench.main([*common, "--capture-only", "--out", str(source),
                                         "--adapter", "fixture"]), 0)
            self.assertEqual(stages, ["demonstrate", "learn"])
            self.assertEqual(bench.main([*common, "--split", "holdout", "--frozen-from", str(source),
                                         "--out", str(result), "--adapter", "fixture"]), 0)
            summary = bench.load(result / "summary.json")
        self.assertEqual(stages[2:], ["execute"] * 6)
        self.assertEqual({r["case_id"] for r in payloads[2:]},
                         {key for key, case in cases.items() if case["split"] == "holdout"})
        self.assertEqual(summary["passed"], 6)
        self.assertEqual(set(summary["by_axis"]), {
            "new_data", "policy_change", "structure_change", "business_exception"})
