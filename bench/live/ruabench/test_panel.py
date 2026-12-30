import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from . import panel
from .native_env import NATIVE_REV, digest, save


class NativePanelTests(unittest.TestCase):
    def test_structure_has_all_panda_conditions_and_no_embodiment_substitution(self):
        registry = {str(n): {"number": n, "task_id": str(n)} for n in range(1, 74)}
        with patch.object(panel, "catalogue", return_value=registry):
            jobs = panel.conditions("demo")
            self.assertEqual(len({j["name"] for j in jobs}), 630)
            self.assertEqual(len({j["task"] for j in jobs}), 42)
            self.assertEqual(
                {j["scene"] for j in jobs if j["task"] == "12"}, set(panel.SCENES)
            )
            with self.assertRaises(ValueError):
                panel.conditions("../bad")

    def test_partial_failure_is_scored_but_no_aggregate_until_complete(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            first = {
                "name": "first",
                "task": "example",
                "seed": 0,
                "scene": "warehouse",
            }
            jobs = [first, dict(first, name="second", seed=1)]
            header = {
                "revision": "rev",
                "model": "model",
                "tier": "offline",
                "horizon": 600,
                "turns": 14,
                "jobs": jobs,
            }
            run = root / "first"
            run.mkdir()
            save(run / "receipt.json", {})
            save(
                run / "preflight.json",
                {
                    "request": {
                        "model": {
                            "name": "model",
                            "control_horizon": 600,
                            "max_turns": 14,
                        }
                    }
                },
            )
            save(
                run / "checked.json",
                {
                    "submitted": False,
                    "scope": "local_development",
                    "upstream_revision": NATIVE_REV,
                    "project_revision": "rev",
                    "project_dirty": False,
                    "valid": True,
                    "status": "failure",
                    "score": 30,
                    "preflight_sha256": digest(run / "preflight.json"),
                    "receipt_sha256": digest(run / "receipt.json"),
                    "trial": dict(first, mode="offline", checkpoint="frozen"),
                    "native_suite_validation": True,
                    "official_summary_rechecked": True,
                    "verdict_source": "RUABench.TaskResult.status",
                },
            )
            result = panel.summary(header, root, jobs)
            self.assertEqual(result["counts"], {"failure": 1, "pending": 1})
            self.assertIsNone(result["completed_panel"])
            with self.assertRaises(ValueError):
                panel.summary(dict(header, revision="wrong"), root, jobs)
            (run / "receipt.json").write_bytes(b"{}")
            with self.assertRaises(ValueError):
                panel.summary(header, root, jobs)

    def test_never_pool_checkpoints(self):
        results = [
            {"status": "failure", "score": 40, "checkpoint": "a"},
            {"status": "success", "score": 100, "checkpoint": "b"},
        ]
        with patch.object(panel, "receipt", side_effect=results), self.assertRaises(ValueError):
            panel.summary({"jobs": [1, 2]}, None, [1, 2])
        results[1]["checkpoint"] = "a"
        with patch.object(panel, "receipt", side_effect=results):
            self.assertEqual(
                panel.summary({"jobs": [1, 2]}, None, [1, 2])["completed_panel"],
                {"local_mean_score": 70, "local_success_rate": 0.5},
            )
