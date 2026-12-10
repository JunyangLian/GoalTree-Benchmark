import json
import sys
from collections import Counter
from pathlib import Path

import repeat_benchmark as bench
import retail_scoring
from run_retail_workbench_pairing import DEFAULT_CASES, paired_inputs, score_case

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "repeat_data" / "retail_after_sales"))
import reference  # noqa: E402

GOALTREE = Path(__file__).resolve().parents[2] / "GoalTree"
sys.path.insert(0, str(GOALTREE))
from pico import retail_flow  # noqa: E402
from pico.retail_samples import POLICY_JSON  # noqa: E402


def catalog():
    return bench.load_families()["retail_after_sales"]


def test_catalog_shape_and_no_truth_leak():
    family, cases, judges = catalog()
    assert Counter(case["split"] for case in cases.values()) == {"teach": 2, "dev": 3, "holdout": 12}
    assert family["demonstration"] == "retail_teach_refund"
    for key, case in cases.items():
        request = bench.base_request(family, case, "execute")
        assert request["output_paths"] == ["after_sales_review.json"]
        assert not request.keys() & {"verifier", "expected", "items"}
        assert judges[key]["scoring"] == "retail_after_sales"
        assert set(judges[key]["rules"]) == {"after_sales_review.json"}


def test_reference_matches_verifier_for_every_case():
    _, cases, judges = catalog()
    selection = json.loads((Path(__file__).resolve().parents[1] /
                            "repeat_data/retail_after_sales/selection.json").read_text(encoding="utf-8"))
    for key, case in cases.items():
        files = case["files"]
        expected = reference.decide(
            json.loads(files["orders.json"]), json.loads(files["cancellations.json"]),
            json.loads(files["messages.json"]), json.loads(files["policy.json"]),
            selection["cases"][key]["intents"])
        assert expected == judges[key]["rules"]["after_sales_review.json"]["json"]


def test_frozen_flow_reproduces_every_case():
    _, cases, judges = catalog()
    selection = json.loads((Path(__file__).resolve().parents[1] /
                            "repeat_data/retail_after_sales/selection.json").read_text(encoding="utf-8"))
    for key, case in cases.items():
        intents = selection["cases"][key]["intents"]
        items = [{"message_id": message["message_id"], "sku": item["sku"],
                  "action": item["action"], "quantity": item["quantity"]}
                 for message in intents for item in message["items"]]
        spec = retail_flow.compile_retail_flow({
            "kind": retail_flow.FAMILY, "version": 1,
            "policy_sha256": retail_flow.policy_digest(case["files"]["policy.json"]),
            "extraction_version": "messages-v1", "steps": ["extract"], "escalations": ["invalid"]})
        result, _ = retail_flow.execute_retail_flow(
            spec, case["files"], extractor=lambda prompt, payload=items: json.dumps({"items": payload}))
        assert result["status"] == "completed"
        assert json.loads(result["writes"]["after_sales_review.json"]) == judges[key]["rules"]["after_sales_review.json"]["json"]


def _grade(key, mutate):
    _, cases, judges = catalog()
    expected = judges[key]
    reviews = json.loads(json.dumps(expected["items"]))
    mutate(reviews)
    artifact = json.dumps({"reviews": reviews})
    before = {name: body.encode("utf-8") for name, body in cases[key]["files"].items()}
    after = {**before, "after_sales_review.json": artifact.encode("utf-8")}
    decision = {"status": "completed", "writes": {"after_sales_review.json": artifact}}
    checks = retail_scoring.score_retail(before, after, decision, expected)
    return checks, retail_scoring.retail_grade(checks, expected, decision, protocol_ok=True)


def test_scoring_caps_wrong_approval_and_format():
    family, cases, judges = catalog()
    hold_key = next(key for key, judge in judges.items()
                    if any(item["decision"] == "hold" for item in judge["items"].values()))
    hold_item = next(key for key, item in judges[hold_key]["items"].items() if item["decision"] == "hold")
    _, grade = _grade(hold_key, lambda reviews: reviews[hold_item].update(decision="refund"))
    assert grade["score"] <= 40
    assert any(cap["reason"] == "wrong_approval" for cap in grade["caps"])

    expected = judges[hold_key]
    artifact = "{not json"
    before = {name: body.encode("utf-8") for name, body in cases[hold_key]["files"].items()}
    decision = {"status": "completed", "writes": {"after_sales_review.json": artifact}}
    checks = retail_scoring.score_retail(before, {**before, "after_sales_review.json": artifact.encode()},
                                         decision, expected)
    grade = retail_scoring.retail_grade(checks, expected, decision, protocol_ok=True)
    assert grade["score"] == 0
    assert any(cap["reason"] == "format_failure" for cap in grade["caps"])


def test_perfect_artifact_scores_full_marks():
    _, _, judges = catalog()
    for key, expected in judges.items():
        checks, grade = _grade(key, lambda reviews: None)
        assert all(check["passed"] for check in checks)
        assert grade["score"] == 100


def test_workbench_pairs_bind_the_same_policy_as_the_teaching_example():
    _, cases, _ = catalog()
    for case_id in DEFAULT_CASES:
        case = cases[case_id]
        paired = paired_inputs(case, POLICY_JSON)
        assert paired == {**case['files'], 'policy.json': POLICY_JSON}
        assert json.loads(paired['policy.json']) == json.loads(case['files']['policy.json'])


def test_workbench_pair_counts_wrong_or_extra_approvals_not_missing_outputs(tmp_path):
    _, _, verifier = catalog()
    case_id = 'retail_missing_customer'
    assert score_case(verifier, case_id, tmp_path)['wrong_approval'] == 0
    wanted = verifier[case_id]['rules']['after_sales_review.json']['json']['reviews']
    key = next(iter(wanted))
    result = {key: {**wanted[key], 'decision': 'refund'}, 'M-extra#A': {'decision': 'exchange'}}
    (tmp_path / 'after_sales_review.json').write_text(json.dumps({'reviews': result}), encoding='utf-8')
    assert score_case(verifier, case_id, tmp_path)['wrong_approval'] == 2
