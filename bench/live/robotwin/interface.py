"""Detached public fields for the RoboTwin XPolicyLab interface."""

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class View:
    rgb: np.ndarray
    intrinsic: np.ndarray | None
    camera_from_world: np.ndarray | None


@dataclass(frozen=True)
class Arm:
    ee_pose_wxyz: np.ndarray
    joint_command: np.ndarray
    gripper_command: float


@dataclass(frozen=True)
class Observation:
    instruction: str
    head: View
    left_wrist: View
    right_wrist: View
    left: Arm
    right: Arm


def _real(value):
    x = np.asarray(value)
    if x.dtype.kind not in "fiu" or not np.isfinite(x).all():
        raise ValueError("expected finite real values")
    return x.astype(float, copy=True)


def _pose(value):
    pose = _real(value)
    if pose.shape != (7,) or not np.isclose(np.linalg.norm(pose[3:]), 1, atol=1e-4):
        raise ValueError("expected XYZ and a unit WXYZ quaternion")
    return pose


def _grip(value):
    x = _real(value)
    if x.shape not in ((), (1,)) or not 0 <= x.item() <= 1:
        raise ValueError("expected one gripper command in [0, 1]")
    return float(x.item())


def _arm(state, side):
    joints = _real(state[f"{side}_arm_joint_state"])
    if joints.ndim != 1 or not joints.size:
        raise ValueError("expected a nonempty arm command vector")
    return Arm(
        _pose(state[f"{side}_ee_pose"]),
        joints,
        _grip(state[f"{side}_ee_joint_state"]),
    )


def _view(source):
    rgb = np.asarray(source["color"])
    if rgb.dtype != np.uint8 or rgb.ndim != 3 or rgb.shape[2] != 3 or not rgb.size:
        raise ValueError("expected decoded HWC uint8 RGB")
    k, extrinsic = source.get("intrinsic_matrix"), source.get("extrinsics_matrix")
    if k is not None:
        k = _real(k)
        if k.shape != (3, 3) or min(k[0, 0], k[1, 1]) <= 0:
            raise ValueError("invalid camera intrinsics")
    if extrinsic is not None:
        extrinsic = _real(extrinsic)
        if extrinsic.shape not in ((3, 4), (4, 4)):
            raise ValueError("invalid camera extrinsics")
    return View(rgb.copy(), k, extrinsic)


def observe(packet):
    """Consume one decoded XPolicyLab frame. Ignore evaluator metadata."""
    instruction = packet["instruction"]
    if not isinstance(instruction, str) or not instruction.strip():
        raise ValueError("a public language instruction is required")
    vision, state = packet["vision"], packet["state"]
    return Observation(
        instruction,
        _view(vision["cam_head"]),
        _view(vision["cam_left_wrist"]),
        _view(vision["cam_right_wrist"]),
        _arm(state, "left"),
        _arm(state, "right"),
    )


def command(observation, *, mode, left, left_grip, right, right_grip):
    """Build one complete, absolute two-arm command. Never fill a missing arm."""
    if mode not in ("joint", "ee"):
        raise ValueError("expected joint or ee control")
    message = {"action_type": mode}
    for side, reference, target, grip in (
        ("left", observation.left, left, left_grip),
        ("right", observation.right, right, right_grip),
    ):
        if mode == "joint":
            q = _real(target)
            if q.shape != reference.joint_command.shape:
                raise ValueError(f"unexpected {side} arm width")
            message[f"{side}_arm_joint_state"] = q
        else:
            message[f"{side}_ee_pose"] = _pose(target)
        message[f"{side}_ee_joint_state"] = np.array([_grip(grip)])
    return message


def observe_native(raw, *, instruction):
    """Use the installed official converter without passing the task environment."""
    from scripts.eval_policy_xpolicylab import robotwin_obs_to_xpolicylab

    if not isinstance(instruction, str) or not instruction.strip():
        raise ValueError("a public language instruction is required")
    return observe(robotwin_obs_to_xpolicylab(raw, instruction=instruction))


def native_control(observation, **targets):
    """Return (flat controls, type) for a single native take_action invocation."""
    from scripts.eval_policy_xpolicylab import xpolicylab_action_to_robotwin

    message = command(observation, **targets)
    mode = message["action_type"]
    flat, kind = xpolicylab_action_to_robotwin(message, action_type=mode)
    width = (
        16
        if mode == "ee"
        else 2
        + sum(arm.joint_command.size for arm in (observation.left, observation.right))
    )
    if kind != ("qpos" if mode == "joint" else "ee") or flat.shape != (width,):
        raise ValueError("unexpected native action layout")
    if not np.isfinite(flat).all():
        raise ValueError("non-finite native action")
    return flat.copy(), kind
