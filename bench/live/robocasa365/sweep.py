"""Plan and resume RoboCasa365 sweeps. Only a single episode worker imports RUA or Gym."""

import argparse
import hashlib
import json
import os
import random
import subprocess
import sys
import time
import uuid
from collections import Counter
from pathlib import Path

from bench.live._sweep import execute, key, outcome, with_prior_coverage

from .catalog import TABLE, UPSTREAM, distribution, read_table, select


def _positive(value):
    n = int(value)
    if n <= 0:
        raise argparse.ArgumentTypeError("expected a positive integer")
    return n


def parse(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument(
        "--task-set",
        help="all (365 documented), without_horizon, or a RoboCasa task set",
    )
    group.add_argument("--tasks", nargs="+")
    parser.add_argument(
        "--splits", nargs="+", choices=("pretrain", "target"), default=["pretrain"]
    )
    parser.add_argument(
        "--arm-only", action="store_true", help="filter by upstream mobile requirement"
    )
    seeds = parser.add_mutually_exclusive_group()
    seeds.add_argument("--seeds", nargs="+", type=int)
    seeds.add_argument(
        "--samples",
        type=_positive,
        help="number of deterministic random scenario seeds",
    )
    parser.add_argument("--sample-seed", type=int, default=0)
    parser.add_argument(
        "--fallback-horizon",
        type=_positive,
        help="development budget only for tasks missing a registry horizon",
    )
    parser.add_argument("--directory", type=Path, default=os.environ.get("RUA_RUN_DIR"))
    parser.add_argument("--revision", help="frozen RUA revision for this sweep")
    parser.add_argument("--driver-revision", help="optional frozen CrossBench revision")
    parser.add_argument(
        "--limit", type=_positive, help="maximum new worker launches in this invocation"
    )
    parser.add_argument(
        "--timeout", type=_positive, default=1800, help="wall seconds per episode"
    )
    parser.add_argument(
        "--plan-only",
        action="store_true",
        help="offline coverage report without launching or writing",
    )
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--prior-coverage", type=Path)
    parser.add_argument(
        "--retry-errors",
        action="store_true",
        help="retry prior unscored execution errors on resume",
    )
    args = parser.parse_args(argv)
    if args.retry_errors and not args.resume:
        parser.error("--retry-errors requires --resume")
    if not args.plan_only and (not args.directory or not args.revision):
        parser.error("--directory and --revision are required to run a sweep")
    if len(args.splits) != len(set(args.splits)):
        parser.error("duplicate scene splits")
    if args.seeds and (len(args.seeds) != len(set(args.seeds)) or min(args.seeds) < 0):
        parser.error("expected unique nonnegative scenario seeds")
    return args


def plan(args):
    rows = read_table()
    if args.tasks:
        index = {row["task"]: row for row in rows}
        if len(set(args.tasks)) != len(args.tasks) or set(args.tasks) - index.keys():
            raise ValueError("unknown or duplicate documented task")
        rows = [index[task] for task in args.tasks]
    else:
        rows = select(rows, args.task_set)
    if args.arm_only:
        rows = [row for row in rows if not row["mobile"]]
    if not rows:
        raise ValueError("task selection is empty")
    seeds = args.seeds or [0]
    if args.samples:
        seeds = random.Random(args.sample_seed).sample(range(2**31), args.samples)
    jobs = []
    for trial, seed in enumerate(seeds):
        for split in args.splits:
            for task in rows:
                horizon = task["horizon"] or args.fallback_horizon
                jobs.append(
                    {
                        "suite": "robocasa365",
                        "task_id": task["task"],
                        "split": split,
                        "seed": seed,
                        "trial": trial,
                        "kind": task["kind"],
                        "mobile_required": task["mobile"],
                        "registry_horizon": task["horizon"],
                        "horizon": horizon,
                        "development_cap": task["horizon"] is None
                        and horizon is not None,
                    }
                )
    for job in jobs:
        if job["horizon"] is None:
            job["blocked"] = "MissingRegistryHorizon"
    code = Path(__file__).parent
    header = {
        "schema": 1,
        "order": "trial-split-task",
        "scenario_seeds": seeds,
        "robocasa": UPSTREAM,
        "catalog_sha256": hashlib.sha256(TABLE.read_bytes()).hexdigest(),
        "driver_sha256": {
            p: hashlib.sha256((code / p).read_bytes()).hexdigest()
            for p in ("runner.py", "adapter.py", "sweep.py", "../_sweep.py")
        },
        "revision": args.revision,
        "driver_revision": args.driver_revision,
        "model": os.environ.get("RUA_MODEL_NAME", "Qwen2.5-3B-Instruct"),
        "turns": int(os.environ.get("RUA_MAX_TURNS", "6")),
        "timeout": args.timeout,
        "distribution": distribution(rows),
        "jobs": jobs,
    }
    return header


def _validate(job, row, root):
    """Reject a partial worker receipt, crossed task identities and missing controls."""
    for field in (
        "suite",
        "task_id",
        "split",
        "seed",
        "registry_horizon",
        "horizon",
        "development_cap",
    ):
        if field not in row or row[field] != job[field]:
            raise ValueError(f"worker mismatch in {field}")
    if (
        type(row["success"]) is not bool
        or row["end"]
        not in {"success", "stopped", "terminated", "truncated", "horizon"}
        or row["success"] != (row["end"] == "success")
        or type(row["steps"]) is not int
        or not 0 < row["steps"] <= job["horizon"]
        or (row["end"] == "horizon" and row["steps"] != job["horizon"])
    ):
        raise ValueError("invalid episode outcome")
    session = row["session"]
    if not isinstance(session, str) or uuid.UUID(session).hex != session:
        raise ValueError("invalid session identifier")
    folder = root / session
    events = [
        json.loads(line)
        for line in (folder / "events.jsonl").read_text(encoding="utf8").splitlines()
    ]
    if (
        len(events) < 3
        or events[0]["event"] != "begin"
        or events[0]["horizon"] != job["horizon"]
        or events[0]["turns"] != int(os.environ.get("RUA_MAX_TURNS", "6"))
        or events[-1]["event"] != "end"
        or events[-1]["failed"] is not False
    ):
        raise ValueError("invalid RUA session trace")
    calls = [e for e in events if e["event"] == "inference"]
    if (
        not calls
        or any(
            not e["request_id"]
            or e["model"] != os.environ.get("RUA_MODEL_NAME", "Qwen2.5-3B-Instruct")
            for e in calls
        )
        or len({e["request_id"] for e in calls}) != len(calls)
    ):
        raise ValueError("missing or inconsistent local model receipts")
    with (folder / "controls.jsonl").open(encoding="utf8") as trace:
        count = 0
        for count, line in enumerate(trace, 1):
            action = json.loads(line)
            if action["step"] != count or type(action["success"]) is not bool:
                raise ValueError("invalid control sequence")
            if count < row["steps"] and (
                action["success"] or action["terminated"] or action["truncated"]
            ):
                raise ValueError("continued after termination")
        if count != row["steps"] or action["success"] != row["success"]:
            raise ValueError("inconsistent native outcome")
        terminal = (
            "success"
            if action["success"]
            else "terminated"
            if action["terminated"]
            else "truncated"
            if action["truncated"]
            else "horizon"
            if count == job["horizon"]
            else "stopped"
        )
        if terminal != row["end"]:
            raise ValueError("inconsistent stop reason")
    return len(calls)


def worker(job, root, timeout):
    """Isolate native process state, RNGs, Session and logs between trials."""
    subdir = Path("attempts") / uuid.uuid4().hex
    attempt = root / subdir
    attempt.mkdir(parents=True)
    cmd = [
        sys.executable,
        "-B",
        "-u",
        "-m",
        "bench.live.robocasa365.runner",
        "--directory",
        str(root),
        "--ledger-directory",
        str(attempt),
        "--task",
        job["task_id"],
        "--split",
        job["split"],
        "--seed",
        str(job["seed"]),
    ]
    if job["development_cap"]:
        cmd.extend(["--development-horizon", str(job["horizon"])])
    start = time.monotonic()
    result = dict(job, attempt=subdir.as_posix(), end="error", success=None)
    with (attempt / "worker.log").open("xb") as log:
        try:
            completed = subprocess.run(
                cmd, stdout=log, stderr=subprocess.STDOUT, timeout=timeout, check=False
            )
            result["returncode"] = completed.returncode
            receipt = attempt / "episodes.jsonl"
            if not receipt.exists():
                raise RuntimeError("no episode receipt")
            row = json.loads(receipt.read_text(encoding="utf8"))
            if completed.returncode or row["success"] is None:
                result["error"] = row.get("error", "WorkerExit")
            else:
                result["inferences"] = _validate(job, row, root)
                for field in ("end", "session", "steps", "success", "robocasa"):
                    result[field] = row[field]
        except (
            OSError,
            ValueError,
            KeyError,
            TypeError,
            RuntimeError,
            subprocess.TimeoutExpired,
        ) as exc:
            result.update(end="error", success=None, error=type(exc).__name__)
            log.write(f"\n{type(exc).__name__}: {exc}\n".encode())
    result["elapsed_s"] = round(time.monotonic() - start, 3)
    return result


def coverage(header, rows):
    """Keep failed attempts, blocked budgets and mobility limitations visible."""
    total, strata, rounds = Counter(), {}, {}
    for job in header["jobs"]:
        status = outcome(rows.get(key(job)))
        total[status] += 1
        condition = "mobile" if job["mobile_required"] else "stationary"
        budget = (
            "registered"
            if job["registry_horizon"]
            else "development"
            if job["development_cap"]
            else "no_horizon"
        )
        label = "/".join((job["split"], job["kind"], condition, budget))
        strata.setdefault(label, Counter())[status] += 1
        rounds.setdefault(str(job["trial"]), Counter())[status] += 1
    return {
        "requested": len(header["jobs"]),
        "counts": total,
        "by_group": strata,
        "by_trial": rounds,
    }


def main(argv=None):
    args = parse(argv)
    header = with_prior_coverage(plan(args), args.prior_coverage)
    if args.plan_only:
        blocked = {
            key(job): dict(job, end="blocked", success=None)
            for job in header["jobs"]
            if job["horizon"] is None
        }
        print(
            json.dumps(
                dict(distribution=header["distribution"], **coverage(header, blocked)),
                indent=2,
            )
        )
        return 0
    report = execute(args, header, worker, report=coverage)
    print(json.dumps(report))
    return int(bool(report["counts"]["error"] or report["counts"]["blocked"]))


if __name__ == "__main__":
    raise SystemExit(main())
