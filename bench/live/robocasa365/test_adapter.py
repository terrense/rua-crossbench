"""CPU contract tests on synthetic observations. No native dynamics or model calls."""

import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from agent_harness.manipulation import grounding, rig
from agent_harness.manipulation.semantic import Semantic
from agent_harness.manipulation.session import Session
from agent_harness.manipulation.vision import project

from .adapter import CasaAdapter, Policy


def reading(gap=0.08):
    pattern = np.broadcast_to(
        np.arange(256, dtype=np.uint8)[None, :, None], (256, 256, 3)
    )
    return {
        "annotation.human.task_description": "Observe the workspace.",
        "state.end_effector_position_relative": np.array([0.45, 0.0, 0.23]),
        "state.end_effector_rotation_relative": np.array([1.0, 0, 0, 0]),
        "state.gripper_qpos": np.array([gap / 2, -gap / 2]),
        "video.robot0_agentview_left": pattern.copy(),
        "video.robot0_eye_in_hand": pattern.copy(),
    }


class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(rig.configure, "floor")
        self.adapter = CasaAdapter()

    def test_public_observation_and_projection(self):
        raw = reading()
        raw.update(reward=1, success=True, hidden_state=object())
        s = self.adapter.observe(raw)
        self.assertEqual(set(s), {"pos", "quat", "images", "opening"})
        np.testing.assert_allclose(s["pos"], [0, 0, 0.23])
        np.testing.assert_allclose(s["quat"], [1, 0, 0, 0])
        self.assertAlmostEqual(s["opening"], 0.08)
        for i, key in enumerate(
            ("video.robot0_agentview_left", "video.robot0_eye_in_hand")
        ):
            self.assertFalse(np.shares_memory(s["images"][i], raw[key]))
            np.testing.assert_array_equal(s["images"][i], raw[key][:, ::-1])
        u, v = project([0, 0, 0.05], 999)
        self.assertTrue(0 <= u <= 999 and 0 <= v <= 999)
        np.testing.assert_allclose(rig.locate(u, v, 50), [0, 0, 0.05], atol=0.003)

    def test_binary_jaw_memory_and_stationary_base(self):
        for signal, drive in ((1, 1), (0, 1), (-1, 0), (0, 0)):
            self.adapter.observe(reading())
            action = self.adapter.action([0.2, 0, -0.05, 0, 0, 0.3, signal])
            expected = {
                "action.end_effector_position": [0.2, 0, -0.05],
                "action.end_effector_rotation": [0, 0, 0.3],
                "action.gripper_close": [drive],
                "action.base_motion": [0, 0, 0, 0],
                "action.control_mode": [0],
            }
            self.assertEqual(set(action), set(expected))
            for key, values in expected.items():
                self.assertEqual(action[key].dtype, np.float32)
                np.testing.assert_allclose(action[key], values)
            with self.assertRaises(RuntimeError):
                self.adapter.action(np.zeros(7))

    def test_invalid_observation_invalidates_pending_command(self):
        self.adapter.observe(reading())
        for key, value in (
            ("state.gripper_qpos", [np.nan, 0]),
            ("state.end_effector_rotation_relative", [0, 0, 0, 0]),
            ("video.robot0_eye_in_hand", np.zeros((4, 4, 3), dtype=np.uint8)),
            ("annotation.human.task_description", "changed"),
        ):
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.adapter.observe({**reading(), key: value})
            with self.assertRaises(RuntimeError):
                self.adapter.action(np.zeros(7))

    def test_ambiguous_initial_hold_and_invalid_osc(self):
        for command in (np.zeros(7), [0] * 6, [0] * 6 + [0.5], [np.nan] * 7, [2] * 7):
            self.adapter.observe(reading(0.04))
            with self.assertRaises(ValueError):
                self.adapter.action(command)

    def test_reset_hold_uses_bounded_pulses_until_an_explicit_drive(self):
        for gap, first in ((0.041, 0), (0.042, 1)):
            adapter = CasaAdapter(from_reset=True)
            drives = []
            for signal in (0, 0, 0, 0, 1, 0, -1, 0):
                adapter.observe(reading(gap))
                action = adapter.action([0] * 6 + [signal])
                drives.append(action["action.gripper_close"].item())
            self.assertEqual(drives, [first, 1 - first] * 2 + [1, 1, 0, 0])

    def test_midgap_outside_reset_window_does_not_guess_previous_drive(self):
        adapter = CasaAdapter(from_reset=True)
        for gap in (0.025, 0.041):
            adapter.observe(reading(gap))
            with self.assertRaisesRegex(ValueError, "unknown initial"):
                adapter.action(np.zeros(7))

    def test_explicit_close_cancels_a_pending_reset_pulse(self):
        adapter = CasaAdapter(from_reset=True)
        for signal in (0, 1, 0):
            adapter.observe(reading(0.042))
            action = adapter.action([0] * 6 + [signal])
            self.assertEqual(action["action.gripper_close"].item(), 1)

    def test_session_sensing_and_arm_pulses(self):
        with tempfile.TemporaryDirectory() as directory:
            s = self.adapter.observe(reading())
            session = Session(
                self.adapter.instruction,
                horizon=12,
                directory=directory,
                engine=Semantic(None),
            )
            try:
                session.observer = grounding.Observer(session.engine, {})
                view = session._sense(s)
                self.assertEqual(view["instruction"], self.adapter.instruction)
                self.assertEqual(view["opening_mm"], 80)
                # Exercise RUA's real arm generator in isolation from planning.
                controls = session.arm.execute(
                    s, {"skill": "open", "args": {}}, remaining=12
                )
                cmd = next(controls)
                for step in range(12):
                    action = self.adapter.action(cmd)
                    np.testing.assert_array_equal(action["action.gripper_close"], [0])
                    reply = self.adapter.observe(reading())
                    if step < 11:
                        cmd = controls.send(reply)
                    else:
                        with self.assertRaises(StopIteration):
                            controls.send(reply)
                self.assertEqual(session.arm.receipt()["status"], "reached")
            finally:
                session.close()

    def test_policy_isolates_session_input_and_stops_cleanly(self):
        raw = reading()
        raw.update(task_id=object(), success=True, seed=7, reward=1)
        policy = Policy(horizon=3, directory="unused")
        with patch(__package__ + ".adapter.Session") as factory:
            session = factory.return_value
            session.step.side_effect = [np.zeros(7), None]
            self.assertIsNotNone(policy.step(raw))
            self.assertIsNone(policy.step(raw))
            policy.close()
            session.close.assert_called_once_with()
            factory.assert_called_once_with(
                instruction=raw["annotation.human.task_description"],
                horizon=3,
                directory="unused",
            )
            for call in session.step.call_args_list:
                self.assertEqual(
                    set(call.args[0]), {"pos", "quat", "images", "opening"}
                )


if __name__ == "__main__":
    unittest.main()
