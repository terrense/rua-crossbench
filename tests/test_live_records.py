"""Negative checks on copies of the public summaries. Never mutate archived data."""

import hashlib
import json
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from tools.check_live import (
    QWEN3,
    ROOT,
    validate,
    validate_contacts,
    validate_exclusions,
    validate_goal_audit,
)
from tools.export_live import export, gym_activity, verify_gym_controls
from tools.inspect_exclusions import pending
from tools.panda_coverage import coverage


def episode(name):
    return json.loads((ROOT / "episodes" / f"{name}.json").read_text(encoding="utf8"))


class BatchExportTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.args = SimpleNamespace(
            root=root,
            name="batch",
            benchmark="LIBERO",
            out=root / "one.json",
            rua="a" * 40,
            driver="b" * 40,
            model=QWEN3,
        )
        self.path = root / "batch" / "episodes.jsonl"
        self.path.parent.mkdir()
        self.first = (
            b'{"suite":"spatial","task_id":0,"trial":0,"seed":0,'
            b'"end":"error","success":null,"error":"RuntimeError"}\n'
        )
        self.second = (
            b'{"suite":"spatial","task_id":1,"trial":0,"seed":0,'
            b'"session":"second","steps":1,"end":"success","success":true} \r\n'
        )
        self.path.write_bytes(self.first + self.second)

    def test_selected_record_hashes_exact_bytes_and_uses_its_session(self):
        self.args.row = 1
        folder = self.path.parent / "second"
        folder.mkdir()
        (folder / "controls.jsonl").write_bytes(b'{"step":1,"done":true}\n')
        evidence = {
            "track_handoff_tick": 30,
            "track_handoff_age": 1,
            "track_handoff_mm": [2, 10],
            "track_ambiguous": False,
            "label_read_tick": 48,
            "label_conflict": True,
        }
        events = [
            {"event": "begin", "horizon": 600, "turns": 6},
            {"event": "dispatch", "seq": 0, "action": {"skill": "grasp"}},
            {
                "event": "motion",
                "seq": 1,
                "receipt": {
                    "skill": "grasp",
                    "stage": "descend",
                    **evidence,
                },
            },
        ]
        (folder / "events.jsonl").write_text(
            "\n".join(map(json.dumps, events)), encoding="utf8"
        )
        result = export(self.args)
        self.assertEqual(result["id"], "one")
        self.assertEqual(result["trial"]["task_id"], 1)
        self.assertEqual(result["batch_row"], 1)
        self.assertEqual(
            result["source_sha256"], hashlib.sha256(self.second).hexdigest()
        )
        self.assertEqual(
            result["batch_sha256"], hashlib.sha256(self.first + self.second).hexdigest()
        )
        for key, value in evidence.items():
            self.assertEqual(result["trace"]["steps"][0][key], value)

    def test_legacy_export_requires_one_row_and_no_batch_metadata(self):
        with self.assertRaisesRegex(ValueError, "one episode"):
            export(self.args)
        self.path.write_bytes(self.first)
        result = export(self.args)
        self.assertEqual(result["id"], "batch")
        self.assertNotIn("batch_row", result)
        self.assertNotIn("batch_sha256", result)
        self.assertEqual(
            result["source_sha256"], hashlib.sha256(self.first).hexdigest()
        )

    def test_batch_checks_unselected_rows_and_disallows_negative_indices(self):
        for index in (-1, 2, True):
            self.args.row = index
            with self.assertRaisesRegex(ValueError, "out of range"):
                export(self.args)
        self.args.row = 0
        self.assertIsNone(export(self.args)["native"]["success"])
        self.path.write_bytes(self.first + 2 * self.second)
        with self.assertRaisesRegex(ValueError, "duplicate episode"):
            export(self.args)
        self.args.benchmark = "RUABench"
        with self.assertRaisesRegex(ValueError, "RUABench"):
            export(self.args)


class PublicRecordTests(unittest.TestCase):
    def test_conflict_probe_uses_only_already_captured_frames(self):
        motions = [
            {"steps": 17},
            {"steps": 2, "label_conflict": True},
            {"steps": 1, "label_conflict": True},
            {"steps": 8, "label_conflict": True},
        ]
        self.assertEqual(list(pending(motions)), [(19, 10), (20, 20), (28, 20)])

    def test_exclusion_requires_recent_conflict_and_current_depth(self):
        view = {"label_excluded": True, "depth_available": True, "depth_contacts": 1}
        rows = [dict(view, seq=i) for i in range(3)]
        rows[0]["label_excluded"] = False
        steps = [{"label_conflict": True, "steps": 12}, {"steps": 36}]
        trace = {"views": rows, "steps": steps}
        validate_exclusions(trace)
        steps[1]["steps"] = 37
        with self.assertRaisesRegex(ValueError, "unverified exclusion"):
            validate_exclusions(trace)
        steps[1]["steps"] = 5
        rows[2]["depth_contacts"] = 0
        with self.assertRaisesRegex(ValueError, "unverified exclusion"):
            validate_exclusions(trace)
        rows[2]["depth_contacts"] = 1
        steps[0].pop("label_conflict")
        with self.assertRaisesRegex(ValueError, "unverified exclusion"):
            validate_exclusions(trace)

    def test_goal_analysis_cannot_add_an_unobserved_grasp(self):
        motions = [{"skill": "grasp"}, {"skill": "move"}]
        report = {"status": "resolved", "grasps": [{"seq": 1, "verified": False}]}
        validate_goal_audit(motions, report)
        report["grasps"][0]["target_contact_at_close"] = True
        with self.assertRaisesRegex(ValueError, "unverified grasp"):
            validate_goal_audit(motions, report)
        with self.assertRaisesRegex(ValueError, "goal coverage"):
            validate_goal_audit([], report)
        with self.assertRaisesRegex(ValueError, "goal abstention"):
            validate_goal_audit(motions, {**report, "status": "abstained"})

    def test_gym_activity_distinguishes_gripper_from_arm(self):
        action = {
            "action.end_effector_position": [0] * 3,
            "action.end_effector_rotation": [0] * 3,
            "action.base_motion": [0] * 4,
            "action.control_mode": [0],
            "action.gripper_close": [0],
        }
        moving = {
            **action,
            "action.end_effector_rotation": [0, 0.1, 0],
            "action.gripper_close": [1],
        }
        ticks = [{"action": a} for a in (action, action, moving)]
        self.assertEqual(
            gym_activity(ticks),
            {"arm_commands": 1, "base_commands": 0, "jaw_switches": 1},
        )
        moving["action.end_effector_rotation"][0] = float("nan")
        with self.assertRaisesRegex(ValueError, "Gym action"):
            gym_activity(ticks)

    def test_gym_done_flags_do_not_invent_success(self):
        tick = {"step": 1, "success": False, "terminated": False, "truncated": True}
        row = {"steps": 1, "horizon": 2, "success": False, "end": "truncated"}
        verify_gym_controls(row, [tick])
        with self.assertRaisesRegex(ValueError, "Gym termination"):
            verify_gym_controls(dict(row, success=True, end="success"), [tick])
        with self.assertRaisesRegex(ValueError, "after Gym termination"):
            verify_gym_controls(dict(row, steps=2), [tick, dict(tick, step=2)])
        verify_gym_controls(
            dict(row, success=True, end="success"), [dict(tick, success=True)]
        )
        with self.assertRaisesRegex(ValueError, "Gym control"):
            verify_gym_controls(row, [dict(tick, success=0)])

    def test_contact_report_requires_matching_controls_lifts_and_samples(self):
        folder = ROOT.parent / "qwen3"
        row = json.loads((folder / "episodes/lib09.json").read_text(encoding="utf8"))
        report = json.loads((folder / "lib09-contacts.json").read_text(encoding="utf8"))
        validate_contacts(row, report)
        for key, value in [
            ("controls_sha256", "0" * 64),
            ("lifts", report["lifts"][:1]),
            ("checked_motion_endpoints", 0),
        ]:
            with self.assertRaisesRegex(ValueError, "contact"):
                validate_contacts(row, {**report, key: value})
        report["lifts"][0]["bilateral_samples_in_lift"] = 999
        with self.assertRaisesRegex(ValueError, "contact measurements"):
            validate_contacts(row, report)

    def test_relabeling_a_previous_model_is_rejected(self):
        row = episode("rua02")
        row["model"] = QWEN3
        with self.assertRaisesRegex(ValueError, "weights"):
            validate(row)
        row["weights_sha256"] = "a" * 64
        with self.assertRaisesRegex(ValueError, "wrong model"):
            validate(row)

    def test_duplicate_seeds_do_not_expand_task_mode_coverage_or_merge_policies(self):
        row = episode("rua02")
        tasks = {row["trial"]["task"]: 1}
        changed = deepcopy(row)
        changed["trial"]["seed"] = 7
        result = list(
            coverage(tasks, [row, changed, episode("rua01"), episode("lib02")])
        )
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["unique_cells"], 1)
        self.assertEqual(result[0]["possible_cells"], 4)
        changed["trial"]["checkpoint"] = "changed"
        self.assertEqual(len(list(coverage(tasks, [row, changed]))), 2)

    def test_infrastructure_failure_cannot_be_scored(self):
        invalid = episode("rua01")
        self.assertEqual(validate(invalid), ("invalid", ""))
        invalid["native"]["score"] = 0
        with self.assertRaisesRegex(ValueError, "infra score"):
            validate(invalid)

    def test_success_cannot_replace_stopped_episode(self):
        row = episode("lib02")
        row["native"]["success"] = True
        with self.assertRaisesRegex(ValueError, "success mismatch"):
            validate(row)

    def test_dropped_stage_or_jaw_samples(self):
        for field, reason in [
            ("stage_steps", "motion breakdown"),
            ("jaw", "jaw samples"),
        ]:
            row = episode("lib03")
            step = row["trace"]["steps"][0]
            if field == "stage_steps":
                step[field]["transit"] -= 1
            else:
                step[field]["samples_mm"].pop()
            with self.assertRaisesRegex(ValueError, reason):
                validate(row)

    def test_motion_cannot_start_tracking_after_the_last_control(self):
        record = episode("lib03")
        step = record["trace"]["steps"][0]
        step.update(track_start_tick=step["steps"] + 1, track_samples=5)
        with self.assertRaisesRegex(ValueError, "tracking evidence"):
            validate(record)

    def test_handoff_needs_recent_measurement_at_end_of_hover(self):
        root = ROOT.parent / "qwen3" / "episodes"
        row = json.loads((root / "rua16.json").read_text(encoding="utf8"))
        motion = row["trace"]["steps"][-1]
        motion.update(
            track_handoff_age=1,
            track_handoff_mm=40,
            track_handoff_tick=motion["stage_steps"]["transit"],
        )
        validate(row)
        for key, bad in [
            ("track_handoff_age", 3),
            ("track_handoff_mm", 100),
            ("track_handoff_tick", motion["steps"]),
        ]:
            copy = deepcopy(row)
            copy["trace"]["steps"][-1][key] = bad
            with self.assertRaisesRegex(ValueError, "handoff"):
                validate(copy)
        with self.assertRaisesRegex(ValueError, "batch reference"):
            validate(dict(row, batch_row=0))

    def test_tracking_stop_needs_a_measured_trigger(self):
        folder = ROOT.parent / "qwen3"
        record = json.loads((folder / "episodes/rua15.json").read_text(encoding="utf8"))
        step = next(s for s in record["trace"]["steps"] if "track_start_tick" in s)
        step.pop("finger_obstacle", None)
        step.update(
            track_expired=True,
            track_age_ticks=3,
            rejected_shift_um=96200,
            track_stale=False,
            track_shift_exceeded=True,
        )
        validate(record)
        step["track_stale"] = True
        with self.assertRaisesRegex(ValueError, "tracking stop"):
            validate(record)

    def test_token_summary_must_match_observed_usage(self):
        row = episode("rua02")
        row["trace"]["calls"][0]["input_tokens"] += 1
        with self.assertRaisesRegex(ValueError, "input_tokens"):
            validate(row)

    def test_incomplete_trial_cannot_claim_success(self):
        row = episode("rua02")
        row["native"]["official_summary_rechecked"] = False
        with self.assertRaisesRegex(ValueError, "validation missing"):
            validate(row)
