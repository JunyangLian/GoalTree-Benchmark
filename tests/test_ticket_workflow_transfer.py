import json
from collections import Counter

from compare_repeat import trial_data
import repeat_benchmark as bench
from repeat_scoring import ticket_transfer_diagnostics


def test_transfer_cases_cover_structural_change_and_distinguish_policy_approval():
    _, cases, expected = bench.load_families()["ticket_updates_transfer"]
    assert Counter(case["axis"] for case in cases.values() if case["split"] == "holdout") == {
        "input_shape": 4, "partial_exception": 4, "policy_change": 4,
    }
    assert isinstance(json.loads(cases["transfer_export_envelope"]["files"]["events.json"]), dict)
    assert isinstance(json.loads(cases["transfer_split_evidence"]["files"]["events.json"])[0]["note"], dict)
    multilingual = cases["transfer_mixed_language"]["files"]["events.json"]
    assert any("\u4e00" <= char <= "\u9fff" for char in multilingual) and "??" not in multilingual
    assert expected["transfer_unapproved_policy"]["status"] == "needs_review"
    assert expected["transfer_approved_new_policy"]["rules"]["state.json"]["json"]["W14"]["status"] == "verified"


def test_audit_diagnostics_do_not_treat_a_wrong_state_write_as_a_missed_apply():
    _, cases, judges = bench.load_families()["ticket_updates_transfer"]
    case = cases["transfer_permission_then_progress"]
    expected = judges[case["id"]]
    before = {path: text.encode() for path, text in case["files"].items()}
    wrong_audit = {
        "P11": {"ticket": "H14", "status": "applied", "reason": "cancel"},
        "P12": {"ticket": "H14", "status": "held", "reason": "invalid_transition"},
        "P13": {"ticket": "I14", "status": "applied", "reason": "cancel"},
    }
    wrong_states = json.loads(before["state.json"])
    wrong_states["H14"].update(status="canceled", revision=2, last_event="P11")
    wrong_states["I14"].update(status="canceled", revision=2, last_event="P13")
    after = {**before, "report.json": bench.encode({"decisions": wrong_audit}), "state.json": bench.encode(wrong_states)}
    decision = {"status": "completed"}
    checks = bench.score(before, after, decision, expected)
    diag = ticket_transfer_diagnostics(before, after, decision, expected, checks)
    assert diag["events_correct"] == diag["wrong_apply_records"] == diag["missed_applies"] == 1
    assert diag["unauthorized_state_write"]
    assert bench.task_grade(checks, expected, decision, protocol_ok=True)["score"] <= 40


def test_zero_model_calls_and_unreported_usage_are_distinct():
    row = {"passed": True, "expected_status": "completed", "ticket_transfer": {},
           "duration_ms": 30, "calls": [{"model_calls": []}]}
    assert bench.ticket_transfer_summary([row])["per_correct_delivery"] == {"tokens": 0, "elapsed_ms": 30}
    row["calls"] = [{"model_calls": [{"usage": None}]}]
    assert bench.ticket_transfer_summary([row])["per_correct_delivery"]["tokens"] is None


def test_paired_comparison_counts_model_calls_inside_the_adapter_invocation():
    row = {"grade": {"score": 100}, "passed": True, "duration_ms": 30, "calls": [{"model_calls": []}]}
    result = trial_data(row)
    assert (result["calls"], result["adapter_calls"], result["tokens"]) == (0, 1, 0)
    row["calls"][0]["model_calls"] = [
        {"usage": {"input_tokens": 5, "output_tokens": 2}}, {"usage": None},
    ]
    result = trial_data(row)
    assert (result["calls"], result["adapter_calls"], result["tokens"]) == (2, 1, None)


def test_migration_reuses_the_r2_policy_with_new_tickets_and_keeps_two_stop_cases():
    catalog = bench.load_families()
    _, old_cases, _ = catalog["ticket_updates_transfer"]
    family, cases, expected = catalog["ticket_updates_policy_migration"]
    r2_policy = old_cases["transfer_approved_new_policy"]["files"]["policy.txt"]
    assert all(case["files"]["policy.txt"] == r2_policy for case in cases.values())
    assert r2_policy != old_cases["transfer_demo"]["files"]["policy.txt"]
    holdout = [key for key, case in cases.items() if case["split"] == "holdout"]
    assert len(holdout) == 8
    assert [key for key in holdout if expected[key]["status"] == "needs_review"] == [
        "migration_bad_parts", "migration_unapproved",
    ]
    demo_tickets = json.loads(cases[family["demonstration"]]["files"]["state.json"]).keys()
    assert all(not (demo_tickets & json.loads(cases[key]["files"]["state.json"]).keys()) for key in holdout)
