# Release validation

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
