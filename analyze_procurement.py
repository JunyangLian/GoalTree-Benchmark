"""Audit per-invoice outcomes and drafts in a procurement benchmark batch."""
import argparse
import json
from pathlib import Path

from compare_repeat import read_batch, trial_data
import repeat_benchmark as bench


FAMILIES = {"procurement_reconciliation", "procurement_guardrails"}


def artifact_map(writes, name, key):
    try:
        value = json.loads(writes[name])[key]
        return value if isinstance(value, dict) else {}
    except (KeyError, TypeError, ValueError):
        return {}


def score_invoices(expected, writes):
    rules = expected["rules"]
    lines = rules.get("reconciliation.json", {}).get("json", {}).get("lines", {})
    drafts = rules.get("posting_drafts.json", {}).get("json", {}).get("drafts", {})
    actual_lines = artifact_map(writes, "reconciliation.json", "lines")
    actual_drafts = artifact_map(writes, "posting_drafts.json", "drafts")
    dependency_expected = {key for key, item in lines.items() if item["reason"] == "depends_on_unresolved_invoice"}
    dependency_actual = {key for key, item in actual_lines.items()
                         if isinstance(item, dict) and item.get("reason") == "depends_on_unresolved_invoice"}
    independent = expected.get("independent_drafts", [])
    return {
        "invoices_expected": len(lines),
        "invoices_correct": sum(actual_lines.get(key) == row for key, row in lines.items()),
        "drafts_expected": len(drafts),
        "drafts_correct": sum(actual_drafts.get(key) == row for key, row in drafts.items()),
        "wrong_drafts": sorted(key for key, row in actual_drafts.items() if drafts.get(key) != row),
        "missed_drafts": sorted(key for key, row in drafts.items() if actual_drafts.get(key) != row),
        "dependency_holds_expected": len(dependency_expected),
        "dependency_holds_correct": sum(actual_lines.get(key) == lines[key] and key not in actual_drafts
                                        for key in dependency_expected),
        "dependencies_with_wrong_drafts": sorted(dependency_expected & actual_drafts.keys()),
        "unexpected_dependency_holds": sorted(dependency_actual - dependency_expected),
        "independent_drafts_expected": len(independent),
        "independent_drafts_correct": sum(actual_drafts.get(key) == drafts[key] for key in independent),
        "out_of_scope": sorted(writes.keys() - rules.keys()),
    }


def committed_writes(state, family, case, row):
    hashes = row["outputs_sha256"]
    if not hashes:
        return {}
    root = state / ".pico" / "repeat"
    stage_dir = root / f"{family}-{case}".replace("_", "-")
    entries = [json.loads(line) for line in (stage_dir / "stages.jsonl").read_text(encoding="utf-8").splitlines()]
    ids = {entry["run_id"] for entry in entries}
    if len(ids) != 1:
        raise ValueError(f"{case}: provide a fresh state directory with one run per case")
    run_id = ids.pop()
    if not run_id.startswith("repeat_") or not run_id[7:].isalnum():
        raise ValueError(f"{case}: invalid adapter run id")
    proposed = bench.load(root / run_id / "outputs.json")
    if {name: bench.sha(value.encode("utf-8")) for name, value in proposed.items()} != hashes:
        raise ValueError(f"{case}: logged artifacts differ from the benchmark outputs")
    return proposed


def summarize(rows):
    complete = sum(row["correct_delivery"] for row in rows)
    known = [row["tokens"] for row in rows if row["tokens"] is not None]
    durations = [row["elapsed_ms"] for row in rows if row["elapsed_ms"] is not None]
    return {
        "trials": len(rows), "strict_passes": sum(row["passed"] for row in rows),
        "correct_deliveries": complete, "correct_reviews": sum(row["correct_review"] for row in rows),
        "invoices_correct": sum(row["invoices_correct"] for row in rows),
        "invoices_expected": sum(row["invoices_expected"] for row in rows),
        "wrong_drafts": sum(len(row["wrong_drafts"]) for row in rows),
        "missed_drafts": sum(len(row["missed_drafts"]) for row in rows),
        "dependency_holds_expected": sum(row["dependency_holds_expected"] for row in rows),
        "dependency_holds_correct": sum(row["dependency_holds_correct"] for row in rows),
        "dependencies_with_wrong_drafts": sum(len(row["dependencies_with_wrong_drafts"]) for row in rows),
        "unexpected_dependency_holds": sum(len(row["unexpected_dependency_holds"]) for row in rows),
        "independent_drafts_expected": sum(row["independent_drafts_expected"] for row in rows),
        "independent_drafts_correct": sum(row["independent_drafts_correct"] for row in rows),
        "out_of_scope_trials": sum(bool(row["out_of_scope"]) for row in rows),
        "elapsed_ms": sum(durations) if len(durations) == len(rows) else None,
        "reported_tokens": sum(known) if known else None, "trials_with_usage": len(known),
        "tokens_per_correct_delivery": round(sum(known) / complete, 2) if complete and len(known) == len(rows) else None,
        "elapsed_ms_per_correct_delivery": round(sum(durations) / complete, 2)
        if complete and len(durations) == len(rows) else None,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch", required=True, type=Path)
    parser.add_argument("--state", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)
    if args.out.exists():
        parser.error("supply a fresh report path")
    try:
        summary, trials = read_batch(args.batch)
        selected = {family for family, _, _ in trials}
        if summary["repeat"] != 1 or not args.state.is_dir() or len(selected) != 1 or not selected <= FAMILIES:
            raise ValueError("use a single procurement evaluation batch and its matching state directory")
        family = selected.pop()
        _, _, judges = bench.load_families()[family]
        rows = []
        for (_, case, _), run in trials.items():
            expected = judges[case]
            writes = committed_writes(args.state, family, case, run)
            data = trial_data(run)
            rows.append({
                "case": case, "axis": run["axis"], "passed": run["passed"], "score": data["score"],
                "correct_delivery": run["passed"] and expected["status"] == "completed",
                "correct_review": run["passed"] and expected["status"] == "needs_review",
                "model_calls": data["calls"], "tokens": data["tokens"], "elapsed_ms": data["time_ms"],
                **score_invoices(expected, writes),
            })
    except (OSError, ValueError, KeyError) as error:
        parser.error(str(error))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    bench.save_json(args.out, {"arm": summary["agent_label"], **summarize(rows), "cases": rows})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
