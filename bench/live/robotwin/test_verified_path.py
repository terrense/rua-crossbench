"""The public adapter audits previous waypoints without task state."""

import numpy as np
import pytest

from .policy import ApertureUnavailable
from .test_recovery import controller, sample, seen


def command(dy):
    return [0, dy, 0, 0, 0, 0, 0]


def paired_bridge():
    b = controller([seen] + [None, None, seen, seen] * 2 + [None] * 7)
    b.observe(sample())
    b.action(command(0.36))
    for start in (0, 8):
        for delta, dy in [(17, 0), (17, -0.2), (8, 0), (8, 0.36)]:
            b.observe(sample((start + delta) / 1000))
            b.action(command(dy))
    return b


@pytest.mark.parametrize("dy", [-0.18, -0.1, 0.16, -0.16])
def test_only_exact_previous_waypoint_can_follow_retrace(dy):
    b = paired_bridge()
    for x, axis in [(33, 0), (33, -0.2), (24, -0.16)]:
        b.observe(sample(x / 1000))
        b.action(command(axis))
    b.observe(sample(0.016))
    if dy != -0.16:
        with pytest.raises(ApertureUnavailable):
            b.action(command(dy))
        return
    b.action(command(dy))
    assert b.recovery_audit == {"tick": 4, "osc": command(dy)}
    b.observe(sample(0.008))
    with pytest.raises(ApertureUnavailable):
        b.action(command(0.16))


def test_adapter_rejects_reversed_path_and_accumulated_travel():
    b = paired_bridge()
    for x, dy in [(-1, 0), (-1, 0.2), (8, 0.16)]:
        b.observe(sample(x / 1000))
        b.action(command(dy))
    b.observe(sample(0.016))
    with pytest.raises(ApertureUnavailable):
        b.action(command(-0.16))
    b = paired_bridge()
    for dy in (0, -0.2, -0.2, -0.2):
        b.observe(sample(0.033))
        b.action(command(dy))
    b.observe(sample(0.033))
    with pytest.raises(ApertureUnavailable):
        b.action(command(-0.2))


def test_controller_and_adapter_agree_after_repeated_losses():
    camera = pytest.importorskip("agent_harness.manipulation.visibility").CameraRecovery()
    gaps = [seen] + [None, None, seen, seen] * 2 + [None] * 4 + [seen, seen]
    b = controller(gaps)
    positions = [0, 17, 17, 8, 8, 25, 25, 16, 16, 33, 33, 24, 16, 8, 8]
    for i, x in enumerate(positions):
        s = b.observe(sample(x / 1000))
        osc = None
        if s["opening"] is None or camera.ticks:
            osc = camera.step(s, {"skill": "move", "stage": "move"})
            if osc is None:
                camera.clear()
        if osc is None:
            osc = np.asarray(command(0.36))
        camera.remember(s, osc)
        b.action(osc)
        if camera.ticks:
            assert b.recovery_audit == {"tick": camera.ticks, "osc": osc.tolist()}
        else:
            assert b.recovery_audit is None
        if i == 12:
            assert osc[1] == pytest.approx(-0.16)
    assert not camera.ticks
