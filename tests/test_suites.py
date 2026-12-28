"""Run with tools/setup.ps1 to include the pinned LIBERO integration check."""
from collections import Counter
import json
import os
import unittest

from bench import suites


class TestSuites(unittest.TestCase):
    def test_schedule(self):
        rows = list(suites.cases())
        self.assertEqual(len(rows), 6500)
        self.assertEqual(len({(r["suite"], r["task_index"], r["init_index"]) for r in rows}), 6500)
        self.assertEqual(rows[0], dict(suite="libero_object", task_index=0, init_index=0, limit=280))
        self.assertEqual(rows[-1], dict(suite="libero_90", task_index=89, init_index=49, limit=400))
        self.assertEqual(Counter((r["suite"], r["limit"]) for r in rows), {
            ("libero_object", 280): 500,
            ("libero_spatial", 220): 500,
            ("libero_goal", 300): 500,
            ("libero_10", 520): 500,
            ("libero_90", 400): 4500,
        })
        self.assertTrue(all(r["suite"] != "libero_90" for r in rows[:2000]))
        for row in rows:
            suites._validate(row)

    def test_invalid_case_fails_before_world_creation(self):
        row = next(suites.cases())
        for changes in (dict(task_index=-1), dict(task_index=10), dict(init_index=50),
                        dict(init_index=False), dict(limit=281), dict(suite="libero_100"),
                        dict(hidden=True), dict(limit=280.0)):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                suites.start({**row, **changes})

    @unittest.skipUnless(os.environ.get("LIBERO_CONFIG_PATH"), "requires local LIBERO installation")
    def test_installed_inventory(self):
        manifest = json.loads(json.dumps(suites.inventory()))
        self.assertEqual(manifest["input_sha256"], suites.INPUT_SHA256)
        self.assertEqual(manifest["tasks"], 130)
        self.assertEqual(manifest["cases"], 6500)
        self.assertEqual(len(manifest["records"]), 130)
        for record in manifest["records"]:
            self.assertGreaterEqual(record["init_count"], 50)
            for key in ("bddl", "states"):
                self.assertEqual(len(record[key]["sha256"]), 64)
