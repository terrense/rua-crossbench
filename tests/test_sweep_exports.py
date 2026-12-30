import json
import tempfile
import unittest
from pathlib import Path

from tools.export_live import read_episode, summarize


class TestSweepExports(unittest.TestCase):
    def test_shared_seed_distinguishes_scene_splits(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "rows.jsonl"
            records = [
                json.dumps({"suite": "test", "task_id": 3, "trial": 0, "seed": 3, "split": split})
                for split in ("target", "pretrain")
            ]
            file.write_text("\n".join(records), encoding="utf8")
            self.assertEqual(read_episode(file, 1)[0]["split"], "pretrain")
            file.write_text("\n".join(records * 2), encoding="utf8")
            with self.assertRaises(ValueError):
                read_episode(file, 0)

    def test_physical_choices_omit_raw_model_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "events.jsonl"
            events = [
                {"event": "begin", "horizon": 100, "turns": 7},
                {"event": "tool_rejected", "seq": 0, "reason": "private"},
                {"event": "tool_selection", "seq": 0, "novel": True, "comparisons": "private"},
            ]
            file.write_text("\n".join(map(json.dumps, events)), encoding="utf8")
            report = summarize(file)
            self.assertEqual(report["tool_rejected"], 1)
            self.assertEqual(report["comparisons"], [{"seq": 0, "novel": True}])
            self.assertNotIn("private", json.dumps(report))
