"""Offline scripted control. Does not load benchmark cases or reference outputs."""
import csv
import io
import json
import re
import sys

from dispatch_reference import build_ledger


STEPS = {
    "dispatch_ledger": {"operation": "dispatch"},
    "records": {
        "operation": "extract",
        "aliases": {"title": ["title", "subject"], "owner": ["owner", "assigned to"],
                    "due": ["due", "deadline"]},
    },
    "archive": {
        "operation": "archive",
        "routes": {"receipt": "receipts", "invoice": "receipts", "memo": "memos", "note": "memos"},
    },
    "reconciliation": {"operation": "reconcile", "id": ["id", "order_id"], "amount": ["amount", "paid"]},
}


def escalation(reason):
    return {"status": "needs_review", "reason": reason}


def completed(writes):
    return {"status": "completed", "writes": writes}


def fields(text):
    values = {}
    for line in text.splitlines():
        if ":" in line:
            key, value = line.split(":", 1)
            values.setdefault(key.strip().casefold(), set()).add(value.strip())
    return values


def extract(inputs, step):
    records = {}
    for name, text in sorted(inputs.items()):
        if not name.startswith("inbox/"):
            continue
        labels = fields(text)
        values = {}
        for key, aliases in step["aliases"].items():
            matches = set().union(*(labels.get(alias, set()) for alias in aliases)) - {""}
            if not matches:
                return escalation("missing_required")
            if len(matches) > 1:
                return escalation("conflicting_required")
            values[key] = matches.pop()
        records[name.split("/")[-1]] = values
    return completed({"records.json": json.dumps(records, ensure_ascii=False)})


def archive(inputs, step):
    writes = {}
    for name, text in sorted(inputs.items()):
        if not name.startswith("inbox/"):
            continue
        kinds = fields(text).get("kind", set())
        if len(kinds) != 1 or next(iter(kinds)).casefold() not in step["routes"]:
            return escalation("unsupported_category")
        category = step["routes"][next(iter(kinds)).casefold()]
        target = f"archive/{category}/{name.split('/')[-1]}"
        if target in inputs:
            if inputs[target] != text:
                return escalation("archive_conflict")
        else:
            writes[target] = text
    return completed(writes)


def read_amounts(text, step):
    amounts = {}
    for row in csv.DictReader(io.StringIO(text)):
        identity = next((row[key] for key in step["id"] if key in row), "")
        amount = next((row[key] for key in step["amount"] if key in row), "")
        if identity in amounts:
            raise ValueError("duplicate_id")
        if not isinstance(amount, str) or not re.fullmatch(r"[0-9]+", amount):
            raise ValueError("invalid_amount")
        amounts[identity] = int(amount)
    return amounts


def reconcile(inputs, step):
    try:
        expected = read_amounts(inputs["expected.csv"], step)
        received = read_amounts(inputs["received.csv"], step)
    except ValueError as error:
        return escalation(str(error))
    overlap = expected.keys() & received.keys()
    output = {"matched": sorted(key for key in overlap if expected[key] == received[key]),
              "missing": sorted(expected.keys() - received.keys()),
              "extra": sorted(received.keys() - expected.keys()),
              "mismatched": sorted(key for key in overlap if expected[key] != received[key])}
    return completed({"reconciliation.json": json.dumps(output)})


OPERATIONS = {"extract": extract, "archive": archive, "reconcile": reconcile,
              "dispatch": lambda inputs, step: build_ledger(inputs)}


def plan(inputs, step, result):
    operation = step["operation"]
    if operation == "dispatch":
        sources = sorted(name for name in inputs if name.startswith("inbox/") or
                         name in {"batch.json", "queues.csv", "policy.txt"})
    elif operation == "reconcile":
        sources = ["expected.csv", "received.csv"]
    else:
        prefixes = ("inbox/", "archive/") if operation == "archive" else ("inbox/",)
        sources = sorted(name for name in inputs if name.startswith(prefixes))
    if result["status"] == "needs_review":
        return {"input_paths": sources, "output_paths": [], "risks": [result["reason"]]}
    outputs = list(result["writes"])
    if operation == "archive":
        outputs = []
        for name, text in inputs.items():
            if name.startswith("inbox/"):
                category = step["routes"][next(iter(fields(text)["kind"])).casefold()]
                outputs.append(f"archive/{category}/{name.split('/')[-1]}")
    return {"input_paths": sources, "output_paths": sorted(outputs), "risks": []}


def respond(request):
    stage = request["stage"]
    workflow = request.get("workflow") or {"steps": [STEPS[request["family"]]],
                                           "parameters": ["inputs", "field and category aliases"],
                                           "outputs": ["family deliverables"],
                                           "checks": ["verify output content and input preservation"],
                                           "escalations": ["missing, conflicting or unsupported input"]}
    step = workflow["steps"][0]
    if stage == "learn":
        if not request["verified_demonstration"]["writes"]:
            return escalation("other")
        return {"status": "completed", "workflow": workflow}
    result = OPERATIONS[step["operation"]](request["inputs"], step)
    if stage == "demonstrate" and result["status"] == "completed":
        result["activity"] = ["Read task inputs", f"Apply the {step['operation']} rules", "Prepare outputs"]
    if stage in {"prepare", "check"}:
        expected_plan = plan(request["inputs"], step, result)
        if stage == "prepare":
            return {"status": "completed", "checkpoint": expected_plan}
        if expected_plan["risks"]:
            return escalation(expected_plan["risks"][0])
        return {"status": "approve"} if expected_plan == request["checkpoint"] else escalation("other")
    if stage == "review" and result["status"] == "completed":
        return {"status": "approve"} if result == request["proposal"] else escalation("other")
    return result


def main():
    print(json.dumps(respond(json.load(sys.stdin)), ensure_ascii=True))


if __name__ == "__main__":
    main()
