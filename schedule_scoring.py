
"""Score a roster by its constraints and penalty rather than a canonical assignment."""
from itertools import combinations
import json


def rule_checks(problem, assignments):
    shifts = problem["shifts"]
    staff = problem["staff"]
    closed = problem["policy"]["closed"]
    known = assignments.keys() <= shifts.keys()
    assigned = {shift: worker for shift, worker in assignments.items() if shift in shifts}
    eligible = [worker in staff and shift not in closed
                and shift in staff[worker]["available"]
                and shifts[shift]["skill"] in staff[worker]["skills"]
                for shift, worker in assigned.items()]
    pairs = [(shifts[a], shifts[b]) for a, b in combinations(assigned, 2)
             if assigned[a] == assigned[b]]
    overlap_free = all(a["start"] >= b["end"] or b["start"] >= a["end"] for a, b in pairs)
    within_limit = all(sum(value == worker for value in assigned.values()) <= row["max_shifts"]
                       for worker, row in staff.items())
    return known and all(eligible) and overlap_free and within_limit


def penalty(problem, assignments):
    policy = problem["policy"]
    avoid = sum(shift in problem["staff"][worker].get("avoid", [])
                for shift, worker in assignments.items())
    changes = sum(shift in problem["previous"] and worker != problem["previous"][shift]
                  for shift, worker in assignments.items())
    return avoid * policy["avoid_cost"] + changes * policy["change_cost"]


def best_assignment(problem):
    """Small exhaustive oracle used for fixtures and the verifier, never by a model adapter."""
    if problem["shifts"].keys() & set(problem["policy"]["closed"]):
        return None, None
    shifts = list(problem["shifts"])
    best, best_cost = None, None

    def search(partial):
        nonlocal best, best_cost
        if not rule_checks(problem, partial):
            return
        current = penalty(problem, partial)
        if best_cost is not None and current >= best_cost:
            return
        if len(partial) == len(shifts):
            best, best_cost = dict(partial), current
            return
        shift = shifts[len(partial)]
        for worker in problem["staff"]:
            partial[shift] = worker
            search(partial)
            del partial[shift]

    search({})
    return best, best_cost


def schedule_check(before, after, path, unique_object):
    problem = json.loads(before["roster.json"])
    best, best_cost = best_assignment(problem)
    try:
        result = json.loads(after[path], object_pairs_hook=unique_object)
        assignments = result["assignments"]
        if (set(result) != {"assignments", "penalty"} or not isinstance(assignments, dict)
                or any(not isinstance(worker, str) for worker in assignments.values())
                or type(result["penalty"]) is not int):
            raise ValueError("invalid schedule shape")
    except (KeyError, TypeError, ValueError, RecursionError):
        return {"name": f"artifact:{path}", "passed": False, "matched_units": 0,
                "total_units": 4, "detail": "missing or invalid roster"}
    coverage = assignments.keys() == problem["shifts"].keys()
    feasible = rule_checks(problem, assignments)
    actual_cost = penalty(problem, assignments) if coverage and feasible else None
    checks = {"coverage": coverage, "hard_constraints": feasible,
              "penalty_reported_correctly": actual_cost is not None and result["penalty"] == actual_cost,
              "minimum_penalty": best is not None and actual_cost == best_cost}
    return {"name": f"artifact:{path}", "passed": all(checks.values()),
            "matched_units": sum(checks.values()), "total_units": len(checks),
            "constraints": checks, "minimum_penalty": best_cost, "actual_penalty": actual_cost}
