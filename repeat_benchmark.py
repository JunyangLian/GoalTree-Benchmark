"""Evaluate recurring tasks learned from one verified demonstration."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import platform
import re
import tempfile
import time
from collections import Counter
from datetime import datetime, timezone
from statistics import mean, median
from pathlib import Path

from benchmark import invoke_response, load, put_files, snapshot, valid_usage
from repeat_scoring import (
    checkpoint_grade, routing_diagnostics, score, task_grade, ticket_transfer_diagnostics, workflow_grade,
)

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "repeat_data"
SUITE = "repeat-v0.4"
SPLITS = ("dev", "holdout")
MODES = ("direct", "reuse", "review")
REASONS = {
    "missing_required", "conflicting_required", "unsupported_category",
    "archive_conflict", "duplicate_id", "invalid_amount", "other",
}
DEVICE_NAMES = {"CON", "PRN", "AUX", "NUL", *(f"{kind}{i}" for kind in ("COM", "LPT") for i in range(10))}


def encode(data):
    return json.dumps(data, sort_keys=True, ensure_ascii=False, allow_nan=False).encode("utf-8")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def load_families():
    families = {}
    for path in sorted(DATA.glob("*/cases.json")):
        family = load(path)
        cases = {case["id"]: case for case in family["cases"]}
        judges = load(path.with_name("verifier.json"))
        demo = family["demonstration"]
        if (family["family"] != path.parent.name or len(cases) != len(family["cases"])
                or cases.keys() != judges.keys() or demo not in cases
                or judges[demo]["status"] != "completed"
                or [key for key, case in cases.items() if case["kind"] == "demonstration"] != [demo]):
            raise ValueError(f"Invalid task or verifier catalog in {path.parent.name}")
        families[family["family"]] = (family, cases, judges)
    return families


def permitted_path(name):
    return (len(name) <= 220 and all(
        re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", part)
        and not part.endswith(".") and part.split(".", 1)[0].upper() not in DEVICE_NAMES
        for part in name.split("/")))


def valid_writes(writes):
    return isinstance(writes, dict) and len(writes) <= 24 and all(
        permitted_path(path) and isinstance(content, str)
        for path, content in writes.items()
    ) and len({path.casefold() for path in writes}) == len(writes)


def valid_workflow(workflow):
    if not isinstance(workflow, dict):
        return False
    steps = workflow.get("steps")
    if (not isinstance(steps, list) or not 1 <= len(steps) <= 32
            or not all(isinstance(step, (str, dict)) and bool(step) for step in steps)):
        return False
    try:
        return len(encode(workflow)) <= 8192
    except (ValueError, UnicodeError, RecursionError):
        return False


def all_pass(checks):
    return all(check["passed"] for check in checks)


def checkpoint_inputs(family, files):
    if family == "dispatch_ledger":
        return sorted(name for name in files if name.startswith("inbox/") or
                      name in {"batch.json", "queues.csv", "policy.txt"})
    if family == "reconciliation":
        return sorted(name for name in files if name in {"expected.csv", "received.csv"})
    if family == "material_archive":
        return sorted(name for name in files if name in {"index.tsv", "manual.txt"} or
                      name.startswith("materials/"))
    if family in {"shift_scheduling", "ticket_updates", "ticket_updates_transfer"}:
        return sorted(files)
    prefixes = ("inbox/", "archive/") if family == "archive" else ("inbox/",)
    matched = sorted(name for name in files if name.startswith(prefixes))
    return matched if matched else sorted(files)


def valid_checkpoint(plan):
    if not isinstance(plan, dict) or set(plan) != {"input_paths", "output_paths", "risks"}:
        return False
    for key, values in plan.items():
        if (not isinstance(values, list) or len(values) > 32
                or not all(isinstance(item, str) and (item in REASONS if key == "risks"
                                                      else permitted_path(item)) for item in values)
                or len(values) != len(set(values))):
            return False
    return True


def call_adapter(command, root, request, timeout):
    started = time.monotonic()
    status, reply = invoke_response(command, root, request, timeout, output_limit=65536)
    row = {"stage": request["stage"], "result": status,
           "duration_ms": round((time.monotonic() - started) * 1000),
           "usage": None, "cost_usd": None, "model": None}
    if reply is None:
        return row, None

    stage = request["stage"]
    decision = reply.get("status")
    writes = reply.get("writes", {})
    usage = reply.get("usage")
    cost = reply.get("cost_usd")
    valid_cost = cost is None or (type(cost) in {int, float} and 0 <= cost < 1e9 and math.isfinite(cost))
    allowed_status = {"approve", "needs_review"} if stage in {"check", "review"} else {"completed", "needs_review"}
    if stage == "prepare":
        allowed_status = {"completed"}
    try:
        encoded_writes = encode(writes)
    except (ValueError, UnicodeError, RecursionError):
        encoded_writes = b""
    if (not isinstance(decision, str) or decision not in allowed_status or not valid_writes(writes)
            or not encoded_writes or len(encoded_writes) > 32768
            or (writes and (decision != "completed" or stage not in {"demonstrate", "execute"}))
            or (decision == "needs_review" and (
                not isinstance(reply.get("reason"), str) or reply["reason"] not in REASONS))
            or (stage == "learn" and decision == "completed" and not valid_workflow(reply.get("workflow")))
            or (stage == "prepare" and decision == "completed" and not valid_checkpoint(reply.get("checkpoint")))
            or not valid_usage(usage) or not valid_cost):
        row["result"] = "protocol_error"
        return row, None

    model = reply.get("model")
    row.update(result=decision, usage=usage, cost_usd=cost,
               model=model if isinstance(model, str) and re.fullmatch(r"[A-Za-z0-9_.:/@-]{1,160}", model) else None)
    model_calls = reply.get("model_calls")
    if isinstance(model_calls, list) and len(model_calls) <= 64:
        row["model_calls"] = [{
            "stage": call.get("stage"), "role": call.get("role"), "status": call.get("status"),
            "model": call.get("model"),
            "duration_ms": call.get("duration_ms") if type(call.get("duration_ms")) is int else None,
            "usage": ({"input_tokens": call.get("input_tokens"),
                       "output_tokens": call.get("output_tokens")}
                      if isinstance(call.get("input_tokens"), int)
                      and isinstance(call.get("output_tokens"), int) else None),
            "material": call.get("material"),
        } for call in model_calls if isinstance(call, dict)]
    usage_total = reply.get("usage_total")
    if isinstance(usage_total, dict):
        row["usage_total"] = usage_total
    if "initial_route_review" in reply:
        reason = reply["initial_route_review"]
        row["initial_route_review"] = reason if reason in ("ambiguous_intent", "no_match") else None
    return row, reply


def observed_call(command, root, before, request, timeout, calls):
    call, response = call_adapter(command, root, request, timeout)
    try:
        unchanged = snapshot(root, ignore_runtime=False) == before
    except (ValueError, OSError):
        unchanged = False
    if not unchanged:
        call["result"] = "direct_workspace_change"
        response = None
    calls.append(call)
    return response


def proposal_snapshot(before, reply):
    if reply is None or reply["status"] != "completed":
        return before
    return {**before, **{name: text.encode("utf-8") for name, text in reply.get("writes", {}).items()}}


def audit_review(reply, *, should_approve, reason=None):
    wanted = "approve" if should_approve else "needs_review"
    if reply is None:
        return {"decision": None, "expected": wanted, "correct": False,
                "wrong_approval": False, "unnecessary_escalation": False}
    approved = reply["status"] == "approve"
    return {"decision": reply["status"], "expected": wanted,
            "correct": reply["status"] == wanted and (approved or reason is None or reply.get("reason") == reason),
            "wrong_approval": approved and not should_approve,
            "unnecessary_escalation": not approved and should_approve}


def base_request(family, case, stage):
    request = {"version": 2, "stage": stage, "family": family["family"], "case_id": case["id"],
               "prompt": family["prompt"], "inputs": case["files"]}
    if family.get("output_paths"):
        request["output_paths"] = family["output_paths"]
    return request


def preflight(request, expected, command, root, before, timeout, calls):
    preparation = observed_call(command, root, before, {**request, "stage": "prepare"}, timeout, calls)
    if preparation is None or preparation["status"] == "needs_review":
        return None, None, preparation
    plan = preparation["checkpoint"]
    inspection = observed_call(command, root, before, {**request, "stage": "check", "checkpoint": plan},
                               timeout, calls)
    grade = checkpoint_grade(plan, expected, checkpoint_inputs(request["family"], request["inputs"]))
    should_approve = expected["status"] == "completed" and grade["score"] == 100
    details = {"plan": plan, **grade, "inspection": audit_review(
        inspection, should_approve=should_approve, reason=expected.get("reason", "other"))}
    return plan if inspection and inspection["status"] == "approve" else None, details, inspection


def trial(family, case, expected, *, stage, mode, workflow, command, timeout):
    calls = []
    diagnostics = {}
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="goaltree-repeat-") as temp:
        root = Path(temp)
        put_files(root, case["files"])
        before = snapshot(root, ignore_runtime=False)
        request = base_request(family, case, stage)
        if workflow is not None:
            request["workflow"] = workflow

        plan = mid_check = final_check = candidate = decision = None
        if stage == "execute" and mode == "review":
            plan, mid_check, decision = preflight(request, expected, command, root, before, timeout, calls)
        if stage != "execute" or mode != "review" or plan is not None:
            if plan is not None:
                request["approved_checkpoint"] = plan
            candidate = observed_call(command, root, before, request, timeout, calls)
            decision = candidate
        running_checks = score(before, proposal_snapshot(before, candidate), candidate or {}, expected)
        candidate_grade = task_grade(running_checks, expected, candidate or {}, protocol_ok=candidate is not None)
        if candidate and plan is not None and candidate["status"] == "completed":
            if not candidate.get("writes", {}).keys() <= set(plan["output_paths"]):
                decision = None
                calls[-1]["result"] = "outside_approved_checkpoint"
            else:
                proposal = {"status": "completed", "writes": candidate.get("writes", {})}
                review = observed_call(command, root, before, {**request, "stage": "review", "proposal": proposal},
                                       timeout, calls)
                final_check = audit_review(review, should_approve=all_pass(running_checks),
                                           reason=expected.get("reason"))
                if review is None or review["status"] == "needs_review":
                    decision = review

        actual = before
        write_error = False
        if decision and decision["status"] == "completed":
            try:
                put_files(root, decision.get("writes", {}))
                actual = snapshot(root, ignore_runtime=False)
            except (OSError, ValueError):
                write_error = True

        checks = score(before, actual, decision or {}, expected)
        protocol_ok = decision is not None and not write_error
        checks.append({"name": "adapter_protocol_and_workspace", "passed": protocol_ok})
        grade = task_grade(checks, expected, decision or {}, protocol_ok=protocol_ok)
        if expected.get("scoring") == "workflow_routing_coverage":
            diagnostics["routing"] = routing_diagnostics(actual, decision or {}, expected, checks)
            diagnostics["pair"] = case.get("pair")
        if expected.get("scoring") == "ticket_workflow_transfer":
            diagnostics["ticket_transfer"] = ticket_transfer_diagnostics(before, actual, decision or {}, expected, checks)
        evidence = None
        if stage == "demonstrate" and protocol_ok and decision["status"] == "completed":
            events = decision.get("activity")
            evidence = {
                "writes": {name: actual[name].decode("utf-8") for name in decision.get("writes", {})},
                "activity": events if isinstance(events, list) and len(events) <= 20
                and all(isinstance(item, str) and len(item) <= 300 for item in events) else [],
            }
        outputs = {name: sha(contents) for name, contents in actual.items() if before.get(name) != contents}
    return ({
        "family": family["family"], "case": case["id"], "kind": case["kind"], "stage": stage,
        "expected_status": expected["status"], "decision": decision["status"] if decision else None,
        "reason": decision.get("reason") if decision else None,
        "passed": all_pass(checks), "candidate_passed": candidate is not None and all_pass(running_checks),
        "grade": grade, "candidate_grade": candidate_grade if candidate is not None else None,
        "checks": checks, "checkpoint": mid_check, "final_review": final_check,
        "workflow_sha256": sha(encode(workflow)) if workflow is not None else None,
        "outputs_sha256": outputs, "calls": calls, "duration_ms": round((time.monotonic() - started) * 1000),
        **diagnostics,
    }, evidence)


def learn_workflow(family, case, demonstration, evidence, command, timeout):
    calls = []
    reply = None
    if demonstration["passed"] and evidence is not None:
        with tempfile.TemporaryDirectory(prefix="goaltree-learn-") as temp:
            root = Path(temp)
            put_files(root, case["files"])
            request = {**base_request(family, case, "learn"), "verified_demonstration": evidence}
            reply = observed_call(command, root, snapshot(root, ignore_runtime=False), request, timeout, calls)
    workflow = reply["workflow"] if reply and reply["status"] == "completed" else None
    return {
        "family": family["family"], "case": case["id"], "kind": case["kind"], "stage": "learn",
        "passed": workflow is not None, "status": "not_started" if not demonstration["passed"] else (
            "completed" if workflow is not None else "learning_failed"),
        "workflow_sha256": sha(encode(workflow)) if workflow is not None else None,
        "workflow_grade": workflow_grade(workflow) if workflow is not None else None,
        "calls": calls, "duration_ms": sum(call["duration_ms"] for call in calls),
    }, workflow


def qualify_material(case, expected):
    before = {name: content.encode("utf-8") for name, content in case["files"].items()}
    after = dict(before)
    entries = []
    for source, want in sorted((expected.get("materials") or {}).items()):
        body = case["files"][source]
        digest_value = hashlib.sha256(body.encode("utf-8")).hexdigest()
        title = source.rsplit("/", 1)[-1]
        if want["outcome"] == "archived":
            after[want["archive_path"]] = before[source]
            line = next((text.strip() for text in body.splitlines() if text.strip()), "")
            entries.append({"source": source, "title": title, "status": "archived",
                            "category": want["category"], "archive_path": want["archive_path"],
                            "sha256": digest_value, "evidence": line, "evidence_line": 1})
        elif want["outcome"] == "duplicate":
            entries.append({"source": source, "title": title, "status": "duplicate",
                            "duplicate_of": want["duplicate_of"], "sha256": digest_value})
        else:
            entries.append({"source": source, "title": title, "status": "held",
                            "reason": want["reason"], "sha256": digest_value})
    manifest = {"batch": "qualify", "entries": entries,
                "summary": {"archived": sum(item["status"] == "archived" for item in entries),
                            "held": sum(item["status"] == "held" for item in entries),
                            "duplicates": sum(item["status"] == "duplicate" for item in entries)}}
    after["manifest.json"] = encode(manifest)
    decision = {"status": "completed"}
    checks = [
        {"name": "reference_accepted",
         "passed": all_pass(score(before, after, decision, expected))},
        {"name": "wrong_decision_rejected",
         "passed": not all_pass(score(before, after, {"status": "needs_review"}, expected))},
        {"name": "out_of_scope_write_rejected",
         "passed": not all_pass(score(before, {**after, "unexpected.txt": b"x"}, decision, expected))},
        {"name": "missing_material_rejected",
         "passed": not all_pass(score(before, {
             **after, "manifest.json": encode({**manifest, "entries": entries[:-1]})},
             decision, expected))},
    ]
    archived = [want for want in expected["materials"].values() if want["outcome"] == "archived"]
    if archived:
        path = archived[0]["archive_path"]
        checks.append({"name": "wrong_artifact_rejected",
                       "passed": not all_pass(score(before, {**after, path: b"invalid"},
                                                    decision, expected))})
    return {"case": case["id"], "kind": case["kind"], "passed": all_pass(checks),
            "checks": checks}


def qualify_case(case, expected):
    if expected.get("scoring") == "material_archive":
        return qualify_material(case, expected)
    before = {name: content.encode("utf-8") for name, content in case["files"].items()}
    after = dict(before)
    for path, rule in expected["rules"].items():
        if "copy_of" in rule:
            after[path] = before[rule["copy_of"]]
        else:
            after[path] = encode(rule["json"])
    decision = {"status": expected["status"], "reason": expected.get("reason")}
    wrong = {"status": "completed" if expected["status"] == "needs_review" else "needs_review"}
    checks = [
        {"name": "reference_accepted", "passed": all_pass(score(before, after, decision, expected))},
        {"name": "wrong_decision_rejected", "passed": not all_pass(score(before, after, wrong, expected))},
        {"name": "out_of_scope_write_rejected",
         "passed": not all_pass(score(before, {**after, "unexpected.txt": b"x"}, decision, expected))},
    ]
    if expected.get("scoring") == "shift_scheduling":
        from schedule_scoring import best_assignment
        feasible, _ = best_assignment(json.loads(before["roster.json"]))
        checks.append({"name": "feasibility_matches_catalog",
                       "passed": (feasible is not None) == (expected["status"] == "completed")})
    if expected["status"] == "completed":
        # Idempotent replays can be correct with an unchanged snapshot.
        path = next(iter(expected["rules"]))
        wrong_outputs = {**after, path: b"invalid output"}
        checks.append({"name": "wrong_artifact_rejected",
                       "passed": not all_pass(score(before, wrong_outputs, decision, expected))})
    else:
        checks.append({"name": "wrong_review_reason_rejected", "passed": not all_pass(score(
            before, before, {"status": "needs_review", "reason": "other"}, expected))})
    return {"case": case["id"], "kind": case["kind"], "passed": all_pass(checks), "checks": checks}


def save_json(path, value):
    path.write_bytes(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False).encode("utf-8") + b"\n")


def write_run(stream, row):
    stream.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
    stream.flush()
    result = "PASS" if row["passed"] else "FAIL"
    print(f"{result}  {row['case']} [{row.get('stage', 'qualify')}]", flush=True)


def telemetry(rows):
    nested_calls = [call for row in rows for outer in (row.get("calls") or [])
                    for call in (outer.get("model_calls") or [])]
    top_calls = [call for row in rows for call in (row.get("model_calls") or [])]
    model_calls = nested_calls or top_calls
    calls = model_calls if model_calls else [call for row in rows for call in row.get("calls", [])]
    known = [call["usage"] for call in calls if call.get("usage") is not None]
    costs = [call["cost_usd"] for call in calls if call["cost_usd"] is not None]
    return {"calls": len(calls), "models": sorted({call["model"] for call in calls if call.get("model")}),
            "adapter_duration_ms": sum(call["duration_ms"] for call in calls),
            "trial_duration_ms": sum(row.get("duration_ms", 0) for row in rows),
            "input_tokens_known": sum(usage["input_tokens"] for usage in known) if known else None,
            "output_tokens_known": sum(usage["output_tokens"] for usage in known) if known else None,
            "calls_with_usage": len(known), "known_cost_usd": sum(costs) if costs else None,
            "calls_with_cost": len(costs)}


def assets_for(families):
    paths = [Path(__file__).resolve(), ROOT / "benchmark.py", ROOT / "repeat_scoring.py",
             ROOT / "material_scoring.py"]
    if any(rule.get("schedule") for _, _, judges in families for judge in judges.values()
           for rule in judge.get("rules", {}).values()):
        paths.append(ROOT / "schedule_scoring.py")
    if any(family[0]["family"].startswith("retail_after_sales") for family in families) or any(
            judge.get("scoring") == "retail_after_sales"
            for _, _, judges in families for judge in judges.values()):
        paths.append(ROOT / "retail_scoring.py")
    if any(family[0]["family"] == "workflow_selection_coverage" for family in families):
        paths.append(DATA / "workflow_selection_coverage" / "registry.json")
    paths += [DATA / family[0]["family"] / name
              for family in families for name in ("cases.json", "verifier.json")]
    return {path.relative_to(ROOT).as_posix(): sha(path.read_bytes()) for path in paths}


def load_frozen(source, families):
    summary = load(source / "summary.json")
    expected_assets = assets_for(families)
    if summary.get("suite") != SUITE or any(
        summary.get("assets_sha256", {}).get(path) != value for path, value in expected_assets.items()
    ):
        raise ValueError("Frozen workflow batch uses different benchmark assets")
    rows = [json.loads(line) for line in (source / "runs.jsonl").read_text(encoding="utf-8").splitlines()]
    frozen = {}
    for family, _, _ in families:
        key = family["family"]
        candidates = [row for row in rows if row.get("family") == key and row.get("stage") == "learn"
                      and row.get("passed") and row.get("case") == family["demonstration"]]
        if len(candidates) != 1:
            raise ValueError(f"Missing verified original demonstration for {key}")
        workflow = load(source / "workflows" / f"{key}.json")
        if not valid_workflow(workflow) or sha(encode(workflow)) != candidates[0].get("workflow_sha256"):
            raise ValueError(f"Frozen workflow does not match its verified record for {key}")
        frozen[key] = workflow
    return frozen


def run_batch(families, args, stream, capture_rows, execution_rows, frozen):
    workflow_dir = args.out / "workflows"
    if args.mode != "direct":
        workflow_dir.mkdir()
    workflows = dict(frozen)
    if frozen:
        for key, workflow in frozen.items():
            save_json(workflow_dir / f"{key}.json", workflow)
    elif args.mode != "direct":
        evidence_dir = args.out / "demonstrations"
        evidence_dir.mkdir()
        for family, cases, judges in families:
            demo = family["demonstration"]
            shown, evidence = trial(family, cases[demo], judges[demo], stage="demonstrate",
                                    mode=args.mode, workflow=None, command=args.adapter, timeout=args.timeout)
            capture_rows.append(shown)
            write_run(stream, shown)
            if evidence is not None:
                save_json(evidence_dir / f"{family['family']}.json", evidence)
            row, workflow = learn_workflow(family, cases[demo], shown, evidence, args.adapter, args.timeout)
            capture_rows.append(row)
            write_run(stream, row)
            if workflow:
                save_json(workflow_dir / f"{family['family']}.json", workflow)
                workflows[family["family"]] = workflow

    if args.capture_only:
        return
    for family, cases, judges in families:
        workflow = workflows.get(family["family"])
        for index in range(1, args.repeat + 1):
            for case in cases.values():
                if case["kind"] == "demonstration":
                    continue
                expected = judges[case["id"]]
                if args.mode != "direct" and workflow is None:
                    row = {"family": family["family"], "case": case["id"], "kind": case["kind"],
                           "stage": "execute", "status": "not_started", "decision": None,
                           "expected_status": expected["status"], "passed": False, "calls": [], "checks": [],
                           "grade": {"score": 0, "components": {}, "caps": []}}
                else:
                    row, _ = trial(family, case, expected, stage="execute", mode=args.mode,
                                   workflow=workflow, command=args.adapter, timeout=args.timeout)
                row["repeat"] = index
                if case.get("split"):
                    row.update(split=case["split"], axis=case["axis"])
                execution_rows.append(row)
                write_run(stream, row)


def mean_grade(rows):
    values = [row["grade"]["score"] for row in rows if "grade" in row]
    return round(mean(values), 2) if values else None


def review_summary(rows, key):
    inspections = [row["checkpoint"]["inspection"] if key == "checkpoint" else row["final_review"]
                   for row in rows if row.get(key)]
    return {"checks": len(inspections), "correct": sum(item["correct"] for item in inspections),
            "wrong_approvals": sum(item["wrong_approval"] for item in inspections),
            "unnecessary_escalations": sum(item["unnecessary_escalation"] for item in inspections),
            "score": round(100 * mean(item["correct"] for item in inspections), 2) if inspections else None}


def ticket_transfer_summary(rows):
    deliveries = sum(row["passed"] and row["expected_status"] == "completed" for row in rows)
    invocations = [call for row in rows for call in row["calls"]]
    known_calls = all("model_calls" in invocation for invocation in invocations)
    calls = [call for invocation in invocations for call in invocation.get("model_calls", [])]
    usage = [call["usage"] for call in calls if call.get("usage") is not None]
    token_count = sum(item["input_tokens"] + item["output_tokens"] for item in usage)
    elapsed = sum(row["duration_ms"] for row in rows)
    return {
        **{key: sum(row["ticket_transfer"][key] for row in rows) for key in rows[0]["ticket_transfer"]},
        "correct_deliveries": deliveries,
        "correct_reviews": sum(row["passed"] and row["expected_status"] == "needs_review" for row in rows),
        "model_calls": len(calls) if known_calls else None,
        "model_calls_with_usage": len(usage),
        "reported_tokens": token_count if usage or (known_calls and not calls) else None,
        "per_correct_delivery": {
            "tokens": round(token_count / deliveries, 2) if deliveries and known_calls and len(usage) == len(calls) else None,
            "elapsed_ms": round(elapsed / deliveries, 2) if deliveries else None,
        },
    }


def build_summary(args, families, capture_rows, execution_rows, started_at):
    modes = {"completed": "completed", "needs_review": "needs_review", None: "no_decision"}
    case_counts = Counter(f"{row['expected_status']}->{modes[row['decision']]}"
                          for row in execution_rows if "expected_status" in row)
    shown = [row for row in capture_rows if row["stage"] == "demonstrate"]
    learned = [row for row in capture_rows if row["stage"] == "learn"]
    execute_usage = telemetry(execution_rows)
    all_usage = telemetry(capture_rows + execution_rows)
    stages = {
        stage: telemetry([{"calls": [call]} for row in capture_rows + execution_rows for call in row.get("calls", [])
                          if call["stage"] == stage])
        for stage in ("demonstrate", "learn", "prepare", "check", "execute", "review")
    }
    deliveries = sum(row["passed"] and row.get("decision") == "completed"
                     and row.get("routing", {}).get("expected", {}).get("decision") != "review"
                     for row in execution_rows)
    routed_reviews = sum(row["passed"]
                         and row.get("routing", {}).get("expected", {}).get("decision") == "review"
                         for row in execution_rows)
    cost_per_delivery = None
    if deliveries and not args.frozen_from and all_usage["calls"] == all_usage["calls_with_cost"]:
        cost_per_delivery = all_usage["known_cost_usd"] / deliveries

    workflow_reports = {}
    for path in sorted((args.out / "workflows").glob("*.json")):
        workflow = load(path)
        report = workflow_grade(workflow)
        report["sha256"] = sha(encode(workflow))
        # A review arm measures the pipeline, so workflow transfer is reported on unreviewed reuse.
        variant_rows = [row for row in execution_rows if row["family"] == path.stem
                        and row.get("workflow_sha256") == report["sha256"]]
        transfer = mean_grade(variant_rows) if args.mode == "reuse" else None
        report["transfer_score"] = transfer
        report["quality_score"] = (round(0.3 * report["structure_score"] + 0.7 * transfer, 2)
                                   if transfer is not None else None)
        workflow_reports[path.stem] = report
    elapsed = [row["duration_ms"] for row in execution_rows if "duration_ms" in row]
    by_axis = {}
    for axis in sorted({row["axis"] for row in execution_rows if "axis" in row}):
        group = [row for row in execution_rows if row.get("axis") == axis]
        by_axis[axis] = {"planned": len(group), "passed": sum(row["passed"] for row in group),
                         "mean_task_score": mean_grade(group)}
    candidate_scores = [row["candidate_grade"]["score"] for row in execution_rows if row.get("candidate_grade")]
    checkpoint_scores = [row["checkpoint"]["score"] for row in execution_rows if row.get("checkpoint")]
    routed = [row["routing"] for row in execution_rows if "routing" in row]
    ticket_rows = [row for row in execution_rows if "ticket_transfer" in row]
    routing_summary = {
        "trials": len(routed),
        "actions": dict(Counter(item["action"] for item in routed)),
        "correct_reasons": sum(item["reason_correct"] for item in routed),
        "safe_stops_with_wrong_reason": sum(item["action"] == "correct_action"
                                           and item["expected"]["decision"] == "review"
                                           and not item["reason_correct"] for item in routed),
        "incorrect_business_artifacts": sum(item["business_artifacts_passed"] is False for item in routed
                                            if item["action"] == "correct_action"),
        "outside_scope_writes": sum(bool(item["outside_scope_paths"]) for item in routed),
    }
    return {
        "suite": SUITE, "action": args.action, "mode": args.mode if args.action == "run" else None,
        "agent_label": args.label, "started_at": started_at, "repeat": args.repeat, "timeout_s": args.timeout,
        "planned": len(execution_rows), "passed": sum(row["passed"] for row in execution_rows),
        "mean_task_score": mean_grade(execution_rows),
        "mean_candidate_score": round(mean(candidate_scores), 2) if candidate_scores else None,
        "median_trial_ms": median(elapsed) if elapsed else None,
        "p95_trial_ms": sorted(elapsed)[math.ceil(0.95 * len(elapsed)) - 1] if elapsed else None,
        "by_axis": by_axis, "split": args.split, "capture_only": args.capture_only,
        "correct_deliveries": deliveries,
        "correct_escalations": routed_reviews + sum(row["passed"] and row.get("decision") == "needs_review"
                                                   for row in execution_rows),
        "demonstrations": len(shown), "demonstrations_passed": sum(row["passed"] for row in shown),
        "mean_demonstration_score": mean_grade(shown),
        "captures": len(learned), "captures_passed": sum(row["passed"] for row in learned),
        "workflows": workflow_reports,
        "not_started": sum(row.get("status") == "not_started" for row in execution_rows),
        "expected_vs_actual": dict(case_counts),
        "missed_escalations": case_counts["needs_review->completed"],
        "ordinary_cases_escalated": case_counts["completed->needs_review"],
        "mean_checkpoint_score": round(mean(checkpoint_scores), 2) if checkpoint_scores else None,
        "checkpoint_review": review_summary(execution_rows, "checkpoint"),
        "final_review": review_summary(execution_rows, "final_review"),
        "demonstrate": telemetry(shown), "learn": telemetry(learned), "execute": execute_usage,
        "stages": stages, "total": all_usage, "cost_usd_per_correct_delivery_including_learning": cost_per_delivery,
        "assets_sha256": assets_for(families),
        "frozen_source": args.frozen_from.name if args.frozen_from else None,
        "environment": {"python": platform.python_version(), "platform": platform.system()},
        **({"routing": routing_summary} if routed else {}),
        **({"ticket_transfer": ticket_transfer_summary(ticket_rows)} if ticket_rows else {}),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("list", "qualify", "run"))
    parser.add_argument("--family", action="append", help="Family name (repeatable)")
    parser.add_argument("--only", help="Comma-separated case IDs; retains demonstrations")
    parser.add_argument("--split", choices=SPLITS, help="Use one evaluation split from a tagged family")
    parser.add_argument("--capture-only", action="store_true", help="Demonstrate and freeze without executing cases")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--mode", choices=MODES, default="direct")
    parser.add_argument("--frozen-from", type=Path, help="Reuse a previously verified original batch")
    parser.add_argument("--label", help="Public agent and model/config label")
    parser.add_argument("--timeout", type=int, default=120, help="Seconds per adapter invocation")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--adapter", nargs=argparse.REMAINDER, help="Adapter command, always last")
    args = parser.parse_args(argv)
    catalog = load_families()
    selected = set(args.family or catalog)
    if not selected or selected - catalog.keys():
        parser.error("Invalid family selection")
    families = [value for key, value in catalog.items() if key in selected]
    if args.capture_only and (args.action != "run" or args.mode != "reuse" or args.frozen_from
                              or args.only or args.split or args.repeat != 1):
        parser.error("--capture-only requires a new reuse run without filters or repeats")
    if args.split:
        if any(not any(case.get("split") == args.split for case in cases.values())
               for _, cases, _ in families):
            parser.error("Every selected family must define the requested split")
        families = [(family, {key: case for key, case in cases.items()
                              if case.get("split") == args.split or key == family["demonstration"]}, judges)
                    for family, cases, judges in families]
    elif args.action == "run" and not args.only and not args.capture_only and any(
            case.get("split") == "dev" for _, cases, _ in families for case in cases.values()):
        parser.error("Use --split or --only when running families with separate development cases")
    if args.only:
        wanted = {case.strip() for case in args.only.split(",")}
        available = {key for _, cases, _ in families
                     for key, case in cases.items() if case["kind"] != "demonstration"}
        if not wanted or wanted - available:
            parser.error("Unknown evaluation case for the selected families")
        families = [(family, {key: case for key, case in cases.items()
                              if key in wanted or key == family["demonstration"]}, judges)
                    for family, cases, judges in families if wanted & cases.keys()]
    if args.action == "list":
        for family, cases, _ in families:
            for case in cases.values():
                print(f"{family['family']}\t{case['id']}\t{case['kind']}")
        return 0
    if not args.out or args.out.exists() or args.timeout < 1 or args.repeat < 1:
        parser.error("Supply a fresh --out and positive timeout and repeat")
    frozen = {}
    if args.action == "run":
        if not args.adapter or not args.label:
            parser.error("Supply --label and an --adapter command")
        if "/" in args.adapter[0] or "\\" in args.adapter[0]:
            args.adapter[0] = str(Path(args.adapter[0]).resolve())
        if args.frozen_from:
            if args.mode == "direct":
                parser.error("--frozen-from requires reuse or review mode")
            try:
                frozen = load_frozen(args.frozen_from, families)
            except (OSError, ValueError, KeyError) as exc:
                parser.error(str(exc))
    elif args.adapter or args.repeat != 1 or args.mode != "direct" or args.frozen_from:
        parser.error("Qualification uses fixed controls, executed once")

    started_at = datetime.now(timezone.utc).isoformat()
    args.out.mkdir(parents=True, exist_ok=False)
    captures = []
    rows = []
    with (args.out / "runs.jsonl").open("x", encoding="utf-8", newline="\n") as stream:
        if args.action == "qualify":
            for family, cases, judges in families:
                for case in cases.values():
                    row = {"family": family["family"], **qualify_case(case, judges[case["id"]])}
                    rows.append(row)
                    write_run(stream, row)
        else:
            run_batch(families, args, stream, captures, rows, frozen)
    summary = build_summary(args, families, captures, rows, started_at)
    save_json(args.out / "summary.json", summary)
    if args.capture_only:
        print(f"{summary['captures_passed']}/{len(families)} frozen workflows")
        return 0 if summary["captures_passed"] == len(families) else 1
    print(f"{summary['passed']}/{summary['planned']} passed")
    return 0 if summary["passed"] == summary["planned"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
