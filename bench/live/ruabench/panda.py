"""Sensor and action conversion for one simulated Panda, independent of policy choice.

The caller supplies a public RUABench observation at each control tick. The
adapter has no simulator dependency, task registry, planner or success signal.
All mechanical dimensions are in metres. The nominal work plane passes
through the public mounting base. Its origin is 45 cm along the base X axis.
"""

from __future__ import annotations

from copy import deepcopy
from math import radians, tan

import cv2
import numpy as np
from agent_harness.manipulation import rig
from agent_harness.manipulation.ik import joint_target
from scipy.spatial.transform import Rotation

_NAMES = tuple(f"panda_joint{i}" for i in range(1, 8))
_PAD_CENTER = 0.1034
_WORK_ORIGIN = np.array([0.45, 0.0, 0.0])
# Fixed inter-joint transforms for the Franka Panda, prior to each Z rotation.
_TRANSLATIONS = np.array(
    [
        [0, 0, 0.333],
        [0, 0, 0],
        [0, -0.316, 0],
        [0.0825, 0, 0],
        [-0.0825, 0.384, 0],
        [0, 0, 0],
        [0.088, 0, 0],
    ]
)
_TWISTS = Rotation.from_euler(
    "x", np.array([0, -90, 90, 90, -90, 90, 90])[:, None], degrees=True
).as_matrix()
_LOWER = np.array([-2.8973, -1.7628, -2.8973, -3.0718, -2.8973, -0.0175, -2.8973])
_UPPER = np.array([2.8973, 1.7628, 2.8973, -0.0698, 2.8973, 3.7525, 2.8973])
# A float64 endpoint can exceed its actuator's float32 representation.
_LOWER = np.maximum(_LOWER, _LOWER.astype(np.float32))
_UPPER = np.minimum(_UPPER, _UPPER.astype(np.float32))
_MAX_RATE = np.array([1.8, 1.8, 1.8, 1.8, 2.0, 2.0, 2.0])


def _vector(value, n):
    array = np.asarray(value, dtype=float)
    if array.shape != (n,) or not np.isfinite(array).all():
        raise ValueError(f"expected {n} finite values")
    return array.copy()


def _rotation(wxyz):
    return Rotation.from_quat(np.roll(_vector(wxyz, 4), -1)).as_matrix()


def _wxyz(matrix):
    return np.roll(Rotation.from_matrix(matrix).as_quat(), 1).tolist()


def _camera(request, name, axes, base):
    meta = request["cameras"][name]
    if (
        meta.get("pose_convention", "opengl") != "opengl"
        or meta.get("pose_frame", "world") != "world"
    ):
        raise ValueError("expected a world-frame OpenGL camera")
    raw = np.asarray(request["frames"][name])
    if raw.ndim != 3 or raw.dtype != np.uint8 or raw.shape[2] not in (3, 4):
        raise ValueError("expected uint8 RGB or RGBA")
    height, width = raw.shape[:2]
    if (height, width) != (meta.get("height", height), meta.get("width", width)):
        raise ValueError("camera resolution mismatch")
    k = np.asarray(meta["intrinsic_matrix"], float)
    if (
        k.shape != (3, 3)
        or not np.isfinite(k).all()
        or min(k[0, 0], k[1, 1]) <= 0
        or not np.allclose(k[2], [0, 0, 1])
        or not np.allclose([k[0, 1], k[1, 0]], 0)
    ):
        raise ValueError("expected a rectified pinhole camera")
    pose = _vector(meta["pose"], 7)
    origin = axes.T @ (pose[:3] - base)
    rotation = axes.T @ _rotation(pose[3:])
    fx, fy = k[0, 0], k[1, 1]
    cx, cy = k[0, 2], k[1, 2]
    if not 0 < cx < width or not 0 < cy < height:
        raise ValueError("principal point outside camera frame")
    if name == "wrist":
        # Match the native RUA stereo model's fixed square 75-degree aperture.
        span = 2 * tan(radians(37.5))
    else:
        # A centered square inside both source axes. Exclude rays above the
        # work plane's horizon, where the existing desk projection is undefined.
        extent = min(cx / fx, (width - cx) / fx, cy / fy, (height - cy) / fy)
        slope = abs(rotation[2, 0]) + abs(rotation[2, 1])
        span = 2 * min(extent, 0.99 * rotation[2, 2] / max(slope, 1e-12))
        if span < 0.01 or origin[2] <= 0:
            raise ValueError("external view must face the work plane")
    # RUABench pixels are right/down. RUA's square array runs left/down.
    # Map pixel centres through the actual intrinsics without stretching.
    t = (0.5 - (np.arange(256) + 0.5) / 256) * span
    u, v = np.meshgrid(
        (cx + fx * t).astype(np.float32), (cy - fy * t).astype(np.float32)
    )
    square = cv2.remap(
        raw[..., :3],
        u,
        v,
        cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(192, 192, 192),
    )
    depth = None
    if (
        name == "external"
        and "depth_frames" in request
        and (request["depth_frames"] or {}).get(name) is not None
    ):
        if (
            ("depth_units" in request and request["depth_units"] != "m")
            or meta.get("depth_units", "m") != "m"
            or meta.get("depth_type", "distance_to_image_plane")
            != "distance_to_image_plane"
        ):
            raise ValueError("expected public optical-axis depth in metres")
        source = np.asarray(request["depth_frames"][name])
        if source.shape != (height, width) or source.dtype.kind != "f":
            raise ValueError(
                "expected a floating-point depth frame matching external RGB"
            )
        # Keep the exact RGB rays. Nearest sampling avoids blending foreground
        # with background or interpolating across the renderer's no-hit infinity.
        depth = cv2.remap(
            source.astype(np.float32, copy=False),
            u,
            v,
            cv2.INTER_NEAREST,
            borderMode=cv2.BORDER_CONSTANT,
            borderValue=0.0,
        )
        depth[~np.isfinite(depth) | (depth <= 0)] = 0.0
    return square, origin, rotation, float(span), depth


def _jacobian(q, tcp):
    """Base-frame geometric Jacobian evaluated about the measured pad centre."""
    spins = Rotation.from_euler("z", q[:, None]).as_matrix()
    frame = np.eye(3)
    origin = np.zeros(3)
    jac = np.empty((6, 7))
    for j in range(7):
        origin += frame @ _TRANSLATIONS[j]
        frame = frame @ _TWISTS[j] @ spins[j]
        axis = frame[:, 2]
        jac[:3, j] = np.cross(axis, tcp - origin)
        jac[3:, j] = axis
    return jac


class PandaAdapter:
    """One adapter per episode. Each reply requires a new public observation."""

    def __init__(self):
        self.instruction = ""
        self._calibration = None
        self._ready = False
        self._setpoint = None
        self._jaw = None

    @property
    def calibration(self):
        if self._calibration is None:
            raise RuntimeError("observe before using calibration")
        return deepcopy(self._calibration)

    def activate(self):
        """Activate this adapter's camera in the calling context, including new threads."""
        rig.configure_public(**self.calibration)

    def observe(self, request):
        """Return work-relative RUA sensors and optional external optical depth."""
        self._ready = False
        ((robot_id, robot),) = request["robots"].items()
        names = tuple(robot["joint_names"])
        if len(names) != 7 or set(names) != set(_NAMES):
            raise ValueError("expected seven Panda joints")
        q = _vector(robot["positions"], 7)[[names.index(name) for name in _NAMES]]
        state = robot["state"]
        maximum = float(state["gripper_max_width_m"])
        opening = float(state["finger_gap"])
        if not (0 < maximum <= 0.081 and -0.005 <= opening <= maximum + 0.005):
            raise ValueError("invalid jaw measurement")
        hz = float(request["control_hz"])
        if not np.isfinite(hz) or hz <= 0:
            raise ValueError("invalid control frequency")
        pose = robot["base_pose"]
        base = _vector(pose["position_m"], 3)
        axes = _rotation(pose["orientation_wxyz"])
        if not np.allclose(axes[:, 2], [0, 0, 1], atol=1e-4):
            raise ValueError("expected a level Panda base")
        hand = axes.T @ (_vector(state["hand_position"], 3) - base)
        orientation = axes.T @ _rotation(state["hand_quaternion"])
        tcp = hand + orientation[:, 2] * _PAD_CENTER
        front, eye, view, span, depth = _camera(request, "external", axes, base)
        wrist, mount, wrist_axes, _, _ = _camera(request, "wrist", axes, base)
        instruction = request["instruction"]
        if not isinstance(instruction, str):
            raise TypeError("public instruction must be text")
        self._calibration = {
            "origin": _WORK_ORIGIN.tolist(),
            "camera": eye.tolist(),
            "wxyz": _wxyz(view),
            "span": span,
            "wrist_offset": (orientation.T @ (mount - tcp)).tolist(),
            "wrist_wxyz": _wxyz(orientation.T @ wrist_axes),
        }
        self.activate()
        self._robot_id = robot_id
        self.instruction = instruction
        self._q, self._tcp, self._dt, self._maximum = q, tcp, 1.0 / hz, maximum
        if self._jaw is None:
            self._jaw = float(np.clip(opening, 0.0, maximum))
        self._ready = True
        sensors = rig.normalize(
            {
                "pos": tcp,
                "quat": Rotation.from_matrix(orientation).as_quat(),
                "opening": float(np.clip(opening, 0.0, maximum)),
                "images": (front, wrist),
            }
        )
        # Public finger_gap is a measured aperture, independent of the
        # commanded drive target. Keep the provenance after normalization.
        sensors["opening_source"] = "measured_gap"
        if depth is not None:
            sensors["depth_m"] = depth
        return sensors

    def action(self, osc):
        """Map bounded [dx,dy,dz,rx,ry,rz,jaw] to one native absolute joint tick.

        A zero jaw component preserves the last drive target. Motion is
        differential, using fresh measured joints and a damped least-squares
        inverse. Progress and termination remain with the caller's Arm.
        """
        if not self._ready:
            raise RuntimeError("a fresh observation is required")
        cmd = _vector(osc, 7)
        if np.max(np.abs(cmd)) > 1.0 or cmd[6] not in (-1.0, 0.0, 1.0):
            raise ValueError("invalid normalized OSC command")
        q = self._q.copy()
        if np.any(cmd[:6]):
            jac = _jacobian(q, self._tcp)
            delta = np.r_[0.05 * cmd[:3], 0.30 * cmd[3:6]]
            anchor = (
                np.clip(q, _LOWER, _UPPER) if self._setpoint is None else self._setpoint
            )
            q = joint_target(
                jac, delta, q, anchor, _MAX_RATE * self._dt, _LOWER, _UPPER
            )
        if cmd[6]:
            self._jaw = 0.0 if cmd[6] > 0 else self._maximum
        self._setpoint = np.clip(q, _LOWER, _UPPER)
        self._ready = False
        return {
            "actions": [
                {
                    "robot_id": self._robot_id,
                    "kind": "joint_abs",
                    "joint_names": list(_NAMES),
                    "values": self._setpoint.tolist(),
                    "duration_s": self._dt,
                    "gripper_width_m": self._jaw,
                }
            ]
        }

    def hold(self):
        """Consume the latest reading, preserving the current jaw drive."""
        return self.action(np.zeros(7))
