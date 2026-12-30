"""Offline calibration checks. Synthetic controls are never sent to a robot."""

import os
from pathlib import Path

import numpy as np
import pytest
from scipy.spatial.transform import Rotation

from .interface import observe
from .pad_tcp import PadTCP, _inner_face
from .policy import TCP, TIP, WORK, AlohaRig, camera, quat, rot
from .test_head_view import _read_frame
from .test_policy import packet, rig


def _paired_response(reference, calibrated, frame, side):
    original = reference.prepare(frame, side)
    updated = calibrated.prepare(frame, side)
    first, second = reference.calibration(), calibrated.calibration()
    for key in ("origin", "camera", "wxyz", "wrist_wxyz", "span"):
        assert first[key] == second[key]
    for a, b in zip(original["images"], updated["images"], strict=True):
        np.testing.assert_array_equal(a, b)
    np.testing.assert_array_equal(original["quat"], updated["quat"])
    pose = getattr(frame, side).ee_pose_wxyz
    np.testing.assert_allclose(
        updated["pos"] - original["pos"],
        WORK @ rot(pose[3:]) @ (calibrated.tcp_offset - TIP),
        atol=1e-10,
    )
    eye, axes = camera(getattr(frame, side + "_wrist"))
    orientation = Rotation.from_quat(updated["quat"]).as_matrix()
    np.testing.assert_allclose(
        updated["pos"] + orientation @ second["wrist_offset"],
        WORK @ (eye - calibrated.origin),
        atol=1e-6,
    )
    np.testing.assert_allclose(
        orientation @ rot(second["wrist_wxyz"]), WORK @ axes, atol=1e-6
    )
    for cmd in (
        np.array([0.1, -0.15, 0.05, 0, 0, 0, 0]),
        np.array([0, 0, 0, 0.3, -0.1, 0.15, 0]),
        np.array([0.1, -0.15, 0.05, 0.3, -0.1, 0.15, 0]),
    ):
        for arm, data in ((reference, original), (calibrated, updated)):
            target = arm.flange_target(pose, cmd)
            result = WORK @ (target[:3] + rot(target[3:]) @ arm.tcp_offset - arm.origin)
            np.testing.assert_allclose(result, data["pos"] + 0.05 * cmd[:3], atol=1e-10)
            np.testing.assert_allclose(
                WORK @ rot(target[3:]) @ TCP,
                Rotation.from_rotvec(0.3 * cmd[3:6]).as_matrix() @ orientation,
                atol=1e-10,
            )


@pytest.mark.parametrize("side", ["left", "right"])
def test_flange_response_and_wrist_pose_are_consistent(side):
    reference, updated = rig(), rig()
    updated.tcp_offset = np.array([0.15, 0, 0])
    _paired_response(reference, updated, observe(packet()), side)


def test_contact_face_must_straddle_the_axis_beyond_the_reference():
    axis = np.array([0.0, 1.0, 0.0])
    points = np.array([[x, 0, z] for x in (0.10, 0.14, 0.16) for z in (-0.008, 0.008)])
    assert _inner_face(points, axis, 0.12) == (0.14, 0.16)
    with pytest.raises(ValueError):
        _inner_face(points + [0, 0, 0.05], axis, 0.12)
    with pytest.raises(ValueError):
        _inner_face(points + [0, 0.1, 0], axis, 0.12)


def test_rotation_arc_can_cross_surface_with_both_endpoints_clear():
    pad = PadTCP(np.array([0.15, 0, 0]), np.array([[0.16, 0, 0]]), 0.16)
    start, end = Rotation.from_euler(
        "y", np.pi / 2 + np.array([[-0.12], [0.12]])
    ).as_matrix()
    p = np.array([0, 0, 0.1595])
    assert all(p[2] + (r @ pad.envelope[0])[2] > 0 for r in [start, end])
    with pytest.raises(ValueError, match="work surface"):
        pad.guard(p, p, start, end, 0.24, 0)
    raised = p + [0, 0, 0.01]
    pad.guard(raised, raised, start, end, 0.24, 0)


def test_boolean_opt_in():
    with pytest.raises(ValueError, match="boolean"):
        AlohaRig(".", use_pad_tcp="false")


@pytest.fixture
def native():
    root = os.getenv("ROBOTWIN_ROOT")
    if not root:
        pytest.skip("set ROBOTWIN_ROOT to test published ALOHA meshes")
    return AlohaRig(root), AlohaRig(root, use_pad_tcp=True)


def test_published_pad_depth_and_table_clearance(native):
    original, updated = native
    assert original.pad_tcp is None
    np.testing.assert_allclose(original.tcp_offset, [0.12, 0, 0])
    np.testing.assert_allclose(updated.tcp_offset, [0.14807, 0, 0], atol=1e-6)
    envelope = updated.pad_tcp.envelope
    assert envelope[:, 0].max() == pytest.approx(0.15557, abs=1e-6)
    down = Rotation.from_euler("y", np.pi / 2).as_matrix()
    for arm in native:
        position = arm.origin + [0, 0, 0.05] - down @ arm.tcp_offset
        pose = np.r_[position, quat(down)]
        for height in (0.021, 0.030):
            cmd = np.array([0, 0, (height - 0.05) / 0.05, 0, 0, 0, 0])
            target = arm.flange_target(pose, cmd)
            clearance = target[2] + (envelope @ down[2]).min() - arm.origin[2]
            if arm is original:
                assert clearance < 0
            else:
                assert clearance == pytest.approx(height - 0.0075, abs=1e-6)
    with pytest.raises(ValueError, match="work surface"):
        updated.flange_target(pose, np.array([0, 0, -1, 0, 0, 0, 0]))


def test_fail_closed_on_mesh_scale_or_axis_change(native):
    original, _ = native
    joint = original.urdf.find(f"joint[@name='{original.jaws['left'][0]}']")
    link = joint.find("child").get("link")
    mesh = original.urdf.find(f"link[@name='{link}']/collision/geometry/mesh")
    mesh.set("scale", "0.001 0.001 0.001")
    with pytest.raises(ValueError, match="collision transform"):
        PadTCP.calibrate(original, TIP[0])
    del mesh.attrib["scale"]
    joint.find("axis").set("xyz", "0 -1 0")
    with pytest.raises(ValueError, match="finger motion"):
        PadTCP.calibrate(original, TIP[0])


def test_replay_public_flange_poses(native):
    folders = os.getenv("ROBOTWIN_PUBLIC_FRAMES")
    if not folders:
        pytest.skip("set ROBOTWIN_PUBLIC_FRAMES for paired RGB and pose replay")
    for folder in folders.split(os.pathsep):
        files = sorted(Path(folder).glob("[0-9]*.json"))
        assert files
        for path in files:
            frame, side = _read_frame(path)
            _paired_response(*native, frame, side)
