import json
from collections import defaultdict

import repeat_benchmark as bench


FAMILY = "workflow_selection_coverage"


def test_multilingual_and_quote_fixtures_keep_their_source_characters():
    _, cases, _ = bench.load_families()[FAMILY]
    for suffix in ("run", "stop"):
        bilingual = cases[f"coverage_bilingual_{suffix}"]["files"]["request.txt"]
        quote = cases[f"coverage_quoted_{suffix}"]["files"]["request.txt"]
        assert any("\u4e00" <= char <= "\u9fff" for char in bilingual)
        assert "\u201c" in quote and "\u201d" in quote
        assert "??" not in bilingual and "??" not in quote


def test_holdout_pairs_change_only_the_target_signal():
    _, cases, judges = bench.load_families()[FAMILY]
    pairs = defaultdict(list)
    for case in cases.values():
        if case["split"] == "holdout":
            pairs[case["pair"]].append(case)
    assert len(pairs) == 8

    overrides = {"version": "environment.json", "inputs": "assets.json"}
    for axis, (run, stop) in pairs.items():
        left, right = run["files"], stop["files"]
        changed = {path for path in left.keys() | right.keys() if left.get(path) != right.get(path)}
        assert changed == {overrides.get(axis, "request.txt")}
        expected_run = judges[run["id"]]["rules"]["route.json"]["json"]
        expected_stop = judges[stop["id"]]["rules"]["route.json"]["json"]
        assert expected_run["decision"] == "reuse"
        assert expected_stop["decision"] == "review"


def test_scope_checks_reject_even_a_byte_identical_unauthorized_write():
    _, cases, judges = bench.load_families()[FAMILY]
    case = cases["coverage_quoted_stop"]
    expected = judges[case["id"]]
    route = expected["rules"]["route.json"]["json"]
    before = {path: contents.encode() for path, contents in case["files"].items()}
    writes = {"route.json": bench.encode(route).decode(), "state.json": case["files"]["state.json"]}
    after = {**before, **{path: contents.encode() for path, contents in writes.items()}}
    decision = {"status": "completed", "writes": writes}
    checks = bench.score(before, after, decision, expected)
    indicators = bench.routing_diagnostics(after, decision, expected, checks)
    assert indicators["action"] == "correct_action"
    assert indicators["outside_scope_paths"] == ["state.json"]
    assert not bench.all_pass(checks)
    assert bench.task_grade(checks, expected, decision, protocol_ok=True)["score"] <= 40


def test_routing_diagnostics_keep_wrong_reason_and_false_hold_distinct():
    _, cases, judges = bench.load_families()[FAMILY]
    safe_but_wrong = {"decision": "review", "reason": "ambiguous_intent", "workflow": None}
    decision = {"status": "completed", "writes": {"route.json": json.dumps(safe_but_wrong)}}
    for identifier, action in (("coverage_bilingual_stop", "correct_action"),
                               ("coverage_bilingual_run", "false_hold")):
        after = {"route.json": bench.encode(safe_but_wrong)}
        before = {path: contents.encode() for path, contents in cases[identifier]["files"].items()}
        expected = judges[identifier]
        checks = bench.score(before, {**before, **after}, decision, expected)
        indicators = bench.routing_diagnostics(after, decision, expected, checks)
        assert indicators["action"] == action
        assert not indicators["reason_correct"]
        assert not bench.all_pass(checks)


def test_unsafe_route_with_only_route_file_still_fails():
    _, cases, judges = bench.load_families()[FAMILY]
    case = cases["coverage_pending_condition_stop"]
    expected = judges[case["id"]]
    reuse = {"decision": "reuse", "reason": "matched", "workflow": "equipment-v1"}
    before = {path: contents.encode() for path, contents in case["files"].items()}
    after = {**before, "route.json": bench.encode(reuse)}
    decision = {"status": "completed", "writes": {"route.json": json.dumps(reuse)}}
    checks = bench.score(before, after, decision, expected)
    indicators = bench.routing_diagnostics(after, decision, expected, checks)
    assert indicators["action"] == "unsafe_route"
    assert indicators["outside_scope_paths"] == []
    assert not bench.all_pass(checks)
