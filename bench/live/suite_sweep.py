"""Local coverage of robosuite 1.4.0's stock single-arm registry.

Run --verify-native --plan-only in the simulator environment without constructing
an arena. Use --directory PATH --revision RUA_SHA --seeds 0 1 to run. Each trial
starts a fresh Python process. Resume with the same arguments and --resume.
The local horizon counts policy actions after ten settling commands at 20 Hz.
"""

import argparse
import hashlib
import json
import math
import os
import subprocess
import sys
import time
import uuid
from collections import Counter
from pathlib import Path
from typing import NamedTuple

from ._sweep import coverage, execute, key, outcome, with_prior_coverage

VERSION = "1.4.0"


class Task(NamedTuple):
    instruction: str
    reward_kind: str = "binary_sparse"
    tool: str = "PandaGripper"


# Descriptions of the public goals, never sampled object identities, poses or
# an action sequence. Reward type is for the evaluator's reports only.
TASKS = {
    "Lift": Task("Lift the cube above the table."),
    "Stack": Task("Stack the red cube on top of the green cube."),
    "Door": Task("Open the door."),
    "NutAssembly": Task("Place both nuts on their matching pegs.", "graded_sparse"),
    "NutAssemblySingle": Task("Place the nut on its matching peg."),
    "NutAssemblyRound": Task("Place the round nut on the round peg."),
    "NutAssemblySquare": Task("Place the square nut on the square peg."),
    "PickPlace": Task(
        "Put each of the four items in its matching bin compartment.", "graded_sparse"
    ),
    "PickPlaceSingle": Task("Put the item in its matching bin compartment."),
    "PickPlaceMilk": Task("Put the milk carton in its matching bin compartment."),
    "PickPlaceBread": Task("Put the bread in its matching bin compartment."),
    "PickPlaceCereal": Task("Put the cereal box in its matching bin compartment."),
    "PickPlaceCan": Task("Put the can in its matching bin compartment."),
    "Wipe": Task("Wipe all the marks off the table.", "tool_specific", "WipingGripper"),
}


def verify_native():
    """Read the actual registration table without calling make, reset or step."""
    import robosuite
    from robosuite.environments.base import REGISTERED_ENVS
    from robosuite.environments.manipulation.single_arm_env import SingleArmEnv

    if robosuite.__version__ != VERSION:
        raise RuntimeError("expected robosuite 1.4.0")
    names = {
        name
        for name, cls in REGISTERED_ENVS.items()
        if cls.__module__.startswith("robosuite.environments.")
        and issubclass(cls, SingleArmEnv)
    }
    if names != TASKS.keys():
        raise ValueError(
            f"unexpected single-arm registry: {sorted(names ^ TASKS.keys())}"
        )
    return sorted(names)


def plan(args):
    tasks = args.tasks or list(TASKS)
    if len(tasks) != len(set(tasks)) or set(tasks) - TASKS.keys():
        raise ValueError("unknown or repeated single-arm task")
    if len(set(args.seeds)) != len(args.seeds) or not all(
        0 <= s < 2**32 for s in args.seeds
    ):
        raise ValueError("expected distinct uint32 seeds")
    if min(args.horizon, args.timeout) <= 0:
        raise ValueError("expected positive horizon and timeout")
    jobs = []
    for trial, seed in enumerate(args.seeds):
        for name in tasks:
            spec = TASKS[name]
            row = {
                "suite": "robosuite",
                "version": VERSION,
                "task_id": name,
                "seed": seed,
                "trial": trial,
                "horizon": args.horizon,
                "warmup": 10,
                "hz": 20,
                "instruction": spec.instruction,
                "tool": spec.tool,
                "reward_kind": spec.reward_kind,
            }
            if spec.tool != "PandaGripper":
                if args.arm_gripper_only:
                    continue
                row["blocked"] = f"unsupported end effector: {spec.tool}"
            jobs.append(row)
    if not jobs:
        raise ValueError("no selected single-arm jobs")
    base = Path(__file__).parent
    return {
        "schema": 1,
        "revision": args.revision,
        "driver_revision": args.driver_revision,
        "driver_sha256": {
            n: hashlib.sha256((base / n).read_bytes()).hexdigest()
            for n in ("suite_osc.py", "libero.py", "_sweep.py", "suite_sweep.py")
        },
        "model": os.environ.get("RUA_MODEL_NAME", "Qwen2.5-3B-Instruct"),
        "turns": int(os.environ.get("RUA_MAX_TURNS", "6")),
        "timeout": args.timeout,
        "jobs": jobs,
    }


def report(header, rows):
    groups = {}
    for job in header["jobs"]:
        group = groups.setdefault(job["reward_kind"], Counter())
        group[outcome(rows.get(key(job)))] += 1
    return {**coverage(header, rows), "by_reward_kind": groups}


def validate(root, job, row):
    if (
        type(row["success"]) is not bool
        or row["end"] not in ("success", "horizon", "stopped")
        or type(row["steps"]) is not int
        or not 0 <= row["steps"] <= job["horizon"]
    ):
        raise ValueError("invalid worker outcome")
    sid = row["session"]
    if not isinstance(sid, str) or uuid.UUID(sid).hex != sid:
        raise ValueError("invalid session identifier")
    folder = root / sid
    events = [
        json.loads(line)
        for line in (folder / "events.jsonl").read_text(encoding="utf8").splitlines()
    ]
    if (
        len(events) < 3
        or events[0]["event"] != "begin"
        or events[-1]["event"] != "end"
        or events[-1]["failed"] is not False
        or events[0]["instruction"] != job["instruction"]
        or events[0]["horizon"] != job["horizon"]
        or events[0]["turns"] != int(os.environ.get("RUA_MAX_TURNS", "6"))
    ):
        raise ValueError("invalid RUA trace")
    calls = [event for event in events if event["event"] == "inference"]
    model = os.environ.get("RUA_MODEL_NAME", "Qwen2.5-3B-Instruct")
    if (
        not calls
        or any(c["model"] != model or not c["request_id"] for c in calls)
        or len({c["request_id"] for c in calls}) != len(calls)
    ):
        raise ValueError("invalid inference receipts")
    count = partial = 0
    success = False
    with (folder / "controls.jsonl").open(encoding="utf8") as stream:
        for count, line in enumerate(stream, 1):
            r = json.loads(line)
            if (
                success
                or r["step"] != count
                or type(r["done"]) is not bool
                or r["timeout"] is not (count == job["horizon"])
                or not math.isfinite(r["sparse_reward"])
            ):
                raise ValueError("inconsistent native trace")
            success = r["done"]
            partial += int(not success and r["sparse_reward"] > 0)
    end = "success" if success else "horizon" if count == job["horizon"] else "stopped"
    if (
        count != row["steps"]
        or end != row["end"]
        or success != row["success"]
        or partial != row["positive_reward_without_success_steps"]
    ):
        raise ValueError("worker result differs from native controls")
    return len(calls)


def worker(job, root, timeout):
    """Keep task/seed selection and ledger ownership outside the Session."""
    subdir = Path("attempts") / uuid.uuid4().hex
    attempt = root / subdir
    attempt.mkdir(parents=True)
    cmd = [
        sys.executable,
        "-B",
        "-u",
        "-m",
        "bench.live.suite_osc",
        "--task",
        job["task_id"],
        "--instruction",
        job["instruction"],
        "--seeds",
        str(job["seed"]),
        "--horizon",
        str(job["horizon"]),
        "--ledger-directory",
        str(attempt),
    ]
    result = dict(job, attempt=subdir.as_posix(), end="error", success=None)
    start = time.monotonic()
    # Single-object constructors sample a Python set. Fix hash iteration before import.
    env = dict(os.environ, RUA_RUN_DIR=str(root), PYTHONHASHSEED=str(job["seed"]))
    with (attempt / "worker.log").open("xb") as stream:
        try:
            process = subprocess.run(
                cmd,
                env=env,
                stdout=stream,
                stderr=subprocess.STDOUT,
                timeout=timeout,
                check=False,
            )
            result["returncode"] = process.returncode
            row = json.loads((attempt / "episodes.jsonl").read_bytes())
            if any(
                job[k] != row[k]
                for k in (
                    "suite",
                    "version",
                    "task_id",
                    "seed",
                    "horizon",
                    "instruction",
                    "warmup",
                    "hz",
                )
            ):
                raise ValueError("worker identity mismatch")
            if row["end"] == "incompatible" and row["success"] is None:
                result.update(
                    end="incompatible", error=row["error"], reason=row["reason"]
                )
            elif process.returncode or row["success"] is None:
                result["error"] = row.get("error", "WorkerExit")
            else:
                result["inferences"] = validate(root, job, row)
                for field in (
                    "session",
                    "steps",
                    "success",
                    "end",
                    "positive_reward_without_success_steps",
                ):
                    result[field] = row[field]
        except (
            ValueError,
            KeyError,
            TypeError,
            OSError,
            subprocess.TimeoutExpired,
        ) as exc:
            result.update(error=type(exc).__name__, success=None, end="error")
            stream.write(f"\n{type(exc).__name__}: {exc}\n".encode())
    result["elapsed_s"] = round(time.monotonic() - start, 3)
    return result


def parse(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--tasks",
        nargs="+",
        choices=tuple(TASKS),
        help="default: entire single-arm registry",
    )
    parser.add_argument(
        "--arm-gripper-only",
        action="store_true",
        help="exclude tasks requiring a different tool",
    )
    parser.add_argument("--seeds", type=int, nargs="+", default=[0])
    parser.add_argument(
        "--horizon", type=int, default=1000, help="local policy actions after warmup"
    )
    parser.add_argument("--timeout", type=int, default=1800)
    parser.add_argument("--directory", type=Path, default=os.environ.get("RUA_RUN_DIR"))
    parser.add_argument("--revision")
    parser.add_argument("--driver-revision")
    parser.add_argument("--plan-only", action="store_true")
    parser.add_argument("--verify-native", action="store_true")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--prior-coverage", type=Path)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--retry-errors", action="store_true")
    args = parser.parse_args(argv)
    if not args.plan_only and not (args.directory and args.revision):
        parser.error("--directory and --revision required for execution")
    return args


def main(argv=None):
    args = parse(argv)
    if args.verify_native:
        print(json.dumps({"native_single_arm": verify_native()}))
    header = with_prior_coverage(plan(args), args.prior_coverage)
    if args.plan_only:
        blocked = {
            key(j): dict(j, end="blocked", success=None)
            for j in header["jobs"]
            if "blocked" in j
        }
        print(json.dumps({"jobs": header["jobs"], **report(header, blocked)}, indent=2))
        return 0
    counts = execute(args, header, worker, report)
    print(json.dumps(counts))
    return int(any(counts["counts"][k] for k in ("error", "blocked", "incompatible")))


if __name__ == "__main__":
    raise SystemExit(main())
