"""Run RUA against native LIBERO with public language, RGB and Panda sensors.

Example with a configured local model and a fresh RUA_RUN_DIR:
    python -m bench.live.libero --suite libero_spatial --tasks 0 --trials 0

The defaults follow LIBERO's five zero controls and 600-step evaluation budget.
The two 256-square RGB streams are requested at RUA's input resolution.
"""

from __future__ import annotations

import argparse
import json
import os
from contextlib import contextmanager
from pathlib import Path

import numpy as np
from agent_harness.manipulation import rig
from agent_harness.manipulation.session import Session

# Public arena classes determine the calibrated camera and work plane. No task
# numbers, BDDL object names, goal predicates or simulator poses enter the policy.
_ARENAS = {
    "libero_floor_manipulation": "floor",
    "libero_tabletop_manipulation": "table",
    "libero_kitchen_tabletop_manipulation": "table",
    "libero_living_room_tabletop_manipulation": "living",
    "libero_study_tabletop_manipulation": "study",
}
_WARMUP = 5


def _vector(value, size):
    vector = np.asarray(value)
    if (
        vector.shape != (size,)
        or vector.dtype.kind not in "fiu"
        or not np.isfinite(vector).all()
    ):
        raise ValueError(f"expected {size} finite real values")
    return vector.astype(float, copy=True)


def observe(raw):
    """Whitelist and detach the two OpenGL cameras and three measured signals."""
    images = []
    for key in ("agentview_image", "robot0_eye_in_hand_image"):
        image = np.asarray(raw[key])
        if image.shape != (256, 256, 3) or image.dtype != np.uint8:
            raise ValueError("expected a 256-square RGB camera")
        images.append(image[::-1, ::-1].copy())
    quat = _vector(raw["robot0_eef_quat"], 4)  # robosuite exposes xyzw
    if not np.isclose(np.linalg.norm(quat), 1, atol=1e-4):
        raise ValueError("invalid hand quaternion")
    left, right = _vector(raw["robot0_gripper_qpos"], 2)
    return rig.normalize(
        {
            "pos": _vector(raw["robot0_eef_pos"], 3),
            "quat": quat,
            "opening": float(left - right),
            "images": tuple(images),
        }
    )


def action(osc):
    """One normalized OSC_POSE command including the Panda gripper."""
    command = _vector(osc, 7)
    if np.any(np.abs(command) > 1):
        raise ValueError("OSC_POSE controls must be within [-1, 1]")
    return command


@contextmanager
def _environment(suite, task_id, trial, seed):
    from libero.libero.envs import OffScreenRenderEnv
    from robosuite import macros

    if macros.IMAGE_CONVENTION != "opengl":
        raise ValueError("LIBERO adapter requires robosuite OpenGL images")
    if not 0 <= task_id < suite.get_num_tasks():
        raise ValueError("task index outside this suite")
    states = suite.get_task_init_states(task_id)
    if not 0 <= trial < len(states):
        raise ValueError("initial state index outside this task")
    env = OffScreenRenderEnv(
        bddl_file_name=suite.get_task_bddl_file_path(task_id),
        controller="OSC_POSE",
        control_freq=20,
        camera_names=["agentview", "robot0_eye_in_hand"],
        camera_heights=256,
        camera_widths=256,
        camera_depths=False,
    )
    try:
        env.seed(seed)
        env.reset()
        raw = env.set_init_state(states[trial])
        rig.configure(_ARENAS[env.problem_name.lower()])
        # LIBERO lifelong/metric.py excludes these settling steps from the budget.
        for _ in range(_WARMUP):
            raw, _, _, _ = env.step(np.zeros(7))
        yield env, raw
    finally:
        env.close()


def run_episode(suite, task_id, trial, *, horizon=600, seed=0):
    """Return evaluator telemetry. LIBERO's native step sets done to _check_success()."""
    if not 1 <= horizon <= 1000 - _WARMUP:
        raise ValueError("control budget outside the native horizon")
    with _environment(suite, task_id, trial, seed) as (env, raw):
        instruction = suite.get_task(task_id).language
        session = Session(instruction=instruction, horizon=horizon)
        try:
            steps = 0
            end = "horizon"
            with (session.path / "controls.jsonl").open("x", encoding="utf8") as log:
                for _ in range(horizon):
                    osc = session.step(observe(raw))
                    if osc is None:
                        end = "stopped"
                        break
                    command = action(osc)
                    raw, _, done, _ = env.step(command)
                    steps += 1
                    record = {
                        "step": steps,
                        "osc": command.tolist(),
                        "done": bool(done),
                    }
                    print(json.dumps(record, allow_nan=False), file=log)
                    if done:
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
    parser.add_argument("--suite", required=True)
    parser.add_argument("--tasks", nargs="+", type=int, required=True)
    parser.add_argument("--trials", nargs="+", type=int, required=True)
    parser.add_argument("--horizon", type=int, default=600)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--ledger-directory", type=Path)
    args = parser.parse_args(argv)
    for indices in (args.tasks, args.trials):
        if min(indices) < 0 or len(set(indices)) != len(indices):
            parser.error("indices must be distinct and nonnegative")
    if not 1 <= args.horizon <= 1000 - _WARMUP or not 0 <= args.seed < 2**32:
        parser.error("invalid budget or seed")
    from libero.libero import benchmark

    suite = benchmark.get_benchmark_dict()[args.suite]()
    root = Path(os.environ["RUA_RUN_DIR"])
    root.mkdir(parents=True, exist_ok=True)
    counts = {
        "requested": len(args.tasks) * len(args.trials),
        "successes": 0,
        "failures": 0,
        "errors": 0,
    }
    ledger_root = args.ledger_directory or root
    with (ledger_root / "episodes.jsonl").open("x", encoding="utf8") as ledger:
        for task_id in args.tasks:
            for trial in args.trials:
                row = {
                    "suite": args.suite,
                    "task_id": task_id,
                    "trial": trial,
                    "seed": args.seed,
                    "horizon": args.horizon,
                    "warmup": _WARMUP,
                }
                try:
                    result = run_episode(
                        suite, task_id, trial, horizon=args.horizon, seed=args.seed
                    )
                # Mark any upstream failure as unscored and return a nonzero exit code.
                except Exception as error:  # noqa: BLE001
                    counts["errors"] += 1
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
