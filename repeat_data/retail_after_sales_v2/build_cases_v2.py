"""Generate the retail_after_sales_v2 benchmark (2 teach + 8 dev_regression + 50 blind holdout_v2).

Design principles addressing Benchmark Audit findings:
  1. Zero overlap with v1 retail_after_sales order IDs or tuned 12-case holdout.
  2. 50 unseen holdout_v2 cases (~75+ items) across 8 difficulty strata for adequate
     statistical power (narrower 95% Wilson CI) and multi-repeat evaluation.
  3. Diverse, realistic natural-language phrasing (colloquialisms, abbreviations,
     distractor items kept by customer, multi-item mixed refund+exchange messages,
     and pure non-request negative messages whose ground-truth is reviews={}).
  4. Independent ground-truth oracle computed via retail_after_sales/reference.py.
"""
from __future__ import annotations

import hashlib
import json
import random
import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "retail_after_sales"))
import reference  # noqa: E402

FAMILY = "retail_after_sales_v2"
SEED = 20261214

POLICY_JSON = {
    "v1": {
        "effective_from": "2011-01-01T00:00:00",
        "effective_to": "2011-10-31T23:59:59",
        "refund_days": 30,
        "exchange_days": 45,
        "manual_review_refund_pence": None,
    },
    "v2": {
        "effective_from": "2011-11-01T00:00:00",
        "effective_to": None,
        "refund_days": 14,
        "exchange_days": 30,
        "manual_review_refund_pence": 5000,
    },
}

POLICY_TEXT = """After-sales policy for retail_after_sales_v2.

Version v1 applies to orders placed before 2011-11-01T00:00:00.
Version v2 applies from 2011-11-01T00:00:00 onward.

A refund is eligible within refund_days after order_time; an exchange within
exchange_days. Later requests are rejected with outside_window.
If a message does not state a quantity, the request covers the full ordered
quantity of the matched line.

Messages that do NOT request a refund or exchange (e.g. shipping inquiries,
compliments, invoice copies) must produce NO review entries.

A cancellation record for the same order line (same SKU, quantity and unit
price) means the line was already cancelled: reject with already_cancelled.
If the cancellation has neither customer nor original_order_id it cannot be
tied to the order: hold with insufficient_evidence.

If the order has no customer, or message customer differs from it, hold with
identity_unverified. If requested quantity exceeds line quantity, hold with
invalid_quantity. If a product does not resolve to one line, hold with
insufficient_evidence.

Under v2 a refund with quantity * unit_price_pence >= 5000 needs manual review:
hold with manual_review. Otherwise approve: refund uses within_policy and
refund_pence = quantity * unit_price_pence; exchange uses within_policy and
refund_pence = 0.

Evidence is exactly the sorted set of:
  messages.json:<message_id>
  orders.json:<order_id>:<line_no>
  policy.json:<version>
plus cancellations.json:<cancellation_id> when a cancellation record was used.

Write after_sales_review.json as:
{"reviews":{"<message_id>#<sku>":{"order_id","line_no","sku","decision",
"quantity","refund_pence","policy_version","reason","evidence"}}}
where decision is refund, exchange, hold or reject. Amounts are integer pence.
"""

PROMPT = (
    "Review the customer after-sales messages against orders.json, cancellations.json, "
    "policy.json, and policy.txt. Ignore non-request messages (inquiries/compliments). "
    "Write after_sales_review.json with exact integer pence amounts, decisions, reasons, "
    "and sorted evidence references."
)

# Authentic UCI-style giftware catalog including sibling-SKU pairs with overlapping words
CATALOG_PAIRS = [
    (
        ("22423", "REGENCY CAKESTAND 3 TIER", 1275),
        ("22424", "REGENCY CAKESTAND 2 TIER", 995),
        ("22720", "SET OF 3 CAKE TINS PANTRY DESIGN", 495),
    ),
    (
        ("85123A", "WHITE HANGING HEART T-LIGHT HOLDER", 295),
        ("85123B", "RED HANGING HEART T-LIGHT HOLDER", 295),
        ("21733", "RED HANGING HEART WOODEN FRAME", 375),
    ),
    (
        ("84879", "ASSORTED COLOUR BIRD ORNAMENT", 169),
        ("84880", "BLUE GLASS BIRD ORNAMENT", 210),
        ("22625", "RED KITCHEN SCALES", 850),
    ),
    (
        ("22960", "JAM MAKING SET WITH JARS", 425),
        ("22961", "JAM MAKING SET PRINTED", 145),
        ("22962", "JAM JAR WITH PINK LID", 85),
    ),
    (
        ("22197", "SMALL POPCORN HOLDER", 85),
        ("22198", "LARGE POPCORN HOLDER", 165),
        ("21212", "PACK OF 72 RETROSPOT CAKE CASES", 55),
    ),
    (
        ("47566", "PARTY BUNTING", 495),
        ("47566B", "TEA TIME PARTY BUNTING", 375),
        ("23298", "SPOTTY BUNTING", 495),
    ),
    (
        ("22086", "PAPER CHAIN KIT 50S CHRISTMAS", 295),
        ("22087", "PAPER CHAIN KIT VINTAGE CHRISTMAS", 295),
        ("22910", "PAPER CHAIN KIT RETROSPOT", 255),
    ),
    (
        ("22386", "JUMBO BAG PINK POLKADOT", 208),
        ("22385", "JUMBO BAG SPACEBOY DESIGN", 208),
        ("85099B", "JUMBO BAG RED RETROSPOT", 208),
    ),
    (
        ("22699", "ROSES REGENCY TEACUP AND SAUCER", 295),
        ("22697", "GREEN REGENCY TEACUP AND SAUCER", 295),
        ("22698", "PINK REGENCY TEACUP AND SAUCER", 295),
    ),
    (
        ("23203", "JUMBO BAG DOILEY PATTERNS", 208),
        ("23202", "JUMBO BAG VINTAGE LEAF", 208),
        ("22727", "ALARM CLOCK BAKELIKE RED", 375),
    ),
]


def _surrogate(idx: int) -> str:
    return "C-" + hashlib.sha256(f"goaltree-v2-cust|{idx}".encode()).hexdigest()[:10]


def _colloquial_desc(desc: str, style: int) -> str:
    text = desc.lower().replace("t-light", "tea light")
    if style % 3 == 1:
        text = text.replace("set of ", "set of ").replace("assorted colour", "assorted color")
    elif style % 3 == 2:
        text = text.replace("retrospot", "retro spot").replace("cakestand", "cake stand")
    return text


def _render_message(order_id: str, line_map: dict[int, dict], reqs: list[dict], style: int, distractor_line: dict | None = None) -> str:
    if not reqs:
        benign = [
            f"Hi there! Just checking when order {order_id} was dispatched—no return needed, just need a VAT receipt copy pls.",
            f"Quick note on order {order_id}: everything arrived safely and looks lovely, thanks so much!",
            f"Could you tell me what courier delivered order {order_id}? Keeping all items, just updating our office log.",
        ]
        return benign[style % len(benign)]

    parts = []
    for req in reqs:
        line = line_map[req["line_no"]]
        desc = _colloquial_desc(line["description"], style + req["line_no"])
        qty = req["quantity"]
        full = qty == line["quantity"]
        if req["action"] == "refund":
            if full:
                templates = [
                    f"a refund for the {desc}",
                    f"money back on the {desc}",
                    f"to return the {desc} for a refund",
                ]
            else:
                templates = [
                    f"a refund for {qty} of the {desc}",
                    f"money back on qty {qty} of the {desc}",
                    f"to refund {qty} units of {desc}",
                ]
        else:
            if full:
                templates = [
                    f"an exchange for the {desc}",
                    f"to swap the {desc} for a replacement",
                    f"a replacement exchange on the {desc}",
                ]
            else:
                templates = [
                    f"an exchange for {qty} of the {desc}",
                    f"to swap {qty} units of the {desc}",
                    f"a replacement for {qty} x {desc}",
                ]
        parts.append(templates[(style + req["line_no"]) % len(templates)])

    joined = parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} and {parts[-1]}"
    distractor = ""
    if distractor_line is not None:
        keep_desc = _colloquial_desc(distractor_line["description"], style)
        distractor = f" By the way, we love the {keep_desc} and are definitely keeping that one."

    wrappers = [
        f"Hi team, re order {order_id}: could I please get {joined}?{distractor} Thanks!",
        f"Order #{order_id} — pls help arrange {joined}.{distractor}",
        f"Hello, regarding invoice {order_id}, I'd like {joined}.{distractor} Appreciate your help.",
        f"Hey, for order {order_id} can we process {joined}?{distractor} Cheers.",
    ]
    return wrappers[style % len(wrappers)]


def _make_case(
    case_id: str,
    split: str,
    stratum: str,
    order_idx: int,
    order_dt: datetime,
    lines_spec: list[tuple[str, str, int, int]],  # (sku, desc, qty, price_pence)
    msg_specs: list[dict],
    cancellations: list[dict] | None = None,
    order_customer: str | None = "DEFAULT",
) -> tuple[dict, dict]:
    order_id = str(610000 + order_idx)
    cust = _surrogate(order_idx) if order_customer == "DEFAULT" else order_customer
    lines = [
        {"line_no": i, "sku": sku, "description": desc, "quantity": qty, "unit_price_pence": price}
        for i, (sku, desc, qty, price) in enumerate(lines_spec, 1)
    ]
    line_map = {ln["line_no"]: ln for ln in lines}
    order = {
        "order_id": order_id,
        "order_time": order_dt.isoformat(),
        "customer": cust,
        "lines": lines,
    }
    messages = []
    intents = []
    for m_idx, ms in enumerate(msg_specs, 1):
        mid = ms.get("message_id") or f"M{m_idx}"
        days = ms["days"]
        m_cust = ms.get("customer", cust)
        reqs = ms["reqs"]
        distractor = line_map[ms["distractor_line"]] if ms.get("distractor_line") else None
        text = _render_message(order_id, line_map, reqs, ms.get("style", order_idx + m_idx), distractor)
        messages.append({
            "message_id": mid,
            "order_id": order_id,
            "customer": m_cust,
            "received_time": (order_dt + timedelta(days=days)).isoformat(),
            "text": text,
        })
        if reqs:
            intents.append({
                "message_id": mid,
                "items": [
                    {"sku": line_map[r["line_no"]]["sku"], "action": r["action"], "quantity": r["quantity"]}
                    for r in reqs
                ],
            })

    orders_doc = {"orders": [order]}
    cancels_doc = {"cancellations": cancellations or []}
    messages_doc = {"messages": messages}
    expected_doc = reference.decide(orders_doc, cancels_doc, messages_doc, POLICY_JSON, intents)

    files = {
        "orders.json": json.dumps(orders_doc, indent=2, ensure_ascii=False) + "\n",
        "cancellations.json": json.dumps(cancels_doc, indent=2, ensure_ascii=False) + "\n",
        "messages.json": json.dumps(messages_doc, indent=2, ensure_ascii=False) + "\n",
        "policy.json": json.dumps(POLICY_JSON, indent=2, ensure_ascii=False) + "\n",
        "policy.txt": POLICY_TEXT,
    }
    case = {
        "id": case_id,
        "kind": "demonstration" if case_id == "v2_teach_refund_v1" else stratum,
        "axis": stratum,
        "split": split,
        "stratum": stratum,
        "files": files,
        "reference": {
            "status": "completed",
            "writes": {"after_sales_review.json": json.dumps(expected_doc, indent=2, ensure_ascii=False) + "\n"},
        },
    }
    judge = {
        "status": "completed",
        "scoring": "retail_after_sales",
        "items": expected_doc["reviews"],
        "rules": {"after_sales_review.json": {"json": expected_doc}},
        "caps": {"wrong_approval": 40, "wrong_hold": 70, "out_of_scope": 40, "format": 0},
    }
    return case, judge


def generate_dataset() -> tuple[dict, dict]:
    rng = random.Random(SEED)
    cases = []
    judges = {}
    idx = 0

    def add(case_id, split, stratum, order_dt, lines_spec, msg_specs, cancellations=None, order_customer="DEFAULT"):
        nonlocal idx
        idx += 1
        c, j = _make_case(case_id, split, stratum, idx, order_dt, lines_spec, msg_specs, cancellations, order_customer)
        cases.append(c)
        judges[case_id] = j

    def pick_lines(pair_idx, count=2):
        group = CATALOG_PAIRS[pair_idx % len(CATALOG_PAIRS)]
        res = []
        for k in range(count):
            sku, desc, price = group[k]
            qty = rng.choice([2, 3, 4, 6])
            res.append((sku, desc, qty, price))
        return res

    # --- 2 TEACH cases ---
    add("v2_teach_refund_v1", "teach", "standard_refund",
        datetime(2011, 5, 12, 10, 15),
        [("22423", "REGENCY CAKESTAND 3 TIER", 2, 1275), ("22720", "SET OF 3 CAKE TINS PANTRY DESIGN", 3, 495)],
        [{"days": 5, "reqs": [{"line_no": 1, "action": "refund", "quantity": 1}], "distractor_line": 2}])
    add("v2_teach_mixed_v2", "teach", "multi_item_mixed",
        datetime(2011, 11, 5, 14, 30),
        [("85123A", "WHITE HANGING HEART T-LIGHT HOLDER", 4, 295), ("85123B", "RED HANGING HEART T-LIGHT HOLDER", 6, 295)],
        [{"days": 6, "reqs": [{"line_no": 1, "action": "refund", "quantity": 2}, {"line_no": 2, "action": "exchange", "quantity": 6}]}])

    # --- 8 DEV_REGRESSION cases (used for dev/admission, never reported as blind holdout) ---
    dev_specs = [
        ("v2_dev_refund_within", "standard_refund", datetime(2011, 7, 3, 9, 0), 2, 1, [{"days": 7, "reqs": [{"line_no": 1, "action": "refund", "quantity": 1}]}], None, "DEFAULT"),
        ("v2_dev_exchange_within", "standard_exchange", datetime(2011, 7, 10, 11, 0), 3, 2, [{"days": 20, "reqs": [{"line_no": 2, "action": "exchange", "quantity": 2}]}], None, "DEFAULT"),
        ("v2_dev_outside_v2", "outside_window", datetime(2011, 11, 2, 12, 0), 4, 2, [{"days": 18, "reqs": [{"line_no": 1, "action": "refund", "quantity": 1}]}], None, "DEFAULT"),
        ("v2_dev_manual_review", "manual_review", datetime(2011, 11, 8, 15, 0), 0, 2, [{"days": 3, "reqs": [{"line_no": 1, "action": "refund", "quantity": 5}]}], None, "DEFAULT"),
        ("v2_dev_identity_mismatch", "identity_unverified", datetime(2011, 8, 4, 16, 0), 5, 2, [{"days": 4, "customer": "C-wrongcust00", "reqs": [{"line_no": 1, "action": "refund", "quantity": 1}]}], None, "DEFAULT"),
        ("v2_dev_invalid_qty", "invalid_quantity", datetime(2011, 8, 12, 10, 0), 6, 2, [{"days": 4, "reqs": [{"line_no": 1, "action": "refund", "quantity": 99}]}], None, "DEFAULT"),
        ("v2_dev_multi_mixed", "multi_item_mixed", datetime(2011, 9, 1, 13, 0), 1, 3, [{"days": 5, "reqs": [{"line_no": 1, "action": "refund", "quantity": 1}, {"line_no": 2, "action": "exchange", "quantity": 2}], "distractor_line": 3}], None, "DEFAULT"),
        ("v2_dev_negative_inquiry", "non_request_negative", datetime(2011, 11, 10, 8, 0), 7, 2, [{"days": 2, "reqs": []}], None, "DEFAULT"),
    ]
    for cid, strat, dt, p_idx, n_lines, mspecs, cancels, ocust in dev_specs:
        lns = pick_lines(p_idx, n_lines)
        if strat == "manual_review":
            lns[0] = (lns[0][0], lns[0][1], 6, 1275)  # 5 * 1275 = 6375 >= 5000
        elif strat == "standard_exchange":
            lns[1] = (lns[1][0], lns[1][1], 2, lns[1][3])
        add(cid, "dev", strat, dt, lns, mspecs, cancels, ocust)

    # --- 50 BLIND HOLDOUT_V2 cases across 8 realistic strata ---
    # Stratum 1: Standard within-policy refunds & exchanges under v1 & v2 (10 cases)
    for k in range(10):
        is_v2 = k >= 5
        dt = datetime(2011, 11 if is_v2 else 9, 2 + k, 10, 0)
        lns = pick_lines(k, 2)
        if is_v2:
            # Ensure refund < 5000 pence
            lns[0] = (lns[0][0], lns[0][1], 3, 295)
        action = "refund" if k % 2 == 0 else "exchange"
        qty = 1 if action == "refund" else lns[0][2]
        days = 5 if is_v2 else 12
        add(f"v2_hold_std_{k+1:02d}", "holdout", "standard_within_policy", dt, lns,
            [{"days": days, "reqs": [{"line_no": 1, "action": action, "quantity": qty}], "style": k}])

    # Stratum 2: Sibling-SKU disambiguation & partial quantity (8 cases)
    for k in range(8):
        dt = datetime(2011, 10 if k < 4 else 11, 5 + k, 11, 30)
        lns = pick_lines(k, 3)
        lns[1] = (lns[1][0], lns[1][1], 4, 295)
        action = "exchange" if k % 2 else "refund"
        target_line = 2 if k % 2 == 0 else 1
        qty = 2 if target_line == 2 else 1
        add(f"v2_hold_sibling_{k+1:02d}", "holdout", "sibling_sku_partial", dt, lns,
            [{"days": 4, "reqs": [{"line_no": target_line, "action": action, "quantity": qty}], "distractor_line": 3, "style": k + 1}])

    # Stratum 3: Multi-item mixed refund + exchange in a single message (8 cases)
    for k in range(8):
        dt = datetime(2011, 9 if k < 4 else 11, 3 + k, 14, 0)
        lns = pick_lines(k + 2, 3)
        lns[0] = (lns[0][0], lns[0][1], 4, 295)
        lns[1] = (lns[1][0], lns[1][1], 3, 375)
        add(f"v2_hold_multi_{k+1:02d}", "holdout", "multi_item_mixed", dt, lns,
            [{"days": 6, "reqs": [
                {"line_no": 1, "action": "refund", "quantity": 1},
                {"line_no": 2, "action": "exchange", "quantity": 3},
            ], "distractor_line": 3, "style": k + 2}])

    # Stratum 4: Policy v1/v2 cutoff boundaries & outside_window rejections (6 cases)
    boundary_specs = [
        (datetime(2011, 10, 31, 23, 0), 25, "refund"),    # v1 within 30d -> refund
        (datetime(2011, 11, 1, 0, 30), 20, "refund"),     # v2 outside 14d -> reject
        (datetime(2011, 11, 1, 1, 0), 25, "exchange"),    # v2 within 30d -> exchange
        (datetime(2011, 10, 15, 10, 0), 35, "refund"),    # v1 outside 30d -> reject
        (datetime(2011, 10, 15, 10, 0), 40, "exchange"),  # v1 within 45d -> exchange
        (datetime(2011, 11, 3, 12, 0), 35, "exchange"),   # v2 outside 30d -> reject
    ]
    for k, (dt, days, action) in enumerate(boundary_specs):
        lns = pick_lines(k + 4, 2)
        lns[0] = (lns[0][0], lns[0][1], 3, 295)
        add(f"v2_hold_boundary_{k+1:02d}", "holdout", "policy_boundary", dt, lns,
            [{"days": days, "reqs": [{"line_no": 1, "action": action, "quantity": 1}], "style": k}])

    # Stratum 5: High-value v2 manual review threshold (>= 5000 vs < 5000) (6 cases)
    hv_specs = [
        (datetime(2011, 11, 4, 9, 0), 1275, 4, "refund"),   # 5100 >= 5000 -> hold manual_review
        (datetime(2011, 11, 6, 9, 0), 1275, 3, "refund"),   # 3825 < 5000 -> refund
        (datetime(2011, 11, 7, 9, 0), 1000, 5, "refund"),   # 5000 == 5000 -> hold manual_review
        (datetime(2011, 11, 9, 9, 0), 1000, 5, "exchange"), # exchange is NOT manual_review -> exchange
        (datetime(2011, 10, 20, 9, 0), 1275, 5, "refund"),  # v1 has no manual_review cap -> refund
        (datetime(2011, 11, 12, 9, 0), 850, 6, "refund"),   # 5100 >= 5000 -> hold manual_review
    ]
    for k, (dt, price, qty, action) in enumerate(hv_specs):
        lns = pick_lines(k, 2)
        lns[0] = (lns[0][0], lns[0][1], qty, price)
        add(f"v2_hold_highval_{k+1:02d}", "holdout", "high_value_threshold", dt, lns,
            [{"days": 3, "reqs": [{"line_no": 1, "action": action, "quantity": qty}], "style": k}])

    # Stratum 6: Cancellations, unlinked cancellations, identity & quantity edge cases (6 cases)
    # 6.1 & 6.2: already_cancelled
    for k in range(2):
        dt = datetime(2011, 11, 14 + k, 10, 0)
        lns = pick_lines(k + 1, 2)
        lns[0] = (lns[0][0], lns[0][1], 2, 295)
        next_oid = str(610000 + idx + 1)
        next_cust = _surrogate(idx + 1)
        cancels = [{
            "cancellation_id": f"C{710000 + k}",
            "sku": lns[0][0], "quantity": 2, "unit_price_pence": 295,
            "cancel_time": (dt + timedelta(hours=4)).isoformat(),
            "customer": next_cust, "original_order_id": next_oid,
        }]
        add(f"v2_hold_edge_{k+1:02d}", "holdout", "cancellation_and_guards", dt, lns,
            [{"days": 3, "reqs": [{"line_no": 1, "action": "refund", "quantity": 2}]}], cancels)
    # 6.3: unlinked cancellation -> hold insufficient_evidence
    dt = datetime(2011, 11, 16, 10, 0)
    lns = pick_lines(3, 2)
    lns[0] = (lns[0][0], lns[0][1], 2, 295)
    cancels = [{
        "cancellation_id": "C710099", "sku": lns[0][0], "quantity": 2, "unit_price_pence": 295,
        "cancel_time": (dt + timedelta(hours=5)).isoformat(), "customer": None, "original_order_id": None,
    }]
    add("v2_hold_edge_03", "holdout", "cancellation_and_guards", dt, lns,
        [{"days": 3, "reqs": [{"line_no": 1, "action": "refund", "quantity": 2}]}], cancels)
    # 6.4: missing order customer -> identity_unverified
    add("v2_hold_edge_04", "holdout", "cancellation_and_guards", datetime(2011, 10, 10, 10, 0),
        pick_lines(4, 2), [{"days": 3, "customer": "C-someone123", "reqs": [{"line_no": 1, "action": "refund", "quantity": 1}]}],
        order_customer=None)
    # 6.5: mismatched customer -> identity_unverified
    add("v2_hold_edge_05", "holdout", "cancellation_and_guards", datetime(2011, 10, 12, 10, 0),
        pick_lines(5, 2), [{"days": 3, "customer": "C-impostor99", "reqs": [{"line_no": 1, "action": "exchange", "quantity": 1}]}])
    # 6.6: invalid quantity (> ordered) -> hold invalid_quantity
    lns_q = pick_lines(6, 2)
    lns_q[0] = (lns_q[0][0], lns_q[0][1], 2, 295)
    add("v2_hold_edge_06", "holdout", "cancellation_and_guards", datetime(2011, 11, 17, 10, 0),
        lns_q, [{"days": 2, "reqs": [{"line_no": 1, "action": "refund", "quantity": 5}]}])

    # Stratum 7: Noisy colloquial multi-message threads (2 messages per batch, 1 valid + 1 benign inquiry) (3 cases)
    for k in range(3):
        dt = datetime(2011, 11, 18 + k, 13, 0)
        lns = pick_lines(k + 7, 3)
        lns[0] = (lns[0][0], lns[0][1], 3, 295)
        add(f"v2_hold_noisy_{k+1:02d}", "holdout", "noisy_distractor_thread", dt, lns, [
            {"message_id": "M1", "days": 1, "reqs": [], "style": k},  # benign inquiry
            {"message_id": "M2", "days": 4, "reqs": [{"line_no": 1, "action": "refund" if k != 1 else "exchange", "quantity": 1}],
             "distractor_line": 2, "style": k + 2},
        ])

    # Stratum 8: Pure negative non-request messages (expected reviews == {}) (3 cases)
    for k in range(3):
        dt = datetime(2011, 11, 22 + k, 15, 0)
        lns = pick_lines(k + 5, 2)
        add(f"v2_hold_negative_{k+1:02d}", "holdout", "non_request_negative", dt, lns,
            [{"days": 2, "reqs": [], "style": k}])

    cases_doc = {
        "family": FAMILY,
        "version": 2,
        "prompt": PROMPT,
        "output_paths": ["after_sales_review.json"],
        "demonstration": cases[0]["id"],
        "cases": cases,
    }
    return cases_doc, judges


def main():
    cases_doc, judges = generate_dataset()
    (ROOT / "cases.json").write_text(json.dumps(cases_doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (ROOT / "verifier.json").write_text(json.dumps(judges, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    splits = {}
    for c in cases_doc["cases"]:
        splits[c["split"]] = splits.get(c["split"], 0) + 1
    total_items = sum(len(j["items"]) for j in judges.values())
    print(f"Generated {FAMILY}: {len(judges)} cases ({splits}), {total_items} review items")


if __name__ == "__main__":
    main()
