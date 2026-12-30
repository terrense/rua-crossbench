"""The X5 selects one arm on the first public frame of a Session."""

import json
from types import SimpleNamespace

import numpy as np
import pytest

from bench.live.xpolicy.bridge import Endpoint

from .aperture import VisualOpening
from .interface import SIDES, WORK_FROM_SCENE, ApertureUnavailable, Bridge
from .policy import Policy
from .test_interface import packet, synthetic_rig

SENSOR_KEYS = {"pos", "quat", "images", "opening", "opening_source"}


def rig():
    x5 = synthetic_rig()
    x5.bases = {
        "left": np.array([-0.3, -0.3, 0.75]),
        "right": np.array([0.3, -0.3, 0.75]),
    }
    x5.reach = 0.82
    return x5


def sample():
    src = packet()
    src["state"]["left_ee_joint_state"][:] = 0.1
    src["state"]["right_ee_joint_state"][:] = 0.7
    for side, value in zip(SIDES, (21, 42), strict=True):
        src["vision"]["cam_" + side + "_wrist"]["color"][:] = value
    return src


def opening(gap, support=0.9, source="wrist_rgb_estimate"):
    return VisualOpening(gap, (gap / 2, gap / 2), support, source)


class Wrists:
    def __init__(self):
        self.values = {21: opening(0.070), 42: opening(0.088)}
        self.calls = []

    def estimate(self, rgb):
        code = int(rgb[0, 0, 0])
        self.calls.append(code)
        return self.values[code]


def policy(side, step, log):
    return Policy(
        rig=rig(),
        side=side,
        estimator=Wrists(),
        allow_rgb_estimate=True,
        allow_arm_selection=True,
        horizon=3,
        session_factory=lambda **_: SimpleNamespace(
            step=step, log=log, close=lambda: None
        ),
        configure_public=lambda **_: None,
    )


@pytest.mark.parametrize("initial,chosen", [("left", "right"), ("right", "left")])
def test_selection_switches_feedback_action_and_audit(tmp_path, initial, chosen):
    src = sample()
    chosen_gap = {"left": 0.070, "right": 0.088}[chosen]
    observed, adapters, callbacks = [], [], []

    def step(s):
        if not observed:
            assert s["active_arm"] == initial
            assert set(s["arm_options"]) == set(SIDES)
            for name, option in s["arm_options"].items():
                assert set(option) == {"base_m", "reach_m", "tcp_offset_m", "sensors"}
                assert set(option["sensors"]) == SENSOR_KEYS
                base = p.rig.bases[name]
                np.testing.assert_allclose(
                    option["base_m"], WORK_FROM_SCENE @ (base - p.rig.origin)
                )
                assert option["reach_m"] == p.rig.reach
                assert option["tcp_offset_m"] == 0.145
                pos, _ = p.rig.tcp(src["state"][name + "_ee_pose"])
                np.testing.assert_allclose(option["sensors"]["pos"], pos)
            callbacks.append(s["select_arm"])
            # Mutated previews cannot become feedback.
            s["arm_options"][chosen]["sensors"]["opening"] = 0.001
            s = callbacks[0](chosen)
            assert p.bridge.side == chosen
            assert p.bridge.last_estimate.gap_m == chosen_gap
            with pytest.raises(RuntimeError):
                callbacks[0](initial)
        assert set(s) == SENSOR_KEYS
        assert s["opening"] == chosen_gap
        observed.append(s)
        return np.array([0.1, 0, 0, 0, 0, 0, 1])

    p = policy(initial, step, lambda _, **data: adapters.append(data))
    endpoint = Endpoint(p, tmp_path / "audit.jsonl")
    endpoint.reset()
    for _ in range(2):
        out = endpoint.get_action(src)
        for suffix in ("_ee_pose", "_ee_joint_state"):
            key = initial + suffix
            np.testing.assert_array_equal(out[key], src["state"][key])
        assert out[chosen + "_ee_joint_state"][0] == 0
        pos, _ = p.rig.tcp(out[chosen + "_ee_pose"])
        np.testing.assert_allclose(pos, observed[-1]["pos"] + [0.005, 0, 0])
    assert len(p.bridge.estimator.calls) == 3
    assert adapters[0]["active_arm"] == initial
    endpoint.close()
    endpoint.reset()
    assert p.bridge.side == initial and p.bridge.last_estimate is None
    rows = [json.loads(s) for s in (tmp_path / "audit.jsonl").read_text().splitlines()]
    assert [e["active_arm"] for e in rows] == [initial, chosen, chosen, chosen, initial]
    assert [e["estimated_gap_m"] for e in rows[1:3]] == [chosen_gap, chosen_gap]
    with pytest.raises(RuntimeError):
        callbacks[0](chosen)


@pytest.mark.parametrize(
    "other",
    [
        None,
        opening(0.0699),
        opening(0.091),
        opening(float("nan")),
        opening(0.08, 0.41),
        opening(0.08, source="command"),
    ],
)
def test_invalid_other_side_never_offered_even_if_next_frame_clears(other):
    wrist = Wrists()
    wrist.values[42] = other
    bridge = Bridge(
        rig(),
        "left",
        estimator=wrist,
        allow_rgb_estimate=True,
        allow_arm_selection=True,
    )
    assert set(bridge.observe(sample())) == SENSOR_KEYS
    bridge.action(np.zeros(7))
    wrist.values[42] = opening(0.080)
    assert set(bridge.observe(sample())) == SENSOR_KEYS
    assert wrist.calls == [21, 42, 21]


def test_default_or_nonempty_active_arm_never_checks_alternate():
    for enabled in (False, True):
        wrist = Wrists()
        if enabled:
            wrist.values[21] = opening(0.040)
        bridge = Bridge(
            rig(),
            "left",
            estimator=wrist,
            allow_rgb_estimate=True,
            allow_arm_selection=enabled,
        )
        assert set(bridge.observe(sample())) == SENSOR_KEYS
        assert wrist.calls == [21]
        wrist.values[21] = None
        bridge.reset_episode()
        with pytest.raises(ApertureUnavailable):
            bridge.observe(sample())
        assert wrist.calls == [21, 21]


def test_unused_callback_expires_even_if_reused_on_next_first_frame():
    callbacks = []

    def step(s):
        if callbacks:
            with pytest.raises(RuntimeError):
                callbacks[0]("right")
        callbacks.append(s["select_arm"])
        return np.zeros(7)

    p = policy("left", step, lambda *args, **kwargs: None)
    for _ in range(2):
        p.reset()
        p.get_action(sample())
        with pytest.raises(RuntimeError):
            callbacks[-1]("right")
        assert p.bridge.side == "left"


def test_explicit_opt_in_and_bad_choice():
    with pytest.raises(TypeError):
        Bridge(rig(), "left", allow_rgb_estimate=True, allow_arm_selection="false")
    with pytest.raises(ValueError):
        Bridge(rig(), "left", allow_arm_selection=True)
    bridge = Bridge(
        rig(),
        "left",
        estimator=Wrists(),
        allow_rgb_estimate=True,
        allow_arm_selection=True,
    )
    choose = bridge.observe(sample())["select_arm"]
    with pytest.raises(ValueError):
        choose("both")
    with pytest.raises(RuntimeError):
        choose("right")
    assert bridge.side == "left"
