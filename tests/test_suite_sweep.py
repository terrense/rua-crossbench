"""Offline tests of the robosuite registry and resumable transport."""

import io
import json
import os
import subprocess
import tempfile
import unittest
import uuid
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from bench.live import suite_sweep as suite


class RegistryTests(unittest.TestCase):
    def test_full_registry_and_trial_order(self):
        jobs = suite.plan(suite.parse(["--plan-only", "--seeds", "11", "7"]))["jobs"]
        self.assertEqual(len(jobs), 28)
        self.assertEqual(len({row["task_id"] for row in jobs[:14]}), 14)
        self.assertTrue(
            all(row["trial"] == 0 and row["seed"] == 11 for row in jobs[:14])
        )
        self.assertTrue(all(row["instruction"] for row in jobs))
        self.assertEqual({row["task_id"] for row in jobs if "blocked" in row}, {"Wipe"})
        self.assertEqual(
            {row["task_id"] for row in jobs if row["reward_kind"] == "graded_sparse"},
            {"PickPlace", "NutAssembly"},
        )

    def test_filter_preserves_registered_instructions(self):
        jobs = suite.plan(suite.parse(["--plan-only", "--arm-gripper-only"]))["jobs"]
        self.assertEqual(len(jobs), 13)
        for row in jobs:
            self.assertEqual(
                row["instruction"], suite.TASKS[row["task_id"]].instruction
            )
            self.assertNotIn("blocked", row)

    def test_duplicate_seeds_are_not_trials(self):
        with self.assertRaises(ValueError):
            suite.plan(suite.parse(["--plan-only", "--seeds", "0", "0"]))


class SweepTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.base = [
            "--directory",
            folder.name,
            "--revision",
            "pinned",
            "--seeds",
            "42",
        ]
        env = patch.dict(os.environ, RUA_MAX_TURNS="6", RUA_MODEL_NAME="local")
        env.start()
        self.addCleanup(env.stop)
        quiet = redirect_stdout(io.StringIO())
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)

    def job(self, name):
        return suite.plan(suite.parse([*self.base, "--tasks", name]))["jobs"][0]

    def receipt(self, job, *, end, success):
        path = self.root / uuid.uuid4().hex
        path.mkdir()
        events = [
            {
                "event": "begin",
                "instruction": job["instruction"],
                "horizon": job["horizon"],
                "turns": 6,
            },
            {"event": "inference", "request_id": "one", "model": "local"},
            {"event": "end", "failed": False},
        ]
        (path / "events.jsonl").write_text("\n".join(map(json.dumps, events)))
        controls = [
            {"step": 1, "done": False, "timeout": False, "sparse_reward": 0.25},
            {
                "step": 2,
                "done": success,
                "timeout": False,
                "sparse_reward": float(success),
            },
        ]
        (path / "controls.jsonl").write_text("\n".join(map(json.dumps, controls)))
        return dict(
            job,
            end=end,
            success=success,
            steps=2,
            session=path.name,
            positive_reward_without_success_steps=1,
        )

    def test_partial_reward_and_native_predicate(self):
        job = self.job("PickPlace")
        row = self.receipt(job, end="stopped", success=False)
        self.assertEqual(suite.validate(self.root, job, row), 1)
        with self.assertRaises(ValueError):
            suite.validate(self.root, job, dict(row, end="success", success=True))

    def test_incompatible_is_not_a_failure(self):
        def skip(cmd, **kwargs):
            attempt = Path(cmd[cmd.index("--ledger-directory") + 1])
            row = dict(
                self.job("Door"),
                success=None,
                end="incompatible",
                error="IncompatibleRig",
                reason="unsupported agentview calibration",
            )
            (attempt / "episodes.jsonl").write_text(json.dumps(row))
            return subprocess.CompletedProcess(cmd, 1)

        with patch.object(suite.subprocess, "run", side_effect=skip):
            code = suite.main([*self.base, "--tasks", "Door", "Wipe"])
        self.assertEqual(code, 1)
        report = json.loads((self.root / "coverage.json").read_bytes())
        self.assertEqual(report["counts"], {"incompatible": 1, "blocked": 1})

    def test_resume_and_worker_identity(self):
        def complete(cmd, env, **kwargs):
            task = cmd[cmd.index("--task") + 1]
            job = self.job(task)
            self.assertEqual(cmd[cmd.index("--instruction") + 1], job["instruction"])
            self.assertEqual(env["PYTHONHASHSEED"], "42")
            self.assertEqual(env["RUA_RUN_DIR"], str(self.root.resolve()))
            attempt = Path(cmd[cmd.index("--ledger-directory") + 1])
            row = self.receipt(job, end="success", success=True)
            (attempt / "episodes.jsonl").write_text(json.dumps(row))
            return subprocess.CompletedProcess(cmd, 0)

        flags = [*self.base, "--tasks", "NutAssembly", "PickPlace"]
        with patch.object(suite.subprocess, "run", side_effect=complete) as child:
            self.assertEqual(suite.main([*flags, "--limit", "1"]), 0)
            self.assertEqual(suite.main([*flags, "--resume"]), 0)
            self.assertEqual(suite.main([*flags, "--resume"]), 0)
            self.assertEqual(child.call_count, 2)
        rows = [
            json.loads(line)
            for line in (self.root / "episodes.jsonl").read_text().splitlines()
        ]
        self.assertEqual([r["task_id"] for r in rows], ["NutAssembly", "PickPlace"])
        self.assertEqual(len({r["session"] for r in rows}), 2)
