"""Run with CROSSBENCH_RUN_WSL=1 to exercise real, networkless guests."""
import copy
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from bench import guest, jail


def frame(n, xyz=None, opening=12):
    return dict(seq=n, data={
        "xyz_mm": [100, 200, 300] if xyz is None else xyz,
        "opening_mm": opening, "image_sha256": f"{n:064x}", "instruction": "测量",
    })


MOVE = dict(skill="move", args=dict(x=123, y=120, z=110))


class TestPublicExperience(unittest.TestCase):
    def test_full_history_two_deltas(self):
        frames = [frame(0), frame(1, [101, 201, 299]), frame(2, opening=11),
                  frame(3, opening=11), frame(4, [95, 202, 310], 9)]
        history = [dict(frame=f, action=MOVE) for f in frames[:-1]]
        snapshot = copy.deepcopy(history)
        result = guest.memory(history, frames[-1])
        self.assertEqual(snapshot, history)
        self.assertEqual([x["seq"] for x in result["experience"]], list(range(4)))
        self.assertEqual(result["experience"][0], dict(
            seq=0, action=MOVE, before=dict(xyz_mm=[100, 200, 300], opening_mm=12),
            after=dict(xyz_mm=[101, 201, 299], opening_mm=12)))
        self.assertEqual(result["recent"], [
            dict(seq=2, delta_xyz_mm=[0, 0, 0], delta_opening_mm=0, unchanged=True),
            dict(seq=3, delta_xyz_mm=[-5, 2, 10], delta_opening_mm=-2, unchanged=False)])
        self.assertNotIn("image", json.dumps(result))
        self.assertNotIn("instruction", json.dumps(result))

    def test_incomplete_measurement_is_unknown(self):
        old = frame(0)
        old["data"]["xyz_mm"] = [True, 100, 200]
        new = frame(1)
        del new["data"]["opening_mm"]
        self.assertEqual(guest.memory([dict(frame=old, action=MOVE)], new)["recent"],
                         [dict(seq=0, delta_xyz_mm=None, delta_opening_mm=None, unchanged=None)])
        self.assertEqual(guest.memory([], frame(0)), {"experience": [], "recent": []})

    def test_wrong_order(self):
        with self.assertRaises(ValueError):
            guest.memory([dict(frame=frame(0), action=MOVE)], frame(2))

    def test_invalid_wire_values(self):
        for raw in (b'{"reply":{"x":2,"x":3}}', b'{"score":NaN}', b'{"secret":Infinity}',
                    b'{"value":2.0}', b'{"z":1e9}', b"0" * (jail.MAX_LINE + 1)):
            with self.subTest(raw=raw[:50]), self.assertRaises(ValueError):
                jail.strict_json(raw + b"\n")
        with self.assertRaises(ValueError):
            jail.strict_json(b'{"unfinished":true}')

    def test_refuse_non_public_envelopes_before_write(self):
        j = jail.Jail.__new__(jail.Jail)
        j.p = Mock()
        for obj in (dict(end=True, score=100), dict(end=1), dict(policy="oracle", budget=24),
                    dict(raw="{}", expected_action=MOVE), dict(seq=0, data={}, seed=1000),
                    dict(seq=0, data={"xyz_mm": [0.1, 1, 1]}), dict(seq=False, data={})):
            with self.subTest(msg=obj), self.assertRaises(ValueError):
                j.send(obj)
        j.p.stdin.write.assert_not_called()

    def test_package_allowlist(self):
        package = jail.pack()
        self.assertEqual(package["entry"], "guest")
        public = {x for x in package["code"] if not x.startswith("agent_harness/")}
        self.assertEqual(public, {"guest.py", "protocol.py","clone_verifier.py","bank.py","reason.py","recovery.py"})
        self.assertIn("agent_harness/agent/loop.py", package["code"])
        self.assertIn("agent_harness/runtime/ledger.py", package["code"])
        self.assertEqual(package, jail.pack())


@unittest.skipUnless(os.environ.get("CROSSBENCH_RUN_WSL") == "1", "opt-in WSL integration")
class TestRealGuests(unittest.TestCase):
    def setUp(self):
        runs = Path(__file__).resolve().parents[1] / "runs"
        runs.mkdir(exist_ok=True)
        self.folder = Path(tempfile.mkdtemp(prefix="guest-test-", dir=runs))

    def test_isolation_and_clean_reset(self):
        results = jail.probe(self.folder)
        self.assertEqual(len(results), 2)
        for result in results:
            self.assertEqual(result["runtime"]["uid"], 65534)
            self.assertTrue(all(result["checks"].values()))

    def start_guest(self, policy, budget):
        j = jail.Jail(jail.pack(), self.folder / (policy + ".err"))
        self.addCleanup(j.close)
        j.send(dict(policy=policy, budget=budget))
        self.assertEqual(j.recv(), {"listening": True})
        return j

    def end_guest(self, j):
        j.send({"end": True})
        self.assertEqual(j.p.wait(timeout=8), 0)
        self.assertEqual(j.inbox.get(timeout=5), b"")

    def test_bare_and_rua_broker_equivalence(self):
        from bench.protocol import interpret

        raw = json.dumps(MOVE)
        self.assertEqual(interpret(raw), MOVE)
        for policy in ("rua", "bare"):
            with self.subTest(policy=policy):
                history = []
                j = self.start_guest(policy, 24)
                for i in range(24):
                    current = frame(i, [100 + i, 200, 300], 8 - i % 4)
                    expected = dict(op="ask", view=current, history=history[-2:])
                    if policy == "rua":
                        expected["memory"] = guest.memory(history, current)
                    j.send(current)
                    self.assertEqual(j.recv(), expected)
                    j.send(dict(raw=raw))
                    self.assertEqual(j.recv(), dict(op="act", action=MOVE))
                    history.append(dict(frame=current, action=MOVE))
                self.end_guest(j)

    def test_end_during_model_wait(self):
        for policy in ("rua", "bare"):
            j = self.start_guest(policy, 24)
            j.send(frame(0))
            self.assertEqual(j.recv()["op"], "ask")
            self.end_guest(j)

    def test_end_before_first_frame(self):
        for policy in ("rua", "bare"):
            self.end_guest(self.start_guest(policy, 24))


if __name__ == "__main__":
    unittest.main()
