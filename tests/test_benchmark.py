import json
import sys
import tempfile
import unittest
from pathlib import Path

import benchmark


class BenchmarkTests(unittest.TestCase):
    def test_all_references_and_negative_controls(self):
        catalog = list(benchmark.tasks())
        self.assertEqual(len(catalog), 8)
        self.assertEqual(sum(len(task["phases"]) for task in catalog), 14)
        for task in catalog:
            with self.subTest(task=task["id"]):
                self.assertTrue(benchmark.run_task(task, mode="qualify")["passed"])
                self.assertTrue(benchmark.run_task(task, mode="reference")["passed"])
                self.assertFalse(benchmark.run_task(task, mode="noop")["passed"])

    def test_adapter_receives_only_the_current_phase_and_retains_state(self):
        task = next(task for task in benchmark.tasks() if task["id"] == "meeting_notes_drift")
        with tempfile.TemporaryDirectory() as directory:
            fixture = Path(directory) / "fixture.py"
            fixture.write_text(
                "import json, sys\n"
                "from pathlib import Path\n"
                "req = json.load(sys.stdin)\n"
                "assert set(req) == {'version','phase','task_id','prompt','workspace','state_dir'}\n"
                "assert Path(req['workspace']) == Path.cwd()\n"
                "marker = Path(req['state_dir']) / 'marker'\n"
                "path = Path('notes.md')\n"
                "notes = path.read_text()\n"
                "if req['phase'] == 1:\n"
                "    assert not marker.exists()\n"
                "    marker.touch()\n"
                "    path.write_text(notes.replace('Draft', 'Reviewed'))\n"
                "else:\n"
                "    assert marker.exists() and 'Owner: Mina' in notes\n"
                "    path.write_text(notes + 'Next: Publish\\n')\n"
                "print(json.dumps({'status':'completed','usage':{'input_tokens':8,'output_tokens':2}}))\n",
                encoding="utf-8")
            result = benchmark.run_task(task, mode="adapter", command=[sys.executable, str(fixture)])
        self.assertTrue(result["passed"])
        self.assertEqual(result["phases"][1]["usage"], {"input_tokens": 8, "output_tokens": 2})

    def test_wrong_files_and_json_types_are_rejected(self):
        checks = benchmark.verify({"source.txt": b"original"},
                                  {"source.txt": b"changed", "counts.json": b'{"n":true}'},
                                  {"counts.json": {"json": {"n": 1}}})
        self.assertEqual([row["passed"] for row in checks], [False, False])

    def test_false_success_and_timeout_are_distinct(self):
        task = next(iter(benchmark.tasks()))
        completed = [sys.executable, "-c", "print('{\"status\":\"completed\"}')"]
        row = benchmark.run_task(task, mode="adapter", command=completed)
        self.assertEqual([phase["outcome"] for phase in row["phases"]],
                         ["verification_failed", "not_started"])
        sleeping = [sys.executable, "-c", "import time; time.sleep(3)"]
        row = benchmark.run_task(task, mode="adapter", command=sleeping, timeout=1)
        self.assertEqual(row["phases"][0]["outcome"], "timeout")


if __name__ == "__main__":
    unittest.main()
