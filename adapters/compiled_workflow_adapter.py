"""Domain-agnostic compiled_workflow_v1 Benchmark adapter supporting G2, G3, G4, and S1.

Bridges GoalTree-Benchmark directly to GoalTree's zero-hardcoded-business-logic
compiler (`pico.workflow_compiler`) and L1-L4 audit runner (`pico.compiled_runner`).

Arms:
  - G2 (--arm G2): Compiled pipeline + Small model extraction (L1 syntax fallback only, NO L2/L3 audit)
  - G3 (--arm G3): Compiled pipeline + Small model extraction + L2/L3/L4 Teacher semantic audit
  - G4 (--arm G4): Compiled pipeline + Strong model extraction (attribution upper bound)
  - S1 (--inject-silent-error-rate > 0): Controlled schema-valid silent semantic error injection
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import random
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path


def _calc_cost(usage: dict | None, in_price: float | None, out_price: float | None) -> float | None:
    if usage is None or in_price is None or out_price is None:
        return None
    return round(
        (usage["input_tokens"] * in_price + usage["output_tokens"] * out_price) / 1_000_000.0,
        8,
    )


def _make_chat_fn(base_url: str, api_key: str | None, model: str, timeout: int, max_tokens: int,
                  call_log: list[dict], role_label: str, in_price: float | None, out_price: float | None):
    def _invoke(prompt: str) -> str:
        started = time.perf_counter()
        payload = {
            "model": model,
            "temperature": 0,
            "max_tokens": max_tokens,
            "messages": [{"role": "user", "content": prompt}],
        }
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        req = urllib.request.Request(
            base_url.rstrip("/") + "/chat/completions",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            api = json.loads(resp.read().decode("utf-8"))
        elapsed_ms = round((time.perf_counter() - started) * 1000)
        usage_raw = api.get("usage") or {}
        in_tok, out_tok = usage_raw.get("prompt_tokens"), usage_raw.get("completion_tokens")
        usage = (
            {"input_tokens": in_tok, "output_tokens": out_tok}
            if type(in_tok) is int and type(out_tok) is int and in_tok >= 0 and out_tok >= 0
            else None
        )
        call_log.append({
            "role": role_label,
            "model": api.get("model") or model,
            "duration_ms": elapsed_ms,
            "input_tokens": usage["input_tokens"] if usage else None,
            "output_tokens": usage["output_tokens"] if usage else None,
            "usage": usage,
            "cost_usd": _calc_cost(usage, in_price, out_price),
        })
        return api["choices"][0]["message"].get("content") or ""

    return _invoke


def make_silent_error_injector(rate: float, seed: int, case_id: str):
    """Inject schema-valid but semantically wrong fields (action swap / sibling SKU / qty)."""
    if rate <= 0.0:
        return None
    prng = random.Random(f"{seed}|{case_id}")

    def _inject(items: list[dict], inputs: dict[str, str]) -> list[dict]:
        corrupted = copy.deepcopy(items)
        orders_by_id = {}
        if "orders.json" in inputs:
            try:
                for order in json.loads(inputs["orders.json"]).get("orders", []):
                    orders_by_id[order["order_id"]] = order
            except ValueError:
                pass
        for item in corrupted:
            if prng.random() >= rate:
                continue
            # 1) Prefer action flip (refund <-> exchange) — still 100% schema-valid!
            if item.get("action") in ("refund", "exchange"):
                item["action"] = "exchange" if item["action"] == "refund" else "refund"
            elif isinstance(item.get("quantity"), int) and item["quantity"] >= 1:
                item["quantity"] = item["quantity"] + 1
        return corrupted

    return _inject


def _summarize_calls(call_log: list[dict], default_model: str) -> dict:
    known = [c["usage"] for c in call_log if c.get("usage") is not None]
    usage = (
        {
            "input_tokens": sum(u["input_tokens"] for u in known),
            "output_tokens": sum(u["output_tokens"] for u in known),
        }
        if call_log and len(known) == len(call_log)
        else None
    )
    costs = [c["cost_usd"] for c in call_log if c.get("cost_usd") is not None]
    cost_usd = round(sum(costs), 8) if call_log and len(costs) == len(call_log) else None
    return {
        "model": call_log[-1]["model"] if call_log else default_model,
        "model_calls": call_log,
        "usage": usage,
        "cost_usd": cost_usd,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--goaltree", required=True, type=Path, help="Path to GoalTree repo root")
    parser.add_argument("--arm", choices=("G2", "G3", "G4"), default="G3")
    parser.add_argument("--teacher-base-url", required=True)
    parser.add_argument("--teacher-model", required=True)
    parser.add_argument("--teacher-key-env", default="GOALTREE_TEACHER_API_KEY")
    parser.add_argument("--student-base-url", required=True)
    parser.add_argument("--student-model", required=True)
    parser.add_argument("--student-key-env", default="GOALTREE_WORKER_API_KEY")
    parser.add_argument("--timeout", type=int, default=60)
    parser.add_argument("--max-tokens", type=int, default=4096)
    parser.add_argument("--sample-rate", type=float, default=None, help="Override L4 audit_policy.sample_rate")
    parser.add_argument("--inject-silent-error-rate", type=float, default=0.0)
    parser.add_argument("--inject-seed", type=int, default=42)
    parser.add_argument("--teacher-in-price", type=float, default=None)
    parser.add_argument("--teacher-out-price", type=float, default=None)
    parser.add_argument("--student-in-price", type=float, default=None)
    parser.add_argument("--student-out-price", type=float, default=None)
    args = parser.parse_args(argv)

    sys.path.insert(0, str(args.goaltree.resolve()))
    from pico.compiled_runner import execute_compiled_workflow  # noqa: E402
    from pico.workflow_compiler import teacher_compile_workflow  # noqa: E402

    req = json.load(sys.stdin)
    stage = req["stage"]
    call_log: list[dict] = []
    teacher_fn = _make_chat_fn(
        args.teacher_base_url, os.environ.get(args.teacher_key_env), args.teacher_model,
        args.timeout, args.max_tokens, call_log, "teacher", args.teacher_in_price, args.teacher_out_price,
    )
    student_fn = _make_chat_fn(
        args.student_base_url, os.environ.get(args.student_key_env), args.student_model,
        args.timeout, args.max_tokens, call_log, "student", args.student_in_price, args.student_out_price,
    )

    try:
        if stage == "learn":
            demo = req.get("demonstration") or {}
            policy_files = tuple(name for name in sorted((req.get("inputs") or {}).keys()) if "policy" in name)
            spec = teacher_compile_workflow(
                teacher_fn,
                family=req["family"],
                task_description=req.get("prompt", ""),
                demo_inputs=req.get("inputs") or {},
                demo_expected_writes=demo.get("writes") or {},
                policy_files=policy_files,
            )
            workflow = {
                "name": f"{req['family']}-compiled",
                "family": req["family"],
                "steps": ["Extract fuzzy fields", "Run sandboxed pipeline", "Audit key outcomes"],
                "parameters": sorted((req.get("inputs") or {}).keys()),
                "outputs": req.get("output_paths") or ["after_sales_review.json"],
                "checks": ["L1 schema", "L2 invariants", "L3 high-risk semantic audit"],
                "escalations": ["L1 fallback", "L2/L3 semantic override", "policy drift"],
                "executable": spec,
            }
            out = {"status": "completed", "workflow": workflow, **_summarize_calls(call_log, args.teacher_model)}
            print(json.dumps(out, ensure_ascii=True, allow_nan=False))
            return 0

        if stage == "execute":
            spec = copy.deepcopy((req.get("workflow") or {}).get("executable") or {})
            if args.sample_rate is not None:
                spec.setdefault("audit_policy", {})["sample_rate"] = args.sample_rate
            if args.arm == "G2":
                # G2: disable L2/L3/L4 semantic audit (L1 fallback only)
                spec.setdefault("audit_policy", {}).update(
                    check_invariants=False, high_risk_conditions=[], sample_rate=0.0
                )
            active_student = teacher_fn if args.arm == "G4" else student_fn
            active_teacher = None if args.arm == "G2" else teacher_fn
            injector = make_silent_error_injector(args.inject_silent_error_rate, args.inject_seed, req.get("case_id", ""))
            result, _trace = execute_compiled_workflow(
                spec,
                req.get("inputs") or {},
                student_fn=active_student,
                teacher_fn=active_teacher,
                inject_silent_error=injector,
            )
            if result.get("status") == "drift_detected":
                result = {"status": "needs_review", "reason": "other", "writes": {}}
            out = {**result, **_summarize_calls(call_log, args.student_model)}
            print(json.dumps(out, ensure_ascii=True, allow_nan=False))
            return 0

        # Fallback demonstrate stage using teacher JSON reply
        raw = teacher_fn(
            f"Complete this task and return JSON {{\"status\":\"completed\",\"writes\":{{...}}}}:\n{json.dumps(req, ensure_ascii=False)}"
        )
        parsed = json.loads(raw.strip().strip("`"))
        out = {**parsed, **_summarize_calls(call_log, args.teacher_model)}
        print(json.dumps(out, ensure_ascii=True, allow_nan=False))
        return 0
    except Exception as exc:
        print(f"compiled_workflow_adapter error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
