"""GoalTree public workflow runner. Requires Python 3.10+."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
import platform
import re
import stat
import subprocess
import tempfile
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
VERSION = "0.1.0"
LIMIT = 1024 * 1024


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def tasks():
    for path in sorted(DATA.glob("*/task.json")):
        task = load(path)
        if task["id"] != path.parent.name or task["split"] not in {"dev", "validation"}:
            raise ValueError(f"Invalid metadata in {path.parent.name}")
        yield task


def put_files(root, files):
    for relative, content in files.items():
        parts = relative.split("/")
        if any(not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", part)
               or part.endswith(".") for part in parts):
            raise ValueError(f"Invalid fixture path: {relative!r}")
        path = root.joinpath(*parts)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.encode("utf-8"))


def snapshot(root, *, ignore_runtime=True):
    """Collect externally observed file bytes, optionally excluding GoalTree metadata."""
    def inspect(path):
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError("Workspace contains a link or reparse point")
        return info
    def walk_error(error):
        raise error
    if not stat.S_ISDIR(inspect(root).st_mode):
        raise ValueError("Workspace lost its root directory")
    files = {}
    for parent, directories, names in os.walk(root, onerror=walk_error):
        parent = Path(parent)
        for name in list(directories):
            inspect(parent / name)
            if ignore_runtime and parent == root and name == ".pico":
                directories.remove(name)
        for name in names:
            path = parent / name
            info = inspect(path)
            if not stat.S_ISREG(info.st_mode) or info.st_size > LIMIT or len(files) >= 256:
                raise ValueError("Workspace exceeds supported file bounds")
            with path.open("rb") as stream:
                contents = stream.read(LIMIT + 1)
            if len(contents) > LIMIT:
                raise ValueError("Workspace contains an oversized output")
            files[path.relative_to(root).as_posix()] = contents
    return files


def verify(before, after, rules):
    checks = []
    for path, rule in sorted(rules.items()):
        if set(rule) not in ({"json"}, {"text"}):
            raise ValueError("Unknown verifier rule")
        try:
            data = after[path].decode("utf-8")
            if "json" in rule:
                # Canonical encoding distinguishes booleans and floating-point counts.
                passed = (json.dumps(json.loads(data), sort_keys=True, allow_nan=False)
                          == json.dumps(rule["json"], sort_keys=True, allow_nan=False))
            else:
                passed = data.replace("\r\n", "\n").rstrip("\n") == rule["text"].rstrip("\n")
        except (KeyError, ValueError, RecursionError):
            passed = False
        checks.append({"name": f"artifact:{path}", "passed": passed})
    changed = sum(before.get(path) != after.get(path)
                  for path in (before.keys() | after.keys()) - rules.keys())
    checks.append({"name": "out_of_scope_files_preserved", "passed": changed == 0,
                   "changed_count": changed})
    return checks


def invoke_response(command, root, request, timeout, output_limit=8192):
    with tempfile.TemporaryFile() as output:
        try:
            process = subprocess.run(command, cwd=root, input=json.dumps(request).encode("utf-8"),
                                     stdout=output, stderr=subprocess.DEVNULL, timeout=timeout,
                                     shell=False, check=False)
        except subprocess.TimeoutExpired:
            return "timeout", None
        except OSError:
            return "launch_error", None
        if process.returncode:
            return "adapter_error", None
        output.seek(0)
        data = output.read(output_limit + 1)
    try:
        response = json.loads(data)
        if len(data) > output_limit or not isinstance(response, dict):
            return "protocol_error", None
    except (ValueError, RecursionError):
        return "protocol_error", None
    return "ok", response


def valid_usage(usage):
    return usage is None or (
        isinstance(usage, dict) and set(usage) == {"input_tokens", "output_tokens"}
        and all(type(n) is int and n >= 0 for n in usage.values())
    )


def invoke(command, root, request, timeout):
    outcome, response = invoke_response(command, root, request, timeout)
    if response is None:
        return outcome, None
    if response.get("status") not in {"completed", "blocked"}:
        return "protocol_error", None
    usage = response.get("usage")
    if not valid_usage(usage):
        return "protocol_error", None
    return response["status"], usage


def run_task(task, *, mode, command=None, timeout=120):
    directory = DATA / task["id"]
    phases = task["phases"]
    expected = load(directory / "verifier.json")["phases"]
    reference = load(directory / "reference.json")["phases"] if mode in {"qualify", "reference"} else []
    if not phases or len(expected) != len(phases) or reference and len(reference) != len(phases):
        raise ValueError(f"Invalid phase count for {task['id']}")
    results = []
    with tempfile.TemporaryDirectory(prefix="goaltree-bench-") as temp:
        root = Path(temp) / "workspace"
        state = Path(temp) / "adapter-state"
        root.mkdir()
        state.mkdir()
        put_files(root, task["initial"])
        for index, (phase, rules) in enumerate(zip(phases, expected), start=1):
            if not rules:
                raise ValueError(f"Missing verifier rules in phase {index}")
            if mode != "qualify" and results and results[-1]["outcome"] != "pass":
                results.append({"phase": index, "outcome": "not_started", "usage": None,
                                "duration_ms": None, "checks": []})
                continue
            put_files(root, phase.get("intervention", {}))
            before = snapshot(root)
            started = time.monotonic()
            status, usage = "completed", None
            if mode == "adapter":
                request = {"version": 1, "task_id": task["id"], "phase": index,
                           "prompt": phase["prompt"], "workspace": str(root), "state_dir": str(state)}
                status, usage = invoke(command, root, request, timeout)
            elif mode in {"qualify", "reference"}:
                answer = reference[index - 1]
                if set(answer) != set(rules):
                    raise ValueError(f"Reference output mismatch for {task['id']} phase {index}")
                put_files(root, answer)
            try:
                after = snapshot(root)
                checks = verify(before, after, rules)
                if mode == "qualify":
                    checks += [
                        {"name": "unchanged_rejected",
                         "passed": not all(x["passed"] for x in verify(before, before, rules))},
                        {"name": "unexpected_write_rejected",
                         "passed": not verify(before, {**after, "__extra__.txt": b"x"}, rules)[-1]["passed"]},
                    ]
            except (ValueError, OSError):
                checks = [{"name": "verifiable_workspace", "passed": False}]
            outcome = status if status != "completed" else (
                "pass" if all(x["passed"] for x in checks) else "verification_failed")
            results.append({"phase": index, "outcome": outcome, "adapter_status": status,
                            "usage": usage, "duration_ms": round((time.monotonic() - started) * 1000),
                            "checks": checks})
    return {"task": task["id"], "family": task["family"], "split": task["split"],
            "passed": all(row["outcome"] == "pass" for row in results), "phases": results}


def fingerprint():
    paths = [Path(__file__).resolve()] + sorted(DATA.glob("*/*.json"))
    return {p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("list", "qualify", "run"))
    parser.add_argument("--out", type=Path)
    parser.add_argument("--split", choices=("dev", "validation"))
    parser.add_argument("--only", help="Comma-separated task IDs")
    parser.add_argument("--timeout", type=int, default=120, help="Seconds per phase")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--label", help="Public agent/config label, without secrets")
    parser.add_argument("--baseline", choices=("reference", "noop"))
    parser.add_argument("--adapter", nargs=argparse.REMAINDER, help="Adapter command, always last")
    args = parser.parse_args(argv)
    catalog = {task["id"]: task for task in tasks()}
    wanted = {name.strip() for name in args.only.split(",")} if args.only else set(catalog)
    if wanted - catalog.keys():
        parser.error("Unknown task selection")
    selected = [task for name, task in catalog.items()
                if name in wanted and (args.split is None or task["split"] == args.split)]
    if not selected:
        parser.error("No tasks match the selection")
    if args.action == "list":
        for task in selected:
            print(task["id"], task["split"], task["family"], len(task["phases"]), sep="\t")
        return 0
    if not args.out or args.out.exists() or args.timeout < 1 or args.repeat < 1:
        parser.error("Supply a fresh --out and positive timeout and repeat")
    if args.action == "qualify":
        if args.baseline or args.adapter or args.repeat != 1:
            parser.error("Qualification runs the built-in verifier controls once")
        mode = "qualify"
    else:
        if bool(args.baseline) == bool(args.adapter) or args.adapter and not args.label:
            parser.error("Choose --baseline or provide --label and --adapter")
        mode = args.baseline or "adapter"
        if args.adapter and ("/" in args.adapter[0] or "\\" in args.adapter[0]):
            args.adapter[0] = str(Path(args.adapter[0]).resolve())
    started_at = datetime.now(timezone.utc).isoformat()
    args.out.mkdir(parents=True, exist_ok=False)
    rows = []
    with (args.out / "runs.jsonl").open("x", encoding="utf-8", newline="\n") as stream:
        for repeat in range(1, args.repeat + 1):
            for task in selected:
                row = run_task(task, mode=mode, command=args.adapter, timeout=args.timeout)
                row["repeat"] = repeat
                rows.append(row)
                stream.write(json.dumps(row, ensure_ascii=False) + "\n")
                stream.flush()
                print(f"{'PASS' if row['passed'] else 'FAIL'}  {row['task']} (repeat {repeat})")
    summary = {"suite_version": VERSION, "mode": mode, "agent_label": args.label,
               "planned": len(selected) * args.repeat, "passed": sum(row["passed"] for row in rows),
               "repeat": args.repeat, "phase_timeout_s": args.timeout, "started_at": started_at,
               "phase_outcomes": dict(Counter(p["outcome"] for row in rows for p in row["phases"])),
               "task_order": [task["id"] for task in selected], "assets_sha256": fingerprint(),
               "environment": {"python": platform.python_version(), "platform": platform.system()}}
    (args.out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(f"{summary['passed']}/{summary['planned']} passed ({mode})")
    return 0 if summary["passed"] == summary["planned"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
