"""Exercise the real GoalTree adapter against a local scripted HTTP endpoint."""
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


@unittest.skipUnless(os.environ.get("GOALTREE_TEST_CHECKOUT"), "GoalTree checkout not configured")
class GoalTreeAdapterTest(unittest.TestCase):
    def test_real_adapter_continues_a_two_phase_session(self):
        calls = []
        writes = [
            "Release: Atlas\nStatus: Draft\n",
            "Release: Atlas\nStatus: Approved\nOwner: QA\n",
        ]

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_POST(self):
                request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                index = len(calls)
                calls.append(request)
                content = "<final>Done.</final>"
                if index in (0, 2):
                    content = "<tool>" + json.dumps({
                        "name": "write_file",
                        "args": {"path": "release.md", "content": writes[index // 2]},
                    }) + "</tool>"
                data = json.dumps({"id": f"fake-{index}", "model": "bench-fixture",
                                   "choices": [{"message": {"role": "assistant", "content": content},
                                                "finish_reason": "stop"}],
                                   "usage": {"prompt_tokens": 6, "completion_tokens": 2}}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        root = Path(__file__).resolve().parents[1]
        source = Path(os.environ["GOALTREE_TEST_CHECKOUT"]).resolve()
        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server, tempfile.TemporaryDirectory() as temp:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            out = Path(temp) / "batch"
            try:
                process = subprocess.run([
                    sys.executable, str(root / "benchmark.py"), "run", "--only", "release_revision",
                    "--out", str(out), "--label", "local-fixture", "--adapter", sys.executable,
                    str(root / "adapters" / "goaltree.py"), "--goaltree", str(source), "--provider",
                    "openai", "--model", "bench-fixture", "--api-format", "chat_completions",
                    "--base-url", f"http://127.0.0.1:{server.server_port}/v1",
                ], cwd=root, capture_output=True, text=True, timeout=35,
                    env={**os.environ, "PICO_OPENAI_API_KEY": "local-fixture", "NO_PROXY": "127.0.0.1"})
            finally:
                server.shutdown()
                thread.join(timeout=5)
            row = json.loads((out / "runs.jsonl").read_text(encoding="utf-8"))
        self.assertEqual(process.returncode, 0, (process.stdout, process.stderr, row))
        self.assertEqual(len(calls), 4)
        self.assertEqual([p["usage"] for p in row["phases"]],
                         [{"input_tokens": 12, "output_tokens": 4}] * 2)


    def test_file_contract_baselines_and_verified_capture_use_the_real_adapter(self):
        from repeat_benchmark import load_families

        family, cases, judges = load_families()["shift_scheduling"]
        demo = family["demonstration"]
        example = "shift_equal_optima"
        requests = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_POST(self):
                request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                prompt = request["messages"][-1]["content"]
                requests.append((request["model"], prompt))
                if "DEMONSTRATION INPUTS" in prompt:
                    content = {"name": "schedule-reuse", "family": "shift_scheduling",
                               "steps": ["Compare feasible rosters"],
                               "parameters": ["Current roster"], "outputs": ["schedule.json"],
                               "checks": ["Check eligibility"], "escalations": ["No feasible roster"]}
                else:
                    matched = demo if "RELIEF" in prompt else example
                    content = {"status": "completed", "writes": {
                        "schedule.json": judges[matched]["rules"]["schedule.json"]["json"]}}
                data = json.dumps({
                    "id": "fixture", "model": request["model"],
                    "choices": [{"message": {"role": "assistant", "content": json.dumps(content)},
                                 "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 21, "completion_tokens": 8},
                }).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        root = Path(__file__).resolve().parents[1]
        checkout = Path(os.environ["GOALTREE_TEST_CHECKOUT"]).resolve()
        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server, tempfile.TemporaryDirectory() as temp:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{server.server_port}/v1"
            common = [sys.executable, str(root / "repeat_benchmark.py"), "run",
                      "--family", family["family"], "--label", "fixture"]
            adapter = ["--adapter", sys.executable, str(checkout / "scripts/goaltree_repeat_adapter.py"),
                       "--teacher-model", "local-teacher", "--teacher-base-url", base,
                       "--teacher-response-model", "local-teacher",
                       "--worker-model", "local-worker", "--worker-base-url", base,
                       "--worker-response-model", "local-worker", "--timeout", "5"]
            env = {**os.environ, "GOALTREE_TEACHER_KEY": "fixture", "GOALTREE_WORKER_KEY": "fixture",
                   "NO_PROXY": "127.0.0.1"}
            results = {}
            try:
                for label, options, role in (
                    ("teacher-direct", ["--only", example], "teacher"),
                    ("worker-direct", ["--only", example], "worker"),
                    ("capture", ["--mode", "reuse", "--capture-only"], "worker"),
                    ("reuse", ["--mode", "reuse", "--frozen-from", str(Path(temp) / "capture"),
                               "--only", example], "worker"),
                ):
                    out = Path(temp) / label
                    args = [*common, "--out", str(out), *options, *adapter,
                            "--direct-role", role, "--state-dir", str(Path(temp) / "state")]
                    run = subprocess.run(args, cwd=root, capture_output=True, text=True,
                                         timeout=30, env=env)
                    self.assertEqual(run.returncode, 0, (label, run.stdout, run.stderr))
                    results[label] = [json.loads(line) for line in
                                      (out / "runs.jsonl").read_text(encoding="utf-8").splitlines()]
            finally:
                server.shutdown()
                thread.join(timeout=5)
        self.assertEqual([role for role, _ in requests],
                         ["local-teacher", "local-worker", "local-teacher", "local-teacher",
                          "local-worker"])
        self.assertEqual(requests[0][1], requests[1][1])
        self.assertTrue(all(example not in prompt and "verifier" not in prompt for _, prompt in requests))
        self.assertEqual(results["capture"][-1]["workflow_sha256"],
                         results["reuse"][0]["workflow_sha256"])


if __name__ == "__main__":
    unittest.main()
