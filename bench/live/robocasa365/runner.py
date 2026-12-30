"""Run one local RUA Session against the native RoboCasa365 Gym contract."""

import argparse
import json
import os
import traceback
from pathlib import Path

import numpy as np

from .adapter import Policy

_PUBLIC = (
    "annotation.human.task_description",
    "state.gripper_qpos",
    "state.end_effector_position_relative",
    "state.end_effector_rotation_relative",
    "video.robot0_agentview_left",
    "video.robot0_eye_in_hand",
)


def _flag(value):
    if not isinstance(value, (bool, np.bool_)):
        raise TypeError("expected a boolean Gym flag")
    return bool(value)


def rollout(env, *, horizon, directory):
    """Own one Gym instance and one Session. Invalid runs raise, including on close."""
    policy = None
    controls = None
    try:
        if type(horizon) is not int or horizon < 1:
            raise ValueError("expected a positive action budget")
        observation, _ = env.reset()
        policy = Policy(horizon=horizon, directory=directory)
        steps = 0
        success = False
        reason = "horizon"
        while steps < horizon:
            action = policy.step({key: observation[key] for key in _PUBLIC})
            if action is None:
                if not steps:
                    raise RuntimeError("policy ended without a Gym action")
                reason = "stopped"
                break
            if not env.action_space.contains(action):
                raise ValueError("action outside the official Gym space")
            if controls is None:
                controls = (policy.session.path / "controls.jsonl").open(
                    "x", encoding="utf8"
                )
            command = {name: array.tolist() for name, array in action.items()}
            observation, _, terminated, truncated, info = env.step(action)
            steps += 1
            # The official Gym wrapper writes the native success predicate here.
            # Neither the predicate nor reward is sent to the next policy step.
            success = _flag(info["success"])
            terminated, truncated = _flag(terminated), _flag(truncated)
            record = {
                "step": steps,
                "action": command,
                "terminated": terminated,
                "truncated": truncated,
                "success": success,
            }
            print(json.dumps(record, allow_nan=False), file=controls, flush=True)
            if success or terminated or truncated:
                reason = (
                    "success"
                    if success
                    else ("terminated" if terminated else "truncated")
                )
                break
        return {
            "session": policy.session.path.name,
            "steps": steps,
            "horizon": horizon,
            "end": reason,
            "success": success,
        }
    finally:
        try:
            try:
                if controls is not None:
                    controls.close()
            finally:
                if policy is not None:
                    policy.close()
        finally:
            env.close()


def run(
    task, *, directory, seed, split="pretrain", max_steps=None, development_horizon=None
):
    """Select the public environment and dataset budget outside the policy."""
    import gymnasium as gym
    import robocasa
    from robocasa.utils.dataset_registry_utils import get_task_horizon

    if robocasa.__version__ != "1.0.1":
        raise RuntimeError("expected RoboCasa 1.0.1")
    if split not in ("pretrain", "target"):
        raise ValueError("unknown split")
    if development_horizon is None:
        official = get_task_horizon(task)
        limit = official
    else:
        from .catalog import read_table, select

        if type(development_horizon) is not int or development_horizon <= 0:
            raise ValueError("expected a positive development horizon")
        if task not in {r["task"] for r in select(read_table(), "without_horizon")}:
            raise ValueError(
                "development horizon only applies to documented tasks without a registry budget"
            )
        official = None
        limit = development_horizon
    if max_steps is not None and (type(max_steps) is not int or max_steps < 1):
        raise ValueError("expected a positive step cap")
    limit = min(limit, max_steps) if max_steps is not None else limit
    env = gym.make("robocasa/" + task, split=split, seed=seed)
    summary = rollout(env, horizon=limit, directory=directory)
    return {
        **summary,
        "task": task,
        "split": split,
        "seed": seed,
        "registry_horizon": official,
        "development_cap": official is None or limit < official,
        "robocasa": robocasa.__version__,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tasks", "--task", nargs="+", required=True)
    parser.add_argument("--directory", type=Path, default=os.environ.get("RUA_RUN_DIR"))
    parser.add_argument("--seeds", "--seed", type=int, nargs="+", default=[0])
    parser.add_argument("--split", choices=("pretrain", "target"), default="pretrain")
    parser.add_argument("--max-steps", type=int)
    parser.add_argument("--development-horizon", type=int)
    parser.add_argument("--ledger-directory", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if not args.directory:
        parser.error("--directory or RUA_RUN_DIR required")
    if len(set(args.tasks)) != len(args.tasks) or len(set(args.seeds)) != len(
        args.seeds
    ):
        parser.error("duplicate tasks or seeds")
    args.directory.mkdir(parents=True, exist_ok=True)
    counts = {
        "requested": len(args.tasks) * len(args.seeds),
        "successes": 0,
        "failures": 0,
        "errors": 0,
    }
    ledger_dir = args.ledger_directory or args.directory
    with (ledger_dir / "episodes.jsonl").open("x", encoding="utf8") as ledger:
        for task in args.tasks:
            for trial, seed in enumerate(args.seeds):
                row = {
                    "suite": "robocasa365",
                    "task_id": task,
                    "trial": trial,
                    "seed": seed,
                    "split": args.split,
                    "max_steps": args.max_steps,
                }
                try:
                    result = run(
                        task,
                        directory=args.directory,
                        seed=seed,
                        split=args.split,
                        max_steps=args.max_steps,
                        development_horizon=args.development_horizon,
                    )
                except Exception as error:  # noqa: BLE001 - preserve the failed episode and continue the sweep
                    counts["errors"] += 1
                    if args.ledger_directory:
                        traceback.print_exc()
                    row.update(end="error", error=type(error).__name__, success=None)
                    print(f"{type(error).__name__}: {error}", flush=True)
                else:
                    row.update(result)
                    counts["successes" if result["success"] else "failures"] += 1
                line = json.dumps(row, allow_nan=False)
                print(line, file=ledger, flush=True)
                print(line, flush=True)
    print(json.dumps(counts))
    return int(bool(counts["errors"]))


if __name__ == "__main__":
    raise SystemExit(main())
