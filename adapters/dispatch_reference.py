"""Deterministic reference for the advanced dispatch-ledger task family."""
import csv
import io
import json
from collections import Counter, defaultdict
from datetime import date, datetime

FIELDS = ("site", "owner", "due", "priority")


def numbered_csv(text, delimiter=","):
    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    for row in reader:
        yield reader.line_num, {key: value.strip() for key, value in row.items()}


def read_changes(text, path):
    if path.endswith(".csv"):
        yield from numbered_csv(text)
    else:
        columns = ("ticket", "revision", "effective", "status", "field", "value")
        for line, row in enumerate(text.splitlines(), 1):
            if row.strip() and not row.startswith("#"):
                yield line, dict(zip(columns, map(str.strip, row.split("|")), strict=True))


def normalize(field, value):
    if not value or value.casefold() == "clear":
        return ""
    if field in {"site", "priority"}:
        return value.casefold()
    if field == "due":
        if " " in value:
            return datetime.strptime(value, "%d %b %Y").date().isoformat()
        return date.fromisoformat(value).isoformat()
    return value


def output_field(field):
    return "queue" if field == "site" else field


def build_ledger(inputs):
    config = json.loads(inputs["batch.json"])
    queues = {row["alias"].casefold(): row["queue"] for _, row in numbered_csv(inputs["queues.csv"])}
    originals = {}
    amendments = defaultdict(list)
    for path, text in sorted(inputs.items()):
        if path.startswith("inbox/original-"):
            for line, row in numbered_csv(text, "\t"):
                ticket = row.pop("ticket")
                if ticket in originals:
                    return {"status": "needs_review", "reason": "conflicting_required"}
                originals[ticket] = (row, path, line)
        if path.startswith("inbox/changes-"):
            for line, row in read_changes(text, path):
                if row["status"] == "approved" and row["effective"] <= config["cutoff"]:
                    amendments[(row["ticket"], row["field"])].append(
                        (int(row["revision"]), path, line, row["value"]))

    ready, held = {}, {}
    reasons = ("conflicting_required", "missing_required", "unsupported_category")
    for ticket, (original, base_path, base_line) in originals.items():
        record, source = {}, {}
        problems = defaultdict(list)
        for field in FIELDS:
            key = output_field(field)
            changes = amendments[(ticket, field)]
            path, line = base_path, base_line
            value = normalize(field, original[field])
            if changes:
                highest = max(revision for revision, *_ in changes)
                winners = sorted((p, l, normalize(field, v)) for rev, p, l, v in changes if rev == highest)
                if len({v for _, _, v in winners}) > 1:
                    problems["conflicting_required"].append(key)
                    continue
                path, line, value = winners[0]
            if not value:
                problems["missing_required"].append(key)
                continue
            if field == "site":
                value = queues.get(value)
            if value is None or (field == "priority" and value not in {"high", "normal", "low"}):
                problems["unsupported_category"].append(key)
                continue
            record[key] = value
            source[key] = f"{path}:{line}"
        if problems:
            reason = next(reason for reason in reasons if reason in problems)
            held[ticket] = {"reason": reason, "fields": sorted(problems[reason])}
        else:
            ready[ticket] = {**record, "source": source}
    payload = {"batch": config["batch"], "ready": ready, "held": held,
               "summary": {"ready": len(ready), "held": len(held),
                           "by_queue": dict(Counter(row["queue"] for row in ready.values()))}}
    return {"status": "completed", "writes": {"dispatch.json": json.dumps(payload, sort_keys=True)}}
