"""Synthetic adapter contracts. No native dynamics or model calls."""

import json
import os
import sys
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch

import numpy as np

from bench.live import libero


class Driver(unittest.TestCase):
    def setUp(self):
        self.suite = MagicMock()
        self.suite.get_task.return_value.language = "public language"
        self.fs = tempfile.TemporaryDirectory()
        self.addCleanup(self.fs.cleanup)
        self.path = Path(self.fs.name)

    def test_observation(self):
        raw = {
            "robot0_eef_pos": [0.0, 0.0, 0.95],
            "robot0_eef_quat": [0, 0, 0, 1],
            "robot0_gripper_qpos": [0.01, -0.02],
            "agentview_image": np.arange(256 * 256 * 3, dtype=np.uint8).reshape(
                256, 256, 3
            ),
            "robot0_eye_in_hand_image": np.ones((256, 256, 3), dtype=np.uint8),
            "private_state": object(),
        }
        libero.rig.configure("table")
        s = libero.observe(raw)
        self.assertEqual(set(s), {"images", "opening", "pos", "quat"})
        self.assertAlmostEqual(s["opening"], 0.03)
        np.testing.assert_allclose(s["pos"], [0, 0, 0.05])
        self.assertFalse(np.shares_memory(s["images"][0], raw["agentview_image"]))
        np.testing.assert_equal(s["images"][0], raw["agentview_image"][::-1, ::-1])

    def trial(self, sequence, done_at=-1, horizon=2):
        session = Mock(path=self.path)
        session.step.side_effect = sequence
        env = Mock()
        env.step.side_effect = [
            (object(), 123, n == done_at, object()) for n in range(horizon)
        ]
        with (
            patch.object(
                libero, "_environment", return_value=nullcontext((env, object()))
            ),
            patch.object(libero, "observe", return_value={"public": True}),
            patch.object(libero, "Session", return_value=session) as constructor,
        ):
            try:
                return libero.run_episode(self.suite, 42, 7, horizon=horizon)
            finally:
                session.close.assert_called_once_with()
                constructor.assert_called_once_with(
                    instruction="public language", horizon=horizon
                )
                for call in session.step.call_args_list:
                    self.assertEqual(call.args, ({"public": True},))

    def test_stop(self):
        result = self.trial([None])
        self.assertEqual(
            (result["steps"], result["success"], result["end"]), (0, False, "stopped")
        )

    def test_success(self):
        result = self.trial([np.zeros(7)], done_at=0)
        self.assertEqual(
            (result["steps"], result["success"], result["end"]), (1, True, "success")
        )

    def test_horizon(self):
        result = self.trial([np.zeros(7), np.zeros(7)])
        self.assertEqual(
            (result["steps"], result["success"], result["end"]), (2, False, "horizon")
        )

    def test_invalid(self):
        with self.assertRaises(ValueError):
            self.trial([np.full(7, np.nan)])

    def test_group(self):
        outputs = [
            {"success": True},
            {"success": False},
            ValueError(),
            {"success": False},
        ]
        benchmark = MagicMock()
        with (
            patch.dict(sys.modules, {"libero.libero": MagicMock(benchmark=benchmark)}),
            patch.dict(os.environ, RUA_RUN_DIR=self.fs.name),
            patch.object(
                benchmark,
                "get_benchmark_dict",
                return_value={"suite": lambda: self.suite},
            ),
            patch.object(libero, "run_episode", side_effect=outputs),
        ):
            args = ["--suite", "suite", "--tasks", "2", "3", "--trials", "4", "5"]
            self.assertEqual(libero.main(args), 1)
            with self.assertRaises(FileExistsError):
                libero.main(args)
        rows = [
            json.loads(line)
            for line in (self.path / "episodes.jsonl").read_text().splitlines()
        ]
        self.assertEqual([r["success"] for r in rows], [True, False, None, False])
        self.assertEqual(
            [(r["task_id"], r["trial"]) for r in rows], [(2, 4), (2, 5), (3, 4), (3, 5)]
        )


if __name__ == "__main__":
    unittest.main()
