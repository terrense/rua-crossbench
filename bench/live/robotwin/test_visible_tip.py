"""Reprojection tests with independent pinhole images, no simulator state."""

from itertools import product
from types import SimpleNamespace
from xml.etree import ElementTree as ET

import numpy as np
import pytest

from .aperture import _camera_box, distances, fit
from .interface import View


def scene(*positions):
    """A tapered tip translating behind a fixed camera housing."""
    intrinsics = np.array([[250, 0, 64], [0, 250, 64], [0, 0, 1]], dtype=float)
    tip = np.array([[0, -0.16, 1], [-0.075, 0.12, 1], [0.075, 0.12, 1]])
    travel = np.linspace(-0.12, 0.12, 97)
    sweep = tip[None] + travel[:, None, None] * np.array([1, 0, 0])
    box = np.array(list(product([-0.14, 0.14], [-0.03, 0.12], [0.5, 0.6])))
    rgb = np.zeros((128, 128, 3), dtype=np.uint8)
    y, x = np.indices(rgb.shape[:2])
    for index in positions:
        center = 64 + travel[index] * 250
        rgb[np.abs(x - center) < (y - 24) * (0.075 / 0.28)] = 255
    rgb[49:] = 50
    return View(rgb, intrinsics, np.eye(4)), sweep, box


@pytest.mark.parametrize("index", [22, 48, 78])
def test_partial_contour_measures_current_displacement(index):
    view, sweep, box = scene(index)
    dist = distances(view)
    assert fit(view, dist, sweep) is None
    assert fit(view, dist, sweep, housing=box) == pytest.approx(index, abs=1)


@pytest.mark.parametrize("positions", [(), (22, 78)])
def test_empty_or_two_competing_silhouettes_abstain(positions):
    view, sweep, box = scene(*positions)
    assert fit(view, distances(view), sweep, housing=box) is None


def test_occlusion_requires_real_depth_separation_and_visible_area():
    view, sweep, box = scene(48)
    dist = distances(view)
    for invalid in (
        box * 2,  # Same projection, behind the tip
        box * -1,  # Behind the head camera
        box + [1, 0, 0],  # Outside the image
        box - [0, 0.11, 0],  # Hides the tip apex
    ):
        assert fit(view, dist, sweep, housing=invalid) is None


def test_housing_uses_both_transforms_and_requires_common_wrist_parent():
    urdf = ET.fromstring(
        """
        <robot>
          <joint name="left_camera_joint" type="fixed">
            <parent link="wrist"/><child link="left_camera"/>
            <origin xyz="0.1 0.2 0.3" rpy="0 0 1.5707963267948966"/>
          </joint>
          <link name="left_camera">
            <collision>
              <origin xyz="0 0.03 0"/>
              <geometry><box size="0.02 0.08 0.04"/></geometry>
            </collision>
          </link>
          <joint name="a"><parent link="wrist"/></joint>
          <joint name="b"><parent link="wrist"/></joint>
        </robot>
        """
    )
    rig = SimpleNamespace(urdf=urdf, jaws={"left": ("a", "b")})
    box = _camera_box(rig, "left")
    np.testing.assert_allclose(box.mean(axis=0), [0.07, 0.2, 0.3])
    np.testing.assert_allclose(np.ptp(box, axis=0), [0.08, 0.02, 0.04])
    urdf.find("joint[@name='b']/parent").set("link", "other")
    assert _camera_box(rig, "left") is None
