# Release validation

## Workflow transfer v0.4

- The verifier qualification passed all 55 cases, including 20 new scheduling
  and ticket-update cases.
- The benchmark regression suite passed 28 tests and 34 subtests with a GoalTree
  checkout configured. Loopback tests exercised both direct model roles and
  verified demonstration capture and frozen reuse through the GoalTree adapter.
- Offline controls checked alternate optimal rosters, infeasible assignments,
  unsafe ticket mutations, and isolation of teaching from holdout execution.
  The new families are ready for live baseline calibration.

## Repeated-work v0.3

- The combined verifier qualification passed 27/27 fixtures. The independent
  dispatch reference passed the demonstration plus all eight evaluation cases;
  reuse and review controls each passed 8/8. Ignoring amendments failed all
  seven deliverable cases. A same-value result with an obsolete source also fails.
- A single direct run per case with SiliconFlow Qwen/Qwen3.5-4B, JSON mode,
  1,024 reasoning tokens, 4,096 output tokens and a 105-second HTTP timeout
  passed 3/5 basic cases (71.00 points) and 1/8 dispatch cases (28.78 points).
  Of the eight dispatch cases, two returned scored but incorrect deliveries
  (66.07 and 64.14), one escalated correctly, two had protocol errors and three
  had adapter errors. The adapter and protocol failures are not evidence of an
  incorrect content decision; the valid-decision average was 76.74.
- In a separate two-case check with reasoning disabled, both advanced calls
  produced structured but incorrect deliveries (67.27 and 62.13). A pilot using default provider
  reasoning settings was stopped after observing repeated adapter errors.
- This calibration evaluates the direct API adapter, with one attempt per case.
  It is neither a GoalTree Workbench score nor a comparison of workflow reuse.
  No stronger-model results or production accuracy estimates are claimed.

## Repeated-work v0.2

- The verifier controls passed 18/18 fixtures across three task families.
- Three scripted demonstrations passed independent verification and produced three frozen workflows.
- The direct, reuse and review controls each passed 15/15 evaluation cases. The review control used the same workflow hashes as reuse, correctly stopped six exceptions before execution, and accepted nine eligible final deliveries.
- Negative tests cover partial credit, blocking a bad artifact before writing, rejecting a tampered workflow, and preserving unknown costs in paired reports.

These results validate the runner and scoring rules. The release includes synthetic fixtures and scripted controls. Live model comparisons remain pending.

## Public workflow suite

| Check | Result |
| --- | --- |
| Qualification across 14 phases | 8/8 tasks. Every phase rejected the unchanged snapshot and the out-of-scope write, and accepted the reference. |
| Reference control | 8/8 tasks passed. |
| No-op control | 0/8 tasks passed, with the expected nonzero exit. |
| Adapter protocol | Two staged invocations shared the workspace and adapter state. Only the current phase prompt was sent to the adapter. |
| GoalTree adapter integration | The real GoalTree adapter completed a two-phase task against a scripted loopback HTTP endpoint. Four provider requests and both phase usage totals were checked. |

Run the optional GoalTree adapter integration test by setting `GOALTREE_TEST_CHECKOUT` to a compatible local checkout before running `python -m unittest discover -s tests -v`.

## GoalTree host replay

The clean public GoalTree revision below passed **11/11 scenarios and 118/118 assertions** with this repository's replay wrapper.

The GoalTree working copy based on `2b7b53f9d4d2a015df8d096ef731f6dc733ffacf` contained the newer `2026-12-05.1` scenario suite. It passed **15/15 scenarios and 165/165 assertions** in a local scripted replay. This includes four scenarios present in local scenario edits. Only the publicly committed catalog is available when checking out the pinned GitHub revision below.

~~~sh
git clone https://github.com/JunyangLian/GoalTree.git ../GoalTree
git -C ../GoalTree checkout --detach 2b7b53f9d4d2a015df8d096ef731f6dc733ffacf
python host_replay.py --goaltree ../GoalTree --out results/pinned-host
~~~

The example places the GoalTree checkout next to this benchmark repository. Each replay writes a separate provenance file. The release contains synthetic assets and summary observations. Local traces, provider responses and workspaces stay in the run environment.

## Interpretation

These qualification controls and scripted replays establish runner behavior, verifier discrimination and selected GoalTree host guarantees. This release has no comparative live-model results. The public workflow suite is an initial diagnostic set.
