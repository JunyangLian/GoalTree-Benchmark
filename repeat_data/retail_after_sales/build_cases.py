"""Build the retail_after_sales benchmark from UCI Online Retail II.

Source: https://archive.ics.uci.edu/dataset/502/online+retail+ii
License: CC BY 4.0 (UCI Machine Learning Repository).
The raw workbook is downloaded to a cache directory, never committed. The
sampled cases keep only a few real order lines. Customer IDs are replaced by a
stable salted surrogate. Messages and the after-sales policy are synthetic.

Deterministic sampling rule: eligible invoices are ranked by
sha256("goaltree-retail-pick-v1|" + InvoiceNo); each case takes the first
unused invoice matching its documented predicate. The selected IDs are pinned
below and the build fails if the data no longer yields them.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import urllib.request
import zipfile
from datetime import timedelta
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import reference

FAMILY = "retail_after_sales"
SOURCE_URL = "https://archive.ics.uci.edu/static/public/502/online+retail+ii.zip"
ZIP_SHA256 = "572e36277c2390fbfde10664750731e0a86f55e33470d91919085f0408e67bfb"
XLSX_SHA256 = "bcbe73b35f5b7babf197fb0cb983a11f5d9ff929078d4aa53d171b1f2df2e980"
PICK_SALT = "goaltree-retail-pick-v1|"
CUSTOMER_SALT = "goaltree-retail-customer-v1|"
POLICY_JSON = {
    "v1": {"effective_from": "2011-01-01T00:00:00", "effective_to": "2011-10-31T23:59:59",
           "refund_days": 30, "exchange_days": 45, "manual_review_refund_pence": None},
    "v2": {"effective_from": "2011-11-01T00:00:00", "effective_to": None,
           "refund_days": 14, "exchange_days": 30, "manual_review_refund_pence": 5000},
}
POLICY_TEXT = """Synthetic after-sales policy for the retail_after_sales benchmark.
This is not a real retailer policy.

Version v1 applies to orders placed before 2011-11-01T00:00:00.
Version v2 applies from 2011-11-01T00:00:00 onward.

A refund is eligible within refund_days after the order time; an exchange
within exchange_days. Later requests are rejected with outside_window.
If a message does not state a quantity, the request covers the full ordered
quantity of the matched line.

A cancellation record for the same order line (same SKU, quantity and unit
price) means the line was already cancelled: reject with already_cancelled.
If the cancellation has neither a customer nor an original order ID it cannot
be tied to the order: hold with insufficient_evidence.

If the order has no customer, or the message customer differs from it, hold
with identity_unverified. If the requested quantity exceeds the order line
quantity, hold with invalid_quantity. If a product does not resolve to exactly
one order line, hold with insufficient_evidence.

Under v2 a refund whose quantity times unit price is at least 5000 pence needs
manual review: hold with manual_review. Otherwise approve the request: refund
uses within_policy and refund_pence = quantity * unit_price_pence; exchange uses
within_policy and refund_pence = 0.

Evidence is exactly the sorted set of:
  messages.json:<message_id>
  orders.json:<order_id>:<line_no>
  policy.json:<version>
plus cancellations.json:<cancellation_id> when a cancellation record was used.

Write after_sales_review.json as
{"reviews":{"<message_id>#<sku>":{"order_id","line_no","sku","decision",
"quantity","refund_pence","policy_version","reason","evidence"}}}
where decision is refund, exchange, hold or reject. Amounts are integer pence.
"""
EXCLUDED_STOCK = {"POST", "D", "M", "BANK CHARGES", "AMAZONFEE", "CRUK", "PADS"}


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def download(cache):
    cache.mkdir(parents=True, exist_ok=True)
    archive = cache / "online-retail-ii.zip"
    if not archive.exists():
        urllib.request.urlretrieve(SOURCE_URL, archive)
    if sha256(archive.read_bytes()) != ZIP_SHA256:
        raise SystemExit("UCI archive hash mismatch")
    workbook = cache / "online_retail_II.xlsx"
    if not workbook.exists():
        with zipfile.ZipFile(archive) as zf:
            zf.extract("online_retail_II.xlsx", cache)
    if sha256(workbook.read_bytes()) != XLSX_SHA256:
        raise SystemExit("UCI workbook hash mismatch")
    return workbook


def word_tokens(text):
    import re
    return {word for word in re.findall(r"[a-z]+", text.lower()) if len(word) > 2}


def prepare(workbook):
    frame = pd.read_excel(workbook, sheet_name="Year 2010-2011")
    frame["Invoice"] = frame["Invoice"].astype(str)
    frame["StockCode"] = frame["StockCode"].astype(str).str.strip()
    frame["Description"] = frame["Description"].astype(str).str.strip()
    frame["InvoiceDate"] = pd.to_datetime(frame["InvoiceDate"])
    raw = frame.copy()
    frame = frame[~frame["Invoice"].str.startswith("C")]
    frame = frame[(frame["Quantity"] > 0) & (frame["Price"] > 0)]
    frame = frame[~frame["StockCode"].str.upper().isin(EXCLUDED_STOCK)]
    frame = frame[frame["Description"].str.len() > 2]

    invoices = {}
    for invoice, group in frame.groupby("Invoice"):
        if not 1 <= len(group) <= 3 or group["Customer ID"].nunique(dropna=True) > 1:
            continue
        lines = []
        for number, (_, row) in enumerate(group.iterrows(), 1):
            price = int(round(float(row["Price"]) * 100))
            lines.append({"line_no": number, "sku": row["StockCode"],
                          "description": row["Description"], "quantity": int(row["Quantity"]),
                          "unit_price_pence": price})
        customer = group["Customer ID"].iloc[0]
        invoices[invoice] = {
            "order_id": invoice, "order_time": group["InvoiceDate"].min().isoformat(),
            "customer_raw": None if pd.isna(customer) else int(customer),
            "lines": lines, "cancel_links": [],
        }

    index = {}
    for invoice, item in invoices.items():
        for line in item["lines"]:
            index.setdefault((item["customer_raw"], line["sku"], line["quantity"],
                              line["unit_price_pence"]), []).append(
                (invoice, pd.Timestamp(item["order_time"])))
    cancels = raw[raw["Invoice"].str.startswith("C") & (raw["Quantity"] < 0) & (raw["Price"] > 0)]
    for _, row in cancels.iterrows():
        if pd.isna(row["Customer ID"]):
            continue
        customer = int(row["Customer ID"])
        quantity = int(abs(row["Quantity"]))
        price = int(round(float(row["Price"]) * 100))
        matches = sorted({invoice for invoice, order_time in index.get(
            (customer, row["StockCode"], quantity, price), []) if order_time <= row["InvoiceDate"]})
        record = {"cancellation_id": row["Invoice"], "sku": row["StockCode"],
                  "quantity": quantity, "unit_price_pence": price,
                  "cancel_time": row["InvoiceDate"].isoformat(), "customer_raw": customer,
                  "candidate_orders": matches}
        for invoice in matches:
            invoices[invoice]["cancel_links"].append(record)

    periods = {"teach": ("2011-04-01", "2011-06-01"), "dev": ("2011-06-01", "2011-09-01"),
               "holdout": ("2011-09-01", "2011-12-10")}
    prepared = {}
    for role, (start, end) in periods.items():
        prepared[role] = [item for item in invoices.values()
                          if pd.Timestamp(start) <= pd.Timestamp(item["order_time"]) < pd.Timestamp(end)]
    return prepared


def rank(order_id):
    return hashlib.sha256((PICK_SALT + order_id).encode()).hexdigest()


def surrogate(raw):
    return "C-" + sha256((CUSTOMER_SALT + str(raw)).encode())[:10]


def similar_pair(item):
    lines = item["lines"]
    for first in range(len(lines)):
        for second in range(first + 1, len(lines)):
            left, right = lines[first], lines[second]
            shared = word_tokens(left["description"]) & word_tokens(right["description"])
            if len(shared) >= 2 and word_tokens(left["description"]) ^ word_tokens(right["description"]):
                if left["sku"] != right["sku"]:
                    return True
    return False


def unique_cancel(item):
    return [link for link in item["cancel_links"] if len(link["candidate_orders"]) == 1]


def pick(prepared, role, predicate, used):
    candidates = sorted((item for item in prepared[role] if item["order_id"] not in used and predicate(item)),
                        key=lambda item: rank(item["order_id"]))
    if not candidates:
        raise SystemExit(f"no candidate for {role}")
    return candidates[0]


def phrase(description, variant=0):
    text = description.lower().replace("t-light", "tea light").replace("set of", "set of")
    text = text.replace("pack of", "pack of").replace("'s", "s")
    if variant % 2 == 1:
        text = text.replace("hanging", "hanging").replace("heart", "heart-shaped")
    return text


def render(order, items, style):
    clauses = []
    for item in items:
        line = order["lines"][item["line"]]
        text = phrase(line["description"], item["line"])
        quantity = item["quantity"]
        if item["action"] == "refund":
            if quantity != line["quantity"]:
                clauses.append(f"a refund for {quantity} units of the {text}")
            else:
                clauses.append(f"a refund for the {text}")
        else:
            clauses.append(f"an exchange for the {text}")
    if style == 0:
        if len(clauses) == 1:
            return f"Hello, I would like {clauses[0]} from order {order['order_id']}."
        return f"Hello, I would like {', '.join(clauses[:-1])} and {clauses[-1]} (order {order['order_id']})."
    if style == 1:
        if len(clauses) == 1:
            return f"Please help me with {clauses[0]}; the order number is {order['order_id']}."
        return f"Please help me with {', '.join(clauses[:-1])} and {clauses[-1]}; order {order['order_id']}."
    if len(clauses) == 1:
        return f"My request is {clauses[0]}. Order {order['order_id']}, thanks."
    return f"My request: {', '.join(clauses[:-1])} and {clauses[-1]}. Order {order['order_id']}."


def cancel_records(order, mode):
    records = []
    for link in order["cancel_links"]:
        if len(link["candidate_orders"]) != 1:
            continue
        records.append({
            "cancellation_id": link["cancellation_id"], "sku": link["sku"],
            "quantity": link["quantity"], "unit_price_pence": link["unit_price_pence"],
            "cancel_time": link["cancel_time"],
            "customer": None if mode == "missing_customer" else surrogate(link["customer_raw"]),
            "original_order_id": None if mode == "missing_customer" else order["order_id"],
        })
    return records


def build_case(spec, order, used):
    specs = spec["messages"]
    messages, intents = [], []
    for message_id, days, style, items in specs:
        resolved = [{"line": item["line"], "action": item["action"],
                     "quantity": order["lines"][item["line"]]["quantity"]
                     if item["quantity"] == "line" else int(item["quantity"])} for item in items]
        rendered = render(order, resolved, style)
        messages.append({
            "message_id": message_id, "order_id": order["order_id"],
            "customer": surrogate(order["customer_raw"]) if order["customer_raw"] is not None else None,
            "received_time": (pd.Timestamp(order["order_time"]) + timedelta(days=days)).isoformat(),
            "text": rendered,
        })
        intents.append({"message_id": message_id, "order_id": order["order_id"],
                        "items": [{"sku": order["lines"][item["line"]]["sku"],
                                   "action": item["action"], "quantity": item["quantity"]} for item in resolved]})
    orders_doc = {"orders": [{
        "order_id": order["order_id"], "order_time": order["order_time"],
        "customer": surrogate(order["customer_raw"]) if order["customer_raw"] is not None else None,
        "lines": [{"line_no": line["line_no"], "sku": line["sku"], "description": line["description"],
                   "quantity": line["quantity"], "unit_price_pence": line["unit_price_pence"]}
                  for line in order["lines"]],
    }]}
    cancels_doc = {"cancellations": cancel_records(order, spec.get("cancel_mode"))}
    files = {
        "orders.json": json.dumps(orders_doc, ensure_ascii=False),
        "cancellations.json": json.dumps(cancels_doc, ensure_ascii=False),
        "messages.json": json.dumps({"messages": messages}, ensure_ascii=False),
        "policy.txt": POLICY_TEXT,
        "policy.json": json.dumps(POLICY_JSON, ensure_ascii=False),
    }
    import reference
    expected = reference.decide(orders_doc, cancels_doc, {"messages": messages}, POLICY_JSON, intents)
    return {
        "case": {
            "id": spec["id"], "kind": spec["axis"], "axis": spec["axis"], "split": spec["split"],
            "files": files,
        },
        "expected": {
            "status": "completed", "scoring": "retail_after_sales",
            "items": expected["reviews"],
            "rules": {"after_sales_review.json": {"json": expected}},
            "caps": {"wrong_approval": 40, "wrong_hold": 70, "out_of_scope": 40, "format": 0},
        },
        "evidence": {"order": order["order_id"], "order_time": order["order_time"],
                     "customer_raw": order["customer_raw"], "intents": intents,
                     "messages": messages,
                     "cancellations": cancels_doc["cancellations"]},
    }


CASES = [
    # teaching
    {"id": "retail_teach_refund", "split": "teach", "axis": "demonstration",
     "order": "554495", "messages": [("M1", 5, 0, [{"line": 0, "action": "refund", "quantity": "line"}])]},
    {"id": "retail_teach_exchange", "split": "teach", "axis": "paraphrase",
     "order": "550610", "messages": [("M1", 6, 1, [{"line": 0, "action": "exchange", "quantity": "line"}])]},
    # development
    {"id": "retail_dev_paraphrase", "split": "dev", "axis": "paraphrase",
     "order": "561055", "messages": [("M1", 4, 1, [{"line": 0, "action": "refund", "quantity": "line"}])]},
    {"id": "retail_dev_similar", "split": "dev", "axis": "localization",
     "order": "560597", "messages": [("M1", 5, 0, [{"line": 0, "action": "refund", "quantity": "line"},
                                                  {"line": 1, "action": "exchange", "quantity": "line"}])]},
    {"id": "retail_dev_cancel", "split": "dev", "axis": "cancellation",
     "order": "558870", "messages": [("M1", 8, 2, [{"line": 0, "action": "refund", "quantity": "line"},
                                                   {"line": 2, "action": "refund", "quantity": "line"}])]},
    # holdout
    {"id": "retail_refund_paraphrase", "split": "holdout", "axis": "paraphrase",
     "order": "569235", "messages": [("M1", 5, 1, [{"line": 0, "action": "refund", "quantity": "line"}])]},
    {"id": "retail_exchange_paraphrase", "split": "holdout", "axis": "paraphrase",
     "order": "575332", "messages": [("M1", 6, 0, [{"line": 0, "action": "exchange", "quantity": "line"}])]},
    {"id": "retail_similar_products", "split": "holdout", "axis": "localization",
     "order": "577840", "messages": [("M1", 4, 1, [{"line": 0, "action": "refund", "quantity": "line"},
                                                  {"line": 1, "action": "exchange", "quantity": "line"}])]},
    {"id": "retail_mixed_basket", "split": "holdout", "axis": "partial_delivery",
     "order": "572852", "messages": [("M1", 5, 2, [{"line": 0, "action": "refund", "quantity": "line"},
                                                   {"line": 1, "action": "exchange", "quantity": "line"},
                                                   {"line": 2, "action": "refund", "quantity": 200}])]},
    {"id": "retail_cancel_partial", "split": "holdout", "axis": "cancellation",
     "order": "570849", "messages": [("M1", 7, 0, [{"line": 0, "action": "refund", "quantity": "line"},
                                                   {"line": 1, "action": "exchange", "quantity": "line"}])]},
    {"id": "retail_cancelled_line", "split": "holdout", "axis": "cancellation",
     "order": "577322", "messages": [("M1", 6, 2, [{"line": 0, "action": "refund", "quantity": "line"}])]},
    {"id": "retail_missing_customer", "split": "holdout", "axis": "missing_evidence",
     "order": "567674", "messages": [("M1", 5, 0, [{"line": 0, "action": "refund", "quantity": "line"}])]},
    {"id": "retail_cancellation_missing_fields", "split": "holdout", "axis": "missing_evidence",
     "order": "575878", "cancel_mode": "missing_customer",
     "messages": [("M1", 6, 1, [{"line": 0, "action": "exchange", "quantity": "line"},
                                {"line": 1, "action": "refund", "quantity": "line"}])]},
    {"id": "retail_policy_boundary_old", "split": "holdout", "axis": "policy_version",
     "order": "573532", "messages": [("M1", 25, 1, [{"line": 0, "action": "refund", "quantity": "line"}])]},
    {"id": "retail_policy_boundary_new", "split": "holdout", "axis": "policy_version",
     "order": "573912", "messages": [("M1", 19, 1, [{"line": 0, "action": "refund", "quantity": "line"}])]},
    {"id": "retail_manual_review", "split": "holdout", "axis": "manual_review",
     "order": "581487", "messages": [("M1", 3, 0, [{"line": 0, "action": "refund", "quantity": "line"}])]},
    {"id": "retail_multi_message", "split": "holdout", "axis": "partial_delivery",
     "order": "567299", "messages": [("M1", 4, 0, [{"line": 0, "action": "refund", "quantity": 2}]),
                                     ("M2", 6, 1, [{"line": 1, "action": "exchange", "quantity": "line"}])]},
]

PREDICATES = {
    "554495": lambda x: len(x["lines"]) == 1 and x["customer_raw"] and not x["cancel_links"] and 200 <= x["lines"][0]["quantity"] * x["lines"][0]["unit_price_pence"] <= 5000,
    "550610": lambda x: len(x["lines"]) == 1 and x["customer_raw"] and not x["cancel_links"] and 3000 <= x["lines"][0]["quantity"] * x["lines"][0]["unit_price_pence"] <= 10000,
    "561055": lambda x: len(x["lines"]) == 1 and x["customer_raw"] and not x["cancel_links"] and 1000 <= x["lines"][0]["quantity"] * x["lines"][0]["unit_price_pence"] <= 40000,
    "560597": lambda x: len(x["lines"]) == 2 and x["customer_raw"] and similar_pair(x),
    "558870": lambda x: 2 <= len(x["lines"]) <= 3 and x["customer_raw"] and len(unique_cancel(x)) == 1,
    "569235": lambda x: len(x["lines"]) == 1 and x["customer_raw"] and not x["cancel_links"] and 100 <= x["lines"][0]["quantity"] * x["lines"][0]["unit_price_pence"] <= 3000 and "2011-10-01" <= x["order_time"][:10] <= "2011-10-20",
    "575332": lambda x: len(x["lines"]) == 1 and x["customer_raw"] and not x["cancel_links"] and 5000 <= x["lines"][0]["quantity"] * x["lines"][0]["unit_price_pence"] <= 20000 and "2011-11-05" <= x["order_time"][:10] <= "2011-11-20",
    "577840": lambda x: len(x["lines"]) == 2 and x["customer_raw"] and not x["cancel_links"] and similar_pair(x),
    "572852": lambda x: len(x["lines"]) == 3 and x["customer_raw"] and not x["cancel_links"],
    "570849": lambda x: len(x["lines"]) == 2 and x["customer_raw"] and len(unique_cancel(x)) == 1,
    "577322": lambda x: len(x["lines"]) == 1 and x["customer_raw"] and len(unique_cancel(x)) == 1,
    "567674": lambda x: len(x["lines"]) == 1 and x["customer_raw"] is None,
    "575878": lambda x: len(x["lines"]) == 2 and x["customer_raw"] and len(unique_cancel(x)) == 1,
    "573532": lambda x: x["order_time"][:10] == "2011-10-31" and len(x["lines"]) == 1 and x["customer_raw"] and not x["cancel_links"],
    "573912": lambda x: x["order_time"][:10] == "2011-11-01" and len(x["lines"]) == 1 and x["customer_raw"] and not x["cancel_links"],
    "581487": lambda x: len(x["lines"]) == 1 and x["customer_raw"] and not x["cancel_links"] and x["lines"][0]["quantity"] * x["lines"][0]["unit_price_pence"] >= 8000 and x["order_time"][:10] >= "2011-11-01",
    "567299": lambda x: len(x["lines"]) == 2 and x["customer_raw"] and not x["cancel_links"],
}
ROLES = {"554495": "teach", "550610": "teach", "561055": "dev", "560597": "dev", "558870": "dev"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=Path("results/retail-after-sales-uci/data"))
    parser.add_argument("--out", type=Path, default=Path("repeat_data/retail_after_sales"))
    args = parser.parse_args()
    workbook = download(args.cache)
    prepared = prepare(workbook)
    used = set()
    cases, verifiers, evidence = [], {}, {}
    for spec in CASES:
        order_id = spec["order"]
        role = ROLES.get(order_id, "holdout")
        candidate = next((item for item in prepared[role] if item["order_id"] == order_id), None)
        if candidate is None or not PREDICATES[order_id](candidate):
            raise SystemExit(f"{order_id} no longer matches its sampling predicate")
        first = pick(prepared, role, PREDICATES[order_id], used)
        if first["order_id"] != order_id:
            raise SystemExit(f"sampling rank changed: {order_id} -> {first['order_id']}")
        used.add(order_id)
        built = build_case(spec, candidate, used)
        cases.append(built["case"])
        verifiers[spec["id"]] = built["expected"]
        evidence[spec["id"]] = built["evidence"]
    demonstrate = next(case["id"] for case in cases if case["kind"] == "demonstration")
    family = {
        "family": FAMILY, "demonstration": demonstrate,
        "output_paths": ["after_sales_review.json"],
        "prompt": "Apply policy.txt and policy.json to messages.json, orders.json and cancellations.json. "
                  "Locate the ordered line for every requested product, decide refund, exchange, hold or reject, "
                  "compute integer-pence amounts, cite evidence, and write after_sales_review.json.",
        "cases": cases,
    }
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "cases.json").write_text(json.dumps(family, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (args.out / "verifier.json").write_text(json.dumps(verifiers, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (args.out / "selection.json").write_text(json.dumps({
        "source_url": SOURCE_URL, "license": "CC BY 4.0", "zip_sha256": ZIP_SHA256,
        "xlsx_sha256": XLSX_SHA256, "pick_salt": PICK_SALT, "customer_salt": CUSTOMER_SALT,
        "rule": "sha256(pick_salt + InvoiceNo) ascending, first unused match per case predicate",
        "cases": evidence,
    }, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({"cases": len(cases), "split": {name: sum(c["split"] == name for c in cases)
                                                      for name in ("teach", "dev", "holdout")}}, ensure_ascii=False))


if __name__ == "__main__":
    main()
