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


if __name__ == "__main__":
    unittest.main()
