"""Teacher-Synthesized Reusable Skill + Small-Model Agent Baseline (Arm E).

Evaluates whether distilling domain knowledge from the exact same `teach` + `dev`
examples into a natural-language `SKILL.md` (SOP, policy formulas, edge-case traps,
and JSON contract) suffices for a small ReAct+Python Student model — isolating the
independent value of compiling deterministic logic into AST-sandboxed code (`Arm F`).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))
import react_python_baseline  # noqa: E402


def build_skill_synthesis_prompt(
    *,
    task_prompt: str,
    teach_cases: list[dict],
    dev_cases: list[dict],
    verifier_map: dict,
) -> str:
    examples = []
    for case in [*teach_cases, *dev_cases]:
        cid = case["id"]
        judge = verifier_map.get(cid) or {}
        examples.append({
            "case_id": cid,
            "split": case["split"],
            "stratum": case.get("stratum"),
            "inputs": case["files"],
            "expected_reviews": {
                k: {
                    "order_id": v.get("order_id"),
                    "line_no": v.get("line_no"),
                    "sku": v.get("sku"),
                    "decision": v.get("decision"),
                    "quantity": v.get("quantity"),
                    "refund_pence": v.get("refund_pence"),
                    "reason": v.get("reason"),
                    "evidence": v.get("evidence"),
                }
                for k, v in (judge.get("items") or {}).items()
            },
        })
    return (
        "You are an expert Agent Architect writing a reusable, domain-accurate `SKILL.md` "
        "standard operating procedure for a smaller 7B Student Agent with `run_python` and `submit_result`.\n"
        "From ONLY the task prompt and verified teach/dev examples below, distill a crisp, self-contained "
        "Markdown playbook (`SKILL.md`) covering:\n"
        "1. Step-by-step execution workflow (use `run_python` cleanly to inspect files & compute values, then `submit_result`).\n"
        "2. Exact policy rules, date-window bounds, integer pence rounding/arithmetic, and cancellation guards.\n"
        "3. Tricky edge cases: duplicate/sibling SKUs, multi-item messages, implicit quantity defaults, missing/invalid fields, and negative non-request inquiries (`{\"reviews\": {}}`).\n"
        "4. Exact `after_sales_review.json` key naming, field types, and `evidence` quoting conventions.\n"
        "5. Concise, copy-pasteable Python helper patterns the Student can run inside `run_python`.\n\n"
        f"Task prompt:\n{task_prompt}\n\n"
        f"Teach + Dev examples ({len(examples)} cases, zero holdout data):\n"
        f"{json.dumps(examples, ensure_ascii=False)}\n\n"
        "Return ONLY the Markdown content of `SKILL.md`."
    )


def synthesize_skill(
    teacher_call_fn: Callable[[str], str],
    *,
    task_prompt: str,
    teach_cases: list[dict],
    dev_cases: list[dict],
    verifier_map: dict,
) -> str:
    prompt = build_skill_synthesis_prompt(
        task_prompt=task_prompt,
        teach_cases=teach_cases,
        dev_cases=dev_cases,
        verifier_map=verifier_map,
    )
    return str(teacher_call_fn(prompt) or "").strip()


def run_skill_agent(adapter_request: dict, args, skill_markdown: str) -> dict:
    extra = (
        "Reusable Domain Skill (`SKILL.md` — follow this SOP strictly when running `run_python` and `submit_result`):\n\n"
        + skill_markdown.strip()
    )
    return react_python_baseline.run_react_python(
        adapter_request,
        args,
        extra_system_prompt=extra,
    )
