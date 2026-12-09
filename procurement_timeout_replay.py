"""Reproduce batch timeouts with a local slow model endpoint."""
import argparse
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
from threading import Thread
import time
from unittest.mock import patch

import repeat_benchmark as bench


FAMILY = "procurement_guardrails"
OUTER_SECONDS = 3
PROVIDER_DELAY_SECONDS = 4
JUDGMENT_SECONDS = 0.18
BATCH_MODEL_SECONDS = 0.30


@contextmanager
def slow_provider():
    started = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            started.append(request["model"])
            time.sleep(PROVIDER_DELAY_SECONDS)
            body = json.dumps({"model": request["model"], "choices": [{
                "message": {"role": "assistant", "content": '{"po":"P-A","evidence":"Legacy replacement part"}'},
            }]}).encode()
            try:
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)
            except OSError:
                pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/v1", started
        finally:
            server.shutdown()
            thread.join()


def make_scenarios(policy):
    def order(key, cents, description):
        return {"id": key, "supplier": "Juniper", "currency": "USD", "sku": key,
                "description": description, "unit_price_cents": cents, "received": 2, "booked": 0}

    def invoice(key, qty, cents, *, po=None, note=""):
        return {"id": key, "invoice_no": key, "supplier": "Juniper", "currency": "USD",
                "quantity": qty, "total_cents": cents, "po": po, "sku": None, "note": note}

    orders = [order("P-A", 100, "Pump motor"), order("P-B", 150, "Cooling hose"), order("P-I", 300, "Fan")]
    early = invoice("pending-a", 2, 200, note="Legacy replacement part from the lift")
    tied = invoice("dependent-a", 1, 100, po="P-A")
    independent = invoice("independent", 1, 300, po="P-I")
    for key, fallback, invoices in (
        ("timeout_worker", False, [early, tied, independent]),
        ("timeout_worker_and_teacher", True, [early, tied, independent]),
        ("timeout_multiple_pending", True, [
            early, invoice("pending-b", 2, 300, note="The item requested during the freezer rebuild"),
            tied, invoice("dependent-b", 1, 150, po="P-B"), independent,
        ]),
    ):
        lines = {}
        for row in invoices:
            code = ("unresolved_description" if row["id"].startswith("pending") else
                    "depends_on_unresolved_invoice" if row["id"].startswith("dependent") else "matched")
            lines[row["id"]] = {"status": "matched" if code == "matched" else "held", "reason": code,
                                "po": row["po"] if code == "matched" else None}
        draft = {field: independent[field] for field in ("po", "supplier", "currency", "quantity", "total_cents")}
        case = {"id": key, "kind": "model_timeout", "files": {
            "policy.txt": policy, "orders.json": json.dumps(orders), "invoices.json": json.dumps(invoices),
        }}
        expected = {"status": "completed", "rules": {
            "reconciliation.json": {"json": {"lines": lines}},
            "posting_drafts.json": {"json": {"drafts": {"independent": draft}}},
        }}
        yield case, expected, fallback


def run_variant(adapter, out, family, case, expected, fallback, workflow, bounded):
    label = "bounded" if bounded else "outer-timeout-only"
    state = out / "state" / case["id"] / label
    with slow_provider() as (base_url, requests), patch.dict("os.environ", {
        "GOALTREE_PROCUREMENT_FIXTURE_KEY": "local-fixture",
        "NO_PROXY": "127.0.0.1",
    }):
        command = [sys.executable, str(adapter), "--state-dir", str(state), "--timeout", "10",
                   "--teacher-model", "fixture-teacher", "--worker-model", "fixture-worker",
                   "--teacher-base-url", base_url, "--worker-base-url", base_url,
                   "--teacher-key-env", "GOALTREE_PROCUREMENT_FIXTURE_KEY",
                   "--worker-key-env", "GOALTREE_PROCUREMENT_FIXTURE_KEY",
                   "--procurement-model-seconds", str(BATCH_MODEL_SECONDS if bounded else 10),
                   "--procurement-judgment-seconds", str(JUDGMENT_SECONDS if bounded else 10)]
        if not fallback:
            command.append("--no-escalation")
        row, _ = bench.trial(family, case, expected, stage="execute", mode="reuse",
                             workflow=workflow, command=command, timeout=OUTER_SECONDS)
        observed_requests = list(requests)
    stages = state / ".pico" / "repeat" / f"procurement-guardrails-{case['id'].replace('_', '-')}" / "stages.jsonl"
    if stages.exists():
        trace = [json.loads(line) for line in stages.read_text(encoding="utf-8").splitlines()]
    else:
        trace = []
    model_stages = [entry for entry in trace if entry["stage"] in {"procurement_match", "procurement_escalate"}]
    expected_requests = ["fixture-worker", "fixture-teacher"] if bounded and fallback else ["fixture-worker"]
    if bounded:
        passed = (row["passed"] and row["duration_ms"] < OUTER_SECONDS * 1000
                  and observed_requests == expected_requests and bool(model_stages)
                  and all(entry["status"] in {"failed", "skipped"} for entry in model_stages))
    else:
        passed = (observed_requests == expected_requests and row["calls"][0]["result"] == "timeout"
                  and not row["outputs_sha256"])
    return {"variant": label, "checks_passed": passed, "provider_requests": observed_requests,
            "model_stages": model_stages, "trial": row}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--goaltree", required=True, type=Path)
    parser.add_argument("--frozen-from", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)
    args.out = args.out.resolve()
    adapter = args.goaltree.resolve() / "scripts" / "goaltree_repeat_adapter.py"
    if args.out.exists() or not adapter.is_file():
        parser.error("supply a fresh output directory and a GoalTree checkout with its adapter")
    entry = bench.load_families()[FAMILY]
    family, cases, _ = entry
    try:
        workflow = bench.load_frozen(args.frozen_from, [entry])[FAMILY]
    except (OSError, ValueError, KeyError) as error:
        parser.error(str(error))
    args.out.mkdir(parents=True)
    pairs = []
    for case, expected, fallback in make_scenarios(cases[family["demonstration"]]["files"]["policy.txt"]):
        pair = {"scenario": case["id"]}
        for bounded in (False, True):
            variant = run_variant(adapter, args.out, family, case, expected, fallback, workflow, bounded)
            pair[variant["variant"]] = variant
        pairs.append(pair)
        print(f'{case["id"]}: ' + ("PASS" if all(arm["checks_passed"] for arm in pair.values()
                                                if isinstance(arm, dict)) else "FAIL"), flush=True)
    bench.save_json(args.out / "replay.json", {"outer_seconds": OUTER_SECONDS,
                    "provider_delay_seconds": PROVIDER_DELAY_SECONDS, "model_budget_seconds": BATCH_MODEL_SECONDS,
                    "judgment_seconds": JUDGMENT_SECONDS, "pairs": pairs})
    return int(any(not pair[key]["checks_passed"] for pair in pairs for key in ("outer-timeout-only", "bounded")))


if __name__ == "__main__":
    raise SystemExit(main())
