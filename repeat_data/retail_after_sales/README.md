# retail_after_sales

A repeated-work family built from real UCI Online Retail II order lines plus
synthetic customer messages and a synthetic, versioned after-sales policy.

## Source and attribution

- Dataset: Online Retail II, UCI Machine Learning Repository, dataset 502.
- URL: https://archive.ics.uci.edu/dataset/502/online+retail+ii
- License: CC BY 4.0. Attribution: Chen, D. (2012). Online Retail II
  [Dataset]. UCI Machine Learning Repository. https://doi.org/10.24432/C5CG6D
- Raw archive SHA-256: `572E36277C2390FBFDE10664750731E0A86F55E33470D91919085F0408E67BFB`
- Workbook `online_retail_II.xlsx` SHA-256: `BCBE73B35F5B7BABF197FB0CB983A11F5D9FF929078D4AA53D171B1F2DF2E980`

The raw workbook and archive are downloaded into a cache directory and are not
committed. Only the small sampled order lines live in `cases.json`. Customer
IDs are replaced by `C-` plus the first 10 hex characters of
`sha256("goaltree-retail-customer-v1|" + CustomerID)`. Messages and the policy
are synthetic and marked as such; the UCI cancellation markers are used only to
establish that a line was cancelled.

## Sampling rule

Eligible invoices have one customer, one to three lines, positive quantity and
price, and no postage, manual, bank or sample stock codes. Invoices are ranked
by `sha256("goaltree-retail-pick-v1|" + InvoiceNo)` ascending. Each case takes
the first unused invoice that matches its documented predicate; the builder
asserts the pinned invoice IDs below. Splits keep each order, its cancellation
records and its messages together.

| Split | Period | Cases |
| --- | --- | --- |
| teach | 2011-04-01 .. 2011-05-31 | 2 |
| dev | 2011-06-01 .. 2011-08-31 | 3 |
| holdout | 2011-09-01 .. 2011-12-09 | 12 |

Selected holdout orders: `569235`, `575332`, `577840`, `572852`, `570849`,
`577322`, `567674`, `575878`, `573532`, `573912`, `581487`, `567299`.
`selection.json` records every order, cancellation, intent, message and hash.

## Policy

`policy.v1` applies before 2011-11-01; `policy.v2` from that instant. Refund
windows are 30/14 days, exchange windows 45/30 days. A matched cancellation
rejects the line as already cancelled. Missing identity, unknown products or
untraceable cancellations are held. v2 refunds of at least 5000 pence need
manual review. Quantity defaults to the full ordered quantity when the message
does not state one. Amounts are integer pence.

## Rebuild

From the Benchmark repository root:

    python repeat_data/retail_after_sales/build_cases.py

This verifies both SHA-256 values, rebuilds `cases.json`, `verifier.json` and
`selection.json`, and fails if the pinned sample no longer matches the rule.
The truth is produced by the independent `reference.py`; the GoalTree executor
implements the same policy separately in GoalTree's `retail_flow.py`.

## Limits

- One order per evaluation case; mixed handling is expressed with multiple
  messages or multiple lines.
- Cancellations are linked only when the real data yields one unique candidate;
  `retail_cancellation_missing_fields` deliberately removes the customer and
  order reference from a real record to test insufficient evidence.
- The policy is synthetic and exists only for the benchmark; it is not a real
  retailer policy.

## Duplicate order lines

`line_resolution_challenges.json` adds four focused cases outside the pinned
17-case catalog. The two differently priced lines for SKU `84968A` come from
UCI invoice `573325`. The messages, customer identifier, and companion mug
line in the partial-delivery case are synthetic. The cases exercise an
unresolved duplicate, the same rows in reverse order, a source-provided line
reference, and a valid item alongside a held item.

A duplicate SKU requires a unique structured `order_line_no` from the source
record. For unresolved lines the draft has `line_no: 0`, `quantity: 0`, zero
refund, and cites all candidate lines. The reference in the explicit-line
case is part of the synthetic source record. Agents cannot add it to an
extraction response. The challenge runner scores the entire draft and checks
workspace integrity with the existing benchmark trial code. It loads the
original verified workflow and keeps the original catalog's hashes intact.

    python repeat_data/retail_after_sales/run_line_challenges.py --frozen-from results/retail-after-sales-uci/capture --out results/retail-line-challenges --adapter python /absolute/path/to/GoalTree/scripts/goaltree_repeat_adapter.py --no-worker --state-dir /absolute/path/to/retail-line-challenges-state
