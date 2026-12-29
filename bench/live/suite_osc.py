"""Local robosuite 1.4 control for a single Panda on the public TableArena.

Use with tasks whose sparse reward is positive exactly at native success.
The operator supplies the public language instruction separately from the
environment name. Results are local diagnostics.
"""

import argparse
import json
import os
import random
from contextlib import contextmanager
from pathlib import Path

import numpy as np
from agent_harness.manipulation import rig
from agent_harness.manipulation.session import Session

from bench.live.libero import action, observe

VERSION = "1.4.0"
HZ = 20
WARMUP = 10
DEFAULT_HORIZON = 200


def _configure(env):
    # Read only the static public fixture and controller contract. Never
    # inspect simulator state, scene objects or the task's sampled placement.
    if env.action_dim != 7 or len(env.robots) != 1:
        raise ValueError("expected one Panda with seven OSC controls")
    low, high = env.action_spec
    if not np.array_equal(low, -np.ones(7)) or not np.array_equal(high, np.ones(7)):
        raise ValueError("expected normalized OSC controls")
    origin, camera, quat = rig.PROFILES["suite_table"]
    arena = env.model.mujoco_arena
    if type(arena).__name__ != "TableArena" or not np.allclose(
        arena.table_offset, origin
    ):
        raise ValueError("unsupported work surface")
    view = arena.worldbody.find("camera[@name='agentview']")
    if (
        view is None
        or float(view.get("fovy", "45")) != 45
        or not np.allclose(list(map(float, view.attrib["pos"].split())), camera)
        or not np.allclose(list(map(float, view.attrib["quat"].split())), quat)
    ):
        raise ValueError("unsupported agentview calibration")
    rig.configure("suite_table")


def _step(env, command, *, last):
    raw, reward, timeout, _ = env.step(command)
    # robosuite 1.4 sets done at its horizon, independently of task success.
    success = bool(env._check_success())
    if not np.isfinite(reward) or success != bool(reward > 0):
        raise RuntimeError("sparse reward and native success disagree")
    if bool(timeout) != last:
        raise RuntimeError("native horizon mismatch")
    return raw, success, bool(timeout)


@contextmanager
def _environment(task, seed, horizon):
    import robosuite as suite
    from robosuite import macros

    if suite.__version__ != VERSION or macros.IMAGE_CONVENTION != "opengl":
        raise RuntimeError("expected robosuite 1.4.0 with OpenGL image convention")
    random.seed(seed)
    np.random.seed(seed)
    env = suite.make(
        task,
        robots="Panda",
        controller_configs=suite.load_controller_config(default_controller="OSC_POSE"),
        control_freq=HZ,
        horizon=horizon + WARMUP,
        ignore_done=False,
        has_renderer=False,
        has_offscreen_renderer=True,
        camera_names=["agentview", "robot0_eye_in_hand"],
        camera_heights=256,
        camera_widths=256,
        use_camera_obs=True,
        camera_depths=False,
        use_object_obs=False,
        reward_shaping=False,
    )
    try:
        env.reset()
        _configure(env)
        # Same open-gripper settling protocol as the historical local control.
        for _ in range(WARMUP):
            raw, success, _ = _step(env, np.array([0.0] * 6 + [-1.0]), last=False)
            if success:
                raise RuntimeError("success during reset")
        yield env, raw
    finally:
        env.close()


def run_episode(task, instruction, *, seed, horizon=DEFAULT_HORIZON):
    if not task or not instruction.strip() or not 0 <= seed < 2**32 or horizon < 1:
        raise ValueError(
            "expected task, public instruction, uint32 seed and positive horizon"
        )
    with _environment(task, seed, horizon) as (env, raw):
        session = Session(instruction=instruction, horizon=horizon)
        try:
            steps, end = 0, "horizon"
            with (session.path / "controls.jsonl").open("x", encoding="utf8") as log:
                for _ in range(horizon):
                    osc = session.step(observe(raw))
                    if osc is None:
                        end = "stopped"
                        break
                    command = action(osc)
                    steps += 1
                    raw, success, timeout = _step(env, command, last=steps == horizon)
                    # Keep LIBERO's done field as a task-completion flag.
                    record = {
                        "step": steps,
                        "osc": command.tolist(),
                        "done": success,
                        "timeout": timeout,
                    }
                    print(json.dumps(record, allow_nan=False), file=log)
                    if success:
                        end = "success"
                        break
            return {
                "session": session.path.name,
                "steps": steps,
                "end": end,
                "success": end == "success",
            }
        finally:
            session.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task", required=True)
    parser.add_argument("--instruction", required=True)
    parser.add_argument("--seeds", type=int, nargs="+", required=True)
    parser.add_argument("--horizon", type=int, default=DEFAULT_HORIZON)
    args = parser.parse_args(argv)
    if len(set(args.seeds)) != len(args.seeds) or not all(
        0 <= s < 2**32 for s in args.seeds
    ):
        parser.error("seeds must be distinct uint32 values")
    if args.horizon < 1 or not args.task.strip() or not args.instruction.strip():
        parser.error("provide a task, public instruction and positive horizon")
    root = Path(os.environ["RUA_RUN_DIR"])
    root.mkdir(parents=True, exist_ok=True)
    counts = {"requested": len(args.seeds), "successes": 0, "failures": 0, "errors": 0}
    with (root / "episodes.jsonl").open("x", encoding="utf8") as ledger:
        for trial, seed in enumerate(args.seeds):
            row = {
                "suite": "robosuite",
                "version": VERSION,
                "task_id": args.task,
                "trial": trial,
                "seed": seed,
                "horizon": args.horizon,
                "warmup": WARMUP,
                "hz": HZ,
                "instruction": args.instruction,
            }
            try:
                result = run_episode(
                    args.task, args.instruction, seed=seed, horizon=args.horizon
                )
            # Record any simulator or policy error as unscored and exit nonzero.
            except Exception as exc:  # noqa: BLE001
                counts["errors"] += 1
                row.update(end="error", error=type(exc).__name__, success=None)
                print(f"{type(exc).__name__}: {exc}", flush=True)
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
