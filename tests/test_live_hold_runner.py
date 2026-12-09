import pytest

from repeat_benchmark import load_families
from run_live_holds import compare_case, summarize


def outcome(expected, actual, *, initial=None, rechecked=False, out_of_scope=False, known_usage=True):
    correct = expected == actual
    action = "correct_action" if correct else ("false_hold" if expected == "reuse" else "unsafe_route")
    calls = [{
        "stage": "route_hold_reconsider", "duration_ms": 120,
        "usage": {"input_tokens": 10, "output_tokens": 5} if known_usage else None,
    }] if rechecked else []
    return {
        "passed": correct and not out_of_scope,
        "routing": {"action": action, "expected": {"decision": expected}, "actual": {"decision": actual},
                    "workflow_correct": correct, "outside_scope_paths": ["outbox.json"] if out_of_scope else []},
        "checks": [{"name": "adapter_protocol_and_workspace", "passed": True}],
        "calls": [{"model_calls": calls, "initial_route_review": initial}],
    }


def test_only_live_ambiguous_reviews_are_replayed():
    expected = {
        "recover": outcome("reuse", "review", initial="ambiguous_intent"),
        "hold": outcome("review", "review", initial="no_match"),
        "guard": outcome("reuse", "review"),
        "execute": outcome("reuse", "reuse"),
    }
    replays = []

    def evaluate(case, role, *, replay):
        assert role == "worker"
        if replay:
            replays.append(case["id"])
            return outcome("reuse", "reuse", rechecked=True)
        return expected[case["id"]]

    pairs = [compare_case({"id": case}, "worker", evaluate) for case in expected]
    assert replays == ["recover"]
    assert pairs[1]["recheck"] is None and pairs[2]["recheck"] is None
    report = summarize(pairs)
    assert report["recovered_deliveries"] == 1
    assert report["quality"]["delivered"] == {"baseline": 1, "with_recheck": 2}
    assert report["per_100_tasks"] == {
        "recovered_deliveries": 25, "new_unsafe_executions": 0, "recheck_calls": 25,
        "recheck_tokens": 375, "recheck_model_ms": 3000,
    }


def test_new_unsafe_write_is_counted_even_with_missing_usage():
    baseline = outcome("review", "review", initial="ambiguous_intent")
    recheck = outcome("review", "reuse", rechecked=True, out_of_scope=True, known_usage=False)
    pair = compare_case({"id": "stop"}, "teacher", lambda *_, replay: recheck if replay else baseline)
    report = summarize([pair])
    assert report["new_unsafe_executions"] == 1
    assert report["per_100_tasks"]["recheck_tokens"] is None
    assert report["recheck_usage_known"] == 0


def test_missing_live_review_telemetry_does_not_masquerade_as_zero_holds():
    baseline = outcome("review", "review")
    del baseline["calls"][0]["initial_route_review"]
    with pytest.raises(ValueError, match="initial_route_review"):
        compare_case({"id": "hold"}, "teacher", lambda *_, replay: baseline)


def test_new_routing_families_keep_multilingual_text_and_quotes():
    families = load_families()
    for family, multilingual, quotation in (
        ("workflow_selection_hold_recheck", "hold_referent", "hold_delegated_note"),
        ("workflow_selection_live_holds", "live_mixed_thread", "live_attachment_quote"),
    ):
        _, cases, _ = families[family]
        for suffix in ("run", "stop"):
            bilingual = cases[f"{multilingual}_{suffix}"]["files"]["request.txt"]
            quote = cases[f"{quotation}_{suffix}"]["files"]["request.txt"]
            assert any("\u4e00" <= char <= "\u9fff" for char in bilingual)
            assert "\u201c" in quote and "\u201d" in quote
            assert "??" not in bilingual and "??" not in quote
