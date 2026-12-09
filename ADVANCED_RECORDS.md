# Advanced recurring work: dispatch ledger

The `dispatch_ledger` family exercises repeated information extraction when
facts, branch conditions, and evidence span multiple files. It adds one
demonstration and eight evaluation cases. The original `records` family is the
quick regression suite.

## Task design

Each case contains between four and eight original tickets (three in the
demonstration), a batch cutoff, a queue map, and a work procedure. Several
cases spread originals and amendments across TSV, CSV, and pipe-delimited
logs. Available case types are:

| Case | Main requirement |
| --- | --- |
| `dispatch_cutoff` | Filter draft, rejected, future and unknown-ticket amendments; include amendments on the cutoff. |
| `dispatch_revisions` | Select revisions per ticket and per field across work logs. |
| `dispatch_ties` | Distinguish competing values from normalized equivalent values; select consistent evidence for equivalent ties. |
| `dispatch_clears` | Honor explicit clearing without reverting to old values; apply error precedence. |
| `dispatch_sources` | Link each output field to the winning physical line, including same-value amendments. |
| `dispatch_new_cutoff` | Use the current batch cutoff, with partial holds and changed queue aggregates. |
| `dispatch_mixed_exceptions` | Deliver valid tickets while holding tickets with different reasons and multiple fields affected. |
| `dispatch_duplicate` | Escalate the complete run when originals contain a duplicate identifier. |

A report can be syntactically valid and still fail if the values are stale,
the source lines are wrong, or the queue totals include held tickets. The grader
awards partial credit and keeps strict pass/fail. It also checks that source
files remain intact. The rule file is available to both direct and reuse arms.
The separate reference adapter computes the outputs from the fixtures without
reading the gold JSON. The case expectations are public diagnostics and should
be kept out of model inputs by the runner or an isolated adapter.

## Reproduce

From the benchmark repository, PowerShell:

~~~powershell
python repeat_benchmark.py qualify --family dispatch_ledger --out results/dispatch-qualification
$fixture = (Resolve-Path adapters/repeat_fixture.py).Path
python repeat_benchmark.py run --mode reuse --family dispatch_ledger --label dispatch-reference --out results/dispatch-reference --adapter python $fixture
python repeat_benchmark.py run --mode review --family dispatch_ledger --frozen-from results/dispatch-reference --label dispatch-reviewed --out results/dispatch-reviewed --adapter python $fixture
~~~

For a narrow evaluation select comma-separated case IDs with `--only`. In
reuse modes the family demonstration is still retained. To compare runs, use
the same `--only` selection, assets, repeats, and timeout in both arms.

Calibrate model difficulty before comparing workflow modes:

~~~powershell
$adapter = (Resolve-Path adapters/repeat_openai.py).Path
python repeat_benchmark.py run --mode direct --family dispatch_ledger --label qwen35-4b-direct --timeout 120 --out results/dispatch-qwen --adapter python $adapter --base-url https://api.siliconflow.cn/v1 --model Qwen/Qwen3.5-4B --key-env SILICONFLOW_API_KEY --timeout 105 --max-tokens 4096 --thinking-budget 1024 --json-mode
~~~

Report launch/protocol failures separately from valid outputs with wrong values.
The short baseline is a diagnostic, not a ranking or a measure of how much
workflow reuse helps. Subsequent comparisons should use the same underlying
model, available rules, and final verifier for direct and reuse modes.

This family uses the existing benchmark adapter protocol version 2. An Agent
adapter with family-specific assumptions about the basic `records` output
requires support for the dispatch ledger before its scores can be compared.
