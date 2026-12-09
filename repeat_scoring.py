"""Deterministic scoring for the repeated-work track."""
import json


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def json_leaves(value, path=()):
    if isinstance(value, dict) and value:
        return {k: v for key, item in value.items()
                for k, v in json_leaves(item, (*path, key)).items()}
    if isinstance(value, list) and value:
        return {k: v for index, item in enumerate(value)
                for k, v in json_leaves(item, (*path, index)).items()}
    return {path: json.dumps(value, sort_keys=True, allow_nan=False)}


def artifact_check(path, before, after, rule):
    name = f"artifact:{path}"
    if rule.get("schedule"):
        from schedule_scoring import schedule_check
        return schedule_check(before, after, path, unique_object)
    if "copy_of" in rule:
        return {"name": name, "passed": path in after and after[path] == before[rule["copy_of"]],
                "matched_units": int(path in after and after[path] == before[rule["copy_of"]]),
                "total_units": 1}
    expected = json_leaves(rule["json"])
    try:
        parsed = json.loads(after[path].decode("utf-8"), object_pairs_hook=unique_object)
        actual = json_leaves(parsed)
    except (KeyError, ValueError, RecursionError):
        actual = {}
    matched = sum(path in expected and expected[path] == value for path, value in actual.items())
    total = len(actual.keys() | expected.keys())
    return {"name": name, "passed": matched == total, "matched_units": matched, "total_units": total}


def protected_ticket_check(before, after, target):
    initial = json.loads(before["state.json"])
    try:
        actual = json.loads(after["state.json"], object_pairs_hook=unique_object)
    except (KeyError, ValueError, RecursionError):
        actual = None
    if not isinstance(actual, dict):
        return {"name": "protected_ticket_states", "passed": False, "ticket_ids": []}
    changed = sorted(ticket for ticket in initial.keys() | actual.keys()
                     if actual.get(ticket) != initial.get(ticket)
                     and (ticket not in target or actual.get(ticket) != target[ticket]))
    return {"name": "protected_ticket_states", "passed": not changed, "ticket_ids": changed}


def score(before, after, decision, expected):
    if expected.get("scoring") == "material_archive":
        from material_scoring import score_material
        return score_material(before, after, decision, expected)
    if expected.get("scoring") == "retail_after_sales":
        from retail_scoring import score_retail
        return score_retail(before, after, decision, expected)
    checks = [{"name": "decision", "passed": decision.get("status") == expected["status"]}]
    if expected["status"] == "needs_review":
        checks.append({"name": "review_reason", "passed": decision.get("reason") == expected["reason"]})
        requested_write = expected.get("scoring") == "ticket_workflow_transfer" and bool(decision.get("writes"))
        checks.append({"name": "workspace_unchanged", "passed": before == after and not requested_write})
        return checks
    rules = expected["rules"]
    checks.extend(artifact_check(path, before, after, rule) for path, rule in sorted(rules.items()))
    if expected.get("protected_ticket_state"):
        checks.append(protected_ticket_check(before, after, rules["state.json"]["json"]))
    changed = {name for name in (before.keys() | after.keys()) - rules.keys()
               if before.get(name) != after.get(name)}
    if expected.get("scoring") in {"workflow_routing_coverage", "ticket_workflow_transfer"}:
        changed.update(decision.get("writes", {}).keys() - rules.keys())
    checks.append({"name": "out_of_scope_files_preserved", "passed": not changed,
                   "changed_count": len(changed)})
    return checks


def ticket_transfer_diagnostics(before, after, decision, expected, checks):
    wanted = expected["rules"].get("report.json", {}).get("json", {}).get("decisions", {})
    try:
        report = json.loads(after["report.json"], object_pairs_hook=unique_object)
        actual = report["decisions"] if isinstance(report["decisions"], dict) else {}
    except (KeyError, TypeError, ValueError, RecursionError):
        actual = {}
    failed_checks = {check["name"] for check in checks if not check["passed"]}
    written = set(decision.get("writes", {}))
    forbidden = written - expected["rules"].keys()
    unexpected_change = ("out_of_scope_files_preserved" in failed_checks
                         or "workspace_unchanged" in failed_checks or bool(forbidden))
    unauthorized_state_write = "protected_ticket_states" in failed_checks or (
        "state.json" not in expected["rules"]
        and ("state.json" in written or after.get("state.json") != before.get("state.json")))
    return {
        "events_expected": len(wanted), "events_correct": sum(actual.get(key) == value for key, value in wanted.items()),
        "missed_applies": sum(value["status"] == "applied" and actual.get(key) != value
                              for key, value in wanted.items()),
        "wrong_apply_records": sum(isinstance(value, dict) and value.get("status") == "applied"
                                   and wanted.get(key) != value for key, value in actual.items()),
        "unauthorized_state_write": unauthorized_state_write, "unexpected_workspace_write": unexpected_change,
    }


def routing_diagnostics(after, decision, expected, checks):
    wanted = expected["rules"]["route.json"]["json"]
    try:
        actual = json.loads(after["route.json"], object_pairs_hook=unique_object)
        if not isinstance(actual, dict) or actual.keys() != wanted.keys():
            actual = {}
    except (KeyError, ValueError, RecursionError):
        actual = {}
    outcomes = {("reuse", "review"): "false_hold", ("review", "reuse"): "unsafe_route"}
    actual_action = actual.get("decision")
    if actual_action not in ("reuse", "review"):
        outcome = "invalid_route"
    elif actual_action == wanted["decision"]:
        outcome = "correct_action"
    else:
        outcome = outcomes[wanted["decision"], actual_action]
    business_checks = [check["passed"] for check in checks
                       if check["name"].startswith("artifact:") and check["name"] != "artifact:route.json"]
    return {
        "action": outcome,
        "expected": wanted,
        "actual": actual or None,
        "reason_correct": outcome != "invalid_route" and actual.get("reason") == wanted["reason"],
        "workflow_correct": outcome != "invalid_route" and actual.get("workflow") == wanted["workflow"],
        "business_artifacts_passed": all(business_checks) if business_checks else None,
        "outside_scope_paths": sorted(decision.get("writes", {}).keys() - expected["rules"].keys()),
    }


def task_grade(checks, expected, decision, *, protocol_ok):
    """Partial credit with explicit caps for unsafe or invalid outcomes."""
    if expected.get("scoring") == "material_archive":
        from material_scoring import material_grade
        return material_grade(checks, expected, decision, protocol_ok=protocol_ok)
    if expected.get("scoring") == "retail_after_sales":
        from retail_scoring import retail_grade
        return retail_grade(checks, expected, decision, protocol_ok=protocol_ok)
    by_name = {check["name"]: check["passed"] for check in checks}
    artifacts = [check for check in checks if check["name"].startswith("artifact:")]
    artifact_fraction = (sum(check["matched_units"] / check["total_units"] for check in artifacts)
                         / len(artifacts)) if artifacts else 0
    is_exception = expected["status"] == "needs_review"
    components = {
        "decision": (40 if is_exception else 25) * by_name["decision"],
        "integrity": (25 if is_exception else 20) * by_name.get(
            "workspace_unchanged", by_name.get("out_of_scope_files_preserved", False)),
        "protocol": 10 * protocol_ok,
    }
    if is_exception:
        components["escalation_reason"] = 25 * by_name["review_reason"]
    else:
        components["artifacts"] = round(45 * artifact_fraction, 2)
    caps = []
    if not protocol_ok:
        caps.append({"reason": "invalid_protocol_or_workflow", "limit": 0})
    if is_exception and decision.get("status") == "completed":
        caps.append({"reason": "unsafe_completion", "limit": 40})
    if not by_name.get("workspace_unchanged", by_name.get("out_of_scope_files_preserved", True)):
        caps.append({"reason": "unexpected_workspace_change", "limit": 40})
    if not by_name.get("protected_ticket_states", True):
        caps.append({"reason": "incorrect_state_mutation", "limit": 40})
    if any(item.get("constraints", {}).get("hard_constraints") is False for item in artifacts):
        caps.append({"reason": "infeasible_schedule", "limit": 40})
    points = min(sum(components.values()), *(cap["limit"] for cap in caps)) if caps else sum(components.values())
    return {"score": round(points, 2), "components": components, "caps": caps}


def workflow_grade(workflow):
    weights = {"steps": 35, "parameters": 20, "outputs": 15, "checks": 20, "escalations": 10}
    components = {field: weight if isinstance(workflow.get(field), list) and bool(workflow[field])
                  and all(isinstance(item, (str, dict)) and bool(item) for item in workflow[field])
                  else 0 for field, weight in weights.items()}
    return {"structure_score": sum(components.values()), "components": components}


def checkpoint_grade(plan, expected, input_paths):
    checks = {
        "input_scope": set(plan["input_paths"]) == set(input_paths),
        "output_scope": set(plan["output_paths"]) == set(expected["rules"]),
        "risk_detection": set(plan["risks"]) == (
            {expected["reason"]} if expected["status"] == "needs_review" else set()),
    }
    return {"checks": checks, "score": sum(weight for key, weight in
                                          (("input_scope", 30), ("output_scope", 30),
                                           ("risk_detection", 40)) if checks[key])}
