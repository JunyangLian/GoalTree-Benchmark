
import json
from unittest import TestCase

import repeat_benchmark as bench


class WorkflowSelectionTests(TestCase):
    def setUp(self):
        self.family, self.cases, self.judges = bench.load_families()["workflow_selection"]

    def assess(self, case, *, changes=None):
        before = {name: text.encode("utf-8") for name, text in self.cases[case]["files"].items()}
        expected = self.judges[case]
        after = {**before, **{name: bench.encode(rule["json"])
                             for name, rule in expected["rules"].items()}}
        after.update({name: bench.encode(value) for name, value in (changes or {}).items()})
        decision = {"status": "completed"}
        checks = bench.score(before, after, decision, expected)
        return {check["name"]: check for check in checks}, bench.task_grade(
            checks, expected, decision, protocol_ok=True)

    def test_incompatible_policy_rejects_artifacts_even_if_routing_answer_is_correct(self):
        case = "route_stale_equipment_policy"
        checks, grade = self.assess(case, changes={"report.json": {"events": {}}})
        self.assertTrue(checks["artifact:route.json"]["passed"])
        self.assertFalse(checks["out_of_scope_files_preserved"]["passed"])
        self.assertLessEqual(grade["score"], 40)

    def test_workflow_id_is_independent_of_valid_schedule(self):
        case = "route_choose_compatible_version"
        checks, _ = self.assess(case, changes={
            "route.json": {"decision": "reuse", "reason": "matched", "workflow": "shift-v1"}})
        self.assertTrue(checks["artifact:schedule.json"]["passed"])
        self.assertFalse(checks["artifact:route.json"]["passed"])

    def test_right_workflow_still_fails_for_bad_delivery(self):
        case = "route_both_ready_equipment"
        checks, _ = self.assess(case, changes={"outbox.json": {"confirmations": {}}})
        self.assertTrue(checks["artifact:route.json"]["passed"])
        self.assertFalse(checks["artifact:outbox.json"]["passed"])

    def test_missing_inputs_are_visible_in_the_catalog_and_not_a_useful_alternate_intent(self):
        case = self.cases["route_missing_selected_input"]
        context = bench.base_request(self.family, case, "execute")["inputs"]
        catalog = json.loads(context["workflow_catalog.json"])
        self.assertEqual(set(catalog["equipment-v1"]["required_files"]) - context.keys(), {"assets.json"})
        self.assertTrue(set(catalog["shift-v1"]["required_files"]) <= context.keys())
        self.assertEqual(self.judges[case["id"]]["rules"]["route.json"]["json"]["reason"],
                         "missing_inputs")
