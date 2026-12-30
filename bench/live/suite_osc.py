"""Local single-Panda evaluation. Native success and scalar reward are separate."""

import argparse
import json
import os
import random
import traceback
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


class IncompatibleRig(ValueError):
    """A public camera, actuator or work surface differs from the supported rig."""


def _configure(env):
    # Read only the static public fixture and controller contract. Never
    # inspect simulator state, scene objects or the task's sampled placement.
    if env.action_dim != 7 or len(env.robots) != 1:
        raise IncompatibleRig("expected one Panda with seven OSC controls")
    low, high = env.action_spec
    if not np.array_equal(low, -np.ones(7)) or not np.array_equal(high, np.ones(7)):
        raise IncompatibleRig("expected normalized OSC controls")
    origin, camera, quat = rig.PROFILES["suite_table"]
    arena = env.model.mujoco_arena
    # Public 1.4.0 arena XML and fixed camera overrides. The policy frame
    # stays centred on the world XY origin, even for offset work surfaces.
    surfaces = {
        "TableArena": (
            "table_offset",
            origin[2],
            [
                (camera, quat),
                (
                    (0.5986131746834771, -4.392035683362857e-09, 1.5903500240372423),
                    (
                        0.6380177736282349,
                        0.3048497438430786,
                        0.30484986305236816,
                        0.6380177736282349,
                    ),
                ),
            ],
        ),
        "PegsArena": ("table_offset", 0.82, [(camera, quat)]),
        "BinsArena": ("table_top_abs", 0.8, [((1.0, 0.0, 1.75), quat)]),
    }
    surface = surfaces.get(type(arena).__name__)
    if surface is None:
        raise IncompatibleRig("unsupported work surface")
    attribute, height, views = surface
    offset = np.asarray(getattr(arena, attribute, None))
    if offset.shape != (3,) or not np.isclose(offset[2], height):
        raise IncompatibleRig("unsupported work surface height")
    view = arena.worldbody.find("camera[@name='agentview']")
    if view is None or view.get("mode", "fixed") != "fixed":
        raise IncompatibleRig("missing fixed agentview")
    try:
        position = tuple(map(float, view.attrib["pos"].split()))
        rotation = tuple(map(float, view.attrib["quat"].split()))
        fov = float(view.get("fovy", "45"))
    except (KeyError, ValueError) as exc:
        raise IncompatibleRig("incomplete agentview calibration") from exc
    if (
        fov != 45
        or len(position) != 3
        or len(rotation) != 4
        or not any(
            np.allclose(position, p) and np.allclose(rotation, r) for p, r in views
        )
    ):
        raise IncompatibleRig("unsupported agentview calibration")
    if (
        height == origin[2]
        and np.allclose(position, camera)
        and np.allclose(rotation, quat)
    ):
        rig.configure("suite_table")
    else:
        # Public Panda eye_in_hand and grip_site offsets, in metres.
        rig.configure_public(
            origin=(0.0, 0.0, height),
            camera=position,
            wxyz=rotation,
            span=2 * np.tan(np.deg2rad(fov / 2)),
            wrist_offset=(0.05, 0, -0.097),
            wrist_wxyz=(0, 0.707108, 0.707108, 0),
        )


def _step(env, command, *, last):
    raw, reward, timeout, _ = env.step(command)
    # robosuite 1.4 sets done at its horizon, independently of task success.
    success = env._check_success()
    if not isinstance(success, (bool, np.bool_)) or not isinstance(
        timeout, (bool, np.bool_)
    ):
        raise TypeError("malformed native flags")
    # Multiple objects may yield a positive sparse reward before completion.
    if not np.isscalar(reward) or not np.isfinite(reward):
        raise RuntimeError("invalid sparse reward")
    if bool(timeout) != last:
        raise RuntimeError("native horizon mismatch")
    return raw, bool(success), bool(timeout), float(reward)


@contextmanager
def _environment(task, seed, horizon):
    import robosuite as suite
    from robosuite import macros

    if suite.__version__ != VERSION:
        raise RuntimeError("expected robosuite 1.4.0")
    if macros.IMAGE_CONVENTION != "opengl":
        raise IncompatibleRig("expected OpenGL image convention")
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
            raw, success, _, _ = _step(env, np.array([0.0] * 6 + [-1.0]), last=False)
            if success:
                raise RuntimeError("success during reset")
        for key in ("agentview_image", "robot0_eye_in_hand_image"):
            frame = np.asarray(raw.get(key))
            if frame.shape != (256, 256, 3) or frame.dtype != np.uint8:
                raise IncompatibleRig("missing public 256-square RGB camera")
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
            partial = 0
            with (session.path / "controls.jsonl").open("x", encoding="utf8") as log:
                for _ in range(horizon):
                    osc = session.step(observe(raw))
                    if osc is None:
                        end = "stopped"
                        break
                    command = action(osc)
                    steps += 1
                    raw, success, timeout, reward = _step(
                        env, command, last=steps == horizon
                    )
                    partial += int(reward > 0 and not success)
                    # Keep LIBERO's done field as a task-completion flag.
                    record = {
                        "step": steps,
                        "osc": command.tolist(),
                        "done": success,
                        "timeout": timeout,
                        "sparse_reward": reward,
                    }
                    print(json.dumps(record, allow_nan=False), file=log, flush=True)
                    if success:
                        end = "success"
                        break
            return {
                "session": session.path.name,
                "steps": steps,
                "end": end,
                "success": end == "success",
                "positive_reward_without_success_steps": partial,
            }
        finally:
            session.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task", required=True)
    parser.add_argument("--instruction", required=True)
    parser.add_argument("--seeds", type=int, nargs="+", required=True)
    parser.add_argument("--horizon", type=int, default=DEFAULT_HORIZON)
    parser.add_argument("--ledger-directory", type=Path, help=argparse.SUPPRESS)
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
    counts["incompatible"] = 0
    with ((args.ledger_directory or root) / "episodes.jsonl").open(
        "x", encoding="utf8"
    ) as ledger:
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
            except IncompatibleRig as exc:
                counts["incompatible"] += 1
                row.update(
                    end="incompatible",
                    error=type(exc).__name__,
                    reason=str(exc),
                    success=None,
                )
            except Exception as exc:  # noqa: BLE001
                if args.ledger_directory:
                    traceback.print_exc()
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
    return int(bool(counts["errors"] or counts["incompatible"]))


if __name__ == "__main__":
    raise SystemExit(main())
