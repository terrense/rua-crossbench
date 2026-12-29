"""CPU-only checks. Native simulator and local model are not called."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np

from . import adapter, runner
from .test_adapter import reading


class RunnerTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = directory.name
        session = patch.object(adapter, "Session")
        self.factory = session.start()
        self.addCleanup(session.stop)
        self.model = self.factory.return_value
        self.model.path = Path(self.directory) / "session"
        self.model.path.mkdir()
        self.model.step.return_value = np.array([0, 0, 0, 0, 0, 0, -1])
        self.env = Mock()
        self.env.reset.return_value = (reading(), {"success": True})
        self.env.action_space.contains.return_value = True
        self.env.step.return_value = (reading(), 1.0, False, False, {"success": False})

    def run_one(self, horizon=2):
        return runner.rollout(self.env, horizon=horizon, directory=self.directory)

    def test_budget_and_real_adapter(self):
        self.assertEqual(
            self.run_one(),
            {
                "session": "session",
                "steps": 2,
                "horizon": 2,
                "end": "horizon",
                "success": False,
            },
        )
        trace = (self.model.path / "controls.jsonl").read_text().splitlines()
        self.assertEqual([json.loads(row)["step"] for row in trace], [1, 2])
        self.assertEqual(json.loads(trace[0])["action"]["action.gripper_close"], [0.0])
        self.assertEqual(self.env.step.call_count, 2)
        self.assertEqual(self.model.step.call_count, 2)
        self.assertEqual(
            set(self.model.step.call_args.args[0]), {"images", "pos", "quat", "opening"}
        )
        self.factory.assert_called_once_with(
            instruction="Observe the workspace.", horizon=2, directory=self.directory
        )
        self.model.close.assert_called_once()
        self.env.close.assert_called_once()

    def test_only_six_public_observations_reach_policy(self):
        obs = dict(reading(), reward=1, success=True, seed=8, task_id="hidden")
        self.env.reset.return_value = (obs, {"success": True})
        with patch.object(runner, "Policy") as policy:
            policy.return_value.session = self.model
            policy.return_value.step.return_value = {
                "action.gripper_close": np.array([0.0])
            }
            self.run_one(horizon=1)
        policy.return_value.step.assert_called_once()
        sent = policy.return_value.step.call_args.args[0]
        self.assertEqual(set(sent), set(runner._PUBLIC))
        self.assertEqual(len(sent), 6)
        self.assertNotIn("success", sent)

    def test_native_stop_cases_have_no_extra_query(self):
        for term, trunc, success, reason in [
            (False, False, True, "success"),
            (True, False, False, "terminated"),
            (False, True, False, "truncated"),
        ]:
            with self.subTest(reason=reason):
                self.model.reset_mock()
                self.model.path = Path(self.directory) / reason
                self.model.path.mkdir()
                self.env.step.return_value = (
                    None,
                    0,
                    term,
                    trunc,
                    {"success": np.bool_(success)},
                )
                result = self.run_one()
                self.assertEqual(result["end"], reason)
                self.assertEqual(result["success"], success)
                self.model.step.assert_called_once()
                self.model.close.assert_called_once()

    def test_policy_finished(self):
        self.model.step.side_effect = [np.array([0, 0, 0, 0, 0, 0, -1]), None]
        self.assertEqual(self.run_one()["end"], "stopped")
        self.env.step.assert_called_once()
        self.model.close.assert_called_once()

    def test_reject_failed_inference(self):
        self.model.step.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            self.run_one()
        self.env.step.assert_not_called()
        self.model.close.assert_called_once()
        self.env.close.assert_called_once()

    def test_close_error_cancels_success(self):
        self.env.step.return_value = (None, 1.0, False, False, {"success": True})
        self.model.close.side_effect = RuntimeError("planner error")
        with self.assertRaisesRegex(RuntimeError, "planner error"):
            self.run_one()
        self.env.close.assert_called_once()

    def test_bad_action_and_malformed_termination_are_invalid(self):
        self.env.action_space.contains.return_value = False
        with self.assertRaises(ValueError):
            self.run_one()
        self.env.step.assert_not_called()
        self.env.action_space.contains.return_value = True
        self.env.step.return_value = (None, 1, False, False, {"success": "False"})
        with self.assertRaises(TypeError):
            self.run_one()

    def test_no_action_is_invalid(self):
        self.model.step.return_value = None
        with self.assertRaisesRegex(RuntimeError, "without a Gym action"):
            self.run_one()
        self.env.step.assert_not_called()
        self.env.close.assert_called_once()

    def test_reset_failure_closes_environment(self):
        self.env.reset.side_effect = ValueError("reset")
        with self.assertRaisesRegex(ValueError, "reset"):
            self.run_one()
        self.factory.assert_not_called()
        self.env.close.assert_called_once()

    def test_episode_ledger_leaves_inference_error_unscored(self):
        ok = {"session": "session", "steps": 1, "end": "success", "success": True}
        with patch.object(runner, "run", side_effect=[ok, TimeoutError("model")]):
            code = runner.main(
                [
                    "--tasks",
                    "Example",
                    "--seeds",
                    "7",
                    "8",
                    "--directory",
                    self.directory,
                ]
            )
        self.assertEqual(code, 1)
        rows = (Path(self.directory) / "episodes.jsonl").read_text().splitlines()
        self.assertEqual([json.loads(row)["success"] for row in rows], [True, None])
        self.assertEqual(json.loads(rows[1])["end"], "error")


if __name__ == "__main__":
    unittest.main()
