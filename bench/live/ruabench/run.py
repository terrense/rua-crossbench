"""Preflight or execute a local development episode using the full RUA repository."""

from __future__ import annotations

import argparse
import json
import math
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

from .native_env import (
    DEFAULT_URL,
    DEPS,
    FACTORY,
    HERE,
    LAB_REV,
    NATIVE_REV,
    PATCH_HASH,
    RUA,
    UPSTREAM,
    adapter_digest,
    asset_summary,
    catalogue,
    check_sources,
    child_env,
    compat,
    digest,
    fingerprint,
    load,
    local_model,
    panda_row,
    prepare_driver,
    require,
    run_dir,
    save,
    snapshot,
    system_env,
    tree,
)


def resolve_tier(name):
    sys.path.insert(0, str(UPSTREAM))
    from ruabench.runner.evaluation.run.speeds import resolve_tier as resolve

    return resolve(name)


def native_spec(task, upstream):
    """Resolve the task's own robot, scene and public physics budget."""
    import yaml

    base = upstream / "ruabench"
    row = panda_row(task, upstream)
    if str(upstream) not in sys.path:
        sys.path.insert(0, str(upstream))
    from ruabench.runner.evaluation.run.layouts import detect_task_embodiment

    require(
        detect_task_embodiment(task) == "panda_gripper",
        "Expected the task's native single-arm Panda gripper",
    )
    document = yaml.safe_load((base / "task" / row["config"]).read_bytes())
    require(document["task_id"] == task, "Native task definition differs")
    overrides = document["overrides"]
    defaults = yaml.safe_load((base / "configs/simulation.yaml").read_bytes())
    hz = overrides.get("simulation", {}).get("physics_hz", defaults["physics_hz"])
    return overrides["scene"]["kind"], overrides["runtime"]["max_env_steps"], hz


def native_budget(task, upstream):
    return native_spec(task, upstream)[1:]


def check_adapter(env):
    """PandaAdapter sends joint_abs with a physical width in both jaw modes."""
    robot = env["robot"]
    arms = robot["arms"]
    require(len(arms) == 1, "Expected one Panda arm")
    arm = next(iter(arms.values()))
    require(
        arm["name"] == "panda"
        and robot["gripper_mode"] in {"binary", "incremental_position"}
        and 0 < (arm.get("gripper_max_width_m") or 0) <= 0.081
        and set(arm["arm_joint_names"]) == {f"panda_joint{i}" for i in range(1, 8)}
        and len(arm["arm_joint_names"]) == 7
        and set(arm["hand_joint_names"])
        == {"panda_finger_joint1", "panda_finger_joint2"}
        and len(arm["hand_joint_names"]) == 2,
        "Unsupported native robot or gripper",
    )
    camera = env["camera"]
    require(
        camera["enabled"] is True
        and camera["depth"] is True
        and camera["wrist"]["enabled"] is True,
        "Expected public RGB-D and wrist observations",
    )


def check_budget(steps, native):
    require(
        steps is None or (type(steps) is int and 0 < steps < native),
        "Diagnostic steps must be a positive integer below the native budget",
    )


def plan(config, requested):
    run = config["run"]
    env = config["environment"]
    policy = config["policy"]
    camera = env["camera"]
    tier = requested["tier"]
    task, seed = requested["task"], requested["seed"]
    native_scene, native_steps, native_hz = native_spec(task, UPSTREAM)
    check_budget(requested["diagnostic_steps"], native_steps)
    scene = env["scene"]["kind"]
    require(
        config["task"]["id"] == task
        and (requested["scene"] or native_scene) == scene
        and run["seed"] == seed
        and run["seeds"] == [seed]
        and run["num_envs"] == 1,
        "Native task identity differs",
    )
    require(
        run["mode"] == tier["mode"]
        and run["difficulty"] == tier["difficulty"]
        and math.isclose(run["time_scale"], tier["time_scale"]),
        "Native difficulty differs",
    )
    require(
        policy["factory"] == FACTORY
        and policy["kind"] == "vla"
        and run["evaluation_method_kind"] == "agent"
        and run["evaluation_method"] == requested["method"]
        and run["evaluation_checkpoint"] == requested["checkpoint"],
        "Unexpected policy, transport or agent identity",
    )
    check_adapter(env)
    hz, steps = env["simulation"]["physics_hz"], run["max_env_steps"]
    require(
        type(steps) is int
        and steps > 0
        and hz == native_hz
        and math.isclose(steps / hz, run["max_sim_time_s"]),
        "Inconsistent native budget",
    )
    if requested["diagnostic_steps"] is not None:
        require(
            steps == requested["diagnostic_steps"], "Unexpected diagnostic step count"
        )
    else:
        require(
            steps == native_steps,
            "Unexpected native task budget",
        )
    return {
        "task": task,
        "scene": scene,
        "seed": seed,
        "trial_id": f"{task}/{scene}/{seed}",
        "method": requested["method"],
        "method_kind": "agent",
        "mode": tier["mode"],
        "checkpoint": requested["checkpoint"],
        "environment": "ruabench",
        "budget": {
            "max_env_steps": steps,
            "max_sim_time_s": run["max_sim_time_s"],
            "mode": tier["mode"],
        },
        "execution": {
            "physics_hz": hz,
            "control_hz": run["control_hz"],
            "camera_hz": camera["frequency_hz"],
            "num_envs": 1,
        },
    }


def build_request(args, project, driver):
    model = local_model(
        args.model_url,
        args.model_name,
        args.max_turns,
        args.control_horizon,
        args.empty_view_hold_steps,
    )
    tier = resolve_tier(args.difficulty)
    _, native_steps, _ = native_spec(args.task, UPSTREAM)
    require(args.seed >= 0, "Expected a nonnegative development seed")
    check_budget(args.diagnostic_steps, native_steps)
    clip = None
    if args.clip_dir:
        clip = {
            name: digest(args.clip_dir / name)
            for name in (
                "tokenizer.json",
                "vision_model_quantized.onnx",
                "text_model_quantized.onnx",
            )
        }
    identity = fingerprint(
        {
            "project": project["sha256"],
            "model": model,
            "clip": clip,
            "adapter": adapter_digest(driver),
        }
    )
    return {
        "task": args.task,
        "scene": args.scene,
        "seed": args.seed,
        "tier": tier,
        "diagnostic_steps": args.diagnostic_steps,
        "model": model,
        "clip": clip,
        "factory": FACTORY,
        "method": "agent/rua-live/" + tier["tag"],
        "checkpoint": "rua-" + identity[:20],
    }


def flags(request):
    result = [
        "--task",
        request["task"],
        "--seed",
        str(request["seed"]),
        "--camera",
        "--depth",
        "--difficulty",
        request["tier"]["difficulty"],
        "--policy-factory",
        FACTORY,
        "--evaluation-method-kind",
        "agent",
        "--evaluation-method",
        request["method"],
        "--evaluation-checkpoint",
        request["checkpoint"],
    ]
    if request["scene"]:
        result += ["--scene", request["scene"]]
    if request["diagnostic_steps"] is not None:
        result += ["--steps", str(request["diagnostic_steps"])]
    return result


def preflight(root, kit, env, request, factory):
    cwd = root / "win"
    check = [
        kit,
        "-s",
        "-B",
        "-P",
        "-u",
        str(root / "driver/bench/live/ruabench/kit_check.py"),
    ]
    if factory:
        check += ["--factory"]
    with (root / "python.log").open("xb") as log:
        subprocess.run(
            check,
            cwd=cwd,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
            check=True,
            timeout=90,
        )
    (line,) = [
        x
        for x in (root / "python.log")
        .read_text(encoding="utf8", errors="replace")
        .splitlines()
        if x.startswith("RUA_CHECK ")
    ]
    probe = json.loads(line.removeprefix("RUA_CHECK "))
    require(probe["factory_ready"] == factory, "Missing factory initialization")
    command = [
        kit,
        "-s",
        "-B",
        "-u",
        "-m",
        "ruabench",
        "run",
        *flags(request),
        "--output",
        str(root / "environment"),
    ]
    with (
        (root / "config.json").open("xb") as out,
        (root / "config.log").open("xb") as err,
    ):
        subprocess.run(
            [*command, "--check-config"],
            cwd=cwd,
            env=env,
            stdout=out,
            stderr=err,
            check=True,
            timeout=120,
        )
    trial = plan(load(root / "config.json"), request)
    save(root / "manifest.json", {"trials": [trial]})
    return probe, command, trial


def artifact_paths(root):
    ep = root / "environment"
    files = [
        ep / "result.json",
        ep / "env_0/result.json",
        ep / "renderer/result.json",
        root / "metrics.json",
        *ep.glob("env_0/episodes/*/episode_metrics.json"),
    ]
    return {p.relative_to(root).as_posix(): digest(p) for p in files if p.is_file()}


def _simulator_env(env):
    # Match the pinned batch collector's cold-start allowance on the first
    # camera frame. This does not extend control or rendering deadlines later.
    return dict(
        env,
        CUDA_VISIBLE_DEVICES="0",
        OMNI_KIT_ACCEPT_EULA="YES",
        RUABENCH_COLLECTION_STARTUP_TIMEOUT_S="900",
    )


def native(root, command, env, request):
    # Test only loopback reachability. Model contents and requests belong to the agent.
    with socket.create_connection(
        ("127.0.0.1", urlsplit(request["model"]["url"]).port), timeout=5
    ):
        pass
    sim_env = _simulator_env(env)
    start = time.monotonic()
    with (root / "run.log").open("xb") as log:
        child = subprocess.run(
            command,
            cwd=root / "win",
            env=sim_env,
            check=False,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
    elapsed = round(time.monotonic() - start, 4)
    score_exit = None
    if list(root.glob("environment/env_0/episodes/*/episode_metrics.json")):
        scoring = [
            sys.executable,
            "-s",
            "-B",
            "-m",
            "ruabench",
            "metrics",
            str(root / "manifest.json"),
            str(root / "environment"),
            str(root / "metrics.json"),
        ]
        with (root / "metrics.log").open("xb") as log:
            score_exit = subprocess.run(
                scoring,
                cwd=UPSTREAM,
                check=False,
                env=dict(
                    system_env(),
                    PYTHONPATH=str(UPSTREAM),
                    TEMP=str(root / "tmp"),
                    TMP=str(root / "tmp"),
                ),
                stdout=log,
                stderr=subprocess.STDOUT,
            ).returncode
    return {
        "simulated": True,
        "returncode": child.returncode,
        "metrics_exit": score_exit,
        "initial_frame_timeout_s": int(sim_env["RUABENCH_COLLECTION_STARTUP_TIMEOUT_S"]),
        "process_wall_s": elapsed,
        "artifacts": artifact_paths(root),
    }


def run(args):
    require(
        not args.execute or args.accept_kit_eula,
        "Kit execution requires a child-only EULA opt-in",
    )
    require(not args.execute or not args.config_only, "Cannot run with --config-only")
    kit = str(args.kit_python.resolve(strict=True))
    root = run_dir(args.name)
    require(not root.exists(), "A fresh run name is required")
    check_sources()
    require(
        args.project is not None,
        "Set RUA_HOME to the RUA project root or use --project",
    )
    require(
        not HERE.is_relative_to(args.project.resolve()),
        "Use a run root outside RUA_HOME",
    )
    require(args.config_only or args.clip_dir, "Provide --clip-dir for the RUA agent")
    root.mkdir(parents=True)
    state = {"simulated": False, "submitted": False}
    try:
        driver = root / "driver"
        prepare_driver(driver)
        project = snapshot(args.project, HERE / "projects" / args.name)
        save(root / "project.json", project)
        request = build_request(args, project, driver)
        env = child_env(root, request["model"], args.clip_dir)
        upstream_hash = compat(root / "win")
        assets = asset_summary(args.task)
        probe, command, trial = preflight(root, kit, env, request, not args.config_only)
        assessment = {
            "upstream_revision": NATIVE_REV,
            "isaaclab_revision": LAB_REV,
            "assets": assets,
            "project_sha256": project["sha256"],
            "project_revision": project["revision"],
            "project_dirty": project["dirty"],
            "kit": probe,
            "request": request,
            "args": flags(request),
            "compatibility_sha256": PATCH_HASH,
            "simulator_sha256": upstream_hash,
            "driver_sha256": fingerprint(tree(driver)),
            "deps_sha256": fingerprint([tree(p) for p in DEPS]),
            "inputs": {
                name: digest(root / name)
                for name in ("manifest.json", "project.json", "config.json")
            },
        }
        save(root / "preflight.json", assessment)
        state["preflight_sha256"] = digest(root / "preflight.json")
        print(
            json.dumps(
                {
                    "name": args.name,
                    "phase": "preflight",
                    "trial": trial,
                    "kit": probe,
                    "simulated": False,
                    "source": project["sha256"],
                }
            ),
            flush=True,
        )
        if args.execute:
            state.update(native(root, command, env, request))
            check_sources()
            state["sources_unchanged"] = (
                tree(HERE / "projects" / args.name) == project["files"]
                and fingerprint(tree(root / "win")) == upstream_hash
            )
    except Exception as exc:
        state.update(error_type=type(exc).__name__)
        raise
    finally:
        save(root / "receipt.json", state)
    if args.execute:
        from .verify import verify

        result = verify(args.name)
        print(json.dumps(result), flush=True)
        return 0 if result["valid"] else 2
    return 0


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--name", required=True)
    p.add_argument("--kit-python", required=True, type=Path)
    p.add_argument("--project", type=Path, default=RUA)
    tasks = None
    if UPSTREAM is not None:
        tasks = [
            key for key, row in catalogue(UPSTREAM).items() if 1 <= row["number"] <= 42
        ]
    p.add_argument(
        "--task", choices=tasks, default="C-TR-01", help="Native Panda task ID"
    )
    p.add_argument("--scene", choices=("warehouse", "laboratory", "home"))
    p.add_argument("--seed", type=int, default=0)
    p.add_argument(
        "--difficulty",
        choices=("offline", "low", "medium", "realtime"),
        default="offline",
    )
    p.add_argument("--diagnostic-steps", type=int)
    p.add_argument("--model-url", default=DEFAULT_URL)
    p.add_argument("--model-name", default="Qwen2.5-3B-Instruct")
    p.add_argument("--max-turns", type=int, default=6)
    p.add_argument("--control-horizon", type=int, default=600)
    p.add_argument("--empty-view-hold-steps", type=int, default=0)
    p.add_argument("--clip-dir", type=Path)
    p.add_argument(
        "--config-only",
        action="store_true",
        help="Skip factory startup during CPU preflight",
    )
    p.add_argument(
        "--execute", action="store_true", help="Run the simulator after CPU preflight"
    )
    p.add_argument(
        "--accept-kit-eula", action="store_true", help="Apply to simulator child only"
    )
    return p


if __name__ == "__main__":
    raise SystemExit(run(parser().parse_args()))
