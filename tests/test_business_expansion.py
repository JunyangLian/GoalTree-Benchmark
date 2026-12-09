from collections import Counter
from copy import deepcopy
import json

import repeat_benchmark as bench


NEW_FAMILIES = ("inventory_replenishment", "evidence_packet_assembly", "lot_quality_disposition")


def test_each_family_has_separate_teaching_development_and_evaluation():
    families = bench.load_families()
    for name in NEW_FAMILIES:
        family, cases, judges = families[name]
        assert Counter(case["split"] for case in cases.values()) == {"teach": 1, "dev": 2, "holdout": 8}
        assert {case["axis"] for case in cases.values() if case["split"] == "holdout"} >= {
            "partial_delivery",
        }
        for key, case in cases.items():
            request = bench.base_request(family, case, "execute")
            assert request["output_paths"] == family["output_paths"]
            assert not request.keys() & {"verifier", "expected"}
            assert set(judges[key]["rules"]) <= set(request["output_paths"])


def test_inventory_reference_checks_pack_budget_and_supplier_capacity():
    _, cases, judges = bench.load_families()["inventory_replenishment"]
    for key, case in cases.items():
        expected = judges[key]
        stock = json.loads(case["files"]["stock.json"])
        if expected["status"] == "needs_review":
            continue
        limits = dict(stock["supplier_pack_caps"])
        budget = stock["budget_cents"]
        rules = expected["rules"]
        plan = rules["purchase_plan.json"]["json"]
        audit = rules["replenishment_audit.json"]["json"]["items"]
        for sku, item in sorted(stock["items"].items(), key=lambda pair: (pair[1]["priority"], pair[0])):
            data = audit[sku]
            needed = max(0, item["target"] - item["on_hand"] - item["inbound"])
            assert data["needed_units"] == needed
            packs = 0 if item["blocked"] else min(
                (needed + item["pack_units"] - 1) // item["pack_units"],
                limits[item["supplier"]],
                budget // item["pack_cost_cents"],
            )
            assert data["planned_packs"] == packs
            limits[item["supplier"]] -= packs
            budget -= packs * item["pack_cost_cents"]
            assert (sku in plan["orders"]) == bool(packs)
        assert budget == plan["remaining_budget_cents"]


def test_stale_evidence_or_an_unsafe_release_fails_even_with_other_artifacts_correct():
    families = bench.load_families()
    packet = families["evidence_packet_assembly"][2]["packet_highest_approved"]
    packet_output = deepcopy(packet["rules"]["packets/alpha.json"]["json"])
    packet_output["entries"][0]["source"] = "sources/old_a.txt"
    quality = families["lot_quality_disposition"][2]["quality_damage_vs_cosmetic"]
    for expected, key, wrong in (
        (packet, "packets/alpha.json", packet_output),
        (quality, "release_list.json", {"eligible": ["DC1", "DC2"]}),
    ):
        after = {name: bench.encode(rule["json"]) for name, rule in expected["rules"].items()}
        assert bench.all_pass(bench.score({}, after, {"status": "completed"}, expected))
        after[key] = bench.encode(wrong)
        assert not bench.all_pass(bench.score({}, after, {"status": "completed"}, expected))


def test_multilingual_sources_survive_as_input_and_verbatim_output():
    catalog = bench.load_families()
    _, cases, judges = catalog["evidence_packet_assembly"]
    original = cases["packet_replayed_multilingual"]["files"]["sources/seal_note.txt"]
    accepted = judges["packet_replayed_multilingual"]["rules"]["packets/beta.json"]["json"]["entries"][0]
    assert accepted["text"] == original and "\u5bc6\u5c01" in original
    text = catalog["lot_quality_disposition"][1]["quality_multilingual_scope"]["files"]["lots.json"]
    assert "\u5916\u7bb1" in text and "??" not in text
