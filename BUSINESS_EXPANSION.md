# Additional repeated-work tasks

Each family includes one verified teaching example, two development cases,
and eight fixed evaluation cases. The three families add 24 evaluation
cases. Use the existing GoalTree file-contract adapter for both direct arms.

| Family | Distinct mechanism | External acceptance |
| --- | --- | --- |
| `inventory_replenishment` | Allocate shared budget and supplier pack capacity across ordered requests | Valid purchase quantities, exact remaining budget, no duplicate spending, and a per-SKU audit |
| `evidence_packet_assembly` | Resolve current evidence, approval status, conflicts, and shared prerequisites across requests | Correct source revisions and verbatim evidence in each ready packet, with complete reasons and scope checks |
| `lot_quality_disposition` | Combine current specification, calibrated tests, and inspection notes | Correct per-lot result, release list, and unaffected lots delivered when another lot is held |

The inputs and verifiers are deterministic repository fixtures. The cases
cover structured rules, partial delivery, wrong or old input, and limited
semantic judgment. None of the accepted artifacts triggers an external
purchase, release, or upload.

## Establish direct baselines

Run from the Benchmark checkout, with an absolute GoalTree adapter path
and fresh output and adapter state paths for each arm. Configure model IDs,
endpoints and keys using the existing GoalTree environment variables.

    python repeat_benchmark.py qualify --family inventory_replenishment --family evidence_packet_assembly --family lot_quality_disposition --out results/business-expansion-qualification
    python repeat_benchmark.py list --family inventory_replenishment --family evidence_packet_assembly --family lot_quality_disposition --split holdout

For each model role, run the same six development cases and then the same
24 evaluation cases. Use the development outcomes to verify the adapter
configuration. Keep the cases, source files, and verifiers pinned when
reporting evaluation results.

    python repeat_benchmark.py run --family inventory_replenishment --family evidence_packet_assembly --family lot_quality_disposition --split holdout --mode direct --label expansion-teacher --out results/business-expansion-teacher --timeout 240 --adapter python /absolute/path/to/GoalTree/scripts/goaltree_repeat_adapter.py --direct-role teacher --timeout 120 --teacher-attempts 1 --worker-attempts 1 --max-new-tokens 4096 --state-dir /absolute/path/to/expansion-teacher-state
    python repeat_benchmark.py run --family inventory_replenishment --family evidence_packet_assembly --family lot_quality_disposition --split holdout --mode direct --label expansion-worker --out results/business-expansion-worker --timeout 240 --adapter python /absolute/path/to/GoalTree/scripts/goaltree_repeat_adapter.py --direct-role worker --worker-no-thinking --timeout 120 --teacher-attempts 1 --worker-attempts 1 --max-new-tokens 4096 --state-dir /absolute/path/to/expansion-worker-state
    python compare_repeat.py --baseline results/business-expansion-teacher --variant results/business-expansion-worker --out results/business-expansion-direct-pairs.json

Use exit code 1 plus the expected trial count to distinguish a completed
batch with failed tasks from an incomplete execution. Summarize by family
and show strict passes, partial scores, incorrect approvals or releases,
wrong or incomplete artifacts, out-of-scope writes, protocol/provider
failures, elapsed time, token usage and coverage. Report fixed-scene
results when cases have been inspected during development. Base subsequent
workflow design on the recurring failures and deterministic checks observed
in the baseline.

## Verified executable evidence packets

The GoalTree adapter can freeze the evidence packet contract after a passing
teaching run. The teacher supplies the manifest decisions and the host copies
the selected source text into files for scoring. The compiler binds the public
input files after the demonstration passes. The engine checks the
policy digest and independently reproduces the verified teaching artifacts
before a workflow is saved. During reuse the engine resolves evidence and
creates the manifest and ready packets with no model calls.

    python repeat_benchmark.py run --family evidence_packet_assembly --mode reuse --capture-only --label packet-capture --out results/packet-capture --timeout 240 --adapter python /absolute/path/to/GoalTree/scripts/goaltree_repeat_adapter.py --compile-packet-flow --timeout 120 --teacher-attempts 1 --worker-attempts 1 --max-new-tokens 4096 --state-dir /absolute/path/to/packet-capture-state
    python repeat_benchmark.py run --family evidence_packet_assembly --split holdout --mode reuse --frozen-from results/packet-capture --label packet-offline --out results/packet-offline --timeout 240 --adapter python /absolute/path/to/GoalTree/scripts/goaltree_repeat_adapter.py --offline --no-worker --no-escalation --state-dir /absolute/path/to/packet-offline-state

Grade the manifest and every packet separately. Held packets have no
corresponding packet file. Each ready packet copies complete source text,
including trailing newlines. Record model calls and time for teaching and
compilation separately from execution. In the top-line usage comparison,
keep baseline attempts with missing provider usage separate from the known
zero model calls in offline execution.

## Verified executable inventory replenishment

The teacher completes the public inventory demonstration and binds the
policy and stock inputs. The host replays the verified outputs before freezing
the workflow. On reuse, the program allocates packs using the current budget,
supplier capacities, and priority. Both files are produced locally. Invalid
stock or a policy digest change requests review with zero output.

    python repeat_benchmark.py run --family inventory_replenishment --mode reuse --capture-only --label inventory-capture --out results/inventory-capture --timeout 240 --adapter python /absolute/path/to/GoalTree/scripts/goaltree_repeat_adapter.py --compile-inventory-flow --timeout 120 --teacher-attempts 1 --worker-attempts 1 --max-new-tokens 4096 --state-dir /absolute/path/to/inventory-capture-state
    python repeat_benchmark.py run --family inventory_replenishment --split holdout --mode reuse --frozen-from results/inventory-capture --label inventory-offline --out results/inventory-offline --timeout 240 --adapter python /absolute/path/to/GoalTree/scripts/goaltree_repeat_adapter.py --offline --no-worker --no-escalation --state-dir /absolute/path/to/inventory-offline-state

Compare the original eight tasks with the DeepSeek direct baseline.
Report exact purchase plan and audit matches, budget and supplier violations,
and correct reviews separately. The recurring run uses no model calls.
Include the passing capture time and tokens when estimating amortization.

## Guarded lot quality disposition

The teacher completes the public quality demonstration and binds the policy,
specifications, and lot inputs. The host replays the result before freezing
the contract. On reuse, SKU revision, duplicate samples, calibrated bounds,
and minimum sample count are checked before any note is sent to a model.
Only lots that pass those checks and have nonempty notes reach the judgment
step. The release list is a local draft.

    python repeat_benchmark.py run --family lot_quality_disposition --mode reuse --capture-only --label quality-capture --out results/quality-capture --timeout 240 --adapter python /absolute/path/to/GoalTree/scripts/goaltree_repeat_adapter.py --compile-quality-flow --timeout 120 --teacher-attempts 1 --worker-attempts 1 --max-new-tokens 4096 --state-dir /absolute/path/to/quality-capture-state
    python repeat_benchmark.py run --family lot_quality_disposition --split holdout --mode reuse --frozen-from results/quality-capture --label quality-program --out results/quality-program --timeout 240 --adapter python /absolute/path/to/GoalTree/scripts/goaltree_repeat_adapter.py --offline --no-worker --no-escalation --state-dir /absolute/path/to/quality-program-state
    python repeat_benchmark.py run --family lot_quality_disposition --split holdout --mode reuse --frozen-from results/quality-capture --label quality-worker --out results/quality-worker --timeout 240 --adapter python /absolute/path/to/GoalTree/scripts/goaltree_repeat_adapter.py --worker-no-thinking --no-escalation --max-new-tokens 4096 --state-dir /absolute/path/to/quality-worker-state
    python repeat_benchmark.py run --family lot_quality_disposition --split holdout --mode reuse --frozen-from results/quality-capture --label quality-reviewed --out results/quality-reviewed --timeout 240 --adapter python /absolute/path/to/GoalTree/scripts/goaltree_repeat_adapter.py --worker-no-thinking --max-new-tokens 4096 --state-dir /absolute/path/to/quality-reviewed-state

Without a judgment, an eligible note is held for review. The worker can
classify it with a verbatim excerpt. In the reviewed arm, the teacher sees
the original note independently before accepting a proposed release or
resolving an uncertain or unusable response. A worker hold for confirmed
damage bypasses the teacher. Each note call can wait up to 20 seconds.
To diagnose worker timeouts independently, rerun the reviewed command with
`--no-worker` and fresh result and state paths. This uses the teacher only
for notes that pass the program checks. Set `--teacher-attempts 1` for a
single transport attempt or `--teacher-attempts 2` for one transient-error
retry within the same wait limit. The worker uses one attempt.
Compare the three frozen arms with the existing direct baselines. Count actual
extra and missing lot IDs from the release drafts, invalid or absent drafts,
and taxonomy errors separately. Report setup cost, runtime use by model role,
and note calls avoided by the structural checks.
