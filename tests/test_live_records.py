"""Negative checks on copies of the public summaries. Never mutate archived data."""

import json
import unittest
from copy import deepcopy

from tools.check_live import QWEN3, ROOT, validate, validate_contacts
from tools.panda_coverage import coverage


def episode(name):
    return json.loads((ROOT / "episodes" / f"{name}.json").read_text(encoding="utf8"))


class PublicRecordTests(unittest.TestCase):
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
