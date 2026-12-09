# Procurement reconciliation

`procurement_reconciliation` tests whether a verified workflow can reconcile a
mixed batch of single-line supplier invoices against received purchase lines.
It has one demonstration, three development cases, and 12 evaluation cases.

| Variation | Examples |
| --- | --- |
| Structured matching | Exact purchase order and SKU, conflicting explicit reference, amount discrepancies |
| Semantic matching | Paraphrased or multilingual descriptions and descriptions shared by several candidates |
| Partial delivery | Duplicate supplier invoices, cumulative received quantity, and earlier held rows that must not consume receipts |
| Scope and input validity | Supplier and currency boundaries, ambiguous SKUs, invalid source identity |

Every completed batch must deliver an exact per-invoice reconciliation audit
and a local posting draft for each matched invoice. The draft is a sandbox
artifact. The verifier checks both outputs and preservation of sources.
Invalid identities require a whole-batch review with zero writes.

## Run the comparison

Use the latest local GoalTree adapter and the existing DeepSeek and Qwen
configuration. Run with Python 3.10 or later from this repository. Use a new
output and absolute adapter state directory for each arm.

~~~sh
python repeat_benchmark.py qualify --family procurement_reconciliation --out results/procurement-qualify
python repeat_benchmark.py run --family procurement_reconciliation --mode reuse --capture-only --label procurement-capture --out results/procurement-capture --timeout 240 --adapter python /absolute/path/to/GoalTree/scripts/goaltree_repeat_adapter.py --compile-procurement-flow --timeout 120 --teacher-attempts 1 --worker-attempts 1 --max-new-tokens 4096 --state-dir /absolute/path/to/state/procurement-capture
~~~

The teacher demonstrates the complete task, then derives the evidence rule for
unstructured invoice notes. The deterministic host pins the public policy and
replays the demonstration before freezing. Use the same capture in all reuse
arms.

| Arm | Runner options | Adapter options |
| --- | --- | --- |
| A DeepSeek direct | `--mode direct` | `--direct-role teacher` |
| B Frozen program | `--mode reuse --frozen-from results/procurement-capture` | `--offline --no-worker --no-escalation` |
| C Frozen program + Qwen | Same reuse options | `--worker-no-thinking --no-escalation` |
| D Frozen program + Qwen with DeepSeek fallback | Same reuse options | `--worker-no-thinking` |

Use `--family procurement_reconciliation --split dev` for the development
smoke and `--split holdout` for formal trials. Keep the provider, output budget,
and timeouts fixed. The frozen program handles duplicate invoices and explicit
references itself. Qwen sees only a note and candidate descriptions, with
DeepSeek fallback on a hold or unusable reply. The host enforces supplier,
currency, amount and remaining receipt constraints. A wrong semantic match
between two eligible candidates remains a meaningful benchmark error.

Report the setup separately from recurring execution. Count actual model
calls in nested `model_calls`, including demonstration replay. Use the
per-invoice report to check wrong postings even if the audit status was correct:

~~~sh
python analyze_procurement.py --batch results/procurement-arm --state /absolute/path/to/state/procurement-arm --out results/procurement-arm-audit.json
~~~

This command expects one attempt per case and the state directory for that arm.
It verifies output hashes against the benchmark records before inspecting
committed drafts. It tracks missed and wrong drafts, exact invoice decisions,
safe reviews, total latency, and complete token usage per correct delivery.
Use `compare_repeat.py` with the four runs to align paired scores and timings.

## Shared evidence and dependent receipts

`procurement_guardrails` adds eight evaluation cases in four pairs and uses a
separate policy and capture. The pairs change a shared description to a
distinguishing description, resolve a prior invoice that could use the same
order, add enough receipt balance, or change which orders a prior invoice
could consume based on unit price. The corpus also has three development
cases and one demonstration.

GoalTree holds descriptions whose words are shared by several candidates
before calling a model. A model quote that points to several listed orders,
or explicitly points to a different order, cannot authorize a draft.
Novel wording and translations still use the semantic assessor.

An unresolved invoice can reduce the quantity guaranteed available on each
eligible order without consuming actual receipts. The host considers supplier,
currency, declared references, cents, and quantity when deciding which orders
could be affected. It produces `depends_on_unresolved_invoice` only when earlier
possible use could change the outcome. Record when conservative bounds induce
additional holds as well as when they prevent an incorrect draft.

Use the existing capture to rerun the original 12 evaluation cases under
the updated adapter. Runs C and D provide comparable before/after evidence
for `proc_ambiguous_shared_words` and `proc_mixed_batch_integrity`. Then run
`procurement_guardrails` with its own verified capture and the same four-arm
commands, substituting the family and all output and state paths. Run the
analyzer for each arm. It counts expected and correct dependency holds,
incorrect drafts on affected invoices, and correct required drafts for
independent invoices.

## Timeouts and partial delivery

Frozen procurement execution defaults to 60 seconds of batch model wait
and 12 seconds per judgment. The adapter flags are
`--procurement-model-seconds` and `--procurement-judgment-seconds`.
Keep the outer benchmark timeout above the model budget to leave time for
deterministic processing and artifact writing. Capture and direct execution
use their usual settings.

After a judgment timeout, the host can use the other model if budget remains.
It skips a role while its previous request is still in flight. Late results
cannot change the audit or drafts. An unresolved invoice keeps its possible
receipt dependencies, and the program continues processing independent
invoices. A timed-out request may still be processed by the provider, so
its token usage is unknown.

Run a local comparison with the existing verified guardrails capture:

    python procurement_timeout_replay.py --goaltree /absolute/path/to/GoalTree --frozen-from results/procurement-guardrails-capture --out results/procurement-timeout-replay

The fixture delays provider responses by 4 seconds. Each of the three
scenarios compares a 3-second outer timeout with and without shorter
judgment limits. The expected bounded result includes the independent draft,
the dependency holds, and a complete audit before the outer deadline.
The script uses a local provider stub. See `replay.json` for each arm's
deadline, model stages, and artifact hashes.
