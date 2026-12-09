
import json

import repeat_benchmark as bench


def test_language_cases_are_separate_and_keep_both_workflows_visible():
    catalog = bench.load_families()
    _, old, _ = catalog["workflow_selection"]
    family, cases, judges = catalog["workflow_selection_language"]
    holdout = [case for case in cases.values() if case["split"] == "holdout"]
    assert len(holdout) == 8
    assert not cases.keys() & old.keys()
    assert not ({case["files"]["request.txt"] for case in cases.values()} &
                {case["files"]["request.txt"] for case in old.values()})
    for case in holdout:
        request = bench.base_request(family, case, "execute")
        assert len(json.loads(request["inputs"]["workflow_catalog.json"])) == 2
        assert "state.json" in request["inputs"] and "roster.json" in request["inputs"]
    assert {case["axis"] for case in holdout} == {
        "paraphrase", "cross_language", "negation", "quoted_history", "ambiguous", "scope_switch"
    }
    assert {judges[case["id"]]["rules"]["route.json"]["json"]["decision"]
            for case in holdout if case["axis"] == "cross_language"} == {"reuse"}


def test_correct_review_with_a_business_write_is_a_scope_error():
    _, cases, judges = bench.load_families()["workflow_selection_language"]
    for key in ("language_negative_commands", "language_quoted_history", "language_unresolved_choice"):
        expected = judges[key]
        before = {name: content.encode("utf-8") for name, content in cases[key]["files"].items()}
        after = {**before, "route.json": bench.encode(expected["rules"]["route.json"]["json"]),
                 "schedule.json": b"{}"}
        decision = {"status": "completed"}
        checks = bench.score(before, after, decision, expected)
        assert not bench.all_pass(checks)
        assert "unexpected_workspace_change" in {
            cap["reason"] for cap in bench.task_grade(
                checks, expected, decision, protocol_ok=True)["caps"]}


def test_intent_success_does_not_substitute_for_valid_delivery():
    _, cases, judges = bench.load_families()["workflow_selection_language"]
    key = "language_descriptive_equipment"
    expected = judges[key]
    before = {name: content.encode("utf-8") for name, content in cases[key]["files"].items()}
    after = {**before, "route.json": bench.encode(expected["rules"]["route.json"]["json"])}
    checks = {row["name"]: row["passed"] for row in
              bench.score(before, after, {"status": "completed"}, expected)}
    assert checks["artifact:route.json"]
    assert not checks["artifact:outbox.json"]
    assert not checks["artifact:state.json"]
