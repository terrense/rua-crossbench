import json
import unittest
import uuid
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from bench.live.libero_sweep import report, schedule, validate


class TestLiberoSweep(unittest.TestCase):
    def test_trial_first_without_aliasing_or_reusing_states(self):
        jobs = schedule({"a": [2, 1], "b": [3]}, 0, 600)
        self.assertEqual(
            [(j["suite"], j["task_id"], j["trial"]) for j in jobs],
            [
                ("a", 0, 0),
                ("b", 0, 0),
                ("a", 1, 0),
                ("a", 0, 1),
                ("b", 0, 1),
                ("b", 0, 2),
            ],
        )
        self.assertEqual(report({"jobs": jobs}, {})["by_suite"]["a"]["pending"], 3)

    @patch.dict("os.environ", RUA_MODEL_NAME="test", RUA_MAX_TURNS="6")
    def test_no_credit_without_matching_native_completion_and_trace(self):
        job = schedule({"a": [1]}, 0, 600)[0]
        row = dict(job, session=uuid.uuid4().hex, steps=1, success=True, end="success")
        with TemporaryDirectory() as tmp:
            folder = Path(tmp) / row["session"]
            folder.mkdir()
            events = [
                {"event": "begin", "horizon": 600, "turns": 6},
                {"event": "inference", "model": "test", "request_id": "abc"},
                {"event": "end", "failed": False},
            ]
            (folder / "events.jsonl").write_text("\n".join(map(json.dumps, events)))
            for done in (True, False):
                (folder / "controls.jsonl").write_text(
                    json.dumps({"step": 1, "osc": [0] * 7, "done": done})
                )
                if done:
                    self.assertEqual(validate(job, row, Path(tmp)), 1)
                else:
                    with self.assertRaises(ValueError):
                        validate(job, row, Path(tmp))
            with self.assertRaises(ValueError):
                validate(job, dict(row, trial=3), Path(tmp))
