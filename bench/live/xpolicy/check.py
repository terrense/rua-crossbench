"""Offline XPolicyLab client contracts. Run with python -m bench.live.xpolicy.check."""

import unittest
from unittest.mock import patch

import numpy as np
from client_server.ws.model_client import WsModelClient
from client_server.ws.protocol.client import PolicyEvalClient
from client_server.ws.protocol.codec import decode_envelope, encode_frame
from client_server.ws.protocol.exceptions import WsError
from client_server.ws.protocol.messages import REQUEST_RESPONSE_PAIRS, MessageType
from client_server.ws.protocol.schemas import Frame
from XPolicyLab.utils.process_data import pack_robot_state, unpack_robot_state


class ClientContracts(unittest.TestCase):
    def test_session_steps(self):
        # Exercise the actual synchronous adapter and async call/reset methods.
        # Replace the network operations only. No policy or server is started.
        with (
            patch.object(PolicyEvalClient, "connect") as connect,
            patch.object(PolicyEvalClient, "request") as request,
            patch.object(PolicyEvalClient, "close") as close,
        ):
            request.side_effect = lambda kind, *_args, **_kwargs: Frame(
                message_type=REQUEST_RESPONSE_PAIRS[kind],
                request_id="example",
                evaluation_id="offline",
                payload={"result": None},
            )
            with WsModelClient(
                url="ws://localhost", evaluation_id="offline", trial_id="example"
            ) as client:
                client.call("update_obs", {"instruction": "synthetic input"})
                client.call("get_action")
                client.call("update_obs", {})
                client.call("get_action")
                client.call("reset")
                client.call("get_action")
                with self.assertRaises(TypeError):
                    client.call("reset", {})
            connect.assert_awaited_once()
            close.assert_awaited_once()
        calls = request.await_args_list
        self.assertEqual(
            [c.args[0] for c in calls],
            [MessageType.CALL] * 4 + [MessageType.RESET, MessageType.CALL],
        )
        self.assertTrue(all(c.kwargs["trial_id"] == "example" for c in calls))
        self.assertEqual(
            [c.kwargs["step"] for c in calls if c.args[0] == MessageType.CALL],
            [0, 0, 1, 1, 0],
        )

    def test_rgb_envelope(self):
        pixels = np.arange(18 * 16 * 3, dtype=np.uint8).reshape(18, 16, 3)
        images = {"front": {"color": pixels}, "wrist": {"color": pixels[::-1]}}
        frame = Frame(
            message_type=MessageType.CALL,
            request_id="frame",
            evaluation_id="offline",
            trial_id="sample",
            step=3,
            payload={"func_name": "update_obs_batch", "obs": {0: {"vision": images}}},
        )
        restored = decode_envelope(encode_frame(frame))
        for key in ("message_type", "request_id", "evaluation_id", "trial_id", "step"):
            self.assertEqual(getattr(restored, key), getattr(frame, key))
        # Integer environment keys are normalized to strings on the wire.
        decoded = restored.payload["obs"]["0"]["vision"]
        for name, image in images.items():
            self.assertEqual(decoded[name]["color"].dtype, np.uint8)
            np.testing.assert_array_equal(decoded[name]["color"], image["color"])

    def test_object_arrays_are_rejected(self):
        with self.assertRaises(WsError):
            encode_frame({"payload": np.array([object()], dtype=object)})

    def test_state_widths_and_order(self):
        for widths in ([7], [6, 7]):
            dims = {"arm_dim": widths, "ee_dim": [1] * len(widths)}
            for mode in ("joint", "ee"):
                with self.subTest(widths=widths, mode=mode):
                    sizes = widths if mode == "joint" else [7] * len(widths)
                    flat = np.arange(sum(sizes) + len(widths), dtype=np.float32)
                    state = unpack_robot_state(flat, mode, dims)
                    prefixes = [""] if len(widths) == 1 else ["left_", "right_"]
                    offset = 0
                    for prefix, size in zip(prefixes, sizes, strict=True):
                        arm = "ee_pose" if mode == "ee" else "arm_joint_state"
                        np.testing.assert_array_equal(
                            state[prefix + arm], flat[offset : offset + size]
                        )
                        offset += size
                        np.testing.assert_array_equal(
                            state[prefix + "ee_joint_state"], flat[offset : offset + 1]
                        )
                        offset += 1
                    packed = pack_robot_state({"state": state}, mode, dims)
                    np.testing.assert_array_equal(packed, flat)
                    with self.assertRaises(ValueError):
                        unpack_robot_state(flat[:-1], mode, dims)


if __name__ == "__main__":
    unittest.main(verbosity=2)
