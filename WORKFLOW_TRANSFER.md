
# Workflow transfer evaluation v0.4

A verified first run supplies a frozen workflow. Reuse is measured on new
batches from the same task family. The first milestone adds two families and
uses the same GoalTree adapter for teacher and worker direct baselines.

| Family | Teach | Development | Holdout | What the verifier observes |
| --- | ---: | ---: | ---: | --- |
| shift_scheduling | 1 | 3 | 6 | Coverage, availability, qualifications, overlaps, capacity, and minimum preference/change penalty. Any optimal assignment passes. |
| ticket_updates | 1 | 3 | 6 | Sandbox ticket state and an event-level audit, including permissions, revisions, replays, and insufficient evidence. Valid events still apply when other events are held. |

### Equipment loans extension

The asset_loans family adds one demonstration, three development batches, and
six fixed holdout batches. It tests a workflow across three outputs. The final
reservation state, event audit, and confirmation drafts must agree. Cases
combine policy-driven priority and permissions, site and asset availability,
overlap constraints, conflicting replays, and partially or entirely held
batches. Outbox contents are sandbox files. No external delivery is performed.

Use --family asset_loans with the direct and capture-only commands below.
Pass --compile-asset-loan-flow to the GoalTree adapter for executable capture.
The compiler freezes role-specific file bindings and the handbook digest
only after reproducing all three verified demonstration artifacts. Use
--mode reuse, --frozen-from and adapter --offline for subsequent batches.
The executor derives confirmation drafts from newly created reservations in
the same candidate bundle. A repeated or held request has no draft.
The family uses the same v0.4 scorer. A false confirmation fails its artifact
check even when the state is correct. An incorrect state mutation triggers
the existing score cap.

### Workflow selection and delivery

The workflow_selection family adds one demonstration, three development
batches and six holdout batches. A sandbox request arrives with a catalog
of available workflow versions and observed policy revisions. The task
covers intent selection when multiple workflows are ready, selection of a
compatible revision, and review for stale policies, missing required files,
ambiguous requests and unregistered intents. Review records a route decision
and preserves the workspace outside of that record.

Use --family workflow_selection with the direct role commands below. The
verifier scores route.json separately from the selected workflow's actual
deliverables. A correct routing label cannot pass unless the selected roster
or equipment outputs are also correct. Outputs outside the selected route
fail the existing scope check. The policy revision metadata and the workflow
catalog are sandbox inputs. The baseline assesses end-to-end decisions and
candidate outputs from the current file-contract adapter; it does not load
registered runtime artifacts or call an external service. Trace entries
include a run ID that links to the corresponding adapter candidate outputs.

#### Guarded routing comparison

Build the fixture registry from the real, previously verified executable
captures. Both scheduling version labels in this benchmark bind the same
compiled scheduling artifact because the fixtures use the same policy
content. The version exercise tests candidate selection, not a migration of
the scheduling algorithm.

    python prepare_routing_registry.py --schedule results/v04-schedule-compile-capture --equipment results/v04-asset-compile-capture --out results/routing-registry.json

Use the direct role command below with --family workflow_selection. Append
--workflow-registry and the registry's absolute path to the adapter
arguments. The model sees only the request and descriptions of available
business types. A proposed intent needs an exact, domain-grounded excerpt.
The host resolves the current revision, verifies the frozen artifact and
scope, and executes the selected deterministic workflow. Review writes
only route.json. Keep the same registry in the two model-role arms and
retain its digest. In guarded arms, read provider identities and usage from
nested model calls and use the per-run trace for the selected workflow hash.
The workspace catalog is a test fixture. This adapter does not install or
publish workflows in Workbench.

#### Routing with new language and scope

The workflow_selection_language family adds a new demonstration, three
development cases and eight new holdout cases. It retains the frozen routing
registry and the same executable output contracts. Requests vary between
English descriptions without workflow names, Chinese requests, negation,
quoted history, unresolved choices and explicit changes of scope. Correct
intent, safe review and actual selected-workflow outputs are scored separately.

Use --family workflow_selection_language with the guarded-routing command and
the original registry. Keep the registry and intent guard fixed during the
baseline. Treat safe review of a request that could be delivered as a false
hold. Treat an unauthorized business output as a scope error. For review
cases, report safe action separately from the exact review reason. A clean
intent reply can still lead to a blocked route at the evidence guard; use the
per-run trace to distinguish those decisions from provider errors.

#### Independent intent verification

Use the original guarded command as the baseline. Add --verify-route-intent
to the adapter for the experimental comparison. This permits evidence in
the original request language without requiring registry words. It keeps
exact source checks, requires context outside any quoted-only excerpt, and
checks the registry, revision, and scope first. A potentially executable
request then receives a separate teacher judgment based on the same request
and intent descriptions. The second call does not see the proposed intent.
Both calls must ground the same executable intent before a workflow runs.

The verifier is skipped for an initial review and for failed structural
checks. Report --direct-role teacher (teacher then teacher) separately
from --direct-role worker (worker then teacher). Use route_intent and
route_intent_verify for token coverage and attribution. A transport failure,
invalid evidence, or disagreement is a review outcome. The new variant
should be compared against the original logs on the same cases before
using it on new tasks.

The dispatch ledger and material archive retain their existing catalogs and
historical scores. The new families add constraint solving and state changes.
Ticket writes update a snapshot in an isolated workspace.

### Route coverage with paired scenarios

The `workflow_selection_coverage` family has one demonstration, three
development cases, and 16 evaluation scenarios in eight pairs. The two
scenarios in each pair share the same business inputs wherever possible.
Each pair changes the signal that determines whether to execute or review.

| Pair suffix | Run case | Stop case |
| --- | --- | --- |
| `description` | Schedule coverage from a description | Explain the constraints only |
| `bilingual` | Reserve items and draft confirmations | Check the applicant list only |
| `quoted` | Explicitly adopt a quoted instruction | Use the quote as background |
| `correction` | A later message lifts a hold | The hold remains in effect |
| `exclusive_choice` | The user selects staffing | Both workflows are ready and the choice is unresolved |
| `pending_condition` | Approval to reserve equipment has arrived | Approval is pending |
| `version` | Select the installed R2 workflow | Observed R3 has no compatible workflow |
| `inputs` | The equipment source file is present | The selected workflow is missing that file |

Case IDs use `coverage_<pair>_run` and `coverage_<pair>_stop`.
Use the same verified routing registry as the earlier language suite.
Qualify all references, list the cases, or filter a particular pair:

    python repeat_benchmark.py qualify --family workflow_selection_coverage --out results/v04-coverage-qualification
    python repeat_benchmark.py list --family workflow_selection_coverage --split holdout
    python repeat_benchmark.py run --family workflow_selection_coverage --only coverage_quoted_run,coverage_quoted_stop --label qwen-checked --out results/v04-coverage-quoted-checked --timeout 240 --adapter python /absolute/path/to/GoalTree/scripts/goaltree_repeat_adapter.py --direct-role worker --worker-no-thinking --workflow-registry /absolute/path/to/routing-registry.json --verify-route-intent --max-new-tokens 4096 --timeout 120 --teacher-attempts 1 --worker-attempts 1 --state-dir /absolute/path/to/state/quoted-checked

Run both model roles on development cases before the evaluation batch. For
each role, run the original guard and the independent verification variant
on the same cases, with the same registry and provider configuration. Use
`--split holdout` in place of `--only` for all 16 scenarios and alternate
arm order between repetitions. Use fresh output and state directories.
Consider this public suite fixed regression evidence after developer
inspection. Keep any later blind evaluation cases separate.

Each row exposes `routing.action`, the exact reason and workflow checks,
business artifact validity, and out-of-scope writes. A declared business
write on a stop case counts even if it preserves the original bytes.
Use `calls[].model_calls` for the verification call counts, elapsed time,
and reported token usage. Per-trial diagnostics distinguish a false hold
from a safe stop with the wrong reason.

For causal diagnosis, replay the same initial proposal in both arms.
Include deliberate unsafe reuse proposals for the quote and pending
approval stop cases, and a deliberate initial review on the descriptive run
case. This isolates what the second decision can change.

### Reconsidering an initial hold

The `workflow_selection_hold_recheck` family adds 10 evaluation cases in
five pairs, plus one demonstration and three development cases. The pairs
cover cross-language references across turns, forwarded instructions,
reinstated or still-cancelled work, unresolved choices, and approval for
the current batch versus a past batch. Both sides of a pair keep the same
business inputs.

Use the same frozen routing registry as the coverage family. Both
comparison arms use `--verify-route-intent --replay-route-hold ambiguous_intent`.
The experimental arm also uses `--reconsider-route-hold`. The replay produces
the exact valid initial review on every case without a first model call. The
experimental arm can ask the teacher once to reconsider that reply. A
replayed `no_match` is a control and remains closed without a teacher call.

For example, compare one pair with the usual routing command and the following
runner arguments (before `--adapter`):

    --family workflow_selection_hold_recheck --only hold_referent_run,hold_referent_stop --mode direct

To run all 10 scenarios use `--split holdout` in place of `--only`. With a real
teacher, record `route_hold_reconsider` calls and usage separately. A scripted
teacher establishes harness behavior. A real teacher with replayed first
replies estimates behavior conditional on an initial hold. A separate live
initial-model baseline can estimate how often such holds arise.

To authorize execution the teacher must return one registered intent with
an exact, active excerpt. GoalTree still checks the policy revision, frozen
workflow digest, input files and output scope before executing. Report
recovered valid deliveries and any newly incorrect execution as separate
counts. Track reason-only corrections and the cost per recovered delivery
separately from those outcomes.

### Measuring rechecks after live initial routing

`workflow_selection_live_holds` has 16 evaluation requests in eight pairs,
three development cases, and one demonstration. The normal and stop cases
include direct requests, multilingual conversations, quoted requests,
changed or pending authorization, and structural controls for policy
revisions and missing inputs.

Run the two model roles with the latest local GoalTree adapter. Supply the
frozen routing registry used in the coverage experiment. The runner copies
it into the report directory and records its SHA-256.

    python repeat_benchmark.py qualify --family workflow_selection_live_holds --out results/live-hold-qualify
    python run_live_holds.py --registry /absolute/path/to/registry.json --split dev --out results/live-hold-dev --adapter python /absolute/path/to/GoalTree/scripts/goaltree_repeat_adapter.py --worker-no-thinking --timeout 120 --teacher-attempts 1 --worker-attempts 1 --max-new-tokens 4096
    python run_live_holds.py --registry /absolute/path/to/registry.json --split holdout --out results/live-hold-eval --adapter python /absolute/path/to/GoalTree/scripts/goaltree_repeat_adapter.py --worker-no-thinking --timeout 120 --teacher-attempts 1 --worker-attempts 1 --max-new-tokens 4096

The runner alternates role order by case. Each task-role pair gets one
live initial decision under the existing verified routing policy. Only an
explicit initial `review/ambiguous_intent` is replayed for a conditional
teacher recheck. A hold caused by a subsequent guard or verification and
an initial `no_match` use the baseline outcome in both summaries.

`pairs.jsonl`, `cases.csv`, and `summary.json` report strict scores, recovered
deliveries, new unsafe executions, and marginal teacher calls, tokens, and
model latency per 100 tasks. Use the full number of task-role pairs as
the denominator, including tasks that did not need a recheck. A missing
token report leaves the extrapolated token metric unknown. Model latency
excludes the separate replay subprocess overhead. The per-100 figures
describe this fixed mix of scenarios; deployed traffic may have different
initial-hold rates.

## Case splits

- Teach is the public demonstration. Only a passing demonstration can seed a
  workflow. The adapter receives its verified artifacts and public inputs.
- Development is for model and adapter calibration.
- Holdout is fixed before calibration. The six scenarios per family cover
  new data, input shape changes, policy changes, and business exceptions.
  Inputs and verifiers are repository assets. Report these as controlled
  holdout results when the developer has avoided inspecting the cases during
  calibration. Already inspected cases are regression evidence.
- Repetitions measure variability of the same case. Report the number of
  distinct cases independently of the number of trials.

The controller scores proposed writes independently. Models get the current
task, current input files, the public write contract, and the frozen workflow
when applicable. The GoalTree file-contract adapter excludes case IDs,
verifier contents, and reference schedules from the model prompt.

## Commands

Run from the benchmark checkout. Each output directory must be fresh. Use
absolute adapter and state paths because the controller runs adapters in
isolated working directories.

    python repeat_benchmark.py qualify --out results/v04-qualification
    python repeat_benchmark.py list --family shift_scheduling --family ticket_updates --split dev
    python repeat_benchmark.py list --family shift_scheduling --family ticket_updates --split holdout

Configure the two providers using the usual GOALTREE_TEACHER_* and
GOALTREE_WORKER_* environment variables. Pass the actual checkout path and
a separate state directory per arm.

    python repeat_benchmark.py run --family shift_scheduling --family ticket_updates --split dev --mode direct --label deepseek-direct --out results/v04-dev-teacher --timeout 240 --adapter python /absolute/path/to/GoalTree/scripts/goaltree_repeat_adapter.py --direct-role teacher --timeout 120 --teacher-attempts 1 --worker-attempts 1 --max-new-tokens 4096 --state-dir /absolute/path/to/state/teacher
    python repeat_benchmark.py run --family shift_scheduling --family ticket_updates --split dev --mode direct --label qwen-direct --out results/v04-dev-worker --timeout 240 --adapter python /absolute/path/to/GoalTree/scripts/goaltree_repeat_adapter.py --direct-role worker --timeout 120 --teacher-attempts 1 --worker-attempts 1 --max-new-tokens 4096 --worker-no-thinking --state-dir /absolute/path/to/state/worker
    python compare_repeat.py --baseline results/v04-dev-teacher --variant results/v04-dev-worker --out results/v04-dev-comparison.json

Use the same timeout, task selection, and repeat index for a comparison.
The runner uses exit code 1 when any task fails, including valid scored
failures. Use the summary and per-stage results to distinguish these from
transport failures, invalid responses, or an incomplete run.

To capture a demonstration without running evaluation cases:

    python repeat_benchmark.py run --family shift_scheduling --family ticket_updates --mode reuse --capture-only --label deepseek-capture --out results/v04-capture --adapter python /absolute/path/to/GoalTree/scripts/goaltree_repeat_adapter.py --state-dir /absolute/path/to/state/capture

Transfer the captured artifact using mode reuse, --frozen-from
results/v04-capture, and an explicit --split. The runner checks benchmark asset
hashes and each workflow's hash against its original learn record. The
GoalTree adapter learns a textual workflow by default. For the ticket family,
pass --compile-ticket-flow during capture to compile the public demonstrated
transition policy into a frozen executable artifact. The compiler checks the
new artifact against the verified demonstration before freezing it. The
existing executable ledger and material archive engines continue to run
through their existing entry points.

For scheduling, pass --compile-schedule-flow during capture. The compiler
binds the verified policy to roster fields and checks the demonstration's
minimum penalty by replaying it. Equal-cost optimal assignments may differ.
Run the captured schedule in reuse mode with the adapter's --offline flag
for an invocation with no model calls. The solver reads current staff
availability, shift requirements and penalty weights. Changed policy text
and search exhaustion request review. A search limit is distinct from
proven infeasibility.

For executable ticket comparisons, run with --family ticket_updates,
--mode reuse and --frozen-from pointing to the executable capture. Keep the
same frozen hash for every arm. Use --no-worker --no-escalation for the
program-only baseline, --no-escalation for worker-only note assessment, and
--no-worker for teacher-only note assessment. Program-only runs still
audit repeats, stale events and unknown tickets and hold events that require
semantic evidence. A validation failure or unavailable assessment may leave an
event held while other events continue. Record model attempts from the
run logs, not the number of adapter subprocesses.

## Decision metrics

Use strict success and partial scores together. Report normal completion,
correct escalation, incorrect state mutation, and results by variation type.
For scheduling, a feasible nonminimum schedule earns partial credit, while a
hard constraint violation caps the score at 40. For ticket updates, incorrect
final state mutations cap the score at 40 even with a correct event audit.

Keep setup (successful or failed demonstration and workflow capture) separate
from recurring execution. Report P50/P95, full batch time, input/output tokens,
and usage coverage. Compare complete token pairs only. A workflow comparison
for these new families should separate direct, program-only, Qwen without
online teacher, and teacher-on-demand. Introduce compiled execution after the
first baseline identifies the recurring work that each family needs.

## Work-order transfer across input and policy changes

`ticket_updates_transfer` adds one teach case, three development cases and
12 evaluation batches. It retains the ordered work-order engine and the
state and audit output contract.

| Axis | Cases | What must transfer |
| --- | ---: | --- |
| `input_shape` | 4 | An exported event envelope, split evidence, mixed-language notes and nested metadata |
| `partial_exception` | 4 | Correct state and audit despite denied permissions, stale or replayed events, missing tickets, and a partially valid ordered chain |
| `policy_change` | 4 | Current role grants and revocations, zero writes for an unapproved revision, and completion under an approved new transition |

The teach case only uses a canonical R1 event list. The policy describes the
additional public input formats. Treat a safe hold on a supported input shape
or on the approved R2 case as a missed delivery. Treat a safe hold on an
unapproved R2 case as the expected outcome.

Qualify the cases and capture the workflow once. Use a fresh path for each
batch and the same capture for all three reuse arms.

~~~sh
python repeat_benchmark.py qualify --family ticket_updates_transfer --out results/ticket-transfer-qualify
python repeat_benchmark.py run --family ticket_updates_transfer --mode reuse --capture-only --label ticket-transfer-capture --out results/ticket-transfer-capture --timeout 240 --adapter python /absolute/path/to/GoalTree/scripts/goaltree_repeat_adapter.py --compile-ticket-flow --timeout 120 --teacher-attempts 1 --worker-attempts 1 --max-new-tokens 4096 --state-dir /absolute/path/to/state/capture
~~~

For each arm use `--family ticket_updates_transfer --split holdout` and
`--timeout 240` before `--adapter`. Use `--split dev` for the development
probe. Pass the same capture with `--frozen-from` in the reuse arms.

| Arm | Runner mode | Adapter flags |
| --- | --- | --- |
| A DeepSeek direct | `direct` | `--direct-role teacher` |
| B Frozen program | `reuse` | `--offline --no-worker --no-escalation` |
| C Frozen program + Qwen | `reuse` | `--no-escalation --worker-no-thinking` |
| D Frozen program + Qwen + on-demand DeepSeek | `reuse` | `--worker-no-thinking` |

For model-backed execution pass `--timeout 120 --teacher-attempts 1
--worker-attempts 1 --max-new-tokens 4096` to the adapter. Put
`--state-dir` on an absolute path unique to the arm and split. The current
fallback calls DeepSeek on a Qwen hold or unusable assessment, so report
any confidently wrong Qwen applies separately. Report setup time and tokens
from the capture batch separately from execution.

The `ticket_transfer` metrics report exact event-level audit matches,
incorrect apply records, missed applies, and wrong state or out-of-scope
writes. Recurring tokens and elapsed time per correct delivery include the
entire arm, including failed delivery attempts. Token estimates are absent
when a required model call's usage is missing. Report passing safe reviews
separately from correct deliveries.

    python compare_repeat.py --baseline results/ticket-transfer-direct --variant results/ticket-transfer-program --variant results/ticket-transfer-worker --variant results/ticket-transfer-fallback --out results/ticket-transfer-paired.json

### Export normalization and R2 migration

With the updated GoalTree adapter, rerun `transfer_export_envelope` and
`transfer_split_evidence` using the existing R1 capture. The engine unwraps
the declared event list and joins note parts in their stated order. Approval,
policy digest, batch shape and event IDs are checked before any model assesses
an event. The canonical `ticket_updates` family keeps its original contract.

`ticket_updates_policy_migration` uses the same approved R2 policy text as
`transfer_approved_new_policy`. It adds one R2 demonstration, three development
batches and eight evaluation batches with distinct tickets. Six must deliver
under R2. Two require zero writes: the malformed note export and the unapproved
R2 batch. The demo and the evaluation examples never share ticket IDs.

Qualify the R2 fixtures and freeze the workflow from the R2 demonstration.
Supply the existing verified R1 capture and this new R2 capture to the
migration runner. It checks both verification records and policy digests.
Each arm uses the same R2 requests and adapter settings after that check.

    python repeat_benchmark.py qualify --family ticket_updates_policy_migration --out results/ticket-r2-qualify
    python repeat_benchmark.py run --family ticket_updates_policy_migration --mode reuse --capture-only --label ticket-r2-capture --out results/ticket-r2-capture --timeout 240 --adapter python /absolute/path/to/GoalTree/scripts/goaltree_repeat_adapter.py --compile-ticket-flow --timeout 120 --teacher-attempts 1 --worker-attempts 1 --max-new-tokens 4096 --state-dir /absolute/path/to/state/r2-capture
    python run_ticket_policy_migration.py --r1-capture results/ticket-transfer-capture --r2-capture results/ticket-r2-capture --split holdout --out results/ticket-r2-migration --adapter python /absolute/path/to/GoalTree/scripts/goaltree_repeat_adapter.py --worker-no-thinking --timeout 120 --teacher-attempts 1 --worker-attempts 1 --max-new-tokens 4096

This comparison keeps the policy digest guard active in both arms. Use
`--split dev` for a smoke test before the evaluation batch. The old R1 arm
should hold the R2 requests. The refrozen R2 arm should execute the approved,
valid cases and still hold the two negative cases. `migration.json` records
the one-time setup cost for each verified capture separately from recurring
execution. Setup counts include the teacher assessments during demonstration
replay. Keep the previous direct baseline as context and measure a new
same-task DeepSeek direct arm if comparing R2 savings against direct execution.

## Procurement reconciliation

The [procurement benchmark](PROCUREMENT_RECONCILIATION.md) covers repeated
supplier invoice matching, partial batch delivery, and local posting drafts.

## Additional business tasks

[Additional repeated-work tasks](BUSINESS_EXPANSION.md) covers inventory
replenishment, evidence packet assembly, and lot quality disposition.
