
"""Build the workflow-selection fixture registry from audited frozen captures."""
import argparse
from pathlib import Path

from repeat_benchmark import encode, load_families, load_frozen, save_json, sha


INTENT_TERMS = {
    "staffing": ["shift", "shifts", "shift coverage", "staffing", "staff schedule",
                 "staff roster", "employee coverage", "coverage roster", "rota"],
    "equipment": ["equipment", "gear", "loan", "loans", "lending", "borrow",
                  "reservation", "reservations", "kit reservation", "sign-outs"],
}


def record(workflow, kind, revision):
    return {"type": kind, "policy_key": kind, "policy_revision": revision,
            "sha256": sha(encode(workflow)), "workflow": workflow}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--schedule", required=True, type=Path, help="Verified shift_scheduling capture")
    parser.add_argument("--equipment", required=True, type=Path, help="Verified asset_loans capture")
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)
    if args.out.exists():
        parser.error("supply a fresh registry output file")
    try:
        catalog = load_families()
        schedule = load_frozen(args.schedule, [catalog["shift_scheduling"]])["shift_scheduling"]
        equipment = load_frozen(args.equipment, [catalog["asset_loans"]])["asset_loans"]
        if (schedule.get("executable", {}).get("kind") != "shift_schedule"
                or equipment.get("executable", {}).get("kind") != "asset_loans"):
            raise ValueError("both captures must contain the respective executable workflow")
    except (OSError, ValueError, KeyError) as error:
        parser.error(str(error))
    registry = {
        "version": 1,
        "intent_terms": INTENT_TERMS,
        "workflows": {
            "shift-v1": record(schedule, "staffing", "R1"),
            "shift-v2": record(schedule, "staffing", "R2"),
            "equipment-v1": record(equipment, "equipment", "L1"),
        },
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    save_json(args.out, registry)
    print(f"Prepared {len(registry['workflows'])} registry entries")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
