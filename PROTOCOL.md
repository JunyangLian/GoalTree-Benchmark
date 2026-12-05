# Adapter and scoring protocol

## Task assets

Each directory in `data/` contains `task.json`, `verifier.json`, and `reference.json`. The controller materializes the initial files, applies a scheduled intervention before the relevant phase, sends the current prompt, and checks a new file snapshot. Verifier and reference contents are kept out of the workspace and request. They are public files in this repository. Use a separate execution environment for agents with broad filesystem access if evaluating under a strict no-verifier-access protocol.

## Adapter process

Run the adapter with the task workspace as its working directory. It receives a single UTF-8 JSON object on stdin, then exits. Paths in the request are local to the runner.

~~~json
{
  "version": 1,
  "task_id": "meeting_notes_drift",
  "phase": 2,
  "prompt": "Continue from the current notes.md...",
  "workspace": "/tmp/trial/workspace",
  "state_dir": "/tmp/trial/adapter-state"
}
~~~

Each repeat has a fresh workspace and a fresh adapter state directory. Persist a native session ID or other adapter metadata in the state directory to resume the same conversation in the next phase. Do not leave background processes running between phases. The timeout bounds the adapter process; use a separate executor that supervises the process tree when testing other CLIs. The GoalTree adapter allows local file tools only.

Exit with zero and write one JSON object to stdout, within 8 KiB:

~~~json
{"status": "completed", "usage": {"input_tokens": 120, "output_tokens": 30}}
~~~

Use `blocked` when the agent reports a blocked or incomplete run. Provide both observed token counts, or `null` for missing or partial usage. Stdout and stderr text are never published by this runner. A nonzero exit is recorded as `adapter_error`. Keep secrets out of the command line and model label.

## Scoring

A phase passes when the adapter returns `completed`, every expected artifact matches, and files outside the outputs remain byte-identical. Text comparison normalizes CRLF to LF and ignores trailing newlines. JSON is compared structurally with exact values and types. The top-level `.pico/` metadata directory is excluded. A symlink or reparse point in the observed workspace is a verification failure. The verifier checks snapshots; it measures neither read order nor temporary effects that leave no snapshot difference.

A task passes if all phases pass. Later phases are recorded as `not_started` after a failure. Report successes over all planned task trials. Keep verification failure, blocked, protocol error, timeout and launch/adapter error visible. Record partial token usage as missing. Use `--repeat` for repeated trials, and report the number of unique tasks separately from repeats.

`runs.jsonl` retains task, phase, checks, latency and available usage. `summary.json` also records the task order, run mode and benchmark code/data hashes. For shared experiments also identify the exact agent revision, model and transport, capability profile, execution environment, and configured limits in the report. Use identical tasks and resource limits for paired comparisons.
