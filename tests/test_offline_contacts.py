"""A bilateral hold requires two fingers and the same movable root."""

import hashlib
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from tools.audit_libero_contacts import grasp_contacts, verified_episode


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
