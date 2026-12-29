"""No simulator, assets, model, network, hardware or score required."""

import unittest
from types import SimpleNamespace

import numpy as np
from scipy.spatial.transform import Rotation

from .aperture import VisualOpening
from .interface import (
    SIDES,
    ApertureUnavailable,
    Bridge,
    Camera,
    X5Rig,
    make_native_packet,
    public_frame,
)
from .policy import Policy


def synthetic_rig():
    # Deliberately small synthetic cameras. No ASSET lookup in mandatory tests.
    rig = X5Rig.__new__(X5Rig)
    rig.origin = np.array([0.0, 0.1, 0.75])
    rig.offset = np.array([0.145, 0.0, 0.0])
    rig.span = 1.0
    rig.head = Camera((60, 80), 60.0, np.array([0.0, 0.0, 1.0]), np.eye(3))
    rig.wrist = Camera((60, 80), 60.0, np.array([0.03, 0.0, 0.0]), np.eye(3))
    rig.head_map = rig.head.remap(1.0)
    rig.wrist_map = rig.wrist.remap(1.0)
    return rig


def packet(command=0.25):
    state = {}
    image = np.zeros((60, 80, 3), np.uint8)
    vision = {"cam_head": {"color": image.copy()}}
    for side, x in zip(SIDES, (-0.2, 0.2)):
        state[side + "_ee_pose"] = np.array([x, 0, 0.95, 0.5, -0.5, 0.5, 0.5])
        state[side + "_ee_joint_state"] = np.array([command])
        vision["cam_" + side + "_wrist"] = {"color": image.copy()}
    return {"state": state, "vision": vision, "instruction": "calibration"}


def estimate(gap=0.041):
    return SimpleNamespace(estimate=lambda _: VisualOpening(gap, (0.02, 0.02), 0.9))


class PublicTests(unittest.TestCase):
    def setUp(self):
        self.rig = synthetic_rig()

    def test_whitelist_and_detachment(self):
        src = packet()
        src.update(score=1, action={"privileged": True}, extra_info={"answer": 1})
        src["state"]["finger_positions"] = [0.0, 0.0]
        src["state"]["left_arm_joint_state"] = np.ones(6)
        src["vision"]["cam_head"]["depth"] = np.ones((60, 80))
        wire = make_native_packet(src)
        self.assertEqual(set(wire), {"instruction", "state", "vision"})
        self.assertEqual(
            set(wire["state"]),
            {side + key for side in SIDES for key in ("_ee_pose", "_ee_joint_state")},
        )
        self.assertEqual(set(wire["vision"]["cam_head"]), {"color"})
        decoded = public_frame(wire, self.rig)
        src["state"]["left_ee_pose"][0] = 99.0
        src["vision"]["cam_left_wrist"]["color"][:] = 255
        self.assertEqual(decoded.arms["left"].pose_wxyz[0], -0.2)
        self.assertFalse(decoded.arms["left"].wrist_rgb.any())

    def test_strict_default_and_invalid_estimates(self):
        with self.assertRaises(TypeError):
            Bridge(self.rig, "left", estimator=estimate(), allow_rgb_estimate="false")
        for bridge in (
            Bridge(self.rig, "left"),
            Bridge(self.rig, "left", estimator=estimate()),
            Bridge(self.rig, "left", allow_rgb_estimate=True),
            Bridge(
                self.rig, "left", allow_rgb_estimate=True, estimator=estimate(np.nan)
            ),
            Bridge(
                self.rig, "left", allow_rgb_estimate=True, estimator=estimate(0.091)
            ),
            Bridge(
                self.rig,
                "left",
                allow_rgb_estimate=True,
                estimator=SimpleNamespace(estimate=lambda _: None),
            ),
            Bridge(
                self.rig,
                "left",
                allow_rgb_estimate=True,
                estimator=SimpleNamespace(
                    estimate=lambda _: VisualOpening(
                        0.05, (0.025, 0.025), 0.9, source="command"
                    )
                ),
            ),
        ):
            with self.assertRaises(ApertureUnavailable):
                bridge.observe(packet())
            with self.assertRaises(RuntimeError):
                bridge.action(np.zeros(7))

    def test_pose_grip_and_freshness(self):
        for side, passive in (("left", "right"), ("right", "left")):
            bridge = Bridge(
                self.rig, side, estimator=estimate(), allow_rgb_estimate=True
            )
            p = packet()
            for jaw, drive in [(0, 0.25), (1, 0), (-1, 1)]:
                s = bridge.observe(p)
                self.assertEqual(s["opening"], 0.041)
                self.assertEqual(s["opening_source"], "wrist_rgb_estimate")
                self.assertEqual(s["images"][1].shape, (256, 256, 3))
                cmd = bridge.action([0.1, 0.2, -0.1, 0, 0.1, 0, jaw])
                np.testing.assert_equal(
                    cmd[passive + "_ee_pose"], p["state"][passive + "_ee_pose"]
                )
                self.assertEqual(cmd[passive + "_ee_joint_state"][0], 0.25)
                self.assertEqual(cmd[side + "_ee_joint_state"][0], drive)
                pos, axes = self.rig.tcp(cmd[side + "_ee_pose"])
                np.testing.assert_allclose(
                    pos, s["pos"] + np.array([0.005, 0.01, -0.005]), atol=1.0e-7
                )
                desired = Rotation.from_rotvec([0, 0.03, 0]) * Rotation.from_quat(
                    s["quat"]
                )
                np.testing.assert_allclose(axes, desired.as_matrix(), atol=1.0e-7)
                with self.assertRaises(RuntimeError):
                    bridge.action(np.zeros(7))
            for bad in (np.full(7, np.nan), np.full(7, 1.2), np.full(7, 0.5)):
                bridge.observe(p)
                with self.assertRaises(ValueError):
                    bridge.action(bad)
                with self.assertRaises(RuntimeError):
                    bridge.action(np.zeros(7))

    def test_drive_is_never_an_observation(self):
        b = Bridge(self.rig, "left", estimator=estimate(), allow_rgb_estimate=True)
        self.assertEqual(
            b.observe(packet(0.0))["opening"], b.observe(packet(1.0))["opening"]
        )
        for bad in (1.1, -1.0, np.nan):
            with self.assertRaises(ValueError):
                b.observe(packet(bad))
            with self.assertRaises(RuntimeError):
                b.action(np.zeros(7))
        for key, bad in [
            ("left_ee_pose", np.zeros(7)),
            ("right_ee_pose", np.full(7, np.inf)),
        ]:
            p = packet()
            p["state"][key] = bad
            with self.assertRaises(ValueError):
                b.observe(p)
        p = packet()
        p["vision"]["cam_head"]["color"] = np.zeros((60, 80, 4), np.uint8)
        with self.assertRaises(ValueError):
            b.observe(p)

    def test_policy_reset_horizon_and_failure(self):
        sessions = []

        class Probe:
            def __init__(self, **kwargs):
                self.closed = False
                self.options = kwargs
                sessions.append(self)

            def step(self, s):
                self.sensors = s
                return np.zeros(7)

            def close(self):
                self.closed = True

        options = {
            "rig": self.rig,
            "side": "left",
            "session_factory": Probe,
            "configure_public": lambda **kwargs: None,
            "horizon": 2,
            "estimator": estimate(),
        }
        with self.assertRaises(ApertureUnavailable):
            Policy(**options).get_action(packet())
        self.assertFalse(sessions)
        model = Policy(**options, allow_rgb_estimate=True)
        model.get_action(packet())
        self.assertEqual(
            sessions[0].options, {"instruction": "calibration", "horizon": 2}
        )
        self.assertEqual(
            set(sessions[0].sensors),
            {"opening", "opening_source", "pos", "quat", "images"},
        )
        model.get_action(packet())
        self.assertIsNone(model.get_action(packet()))
        self.assertTrue(sessions[0].closed)
        model.reset()
        model.get_action(packet())
        self.assertEqual(len(sessions), 2)
        with self.assertRaises(ValueError):
            model.get_action(dict(packet(), instruction="different"))
        self.assertTrue(sessions[1].closed)
        with self.assertRaises(RuntimeError):
            model.get_action(packet())


if __name__ == "__main__":
    unittest.main()
