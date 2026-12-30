from types import SimpleNamespace

import numpy as np
import pytest

from .aperture import Estimate
from .policy import ApertureUnavailable, Bridge
from .test_policy import packet, rig


def controller(sequence):
    iterator = iter(sequence)
    estimator = SimpleNamespace(estimate=lambda _: next(iterator))
    setup = rig()
    setup.origin[2] = 0.4
    return Bridge(
        setup, "right", estimator=estimator,
        allow_rgb_estimate=True, allow_camera_recovery=True,
    )


def sample(offset=0):
    p = packet()
    p["state"]["right_ee_pose"][0] += offset
    p["vision"]["cam_right_wrist"]["extrinsics_matrix"][0, 3] -= offset
    return p


seen = Estimate(0.08, (0.04, 0.04))


def test_bridge_keeps_missing_gap_null_and_permits_only_verified_retrace():
    b = controller([seen, None, None, seen, seen])
    initial = b.observe(sample())
    assert initial["absolute_pose_servo"] is True
    b.action([0, 0.3, 0, 0, 0, 0, -1])
    for offset, dy in [(0.015, 0), (0.015, -0.2)]:
        s = b.observe(sample(offset))
        assert s["opening"] is None and s["opening_source"] == "occluded"
        out = b.action([0, dy, 0, 0, 0, 0, 0])
        assert out["right_ee_joint_state"] == pytest.approx([0.7])
        assert b.recovery_audit["osc"][1] == dy
    assert b.observe(sample(0.005))["opening"] == 0.08
    b.action(np.zeros(7))
    assert b.recovery_audit["tick"] == 3
    assert b.observe(sample(0.005))["opening"] == 0.08
    b.action([0, 0.3, 0, 0, 0, 0, -1])
    assert b.recovery_audit is None


@pytest.mark.parametrize("axis, value", [(6, 1), (6, -1), (2, -0.1), (1, 0.2), (5, -0.1)])
def test_reject_blind_jaw_and_unrelated_motion(axis, value):
    b = controller([seen, None, None])
    b.observe(sample())
    b.action(np.zeros(7))
    b.observe(sample(0.015))
    b.action(np.zeros(7))
    b.observe(sample(0.015))
    osc = np.zeros(7)
    osc[axis] = value
    with pytest.raises(ApertureUnavailable):
        b.action(osc)


def test_missing_view_with_possible_load_cannot_move():
    b = controller([Estimate(0.031, (0.015, 0.016)), None, None])
    b.observe(sample())
    b.action(np.zeros(7))
    b.observe(sample(0.015))
    b.action(np.zeros(7))
    b.observe(sample(0.015))
    with pytest.raises(ApertureUnavailable):
        b.action([0, -0.2, 0, 0, 0, 0, 0])
