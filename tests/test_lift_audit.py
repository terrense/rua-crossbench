"""Offline centre displacement is an upper bound over logged entities only."""

import unittest

from tools.inspect_lifts import summarize


class LiftAuditTests(unittest.TestCase):
    def setUp(self):
        self.motion = {
            "skill": "grasp",
            "steps": 3,
            "stage_steps": {"close": 1, "lift": 2},
            "stage": "lift",
            "actual_mm": [0, 0, 87],
            "opening_mm": 2,
            "lift_z_gap_mm": [[30, 27], [61, 18], [87, 2]],
        }
        self.rows = []
        for i, z in enumerate([0, 0.06, 0.063, 0.06]):
            self.rows.extend(
                [
                    {"sim_time_s": i / 20, "type": "interactive_action_submitted"},
                    {
                        "sim_time_s": i / 20,
                        "type": "state",
                        "entity_positions": {"a": [1, 2, z], "b": [2, 3, 0.3]},
                    },
                ]
            )

    def test_peak_is_measured_inside_lift_and_anonymous(self):
        (row,) = summarize(self.rows, [self.motion])
        self.assertEqual(row["hand_rise_mm"], 57)
        self.assertEqual(row["max_logged_center_rise_mm"], 3)
        self.assertEqual(row["samples"], 3)
        self.assertNotIn("entity_positions", row)

    def test_refuse_partial_or_discontinuous_samples(self):
        with self.assertRaises(ValueError):
            list(summarize(self.rows[:6], [self.motion]))
        self.rows[-1]["entity_positions"].pop("b")
        with self.assertRaises(ValueError):
            list(summarize(self.rows, [self.motion]))

    def test_last_motion_can_finish_without_an_extra_action(self):
        rows = self.rows[:6] + self.rows[-1:]
        rows.extend(
            {"type": "motion_completed", "sim_time_s": i / 20} for i in range(1, 4)
        )
        (lift,) = summarize(rows, [self.motion])
        self.assertEqual(lift["end_s"], 0.15)
        del rows[3]
        with self.assertRaisesRegex(ValueError, "missing state"):
            list(summarize(rows, [self.motion]))
