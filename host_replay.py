"""Replay the GoalTree checkout's scripted host scenarios in a new batch."""
import argparse
import ast
import hashlib
import json
import subprocess
import sys
from pathlib import Path


def scenario_ids(script):
    for node in ast.parse(script.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and any(
            isinstance(name, ast.Name) and name.id == "SCENARIOS" for name in node.targets
        ) and isinstance(node.value, ast.Dict):
            return {ast.literal_eval(key) for key in node.value.keys}
    raise ValueError("GoalTree scenario catalog could not be read")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--goaltree", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--only", help="Comma-separated scenario IDs (default: all)")
    args = parser.parse_args()
    source = args.goaltree.resolve()
    runner = source / "benchmarks" / "agent_scenarios" / "run_scenarios.py"
    out = args.out.resolve()
    if not runner.is_file() or out.exists():
        parser.error("A compatible GoalTree checkout and a fresh --out directory are required")
    available = scenario_ids(runner)
    chosen = {item.strip() for item in args.only.split(",")} if args.only else available
    if not chosen or chosen - available:
        parser.error("Unknown GoalTree scenario ID")
    revision = subprocess.check_output(["git", "-C", str(source), "rev-parse", "HEAD"], text=True).strip()
    worktree_diff = subprocess.check_output(["git", "-C", str(source), "diff", "--binary", "HEAD"])
    out.mkdir(parents=True, exist_ok=False)
    files = [runner, *sorted(runner.parent.glob("_*.py"))]
    provenance = {"mode": "scripted_host_replay", "revision": revision,
                  "tracked_diff_sha256": hashlib.sha256(worktree_diff).hexdigest(),
                  "scenario_assets_sha256": {path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                                             for path in files}, "scenarios": sorted(chosen)}
    (out / "provenance.json").write_text(json.dumps(provenance, indent=2) + "\n", encoding="utf-8")
    command = [sys.executable, "-X", "utf8", str(runner), "--out", str(out),
               "--only", ",".join(sorted(chosen))]
    status = subprocess.run(command, cwd=source, check=False).returncode
    if status == 0:
        rows = json.loads((out / "summary.json").read_text(encoding="utf-8"))["results"]
        if len(rows) != len(chosen) or {row["scenario"] for row in rows} != chosen:
            raise RuntimeError("Host replay did not cover the selected scenarios")
    return status


if __name__ == "__main__":
    raise SystemExit(main())
