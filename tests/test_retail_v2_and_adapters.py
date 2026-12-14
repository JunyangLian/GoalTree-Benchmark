"""Tests for retail_after_sales_v2 (50 blind holdout), G1 ReAct+Python, and compiled workflow adapters."""
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "adapters"))

import compiled_workflow_adapter  # noqa: E402
import react_python_baseline  # noqa: E402
import retail_scoring  # noqa: E402


class RetailV2AndAdaptersTests(unittest.TestCase):
    def test_v2_dataset_splits_and_zero_overlap_with_v1(self):
        v1 = json.loads((ROOT / "repeat_data" / "retail_after_sales" / "cases.json").read_text(encoding="utf-8"))
        v2 = json.loads((ROOT / "repeat_data" / "retail_after_sales_v2" / "cases.json").read_text(encoding="utf-8"))
        judges = json.loads((ROOT / "repeat_data" / "retail_after_sales_v2" / "verifier.json").read_text(encoding="utf-8"))

        splits = {}
        for c in v2["cases"]:
            splits[c["split"]] = splits.get(c["split"], 0) + 1
        self.assertEqual(splits, {"teach": 2, "dev": 8, "holdout": 50})

        v1_oids = {
            order["order_id"]
            for c in v1["cases"]
            for order in json.loads(c["files"]["orders.json"])["orders"]
        }
        v2_oids = {
            order["order_id"]
            for c in v2["cases"]
            for order in json.loads(c["files"]["orders.json"])["orders"]
        }
        self.assertEqual(v1_oids & v2_oids, set())

        # Pure negative non-request cases exist and pass only when reviews == {}
        neg_cases = [c for c in v2["cases"] if c["split"] == "holdout" and not judges[c["id"]]["items"]]
        self.assertGreaterEqual(len(neg_cases), 3)
        judge = judges[neg_cases[0]["id"]]
        empty_payload = json.dumps({"reviews": {}})
        checks_ok = retail_scoring.score_retail(
            {}, {retail_scoring.ARTIFACT: empty_payload.encode()},
            {"status": "completed", "writes": {retail_scoring.ARTIFACT: empty_payload}}, judge
        )
        self.assertTrue(all(c["passed"] for c in checks_ok))
        grade_ok = retail_scoring.retail_grade(checks_ok, judge, {"status": "completed", "writes": {retail_scoring.ARTIFACT: empty_payload}}, protocol_ok=True)
        self.assertEqual(grade_ok["score"], 100.0)

        bogus_payload = json.dumps({"reviews": {"M1#FAKE": {"decision": "refund"}}})
        checks_bad = retail_scoring.score_retail(
            {}, {retail_scoring.ARTIFACT: bogus_payload.encode()},
            {"status": "completed", "writes": {retail_scoring.ARTIFACT: bogus_payload}}, judge
        )
        self.assertFalse(all(c["passed"] for c in checks_bad))
        grade_bad = retail_scoring.retail_grade(checks_bad, judge, {"status": "completed", "writes": {retail_scoring.ARTIFACT: bogus_payload}}, protocol_ok=True)
        self.assertEqual(grade_bad["score"], 0.0)

    def test_g1_react_python_executes_real_python_and_tracks_cost(self):
        out = react_python_baseline._run_python_in_temp(
            {"data.json": json.dumps({"price": 1275, "qty": 3})},
            "import json; d = json.load(open('data.json')); print(d['price'] * d['qty'])",
        )
        self.assertIn("exit_code=0", out)
        self.assertIn("3825", out)

        replies = [
            {
                "model": "strong-teacher",
                "usage": {"prompt_tokens": 500, "completion_tokens": 100},
                "choices": [{
                    "message": {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [{
                            "id": "tc1",
                            "type": "function",
                            "function": {"name": "run_python", "arguments": json.dumps({"code": "print(3 * 1275)"})},
                        }],
                    }
                }],
            },
            {
                "model": "strong-teacher",
                "usage": {"prompt_tokens": 700, "completion_tokens": 80},
                "choices": [{
                    "message": {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [{
                            "id": "tc2",
                            "type": "function",
                            "function": {
                                "name": "submit_result",
                                "arguments": json.dumps({
                                    "status": "completed",
                                    "writes": {"out.txt": "3825"},
                                }),
                            },
                        }],
                    }
                }],
            },
        ]

        class _FakeResp:
            def __init__(self, body):
                self._body = json.dumps(body).encode("utf-8")
            def __enter__(self):
                return self
            def __exit__(self, *a):
                pass
            def read(self):
                return self._body

        args = type("Args", (), {
            "base_url": "https://api.example.com/v1",
            "model": "strong-teacher",
            "key_env": "OPENAI_API_KEY",
            "timeout": 30,
            "python_timeout": 5,
            "max_tokens": 1024,
            "max_steps": 4,
            "in_price": 2.0,
            "out_price": 8.0,
        })()
        with patch("urllib.request.urlopen", side_effect=lambda *_a, **_k: _FakeResp(replies.pop(0))):
            res = react_python_baseline.run_react_python(
                {"prompt": "compute", "inputs": {}, "output_paths": ["out.txt"]}, args
            )
        self.assertEqual(res["status"], "completed")
        self.assertEqual(res["writes"], {"out.txt": "3825"})
        self.assertEqual(len(res["model_calls"]), 2)
        self.assertEqual(res["usage"], {"input_tokens": 1200, "output_tokens": 180})
        self.assertAlmostEqual(res["cost_usd"], (1200 * 2.0 + 180 * 8.0) / 1_000_000.0, places=7)

    def test_compiled_adapter_silent_error_injector(self):
        injector = compiled_workflow_adapter.make_silent_error_injector(1.0, 42, "case_1")
        out = injector([{"message_id": "M1", "sku": "22423", "action": "refund", "quantity": 1}], {})
        self.assertEqual(out[0]["action"], "exchange")


if __name__ == "__main__":
    unittest.main()
