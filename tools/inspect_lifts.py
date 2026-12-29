"""Post-run kinematic check. Never import this module in a policy or driver.

Compare hand rise against the largest simultaneous rise of ANY logged centre.
This is a one-sided check on co-motion. No identity, force or contact inference.
"""

import argparse
import hashlib
import itertools
import json
from pathlib import Path


def windows(receipts):
    tick = 0
    for seq, receipt in enumerate(receipts, 1):
        n = receipt["steps"]
        phases = receipt.get("stage_steps", {})
        if sum(phases.values()) != n or n < 0:
            raise ValueError("inconsistent stage clock")
        tick += n
        if receipt["skill"] == "grasp" and phases.get("lift"):
            if receipt["stage"] != "lift" or not receipt.get("lift_z_gap_mm"):
                raise ValueError("incomplete lift")
            yield seq, tick - phases["lift"], tick, receipt


def summarize(rows, receipts):
    times = [
        r["sim_time_s"] for r in rows if r["type"] == "interactive_action_submitted"
    ]
    state = {
        r["sim_time_s"]: r["entity_positions"] for r in rows if r["type"] == "state"
    }
    if any(a >= b for a, b in itertools.pairwise(times)):
        raise ValueError("unordered actions")
    completions = [r["sim_time_s"] for r in rows if r["type"] == "motion_completed"]
    if completions and len(completions) == len(times) and completions[-1] > times[-1]:
        times.append(completions[-1])
    for seq, start, stop, motion in windows(receipts):
        if stop >= len(times):
            raise ValueError("missing post-lift action timestamp")
        if any(t not in state for t in times[start : stop + 1]):
            raise ValueError("missing state sample")
        points = [state[t] for t in times[start : stop + 1]]
        if not points[0] or any(p.keys() != points[0].keys() for p in points):
            raise ValueError("incomplete state coverage")
        max_rise = max(
            sample[k][2] - p[2] for k, p in points[0].items() for sample in points
        )
        z0, opening = motion["lift_z_gap_mm"][0]
        yield {
            "seq": seq,
            "start_s": times[start],
            "end_s": times[stop],
            "initial_gap_mm": opening,
            "final_gap_mm": motion["opening_mm"],
            "hand_rise_mm": motion["actual_mm"][2] - z0,
            "max_logged_center_rise_mm": round(1000 * max_rise, 2),
            "centers": len(points[0]),
            "samples": len(points),
        }


def audit(root, name):
    run = root / "runs" / name
    checked = json.loads((run / "checked.json").read_text(encoding="utf8"))
    if not (
        checked["scope"] == "local_development"
        and checked["valid"]
        and checked["official_summary_rechecked"]
        and not checked["submitted"]
    ):
        raise ValueError("requires a completed, rechecked local run")
    (trace,) = (root / "agent" / name).glob("*/events.jsonl")
    log = run / "environment/env_0/events.jsonl"
    events = [
        json.loads(line) for line in trace.read_text(encoding="utf8").splitlines()
    ]
    rows = [json.loads(line) for line in log.read_text(encoding="utf8").splitlines()]
    if events[-1]["event"] != "end" or not any(
        r["type"] == "task_finished" for r in rows
    ):
        raise ValueError("unfinished trace")
    receipts = [e["receipt"] for e in events if e["event"] == "motion"]
    return {
        "trace_sha256": hashlib.sha256(trace.read_bytes()).hexdigest(),
        "native_events_sha256": hashlib.sha256(log.read_bytes()).hexdigest(),
        "lifts": list(summarize(rows, receipts)),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("name")
    args = parser.parse_args()
    print(json.dumps(audit(args.root, args.name), indent=2, allow_nan=False))
