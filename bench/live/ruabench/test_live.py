"""CPU-only validation fixtures. No simulator calls, policy execution or persisted scores."""

import sys
import tempfile
import unittest
from pathlib import Path

from .native_env import (
    DEFAULT_URL,
    FACTORY,
    UPSTREAM,
    asset_files,
    load,
    local_model,
    run_dir,
    save,
    system_env,
)
from .run import _simulator_env, flags, native_budget, native_spec, resolve_tier
from .verify import recheck

if UPSTREAM is not None:
    sys.path.insert(0, str(UPSTREAM))


class LocalChecks(unittest.TestCase):
    def test_first_frame_allowance_is_local_to_the_kit_process(self):
        env = {"RUA_CONTROL_HORIZON": "600", "RUA_MAX_TURNS": "6"}
        child = _simulator_env(env)
        self.assertEqual(child.pop("RUABENCH_COLLECTION_STARTUP_TIMEOUT_S"), "900")
        child.pop("CUDA_VISIBLE_DEVICES")
        child.pop("OMNI_KIT_ACCEPT_EULA")
        self.assertEqual(child, env)
        self.assertEqual(len(env), 2)

    def test_optional_empty_view_budget_is_bound_to_the_model(self):
        baseline = local_model(DEFAULT_URL, "local", 6)
        self.assertNotIn("empty_view_hold_steps", baseline)
        updated = local_model(DEFAULT_URL, "local", 6, 600, 120)
        self.assertEqual(updated, dict(baseline, empty_view_hold_steps=120))
        for bad in (-1, True, 10.5, 600, 601):
            with self.assertRaisesRegex(ValueError, "empty-view"):
                local_model(DEFAULT_URL, "local", 6, 600, bad)

    def test_all_panda_budgets_from_public_configuration(self):
        if UPSTREAM is None:
            self.skipTest("Set RUABENCH_HOME to check public native budgets")
        catalogue = load(UPSTREAM / "ruabench/task/catalogue.json")
        panda = [r["task_id"] for r in catalogue if 1 <= r["number"] <= 42]
        self.assertEqual(len(set(panda)), 42)
        budgets = [native_budget(task, UPSTREAM) for task in panda]
        self.assertTrue(all(steps > 0 and hz > 0 for steps, hz in budgets))
        self.assertGreater(len(set(budgets)), 1)
        foreign = next(r["task_id"] for r in catalogue if r["number"] > 42)
        with self.assertRaisesRegex(ValueError, "single-arm"):
            native_budget(foreign, UPSTREAM)
        self.assertEqual(native_spec("F-DEV-01", UPSTREAM), ("home", 18000, 200))
        self.assertEqual(
            native_spec("L-DISTILL-01", UPSTREAM), ("laboratory", 36000, 200)
        )

    def test_asset_metadata(self):
        base = asset_files("C-TR-01")
        expanded = asset_files("C-TR-02")
        self.assertEqual((len(base), len(expanded)), (498, 586))
        self.assertEqual(expanded, asset_files("W-U02"))
        self.assertTrue(base.items() <= expanded.items())
        for name in expanded:
            self.assertFalse(Path(name).is_absolute())
            self.assertNotIn("..", Path(name).parts)

    def test_isolation(self):
        env = system_env()
        self.assertEqual(env["CUDA_VISIBLE_DEVICES"], "")
        for key in (
            "PYTHONPATH",
            "OMNI_KIT_ACCEPT_EULA",
            "OPENAI_API_KEY",
            "HTTP_PROXY",
            "RUA_RUN_DIR",
        ):
            self.assertNotIn(key, env)
        for unsafe in ("", ".", "..", "./r", "bad/path", "a:b", "bad\\leaf"):
            with self.assertRaises(ValueError):
                run_dir(unsafe)

    def test_model_url(self):
        self.assertEqual(local_model(DEFAULT_URL, "local", 6)["control_horizon"], 600)
        for invalid in (
            "http://example.test:18875",
            "http://127.0.0.1:18875@outside.test",
            DEFAULT_URL + "?key",
            DEFAULT_URL.replace("18875", "65536"),
        ):
            with self.assertRaises(ValueError):
                local_model(invalid, "local", 6)

    def test_full_budget_and_factory(self):
        for task in ("C-TR-01", "C-TR-02", "W-U02"):
            args = flags(
                {
                    "tier": {"difficulty": "offline"},
                    "task": task,
                    "seed": 0,
                    "scene": "warehouse",
                    "diagnostic_steps": None,
                    "checkpoint": "unit",
                    "method": "agent/unit",
                }
            )
            self.assertIn(task, args)
            self.assertIn(FACTORY, args)
            self.assertNotIn("--steps", args)
            self.assertNotIn("--layout", args)
            self.assertNotIn("--max-lag", args)

    def fixture(self, root, status):
        if UPSTREAM is None:
            self.skipTest("Set RUABENCH_HOME to test the native scorer")
        from ruabench.core.task_contract import TaskResult, TaskStatus
        from ruabench.runner.evaluation.metrics.episode_metrics import EpisodeMetrics
        from ruabench.runner.evaluation.report.summary import summarize

        tier = resolve_tier("offline")
        trial = {
            "task": "UNIT",
            "scene": "warehouse",
            "seed": 0,
            "mode": "offline",
            "trial_id": "UNIT/warehouse/0",
            "environment": "ruabench",
            "checkpoint": "test",
            "method": "agent/unit",
            "method_kind": "agent",
            "budget": {"max_env_steps": 200, "max_sim_time_s": 1.0, "mode": "offline"},
            "execution": {
                "physics_hz": 200,
                "control_hz": 20,
                "camera_hz": 20,
                "num_envs": 1,
            },
        }
        pre = {
            "request": {"tier": tier, "diagnostic_steps": None},
            "project_revision": "unit",
            "project_sha256": "unit",
            "project_dirty": True,
        }
        state = {
            "returncode": 0,
            "metrics_exit": 0,
            "process_wall_s": 1,
            "preflight_sha256": "unit",
            "artifacts": {},
        }
        save(root / "receipt.json", state)
        ep = root / "environment"
        env = ep / "env_0"
        slot = env / "episodes/unit"
        slot.mkdir(parents=True)
        (ep / "renderer").mkdir()
        success = status == "success"
        obj = TaskResult(
            TaskStatus.SUCCESS if success else TaskStatus.FAILURE,
            score=0 if success else 27,
        )
        transcript = EpisodeMetrics(
            start=0.0,
            stop=1.0,
            drained=1.0,
            first_success=1.0 if success else None,
            method_kind="agent",
        )
        record = transcript.record(
            episode_id="unit",
            task="UNIT",
            scene="warehouse",
            seed=0,
            method="agent/unit",
            instruction="unit",
            budget=trial["budget"],
            result=obj,
            outcome=status,
            valid=True,
            infrastructure_error=None,
            observed=1.0,
            checkpoint="test",
            execution=trial["execution"],
        )
        save(slot / "episode_metrics.json", record)
        save(
            ep / "renderer/result.json",
            {"sent": 5, "received": 5, "exitcode": 0, "cleanup_error": None},
        )
        save(
            ep / "result.json",
            {
                "valid": True,
                "outcome": status,
                "max_env_steps": 200,
                "physics_steps": 200,
                "sim_time_s": 1.0,
            },
        )
        save(
            env / "result.json",
            {
                "valid": True,
                "outcome": status,
                "mode": "offline",
                "seed": 0,
                "difficulty": {"preset": "offline"},
                "task_result": {"score": obj.score},
                "sim_time_s": 1.0,
                "wall_time_s": 1.0,
            },
        )
        save(root / "metrics.json", summarize([trial], [record]))
        return state, pre, trial

    def test_native_summary_and_detect_mismatch(self):
        for status in ("success", "failure", "timeout"):
            with tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                state, pre, trial = self.fixture(root, status)
                result = recheck(root, state, pre, trial)
                self.assertEqual(result["valid"], True)
                self.assertEqual(result["score"], 100 if status == "success" else 27)
                path = root / "metrics.json"
                altered = load(path)
                altered["cells"][0]["successes"] += 1
                path.unlink()
                save(path, altered)
                with self.assertRaises(ValueError):
                    recheck(root, state, pre, trial)

    def test_no_score_when_infrastructure_failed(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            args = self.fixture(root, "failure")
            path = root / "environment/env_0/result.json"
            path.unlink()
            save(path, {"infrastructure_reason": "realtime_clock_overrun"})
            checked = recheck(root, *args)
            self.assertIsNone(checked["score"])
            self.assertFalse(checked["valid"])

    def test_diagnostic_never_appears_as_a_full_budget_trial(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            state, pre, trial = self.fixture(root, "failure")
            pre["request"]["diagnostic_steps"] = trial["budget"]["max_env_steps"]
            checked = recheck(root, state, pre, trial)
            self.assertEqual(checked["scope"], "local_diagnostic")
            self.assertFalse(checked["submitted"])


if __name__ == "__main__":
    unittest.main()
