"""Compare aligned repeated-work batches, keeping quality and resource use separate."""
import argparse
import json
import math
from pathlib import Path
from statistics import mean, median, stdev

from benchmark import load
from repeat_benchmark import SUITE, save_json

METRICS = ("score", "time_ms", "input_tokens", "output_tokens", "tokens", "cost_usd")


def read_batch(path):
    summary = load(path / "summary.json")
    if summary["suite"] not in {SUITE, "repeat-v0.3", "repeat-v0.2"} or summary["action"] != "run":
        raise ValueError("Comparison requires scored repeated-work runs")
    rows = {}
    for line in (path / "runs.jsonl").read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        if row["stage"] != "execute":
            continue
        key = (row["family"], row["case"], row["repeat"])
        if key in rows:
            raise ValueError("Duplicate execution row")
        rows[key] = row
    if len(rows) != summary["planned"] or not rows:
        raise ValueError("Incomplete batch summary or missing trials")
    return summary, rows


def complete_totals(calls):
    available = bool(calls) and all(call.get("usage") is not None for call in calls)
    input_tokens = sum(call["usage"]["input_tokens"] for call in calls) if available else None
    output_tokens = sum(call["usage"]["output_tokens"] for call in calls) if available else None
    costs = [call.get("cost_usd") for call in calls]
    return {
        "input_tokens": input_tokens, "output_tokens": output_tokens,
        "tokens": input_tokens + output_tokens if available else None,
        "cost_usd": sum(costs) if costs and all(cost is not None for cost in costs) else None,
    }


def trial_data(row):
    invocations = row["calls"]
    separated_calls = bool(invocations) and all("model_calls" in call for call in invocations)
    calls = [entry for call in invocations for entry in call["model_calls"]] if separated_calls else invocations
    totals = complete_totals(calls)
    if separated_calls:
        totals["cost_usd"] = complete_totals(invocations)["cost_usd"]
        if not calls:
            totals.update(input_tokens=0, output_tokens=0, tokens=0)
    return {
        "score": row["grade"]["score"], "passed": row["passed"],
        "time_ms": row.get("duration_ms"), "calls": len(calls), "adapter_calls": len(invocations),
        **totals,
        **({"ticket_transfer": row["ticket_transfer"]} if "ticket_transfer" in row else {}),
    }


def wilson_ci(successes, total, z=1.959963984540054):
    """Return 95% Wilson score confidence interval [low, high] for a binomial proportion."""
    if total <= 0:
        return None
    p = successes / total
    denom = 1.0 + (z * z) / total
    center = (p + (z * z) / (2.0 * total)) / denom
    half = (z * math.sqrt((p * (1.0 - p) + (z * z) / (4.0 * total)) / total)) / denom
    return [round(max(0.0, center - half), 4), round(min(1.0, center + half), 4)]


def mcnemar_exact_p(baseline_only, variant_only):
    """Exact two-sided binomial McNemar test p-value on discordant paired outcomes."""
    n = baseline_only + variant_only
    if n == 0:
        return 1.0
    k = min(baseline_only, variant_only)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / (2 ** n)
    return round(min(1.0, 2.0 * tail), 6)


def compare(baseline, variant):
    baseline_summary, baseline_rows = baseline
    variant_summary, variant_rows = variant
    if (baseline_summary.get("suite") != variant_summary.get("suite")
            or baseline_summary["assets_sha256"] != variant_summary["assets_sha256"]
            or baseline_rows.keys() != variant_rows.keys()
            or baseline_summary["timeout_s"] != variant_summary["timeout_s"]):
        raise ValueError("Batches must match benchmark assets, task/repeat selection and timeout")
    left_workflows = {name: row["sha256"] for name, row in baseline_summary["workflows"].items()}
    right_workflows = {name: row["sha256"] for name, row in variant_summary["workflows"].items()}
    same_workflows = left_workflows == right_workflows if left_workflows and right_workflows else None
    pairs = []
    for family, case, repeat in sorted(baseline_rows):
        key = (family, case, repeat)
        old, new = trial_data(baseline_rows[key]), trial_data(variant_rows[key])
        delta = {field: round(new[field] - old[field], 8)
                 if old[field] is not None and new[field] is not None else None
                 for field in METRICS}
        pairs.append({"family": family, "case": case, "repeat": repeat,
                      "baseline": old, "variant": new, "delta": delta})
    metrics = {}
    for field in METRICS:
        paired = [pair["delta"][field] for pair in pairs if pair["delta"][field] is not None]
        metrics[field] = {
            "paired_trials": len(paired),
            "mean_delta": round(mean(paired), 8) if paired else None,
            "median_delta": round(median(paired), 8) if paired else None,
            "stdev_delta": round(stdev(paired), 8) if len(paired) >= 2 else None,
        }
    total_pairs = len(pairs)
    base_pass = sum(bool(pair["baseline"]["passed"]) for pair in pairs)
    var_pass = sum(bool(pair["variant"]["passed"]) for pair in pairs)
    baseline_only = sum(bool(pair["baseline"]["passed"]) and not bool(pair["variant"]["passed"]) for pair in pairs)
    variant_only = sum(not bool(pair["baseline"]["passed"]) and bool(pair["variant"]["passed"]) for pair in pairs)
    statistics_summary = {
        "paired_trials": total_pairs,
        "baseline_pass_rate": round(base_pass / total_pairs, 4) if total_pairs else None,
        "baseline_wilson_95ci": wilson_ci(base_pass, total_pairs),
        "variant_pass_rate": round(var_pass / total_pairs, 4) if total_pairs else None,
        "variant_wilson_95ci": wilson_ci(var_pass, total_pairs),
        "discordant": {"baseline_only": baseline_only, "variant_only": variant_only},
        "mcnemar_exact_p": mcnemar_exact_p(baseline_only, variant_only),
    }
    return {
        "baseline": {key: baseline_summary[key] for key in ("agent_label", "mode", "demonstrate", "learn",
                                                              "stages", "mean_task_score", "environment")},
        "variant": {key: variant_summary[key] for key in ("agent_label", "mode", "demonstrate", "learn",
                                                            "stages", "mean_task_score", "environment")},
        "same_workflows": same_workflows,
        "statistics": statistics_summary,
        "metrics": metrics,
        "pairs": pairs,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", required=True, type=Path)
    parser.add_argument("--variant", required=True, type=Path, action="append")
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)
    if args.out.exists():
        parser.error("Supply a fresh output path")
    try:
        baseline = read_batch(args.baseline)
        reports = [compare(baseline, read_batch(path)) for path in args.variant]
    except (OSError, ValueError, KeyError) as exc:
        parser.error(str(exc))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    save_json(args.out, {"suite": baseline[0]["suite"], "comparisons": reports})
    for report in reports:
        label = report["variant"]["agent_label"]
        metrics = report["metrics"]
        print(f"{label}: score delta {metrics['score']['mean_delta']}, "
              f"time delta {metrics['time_ms']['median_delta']} ms, "
              f"token delta {metrics['tokens']['mean_delta']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
