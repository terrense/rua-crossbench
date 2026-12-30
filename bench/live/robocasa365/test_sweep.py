"""Offline contract tests. No simulator, inference or network requests."""

import io
import json
import os
import subprocess
import tempfile
import unittest
import uuid
from collections import Counter
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from . import catalog, probe, sweep


class CatalogTests(unittest.TestCase):
    def test_upstream_sets_and_disjoint_axes(self):
        rows = catalog.read_table()
        counts = catalog.distribution(rows)
        self.assertEqual(counts["kind"], {"atomic": 65, "composite": 300})
        self.assertEqual(counts["registered_horizon"], 317)
        self.assertEqual(counts["without_horizon"], 48)
        self.assertEqual(counts["mobile_required"], 232)
        self.assertEqual(
            counts["dataset_memberships"], {"pretrain": 300, "target": 50, "real": 6}
        )
        self.assertEqual(len(counts["task_sets"]), 16)
        groups = {
            k: {x["task"] for x in catalog.select(rows, k)} for k in counts["task_sets"]
        }
        self.assertEqual(len(groups["pretrain300"] & groups["target50"]), 34)
        parts = [
            groups[name]
            for name in ("atomic_seen", "composite_seen", "composite_unseen")
        ]
        self.assertEqual(list(map(len, parts)), [18, 16, 16])
        self.assertEqual(set.union(*parts), groups["target50"])
        self.assertTrue(
            all((x["task"] in groups["all_tasks"]) == bool(x["horizon"]) for x in rows)
        )

    def test_asset_directories_alone_do_not_pass(self):
        with tempfile.TemporaryDirectory() as root:
            dst = Path(root) / "objects/lightwheel"
            dst.mkdir(parents=True)
            (dst / "model.xml").touch()
            report = probe.inventory(Path(root))
            self.assertEqual(len(report), 6)
            self.assertEqual(report["objects/lightwheel"]["models"], 1)
            self.assertFalse(any(row["ready"] for row in report.values()))

    def test_split_is_not_dataset_filter(self):
        args = sweep.parse(
            [
                "--task-set",
                "target50",
                "--splits",
                "pretrain",
                "target",
                "--samples",
                "50",
                "--sample-seed",
                "33",
                "--plan-only",
            ]
        )
        jobs = sweep.plan(args)["jobs"]
        self.assertEqual(
            Counter(r["split"] for r in jobs), {"pretrain": 2500, "target": 2500}
        )
        self.assertEqual(len(set(map(sweep.key, jobs))), 5000)
        self.assertEqual(jobs, sweep.plan(args)["jobs"])
        self.assertEqual(
            len(
                sweep.plan(
                    sweep.parse(
                        ["--task-set", "documented", "--arm-only", "--plan-only"]
                    )
                )["jobs"]
            ),
            133,
        )

    def test_all_tasks_before_second_trial(self):
        jobs = sweep.plan(
            sweep.parse(
                [
                    "--task-set",
                    "all",
                    "--seeds",
                    "0",
                    "7",
                    "--fallback-horizon",
                    "800",
                    "--plan-only",
                ]
            )
        )["jobs"]
        self.assertEqual(len(jobs), 730)
        self.assertEqual(len({j["task_id"] for j in jobs[:365]}), 365)
        self.assertTrue(all(j["seed"] == 0 for j in jobs[:365]))
        self.assertTrue(all(j["seed"] == 7 for j in jobs[365:]))
        self.assertEqual(sum(j["development_cap"] for j in jobs), 96)
        self.assertTrue(
            all(j["horizon"] == (j["registry_horizon"] or 800) for j in jobs)
        )

    def test_bad_or_duplicate_names_rejected(self):
        with self.assertRaises(ValueError):
            sweep.plan(sweep.parse(["--tasks", "missing", "--plan-only"]))
        with self.assertRaises(ValueError):
            sweep.plan(
                sweep.parse(["--tasks", "OpenDrawer", "OpenDrawer", "--plan-only"])
            )


class SweepTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        patcher = patch.dict(os.environ, RUA_MAX_TURNS="6", RUA_MODEL_NAME="test")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.base = [
            "--directory",
            folder.name,
            "--revision",
            "frozen",
            "--tasks",
            "OpenDrawer",
            "--seeds",
            "3",
            "5",
        ]
        child = patch.object(sweep.subprocess, "run", side_effect=self.complete)
        self.process = child.start()
        self.addCleanup(child.stop)
        output = redirect_stdout(io.StringIO())
        output.__enter__()
        self.addCleanup(output.__exit__, None, None, None)

    def complete(self, cmd, **kwargs):
        # An independent fake transport writes the files of one finished worker.
        log_dir = Path(cmd[cmd.index("--ledger-directory") + 1])
        name = cmd[cmd.index("--task") + 1]
        seed = int(cmd[cmd.index("--seed") + 1])
        split = cmd[cmd.index("--split") + 1]
        job = sweep.plan(
            sweep.parse(
                [
                    "--plan-only",
                    "--tasks",
                    name,
                    "--splits",
                    split,
                    "--seeds",
                    str(seed),
                    "--fallback-horizon",
                    "90",
                ]
            )
        )["jobs"][0]
        session = uuid.uuid4().hex
        path = self.root / session
        path.mkdir()
        events = [
            {"event": "begin", "turns": 6, "horizon": job["horizon"]},
            {"event": "inference", "request_id": "one", "model": "test"},
            {"event": "end", "failed": False},
        ]
        (path / "events.jsonl").write_text("\n".join(map(json.dumps, events)))
        (path / "controls.jsonl").write_text(json.dumps({"step": 1, "success": True}))
        row = dict(
            job, session=session, steps=1, end="success", success=True, robocasa="1.0.1"
        )
        (log_dir / "episodes.jsonl").write_text(json.dumps(row))
        return subprocess.CompletedProcess(cmd, 0)

    def rows(self):
        return [
            json.loads(line)
            for line in (self.root / "episodes.jsonl").read_text().splitlines()
        ]

    def test_pause_resume_torn_tail_and_changed_configuration(self):
        self.assertEqual(sweep.main([*self.base, "--limit", "1"]), 0)
        first = self.rows()[0]
        self.assertEqual(first["seed"], 3)
        with (self.root / "episodes.jsonl").open("a") as out:
            out.write('{"seed":')
        self.assertEqual(sweep.main([*self.base, "--resume"]), 0)
        self.assertEqual(len(self.rows()), 2)
        self.assertEqual(first, self.rows()[0])
        self.assertEqual(self.rows()[-1]["trial"], 1)
        self.assertEqual(len(list(self.root.glob("*.partial"))), 1)
        self.assertEqual(sweep.main([*self.base, "--resume"]), 0)
        self.assertEqual(self.process.call_count, 2)
        with patch.dict(os.environ, RUA_MAX_TURNS="7"), self.assertRaises(ValueError):
            sweep.main([*self.base, "--resume"])
        with self.assertRaises(FileExistsError):
            sweep.main(self.base)

    def test_retry_never_replaces_completed_episode(self):
        def fail_first(cmd, **kwargs):
            if cmd[cmd.index("--seed") + 1] == "3":
                raise subprocess.TimeoutExpired(cmd, 1)
            return self.complete(cmd, **kwargs)

        self.process.side_effect = fail_first
        self.assertEqual(sweep.main(self.base), 1)
        first, second = self.rows()
        self.assertIsNone(first["success"])
        self.assertEqual(first["error"], "TimeoutExpired")
        self.process.side_effect = self.complete
        self.assertEqual(sweep.main([*self.base, "--resume"]), 1)
        self.assertEqual(self.process.call_count, 2)
        self.assertEqual(sweep.main([*self.base, "--resume", "--retry-errors"]), 0)
        self.assertEqual(self.process.call_count, 3)
        self.assertEqual(self.rows()[1], second)
        self.assertTrue((self.root / first["attempt"] / "worker.log").exists())

    def test_missing_horizon_is_unscored_by_default(self):
        self.assertEqual(
            sweep.main([*self.base[:4], "--task-set", "without_horizon"]), 1
        )
        self.assertEqual(len(self.rows()), 48)
        self.assertTrue(
            all(r["end"] == "blocked" and r["success"] is None for r in self.rows())
        )
        self.process.assert_not_called()

    def test_development_horizon_is_explicit(self):
        self.assertEqual(
            sweep.main(
                [
                    *self.base[:4],
                    "--task-set",
                    "without_horizon",
                    "--fallback-horizon",
                    "90",
                    "--limit",
                    "1",
                ]
            ),
            0,
        )
        row = self.rows()[0]
        self.assertTrue(row["development_cap"])
        self.assertIsNone(row["registry_horizon"])
        self.assertEqual(row["horizon"], 90)
        self.assertIn("--development-horizon", self.process.call_args.args[0])

    def test_corrupted_native_or_model_receipt_has_no_score(self):
        def interrupted(cmd, **kwargs):
            done = self.complete(cmd, **kwargs)
            path = Path(cmd[cmd.index("--ledger-directory") + 1]) / "episodes.jsonl"
            row = json.loads(path.read_bytes())
            if row["seed"] == 3:
                row["seed"] = 5
                path.write_text(json.dumps(row))
            else:
                (self.root / row["session"] / "events.jsonl").write_text("")
            return done

        self.process.side_effect = interrupted
        self.assertEqual(sweep.main(self.base), 1)
        self.assertTrue(all(row["success"] is None for row in self.rows()))
