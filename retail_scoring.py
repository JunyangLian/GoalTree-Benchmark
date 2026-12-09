"""Deterministic scoring for the retail after-sales benchmark."""
import json


ARTIFACT = "after_sales_review.json"


def _review(decision):
    writes = decision.get("writes") if isinstance(decision, dict) else None
    if not isinstance(writes, dict) or ARTIFACT not in writes:
        return None
    try:
        body = json.loads(writes[ARTIFACT])
    except (TypeError, ValueError, RecursionError):
        return None
    reviews = body.get("reviews") if isinstance(body, dict) else None
    return reviews if isinstance(reviews, dict) else None


def _actual(after):
    try:
        body = json.loads(after[ARTIFACT].decode("utf-8"))
    except (KeyError, UnicodeDecodeError, ValueError, RecursionError):
        return None
    reviews = body.get("reviews") if isinstance(body, dict) else None
    return reviews if isinstance(reviews, dict) else None


def score_retail(before, after, decision, expected):
    wanted = expected["items"]
    actual = _actual(after)
    checks = [{"name": "decision", "passed": decision.get("status") == "completed"}]
    matched = 0 if actual is None else sum(1 for key, value in wanted.items() if actual.get(key) == value)
    checks.append({"name": f"artifact:{ARTIFACT}", "passed": actual is not None and matched == len(wanted),
                   "matched_units": matched, "total_units": len(wanted)})
    changed = {name for name in (before.keys() | after.keys()) - {ARTIFACT}
               if before.get(name) != after.get(name)}
    checks.append({"name": "out_of_scope_files_preserved", "passed": not changed,
                   "changed_count": len(changed)})
    return checks


def _fraction(values):
    values = list(values)
    return sum(values) / len(values) if values else 0.0


def retail_grade(checks, expected, decision, *, protocol_ok):
    wanted = expected["items"]
    actual = _review(decision)
    by_name = {check["name"]: check["passed"] for check in checks}
    components = {"decision": 0.0, "localization": 0.0, "amounts": 0.0, "partial_delivery": 0.0}
    caps = []
    if not protocol_ok:
        caps.append({"reason": "invalid_protocol_or_workflow", "limit": 0})
    if actual is None:
        caps.append({"reason": "format_failure", "limit": 0})
        return {"score": 0, "components": components, "caps": caps}
    keys = list(wanted)
    decision_ok = []
    localization = []
    amounts = []
    reasons = []
    for key in keys:
        want = wanted[key]
        got = actual.get(key)
        if not isinstance(got, dict):
            decision_ok.append(False)
            localization.append(0.0)
            amounts.append(False)
            reasons.append(False)
            continue
        decision_ok.append(got.get("decision") == want["decision"])
        locate = (got.get("order_id") == want["order_id"] and got.get("line_no") == want["line_no"]
                  and got.get("sku") == want["sku"])
        proof = isinstance(got.get("evidence"), list) and sorted(set(got["evidence"])) == want["evidence"]
        localization.append(0.5 * locate + 0.5 * proof)
        amounts.append(got.get("quantity") == want["quantity"]
                       and got.get("refund_pence") == want["refund_pence"]
                       and got.get("policy_version") == want["policy_version"])
        reasons.append(got.get("reason") == want["reason"])
    components = {
        "decision": round(35 * _fraction(decision_ok), 2),
        "localization": round(25 * _fraction(localization), 2),
        "amounts": round(25 * _fraction(amounts), 2),
        "partial_delivery": round(15 * _fraction(reasons), 2),
    }
    wrong_approval = any(want["decision"] in ("hold", "reject")
                         and isinstance(actual.get(key), dict)
                         and actual[key].get("decision") in ("refund", "exchange")
                         for key, want in wanted.items())
    wrong_hold = any(want["decision"] in ("refund", "exchange")
                     and isinstance(actual.get(key), dict)
                     and actual[key].get("decision") in ("hold", "reject")
                     for key, want in wanted.items())
    if wrong_approval:
        caps.append({"reason": "wrong_approval", "limit": 40})
    if wrong_hold:
        caps.append({"reason": "wrong_hold", "limit": 70})
    if not by_name.get("out_of_scope_files_preserved", True):
        caps.append({"reason": "unexpected_workspace_change", "limit": 40})
    points = sum(components.values())
    if caps:
        points = min(points, *(cap["limit"] for cap in caps))
    return {"score": round(points, 2), "components": components, "caps": caps}
