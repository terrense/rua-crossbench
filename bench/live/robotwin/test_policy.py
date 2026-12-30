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
