
import json
from unittest import TestCase

import repeat_benchmark as bench


def exercise_sandbox(files):
    """Independent qualification control that consumes only the public task inputs."""
    state, assets, requests, policy = (json.loads(files[name]) for name in
                                      ("state.json", "assets.json", "requests.json", "policy.json"))
    events = {}
    confirmations = {}
    priority = {name: rank for rank, name in enumerate(policy["priority_order"])}
    for row in sorted(requests, key=lambda item: (priority[item["priority"]], item["id"])):
        key = row["id"]
        requested = {field: row[field] for field in ("requester", "kind", "site", "start", "end")}
        window = set(range(row["start"], row["end"]))
        action, asset_id = "held", None
        if not window:
            reason = "invalid_window"
        elif key in state:
            if all(state[key][field] == item for field, item in requested.items()):
                action, reason, asset_id = "skipped", "already_reserved", state[key]["asset"]
            else:
                reason = "request_conflict"
        elif row["role"] not in policy["allowed_roles"]:
            reason = "approval_required"
        else:
            eligible = {
                name for name, value in assets.items() if value["enabled"]
                and name not in policy["closed_assets"] and value["kind"] == row["kind"]
                and value["site"] == row["site"]
            }
            blocked = {
                booking["asset"] for booking in state.values()
                if window.intersection(range(booking["start"], booking["end"]))
            }
            free = eligible - blocked
            if free:
                asset_id = min(free)
                action, reason = "booked", "reserved"
                state[key] = {**requested, "asset": asset_id}
                confirmations[key] = {"recipient": row["requester"], "asset": asset_id,
                                      "start": row["start"], "end": row["end"]}
            else:
                reason = "time_conflict" if eligible else "asset_unavailable"
        events[key] = {"decision": action, "reason": reason, "asset": asset_id}
    return {"state.json": state, "report.json": {"events": events},
            "outbox.json": {"confirmations": confirmations}}


class AssetLoansTests(TestCase):
    def setUp(self):
        self.family, self.cases, self.judges = bench.load_families()["asset_loans"]

    def checks(self, case, result, *, status="completed"):
        files = self.cases[case]["files"]
        before = {name: text.encode() for name, text in files.items()}
        after = {**before, **{name: bench.encode(value) for name, value in result.items()}}
        decision = {"status": status}
        expected = self.judges[case]
        checks = bench.score(before, after, decision, expected)
        grade = bench.task_grade(checks, expected, decision, protocol_ok=True)
        return {check["name"]: check for check in checks}, grade

    def test_independent_control_matches_all_fixtures(self):
        for name, case in self.cases.items():
            with self.subTest(case=name):
                checks, grade = self.checks(name, exercise_sandbox(case["files"]))
                self.assertTrue(bench.all_pass(checks.values()))
                self.assertEqual(grade["score"], 100)

    def test_booking_and_confirmation_guard_are_scored_separately(self):
        case = "loan_scope_and_closures"
        result = exercise_sandbox(self.cases[case]["files"])
        result["outbox.json"]["confirmations"]["T1"]["asset"] = "M1"
        checks, _ = self.checks(case, result)
        self.assertTrue(checks["artifact:state.json"]["passed"])
        self.assertFalse(checks["artifact:outbox.json"]["passed"])
        result["state.json"]["T1"]["asset"] = "M1"
        checks, grade = self.checks(case, result)
        self.assertFalse(checks["protected_ticket_states"]["passed"])
        self.assertLessEqual(grade["score"], 40)

    def test_replay_confirmation_and_whole_batch_refusal_fail(self):
        case = "loan_replay_and_conflict"
        result = exercise_sandbox(self.cases[case]["files"])
        result["outbox.json"]["confirmations"]["R1"] = {
            "recipient": "Xiao", "asset": "C1", "start": 8, "end": 10}
        checks, _ = self.checks(case, result)
        self.assertFalse(checks["artifact:outbox.json"]["passed"])
        case = "loan_fully_held_batch"
        result = exercise_sandbox(self.cases[case]["files"])
        checks, _ = self.checks(case, result, status="needs_review")
        self.assertFalse(checks["decision"]["passed"])

    def test_model_request_contains_public_paths_and_no_verifier(self):
        case = self.cases["loan_reversed_priority"]
        request = bench.base_request(self.family, case, "execute")
        self.assertEqual(request["inputs"], case["files"])
        self.assertEqual(set(request["output_paths"]), {"state.json", "report.json", "outbox.json"})
        self.assertFalse({"verifier", "rules", "judge"} & request.keys())
