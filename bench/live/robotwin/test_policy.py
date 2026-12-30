import json
import os
from types import SimpleNamespace

import numpy as np
import pytest

from bench.live.xpolicy.bridge import Endpoint, SessionPolicy

from .aperture import Aperture, Estimate
from .policy import AlohaRig, ApertureUnavailable, Bridge
from .test_interface import frame


def rig():
    r = AlohaRig.__new__(AlohaRig)
    r.origin = np.zeros(3)
    r.mounts = {
        side: (np.zeros(3), np.diag([1.0, -1.0, -1.0])) for side in ("left", "right")
    }
    r.base = np.zeros(3)
    r.reach = {"left": 1.0, "right": 1.0}
    return r


def packet():
    row = frame()
    for cam in row["vision"].values():
        cam["extrinsics_matrix"][:3, 3] = [-0.2, -0.1, -0.7]
        cam["intrinsic_matrix"] = np.array([[6.0, 0, 5], [0, 6.0, 4], [0, 0, 1.0]])
    return row


def bridge(side):
    estimator = SimpleNamespace(estimate=lambda _: Estimate(0.04, (0.02, 0.02)))
    return Bridge(rig(), side, estimator=estimator, allow_rgb_estimate=True)


@pytest.mark.parametrize("active,passive", [("left", "right"), ("right", "left")])
def test_dual_action_and_workspace_guard(active, passive):
    b = bridge(active)
    p = packet()
    s = b.observe(p)
    assert s["opening"] == 0.04 and s["images"][0].shape == (256, 256, 3)
    out = b.action([0.2, 0, 0, 0, 0, 0, 1])
    np.testing.assert_array_equal(
        out[passive + "_ee_pose"], p["state"][passive + "_ee_pose"]
    )
    assert out[passive + "_ee_joint_state"][0] == 0.7
    assert out[active + "_ee_joint_state"][0] == 0
    np.testing.assert_allclose(out[active + "_ee_pose"][:3], [0.2, 0.09, 0.7])
    with pytest.raises(RuntimeError):
        b.action(np.zeros(7))
    p["state"][passive + "_ee_pose"][0] = 200
    with pytest.raises(ValueError):
        b.observe(p)


def test_refuse_unverified_gap_or_bad_camera():
    with pytest.raises(ApertureUnavailable):
        Bridge(rig(), "left").observe(packet())
    p = packet()
    p["vision"]["cam_left_wrist"]["extrinsics_matrix"][0, 3] = 4
    with pytest.raises(ValueError):
        bridge("left").observe(p)


def probing_bridge(estimator=None):
    r = rig()
    r.observation_target = lambda frame, side, pads, pos: pos + [0.0, -0.1, 0.0]
    r.origin[2] = 0.4
    return Bridge(
        r,
        "right",
        estimator=estimator or SimpleNamespace(estimate=lambda _: None, pads=()),
        allow_rgb_estimate=True,
        allow_unobserved_start=True,
    )


def test_unobserved_start_never_turns_a_setpoint_into_a_measurement():
    p = packet()
    seen = Estimate(0.04, (0.02, 0.02))
    readings = iter([None, None, seen, seen, None, seen, seen, None, None])
    b = probing_bridge(SimpleNamespace(estimate=lambda _: next(readings), pads=()))
    s = b.observe(p)
    assert s["opening"] is None and s["opening_source"] == "unobserved"
    goal = s["observation_target"].copy()
    s["observation_target"][1] = 123
    out = b.action([0, -0.5, 0, 0, 0, 0, 0])
    assert b.last_estimate is None
    for side in ("left", "right"):
        np.testing.assert_allclose(
            out[side + "_ee_joint_state"], p["state"][side + "_ee_joint_state"]
        )
        np.testing.assert_allclose(
            out[side + "_ee_pose"][3:], p["state"][side + "_ee_pose"][3:]
        )
    np.testing.assert_allclose(
        out["right_ee_pose"][:3],
        np.array(p["state"]["right_ee_pose"][:3]) + [-0.025, 0, 0],
    )
    np.testing.assert_allclose(b.observe(p)["observation_target"], goal)
    b.action(np.zeros(7))
    assert b.observe(p)["opening"] is None  # early silhouette, far from target
    b.action(np.zeros(7))
    p["state"]["right_ee_pose"][0] -= 0.10
    p["vision"]["cam_right_wrist"]["extrinsics_matrix"][0, 3] += 0.10
    for _ in range(3):
        sensor = b.observe(p)
        assert sensor["observation_hold"] is True and sensor["opening"] is None
        b.action(np.zeros(7))
    assert b.observe(p)["opening"] == 0.04
    assert b.action([0, 0, 0, 0, 0, 0, 1])["right_ee_joint_state"][0] == 0
    for _ in range(2):
        with pytest.raises(ApertureUnavailable):
            b.observe(p)


def test_moving_finger_or_unstable_pair_cannot_confirm():
    first = Estimate(0.04, (0.02, 0.02))
    second = Estimate(0.04, (0.03, 0.01))
    readings = iter([None, first, second, first, second, first])
    b = probing_bridge(SimpleNamespace(estimate=lambda _: next(readings), pads=()))
    p = packet()
    b.observe(p)
    b.action(np.zeros(7))
    p["state"]["right_ee_pose"][0] -= 0.098
    p["vision"]["cam_right_wrist"]["extrinsics_matrix"][0, 3] += 0.098
    assert b.observe(p)["observation_hold"] is True
    with pytest.raises(ApertureUnavailable):
        b.action([0, -0.01, 0, 0, 0, 0, 0])
    for _ in range(3):
        assert b.observe(p)["opening"] is None
        b.action(np.zeros(7))
    with pytest.raises(ApertureUnavailable):
        b.observe(p)


def test_controller_and_adapter_agree_on_stationary_handoff():
    probe = pytest.importorskip(
        "agent_harness.manipulation.visibility"
    ).VisibilityProbe()
    seen = Estimate(0.08, (0.04, 0.04))
    readings = iter([None, None, None, seen, seen, seen])
    b = probing_bridge(SimpleNamespace(estimate=lambda _: next(readings), pads=()))
    p = packet()
    for _ in range(4):
        sensors = b.observe(p)
        b.action(probe.step(sensors))
        # Return a measured lateral displacement just short of the target.
        p["state"]["right_ee_pose"][0] -= 0.02465
        p["vision"]["cam_right_wrist"]["extrinsics_matrix"][0, 3] += 0.02465
    waiting = b.observe(p)
    assert waiting["opening"] is None and waiting["observation_hold"] is True
    stationary = probe.step(waiting)
    assert not stationary.any()
    b.action(stationary)
    confirmed = b.observe(p)
    probe.confirm(confirmed)
    assert probe.finished and probe.steps == 5 and confirmed["opening"] == 0.08


@pytest.mark.parametrize(
    "axis, value",
    [
        (0, 0.1),
        (1, 0.1),
        (1, -0.6),
        (2, -0.1),
        (3, 0.1),
        (4, 0.1),
        (5, 0.1),
        (6, -1),
        (6, 1),
    ],
)
def test_unobserved_action_bounds(axis, value):
    b = probing_bridge()
    b.observe(packet())
    cmd = np.zeros(7)
    cmd[axis] = value
    with pytest.raises(ApertureUnavailable):
        b.action(cmd)
    with pytest.raises(RuntimeError):
        b.action(np.zeros(7))


def test_probe_opt_in_and_budget():
    with pytest.raises(ValueError):
        Bridge(rig(), "right", allow_unobserved_start=True)
    b = probing_bridge()
    p = packet()
    for _ in range(20):
        b.observe(p)
        b.action(np.zeros(7))
    with pytest.raises(ApertureUnavailable):
        b.observe(p)
    b.clear()
    b.rig.origin[2] = 0.6
    with pytest.raises(ApertureUnavailable):
        b.observe(p)


def test_unobserved_command_audit(tmp_path):
    session = SimpleNamespace(step=lambda s: np.zeros(7), close=lambda: None)
    policy = SessionPolicy(
        bridge=probing_bridge(),
        robot="test",
        session_factory=lambda **kwargs: session,
        configure_public=lambda **kwargs: None,
        horizon=4,
    )
    path = tmp_path / "audit.jsonl"
    endpoint = Endpoint(policy, path)
    endpoint.reset()
    endpoint.get_action(packet())
    endpoint.close()
    row = json.loads(path.read_text().splitlines()[1])
    assert row["event"] == "command"
    assert row["opening_source"] == "unobserved"
    assert row["measured_opening"] is False
    assert row["estimated_gap_m"] is None


def test_split_and_direct_calls(tmp_path):
    calls = []

    def create(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(step=lambda _: np.zeros(7), close=lambda: None)

    policy = SessionPolicy(
        bridge=bridge("left"),
        robot="test",
        session_factory=create,
        configure_public=lambda **kwargs: None,
        horizon=4,
    )
    path = tmp_path / "audit.jsonl"
    endpoint = Endpoint(policy, path)
    endpoint.reset()
    endpoint.update_obs(packet())
    assert endpoint.get_action()["action_type"] == "ee"
    with pytest.raises(RuntimeError):
        endpoint.get_action()
    assert endpoint.get_action(packet())["action_type"] == "ee"
    assert calls == [{"instruction": "Use both hands.", "horizon": 4}]
    endpoint.close()
    assert [json.loads(x)["event"] for x in path.read_text().splitlines()] == [
        "reset",
        "command",
        "command",
        "close",
    ]


@pytest.mark.skipif(
    not os.getenv("ROBOTWIN_ROOT"), reason="published ALOHA assets required"
)
def test_native_pad_geometry_and_blank_rejection():
    from .interface import observe

    actual = AlohaRig(os.environ["ROBOTWIN_ROOT"])
    for side in ("left", "right"):
        assert Aperture(actual, side).estimate(observe(packet())) is None


def test_native_split_transport(tmp_path):
    import asyncio

    pytest.importorskip("client_server.ws.model_server")
    from client_server.ws.model_client import WsModelClient
    from client_server.ws.model_server import PolicyServer, PolicyServerConfig

    endpoint = Endpoint(
        SessionPolicy(
            bridge=bridge("left"),
            robot="loopback",
            session_factory=lambda **kw: SimpleNamespace(
                step=lambda _: np.zeros(7), close=lambda: None
            ),
            configure_public=lambda **kw: None,
            horizon=4,
        ),
        tmp_path / "wire.jsonl",
    )

    async def run():
        server = PolicyServer(endpoint, PolicyServerConfig(host="127.0.0.1", port=0))
        await server.start()

        def client_run():
            row = packet()
            public = {k: row[k] for k in ("instruction", "state", "vision")}
            for view in public["vision"].values():
                view.pop("depth", None)
            with WsModelClient(
                url=server.url,
                evaluation_id="loopback",
                trial_id="test",
                action_case_id="generic",
                connect_timeout_s=3,
                handshake_timeout_s=3,
                request_timeout_s=5,
            ) as client:
                client.call(func_name="reset")
                client.call(func_name="update_obs", obs=public)
                action = client.call(func_name="get_action")
                assert action["action_type"] == "ee"
                np.testing.assert_allclose(
                    action["right_ee_pose"], public["state"]["right_ee_pose"]
                )
                client.call(func_name="close")

        try:
            await asyncio.to_thread(client_run)
        finally:
            await server.stop()
            endpoint.close()

    asyncio.run(run())
