"""Local, offline physics diagnostics for a finished LIBERO trace.

Run in a separate process after scoring. The policy is never loaded as an
agent and receives none of this information. No names, target IDs, poses or
control sequences are exported. This tool cannot submit or change a score.
"""

import argparse
import hashlib
import json
import re
from pathlib import Path

import numpy as np

if __package__:
    from .export_live import read_episode
else:  # Direct use from a simulator's Python environment.
    from export_live import read_episode


def verified_episode(path, record):
    """Resolve a trace only after checking its ledger and selected row."""
    index = record.get("batch_row")
    if ("batch_row" in record or "batch_sha256" in record) and (
        type(index) is not int or "batch_sha256" not in record
    ):
        raise ValueError("incomplete batch provenance")
    row, provenance = read_episode(path, index)
    if any(record.get(key) != value for key, value in provenance.items()):
        raise ValueError("local archive digest mismatch")
    for key in ("suite", "task_id", "trial", "seed", "horizon", "warmup"):
        if key in row and row[key] != record["trial"].get(key):
            raise ValueError("local trial mismatch")
    return row


def grasp_contacts(sim, gripper):
    """Count simultaneous left and right contact on the same free body."""
    groups = gripper.important_geoms
    sides = []
    for side in ("left", "right"):
        names = [
            name
            for key, values in groups.items()
            if key.startswith(side + "_finger")
            for name in values
        ]
        if not names:
            raise ValueError("missing finger geometry")
        sides.append({sim.model.geom_name2id(n) for n in names})
    hits = [set(), set()]
    for contact in sim.data.contact[: sim.data.ncon]:
        if contact.dist > 0:
            continue
        for a, b in ((contact.geom1, contact.geom2), (contact.geom2, contact.geom1)):
            for i, group in enumerate(sides):
                if a in group and b not in sides[0] and b not in sides[1]:
                    body = int(sim.model.geom_bodyid[b])
                    while sim.model.body_parentid[body]:
                        body = int(sim.model.body_parentid[body])
                    if (
                        sim.model.body_jntnum[body]
                        and sim.model.jnt_type[sim.model.body_jntadr[body]] == 0
                    ):
                        hits[i].add(body)
    return hits


def replay(folder, record):
    from libero.libero import benchmark

    from bench.live.libero import _environment, action, observe

    def read(name, sha):
        content = (folder / name).read_bytes()
        if hashlib.sha256(content).hexdigest() != sha:
            raise ValueError("local archive digest mismatch")
        return [json.loads(line) for line in content.splitlines()]

    if (
        record["benchmark"] != "LIBERO"
        or record["submitted"]
        or record["native"]["end"] == "error"
    ):
        raise ValueError("need a completed local LIBERO trace")
    row = verified_episode(folder / "episodes.jsonl", record)
    if not re.fullmatch("[0-9a-f]{32}", row["session"]):
        raise ValueError("invalid local session")
    folder = folder / row["session"]
    commands = read("controls.jsonl", record["controls_sha256"])
    trace = read("events.jsonl", record["trace"]["sha256"])
    if trace[-1]["event"] != "end" or len(commands) != row["steps"]:
        raise ValueError("incomplete trace")
    suite = benchmark.get_benchmark_dict()[row["suite"]]()
    start = stop = 0
    lifts = []
    margins = {}
    for event in trace:
        if event["event"] != "motion":
            continue
        m = event["receipt"]
        stop += m["steps"]
        margins[stop] = (m["actual_mm"], m["opening_mm"])
        if m["skill"] == "grasp" and m["stage_steps"].get("lift"):
            start = stop - m["stage_steps"]["lift"]
            lifts.append((event["seq"], start, stop))
    if any(i < 1 or i > len(commands) for i in margins):
        raise ValueError("motion outside recorded controls")
    samples = {}
    with _environment(suite, row["task_id"], row["trial"], row["seed"]) as (env, _):
        plant = env.env
        sim = plant.sim
        grip = plant.robots[0].gripper
        for i, command in enumerate(commands, 1):
            raw, _, done, _ = env.step(action(command["osc"]))
            if command["step"] != i or command["done"] != bool(done):
                raise ValueError("native termination mismatch")
            s = observe(raw)
            z = float(s["pos"][2]) * 1000
            gap = round(float(s["opening"]) * 1000)
            if i in margins:
                expected, opening = margins[i]
                if (
                    np.max(abs(np.rint(s["pos"] * 1000) - expected)) > 1
                    or abs(gap - opening) > 1
                ):
                    raise ValueError(f"pose/aperture mismatch at step {i}")
            a, b = grasp_contacts(sim, grip)
            heights = {k: float(sim.data.body_xpos[k, 2]) * 1000 for k in a | b}
            samples[i] = (
                z,
                gap,
                a,
                b,
                heights,
                np.copy(sim.data.body_xpos[:, 2]) * 1000,
            )

    result = []
    for seq, first, end in lifts:
        z, gap, a, b, heights, _ = samples[first]
        same = a & b
        cutoff = next(
            (
                i
                for i in range(end + 1, len(commands) + 1)
                if commands[i - 1]["osc"][-1] < 0
            ),
            len(commands) + 1,
        )
        rise = max(
            (
                samples[i][5][body] - h
                for i in range(first, end + 1)
                for body, h in heights.items()
            ),
            default=0.0,
        )
        result.append(
            {
                "seq": seq,
                "lift_samples": end - first + 1,
                "gap_at_close_mm": gap,
                "hand_rise_mm": round(samples[end][0] - z, 2),
                "finger_sides_at_close": int(bool(a)) + int(bool(b)),
                "both_on_same_body_at_close": bool(same),
                "max_rise_of_touched_bodies_mm": round(rise, 2) if heights else None,
                "bilateral_samples_in_lift": sum(
                    bool(same & samples[i][2] & samples[i][3])
                    for i in range(first, end + 1)
                ),
                "retained_bilateral_contact_at_lift_end": bool(
                    same & samples[end][2] & samples[end][3]
                ),
                "post_lift_ticks_before_open_or_end": cutoff - end - 1,
                "terminal_gap_before_open_or_end_mm": samples[cutoff - 1][1],
                "bilateral_contact_before_open_or_end": bool(
                    same & samples[cutoff - 1][2] & samples[cutoff - 1][3]
                ),
                "terminal_rise_before_open_or_end_mm": round(
                    max(samples[cutoff - 1][5][k] - h for k, h in heights.items()), 2
                )
                if heights
                else None,
            }
        )
    return {
        "controls_sha256": record["controls_sha256"],
        "checked_motion_endpoints": len(margins),
        "lifts": result,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("record", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = replay(args.directory, json.loads(args.record.read_text(encoding="utf8")))
    with args.out.open("x", encoding="utf8") as f:
        print(json.dumps(result, indent=2, allow_nan=False), file=f)
