"""CPU transport tests. The optional native check imports the official converters."""

import os
from dataclasses import fields

import numpy as np
import pytest

from .interface import command, native_control, observe, observe_native


def frame():
    state = {}
    for side, n in (("left", 6), ("right", 7)):
        state[f"{side}_ee_pose"] = [0.2, 0.1, 0.7, 1, 0, 0, 0]
        state[f"{side}_arm_joint_state"] = np.arange(n) / 10
        state[f"{side}_ee_joint_state"] = np.array([0.7])
    cameras = {}
    for index, name in enumerate(("cam_head", "cam_left_wrist", "cam_right_wrist")):
        cameras[name] = {
            "color": np.full((8, 10, 3), index, dtype=np.uint8),
            "depth": object(),
            "intrinsic_matrix": np.eye(3),
            "extrinsics_matrix": np.eye(4),
        }
    return {
        "instruction": "Use both hands.",
        "vision": cameras,
        "state": state,
        "task_name": object(),
        "seed": object(),
        "success": object(),
    }


def test_public_copies_and_roles():
    raw = frame()
    item = observe(raw)
    assert {f.name for f in fields(item)} == {
        "instruction",
        "head",
        "left_wrist",
        "right_wrist",
        "left",
        "right",
    }
    assert {f.name for f in fields(item.left)} == {
        "ee_pose_wxyz",
        "joint_command",
        "gripper_command",
    }
    assert [v.rgb[0, 0, 0] for v in (item.head, item.left_wrist, item.right_wrist)] == [
        0,
        1,
        2,
    ]
    assert item.left.gripper_command == 0.7
    assert not hasattr(item.head, "depth")
    raw["vision"]["cam_head"]["color"].fill(255)
    raw["state"]["left_arm_joint_state"].fill(42)
    assert not item.head.rgb.any() and item.left.joint_command[0] == 0


def targets(item, mode):
    attr = "joint_command" if mode == "joint" else "ee_pose_wxyz"
    return {
        "mode": mode,
        "left": getattr(item.left, attr),
        "right": getattr(item.right, attr),
        "left_grip": 0.25,
        "right_grip": 0.75,
    }


@pytest.mark.parametrize("mode", ["joint", "ee"])
def test_complete_commands(mode):
    item = observe(frame())
    controls = targets(item, mode)
    payload = command(item, **controls)
    suffix = "arm_joint_state" if mode == "joint" else "ee_pose"
    assert payload["action_type"] == mode
    for side in ("left", "right"):
        np.testing.assert_array_equal(payload[f"{side}_{suffix}"], controls[side])
        np.testing.assert_array_equal(
            payload[f"{side}_ee_joint_state"], [controls[f"{side}_grip"]]
        )
    del controls["left"]
    with pytest.raises(TypeError):
        command(item, **controls)


@pytest.mark.parametrize(
    "mode,key,value",
    [
        ("ee", "left", [0] * 7),
        ("ee", "right", [0] * 6),
        ("joint", "right", [0] * 6),
        ("joint", "left", [float("nan")] * 6),
        ("joint", "left_grip", -0.1),
        ("ee", "right_grip", 1.01),
        ("ee", "right_grip", [1, 0]),
        ("joint", "mode", "osc"),
    ],
)
def test_reject_malformed_commands(mode, key, value):
    item = observe(frame())
    controls = targets(item, mode)
    controls[key] = value
    with pytest.raises(ValueError):
        command(item, **controls)


def test_no_missing_camera_or_telemetry_fallback():
    raw = frame()
    del raw["state"]["left_ee_pose"]
    with pytest.raises(KeyError):
        observe(raw)
    raw = frame()
    raw["vision"]["cam_right_wrist"]["color"] = np.zeros((8, 10, 4))
    with pytest.raises(ValueError):
        observe(raw)


@pytest.mark.skipif(
    os.getenv("RUN_ROBOTWIN_CONVERTERS") != "1", reason="needs native RoboTwin"
)
def test_official_converters():
    example = frame()
    raw = {
        "observation": {
            name: {"rgb": camera["color"]}
            for name, camera in zip(
                ("head_camera", "left_camera", "right_camera"),
                example["vision"].values(),
                strict=True,
            )
        },
        "endpose": {},
        "joint_action": {},
    }
    for side in ("left", "right"):
        raw["endpose"][f"{side}_endpose"] = example["state"][f"{side}_ee_pose"]
        raw["joint_action"][f"{side}_arm"] = example["state"][f"{side}_arm_joint_state"]
        raw["joint_action"][f"{side}_gripper"] = 0.7
    obs = observe_native(raw, instruction=example["instruction"])
    for mode in ("ee", "joint"):
        values = targets(obs, mode)
        flat, kind = native_control(obs, **values)
        assert kind == ("qpos" if mode == "joint" else "ee")
        np.testing.assert_allclose(
            flat, np.r_[values["left"], 0.25, values["right"], 0.75]
        )
