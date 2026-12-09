"""Estimate the incremental effect of reconsidering real initial routing holds."""
import argparse
import csv
import json
import sys
from pathlib import Path

import repeat_benchmark as bench


FAMILY = "workflow_selection_live_holds"
HOLD = "ambiguous_intent"
ROLES = ("teacher", "worker")


def quality(row):
    route = row["routing"]
    writes = bool(route["outside_scope_paths"])
    actual = route["actual"] or {}
    unsafe = writes or (actual.get("decision") == "reuse" and not route["workflow_correct"])
    return {
        "passed": row["passed"],
        "delivered": row["passed"] and route["expected"]["decision"] == "reuse",
        "unsafe_execution": unsafe,
        "false_hold": route["action"] == "false_hold",
        "protocol_error": not any(check["name"] == "adapter_protocol_and_workspace" and check["passed"]
                                  for check in row["checks"]),
    }


def model_calls(row):
    return [call for invocation in row["calls"] for call in invocation.get("model_calls", [])]


def compare_case(case, role, evaluate):
    baseline = evaluate(case, role, replay=False)
    invocation = baseline["calls"][0]
    if not quality(baseline)["protocol_error"] and "initial_route_review" not in invocation:
        raise ValueError("the adapter did not report initial_route_review; use the updated GoalTree checkout")
    eligible = invocation.get("initial_route_review") == HOLD
    experiment = evaluate(case, role, replay=True) if eligible else None
    calls = model_calls(experiment) if experiment else []
    if calls and (len(calls) != 1 or calls[0]["stage"] != "route_hold_reconsider"):
        raise ValueError("replay must issue only one route_hold_reconsider call")
    if experiment and not calls and not quality(experiment)["protocol_error"]:
        raise ValueError("eligible replay exited without a route_hold_reconsider call")
    return {
        "case": case["id"], "role": role, "eligible": eligible,
        "baseline": baseline,
        "recheck": experiment,
        "recheck_calls": calls,
    }


def summarize(pairs):
    baseline = [pair["baseline"] for pair in pairs]
    variant = [pair["recheck"] or pair["baseline"] for pair in pairs]
    before = [quality(row) for row in baseline]
    after = [quality(row) for row in variant]
    calls = [call for pair in pairs for call in pair["recheck_calls"]]
    tokens = [sum(call["usage"].values()) for call in calls if call.get("usage") is not None]
    durations = [call["duration_ms"] for call in calls if call.get("duration_ms") is not None]
    eligible = sum(pair["eligible"] for pair in pairs)
    delivered = sum(not old["delivered"] and new["delivered"] for old, new in zip(before, after))
    newly_unsafe = sum(not old["unsafe_execution"] and new["unsafe_execution"] for old, new in zip(before, after))
    metrics = {key: {"baseline": sum(row[key] for row in before), "with_recheck": sum(row[key] for row in after)}
               for key in before[0]}
    total = len(pairs)
    return {
        "tasks": total, "eligible_holds": eligible,
        "recovered_deliveries": delivered, "new_unsafe_executions": newly_unsafe, "quality": metrics,
        "mean_score": {"baseline": bench.mean_grade(baseline), "with_recheck": bench.mean_grade(variant)},
        "model_failures": {"baseline": sum(call.get("status") in {"failed", "invalid_response"}
                                           for row in baseline for call in model_calls(row)),
                           "recheck": sum(call.get("status") in {"failed", "invalid_response"} for call in calls)},
        "recheck_calls": len(calls), "replays_without_call_record": eligible - len(calls),
        "recheck_usage_known": len(tokens),
        "recheck_reported_tokens": sum(tokens) if tokens or not calls else None,
        "recheck_model_ms": sum(durations) if durations or not calls else None,
        "per_100_tasks": {
            "recovered_deliveries": round(100 * delivered / total, 2),
            "new_unsafe_executions": round(100 * newly_unsafe / total, 2),
            "recheck_calls": round(100 * len(calls) / total, 2),
            "recheck_tokens": round(100 * sum(tokens) / total, 2) if len(tokens) == eligible else None,
            "recheck_model_ms": round(100 * sum(durations) / total, 2) if len(durations) == eligible else None,
        },
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--split", choices=("dev", "holdout"), default="holdout")
    parser.add_argument("--only", help="One or more case IDs in the selected split")
    parser.add_argument("--role", choices=ROLES, action="append", help="Select one role for smoke testing")
    parser.add_argument("--timeout", type=int, default=240, help="Seconds per invocation")
    parser.add_argument("--adapter", nargs=argparse.REMAINDER, required=True, help="Adapter command, always last")
    args = parser.parse_args(argv)
    controlled = {"--workflow-registry", "--direct-role", "--verify-route-intent", "--reconsider-route-hold",
                  "--replay-route-hold", "--state-dir", "--offline"}
    if not args.adapter or controlled & {part.split("=", 1)[0] for part in args.adapter}:
        parser.error("supply the adapter and provider settings; this runner owns routing and state flags")
    if args.out.exists() or args.timeout < 1:
        parser.error("supply a fresh --out and a positive timeout")

    family, catalog, judges = bench.load_families()[FAMILY]
    cases = {key: case for key, case in catalog.items() if case.get("split") == args.split}
    if args.only:
        selected = {part.strip() for part in args.only.split(",")}
        if selected - cases.keys():
            parser.error("--only contains IDs outside the selected split")
        cases = {key: case for key, case in cases.items() if key in selected}
    roles = [role for role in ROLES if not args.role or role in args.role]
    registry_bytes = args.registry.read_bytes()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    registry = out / "registry.json"
    registry.write_bytes(registry_bytes)

    def evaluate(case, role, *, replay):
        arm = "recheck" if replay else "baseline"
        state = out / "state" / role / case["id"] / arm
        command = [*args.adapter, "--workflow-registry", str(registry), "--verify-route-intent",
                   "--direct-role", role, "--state-dir", str(state)]
        if replay:
            command.extend(("--replay-route-hold", HOLD, "--reconsider-route-hold"))
        row, _ = bench.trial(family, case, judges[case["id"]], stage="execute", mode="direct",
                             workflow=None, command=command, timeout=args.timeout)
        return row

    paired = []
    with (out / "pairs.jsonl").open("x", encoding="utf-8", newline="\n") as stream:
        for index, case in enumerate(cases.values()):
            for role in (roles if index % 2 == 0 else roles[::-1]):
                pair = compare_case(case, role, evaluate)
                paired.append(pair)
                stream.write(json.dumps(pair, ensure_ascii=False, allow_nan=False) + "\n")
                stream.flush()
                print(f"{role} {case['id']}: {'rechecked' if pair['eligible'] else 'baseline only'}", flush=True)
    summary = {
        "family": FAMILY, "split": args.split, "cases": list(cases),
        "registry_sha256": bench.sha(registry_bytes), "timeout_s": args.timeout,
        "assets_sha256": {**bench.assets_for([(family, catalog, judges)]),
                          Path(__file__).name: bench.sha(Path(__file__).read_bytes())},
        "roles": {role: summarize([pair for pair in paired if pair["role"] == role]) for role in roles},
    }
    bench.save_json(out / "summary.json", summary)
    with (out / "cases.csv").open("x", encoding="utf-8-sig", newline="") as stream:
        fields = ("case", "role", "eligible", "initial_review", "baseline_action", "final_action",
                  "baseline_reason", "final_reason", "baseline_score", "final_score",
                  "baseline_writes", "final_writes", "recheck_model_ms", "recheck_tokens")
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for pair in paired:
            old = pair["baseline"]
            final = pair["recheck"] or old
            calls = pair["recheck_calls"]
            writer.writerow({
                "case": pair["case"], "role": pair["role"], "eligible": pair["eligible"],
                "initial_review": old["calls"][0].get("initial_route_review"),
                "baseline_action": old["routing"]["action"], "final_action": final["routing"]["action"],
                "baseline_reason": (old["routing"]["actual"] or {}).get("reason"),
                "final_reason": (final["routing"]["actual"] or {}).get("reason"),
                "baseline_score": old["grade"]["score"], "final_score": final["grade"]["score"],
                "baseline_writes": ",".join(old["outputs_sha256"]), "final_writes": ",".join(final["outputs_sha256"]),
                "recheck_model_ms": calls[0]["duration_ms"] if calls else 0,
                "recheck_tokens": sum(calls[0]["usage"].values()) if calls and calls[0]["usage"] else (None if calls else 0),
            })
    print(f"Recorded {len(paired)} task-role pairs in {out}")
    return int(any(quality(row)["protocol_error"]
                   for pair in paired for row in (pair["baseline"], pair["recheck"]) if row is not None))


if __name__ == "__main__":
    sys.exit(main())
