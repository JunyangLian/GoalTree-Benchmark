"""Unit tests for Arm C (Supervisor-Worker multi-agent) and Arm E (Teacher Skill + Student)."""
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "adapters"))

import skill_agent_baseline  # noqa: E402
import supervisor_worker_baseline  # noqa: E402


class _FakeResp:
    def __init__(self, body):
        self._body = json.dumps(body).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass

    def read(self):
        return self._body


class MultiAgentAndSkillBaselinesTests(unittest.TestCase):
    def test_supervisor_worker_delegates_reviews_and_tracks_roles(self):
        # 1) Supervisor calls delegate_to_worker
        # 2) Worker runs python
        # 3) Worker calls submit_result (draft)
        # 4) Supervisor verifies and calls submit_result (final)
        replies = [
            {
                "model": "strong-sup",
                "usage": {"prompt_tokens": 400, "completion_tokens": 50},
                "choices": [{
                    "message": {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [{
                            "id": "s1",
                            "type": "function",
                            "function": {
                                "name": "delegate_to_worker",
                                "arguments": json.dumps({"instruction": "Compute 2+3 via Python and draft out.txt."}),
                            },
                        }],
                    }
                }],
            },
            {
                "model": "small-wrk",
                "usage": {"prompt_tokens": 300, "completion_tokens": 40},
                "choices": [{
                    "message": {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [{
                            "id": "w1",
                            "type": "function",
                            "function": {"name": "run_python", "arguments": json.dumps({"code": "print(2+3)"})},
                        }],
                    }
                }],
            },
            {
                "model": "small-wrk",
                "usage": {"prompt_tokens": 350, "completion_tokens": 30},
                "choices": [{
                    "message": {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [{
                            "id": "w2",
                            "type": "function",
                            "function": {
                                "name": "submit_result",
                                "arguments": json.dumps({"status": "completed", "writes": {"out.txt": "5"}}),
                            },
                        }],
                    }
                }],
            },
            {
                "model": "strong-sup",
                "usage": {"prompt_tokens": 600, "completion_tokens": 40},
                "choices": [{
                    "message": {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [{
                            "id": "s2",
                            "type": "function",
                            "function": {
                                "name": "submit_result",
                                "arguments": json.dumps({"status": "completed", "writes": {"out.txt": "5"}}),
                            },
                        }],
                    }
                }],
            },
        ]

        args = type("Args", (), {
            "supervisor_base_url": "https://sup.example.com/v1",
            "supervisor_model": "strong-sup",
            "supervisor_key_env": "TEST_KEY",
            "supervisor_max_tokens": 1024,
            "supervisor_disable_thinking": True,
            "supervisor_max_steps": 6,
            "worker_base_url": "https://wrk.example.com/v1",
            "worker_model": "small-wrk",
            "worker_key_env": "TEST_KEY",
            "worker_max_tokens": 1024,
            "worker_disable_thinking": False,
            "worker_max_steps": 4,
            "max_worker_delegations": 2,
            "timeout": 30,
            "python_timeout": 5,
        })()

        idx = {"n": 0}

        def fake_urlopen(_req, timeout=30):
            res = _FakeResp(replies[idx["n"]])
            idx["n"] += 1
            return res

        with patch("urllib.request.urlopen", side_effect=fake_urlopen):
            res = supervisor_worker_baseline.run_supervisor_worker({
                "prompt": "Compute 2+3",
                "inputs": {"a.txt": "2,3"},
                "output_paths": ["out.txt"],
            }, args)

        self.assertEqual(res["status"], "completed")
        self.assertEqual(res["writes"]["out.txt"], "5")
        mt = res["multiagent_telemetry"]
        self.assertEqual(mt["delegations"], 1)
        self.assertEqual(mt["worker_submitted_drafts"], 1)
        self.assertEqual(mt["supervisor_calls"], 2)
        self.assertEqual(mt["worker_calls"], 2)
        self.assertEqual(mt["supervisor_tokens"], 1090)
        self.assertEqual(mt["worker_tokens"], 720)
        self.assertEqual(res["usage"], {"input_tokens": 1650, "output_tokens": 160})

    def test_skill_agent_injects_skill_markdown_into_system_prompt(self):
        captured_payloads = []
        reply = {
            "model": "small-student",
            "usage": {"prompt_tokens": 250, "completion_tokens": 35},
            "choices": [{
                "message": {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [{
                        "id": "c1",
                        "type": "function",
                        "function": {
                            "name": "submit_result",
                            "arguments": json.dumps({"status": "completed", "writes": {"out.txt": "ok"}}),
                        },
                    }],
                }
            }],
        }

        def fake_urlopen(req, timeout=30):
            captured_payloads.append(json.loads(req.data.decode("utf-8")))
            return _FakeResp(reply)

        args = type("Args", (), {
            "base_url": "https://stu.example.com/v1",
            "model": "small-student",
            "key_env": "TEST_KEY",
            "timeout": 30,
            "python_timeout": 5,
            "max_tokens": 1024,
            "max_steps": 4,
            "in_price": None,
            "out_price": None,
            "disable_thinking": False,
        })()

        with patch("urllib.request.urlopen", side_effect=fake_urlopen):
            res = skill_agent_baseline.run_skill_agent(
                {"prompt": "Do task", "inputs": {"x.txt": "hello"}, "output_paths": ["out.txt"]},
                args,
                "# SOP\nStep 1: verify schema.",
            )

        self.assertEqual(res["status"], "completed")
        sys_msg = captured_payloads[0]["messages"][0]["content"]
        self.assertIn("Reusable Domain Skill", sys_msg)
        self.assertIn("Step 1: verify schema.", sys_msg)


if __name__ == "__main__":
    unittest.main()
