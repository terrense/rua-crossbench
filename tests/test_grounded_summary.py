import unittest

from tools.grounded_summary import summarize


def record(name, task, seed, *, suite="a", success=False, revision="a", split=None):
    return {
        "id": name,
        "rua": revision,
        "driver": "adapter",
        "weights_sha256": "model",
        "benchmark": "gym",
        "trial": {"task_id": task, "suite": suite, "seed": seed, "split": split},
        "native": {"success": success},
        "trace": {
            "steps": [
                {"stage": "descend", "status": "blocked", "lift_requested": False}
            ],
            "comparisons": [{"novel": True}, {"novel": False}, {"other": 1}],
        },
    }


class SummaryTests(unittest.TestCase):
    def test_conditions_tasks_and_menu_choices_are_distinct(self):
        (summary,) = summarize(
            [
                record("a", 1, 0),
                record("b", 1, 1, success=True),
                record("c", 1, 0, suite="b"),
                record("d", 1, 0, split="second"),
            ]
        )
        self.assertEqual(summary["distinct_tasks"], 2)
        self.assertEqual(summary["tasks_with_success"], 1)
        self.assertEqual(summary["scored_conditions"], 4)
        self.assertEqual(summary["successes"], 1)
        self.assertEqual(summary["measured_choices"], 8)
        self.assertEqual(summary["choices_outside_menu"], 4)
        self.assertEqual(summary["blocked_by_stage"], {"descend": 4})
        self.assertEqual(summary["stationary_closure_requests"], 4)

    def test_same_condition_in_two_versions_stays_separate(self):
        first = record("a", "item", 0)
        second = record("b", "item", 0, revision="b")
        self.assertEqual(len(summarize([first, second])), 2)
        second["rua"] = first["rua"]
        with self.assertRaisesRegex(ValueError, "duplicate"):
            summarize([first, second])

    def test_panda_scene_changes_condition_not_task(self):
        rows = [record("a", 0, 0), record("b", 0, 0)]
        for row, scene in zip(rows, ["warehouse", "home"], strict=True):
            row["trial"] = {"task": "X", "scene": scene, "seed": 0, "mode": "offline"}
            row["native"] = {"status": "failure", "score": 30}
        (summary,) = summarize(rows)
        self.assertEqual(summary["distinct_tasks"], 1)
        self.assertEqual(summary["scored_conditions"], 2)
        self.assertEqual(summary["successes"], 0)
