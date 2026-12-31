"""Sensor and action regressions with synthetic measurements. No simulator imports."""

import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from math import pi, radians, tan
from pathlib import Path
from threading import Barrier

import numpy as np
from agent_harness.manipulation import geometry3d, rgb, rig, vision
from agent_harness.manipulation.arm import Arm
from scipy.spatial.transform import Rotation

from bench.live.ruabench.panda import PandaAdapter, _jacobian
from bench.live.ruabench.policy import capture

NAMES = [f"panda_joint{n}" for n in range(1, 8)]
HOME = np.array([0.0, 0.2, 0.0, -2.0, 0.0, 2.2, pi / 4])


def hand_pose(q):
    # Independent modified DH calculation for checking commanded motion.
    pos, basis = np.zeros(3), np.eye(3)
    for angle, twist, dx, dz in zip(
        q,
        [0, -90, 90, 90, -90, 90, 90],
        [0, 0, 0, 0.0825, -0.0825, 0, 0.088],
        [0.333, 0, 0.316, 0, 0.384, 0, 0],
        strict=True,
    ):
        pos += basis[:, 0] * dx
        basis = basis @ Rotation.from_euler("x", twist, degrees=True).as_matrix()
        pos += basis[:, 2] * dz
        basis = basis @ Rotation.from_euler("z", angle).as_matrix()
    return pos + basis[:, 2] * 0.107, basis @ Rotation.from_euler(
        "z", -45, degrees=True
    ).as_matrix()


def wxyz(matrix):
    return np.roll(Rotation.from_matrix(matrix).as_quat(), 1).tolist()


def observation(q=HOME, *, yaw=0.32, eye_x=1.2):
    mount = np.array([0.31, -0.07, 0.51])
    axes = Rotation.from_euler("z", yaw).as_matrix()
    hand, orientation = hand_pose(q)
    state = {
        "hand_position": (mount + axes @ hand).tolist(),
        "hand_quaternion": wxyz(axes @ orientation),
        "finger_gap": 0.06,
        "gripper_max_width_m": 0.08,
    }
    robot = {
        "joint_names": NAMES,
        "positions": q.tolist(),
        "state": state,
        "base_pose": {"position_m": mount.tolist(), "orientation_wxyz": wxyz(axes)},
    }

    def camera(position, rotation, focal):
        return {
            "intrinsic_matrix": [[focal, 0, 126], [0, focal, 83], [0, 0, 1]],
            "pose": (mount + axes @ position).tolist() + wxyz(axes @ rotation),
            "pose_frame": "world",
            "pose_convention": "opengl",
            "width": 240,
            "height": 160,
        }

    front_rotation = Rotation.from_euler("ZX", [pi / 2, 0.85]).as_matrix()
    front = camera([eye_x, 0.08, 0.7], front_rotation, 200)
    wrist = camera(
        hand + orientation @ [0.06, 0.01, 0.02], orientation @ np.diag([1, -1, -1]), 95
    )
    image = np.full((160, 240, 3), 192, np.uint8)
    image[94:101, 95:102] = [245, 32, 10]
    return {
        "control_hz": 20,
        "robots": {"arm": robot},
        "instruction": "Move the visible item",
        "cameras": {"external": front, "wrist": wrist},
        "frames": {"external": image, "wrist": image.copy()},
    }


class PandaAdapterTests(unittest.TestCase):
    def test_capture_only_serializes_public_sensors(self):
        panda = PandaAdapter()
        data = panda.observe(observation())
        data["forbidden"] = object()
        with tempfile.TemporaryDirectory() as directory:
            capture(Path(directory), 0, data, panda.calibration)
            with np.load(
                Path(directory) / "public-00000.npz", allow_pickle=False
            ) as saved:
                self.assertNotIn("forbidden", saved.files)
                self.assertEqual(
                    panda.calibration, json.loads(str(saved["calibration"]))
                )
                np.testing.assert_array_equal(saved["images"], data["images"])

    def setUp(self):
        self.addCleanup(rig.configure, "floor")
        self.adapter = PandaAdapter()

    def test_external_depth_uses_rgb_rays_and_nearest_samples(self):
        obs = observation()
        source = np.full((160, 240), 1.41, dtype=np.float32)
        source[94:101, 95:102] = 0.57
        obs["depth_frames"] = {"external": source, "wrist": np.zeros_like(source)}
        obs["depth_units"] = "m"
        obs["cameras"]["external"].update(
            depth_enabled=True, depth_type="distance_to_image_plane", depth_units="m"
        )
        s = self.adapter.observe(obs)
        depth = s["depth_m"]
        self.assertEqual(depth.shape, (256, 256))
        self.assertEqual(depth.dtype, np.float32)
        # Independent pixel-centre projection including the off-centre principal point.
        offset = (0.5 - (np.arange(256) + 0.5) / 256) * rig.SPAN
        x, y = np.meshgrid(
            np.rint(126 + 200 * offset).astype(int),
            np.rint(83 - 200 * offset).astype(int),
        )
        expected = np.zeros_like(depth)
        valid = (0 <= x) & (x < 240) & (0 <= y) & (y < 160)
        self.assertTrue(np.any(~valid))
        expected[valid] = source[y[valid], x[valid]]
        np.testing.assert_array_equal(depth, expected)
        self.assertTrue(
            np.all(depth[s["images"][0][:, :, 0] > 241] == np.float32(0.57))
        )
        self.assertFalse(np.shares_memory(depth, source))

    def test_invalid_depth_samples_and_absent_external(self):
        obs = observation()
        depth = np.full((160, 240), np.inf, dtype=np.float32)
        depth[50:65] = np.nan
        depth[65:80] = -1
        depth[80:95] = -np.inf
        depth[95:110] = 0
        before = depth.copy()
        obs["depth_frames"] = {"external": depth}
        result = self.adapter.observe(obs)
        self.assertTrue(np.all(result["depth_m"] == 0))
        np.testing.assert_array_equal(depth, before)
        for missing in (None, {}, {"wrist": depth}, {"external": None}):
            obs["depth_frames"] = missing
            self.assertNotIn("depth_m", self.adapter.observe(obs))

    def test_depth_rejects_mismatched_units_geometry_and_resolution(self):
        for dim, units, kind in (
            ((160, 240), "mm", "distance_to_image_plane"),
            ((160, 240), "m", "distance_to_camera"),
            ((240, 160), "m", "distance_to_image_plane"),
        ):
            obs = observation()
            obs["depth_frames"] = {"external": np.ones(dim, np.float32)}
            obs["depth_units"] = units
            obs["cameras"]["external"]["depth_type"] = kind
            with self.assertRaises(ValueError):
                self.adapter.observe(obs)
            with self.assertRaises(RuntimeError):
                self.adapter.hold()

    def test_calibrated_sensor_round_trip(self):
        obs = observation()
        s = self.adapter.observe(obs)
        self.assertEqual(self.adapter.instruction, obs["instruction"])
        self.assertEqual(set(s), {"images", "quat", "opening", "opening_source", "pos"})
        self.assertEqual(s["opening_source"], "measured_gap")
        hand, orientation = hand_pose(HOME)
        np.testing.assert_allclose(
            s["pos"], hand + orientation[:, 2] * 0.1034 - [0.45, 0, 0], atol=1e-12
        )
        np.testing.assert_allclose(
            Rotation.from_quat(s["quat"]).as_matrix(), orientation, atol=1e-12
        )
        self.assertEqual(s["opening"], 0.06)
        front, wrist = s["images"]
        for im, scale, focal in [
            (front, rig.SPAN, 200),
            (wrist, 2 * tan(radians(37.5)), 95),
        ]:
            self.assertEqual(im.shape, (256, 256, 3))
            self.assertEqual(im.dtype, np.uint8)
            yy, xx = np.where(im[..., 0] > 220)
            self.assertGreater(len(xx), 10)
            expected = np.array(
                [0.5 + (126 - 98) / (focal * scale), 0.5 + (97 - 83) / (focal * scale)]
            )
            np.testing.assert_allclose(
                [xx.mean(), yy.mean()], expected * 256 - 0.5, atol=0.7
            )
        u, v = 999 * (0.5 + np.array([28.0, 14.0]) / (200 * rig.SPAN))
        point = vision.locate(u, v, 35)
        self.assertEqual(vision.project(point, 999), (round(u), round(v)))
        axis = Rotation.from_euler("ZX", [pi / 2, 0.85]).apply(
            [-28 / 200, -14 / 200, -1]
        )
        np.testing.assert_allclose(vision.ray(u, v), axis, atol=1e-12)
        src, R = geometry3d._wrist(s)
        np.testing.assert_allclose(
            src, hand + orientation @ [0.06, 0.01, 0.02] - [0.45, 0, 0], atol=1e-12
        )
        np.testing.assert_allclose(R, orientation @ np.diag([1, -1, -1]), atol=1e-12)
        self.assertEqual(rgb.wrist_view(s, src - R[:, 2] * 0.1), (384, 384))
        self.assertEqual(len(rgb.observe(s)[1]), 3)

    def test_isolated_profiles(self):
        rig.configure("table")
        sync = Barrier(2)

        def sample(x):
            p = PandaAdapter()
            p.observe(observation(eye_x=x))
            sync.wait(timeout=10)
            return copy_context().run(lambda: rig.CAM), json.loads(
                json.dumps(p.calibration)
            )

        with ThreadPoolExecutor(2) as pool:
            first, second = pool.map(sample, [1.25, 1.7])
        self.assertEqual(rig.PROFILE, "table")
        self.assertAlmostEqual(first[0][0], 0.8)
        self.assertAlmostEqual(second[0][0], 1.25)
        rig.configure_public(**first[1])
        self.assertEqual(rig.CAM, first[0])
        rig.configure("table")
        self.assertIsNone(rig.wrist_mount())
        self.assertAlmostEqual(rig.SPAN, 2 * tan(pi / 8))

    def test_no_private_fields_or_language_dependent_action(self):
        class Public(dict):
            def __getitem__(self, key):
                if key not in self:
                    raise AssertionError(key)
                return super().__getitem__(key)

            def get(self, key, default=None):
                return self[key]

        replies = []
        for instruction in ("wait", "turn the object", "anything"):
            obs = Public(observation())
            obs["instruction"] = instruction
            robot = obs["robots"]["arm"]
            robot["joint_names"] = robot["joint_names"][::-1]
            robot["positions"] = robot["positions"][::-1]
            p = PandaAdapter()
            p.observe(obs)
            replies.append(p.action([0.2, -0.25, 0.1, 0, 0, -0.08, -1]))
        self.assertEqual(replies[0], replies[1])
        self.assertEqual(replies[1], replies[2])
        self.assertEqual(set(replies[0]), {"actions"})
        (act,) = replies[0]["actions"]
        self.assertEqual(
            (act["robot_id"], act["kind"], act["joint_names"]),
            ("arm", "joint_abs", NAMES),
        )
        self.assertEqual(act["duration_s"], 0.05)
        self.assertTrue(np.isfinite(act["values"]).all())
        self.assertLessEqual(max(abs(np.array(act["values"]) - HOME)), 0.100001)

    def test_jaw_target_never_replaces_a_fresh_measured_gap(self):
        for drive, target, gap in [(1, 0.0, 0.031), (-1, 0.08, 0.047)]:
            with self.subTest(drive=drive):
                self.adapter.observe(observation())
                command = self.adapter.action([0] * 6 + [drive])["actions"][0]
                self.assertEqual(command["gripper_width_m"], target)
                packet = observation()
                packet["robots"]["arm"]["state"]["finger_gap"] = gap
                sensors = self.adapter.observe(packet)
                self.assertEqual(sensors["opening_source"], "measured_gap")
                self.assertEqual(sensors["opening"], gap)
                held = self.adapter.hold()["actions"][0]
                self.assertEqual(held["gripper_width_m"], target)

    def test_missing_or_invalid_gap_cannot_reuse_a_drive_target(self):
        self.adapter.observe(observation())
        self.adapter.action([0] * 6 + [1])
        packet = observation()
        del packet["robots"]["arm"]["state"]["finger_gap"]
        with self.assertRaises(KeyError):
            self.adapter.observe(packet)
        for gap in (np.nan, -0.02, 0.1):
            with self.subTest(gap=gap):
                packet["robots"]["arm"]["state"]["finger_gap"] = gap
                with self.assertRaisesRegex(ValueError, "invalid jaw measurement"):
                    self.adapter.observe(packet)
                with self.assertRaises(RuntimeError):
                    self.adapter.hold()

    def test_jaw_hold_and_invalid_data(self):
        p = self.adapter
        with self.assertRaises(RuntimeError):
            p.hold()
        p.observe(observation())
        for bad in ([0] * 6, [0] * 6 + [0.5], [0] * 6 + [2], [float("nan")] * 7):
            with self.assertRaises(ValueError):
                p.action(bad)
        self.assertEqual(p.action([0] * 6 + [1])["actions"][0]["gripper_width_m"], 0.0)
        with self.assertRaises(RuntimeError):
            p.hold()
        p.observe(observation())
        hold = p.hold()["actions"][0]
        self.assertEqual(hold["gripper_width_m"], 0.0)
        self.assertEqual(hold["values"], HOME.tolist())
        p.observe(observation())
        self.assertEqual(
            p.action([0] * 6 + [-1])["actions"][0]["gripper_width_m"], 0.08
        )
        bad = observation()
        bad["cameras"]["wrist"]["intrinsic_matrix"][0][0] = 0.0
        with self.assertRaises(ValueError):
            p.observe(bad)
        with self.assertRaises(RuntimeError):
            p.hold()

    def test_jacobian_and_native_feedback(self):
        def tcp(q):
            hand, R = hand_pose(q)
            return hand + 0.1034 * R[:, 2]

        q = HOME.copy()
        start = tcp(q)
        dp = np.column_stack([(tcp(q + d * 1e-6) - start) * 1e6 for d in np.eye(7)])
        np.testing.assert_allclose(_jacobian(q, start)[:3], dp, atol=1e-6)
        p = self.adapter
        arm = Arm()
        state = p.observe(observation(q))
        move = {"skill": "move", "args": {"x": -35, "y": 45, "z": -30}}
        stream = arm.execute(state, move, remaining=40)
        cmd = next(stream)
        for _ in range(40):
            (item,) = p.action(cmd)["actions"]
            q += 0.22 * (np.array(item["values"]) - q)
            state = p.observe(observation(q))
            try:
                cmd = stream.send(state)
            except StopIteration:
                break
        self.assertEqual(arm.receipt()["status"], "reached")
        np.testing.assert_allclose(tcp(q) - start, [-0.035, 0.045, -0.03], atol=0.006)

    def test_retract_near_elbow_stop_uses_remaining_motion(self):
        q = np.array([-0.2, 1.68, 0.08, -0.0698, -0.1, 1.49, 0.59])
        p = self.adapter
        p.observe(observation(q))
        (cmd,) = p.action([0, 0, 1, 0, 0, 0, -1])["actions"]
        target = np.asarray(cmd["values"])
        self.assertLessEqual(target[1], float(np.float32(1.7628)))
        self.assertLessEqual(target[3], -0.0698)
        self.assertLessEqual(np.max(np.abs(target - q)), 0.100001)
        hand, rotation = hand_pose(q)
        next_hand, next_rotation = hand_pose(target)
        start = hand + rotation[:, 2] * 0.1034
        finish = next_hand + next_rotation[:, 2] * 0.1034
        self.assertGreater(finish[2] - start[2], 0.01)
