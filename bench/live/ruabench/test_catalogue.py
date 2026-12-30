"""CPU-only task inventory, manifest and native-budget checks."""

import json
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from . import native_env, run


class CatalogueTests(unittest.TestCase):
    @unittest.skipUnless(
        native_env.UPSTREAM, "Set RUABENCH_HOME for native protocol coverage"
    )
    def test_all_native_ids_against_upstream_robot_resolver(self):
        root = native_env.UPSTREAM
        if str(root) not in sys.path:
            sys.path.insert(0, str(root))
        from ruabench.runner.evaluation.run.layouts import detect_task_embodiment

        rows = native_env.catalogue(root)
        self.assertEqual(len(rows), 73)
        self.assertEqual(sorted(r["number"] for r in rows.values()), list(range(1, 74)))
        tracks = {task: detect_task_embodiment(task) for task in rows}
        self.assertEqual(
            Counter(tracks.values()),
            {
                "panda_gripper": 42,
                "dual_arx5_gripper": 18,
                "dual_arx5_sharpa": 5,
                "fr3_sharpa": 8,
            },
        )
        scenes = Counter()
        for task, track in tracks.items():
            if track != "panda_gripper":
                with self.assertRaisesRegex(ValueError, "single-arm"):
                    run.native_spec(task, root)
                continue
            scene, steps, hz = run.native_spec(task, root)
            scenes[scene] += 1
            self.assertGreater(steps, 0)
            self.assertEqual(hz, 200)
            args = run.parser().parse_args(
                ["--task", task, "--name", "trial", "--kit-python", "kit"]
            )
            self.assertIsNone(args.scene)
            self.assertIsNone(args.diagnostic_steps)
        self.assertEqual(scenes, {"warehouse": 18, "home": 14, "laboratory": 10})
        for alias in ("01", "C-TR-01.yaml", "pick_parcel_single", "task 01"):
            with self.assertRaisesRegex(ValueError, "Unknown native task ID"):
                native_env.panda_row(alias, root)

    def test_manifest_path_count_fingerprint_and_actual_bytes(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder).resolve()
            assets = base / "catalog.v1"
            assets.mkdir()
            item = assets / "a.usd"
            item.write_bytes(b"fixture")
            files = {"a.usd": native_env.digest(item)}
            path = base / "catalog.v1.sha256.json"
            task = "NATIVE"
            with patch.object(native_env, "panda_row"):
                with self.assertRaisesRegex(ValueError, "Missing full asset manifest"):
                    native_env.asset_files(task, assets)
                path.write_text(json.dumps(files), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "manifest differs"):
                    native_env.asset_files(task, assets)
                with (
                    patch.object(native_env, "FULL_ASSET_COUNT", 1),
                    patch.object(
                        native_env, "FULL_ASSET_LOCK", native_env.fingerprint(files)
                    ),
                    patch.object(native_env, "ASSETS", assets),
                ):
                    self.assertEqual(native_env.asset_summary(task)["files"], 1)
                    item.write_bytes(b"modified")
                    with self.assertRaisesRegex(ValueError, "altered"):
                        native_env.asset_summary(task)
                    path.write_text(
                        json.dumps({"a.usd": native_env.digest(item)}), encoding="utf-8"
                    )
                    with self.assertRaisesRegex(ValueError, "manifest differs"):
                        native_env.asset_files(task, assets)
            # The three published subsets must never start trusting a sibling lock.
            self.assertEqual(len(native_env.asset_files("C-TR-01", assets)), 498)
            self.assertEqual(len(native_env.asset_files("C-TR-02", assets)), 586)
            self.assertEqual(len(native_env.asset_files("W-U02", assets)), 586)
            with self.assertRaisesRegex(ValueError, "altered"):
                native_env.verify_files(
                    assets, {"../catalog.v1.sha256.json": native_env.digest(path)}
                )

    def test_panda_transport_rejects_other_actuators_and_missing_views(self):
        arm = {
            "name": "panda",
            "arm_joint_names": [f"panda_joint{i}" for i in range(1, 8)],
            "hand_joint_names": ["panda_finger_joint1", "panda_finger_joint2"],
            "gripper_max_width_m": 0.08,
        }
        robot = {"arms": {"main": arm}, "gripper_mode": "binary"}
        env = {
            "robot": robot,
            "camera": {"enabled": True, "depth": True, "wrist": {"enabled": True}},
        }
        run.check_adapter(env)
        robot["gripper_mode"] = "incremental_position"
        run.check_adapter(env)
        for changed in (
            dict(robot, arms={"left": arm, "right": arm}),
            dict(robot, arms={"main": dict(arm, name="fr3_sharpa")}),
            dict(robot, arms={"main": dict(arm, gripper_max_width_m=None)}),
            dict(robot, gripper_mode="other"),
        ):
            with self.assertRaises(ValueError):
                run.check_adapter(dict(env, robot=changed))
        env["camera"]["wrist"]["enabled"] = False
        with self.assertRaises(ValueError):
            run.check_adapter(env)

    def test_short_budget_is_opt_in_and_native_scene_is_implicit(self):
        request = {
            "tier": {"difficulty": "offline"},
            "task": "F-DEV-01",
            "seed": 0,
            "scene": None,
            "method": "agent/unit",
            "checkpoint": "unit",
            "diagnostic_steps": None,
        }
        args = run.flags(request)
        self.assertNotIn("--scene", args)
        self.assertNotIn("--steps", args)
        run.check_budget(None, 100)
        run.check_budget(10, 100)
        self.assertEqual(
            run.flags(dict(request, diagnostic_steps=10))[-2:], ["--steps", "10"]
        )
        for invalid in (-1, 0, True, 1.5, 100, 101):
            with self.assertRaisesRegex(ValueError, "Diagnostic steps"):
                run.check_budget(invalid, 100)
