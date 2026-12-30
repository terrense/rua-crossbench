"""Read-only progress from complete ledger lines, independent of the worker's last batch."""

import argparse
import json
from collections import Counter
from pathlib import Path


def _id(row):
    if "suite" not in row:
        return row["name"]
    return row["suite"], row["task_id"], row.get("split"), row["trial"], row["seed"]


def _partition(job):
    if "suite" not in job:
        return f"panda/{job['scene']}"
    if job["suite"] == "robocasa365":
        budget = "development" if job.get("development_cap") else "registered"
        return f"{job['suite']}/{job['split']}/{budget}"
    return job["suite"]


def _result(row):
    if "suite" not in row:
        if row.get("score") is None:
            return "unscored"
        if not 0 <= row["score"] <= 100:
            raise ValueError("invalid native score")
        return "success" if row["status"] == "success" else "failure"
    outcome = row["end"]
    if row["success"] is None:
        if outcome not in {"blocked", "incompatible", "unsupported", "error"}:
            raise ValueError("unknown exclusion")
        return outcome
    if row["success"] is not (outcome == "success"):
        raise ValueError("inconsistent termination")
    return "success" if row["success"] else "failure"


def summarize(plan, stream):
    jobs = {_id(job): job for job in plan["jobs"]}
    if not jobs or len(jobs) != len(plan["jobs"]):
        raise ValueError("invalid job inventory")
    groups = {}
    seen = set()
    partial = False
    for job in jobs.values():
        groups.setdefault(_partition(job), Counter())["planned"] += 1
    for line in stream:
        if not line.endswith(b"\n"):
            partial = True
            break
        row = json.loads(line)
        index = _id(row)
        if index in seen or index not in jobs:
            raise ValueError("duplicate or unknown receipt")
        job = jobs[index]
        if any(k not in row or row[k] != v for k, v in job.items()):
            raise ValueError("receipt differs from frozen job")
        seen.add(index)
        groups[_partition(job)][_result(row)] += 1
    for counts in groups.values():
        received = sum(n for key, n in counts.items() if key != "planned")
        counts["pending"] = counts["planned"] - received
        counts["scored"] = counts["success"] + counts["failure"]
    return {
        "revision": plan["revision"],
        "driver": plan.get("driver_revision", plan.get("driver")),
        "unfinished_line": partial,
        "groups": groups,
    }


def snapshot(root):
    native = (root / "panda.json").is_file()
    plan = root / ("panda.json" if native else "plan.json")
    ledger = root / ("native.jsonl" if native else "episodes.jsonl")
    header = json.loads(plan.read_bytes())
    if not ledger.is_file():
        return summarize(header, [])
    with ledger.open("rb") as stream:
        return summarize(header, stream)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("roots", nargs="+", type=Path)
    args = parser.parse_args()
    print(json.dumps([snapshot(path) for path in args.roots], indent=2))
