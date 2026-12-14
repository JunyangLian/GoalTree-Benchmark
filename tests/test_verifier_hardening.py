"""Regression tests for P0 Benchmark verifier, asset-hash, and telemetry hardening."""
import json
import unittest

import compare_repeat
import material_scoring
import repeat_benchmark
import retail_scoring


class VerifierHardeningTests(unittest.TestCase):
    def _sample_retail_expected(self):
        return {
            "items": {
                "M1#84968A": {
                    "order_id": "573325",
                    "line_no": 1,
                    "sku": "84968A",
                    "decision": "refund",
                    "quantity": 1,
                    "refund_pence": 1275,
                    "policy_version": "v1",
                    "reason": "within_policy",
                    "evidence": ["messages.json:M1", "orders.json:573325:1", "policy.json:v1"],
                }
            }
        }

    def test_retail_scoring_rejects_extra_bogus_review_keys(self):
        expected = self._sample_retail_expected()
        reviews = dict(expected["items"])
        reviews["M99#FAKE"] = {
            "order_id": "999999",
            "line_no": 1,
            "sku": "FAKE",
            "decision": "refund",
            "quantity": 99,
            "refund_pence": 999999,
            "policy_version": "v1",
            "reason": "within_policy",
            "evidence": ["messages.json:M99"],
        }
        payload = json.dumps({"reviews": reviews})
        after = {retail_scoring.ARTIFACT: payload.encode("utf-8")}
        decision = {"status": "completed", "writes": {retail_scoring.ARTIFACT: payload}}
        checks = retail_scoring.score_retail({}, after, decision, expected)
        artifact_check = next(c for c in checks if c["name"] == f"artifact:{retail_scoring.ARTIFACT}")
        self.assertFalse(artifact_check["passed"])
        self.assertEqual(artifact_check["extra_keys"], ["M99#FAKE"])
        grade = retail_scoring.retail_grade(checks, expected, decision, protocol_ok=True)
        self.assertLessEqual(grade["score"], 40)
        self.assertTrue(any(cap["reason"] == "unexpected_review_keys" for cap in grade["caps"]))

    def test_retail_scoring_rejects_duplicate_json_keys(self):
        expected = self._sample_retail_expected()
        item_json = json.dumps(expected["items"]["M1#84968A"])
        dup_payload = '{"reviews": {"M1#84968A": ' + item_json + ', "M1#84968A": ' + item_json + '}}'
        after = {retail_scoring.ARTIFACT: dup_payload.encode("utf-8")}
        decision = {"status": "completed", "writes": {retail_scoring.ARTIFACT: dup_payload}}
        checks = retail_scoring.score_retail({}, after, decision, expected)
        artifact_check = next(c for c in checks if c["name"] == f"artifact:{retail_scoring.ARTIFACT}")
        self.assertFalse(artifact_check["passed"])
        grade = retail_scoring.retail_grade(checks, expected, decision, protocol_ok=True)
        self.assertEqual(grade["score"], 0)

    def test_assets_for_includes_retail_scoring(self):
        assets = repeat_benchmark.assets_for([({"family": "retail_after_sales"}, [], {})])
        self.assertIn("retail_scoring.py", assets)

    def test_telemetry_unpacks_nested_model_calls(self):
        rows = [{
            "duration_ms": 500,
            "calls": [{
                "stage": "execute",
                "duration_ms": 400,
                "model": "engine:retail",
                "usage": None,
                "cost_usd": None,
                "model_calls": [
                    {"model": "qwen-4b", "duration_ms": 150,
                     "usage": {"input_tokens": 100, "output_tokens": 20}, "cost_usd": 0.001},
                    {"model": "deepseek-v3", "duration_ms": 200,
                     "usage": {"input_tokens": 120, "output_tokens": 30}, "cost_usd": 0.005},
                ],
            }],
        }]
        stats = repeat_benchmark.telemetry(rows)
        self.assertEqual(stats["calls"], 2)
        self.assertEqual(stats["models"], ["deepseek-v3", "qwen-4b"])
        self.assertEqual(stats["input_tokens_known"], 220)
        self.assertEqual(stats["output_tokens_known"], 50)
        self.assertAlmostEqual(stats["known_cost_usd"], 0.006)

    def test_checkpoint_inputs_non_empty_for_newer_families(self):
        files = ["orders.json", "messages.json", "policy.json"]
        self.assertEqual(repeat_benchmark.checkpoint_inputs("retail_after_sales", files), sorted(files))

    def test_material_scoring_blocks_unreferenced_archive_and_tiny_quote(self):
        self.assertFalse(material_scoring._quote_in("This is a full policy document about receipts.", "."))
        self.assertFalse(material_scoring._quote_in("这是一份完整的报销单据材料说明。", "的"))
        self.assertTrue(material_scoring._quote_in("这是一份完整的报销单据材料说明。", "报销单据材料"))

        source_bytes = b"Invoice receipt total 420 CNY"
        import hashlib
        manifest = {
            "entries": [{
                "source": "materials/a.txt",
                "status": "archived",
                "category": "receipts",
                "archive_path": "archive/receipts/a.txt",
                "sha256": hashlib.sha256(source_bytes).hexdigest(),
                "evidence": "Invoice receipt total",
            }],
            "summary": {"archived": 1, "held": 0, "duplicates": 0},
        }
        before = {"materials/a.txt": source_bytes}
        after = {
            "materials/a.txt": source_bytes,
            "manifest.json": json.dumps(manifest).encode("utf-8"),
            "archive/receipts/a.txt": source_bytes,
            "archive/unreferenced_junk.txt": b"rogue payload",
        }
        expected = {
            "status": "completed",
            "materials": {
                "materials/a.txt": {
                    "outcome": "archived",
                    "category": "receipts",
                    "archive_path": "archive/receipts/a.txt",
                }
            },
        }
        checks = material_scoring.score_material(before, after, {"status": "completed"}, expected)
        scope_check = next(c for c in checks if c["name"] == "out_of_scope_files_preserved")
        self.assertFalse(scope_check["passed"])
        self.assertIn("archive/unreferenced_junk.txt", scope_check["changed"])

    def test_compare_repeat_wilson_ci_and_mcnemar_exact_p(self):
        ci_12 = compare_repeat.wilson_ci(12, 12)
        self.assertIsNotNone(ci_12)
        self.assertAlmostEqual(ci_12[0], 0.7575, places=3)
        self.assertEqual(ci_12[1], 1.0)
        self.assertEqual(compare_repeat.mcnemar_exact_p(0, 0), 1.0)
        self.assertLess(compare_repeat.mcnemar_exact_p(0, 10), 0.005)


if __name__ == "__main__":
    unittest.main()
