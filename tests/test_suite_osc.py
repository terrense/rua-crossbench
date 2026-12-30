"""Synthetic transport checks only. No simulator, model or rendering."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from xml.etree.ElementTree import fromstring

import numpy as np

from bench.live import suite_osc as driver


class TableArena:
    table_offset = (0, 0, 0.8)
    worldbody = fromstring(
        '<worldbody><camera name="agentview" pos="0.5 0 1.35" '
        'quat="0.653 0.271 0.271 0.653"/></worldbody>'
    )


class PegsArena:
    table_offset = (0, 0, 0.82)
    worldbody = TableArena.worldbody


class BinsArena:
    table_top_abs = (0.1, -0.25, 0.8)
    worldbody = fromstring(
        '<worldbody><camera mode="fixed" name="agentview" pos="1.0 0 1.75" '
        'quat="0.653 0.271 0.271 0.653"/></worldbody>'
    )


class Contracts(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.session = Mock(path=self.root)
        self.env = Mock(
            robots=[object()],
            action_dim=7,
            action_spec=(-np.ones(7), np.ones(7)),
            model=SimpleNamespace(mujoco_arena=TableArena()),
        )
        self.suite = SimpleNamespace(
            __version__="1.4.0",
            macros=SimpleNamespace(IMAGE_CONVENTION="opengl"),
            make=Mock(return_value=self.env),
            load_controller_config=Mock(return_value={}),
        )
        self.raw = {
            "agentview_image": np.zeros((256, 256, 3), dtype=np.uint8),
            "robot0_eye_in_hand_image": np.ones((256, 256, 3), dtype=np.uint8),
            "robot0_eef_pos": np.array([0, 0, 0.91]),
            "robot0_eef_quat": np.array([1, 0, 0, 0]),
            "robot0_gripper_qpos": np.array([0.03, -0.03]),
            "forbidden": object(),
        }

    def episode(self, actions, outcomes, warmup_success=False):
        self.session.step.side_effect = actions
        warmup = [(0, False, False)] * driver.WARMUP
        if warmup_success:
            warmup[0] = (1, True, False)
        sequence = warmup + outcomes
        self.env._check_success.side_effect = [success for _, success, _ in sequence]
        self.env.step.side_effect = [(self.raw, r, late, {}) for r, _, late in sequence]
        with (
            patch.dict(sys.modules, robosuite=self.suite),
            patch.object(driver, "Session", return_value=self.session) as constructor,
        ):
            try:
                return driver.run_episode("Example", "public text", seed=77, horizon=2)
            finally:
                self.env.close.assert_called_once_with()
                if constructor.called:
                    constructor.assert_called_once_with(
                        instruction="public text", horizon=2
                    )
                    self.session.close.assert_called_once_with()
                else:
                    self.session.step.assert_not_called()

    def controls(self):
        return [
            json.loads(line)
            for line in (self.root / "controls.jsonl").read_text().splitlines()
        ]

    def test_sensor_allowlist_and_success(self):
        result = self.episode([np.zeros(7)], [(1, True, False)])
        self.assertEqual(
            (result["end"], result["steps"], result["success"]), ("success", 1, True)
        )
        cfg = self.suite.make.call_args.kwargs
        self.assertFalse(
            cfg["use_object_obs"] or cfg["reward_shaping"] or cfg["camera_depths"]
        )
        self.assertEqual(cfg["horizon"], 2 + driver.WARMUP)
        self.assertEqual(cfg["control_freq"], 20)
        self.suite.load_controller_config.assert_called_once_with(
            default_controller="OSC_POSE"
        )
        self.assertEqual(self.env.step.call_count, driver.WARMUP + 1)
        for call in self.env.step.call_args_list[: driver.WARMUP]:
            np.testing.assert_array_equal(call.args[0], [0] * 6 + [-1])
        sensor = self.session.step.call_args.args[0]
        self.assertEqual(set(sensor), {"pos", "quat", "images", "opening"})
        np.testing.assert_allclose(sensor["pos"], [0, 0, 0.11])
        self.assertFalse(
            np.shares_memory(sensor["images"][0], self.raw["agentview_image"])
        )
        self.assertTrue(self.controls()[0]["done"])
        self.assertFalse(self.controls()[0]["timeout"])

    def test_timeout_is_failure(self):
        result = self.episode([np.zeros(7)] * 2, [(0, False, False), (0, False, True)])
        self.assertEqual((result["end"], result["success"]), ("horizon", False))
        self.assertTrue(self.controls()[-1]["timeout"])
        self.assertFalse(self.controls()[-1]["done"])

    def test_last_step_success(self):
        result = self.episode([np.zeros(7)] * 2, [(0, False, False), (1, True, True)])
        self.assertTrue(result["success"])
        self.assertTrue(self.controls()[-1]["timeout"] and self.controls()[-1]["done"])

    def test_no_fallback(self):
        self.assertEqual(self.episode([None], [])["end"], "stopped")
        self.assertEqual(self.controls(), [])

    def test_partial_sparse_reward_does_not_end_episode(self):
        result = self.episode(
            [np.zeros(7)] * 2, [(0.5, False, False), (1, np.bool_(True), True)]
        )
        self.assertEqual((result["steps"], result["success"]), (2, True))
        self.assertEqual(result["positive_reward_without_success_steps"], 1)
        self.assertEqual(self.controls()[0]["sparse_reward"], 0.5)
        self.assertFalse(self.controls()[0]["done"])

    def test_native_predicate_is_authoritative(self):
        result = self.episode([np.zeros(7)], [(0, True, False)])
        self.assertTrue(result["success"])

    def test_reject_nonfinite_reward(self):
        with self.assertRaisesRegex(RuntimeError, "reward"):
            self.episode([np.zeros(7)], [(np.nan, True, False)])

    def test_reject_malformed_success(self):
        with self.assertRaisesRegex(TypeError, "flags"):
            self.episode([np.zeros(7)], [(1, "False", False)])

    def test_public_camera_profiles(self):
        for arena, height, x in ((PegsArena(), 0.82, 0.5), (BinsArena(), 0.8, 1.0)):
            self.env.model.mujoco_arena = arena
            driver._configure(self.env)
            self.assertEqual(tuple(driver.rig.OFFSET), (0, 0, height))
            self.assertAlmostEqual(driver.rig.CAM[0], x)

    def test_unverified_camera_is_not_scored(self):
        arena = TableArena()
        arena.worldbody = fromstring(
            '<worldbody><camera name="agentview" pos="9 2 8" quat="0 0 0 1"/></worldbody>'
        )
        self.env.model.mujoco_arena = arena
        with self.assertRaisesRegex(driver.IncompatibleRig, "camera|agentview"):
            self.episode([], [])

    def test_missing_wrist_is_incompatible(self):
        del self.raw["robot0_eye_in_hand_image"]
        with self.assertRaisesRegex(driver.IncompatibleRig, "RGB camera"):
            self.episode([], [])

    def test_reject_early_timeout(self):
        with self.assertRaisesRegex(RuntimeError, "horizon"):
            self.episode([np.zeros(7)], [(0, False, True)])

    def test_reject_premature_success(self):
        with self.assertRaisesRegex(RuntimeError, "during reset"):
            self.episode([], [], warmup_success=True)

    def test_reject_calibration_mismatch(self):
        self.env.model.mujoco_arena.table_offset = (0, 0, 1)
        with self.assertRaisesRegex(ValueError, "surface"):
            self.episode([], [])

    def test_reject_invalid_action(self):
        with self.assertRaises(ValueError):
            self.episode([np.full(7, 1.1)], [])
        self.assertEqual(self.env.step.call_count, driver.WARMUP)

    def test_ledger_errors_and_no_overwrite(self):
        args = [
            "--task",
            "Example",
            "--instruction",
            "public text",
            "--seeds",
            "8",
            "9",
        ]
        outcomes = [
            {"success": False, "end": "stopped", "steps": 0},
            ValueError("synthetic error"),
        ]
        with (
            patch.dict(os.environ, RUA_RUN_DIR=str(self.root)),
            patch.object(driver, "run_episode", side_effect=outcomes),
        ):
            self.assertEqual(driver.main(args), 1)
            with self.assertRaises(FileExistsError):
                driver.main(args)
        rows = [
            json.loads(line)
            for line in (self.root / "episodes.jsonl").read_text().splitlines()
        ]
        self.assertEqual(
            [(row["seed"], row["success"]) for row in rows], [(8, False), (9, None)]
        )


if __name__ == "__main__":
    unittest.main()
