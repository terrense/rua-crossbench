"""Evaluator-only LIBERO schedule for a single full OpenVLA-style pass.

Call env.configure() once in the runner before using inventory() or start().
Only the language instruction and the sensor return value may cross to a policy.
The pretraining tasks are reported separately from the four-suite mean.
"""
from functools import lru_cache
from hashlib import sha256
import os
from pathlib import Path

import numpy as np

from . import env

# https://github.com/openvla/openvla/blob/main/experiments/robot/libero/run_libero_eval.py
# Mapping order fixes the traversal order for reproducible checkpoint/resume.
SUITES = {
    "libero_object": (10, 280),
    "libero_spatial": (10, 220),
    "libero_goal": (10, 300),
    "libero_10": (10, 520),
    "libero_90": (90, 400),
}
TRIALS = 50
# The pinned 260 BDDL and .pruned_init inputs, sorted by relative POSIX path.
# BDDL uses LF for hashing even on Windows with Git autocrlf enabled.
INPUT_SHA256 = "4d29e0b2a694600ba742b514463792ae3fd56052a7735f30c718731cc6d14859"


def cases():
    for name, (count, limit) in SUITES.items():
        for task_index in range(count):
            for init_index in range(TRIALS):
                yield dict(suite=name, task_index=task_index, init_index=init_index, limit=limit)


def _validate(case):
    if not isinstance(case, dict) or set(case) != {"suite", "task_index", "init_index", "limit"}:
        raise ValueError("expected exactly one LIBERO case")
    name = case["suite"]
    if not isinstance(name, str) or name not in SUITES:
        raise ValueError("unknown LIBERO suite")
    count, limit = SUITES[name]
    if (any(type(case[k]) is not int for k in ("task_index", "init_index", "limit"))
            or not 0 <= case["task_index"] < count
            or not 0 <= case["init_index"] < TRIALS or case["limit"] != limit):
        raise ValueError("invalid task, initial state or horizon")


@lru_cache(maxsize=1)
def _base():
    base = Path(os.environ["LIBERO_CONFIG_PATH"]).resolve().parent / "src/LIBERO/libero/libero"
    from libero.libero import benchmark, get_libero_path
    if Path(benchmark.__file__).resolve().parent.parent != base:
        raise RuntimeError("wrong LIBERO installation")
    for key, folder in (("init_states", "init_files"), ("bddl_files", "bddl_files"), ("assets", "assets")):
        if Path(get_libero_path(key)).resolve() != base / folder or not (base / folder).is_dir():
            raise RuntimeError(f"wrong LIBERO path for {key}")
    return base


@lru_cache(maxsize=5)
def _suite(name):
    _base()
    from libero.libero import benchmark
    suite = benchmark.get_benchmark_dict()[name](task_order_index=0)
    if suite.get_num_tasks() != SUITES[name][0]:
        raise RuntimeError(f"wrong task count for {name}")
    return suite


@lru_cache(maxsize=130)
def _states(name, index):
    import torch
    suite = _suite(name)
    with torch.serialization.safe_globals([np.core.multiarray._reconstruct, np.ndarray, np.dtype,
                                           type(np.dtype(np.float64)), type(np.dtype(np.float32))]):
        states = suite.get_task_init_states(index)
    if (not isinstance(states, np.ndarray) or states.ndim != 2 or len(states) < TRIALS
            or not states.shape[1] or states.dtype.kind != "f" or not np.isfinite(states).all()):
        raise ValueError(f"invalid official state matrix for {name}/{index}")
    states.setflags(write=False)
    return states


def inventory():
    """Validate the configured inputs without constructing any worlds or reading demos."""
    base = _base()
    digests, records = {}, []
    for name in SUITES:
        suite = _suite(name)
        for index in range(suite.get_num_tasks()):
            task = suite.get_task(index)
            if task.problem_folder != name or not task.language.strip():
                raise ValueError(f"invalid task metadata for {name}/{index}")
            paths = (Path(suite.get_task_bddl_file_path(index)),
                     base / "init_files" / name / task.init_states_file)
            record = dict(suite=name, task_index=index)
            for role, path in zip(("bddl", "states"), paths):
                rel = path.resolve().relative_to(base).as_posix()
                if rel in digests or not path.is_file() or not path.stat().st_size:
                    raise ValueError(f"missing or duplicate official file {rel}")
                data = path.read_bytes()
                if role == "bddl":
                    data = data.replace(b"\r\n", b"\n")
                digests[rel] = sha256(data).hexdigest()
                record[role] = dict(path=rel, sha256=digests[rel])
            records.append(record)
    checksum = sha256("".join(f"{p} {digests[p]}\n" for p in sorted(digests)).encode()).hexdigest()
    if len(records) != 130 or checksum != INPUT_SHA256:
        raise RuntimeError("unexpected LIBERO input manifest")
    for record in records:
        record["init_count"] = len(_states(record["suite"], record["task_index"]))
    return dict(pin=env.PIN, input_sha256=checksum, tasks=len(records), trials_per_task=TRIALS,
                cases=len(records) * TRIALS, records=records)


def start(case, size=256):
    """Start an independent world; the first ten settling controls are outside the horizon."""
    _validate(case)
    if size not in (256, 768):
        raise ValueError("unsupported camera resolution")
    name, index = case["suite"], case["task_index"]
    suite = _suite(name)
    state = _states(name, index)[case["init_index"]].copy()
    from libero.libero.envs import OffScreenRenderEnv
    world = OffScreenRenderEnv(bddl_file_name=suite.get_task_bddl_file_path(index),
                               camera_heights=size, camera_widths=size, control_freq=env.HZ)
    try:
        world.seed(0)
        world.reset()
        world.set_init_state(state)
        for _ in range(env.SETTLE):
            obs, _, done, _ = world.step([0.] * 6 + [-1.])
            if done or world.check_success():
                raise RuntimeError("premature success during initial settling")
        return world, suite.get_task(index).language, env.sense(obs)
    except BaseException:
        world.close()
        raise
