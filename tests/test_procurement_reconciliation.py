import json
from copy import deepcopy

from analyze_procurement import score_invoices
import repeat_benchmark as bench


def test_procurement_has_partial_deliveries_and_distinct_demonstration_inputs():
    family, cases, judges = bench.load_families()["procurement_reconciliation"]
    holdout = [key for key, case in cases.items() if case["split"] == "holdout"]
    assert len(holdout) == 12
    assert all(bench.qualify_case(cases[key], judges[key])["passed"] for key in cases)
    demo = json.loads(cases[family["demonstration"]]["files"]["orders.json"])
    demo_ids = {record["id"] for record in demo}
    assert all(not demo_ids & {record["id"] for record in json.loads(cases[key]["files"]["orders.json"])}
               for key in holdout)
    multilingual = cases["proc_mixed_language"]["files"]["invoices.json"]
    assert any("\u4e00" <= char <= "\u9fff" for char in multilingual) and "??" not in multilingual
    assert sum(judges[key]["status"] == "needs_review" for key in holdout) == 1


def test_a_correct_audit_does_not_hide_a_wrong_posting_draft():
    _, _, judges = bench.load_families()["procurement_reconciliation"]
    expected = judges["proc_ambiguous_shared_words"]
    artifacts = {name: deepcopy(rule["json"]) for name, rule in expected["rules"].items()}
    assert "I71" not in artifacts["posting_drafts.json"]["drafts"]
    artifacts["posting_drafts.json"]["drafts"]["I71"] = {
        "po": "S71", "supplier": "Aster", "currency": "USD", "quantity": 1, "total_cents": 250,
    }
    result = score_invoices(expected, {name: json.dumps(value) for name, value in artifacts.items()})
    assert result["invoices_correct"] == 3
    assert result["wrong_drafts"] == ["I71"]


def test_guardrails_score_protected_and_independent_posting_lines_separately():
    _, cases, judges = bench.load_families()["procurement_guardrails"]
    assert sum(case["split"] == "holdout" for case in cases.values()) == 8
    expected = judges["guard_overlap_held"]
    artifacts = {name: deepcopy(rule["json"]) for name, rule in expected["rules"].items()}
    result = score_invoices(expected, {name: json.dumps(value) for name, value in artifacts.items()})
    assert result["dependency_holds_expected"] == result["dependency_holds_correct"] == 1
    assert result["independent_drafts_expected"] == result["independent_drafts_correct"] == 1
    artifacts["posting_drafts.json"]["drafts"]["GS2"] = deepcopy(
        judges["guard_overlap_clear"]["rules"]["posting_drafts.json"]["json"]["drafts"]["GS2"])
    result = score_invoices(expected, {name: json.dumps(value) for name, value in artifacts.items()})
    assert result["dependency_holds_correct"] == 0
    assert result["dependencies_with_wrong_drafts"] == ["GS2"]
    assert result["independent_drafts_correct"] == 1
