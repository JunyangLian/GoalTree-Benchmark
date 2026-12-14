"""Fair strong baseline adapter (G1): OpenAI-compatible ReAct Agent + isolated Python tool.

Gives a strong model the same deterministic calculation power (executing Python
code against the task inputs in a temporary workspace) so comparisons against
compiled workflows measure true orchestration/compilation gains rather than
'handwritten Python vs LLM mental arithmetic'.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "run_python",
            "description": (
                "Execute a Python 3 script in a read-only copy of the task input directory. "
                "Use this for exact date math, integer pence arithmetic, JSON parsing, "
                "policy checks, and verifying your final output before submitting."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "code": {"type": "string", "description": "Python 3 code to run; print outputs to stdout."}
                },
                "required": ["code"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "submit_result",
            "description": "Submit the final verified deliverable writes.",
            "parameters": {
                "type": "object",
                "properties": {
                    "status": {"type": "string", "enum": ["completed", "needs_review"]},
                    "writes": {
                        "type": "object",
                        "description": "Mapping of relative output file path -> UTF-8 text content.",
                    },
                    "reason": {"type": "string", "description": "Optional reason when status is needs_review."},
                },
                "required": ["status", "writes"],
            },
        },
    },
]

SYSTEM_PROMPT = (
    "You are an expert problem-solving agent with access to Python (`run_python`). "
    "All task input files are present in the current working directory of `run_python`. "
    "Use `run_python` to inspect files, compute exact dates/amounts/policy rules, and verify "
    "JSON formatting, then call `submit_result` with the exact required `writes`."
)


def _calc_cost(usage: dict | None, in_price: float | None, out_price: float | None) -> float | None:
    if usage is None or in_price is None or out_price is None:
        return None
    return round(
        (usage["input_tokens"] * in_price + usage["output_tokens"] * out_price) / 1_000_000.0,
        8,
    )


def _call_chat(base_url: str, api_key: str | None, model: str, messages: list[dict],
               timeout: int, max_tokens: int, disable_thinking: bool = False,
               tools: list[dict] | None = TOOLS) -> tuple[dict, dict]:
    payload = {
        "model": model,
        "temperature": 0,
        "max_tokens": max_tokens,
        "messages": messages,
    }
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"
    if disable_thinking:
        payload["thinking"] = {"type": "disabled"}
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    data_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    for attempt in range(5):
        started = time.perf_counter()
        req = urllib.request.Request(
            base_url.rstrip("/") + "/chat/completions",
            data=data_bytes,
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                api = json.loads(resp.read().decode("utf-8"))
            elapsed_ms = round((time.perf_counter() - started) * 1000)
            usage_raw = api.get("usage") or {}
            in_tok = usage_raw.get("prompt_tokens")
            out_tok = usage_raw.get("completion_tokens")
            usage = (
                {"input_tokens": in_tok, "output_tokens": out_tok}
                if type(in_tok) is int and type(out_tok) is int and in_tok >= 0 and out_tok >= 0
                else None
            )
            call_meta = {
                "model": api.get("model") or model,
                "duration_ms": elapsed_ms,
                "input_tokens": usage["input_tokens"] if usage else None,
                "output_tokens": usage["output_tokens"] if usage else None,
                "usage": usage,
            }
            return api, call_meta
        except (urllib.error.HTTPError, TimeoutError, OSError) as exc:
            code = getattr(exc, "code", None)
            if (code in (408, 429, 500, 502, 503, 504) or not isinstance(exc, urllib.error.HTTPError)) and attempt < 4:
                time.sleep(1.5 * (attempt + 1))
                continue
            raise


def _run_python_in_temp(inputs: dict[str, str], code: str, timeout: int = 10) -> str:
    with tempfile.TemporaryDirectory(prefix="g1-react-py-") as tmp:
        root = Path(tmp)
        for rel, content in inputs.items():
            target = root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
        try:
            proc = subprocess.run(
                [sys.executable, "-I", "-c", code],
                cwd=root,
                capture_output=True,
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return f"ERROR: python execution exceeded {timeout}s timeout"
        stdout = proc.stdout.decode("utf-8", errors="replace")[:8000]
        stderr = proc.stderr.decode("utf-8", errors="replace")[:4000]
        return f"exit_code={proc.returncode}\nSTDOUT:\n{stdout}\nSTDERR:\n{stderr}"


def run_react_python(adapter_request: dict, args, *, extra_system_prompt: str = "") -> dict:
    inputs = adapter_request.get("inputs") or {}
    system_content = SYSTEM_PROMPT
    if extra_system_prompt and extra_system_prompt.strip():
        system_content = system_content + "\n\n" + extra_system_prompt.strip()
    user_content = (
        f"Task prompt:\n{adapter_request.get('prompt', '')}\n\n"
        f"Required output paths: {adapter_request.get('output_paths', [])}\n"
        f"Available input files in cwd: {sorted(inputs.keys())}\n\n"
        f"Input previews:\n{json.dumps(inputs, ensure_ascii=False)[:12000]}"
    )
    messages = [
        {"role": "system", "content": system_content},
        {"role": "user", "content": user_content},
    ]
    api_key = os.environ.get(args.key_env)
    model_calls = []
    submitted = None

    for _step in range(args.max_steps):
        api, call_meta = _call_chat(
            args.base_url, api_key, args.model, messages, args.timeout, args.max_tokens,
            disable_thinking=bool(getattr(args, "disable_thinking", False)),
        )
        call_meta["cost_usd"] = _calc_cost(call_meta["usage"], args.in_price, args.out_price)
        model_calls.append(call_meta)
        msg = api["choices"][0]["message"]
        messages.append(msg)
        tool_calls = msg.get("tool_calls") or []
        if not tool_calls:
            # Fallback: try parsing final JSON content directly
            try:
                parsed = json.loads((msg.get("content") or "").strip())
                if isinstance(parsed, dict) and parsed.get("status") in {"completed", "needs_review"}:
                    submitted = parsed
                    break
            except ValueError:
                messages.append({
                    "role": "user",
                    "content": "Please call `submit_result` with your verified final writes.",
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
                output = _run_python_in_temp(inputs, str(fn_args.get("code") or ""), timeout=args.python_timeout)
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
        "model": args.model,
        "model_calls": model_calls,
        "usage": total_usage,
        "cost_usd": total_cost,
    })
    return submitted


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--key-env", default="OPENAI_API_KEY")
    parser.add_argument("--timeout", type=int, default=60)
    parser.add_argument("--python-timeout", type=int, default=10)
    parser.add_argument("--max-tokens", type=int, default=4096)
    parser.add_argument("--max-steps", type=int, default=6)
    parser.add_argument("--in-price", type=float, default=None, help="USD per 1M input tokens")
    parser.add_argument("--out-price", type=float, default=None, help="USD per 1M output tokens")
    parser.add_argument("--disable-thinking", action="store_true", help="Send thinking={type:disabled}")
    parser.add_argument("--skill-file", default=None, help="Optional path to a Markdown skill file to inject")
    args = parser.parse_args(argv)
    adapter_request = json.load(sys.stdin)
    extra_skill = Path(args.skill_file).read_text(encoding="utf-8") if args.skill_file else ""
    try:
        result = run_react_python(adapter_request, args, extra_system_prompt=extra_skill)
        print(json.dumps(result, ensure_ascii=True, allow_nan=False))
        return 0
    except (OSError, ValueError, KeyError, urllib.error.URLError) as exc:
        print(f"G1 ReAct+Python adapter error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
