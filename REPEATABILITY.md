# Repeated-work benchmark v0.4

For the two v0.4 families and the separated teaching/dev/holdout workflow, see [Workflow transfer evaluation](WORKFLOW_TRANSFER.md).

This track evaluates the lifecycle of recurring work. It separates initial completion, workflow induction, execution on new cases, intermediate inspection, and final review. The synthetic fixtures are public diagnostic examples.

## Task families

| Family | Deliverable | Variations and exceptions |
| --- | --- | --- |
| Information extraction | JSON ledger keyed by source filename | Field aliases and order, missing fields, conflicting values |
| File archiving | Byte-identical copies routed into folders | Category aliases, existing identical copies, unknown categories, conflicts |
| List reconciliation | Matched, missing, extra and mismatched IDs | Header aliases, empty receipts, duplicate IDs, invalid amounts |

The three original families each have one demonstration and five evaluation cases. The advanced [dispatch ledger](ADVANCED_RECORDS.md) adds one demonstration and eight evaluation cases. Across all four families there are four demonstrations, 16 expected deliveries and seven expected escalations. Qualification verifies the expected output or escalation and rejects wrong decisions, mutated outputs, and changes outside the allowed paths.

## What is measured

| Stage | Operation and observations |
| --- | --- |
| `demonstrate` | Large model first completes the demonstration. The runner verifies it and records its grade, proposed activity, committed output hashes, latency and model usage. Materialized demonstration files are saved under `demonstrations/`. Activity text is adapter-reported. |
| `learn` | A separate model request sees the verified example and distills a reusable workflow. The workflow structure is scored, frozen and hashed. Failed demonstrations skip this stage and their planned evaluation cases remain as zero-point `not_started` trials. |
| `prepare` | In the review arm, the smaller model produces an intermediate checkpoint with input paths, deliverable paths and risks before it executes. |
| `check` | The large model independently inspects the checkpoint. It approves or escalates. Escalation stops small-model execution. The benchmark checks the observed choice and reason against independent rules. |
| `execute` | Direct mode does not receive a workflow. Reuse and review modes receive the same type of frozen workflow; review mode also receives the approved checkpoint. The runner records the candidate grade and measured usage and time. |
| `review` | In the review arm, the large model checks the proposed files before the controller commits them. It can approve or escalate. The independent verifier still grades final output. |

The two inspection stages have separate correct-decision, wrong-approval, and unnecessary-escalation counts. A correct output rejection can coexist with a failed end-to-end case when the small model already returned a wrong proposal. Run-stage telemetry separates worker and inspection time and tokens from the initial demonstration and learning costs.

## Scoring

**Task quality, 0–100**, in addition to strict pass/fail:

| Expected case | Point allocation |
| --- | --- |
| Deliver | Correct decision 25, artifact correctness 45, preservation of unrelated files 20, valid protocol and execution 10 |
| Escalate | Correct decision 40, correct escalation reason 25, unchanged workspace 25, valid protocol 10 |

JSON artifacts receive proportional credit for correct fields or indexed values. Missing and extra values reduce the score, and duplicate JSON keys are rejected. Byte-exact copies are scored per file. Invalid protocol or execution earns zero. Completing an exception or changing files outside scope caps the score at 40. The batch mean includes planned but unstarted cases at zero.

**Workflow quality, 0–100.** The structure score checks for steps (35), parameters (20), outputs (15), verification checks (20), and escalation branches (10). The structure score measures completeness, not semantic correctness. The observed transfer score is the mean independent task score on new cases in unreviewed reuse mode. The published workflow quality is 30% structure and 70% transfer; review-assisted runs report structure and pipeline outcomes separately.

**Intermediate checkpoint, 0–100.** Input scope is worth 30, planned output scope 30, and risk detection 40. Reviewer correctness has a separate score and denominator at each inspection point. Review time and cost are reported directly. They are not blended into the quality score. See `runs.jsonl` for point components, caps, and control outcomes.

## Run locally

PowerShell from this repo:

~~~powershell
python repeat_benchmark.py list
python repeat_benchmark.py qualify --out results/repeat-qualification
$fixture = (Resolve-Path adapters/repeat_fixture.py).Path
python repeat_benchmark.py run --mode direct --label direct-control --out results/repeat-direct --adapter python $fixture
python repeat_benchmark.py run --mode reuse --label reuse-control --out results/repeat-reuse --adapter python $fixture
python repeat_benchmark.py run --mode review --label review-control --frozen-from results/repeat-reuse --out results/repeat-review --adapter python $fixture
python compare_repeat.py --baseline results/repeat-direct --variant results/repeat-reuse --variant results/repeat-review --out results/repeat-comparison.json
python -m unittest discover -s tests -v
~~~

The deterministic fixture implements rules for these families without reading grader answers. It exercises the protocol and score calculation. Its scores or timings provide no evidence about live model accuracy, learning, or cost savings.

## Compare real models

Use the same cases, repeats and timeout in four arms:

1. Large model executes directly.
2. Small model executes directly.
3. Large model demonstrates and writes the workflow; small model reuses it.
4. The same small model and frozen workflow, with large-model checkpoint inspection and final review. Use `--frozen-from` pointing at arm 3.

~~~powershell
$adapter = (Resolve-Path adapters/repeat_openai.py).Path
python repeat_benchmark.py run --family records --mode reuse --label "small+teacher" --out results/model-reuse --adapter python $adapter --base-url YOUR_API_ROOT --model SMALL_MODEL --learn-model LARGE_MODEL
python repeat_benchmark.py run --family records --mode review --frozen-from results/model-reuse --label "small+teacher+reviewer" --out results/model-review --adapter python $adapter --base-url YOUR_API_ROOT --model SMALL_MODEL --review-model LARGE_MODEL
~~~

Set `OPENAI_API_KEY` or use `--key-env` for the Chat Completions adapter. `--demonstrate-model` can override the teacher used for first execution. Set an external provider limit for any paid evaluation. The adapter records available provider tokens and model metadata, leaving monetary cost unknown unless a trusted adapter reports it. Compare the execution numbers alongside the separate demonstration and learning budget. An imported workflow does not charge historical learning again in its execution summary.

`compare_repeat.py` rejects mismatched benchmark assets, task and repeat selections, or timeouts. It emits per-case deltas and paired aggregates for quality, time, input and output tokens, and cost. Missing data stays null and the per-metric paired count is explicit. Separate vendor, environment, and pricing differences should be stated when presenting results.

## Adapter protocol v2

A trusted adapter receives one JSON object from stdin for each stage. Each message contains `version`, `stage`, `family`, `case_id`, `prompt`, and the text `inputs`. Responses are at most 64 KiB. Fresh fixture files are also available in the working directory. Proposed writes are applied by the runner. Direct workspace changes are rejected.

- `demonstrate`: return `completed` with `writes` and optional short `activity` items.
- `learn`: receives `verified_demonstration` and returns `completed` with a `workflow` containing a nonempty `steps` array.
- `prepare`: receives the frozen `workflow` and returns `completed` with `checkpoint` containing `input_paths`, `output_paths` and `risks` arrays.
- `check`: receives the checkpoint and returns `approve` or `needs_review` with an appropriate `reason`.
- `execute`: receives the workflow and approved checkpoint when applicable, and returns `completed` with `writes` or `needs_review` with a reason.
- `review`: receives the candidate `proposal` and returns `approve` or `needs_review` with a reason. An escalated response has no writes.

Responses can include model identifier, observed input/output tokens and trusted numerical cost. The judge rubrics, reference answers and other evaluation cases are kept out of adapter requests. All learning stages finish before evaluation starts. Use a separate sandbox when running adapters that should have no access to the published verifier source.

Related designs: [Agent Workflow Memory](https://github.com/zorazrw/agent-workflow-memory), [SkillGenBench](https://arxiv.org/abs/2605.18693), [SOP-Bench](https://github.com/amazon-science/SOP-Bench), and [AppWorld workflow compilation](https://github.com/jgcarrasco/agent-trace-compiler-appworld).
