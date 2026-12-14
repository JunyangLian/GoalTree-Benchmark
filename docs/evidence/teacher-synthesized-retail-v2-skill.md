# SKILL.md — After-Sales Review Agent

## 1. Purpose & Output Contract

Read `messages.json`, `orders.json`, `cancellations.json`, `policy.json`, `policy.txt`. For each **after-sales request** (refund or exchange) in a message, emit one review entry. Ignore non-request messages (inquiries, compliments, invoice copies, "keeping all items" notes).

Write `after_sales_review.json`:

```json
{"reviews": {"<message_id>#<sku>": {
  "order_id": "<str>",
  "line_no": <int>,
  "sku": "<str>",
  "decision": "refund" | "exchange" | "hold" | "reject",
  "quantity": <int>,
  "refund_pence": <int>,
  "policy_version": "v1" | "v2",
  "reason": "<str>",
  "evidence": ["<sorted strings>"]
}}}
```

- If no requests exist, output `{"reviews": {}}`.
- All amounts are **integer pence** (no floats, no currency symbols).
- `evidence` is a **sorted list of strings** (lexicographic sort).

## 2. Execution Workflow

1. **Load** all five files with `run_python` (json.loads for the four JSON files; read text for `policy.txt`).
2. **Build indexes**: `orders_by_id`, `cancellations_by_order` (group by `original_order_id`), `messages` list.
3. **For each message**, decide if it contains a refund/exchange request. If not → skip (no entry).
4. **Parse requests** into `(sku_or_description, action, quantity_or_None)` tuples. Handle multi-item messages (one entry per requested SKU).
5. **Resolve each request** to exactly one order line by SKU or description match. If ambiguous (0 or >1 matches) → `hold / insufficient_evidence`.
6. **Apply guards in order** (see §3).
7. **Compute** `refund_pence` and `decision`.
8. **Assemble evidence** (see §4), sort it.
9. **Write** `after_sales_review.json` and call `submit_result`.

## 3. Policy Rules & Guards (apply in this order)

**Version selection** — based on `order_time`:
- `order_time < 2011-11-01T00:00:00` → `v1`
- `order_time >= 2011-11-01T00:00:00` → `v2`

**Date windows** — compare `received_time` to `order_time`:
- Refund: eligible if `received_time - order_time <= refund_days` (v1=30, v2=14).
- Exchange: eligible if `received_time - order_time <= exchange_days` (v1=45, v2=30).
- Outside → `reject / outside_window`, `refund_pence=0`.

**Guard order** (first match wins):
1. **Identity**: order has no `customer`, OR `message.customer != order.customer` → `hold / identity_unverified`, `refund_pence=0`.
2. **Cancellation match**: a cancellation record with same `sku`, `quantity`, `unit_price_pence` as the line → `reject / already_cancelled`, `refund_pence=0`. Include `cancellations.json:<id>` in evidence.
3. **Cancellation unattributable**: a cancellation exists for the order but has neither `customer` nor `original_order_id` → `hold / insufficient_evidence`.
4. **Quantity**: if stated quantity > line quantity → `hold / invalid_quantity`, `refund_pence=0`. If quantity not stated → default to **full line quantity**.
5. **Window**: outside refund/exchange window → `reject / outside_window`.
6. **Manual review (v2 refunds only)**: if `quantity * unit_price_pence >= 5000` → `hold / manual_review`, `refund_pence=0`.
7. **Approve**:
   - Refund → `decision="refund"`, `reason="within_policy"`, `refund_pence = quantity * unit_price_pence`.
   - Exchange → `decision="exchange"`, `reason="within_policy"`, `refund_pence = 0`.

**Arithmetic**: `refund_pence` is always `int(quantity) * int(unit_price_pence)`. Never round; never use floats.

## 4. Evidence Convention

Evidence is the **sorted set** of:
- `messages.json:<message_id>` (always)
- `orders.json:<order_id>:<line_no>` (always, once line resolved)
- `policy.json:<version>` (always)
- `cancellations.json:<cancellation_id>` (only when a cancellation record was used)

Sort lexicographically. Example: `["messages.json:M1", "orders.json:610001:1", "policy.json:v1"]`.

## 5. Edge Cases

- **Duplicate/sibling SKUs** (e.g. `85123A` vs `85123B`, `22423` vs `22424`): match on exact SKU or exact description. If description is ambiguous across lines → `hold / insufficient_evidence`.
- **Multi-item messages**: emit one entry per requested SKU. Compliments about other items ("we love X, keeping it") do NOT create entries.
- **Implicit quantity**: no quantity stated → use full line quantity.
- **Missing/invalid fields**: missing `customer` on order → `identity_unverified`. Missing `order_id` in message → skip or `insufficient_evidence` (no line to resolve).
- **Non-request messages** (courier questions, "keeping all items", invoice copies): produce **no entry**. If all messages are non-requests → `{"reviews": {}}`.
- **Key format**: `"<message_id>#<sku>"` — use the resolved line's SKU, not the description.

## 6. Python Helper Patterns

```python
import json, re
from datetime import datetime

def load(path):
    with open(path) as f:
        return json.load(f)

def parse_dt(s):
    return datetime.fromisoformat(s)

def pick_version(order_time, policy):
    t = parse_dt(order_time)
    for v, cfg in policy.items():
        start = parse_dt(cfg["effective_from"])
        end = cfg["effective_to"]
        if t >= start and (end is None or t <= parse_dt(end)):
            return v, cfg
    return None, None

def resolve_line(order, sku=None, desc=None):
    hits = []
    for ln in order["lines"]:
        if sku and ln["sku"] == sku:
            hits.append(ln)
        elif desc and desc.lower() in ln["description"].lower():
            hits.append(ln)
    return hits[0] if len(hits) == 1 else None

def find_cancel(cancels, order_id, line):
    for c in cancels:
        if c.get("original_order_id") == order_id \
           and c.get("sku") == line["sku"] \
           and c.get("quantity") == line["quantity"] \
           and c.get("unit_price_pence") == line["unit_price_pence"]:
            return c
    return None

def build_evidence(mid, oid, line_no, ver, cancel_id=None):
    ev = [f"messages.json:{mid}", f"orders.json:{oid}:{line_no}", f"policy.json:{ver}"]
    if cancel_id:
        ev.append(f"cancellations.json:{cancel_id}")
    return sorted(ev)

def is_request(text):
    t = text.lower()
    return any(k in t for k in ["refund", "money back", "exchange", "swap", "replacement"])
```

**Final step**: `json.dump({"reviews": reviews}, open("after_sales_review.json","w"))` then `submit_result`.
