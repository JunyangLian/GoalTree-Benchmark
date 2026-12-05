"""Headless GoalTree Workbench adapter for trusted synthetic workspaces."""
import argparse
import contextlib
import json
import sys
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--goaltree", type=Path, required=True)
    parser.add_argument("--provider", choices=("openai", "anthropic", "deepseek"), required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--base-url")
    parser.add_argument("--api-format", choices=("responses", "chat_completions"))
    parser.add_argument("--steps", type=int, default=8)
    parser.add_argument("--max-new-tokens", type=int, default=1024)
    args = parser.parse_args()
    if args.steps < 1 or args.max_new_tokens < 1:
        parser.error("Model and output budgets must be positive")
    source = args.goaltree.resolve()
    if not (source / "pico" / "runtime.py").is_file():
        parser.error("Supply a compatible GoalTree checkout")
    sys.path.insert(0, str(source))
    from pico.cli import _build_model_client, _configured_secret_names, build_arg_parser
    from pico.runtime import Pico, SessionStore
    from pico.web_status import usage_summary
    from pico.workspace import WorkspaceContext

    request = json.load(sys.stdin)
    if request["version"] != 1:
        parser.error("Unsupported adapter protocol")
    root = Path(request["workspace"]).resolve()
    state = Path(request["state_dir"]).resolve()
    if root != Path.cwd() or root == state or root.parent != state.parent:
        parser.error("Expected a per-task workspace and sibling adapter state directory")
    client_argv = ["--provider", args.provider, "--model", args.model, "--openai-timeout", "45"]
    if args.base_url:
        client_argv += ["--base-url", args.base_url]
    if args.api_format:
        client_argv += ["--api-format", args.api_format]
    config = build_arg_parser().parse_args(client_argv)
    store = SessionStore(state / "sessions")
    marker = state / "session-id"
    if request["phase"] != 1 and not marker.is_file():
        parser.error("Missing prior-phase session")
    options = {
        "model_client": _build_model_client(config),
        "workspace": WorkspaceContext.build(root, repo_root_override=root),
        "session_store": store,
        "harness_profile": "workbench",
        "approval_policy": "auto",
        "max_steps": args.steps,
        "max_new_tokens": args.max_new_tokens,
        "max_depth": 0,
        "allowed_tools": ("list_files", "read_file", "search", "write_file", "patch_file"),
        "secret_env_names": _configured_secret_names(config),
    }
    with contextlib.redirect_stdout(sys.stderr):
        if request["phase"] == 1:
            agent = Pico(**options)
        else:
            agent = Pico.from_session(session_id=marker.read_text(encoding="utf-8"), **options)
        agent.ask(request["prompt"])
        marker.write_text(agent.session["id"], encoding="utf-8")
    current = agent.current_task_state
    status = "completed" if current and current.status == "completed" else "blocked"
    events = []
    if current:
        trace = agent.run_store.trace_path(current.run_id)
        if trace.is_file():
            events = [json.loads(line) for line in trace.read_text(encoding='utf-8').splitlines()]
    usage = usage_summary(events)
    metrics = {key: usage[key] for key in ("input_tokens", "output_tokens")} if usage["complete"] else None
    print(json.dumps({"status": status, "usage": metrics}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
