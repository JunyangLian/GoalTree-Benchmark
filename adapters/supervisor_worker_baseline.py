"""Conventional Multi-Agent Baseline (Arm C): Strong Supervisor + Small Worker Agents.

Mirrors the classic LangGraph / AutoGen / CrewAI Supervisor-Worker pattern per case
(without cross-case workflow compilation):
  - Supervisor (strong model) decomposes the task, delegates sub-execution to the small
    Worker (with isolated Python REPL access), reviews the Worker's draft, optionally
    requests revision (up to max_worker_delegations), or verifies/finalizes `submit_result`.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import react_python_baseline  # noqa: E402

SUPERVISOR_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "delegate_to_worker",
            "description": (
                "Delegate extraction, computation, or revision work to the small Worker agent "
                "(which has access to the task files and an isolated Python 3 REPL). "
                "Returns the Worker's drafted status and writes."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "instruction": {
                        "type": "string",
                        "description": "Clear execution/revision brief specifying what to compute, verify, and format.",
                    }
                },
                "required": ["instruction"],
            },
        },
    },
    react_python_baseline.TOOLS[0],  # run_python
    react_python_baseline.TOOLS[1],  # submit_result
]

SUPERVISOR_SYSTEM = (
    "You are the Supervisor Agent in a Supervisor-Worker multi-agent team.\n"
    "Workflow:\n"
    "1. First call `delegate_to_worker` with clear step-by-step instructions (including policy checks, "
    "exact fields/types, edge cases, and output paths) so the small Worker executes the batch.\n"
    "2. Carefully inspect the Worker's returned draft against the task prompt and input files "
    "(you may use `run_python` to spot-check or validate JSON schema/calculations).\n"
    "3. If the Worker draft has errors and delegation budget remains, call `delegate_to_worker` once "
    "with targeted revision feedback; or fix and call `submit_result` directly once verified."
)

WORKER_SYSTEM = (
    "You are the Worker Agent assigned by a Supervisor. All task input files exist in the current "
    "working directory of `run_python`. Follow the Supervisor's instruction faithfully: use `run_python` "
    "to parse files, compute exact dates/amounts/policy decisions, verify valid JSON output, and call "
    "`submit_result` with your verified deliverable `writes`."
)


def _run_worker_subtask(inputs: dict[str, str], prompt_text: str, output_paths: list[str],
                        instruction: str, args, model_calls: list[dict]) -> dict:
    worker_user = (
        f"Supervisor instruction:\n{instruction}\n\n"
        f"Task prompt:\n{prompt_text}\n\n"
        f"Required output paths: {output_paths}\n"
        f"Available input files in cwd: {sorted(inputs.keys())}\n\n"
        f"Input previews:\n{json.dumps(inputs, ensure_ascii=False)[:12000]}"
    )
    messages = [
        {"role": "system", "content": WORKER_SYSTEM},
        {"role": "user", "content": worker_user},
    ]
    worker_key = os.environ.get(args.worker_key_env)
    submitted = None
    worker_max_steps = int(getattr(args, "worker_max_steps", 4))

    for _ in range(worker_max_steps):
        api, call_meta = react_python_baseline._call_chat(
            args.worker_base_url,
            worker_key,
            args.worker_model,
            messages,
            args.timeout,
            args.worker_max_tokens,
            disable_thinking=bool(getattr(args, "worker_disable_thinking", False)),
            tools=react_python_baseline.TOOLS,
        )
        call_meta["role"] = "worker"
        call_meta["cost_usd"] = react_python_baseline._calc_cost(
            call_meta["usage"], getattr(args, "worker_in_price", None), getattr(args, "worker_out_price", None)
        )
        model_calls.append(call_meta)
        msg = api["choices"][0]["message"]
        messages.append(msg)
        tool_calls = msg.get("tool_calls") or []
        if not tool_calls:
            try:
                parsed = json.loads((msg.get("content") or "").strip())
                if isinstance(parsed, dict) and parsed.get("status") in {"completed", "needs_review"}:
                    submitted = parsed
                    break
            except ValueError:
                messages.append({
                    "role": "user",
                    "content": "Call `submit_result` with your drafted JSON writes now.",
                })
                continue

        for tc in tool_calls:
            fn = tc["function"]
            try:
                fn_args = json.loads(fn.get("arguments") or "{}")
            except ValueError as exc:
                messages.append({"role": "tool", "tool_call_id": tc["id"], "content": f"Invalid JSON args: {exc}"})
                continue
            if fn["name"] == "run_python":
                output = react_python_baseline._run_python_in_temp(
                    inputs, str(fn_args.get("code") or ""), timeout=args.python_timeout
                )
                messages.append({"role": "tool", "tool_call_id": tc["id"], "content": output})
            elif fn["name"] == "submit_result":
                submitted = {
                    "status": fn_args.get("status", "completed"),
                    "writes": fn_args.get("writes") or {},
                    **({"reason": fn_args["reason"]} if fn_args.get("reason") else {}),
                }
                messages.append({"role": "tool", "tool_call_id": tc["id"], "content": "Draft submitted to Supervisor."})
                break
            else:
                messages.append({"role": "tool", "tool_call_id": tc["id"], "content": f"Unknown tool: {fn['name']}"})
        if submitted is not None:
            break

    if submitted is None:
        return {
            "worker_status": "step_limit_exhausted",
            "writes": {},
            "note": f"Worker exhausted {worker_max_steps} steps without calling submit_result.",
        }
    return {
        "worker_status": "submitted",
        "draft": submitted,
    }


def run_supervisor_worker(adapter_request: dict, args) -> dict:
    inputs = adapter_request.get("inputs") or {}
    prompt_text = str(adapter_request.get("prompt") or "")
    output_paths = list(adapter_request.get("output_paths") or [])
    user_content = (
        f"Task prompt:\n{prompt_text}\n\n"
        f"Required output paths: {output_paths}\n"
        f"Available input files in cwd: {sorted(inputs.keys())}\n\n"
        f"Input previews:\n{json.dumps(inputs, ensure_ascii=False)[:12000]}"
    )
    messages = [
        {"role": "system", "content": SUPERVISOR_SYSTEM},
        {"role": "user", "content": user_content},
    ]
    sup_key = os.environ.get(args.supervisor_key_env)
    model_calls: list[dict] = []
    submitted = None
    delegations = 0
    worker_submitted_drafts = 0
    max_delegations = int(getattr(args, "max_worker_delegations", 2))
    supervisor_max_steps = int(getattr(args, "supervisor_max_steps", 8))

    for _ in range(supervisor_max_steps):
        api, call_meta = react_python_baseline._call_chat(
            args.supervisor_base_url,
            sup_key,
            args.supervisor_model,
            messages,
            args.timeout,
            args.supervisor_max_tokens,
            disable_thinking=bool(getattr(args, "supervisor_disable_thinking", True)),
            tools=SUPERVISOR_TOOLS,
        )
        call_meta["role"] = "supervisor"
        call_meta["cost_usd"] = react_python_baseline._calc_cost(
            call_meta["usage"], getattr(args, "supervisor_in_price", None), getattr(args, "supervisor_out_price", None)
        )
        model_calls.append(call_meta)
        msg = api["choices"][0]["message"]
        messages.append(msg)
        tool_calls = msg.get("tool_calls") or []
        if not tool_calls:
            try:
                parsed = json.loads((msg.get("content") or "").strip())
                if isinstance(parsed, dict) and parsed.get("status") in {"completed", "needs_review"}:
                    submitted = parsed
                    break
            except ValueError:
                messages.append({
                    "role": "user",
                    "content": "Please delegate or verify and call `submit_result` with your final writes.",
                })
                continue

        for tc in tool_calls:
            fn = tc["function"]
            try:
                fn_args = json.loads(fn.get("arguments") or "{}")
            except ValueError as exc:
                messages.append({"role": "tool", "tool_call_id": tc["id"], "content": f"Invalid JSON args: {exc}"})
                continue

            if fn["name"] == "delegate_to_worker":
                if delegations >= max_delegations:
                    messages.append({
                        "role": "tool",
                        "tool_call_id": tc["id"],
                        "content": f"Delegation limit ({max_delegations}) reached; finalize using `run_python` and `submit_result`.",
                    })
                    continue
                delegations += 1
                worker_res = _run_worker_subtask(
                    inputs,
                    prompt_text,
                    output_paths,
                    str(fn_args.get("instruction") or "Solve the task and submit valid output JSON."),
                    args,
                    model_calls,
                )
                if worker_res.get("worker_status") == "submitted":
                    worker_submitted_drafts += 1
                messages.append({
                    "role": "tool",
                    "tool_call_id": tc["id"],
                    "content": json.dumps(worker_res, ensure_ascii=False)[:12000],
                })
            elif fn["name"] == "run_python":
                output = react_python_baseline._run_python_in_temp(
                    inputs, str(fn_args.get("code") or ""), timeout=args.python_timeout
                )
                messages.append({"role": "tool", "tool_call_id": tc["id"], "content": output})
            elif fn["name"] == "submit_result":
                submitted = {
                    "status": fn_args.get("status", "completed"),
                    "writes": fn_args.get("writes") or {},
                    **({"reason": fn_args["reason"]} if fn_args.get("reason") else {}),
                }
                messages.append({"role": "tool", "tool_call_id": tc["id"], "content": "Submitted."})
                break
            else:
                messages.append({"role": "tool", "tool_call_id": tc["id"], "content": f"Unknown tool: {fn['name']}"})
        if submitted is not None:
            break

    if submitted is None:
        submitted = {"status": "needs_review", "reason": "other", "writes": {}}

    sup_calls = [c for c in model_calls if c.get("role") == "supervisor"]
    wrk_calls = [c for c in model_calls if c.get("role") == "worker"]
    known = [c["usage"] for c in model_calls if c.get("usage") is not None]
    total_usage = (
        {
            "input_tokens": sum(u["input_tokens"] for u in known),
            "output_tokens": sum(u["output_tokens"] for u in known),
        }
        if len(known) == len(model_calls) and known
        else None
    )
    costs = [c["cost_usd"] for c in model_calls if c.get("cost_usd") is not None]
    total_cost = round(sum(costs), 8) if len(costs) == len(model_calls) and costs else None
    submitted.update({
        "model": f"{args.supervisor_model}+{args.worker_model}",
        "model_calls": model_calls,
        "usage": total_usage,
        "cost_usd": total_cost,
        "multiagent_telemetry": {
            "delegations": delegations,
            "worker_submitted_drafts": worker_submitted_drafts,
            "supervisor_finalized": submitted.get("status") == "completed",
            "supervisor_calls": len(sup_calls),
            "supervisor_tokens": sum((c["input_tokens"] or 0) + (c["output_tokens"] or 0) for c in sup_calls),
            "worker_calls": len(wrk_calls),
            "worker_tokens": sum((c["input_tokens"] or 0) + (c["output_tokens"] or 0) for c in wrk_calls),
        },
    })
    return submitted
