# Evidence

These files are copied from local runs and contain no credentials or raw provider payloads.

- `retail-after-sales-repair.md`: the repaired retail report (12 fixed cases, token and escalation comparison).
- `retail-after-sales-repair-verified-comparison.json`: offline verification of the original and repaired artifacts, with the shared workflow hash.
- `retail-after-sales-repair-holdout-D-runs.jsonl`: the repaired D batch, one row per case (model IDs, durations, token usage; no prompts or keys).
- `retail-after-sales-per-case.csv`: per-case baseline metrics for A/B/C/D on the original 12 cases.
- `retail-workbench-p2-paired-summary.json`: de-identified 6-case teacher-rule/baseline pairing summary (strict pass, items, escalation, tokens, model roles).
- `duplicate-sku-rule-diagnostic.json`: fixed-extraction diagnostic showing the real teacher rule false-holds explicit order line 2.
- `retail-teacher-admission.md`: negative/positive admission evidence and links to the Workbench replay.

The full local directories under `results/` remain the source of truth; `results/` is ignored by Git. Rebuild commands are in `../README.md` and in the repair report.
