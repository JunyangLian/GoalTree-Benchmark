# Release scope

Status: local release candidate, not committed or pushed. Branch `main`, HEAD
`042e774f5781e3d05c7c67a008bc0083917ca936`.

## Include in the public package

Entry points:

- `README.md` — portfolio entry points, offline/API split, retail main result.
- `docs/evidence/` — de-identified reports and per-case artifacts (see its README).
- `repeat_data/*/cases.json` and `verifier.json` — task banks and independent verifiers.
- `repeat_benchmark.py`, `repeat_scoring.py`, `retail_scoring.py`, `material_scoring.py`, `schedule_scoring.py`, `compare_repeat.py`, `analyze_procurement.py` — runner and scorers.
- `adapters/`, `tests/`, `*.md` protocol documents — reproduction instructions.
- `results/retail-after-sales-uci/analyze_retail.py` and `results/retail-after-sales-repair-*/audit_retail_repair.py` — audit scripts (copy into the package; `results/` itself is ignored).

Modified tracked files:

```
README.md
REPEATABILITY.md
VALIDATION.md
adapters/repeat_fixture.py
adapters/repeat_openai.py
compare_repeat.py
repeat_benchmark.py
repeat_scoring.py
tests/test_goaltree_adapter.py
tests/test_repeat_benchmark.py
```

New untracked files/directories currently in the worktree:

```
ADVANCED_RECORDS.md
BUSINESS_EXPANSION.md
PROCUREMENT_RECONCILIATION.md
WORKFLOW_TRANSFER.md
adapters/dispatch_reference.py
analyze_procurement.py
material_scoring.py
prepare_routing_registry.py
procurement_timeout_replay.py
repeat_data/{asset_loans,dispatch_ledger,evidence_packet_assembly,inventory_replenishment,
  lot_quality_disposition,material_archive,procurement_guardrails,procurement_reconciliation,
  retail_after_sales,shift_scheduling,ticket_updates,ticket_updates_policy_migration,
  ticket_updates_transfer,workflow_selection,workflow_selection_coverage,
  workflow_selection_hold_recheck,workflow_selection_language,workflow_selection_live_holds}
retail_scoring.py
run_live_holds.py
run_ticket_policy_migration.py
schedule_scoring.py
tests/test_asset_loans.py
tests/test_business_expansion.py
tests/test_dispatch_advanced.py
tests/test_live_hold_runner.py
tests/test_procurement_reconciliation.py
tests/test_retail_after_sales.py
tests/test_ticket_workflow_transfer.py
tests/test_transfer_families.py
tests/test_workflow_selection.py
tests/test_workflow_selection_coverage.py
tests/test_workflow_selection_language.py
docs/evidence/README.md
docs/evidence/retail-after-sales-repair.md
docs/evidence/retail-after-sales-repair-verified-comparison.json
docs/evidence/retail-after-sales-repair-holdout-D-runs.jsonl
docs/evidence/retail-after-sales-per-case.csv
```

## Exclude

- `results/` (ignored by Git) — full local batches, state, raw provider traces.
- `results/retail-after-sales-uci/data/` — 45 MB UCI archive and workbook; the build script re-downloads and verifies SHA-256.
- `*.log`, `__pycache__/`, `.pytest_cache/`, `.env*`.
- `results/**/state/`, `.pico/`, and any directory containing prompts or credentials.

## Real teacher-rule pairing (2026-12-10)

New: `run_retail_workbench_pairing.py`; `docs/real-pairing-report.md` and
`docs/real-pairing-report.json`. The script drives the GoalTree Workbench entry
for 6 public holdout cases and compares teacher rules with the baseline rules.
Both arms passed the six fixed cases with no escalation. The report includes
the separate duplicate-SKU diagnostic and the model cost of teaching.

## Rebuild and acceptance

```
python repeat_data/retail_after_sales/build_cases.py
python repeat_benchmark.py qualify --family retail_after_sales --out results/retail-final-acceptance/qualify
python -m pytest tests/test_retail_after_sales.py -q
python results/retail-after-sales-repair-1796796746385/audit_retail_repair.py
```

Current results: qualify 17/17; tests 5 passed; offline audit reproduces repaired D 12/12, 18/18 items, 0 DeepSeek escalations, 3,561 tokens (59.2% below the original mixed D baseline of 8,718). The audit only reads saved artifacts and the frozen workflow; no API key is used.

## Retail v2 Blind Holdout & Teacher-Compiled Evidence (2026-12-14)

Added files for uncontaminated generalization & 4-arm evaluation:
- `repeat_data/retail_after_sales_v2/` (`build_cases_v2.py`, `cases.json`, `verifier.json`) — 2 `teach` + 8 `dev` + 50 blind `holdout` cases (zero order-ID overlap with v1, 8 strata, includes negative non-request cases; qualifies 60/60, full catalog 307/307).
- `adapters/react_python_baseline.py`, `adapters/supervisor_worker_baseline.py`, `adapters/skill_agent_baseline.py`, & `adapters/compiled_workflow_adapter.py` — fair uncapped ReAct+Python, Supervisor-Worker multi-agent (Arm C), Teacher-synthesized Skill (Arm E), and `compiled_workflow_v1` L1-L4 runner adapters.
- `run_silent_error_ablation.py` — offline N=50 S1 silent-error injection ablation runner.
- `tests/test_verifier_hardening.py`, `tests/test_retail_v2_and_adapters.py`, & `tests/test_multiagent_and_skill_baselines.py` — verifier tightening, duplicate-JSON-key rejection, McNemar/Wilson stats, and 5-arm adapter tests.
- `docs/evidence/live-v2-teacher-compiled-50cases.json`, `docs/evidence/teacher-compiled-retail-v2-spec.json`, `docs/evidence/teacher-synthesized-retail-v2-skill.md`, `docs/evidence/live-unseen-family-compilation.json`, `docs/evidence/live-goal-change-3tier.json`, `docs/evidence/live-v2-qwen25-7b-50cases.json`, `docs/evidence/live-v2-benchmark-report.json`.
