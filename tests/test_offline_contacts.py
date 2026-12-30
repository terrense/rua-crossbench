"""A bilateral hold requires two fingers and the same movable root."""

import hashlib
import json
import sys
import unittest
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from tools.audit_libero_contacts import (
    _goal_pair,
    goal_report,
    grasp_contacts,
    replay,
    verified_episode,
)


def contacts(*pairs):
    model = SimpleNamespace(
        geom_name2id={"left": 0, "right": 1}.__getitem__,
        geom_bodyid=[0, 0, 1, 2, 3, 4],
        body_parentid=[0, 0, 0, 1, 0],
        body_jntnum=[0, 1, 1, 0, 0],
        body_jntadr=[-1, 0, 1, -1, -1],
        jnt_type=[0, 0],
    )
    data = SimpleNamespace(
        contact=[SimpleNamespace(geom1=a, geom2=b, dist=d) for a, b, d in pairs],
        ncon=len(pairs),
    )
    grip = SimpleNamespace(
        important_geoms={"left_finger": ["left"], "right_fingerpad": ["right"]}
    )
    return grasp_contacts(SimpleNamespace(model=model, data=data), grip)


class ContactTests(unittest.TestCase):
    def test_replay_checks_batch_and_selected_episode_before_using_session(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "episodes.jsonl"
            a = b'{"suite":"spatial","task_id":1,"trial":0,"seed":0}\r\n'
            b = b'{"suite":"spatial","task_id":1,"trial":1,"seed":0}'
            path.write_bytes(a + b)
            row = json.loads(b)
            record = {
                "trial": row,
                "source_sha256": hashlib.sha256(b).hexdigest(),
                "batch_row": 1,
                "batch_sha256": hashlib.sha256(a + b).hexdigest(),
            }
            self.assertEqual(verified_episode(path, record), row)
            for key, wrong in (
                ("batch_row", 0),
                ("batch_row", None),
                ("batch_sha256", "0" * 64),
                ("source_sha256", "0" * 64),
                ("trial", json.loads(a)),
            ):
                with self.subTest(key=key, wrong=wrong), self.assertRaises(ValueError):
                    verified_episode(path, {**record, key: wrong})
            path.write_bytes(a.replace(b"\r\n", b"\n") + b)
            with self.assertRaisesRegex(ValueError, "digest mismatch"):
                verified_episode(path, record)
            path.write_bytes(b)
            legacy = {"trial": row, "source_sha256": record["source_sha256"]}
            self.assertEqual(verified_episode(path, legacy), row)

    def test_two_different_bodies_do_not_make_a_hold(self):
        a, b = contacts((0, 2, 0), (3, 1, -0.001))
        self.assertTrue(a and b)
        self.assertFalse(a & b)

    def test_shared_body_including_fixed_child(self):
        a, b = contacts((0, 2, 0), (4, 1, -0.001))
        self.assertEqual(a & b, {1})

    def test_gap_finger_self_contact_and_world_are_not_held_bodies(self):
        self.assertEqual(
            contacts((2, 0, 0.01), (1, 0, -0.01), (0, 5, 0)), [set(), set()]
        )


class GoalAuditTests(unittest.TestCase):
    def setUp(self):
        model = SimpleNamespace(
            body_parentid=[0, 0, 0, 1, 0],
            body_jntnum=[0, 1, 1, 0, 0],
            body_jntadr=[-1, 0, 1, -1, -1],
            jnt_type=[0, 0],
        )
        self.plant = SimpleNamespace(
            parsed_problem={"goal_state": [["on", "part", "tray"]]},
            obj_body_id={"part": 3, "tray": 2, "fixed": 4, "alias": 1},
            sim=SimpleNamespace(model=model),
        )

    def test_abstains_on_ambiguous_unsupported_or_unmapped_goals(self):
        goal = ["In", "part", "tray"]
        for goals in (
            [],
            [goal, goal],
            [["on", "part"]],
            [["near", "part", "tray"]],
            [["on", "missing", "tray"]],
            [["on", "part", "fixed"]],
            [["on", "part", "alias"]],
        ):
            self.plant.parsed_problem["goal_state"] = goals
            self.assertIsNone(_goal_pair(self.plant))
        self.plant.parsed_problem["goal_state"] = [goal]
        self.assertEqual(_goal_pair(self.plant), (1, 2))
        self.assertEqual(
            goal_report([], {}, None), {"status": "abstained", "grasps": []}
        )

    def test_stage_contacts_and_rise_do_not_mix_different_roots(self):
        def grasp(seq, stage, status, **counts):
            return [
                {"event": "dispatch", "seq": seq - 1, "action": {"skill": "grasp"}},
                {
                    "event": "motion",
                    "seq": seq,
                    "receipt": {
                        "skill": "grasp",
                        "stage": stage,
                        "status": status,
                        "stage_steps": counts,
                        "steps": sum(counts.values()),
                    },
                },
            ]

        def sample(left, right, height):
            return (0, 0, left, right, {}, [0, height, 12345])

        trace = [
            {"event": "motion", "seq": 1, "receipt": {"skill": "move", "steps": 2}},
            *grasp(2, "descend", "blocked", transit=1, descend=2),
            *grasp(3, "lift", "reached", close=1, lift=2),
            *grasp(4, "close", "empty_closure", close=1),
            {"event": "dispatch", "seq": 4, "action": {"skill": "grasp"}},
        ]
        samples = {
            3: sample({1}, set(), 44),
            4: sample(set(), {2}, 44),
            5: sample(set(), set(), 44),
            6: sample({1}, {1}, 45),
            7: sample({1}, {1}, 135),
            8: sample(set(), {1}, 126),
            9: sample({2}, {2}, 49),
        }
        report = goal_report(trace, samples, _goal_pair(self.plant))
        blocked, lifted, wrong, unfinished = report["grasps"]
        self.assertTrue(blocked["blocked_descent"])
        self.assertFalse(blocked["descent_touched_target"])
        self.assertTrue(blocked["descent_touched_other"])
        self.assertTrue(blocked["receiver_touched"])
        self.assertIsNone(blocked["target_contact_at_close"])
        self.assertTrue(lifted["target_bilateral_at_close"])
        self.assertFalse(lifted["receiver_touched"])
        self.assertEqual(lifted["target_peak_rise_mm"], 90)
        self.assertEqual(lifted["target_contact_lift_samples"], 2)
        self.assertEqual(lifted["target_bilateral_lift_samples"], 1)
        self.assertFalse(wrong["target_contact_at_close"])
        self.assertTrue(wrong["other_contact_at_close"])
        self.assertIsNone(wrong["target_peak_rise_mm"])
        self.assertEqual(unfinished, {"seq": 5, "verified": False})
        for value in ("12345", "tray", "part"):
            self.assertNotIn(value, json.dumps(report))

    def test_opt_in_only_after_native_and_endpoint_checks(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        folder = root / ("a" * 32)
        folder.mkdir()

        def write(path, *events):
            data = b"".join(json.dumps(event).encode() + b"\n" for event in events)
            path.write_bytes(data)
            return hashlib.sha256(data).hexdigest()

        trial = {"suite": "synthetic", "task_id": 0, "trial": 1, "seed": 0}
        native = {"steps": 1, "success": False, "end": "stopped"}
        record = {
            "benchmark": "LIBERO",
            "submitted": False,
            "trial": trial,
            "native": native,
            "source_sha256": write(
                root / "episodes.jsonl", {**trial, **native, "session": folder.name}
            ),
            "controls_sha256": write(
                folder / "controls.jsonl", {"osc": [0], "step": 1, "done": False}
            ),
            "trace": {
                "sha256": write(
                    folder / "events.jsonl",
                    {
                        "event": "motion",
                        "seq": 1,
                        "receipt": {
                            "steps": 1,
                            "skill": "wait",
                            "actual_mm": [0, 0, 0],
                            "opening_mm": 42,
                        },
                    },
                    {"event": "end", "failed": False},
                )
            },
        }
        self.plant.robots = [SimpleNamespace(gripper=None)]
        self.plant.sim.data = SimpleNamespace(body_xpos=np.zeros((5, 3)))
        sensors = {"pos": np.zeros(3), "opening": 0.042}
        env = SimpleNamespace(env=self.plant, step=lambda _: (sensors, 0, False, {}))
        modules = {
            "libero.libero": SimpleNamespace(
                benchmark=SimpleNamespace(
                    get_benchmark_dict=lambda: {"synthetic": object}
                )
            ),
            "bench.live.libero": SimpleNamespace(
                _environment=lambda *_: nullcontext((env, None)),
                action=lambda x: x,
                observe=lambda x: x,
            ),
        }
        with (
            patch.dict(sys.modules, modules),
            patch(
                "tools.audit_libero_contacts.grasp_contacts",
                return_value=(set(), set()),
            ),
        ):
            baseline = replay(root, record)
            self.assertNotIn("goal_audit", baseline)
            result = replay(root, record, goal_audit=True)
            self.assertEqual(
                result.pop("goal_audit"), {"status": "resolved", "grasps": []}
            )
            self.assertEqual(json.dumps(result), json.dumps(baseline))
            sensors["opening"] = 0.05
            with self.assertRaisesRegex(ValueError, "aperture mismatch"):
                replay(root, record, goal_audit=True)
            env.step = lambda _: (sensors, 0, True, {})
            with self.assertRaisesRegex(ValueError, "termination mismatch"):
                replay(root, record, goal_audit=True)
