"""RoboCasa365 Gym -> RUA Session, for the stock PandaOmron camera rig.

Requires the default fixed camera mounts. Gym already flips image rows. RUA
also reverses columns, and consumes the hand-body quaternion in xyzw order.
No access to an environment, a task ID, an episode seed or the evaluator.
"""

import numpy as np
from agent_harness.manipulation import rig
from agent_harness.manipulation.session import Session


def _vector(raw, size):
    a = np.asarray(raw)
    if a.shape != (size,) or a.dtype.kind not in "fiu" or not np.isfinite(a).all():
        raise ValueError(f"expected {size} finite numbers")
    return a.astype(float)


def _image(frame):
    if (
        not isinstance(frame, np.ndarray)
        or frame.dtype != np.uint8
        or frame.shape != (256, 256, 3)
    ):
        raise ValueError("expected 256 x 256 RGB8")
    return frame[:, ::-1].copy()


class CasaAdapter:
    # Stock PandaGripper.init_qpos is (+0.020833, -0.020833) m.
    RESET_GAP = 2 * 0.020833

    def __init__(self, *, origin=(0.45, 0.0, 0.0), from_reset=False):
        # A nominal work surface at the mobile support height. This is an
        # explicit robot-centred prior, not a measured kitchen countertop.
        self.origin = _vector(origin, 3).tolist()
        self.instruction = None
        self._drive = None
        self._first_reset = from_reset
        self._reset_hold = False
        self._pulse = None
        self._ready = False

    def observe(self, obs):
        self._ready = False
        instruction = obs["annotation.human.task_description"]
        if not isinstance(instruction, str) or not instruction.strip():
            raise ValueError("missing public instruction")
        if self.instruction is not None and self.instruction != instruction:
            raise ValueError("initialize a new adapter at reset")
        fingers = _vector(obs["state.gripper_qpos"], 2)
        gap = float(fingers[0] - fingers[1])
        if not -0.005 <= gap <= 0.085:
            raise ValueError("out-of-range Panda aperture")
        pos = _vector(obs["state.end_effector_position_relative"], 3)
        quat = _vector(obs["state.end_effector_rotation_relative"], 4)
        norm = np.linalg.norm(quat)
        if abs(norm - 1.0) > 0.001:
            raise ValueError("expected unit hand-body quaternion")
        images = (
            _image(obs["video.robot0_agentview_left"]),
            _image(obs["video.robot0_eye_in_hand"]),
        )
        # Camera mounts from RoboCasa camera_utils.CAM_CONFIGS. Panda's grip
        # site is 97 mm ahead of the hand body, whose camera retains 75° FOV.
        rig.configure_public(
            origin=self.origin,
            camera=(-0.5, 0.35, 1.05),
            wxyz=(0.55623853, 0.29935253, -0.37678665, -0.6775092),
            span=2 * np.tan(np.deg2rad(30)),
            wrist_offset=(0.05, 0, -0.097),
            wrist_wxyz=(0, 0.707107, 0.707107, 0),
        )
        self.instruction = instruction
        self._gap = gap
        if self._first_reset:
            self._reset_hold = abs(gap - self.RESET_GAP) <= 0.003
            self._first_reset = False
        if self._drive is None and not self._reset_hold and (gap >= 0.070 or gap <= 0.005):
            self._drive = float(gap <= 0.005)
        self._ready = True
        return rig.normalize(
            {
                "pos": pos,
                "quat": quat / norm,
                "opening": float(np.clip(gap, 0, 0.080)),
                "images": images,
            }
        )

    def action(self, osc):
        if not self._ready:
            raise RuntimeError("one public observation is required per action")
        cmd = _vector(osc, 7)
        if np.max(abs(cmd)) > 1 or cmd[-1] not in (-1, 0, 1):
            raise ValueError("expected bounded OSC with a discrete jaw command")
        if cmd[-1]:
            self._drive = float(cmd[-1] > 0)
            self._reset_hold = False
            self._pulse = None
        drive = self._drive
        if self._reset_hold:
            # Gym thresholds every request to +/-1. At the documented neutral
            # reset the native finger reference integrates by 0.2 per tick.
            # Approximate hold with opposite pairs, starting toward the reset
            # gap. A single unpaired pulse is possible before the next action.
            if self._pulse is None:
                drive = float(self._gap > self.RESET_GAP)
                self._pulse = drive
            else:
                drive = 1.0 - self._pulse
                self._pulse = None
        if drive is None:
            raise ValueError("unknown initial binary jaw drive")
        self._ready = False
        # The stock hybrid controller uses base-relative OSC deltas. The
        # gripper is binary, including on holds. Keep mobile base and torso idle.
        return {
            "action.end_effector_position": cmd[:3].astype(np.float32),
            "action.end_effector_rotation": cmd[3:6].astype(np.float32),
            "action.gripper_close": np.array([drive], dtype=np.float32),
            "action.base_motion": np.zeros(4, dtype=np.float32),
            "action.control_mode": np.zeros(1, dtype=np.float32),
        }


class Policy:
    """Create once for each environment reset. Caller owns scoring and limits."""

    def __init__(self, horizon, *, directory):
        self.adapter = CasaAdapter(from_reset=True)
        self.session = None
        self.horizon = horizon
        self.directory = directory
        self.closed = False

    def step(self, observation):
        if self.closed:
            raise RuntimeError("episode closed")
        sensors = self.adapter.observe(observation)
        if self.session is None:
            self.session = Session(
                instruction=self.adapter.instruction,
                horizon=self.horizon,
                directory=self.directory,
            )
        osc = self.session.step(sensors)
        if osc is None:
            self.close()
            return None
        return self.adapter.action(osc)

    def close(self):
        if not self.closed:
            self.closed = True
            if self.session is not None:
                self.session.close()
