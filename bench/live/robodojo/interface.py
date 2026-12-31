"""Dual X5 I/O for local development. One fresh public frame per action, no simulator imports."""

from __future__ import annotations

import ast
import math
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree as ET

import cv2
import numpy as np
import yaml
from scipy.spatial.transform import Rotation

from bench.live.xpolicy.bridge import guard_pose

SIDES = ("left", "right")
# TCP local +z is the approach direction, +y is the finger axis.
LINK_FROM_TCP = np.array([[0.0, 0.0, 1.0], [0.0, 1.0, 0.0], [-1.0, 0.0, 0.0]])
WORK_FROM_SCENE = np.array([[0.0, -1.0, 0.0], [1.0, 0.0, 0.0], [0.0, 0.0, 1.0]])


def vec(v, n):
    arr = np.asarray(v)
    if arr.shape != (n,) or arr.dtype.kind not in "iuf" or not np.isfinite(arr).all():
        raise ValueError("finite numeric vector required")
    return arr.astype(float, copy=True)


def quat(matrix):
    return np.roll(Rotation.from_matrix(matrix).as_quat(), 1)


def rot(wxyz):
    q = vec(wxyz, 4)
    if abs(np.linalg.norm(q) - 1.0) > 1e-3:
        raise ValueError("unit quaternion required")
    return Rotation.from_quat(np.roll(q, -1)).as_matrix()


def _cfg(path):
    return yaml.safe_load(path.read_text(encoding="utf8"))


def _urdf_transform(joint):
    origin = joint.find("origin")
    t = np.eye(4)
    t[:3, :3] = Rotation.from_euler(
        "xyz", np.fromstring(origin.get("rpy"), sep=" ")
    ).as_matrix()
    t[:3, 3] = np.fromstring(origin.get("xyz"), sep=" ")
    return t


@dataclass(frozen=True)
class Camera:
    shape: tuple
    focal: float
    origin: np.ndarray
    axes: np.ndarray

    def remap(self, span):
        height, width = self.shape
        rays = (0.5 - (np.arange(256) + 0.5) / 256) * span * self.focal
        return tuple(
            a.astype(np.float32)
            for a in np.meshgrid(width / 2 + rays, height / 2 - rays)
        )


class X5Rig:
    """Load static, published sensor calibration, independent of sampled scenes."""

    def __init__(self, root):
        root = Path(root)
        config = root / "env_cfg"
        self.model = root / "Assets/Robots/x5"
        self.robot = _cfg(self.model / "robot_config.yml")
        urdf_path = (self.model / self.robot["urdf_path"]).resolve()
        if not urdf_path.is_relative_to(self.model.resolve()):
            raise ValueError("robot description outside static asset directory")
        self.urdf = ET.parse(urdf_path).getroot()
        defaults = _cfg(config / "arx_x5.yml")
        refs = defaults["config"]
        if refs["robot"] != "dual_x5":
            raise ValueError("unsupported robot configuration")
        mounts = _cfg(config / "robot" / "dual_x5.yml")["robots"]
        self.bases = {
            side: vec(mount["default_root_pos"], 3)
            for side, mount in zip(SIDES, mounts, strict=True)
        }
        self.reach = sum(
            np.linalg.norm(
                _urdf_transform(self.urdf.find(f"joint[@name='{name}']"))[:3, 3]
            )
            for name in self.robot["arm_joints_name"]
        )
        if not all(Path(refs[key]).name == refs[key] for key in ("camera", "scene")):
            raise ValueError("invalid static calibration reference")
        table = _cfg(config / "scene" / (refs["scene"] + ".yml"))["Table"]
        self.origin = vec(table["default_pos"], 3)
        self.origin[2] += table["scale"][2] / 2
        self.offset = np.array([float(self.robot["gripper_bias"]), 0.0, 0.0])
        cameras = _cfg(config / "camera" / (refs["camera"] + ".yml"))
        assignments = ast.parse(
            (config / "camera/template.py").read_text(encoding="utf8")
        )
        template = {
            node.targets[0].id.lower(): ast.literal_eval(node.value)
            for node in assignments.body
            if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)
        }

        def optics(info, mount):
            if info["mesh"] != "pinhole":
                raise ValueError("pinhole required")
            lens = template[info["type"].lower()]
            width, height = lens["resolution"]
            focal = width * lens["focal_length"] / lens["horizontal_aperture"]
            # CameraManager uses intrinsic XYZ degrees. URDF fixed joints use extrinsic xyz.
            local = Rotation.from_euler("XYZ", info["ori"], degrees=True).as_matrix()
            return Camera(
                (height, width),
                focal,
                mount[:3, 3] + mount[:3, :3] @ vec(info["pos"], 3),
                mount[:3, :3] @ local,
            )

        h = optics(cameras["cam_head"]["camera"], np.eye(4))
        self.head = Camera(
            h.shape,
            h.focal,
            WORK_FROM_SCENE @ (h.origin - self.origin),
            WORK_FROM_SCENE @ h.axes,
        )
        mount = np.eye(4)
        for name in ("hand_to_camera_mount", "camera_joint"):
            joint = self.urdf.find(f"joint[@name='{name}']")
            if joint.get("type") != "fixed":
                raise ValueError("wrist camera mount is not fixed")
            mount = mount @ _urdf_transform(joint)
        self.wrist = optics(self.robot["camera"][0], mount)
        self.span = min(h.shape) / h.focal
        self.head_map = self.head.remap(self.span)
        self.wrist_map = self.wrist.remap(2 * math.tan(math.radians(37.5)))

    def calibration(self):
        return {
            "origin": [0.0, 0.0, 0.0],
            "camera": self.head.origin.tolist(),
            "wxyz": quat(self.head.axes).tolist(),
            "span": float(self.span),
            "wrist_offset": (
                LINK_FROM_TCP.T @ (self.wrist.origin - self.offset)
            ).tolist(),
            "wrist_wxyz": quat(LINK_FROM_TCP.T @ self.wrist.axes).tolist(),
        }

    def tcp(self, pose):
        p = vec(pose, 7)
        matrix = rot(p[3:])
        xyz = WORK_FROM_SCENE @ (p[:3] + matrix @ self.offset - self.origin)
        return xyz, WORK_FROM_SCENE @ matrix @ LINK_FROM_TCP

    def link(self, xyz, axes):
        matrix = WORK_FROM_SCENE.T @ axes @ LINK_FROM_TCP.T
        scene_position = self.origin + WORK_FROM_SCENE.T @ xyz - matrix @ self.offset
        return np.r_[scene_position, quat(matrix)]


@dataclass(frozen=True)
class ArmSample:
    pose_wxyz: np.ndarray
    gripper_command: float
    wrist_rgb: np.ndarray


@dataclass(frozen=True)
class Sample:
    head_rgb: np.ndarray
    arms: dict


def _rgb(array, shape):
    img = np.asarray(array)
    if img.dtype != np.uint8 or img.shape != (*shape, 3):
        raise ValueError("expected calibrated uint8 RGB")
    return img.copy()


def make_native_packet(obs):
    """Public wire fields. Drop evaluator metadata, labels, joints and logged actions."""
    instruction = obs["instruction"]
    if not isinstance(instruction, str) or not instruction.strip():
        raise ValueError("public instruction required")
    return {
        "instruction": instruction,
        "vision": {
            name: {"color": obs["vision"][name]["color"]}
            for name in ("cam_head", "cam_left_wrist", "cam_right_wrist")
        },
        "state": {
            side + key: obs["state"][side + key]
            for side in SIDES
            for key in ("_ee_pose", "_ee_joint_state")
        },
    }


def public_frame(packet, rig):
    """Whitelist measured robot fields and separate commanded jaw setpoints."""
    vision, state = packet["vision"], packet["state"]
    head = _rgb(vision["cam_head"]["color"], rig.head.shape)
    arms = {}
    for name in SIDES:
        pose = vec(state[name + "_ee_pose"], 7)
        rot(pose[3:])
        if hasattr(rig, "bases"):
            guard_pose(pose, rig.bases[name], rig.reach)
        cmd = float(vec(state[name + "_ee_joint_state"], 1)[0])
        if not -0.00001 <= cmd <= 1.00001:
            raise ValueError("invalid previous gripper command")
        arms[name] = ArmSample(
            pose,
            float(np.clip(cmd, 0.0, 1.0)),
            _rgb(vision["cam_" + name + "_wrist"]["color"], rig.wrist.shape),
        )
    return Sample(head, arms)


class ApertureUnavailable(RuntimeError):
    pass


class Bridge:
    """One active arm. Other arm retains its public pose and gripper setpoint."""

    def __init__(
        self,
        rig,
        side,
        *,
        estimator=None,
        allow_rgb_estimate=False,
        allow_arm_selection=False,
    ):
        if side not in SIDES:
            raise ValueError("explicit side required")
        self.rig, self.initial_side = rig, side
        if (
            type(allow_rgb_estimate) is not bool
            or type(allow_arm_selection) is not bool
        ):
            raise TypeError(
                "explicit boolean required for experimental visual feedback"
            )
        if allow_arm_selection and not allow_rgb_estimate:
            raise ValueError("arm selection requires wrist RGB feedback")
        self.estimator = estimator
        self.allow_rgb_estimate = allow_rgb_estimate
        self.allow_arm_selection = allow_arm_selection
        self.reset_episode()

    def reset_episode(self):
        self.side = self.initial_side
        self._first = True
        self.clear()

    def clear(self):
        self.frame = None
        self.last_estimate = None
        self.lock_arm()

    def lock_arm(self):
        self._selection = None

    @staticmethod
    def _trusted(val):
        return (
            val is not None
            and val.source == "wrist_rgb_estimate"
            and 0 <= val.gap_m <= 0.090
            and 0.42 <= val.weakest_edge_support <= 1.0
        )

    def observe(self, packet):
        self.clear()
        first, self._first = self._first, False
        frame = public_frame(packet, self.rig)
        arm = frame.arms[self.side]
        if self.estimator is None or not self.allow_rgb_estimate:
            raise ApertureUnavailable(
                "native state carries a command and has no measured jaw width"
            )
        val = self.estimator.estimate(arm.wrist_rgb)
        if not self._trusted(val):
            raise ApertureUnavailable("no confident RGB aperture estimate")
        sensors = self._sensors(frame, self.side, val)
        if first and self.allow_arm_selection and val.gap_m >= 0.070:
            other = "right" if self.side == "left" else "left"
            alternate = self.estimator.estimate(frame.arms[other].wrist_rgb)
            if self._trusted(alternate) and alternate.gap_m >= 0.070:
                sensors = self._offer(
                    frame, sensors, {self.side: val, other: alternate}
                )
        self.frame = frame
        self.last_estimate = val
        return sensors

    def _offer(self, frame, sensors, estimates):
        # Derive both previews from this one public packet. The private token
        # expires at the end of the first step, even when no choice is made.
        token = object()
        options = {
            side: {
                "base_m": WORK_FROM_SCENE @ (self.rig.bases[side] - self.rig.origin),
                "reach_m": float(self.rig.reach),
                "tcp_offset_m": float(self.rig.offset[0]),
                "sensors": self._sensors(frame, side, estimates[side]),
            }
            for side in SIDES
        }

        def select_arm(side):
            if self._selection is not token or self.frame is None:
                raise RuntimeError("arm selection expired")
            self.lock_arm()
            if not isinstance(side, str) or side not in SIDES:
                raise ValueError("invalid arm selection")
            self.side = side
            self.last_estimate = estimates[side]
            # A caller may have edited the previews. Return the original
            # public evidence independently of any such edits.
            return self._sensors(self.frame, side, self.last_estimate)

        self._selection = token
        return dict(
            sensors, active_arm=self.side, arm_options=options, select_arm=select_arm
        )

    def _sensors(self, frame, side, val):
        arm = frame.arms[side]
        pos, axes = self.rig.tcp(arm.pose_wxyz)

        def square(image, maps):
            return cv2.remap(
                image,
                *maps,
                cv2.INTER_LINEAR,
                borderMode=cv2.BORDER_CONSTANT,
                borderValue=(192, 192, 192),
            )

        return {
            "pos": pos,
            "quat": Rotation.from_matrix(axes).as_quat(),
            "opening": val.gap_m,
            "opening_source": val.source,
            "images": (
                square(frame.head_rgb, self.rig.head_map),
                square(arm.wrist_rgb, self.rig.wrist_map),
            ),
        }

    def action(self, osc):
        self.lock_arm()
        if self.frame is None:
            raise RuntimeError("fresh accepted observation required")
        frame, self.frame = self.frame, None
        cmd = vec(osc, 7)
        if np.max(abs(cmd)) > 1 or cmd[-1] not in (-1.0, 0.0, 1.0):
            raise ValueError("invalid normalized action")
        # Native absolute targets. A zero jaw command retains the prior drive value.
        out = {}
        for name, arm in frame.arms.items():
            target = arm.pose_wxyz.copy()
            drive = arm.gripper_command
            if name == self.side:
                pos, axes = self.rig.tcp(target)
                pos = pos + 0.05 * cmd[:3]
                axes = Rotation.from_rotvec(0.30 * cmd[3:6]).as_matrix() @ axes
                target = self.rig.link(pos, axes)
                if cmd[-1]:
                    drive = float(cmd[-1] < 0)
            if hasattr(self.rig, "bases"):
                guard_pose(target, self.rig.bases[name], self.rig.reach)
            out[name + "_ee_pose"] = target
            out[name + "_ee_joint_state"] = np.array([drive], dtype=float)
        return out
