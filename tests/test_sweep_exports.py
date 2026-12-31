import json
import tempfile
import unittest
from pathlib import Path

from tools.check_grounded import ROOT, check, check_interruption
from tools.check_grounded import coverage as archive_counts
from tools.export_live import read_episode, summarize
from tools.sweep_status import summarize as coverage


class TestSweepExports(unittest.TestCase):
    def test_repeated_receipts_do_not_inflate_task_counts(self):
        record = json.loads((ROOT / "full27-0.json").read_bytes())
        row = archive_counts([record, dict(record, rua="f" * 40)])[record["benchmark"]]
        self.assertEqual(row["scored"], 2)
        self.assertEqual(row["distinct_tasks"], 1)
        self.assertEqual(row["distinct_tasks_with_success"], 1)

    def test_interrupted_recovery_is_never_a_score_or_an_imputed_measurement(self):
        path = ROOT.parent / "diagnostics/twin45-dump_bin_bigbin-demo_clean.json"
        item = json.loads(path.read_bytes())
        check_interruption(item)
        for edit in ({"successes": 0}, {"official_score": 0}, {"episodes_verified": 1}):
            with self.assertRaisesRegex(ValueError, "mislabelled"):
                check_interruption(dict(item, **edit))
        item["attempts"][0]["gap_mm"] = 0
        with self.assertRaisesRegex(ValueError, "imputed gap"):
            check_interruption(item)
        item["attempts"][0]["gap_mm"] = None
        item["attempts"][0]["osc"][-1] = 1
        with self.assertRaisesRegex(ValueError, "motion limit"):
            check_interruption(item)
        item["attempts"][0]["osc"][-1] = 0
        item["attempts"][1]["tick"] = 6
        with self.assertRaisesRegex(ValueError, "missing recovery control"):
            check_interruption(item)

    def test_native_success_can_interrupt_only_the_last_motion(self):
        record = json.loads((ROOT / "full27-0.json").read_bytes())
        check(record, "full27-0")
        del record["trace"]["steps"][0]["steps"]
        with self.assertRaisesRegex(ValueError, "missing motion receipt"):
            check(record, "full27-0")

    def test_grounded_record_requires_recheck_and_accurate_rejection_count(self):
        record = json.loads((ROOT / "p25-01-0-0.json").read_bytes())
        check(record, "p25-01-0-0")
        record["native"]["official_summary_rechecked"] = False
        with self.assertRaisesRegex(ValueError, "Panda verification"):
            check(record, "p25-01-0-0")
        record["native"]["official_summary_rechecked"] = True
        record["trace"]["tool_rejected"] += 1
        with self.assertRaisesRegex(ValueError, "histogram"):
            check(record, "p25-01-0-0")

    def test_partial_live_read_never_counts_a_missing_result(self):
        a = {"name": "one", "task": "test", "seed": 0, "scene": "lab"}
        b = dict(a, name="two", seed=1)
        plan = {"revision": "a", "jobs": [a, b]}
        row = json.dumps(dict(a, score=50, status="failure")).encode() + b"\n"
        report = coverage(plan, [row, b'{"name":"two"'])
        self.assertTrue(report["unfinished_line"])
        self.assertEqual(report["groups"]["panda/lab"]["pending"], 1)
        self.assertEqual(report["groups"]["panda/lab"]["scored"], 1)
        with self.assertRaises(ValueError):
            coverage(plan, [row, row])

    def test_unscored_is_separate_from_a_valid_failure(self):
        task = {"suite": "libero_spatial", "task_id": 0, "seed": 0, "trial": 0}
        receipt = json.dumps(dict(task, success=None, end="error")).encode() + b"\n"
        report = coverage({"revision": "dev", "jobs": [task]}, [receipt])
        counts = report["groups"]["libero_spatial"]
        self.assertEqual(
            (counts["error"], counts["scored"], counts["pending"]), (1, 0, 0)
        )

    def test_shared_seed_distinguishes_scene_splits(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "rows.jsonl"
            records = [
                json.dumps(
                    {
                        "suite": "test",
                        "task_id": 3,
                        "trial": 0,
                        "seed": 3,
                        "split": split,
                    }
                )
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
                {
                    "event": "tool_selection",
                    "seq": 0,
                    "novel": True,
                    "comparisons": "private",
                },
            ]
            file.write_text("\n".join(map(json.dumps, events)), encoding="utf8")
            report = summarize(file)
            self.assertEqual(report["tool_rejected"], 1)
            self.assertEqual(report["rejection_counts"], {"other": 1})
            self.assertEqual(report["comparisons"], [{"seq": 0, "novel": True}])
            self.assertNotIn("private", json.dumps(report))

    def test_brake_is_measured_telemetry_and_rejections_are_aggregated(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "events.jsonl"
            rejection = {
                "event": "tool_rejected",
                "reason": "this tool requires zero offsets",
            }
            events = [
                {"event": "begin", "horizon": 100, "turns": 7},
                rejection,
                rejection,
                {"event": "dispatch", "seq": 0, "action": {"skill": "grasp"}},
                {
                    "event": "motion",
                    "seq": 1,
                    "receipt": {
                        "stage": "lift",
                        "skill": "grasp",
                        "actual_mm": [1, 2, 70],
                        "lift_brake_at_mm": [50, 31],
                        "lift_brake_steps": 4,
                        "status": "empty_closure",
                    },
                },
            ]
            file.write_text("\n".join(map(json.dumps, events)), encoding="utf8")
            report = summarize(file)
            self.assertEqual(report["rejection_counts"], {"nonzero_offsets": 2})
            self.assertEqual(report["steps"][0]["lift_brake_at_mm"], [50, 31])
            self.assertEqual(report["steps"][0]["lift_brake_steps"], 4)
            self.assertEqual(report["steps"][0]["status"], "empty_closure")

    def test_report_separates_intent_from_actual_in_place_contact(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "events.jsonl"
            events = [
                {"event": "begin", "horizon": 100, "turns": 4},
                {
                    "event": "queries",
                    "phrases": {"subject": "private", "intent": "pull"},
                },
                {"event": "tool_rejected", "reason": "repeated vertical stop"},
                {
                    "event": "dispatch",
                    "seq": 0,
                    "action": {"skill": "grasp", "args": {"lift": 0}},
                },
                {
                    "event": "motion",
                    "seq": 1,
                    "receipt": {
                        "skill": "grasp",
                        "stage": "close",
                        "contact_only": True,
                    },
                },
            ]
            file.write_text("\n".join(map(json.dumps, events)), encoding="utf8")
            report = summarize(file)
            self.assertEqual(report["contact_intent"], "pull")
            self.assertEqual(report["rejection_counts"], {"repeated_descent": 1})
            self.assertIs(report["steps"][0]["lift_requested"], False)
            self.assertIs(report["steps"][0]["contact_only"], True)
            self.assertNotIn("private", json.dumps(report))
            events[1]["phrases"]["intent"] = "private"
            file.write_text("\n".join(map(json.dumps, events)), encoding="utf8")
            self.assertNotIn("contact_intent", summarize(file))
