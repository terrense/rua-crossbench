"""A bilateral hold requires two fingers and the same movable root."""

import unittest
from types import SimpleNamespace

from tools.audit_libero_contacts import grasp_contacts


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
