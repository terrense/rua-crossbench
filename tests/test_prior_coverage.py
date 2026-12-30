import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from bench.live._sweep import execute, key, with_prior_coverage
from tools.sweep_status import summarize, write_coverage


def record(job, **status):
    return (json.dumps(dict(job, **status)) + "\n").encode()


class TestTaskOrder(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        self.source = self.root / "prior.json"
        self.header = {
            "revision": "new",
            "timeout": 10,
            "jobs": [
                {"suite": "suite", "task_id": k, "seed": t, "trial": t}
                for t in range(2)
                for k in range(6)
            ],
        }

    def test_new_tasks_first_without_leaking_results_or_dropping_seeds(self):
        jobs = self.header["jobs"]
        old = summarize(
            self.header,
            [
                record(jobs[0], end="success", success=True),
                record(jobs[1], end="stopped", success=False),
                record(jobs[6], end="stopped", success=False),
                record(jobs[2], end="error", success=None),
            ],
        )
        stats = old["task_coverage"]
        self.assertEqual(
            (stats["planned"], stats["scored"], stats["with_any_success"]), (6, 2, 1)
        )
        write_coverage(self.source, [old, old])
        self.assertEqual(
            json.loads(self.source.read_bytes()),
            {"schema": 1, "scored_tasks": [["suite", 0], ["suite", 1]]},
        )
        with self.assertRaises(FileExistsError):
            write_coverage(self.source, [old])
        header = with_prior_coverage(self.header, self.source)
        self.assertEqual([j["task_id"] for j in header["jobs"][:6]], [2, 3, 4, 1, 5, 0])
        self.assertEqual({key(j) for j in header["jobs"]}, {key(j) for j in jobs})
        self.assertEqual(len(header["jobs"]), len(jobs))
        self.assertTrue(all(j["trial"] == 0 for j in header["jobs"][:6]))
        self.assertIs(with_prior_coverage(self.header, None), self.header)

    def test_resume_rejects_replaced_snapshot(self):
        self.source.write_text('{"schema":1,"scored_tasks":[["suite",0]]}')
        args = SimpleNamespace(
            directory=self.root / "batch", limit=1, resume=False, retry_errors=False
        )

        def worker(job, root, timeout):
            return dict(job, end="stopped", success=False)

        h = with_prior_coverage(self.header, self.source)
        self.assertEqual(execute(args, h, worker)["counts"]["pending"], 11)
        args.resume = True
        self.assertEqual(execute(args, h, worker)["counts"]["pending"], 10)
        self.source.write_text('{"schema":1,"scored_tasks":[["suite",1]]}')
        with self.assertRaisesRegex(ValueError, "frozen plan"):
            execute(args, with_prior_coverage(self.header, self.source), worker)

    def test_scenes_and_splits_do_not_inflate_task_count(self):
        jobs = [
            {"name": str(i), "task": "A", "seed": 0, "scene": scene}
            for i, scene in enumerate(["home", "lab"])
        ]
        snap = summarize(
            {"revision": "x", "jobs": jobs},
            [record(j, status="failure", score=0) for j in jobs],
        )
        self.assertEqual(snap["task_coverage"]["scored"], 1)
        jobs = [
            {
                "suite": "robocasa365",
                "task_id": "one",
                "split": split,
                "seed": 0,
                "trial": 0,
            }
            for split in ["target", "pretrain"]
        ]
        snap = summarize(
            {"revision": "x", "jobs": jobs},
            [record(j, success=True, end="success") for j in jobs],
        )
        self.assertEqual(snap["task_coverage"]["scored"], 1)

    def test_wrong_task_inventory_does_not_reorder(self):
        self.source.write_text('{"schema":1,"scored_tasks":[["unrelated",10]]}')
        with self.assertRaisesRegex(ValueError, "no tasks"):
            with_prior_coverage(self.header, self.source)
