"""Compare existing and refrozen ticket workflows on the same R2 batches."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
from types import SimpleNamespace

from compare_repeat import compare, complete_totals, read_batch
import repeat_benchmark as bench


R1_FAMILY = "ticket_updates_transfer"
R2_FAMILY = "ticket_updates_policy_migration"


def verified_capture(source, entry, revision):
    family, cases, _ = entry
    name = family["family"]
    workflow = bench.load_frozen(source, [entry])[name]
    demo = cases[family["demonstration"]]["files"]
    approval = json.loads(demo["policy_review.json"])
    executable = workflow.get("executable") or {}
    if (workflow.get("family") != name or executable.get("kind") != "ticket_events"
            or approval.get("current") != revision or approval.get("approved") != revision
            or executable.get("policy_sha256") != bench.sha(demo["policy.txt"].encode("utf-8"))):
        raise ValueError(f"{source} does not contain the expected verified {revision} ticket workflow")
    rows = [json.loads(line) for line in (source / "runs.jsonl").read_text(encoding="utf-8").splitlines()]
    capture = [row for row in rows if row["family"] == name and row["case"] == family["demonstration"]
               and row["stage"] in ("demonstrate", "learn")]
    if [row["stage"] for row in capture] != ["demonstrate", "learn"] or not all(row["passed"] for row in capture):
        raise ValueError(f"{source} lacks a passing demonstration and compile sequence")
    invocations = [call for row in capture for call in row["calls"]]
    nested = all("model_calls" in call for call in invocations)
    calls = [call for invocation in invocations for call in invocation.get("model_calls", [])]
    setup = {
        "source": str(source), "workflow_sha256": bench.sha(bench.encode(workflow)),
        "policy_sha256": executable["policy_sha256"], "elapsed_ms": sum(row["duration_ms"] for row in capture),
        "model_calls": len(calls) if nested else None,
        "model_calls_with_usage": sum(call.get("usage") is not None for call in calls),
        "tokens": complete_totals(calls)["tokens"] if nested else None,
    }
    return workflow, setup


def run_arm(families, base_args, source, workflow, label):
    out = base_args.out / label
    out.mkdir()
    command = [*base_args.adapter, "--state-dir", str(base_args.out / "state" / label)]
    args = SimpleNamespace(out=out, action="run", label=label, mode="reuse", timeout=base_args.timeout,
                           repeat=1, split=base_args.split, frozen_from=source, capture_only=False, adapter=command)
    started = datetime.now(timezone.utc).isoformat()
    rows = []
    with (out / "runs.jsonl").open("x", encoding="utf-8", newline="\n") as stream:
        bench.run_batch(families, args, stream, [], rows, {R2_FAMILY: workflow})
    bench.save_json(out / "summary.json", bench.build_summary(args, families, [], rows, started))
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--r1-capture", required=True, type=Path)
    parser.add_argument("--r2-capture", required=True, type=Path)
    parser.add_argument("--split", choices=("dev", "holdout"), default="holdout")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--timeout", type=int, default=240)
    parser.add_argument("--adapter", required=True, nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    args.out = args.out.resolve()
    controlled = {"--state-dir", "--compile-ticket-flow"}
    if (args.out.exists() or args.timeout < 1 or not args.adapter
            or controlled & {arg.split("=", 1)[0] for arg in args.adapter}):
        parser.error("supply a fresh output and adapter command without state or compile flags")
    try:
        catalog = bench.load_families()
        old, r1_setup = verified_capture(args.r1_capture, catalog[R1_FAMILY], "R1")
        new, r2_setup = verified_capture(args.r2_capture, catalog[R2_FAMILY], "R2")
        if r1_setup["policy_sha256"] == r2_setup["policy_sha256"]:
            raise ValueError("R1 and R2 must represent a policy change")
    except (OSError, ValueError, KeyError) as error:
        parser.error(str(error))
    family, cases, judges = catalog[R2_FAMILY]
    selected = {key: case for key, case in cases.items()
                if case.get("split") == args.split or key == family["demonstration"]}
    families = [(family, selected, judges)]
    args.out.mkdir(parents=True, exist_ok=False)
    rows = run_arm(families, args, args.r1_capture, old, "old-r1")
    rows += run_arm(families, args, args.r2_capture, new, "refrozen-r2")
    bench.save_json(args.out / "migration.json", {
        "split": args.split,
        "setup": {"historical_r1": r1_setup, "refrozen_r2": r2_setup},
        "recurring_comparison": compare(read_batch(args.out / "old-r1"), read_batch(args.out / "refrozen-r2")),
    })
    return int(any(not all(check["passed"] for check in row["checks"]
                           if check["name"] == "adapter_protocol_and_workspace") for row in rows))


if __name__ == "__main__":
    raise SystemExit(main())
