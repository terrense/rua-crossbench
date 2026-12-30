"""Run all five disjoint LIBERO suites in initial-state order, with restartable receipts."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
import uuid
from collections import Counter
from pathlib import Path

from bench.live._sweep import coverage, execute, key, outcome, with_prior_coverage

SUITES = ("libero_spatial", "libero_object", "libero_goal", "libero_10", "libero_90")


def inventory(registry):
    """Only counts cross into scheduling. Simulator states stay in LIBERO."""
    result = {}
    for name in SUITES:
        suite = registry[name]()
        counts = []
        for task in range(suite.get_num_tasks()):
            if not Path(suite.get_task_bddl_file_path(task)).is_file():
                raise FileNotFoundError(f"missing public task file {name}/{task}")
            counts.append(len(suite.get_task_init_states(task)))
        if not counts or min(counts) < 1:
            raise ValueError("empty suite or task")
        result[name] = counts
    return result


def schedule(counts, seed, horizon):
    return [
        {
            "suite": name,
            "task_id": task,
            "trial": trial,
            "seed": seed,
            "horizon": horizon,
            "warmup": 5,
        }
        for trial in range(max(map(max, counts.values())))
        for task in range(max(map(len, counts.values())))
        for name, sizes in counts.items()
        if task < len(sizes) and trial < sizes[task]
    ]


def validate(job, row, root):
    if any(row[k] != v for k, v in job.items()):
        raise ValueError("crossed episode identity")
    if (
        type(row["success"]) is not bool
        or row["end"] not in {"success", "stopped", "horizon"}
        or row["success"] != (row["end"] == "success")
        or type(row["steps"]) is not int
        or not 0 < row["steps"] <= job["horizon"]
        or (row["end"] == "horizon" and row["steps"] != job["horizon"])
    ):
        raise ValueError("invalid native outcome")
    if uuid.UUID(row["session"]).hex != row["session"]:
        raise ValueError("invalid session identifier")
    folder = root / row["session"]
    events = [
        json.loads(line) for line in (folder / "events.jsonl").read_bytes().splitlines()
    ]
    calls = [e for e in events if e["event"] == "inference"]
    if (
        not calls
        or events[0]["event"] != "begin"
        or events[0]["horizon"] != job["horizon"]
        or events[0]["turns"] != int(os.environ.get("RUA_MAX_TURNS", "6"))
        or events[-1]["event"] != "end"
        or events[-1]["failed"] is not False
        or len({c["request_id"] for c in calls}) != len(calls)
        or any(
            not c["request_id"] or c["model"] != os.environ["RUA_MODEL_NAME"]
            for c in calls
        )
    ):
        raise ValueError("invalid RUA trace or model receipt")
    controls = (folder / "controls.jsonl").read_bytes().splitlines()
    if len(controls) != row["steps"]:
        raise ValueError("incomplete command trace")
    for i, line in enumerate(controls, 1):
        control = json.loads(line)
        if (
            control["step"] != i
            or control["done"] is not (i == len(controls) and row["success"])
            or len(control["osc"]) != 7
            or not all(-1 <= x <= 1 for x in control["osc"])
        ):
            raise ValueError("invalid LIBERO command or termination")
    return len(calls)


def worker(job, root, timeout):
    attempt = root / "attempts" / uuid.uuid4().hex
    attempt.mkdir(parents=True)
    cmd = [
        sys.executable,
        "-B",
        "-u",
        "-m",
        "bench.live.libero",
        "--suite",
        job["suite"],
        "--tasks",
        str(job["task_id"]),
        "--trials",
        str(job["trial"]),
        "--seed",
        str(job["seed"]),
        "--horizon",
        str(job["horizon"]),
        "--ledger-directory",
        str(attempt),
    ]
    start = time.monotonic()
    result = dict(
        job, end="error", success=None, attempt=attempt.relative_to(root).as_posix()
    )
    with (attempt / "worker.log").open("xb") as log:
        try:
            proc = subprocess.run(
                cmd,
                env=dict(os.environ, RUA_RUN_DIR=str(root)),
                stdout=log,
                stderr=subprocess.STDOUT,
                timeout=timeout,
                check=False,
            )
            result["returncode"] = proc.returncode
            row = json.loads((attempt / "episodes.jsonl").read_bytes())
            if proc.returncode or row["success"] is None:
                result["error"] = row.get("error", "WorkerExit")
            else:
                result["inferences"] = validate(job, row, root)
                for field in ("end", "steps", "session", "success"):
                    result[field] = row[field]
        except (
            OSError,
            ValueError,
            TypeError,
            KeyError,
            IndexError,
            AttributeError,
            subprocess.TimeoutExpired,
        ) as err:
            result["error"] = type(err).__name__
            log.write(f"\n{err}\n".encode())
    result["elapsed_s"] = round(time.monotonic() - start, 3)
    return result


def report(header, rows):
    groups = {}
    for job in header["jobs"]:
        groups.setdefault(job["suite"], Counter())[outcome(rows.get(key(job)))] += 1
    return dict(coverage(header, rows), by_suite=groups)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--directory", type=Path, required=True)
    p.add_argument("--revision", required=True)
    p.add_argument("--driver-revision", required=True)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--horizon", type=int, default=600)
    p.add_argument("--timeout", type=int, default=1800)
    p.add_argument("--limit", type=int)
    p.add_argument("--prior-coverage", type=Path)
    p.add_argument("--resume", action="store_true")
    p.add_argument("--retry-errors", action="store_true")
    p.add_argument("--plan-only", action="store_true")
    args = p.parse_args()
    if not 1 <= args.horizon <= 995 or not 0 <= args.seed < 2**32 or args.timeout <= 0:
        p.error("invalid command budget, seed or timeout")
    from libero.libero import benchmark

    counts = inventory(benchmark.get_benchmark_dict())
    jobs = schedule(counts, args.seed, args.horizon)
    header = {
        "schema": 1,
        "revision": args.revision,
        "driver_revision": args.driver_revision,
        "counts": counts,
        "model": os.environ["RUA_MODEL_NAME"],
        "turns": int(os.environ.get("RUA_MAX_TURNS", "6")),
        "interface": os.environ.get("RUA_CONTROL_INTERFACE", "metric"),
        "code": {
            f: hashlib.sha256(Path(__file__).with_name(f).read_bytes()).hexdigest()
            for f in ("libero_sweep.py", "libero.py", "_sweep.py")
        },
        "timeout": args.timeout,
        "jobs": jobs,
    }
    header = with_prior_coverage(header, args.prior_coverage)
    print(json.dumps(report(header, {})), flush=True)
    if not args.plan_only:
        result = execute(args, header, worker, report)
        print(json.dumps(result))
        return int(bool(result["counts"]["error"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
