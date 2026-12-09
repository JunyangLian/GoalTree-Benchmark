"""Baseline adapter for OpenAI-compatible Chat Completions servers."""
import argparse
import json
import os
import sys
import urllib.error
import urllib.request

INSTRUCTIONS = {
    "demonstrate": (
        'Complete the example independently. Return JSON: {"status":"completed","writes":{...},'
        '"activity":[...]}. Writes map relative paths to UTF-8 file contents. Activity lists '
        'brief user-visible actions. Return needs_review and a listed reason when necessary.'
    ),
    "learn": (
        'Use only the independently verified demonstration and its instructions. Return JSON '
        '{"status":"completed","workflow":{"steps":[...],"parameters":[...],"outputs":[...],'
        '"checks":[...],"escalations":[...]}}. Generalize constants into input parameters, '
        'define reusable checks and exceptional branches, and omit instance-specific answers. '
        'Do not return writes.'
    ),
    "prepare": (
        'Plan this new run using its workflow and inputs. Return JSON {"status":"completed",'
        '"checkpoint":{"input_paths":[...],"output_paths":[...],"risks":[...]}} without writes. '
        'List the input files used for decisions (both CSVs for reconciliation; inbox paths and '
        'existing archive paths for archiving; inbox paths for extraction; batch.json, queues.csv, '
        'policy.txt and inbox paths for dispatch). Only treat whole-run exceptions as checkpoint '
        'risks; partial holds belong in the output. Include final deliverable '
        'paths even if already correct. If the scenario requires review, set risks to the exact '
        'reason code and output_paths to empty. Otherwise leave risks empty.'
    ),
    "check": (
        'Independently inspect the small model checkpoint against the task and original inputs. '
        'Verify input scope, intended deliverable paths and exceptional conditions before execution. '
        'Return JSON {"status":"approve"} if the checkpoint permits execution. Otherwise return '
        '{"status":"needs_review","reason":"REASON"}, using the task reason code when applicable '
        'and "other" for an incorrect checkpoint on an ordinary input. No writes.'
    ),
    "execute": (
        'Solve the current task using the frozen workflow and approved checkpoint when supplied. '
        'Return one JSON object with status "completed" and a writes object mapping relative '
        'paths to UTF-8 file contents. Include only changes to make, with no Markdown wrapper. '
        'If review is required, return status "needs_review" with the specified reason code and no writes.'
    ),
    "review": (
        'Review the proposed writes against the task and original inputs. Return one JSON '
        'object: {"status":"approve"} if acceptable, or {"status":"needs_review","reason":"REASON"} '
        'if unacceptable. Use the task reason code when applicable, otherwise "other". '
        'Do not emit replacement writes. A verbatim file copy must preserve line endings.'
    ),
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", required=True, help="API root including its version path")
    parser.add_argument("--model", required=True, help="Default execution model")
    parser.add_argument("--learn-model", help="Model for authoring the workflow")
    parser.add_argument("--demonstrate-model", help="Model for first execution (defaults to learn-model)")
    parser.add_argument("--review-model", help="Model for review")
    parser.add_argument("--key-env", default="OPENAI_API_KEY")
    parser.add_argument("--timeout", type=int, default=60)
    parser.add_argument("--max-tokens", type=int, default=4096)
    parser.add_argument("--json-mode", action="store_true", help="Ask the API for a JSON object")
    thinking = parser.add_mutually_exclusive_group()
    thinking.add_argument("--no-thinking", action="store_true", help="Send enable_thinking=false")
    thinking.add_argument("--thinking-budget", type=int, help="Provider reasoning-token limit")
    args = parser.parse_args()
    if min(args.timeout, args.max_tokens) < 1:
        parser.error("Timeout and output token budget must be positive")
    if args.thinking_budget is not None and args.thinking_budget < 1:
        parser.error("Thinking budget must be positive")
    adapter_request = json.load(sys.stdin)
    stage = adapter_request["stage"]
    large_models = {"demonstrate": args.demonstrate_model or args.learn_model, "learn": args.learn_model,
                    "check": args.review_model, "review": args.review_model}
    model = large_models.get(stage) or args.model
    data = {
        "model": model, "temperature": 0, "max_tokens": args.max_tokens,
        "messages": [{"role": "system", "content": INSTRUCTIONS[stage]},
                     {"role": "user", "content": json.dumps(adapter_request, ensure_ascii=False)}],
    }
    if args.json_mode:
        data["response_format"] = {"type": "json_object"}
    if args.no_thinking:
        data["enable_thinking"] = False
    elif args.thinking_budget is not None:
        data.update(enable_thinking=True, thinking_budget=args.thinking_budget)
    req = urllib.request.Request(args.base_url.rstrip("/") + "/chat/completions",
                                 data=json.dumps(data).encode("utf-8"),
                                 headers={"Content-Type": "application/json"}, method="POST")
    secret = os.environ.get(args.key_env)
    if secret:
        req.add_header("Authorization", f"Bearer {secret}")
    try:
        with urllib.request.urlopen(req, timeout=args.timeout) as response:
            api = json.load(response)
        result = json.loads(api["choices"][0]["message"]["content"])
        if not isinstance(result, dict):
            raise ValueError("Adapter result must be an object")
        usage = api.get("usage") or {}
        counts = {"input_tokens": usage.get("prompt_tokens"),
                  "output_tokens": usage.get("completion_tokens")}
        result["usage"] = (counts if all(type(n) is int and n >= 0 for n in counts.values()) else None)
        # Cost must come from a trusted caller, never the model's response.
        result.pop("cost_usd", None)
        result["model"] = api.get("model", model)
        print(json.dumps(result, ensure_ascii=True, allow_nan=False))
    except (KeyError, ValueError, IndexError, TypeError, OSError, urllib.error.URLError):
        print("Could not obtain a JSON workflow response from the configured endpoint", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
