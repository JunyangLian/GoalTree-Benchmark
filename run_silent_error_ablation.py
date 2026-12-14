"""S1 Silent-Error Injection Ablation Harness on retail_after_sales_v2 (50 blind holdout cases).

Compares on the exact same 50 unseen cases and exact same schema-valid silent corruptions:
  - G2 (L1 syntax fallback only; no L2/L3/L4 semantic audit)
  - G3-Risk (L2 deterministic invariants + L3 high-risk semantic Teacher audit)
  - G3-Sampled (L2 + L3 + L4 25% random sampled Teacher audit)

Supports `--mode offline` (deterministic mechanics verification, 0 API cost) and
`--mode live` (real Teacher + Student OpenAI-compatible endpoints).
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import random
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "repeat_data" / "retail_after_sales_v2"

import compare_repeat  # noqa: E402
import retail_scoring  # noqa: E402

# Domain-agnostic compiled_workflow_v1 pipeline (runs inside GoalTree's AST + subprocess sandbox)
RETAIL_V2_PIPELINE = """
import json
import re
from datetime import datetime

def _parse_time(v):
    return datetime.fromisoformat(v)

def _policy_version(policy, order_time):
    for ver, rules in sorted(policy.items()):
        start = _parse_time(rules["effective_from"])
        end = rules.get("effective_to")
        if start <= order_time and (end is None or order_time <= _parse_time(end)):
            return ver, rules
    return "v1", {}

def _evidence(mid, oid, lno, ver, cid=None):
    ev = [f"messages.json:{mid}", f"orders.json:{oid}:{lno}", f"policy.json:{ver}"]
    if cid:
        ev.append(f"cancellations.json:{cid}")
    return sorted(ev)

def run(inputs, extracted):
    orders = {o["order_id"]: o for o in json.loads(inputs["orders.json"])["orders"]}
    messages = {m["message_id"]: m for m in json.loads(inputs["messages.json"])["messages"]}
    cancels = json.loads(inputs["cancellations.json"]).get("cancellations", [])
    policy = json.loads(inputs["policy.json"])
    reviews = {}
    items = []
    invariants = []

    for idx, entry in enumerate(extracted.get("items") or []):
        mid = entry["message_id"]
        sku = entry["sku"]
        action = entry["action"]
        qty = int(entry["quantity"])
        msg = messages.get(mid)
        if msg is None:
            continue
        order = orders.get(msg["order_id"])
        key = f"{mid}#{sku}"
        text_low = (msg.get("text") or "").lower()

        # L2 deterministic cross-field invariants (catch obvious silent semantic mismatches cheaply)
        asks_refund_cue = any(w in text_low for w in ("refund", "money back", "return"))
        asks_exchange_cue = any(w in text_low for w in ("exchange", "swap", "replacement"))
        non_req_cue = any(w in text_low for w in ("no return needed", "keeping all items", "arrived safely"))
        if non_req_cue:
            invariants.append({"item_id": key, "rule": "no_item_on_benign_message", "passed": False,
                               "detail": "message contains explicit non-return cue"})
        elif action == "refund" and asks_exchange_cue and not asks_refund_cue:
            invariants.append({"item_id": key, "rule": "action_matches_text_cue", "passed": False,
                               "detail": "extracted refund but text only cues exchange"})
        elif action == "exchange" and asks_refund_cue and not asks_exchange_cue:
            invariants.append({"item_id": key, "rule": "action_matches_text_cue", "passed": False,
                               "detail": "extracted exchange but text only cues refund"})
        else:
            invariants.append({"item_id": key, "rule": "action_matches_text_cue", "passed": True, "detail": "ok"})

        lines = [ln for ln in (order["lines"] if order else []) if ln["sku"] == sku]
        ver, rules = _policy_version(policy, _parse_time(order["order_time"])) if order else ("v1", {})
        if not order or len(lines) != 1:
            lno = lines[0]["line_no"] if lines else 0
            decision, reason, refund, cid = "hold", "insufficient_evidence", 0, None
        else:
            line = lines[0]
            lno = line["line_no"]
            cust = order.get("customer")
            cid = None
            # L2 invariant: check whether at least one content word from matched SKU description appears in message
            desc_words = [w for w in re.findall(r"[a-z]+", line["description"].lower()) if len(w) > 3]
            if desc_words and not any(w in text_low for w in desc_words):
                invariants.append({"item_id": key, "rule": "sku_description_grounding", "passed": False,
                                   "detail": f"SKU {sku} description words absent from message"})
            if cust is None or msg.get("customer") != cust:
                decision, reason, refund = "hold", "identity_unverified", 0
            else:
                match = next((c for c in cancels
                              if c.get("sku") == line["sku"]
                              and c.get("quantity") == line["quantity"]
                              and c.get("unit_price_pence") == line["unit_price_pence"]
                              and c.get("original_order_id") in (None, order["order_id"])
                              and c.get("customer") in (None, cust)), None)
                if match is not None:
                    cid = match.get("cancellation_id")
                    if match.get("customer") is None and match.get("original_order_id") is None:
                        decision, reason, refund = "hold", "insufficient_evidence", 0
                    else:
                        decision, reason, refund = "reject", "already_cancelled", 0
                else:
                    days = (_parse_time(msg["received_time"]) - _parse_time(order["order_time"])).total_seconds() / 86400
                    window = rules.get(f"{action}_days", 0)
                    if days > window:
                        decision, reason, refund = "reject", "outside_window", 0
                    elif qty <= 0 or qty > line["quantity"]:
                        decision, reason, refund = "hold", "invalid_quantity", 0
                    elif (action == "refund" and rules.get("manual_review_refund_pence") is not None
                          and qty * line["unit_price_pence"] >= rules["manual_review_refund_pence"]):
                        decision, reason, refund = "hold", "manual_review", 0
                    else:
                        decision, reason = action, "within_policy"
                        refund = qty * line["unit_price_pence"] if decision == "refund" else 0
        oid = order["order_id"] if order else msg["order_id"]
        reviews[key] = {
            "order_id": oid, "line_no": lno, "sku": sku, "decision": decision,
            "quantity": qty, "refund_pence": refund, "policy_version": ver,
            "reason": reason, "evidence": _evidence(mid, oid, lno, ver, cid),
        }
        items.append({
            "item_id": key,
            "extracted_index": idx,
            "source_text": msg.get("text", ""),
            "decision": decision,
            "reason": reason,
            "refund_pence": refund,
            "action": action,
            "sku": sku,
            "quantity": qty,
        })

    return {
        "status": "completed",
        "writes": {"after_sales_review.json": json.dumps({"reviews": reviews}, ensure_ascii=False)},
        "items": items,
        "invariants": invariants,
        "audit_targets": [],
    }
"""


def build_compiled_spec(policy_json_text: str, *, enable_l2: bool, enable_l3: bool, sample_rate: float) -> dict:
    high_risk = (
        [
            {"name": "monetary_refund_payout", "field": "decision", "eq": "refund"},
            {"name": "manual_review_or_invalid_qty", "field": "reason", "in": ["manual_review", "invalid_quantity"]},
        ]
        if enable_l3
        else []
    )
    return {
        "kind": "compiled_workflow_v1",
        "version": 1,
        "family": "retail_after_sales_v2",
        "pinned_digests": {"policy.json": hashlib.sha256(policy_json_text.encode("utf-8")).hexdigest()},
        "pipeline_code": RETAIL_V2_PIPELINE,
        "extract_contract": {
            "required": True,
            "student_prompt": (
                "Extract every refund or exchange request from messages.json using exact SKUs from orders.json. "
                "Ignore benign inquiries or compliments (return empty items list when no return/exchange is requested)."
            ),
            "input_files": ["messages.json", "orders.json"],
            "item_schema": {
                "required_fields": ["message_id", "sku", "action", "quantity"],
                "field_types": {"message_id": "str", "sku": "str", "action": "str", "quantity": "pos_int"},
                "field_enums": {"action": ["refund", "exchange"]},
                "allow_empty": True,
            },
            "normalization": ["fenced_json", "wrapper_object_array", "item_array"],
        },
        "audit_policy": {
            "check_invariants": enable_l2,
            "high_risk_conditions": high_risk,
            "sample_rate": sample_rate,
            "max_silent_disagreement_rate": 0.15,
            "audit_prompt": (
                "Verify whether student_extracted (sku, action, quantity) matches source_text. "
                "If source_text is a benign inquiry with no refund/exchange request, set verdict='OVERRIDE', "
                "corrected_item=null, drop_item=true."
            ),
        },
    }


def _ground_truth_items(expected_judge: dict) -> list[dict]:
    items = []
    for key, rev in expected_judge["items"].items():
        mid, sku = key.split("#", 1)
        # Reconstruct true action from decision/refund_pence or infer from message text later
        action = rev["decision"] if rev["decision"] in ("refund", "exchange") else "refund"
        items.append({"message_id": mid, "sku": sku, "action": action, "quantity": rev["quantity"]})
    return items


def _infer_true_items_from_case(case: dict, judge: dict) -> list[dict]:
    messages = {m["message_id"]: m for m in json.loads(case["files"]["messages.json"])["messages"]}
    orders = {o["order_id"]: o for o in json.loads(case["files"]["orders.json"])["orders"]}
    items = []
    for key, rev in judge["items"].items():
        mid, sku = key.split("#", 1)
        msg_text = messages[mid]["text"].lower()
        order = orders[rev["order_id"]]
        line = next(ln for ln in order["lines"] if ln["sku"] == sku)
        desc_snip = line["description"].lower().split()[0]
        if rev["decision"] in ("refund", "exchange"):
            action = rev["decision"]
        elif ("exchange" in msg_text or "swap" in msg_text or "replacement" in msg_text) and "refund" not in msg_text:
            action = "exchange"
        else:
            action = "refund"
        items.append({"message_id": mid, "sku": sku, "action": action, "quantity": rev["quantity"], "_desc": desc_snip})
    return [{k: v for k, v in it.items() if k != "_desc"} for it in items]


def make_case_silent_injector(rate: float, seed: int, case: dict, judge: dict):
    """Inject deterministic, 100% schema-valid silent semantic errors into student extractions."""
    prng = random.Random(f"s1|{seed}|{case['id']}")
    injected_count = [0]

    def _inject(items: list[dict], inputs: dict[str, str]) -> list[dict]:
        orders = json.loads(inputs["orders.json"])["orders"]
        messages = json.loads(inputs["messages.json"])["messages"]
        corrupted = copy.deepcopy(items)
        # Case A: Pure negative non-request case — hallucinate a plausible refund with probability `rate`
        if not corrupted and messages and orders and orders[0]["lines"]:
            if prng.random() < rate:
                line = orders[0]["lines"][0]
                corrupted.append({
                    "message_id": messages[0]["message_id"],
                    "sku": line["sku"],
                    "action": "refund",
                    "quantity": 1,
                })
                injected_count[0] += 1
            return corrupted

        for item in corrupted:
            if prng.random() >= rate:
                continue
            order = orders[0] if orders else None
            mode = prng.choice(["action_swap", "sibling_sku", "qty_change"])
            if mode == "sibling_sku" and order and len(order["lines"]) >= 2:
                other = next((ln for ln in order["lines"] if ln["sku"] != item["sku"]), None)
                if other is not None and not any(x["sku"] == other["sku"] and x["message_id"] == item["message_id"] for x in corrupted):
                    item["sku"] = other["sku"]
                    injected_count[0] += 1
                    continue
            if mode == "qty_change" and order:
                line = next((ln for ln in order["lines"] if ln["sku"] == item["sku"]), None)
                if line and line["quantity"] >= 2:
                    item["quantity"] = 2 if item["quantity"] == 1 else 1
                    injected_count[0] += 1
                    continue
            # Default: action swap (refund <-> exchange)
            item["action"] = "exchange" if item["action"] == "refund" else "refund"
            injected_count[0] += 1
        return corrupted

    return _inject, injected_count


def _live_chat(base_url: str, api_key: str | None, model: str, timeout: int):
    def _fn(prompt: str) -> str:
        req = urllib.request.Request(
            base_url.rstrip("/") + "/chat/completions",
            data=json.dumps({"model": model, "temperature": 0, "max_tokens": 2048,
                             "messages": [{"role": "user", "content": prompt}]}, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {api_key}"} if api_key else {})},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            api = json.loads(resp.read().decode("utf-8"))
        return api["choices"][0]["message"].get("content") or ""
    return _fn


def run_ablation(goaltree_root: Path, *, mode: str, inject_rate: float, seed: int,
                 teacher_fn=None, student_fn=None) -> dict:
    sys.path.insert(0, str(goaltree_root.resolve()))
    from pico.compiled_runner import execute_compiled_workflow  # noqa: E402
    from pico.workflow_compiler import compile_compiled_workflow  # noqa: E402

    cases_doc = json.loads((DATA / "cases.json").read_text(encoding="utf-8"))
    judges = json.loads((DATA / "verifier.json").read_text(encoding="utf-8"))
    holdout_cases = [c for c in cases_doc["cases"] if c["split"] == "holdout"]
    policy_text = holdout_cases[0]["files"]["policy.json"]

    arms = {
        "G2_no_semantic_audit": compile_compiled_workflow(
            build_compiled_spec(policy_text, enable_l2=False, enable_l3=False, sample_rate=0.0)
        ),
        "G3_risk_L2_L3_audit": compile_compiled_workflow(
            build_compiled_spec(policy_text, enable_l2=True, enable_l3=True, sample_rate=0.0)
        ),
        "G3_full_L2_L3_L4_25pct": compile_compiled_workflow(
            build_compiled_spec(policy_text, enable_l2=True, enable_l3=True, sample_rate=0.25)
        ),
    }

    results_by_arm = {}
    per_case_pass = {arm: [] for arm in arms}

    for arm_name, spec in arms.items():
        passed_cases = 0
        total_items = 0
        injected_total = 0
        audits_total = 0
        overrides_total = 0
        false_approvals = 0

        for idx, case in enumerate(holdout_cases):
            judge = judges[case["id"]]
            true_items = _infer_true_items_from_case(case, judge)
            total_items += max(1, len(true_items))
            injector, inj_counter = make_case_silent_injector(inject_rate, seed, case, judge)

            if mode == "offline":
                def _offline_student(_prompt, _true=true_items):
                    return json.dumps({"items": _true}, ensure_ascii=False)

                def _offline_teacher_auditor(audit_prompt, _true=true_items):
                    # Exact semantic oracle comparing student_extracted against true items
                    ctx = json.loads(audit_prompt.split("\n\n")[-1])
                    stu = ctx.get("student_extracted") or {}
                    if not _true:
                        return json.dumps({"verdict": "OVERRIDE", "corrected_item": None, "drop_item": True, "reason": "non_request_message"})
                    match = next((t for t in _true if t["message_id"] == stu.get("message_id") and t["sku"] == stu.get("sku")), None)
                    if match is None:
                        match = next((t for t in _true if t["message_id"] == stu.get("message_id")), _true[0])
                    if stu == match:
                        return json.dumps({"verdict": "PASS", "corrected_item": None, "reason": "verified"})
                    return json.dumps({"verdict": "OVERRIDE", "corrected_item": match, "reason": "corrected_silent_error"})

                active_student = _offline_student
                active_teacher = None if arm_name == "G2_no_semantic_audit" else _offline_teacher_auditor
            else:
                active_student = student_fn
                active_teacher = None if arm_name == "G2_no_semantic_audit" else teacher_fn

            res, _trace = execute_compiled_workflow(
                spec,
                case["files"],
                student_fn=active_student,
                teacher_fn=active_teacher,
                rng_seed=seed + idx,
                inject_silent_error=injector,
            )
            injected_total += inj_counter[0]
            audit_sum = res.get("audit_summary") or {}
            audits_total += int(audit_sum.get("audits_run", 0))
            overrides_total += int(audit_sum.get("overrides", 0))

            before = {k: v.encode("utf-8") for k, v in case["files"].items()}
            after = {**before, **{k: v.encode("utf-8") for k, v in (res.get("writes") or {}).items()}}
            checks = retail_scoring.score_retail(before, after, res, judge)
            grade = retail_scoring.retail_grade(checks, judge, res, protocol_ok=True)
            case_ok = all(c["passed"] for c in checks)
            if case_ok:
                passed_cases += 1
            if any(cap["reason"] in {"wrong_approval", "unexpected_review_keys"} for cap in grade["caps"]):
                false_approvals += 1
            per_case_pass[arm_name].append(case_ok)

        n = len(holdout_cases)
        results_by_arm[arm_name] = {
            "cases": n,
            "strict_passed": passed_cases,
            "strict_pass_rate": round(passed_cases / n, 4),
            "wilson_95ci": compare_repeat.wilson_ci(passed_cases, n),
            "false_approval_cases": false_approvals,
            "injected_silent_errors": injected_total,
            "audits_run": audits_total,
            "audit_coverage_per_item": round(audits_total / total_items, 4),
            "overrides_caught": overrides_total,
            "silent_error_catch_rate": round(overrides_total / injected_total, 4) if injected_total else None,
        }

    # Exact McNemar p-values comparing G3 arms against G2 baseline
    comparisons = {}
    g2_vec = per_case_pass["G2_no_semantic_audit"]
    for arm_name in ("G3_risk_L2_L3_audit", "G3_full_L2_L3_L4_25pct"):
        g3_vec = per_case_pass[arm_name]
        g2_only = sum(a and not b for a, b in zip(g2_vec, g3_vec))
        g3_only = sum(not a and b for a, b in zip(g2_vec, g3_vec))
        comparisons[f"{arm_name}_vs_G2"] = {
            "g2_only_pass": g2_only,
            "g3_only_pass": g3_only,
            "mcnemar_exact_p": compare_repeat.mcnemar_exact_p(g2_only, g3_only),
        }

    return {
        "benchmark": "retail_after_sales_v2",
        "split": "holdout",
        "mode": mode,
        "inject_rate": inject_rate,
        "seed": seed,
        "arms": results_by_arm,
        "comparisons": comparisons,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--goaltree", type=Path, default=ROOT.parent / "GoalTree")
    parser.add_argument("--mode", choices=("offline", "live"), default="offline")
    parser.add_argument("--inject-rate", type=float, default=0.25)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--teacher-base-url", default=None)
    parser.add_argument("--teacher-model", default=None)
    parser.add_argument("--teacher-key-env", default="GOALTREE_TEACHER_API_KEY")
    parser.add_argument("--student-base-url", default=None)
    parser.add_argument("--student-model", default=None)
    parser.add_argument("--student-key-env", default="GOALTREE_WORKER_API_KEY")
    parser.add_argument("--timeout", type=int, default=60)
    args = parser.parse_args(argv)

    t_fn = s_fn = None
    if args.mode == "live":
        if not (args.teacher_base_url and args.teacher_model and args.student_base_url and args.student_model):
            parser.error("--mode live requires teacher and student base-url and model")
        t_fn = _live_chat(args.teacher_base_url, os.environ.get(args.teacher_key_env), args.teacher_model, args.timeout)
        s_fn = _live_chat(args.student_base_url, os.environ.get(args.student_key_env), args.student_model, args.timeout)

    report = run_ablation(args.goaltree, mode=args.mode, inject_rate=args.inject_rate, seed=args.seed,
                          teacher_fn=t_fn, student_fn=s_fn)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
