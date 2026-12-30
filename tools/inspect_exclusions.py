"""Offline sensitivity check, using only saved public sensors and completed receipts.

Usage with RUA on PYTHONPATH, from the CrossBench repository root
    python -m tools.inspect_exclusions RUN_ROOT EPISODE.json

This does not replay the online decision. The last sampled image at or before
a conflicting receipt can be up to nine control ticks old. Each probe starts
with no memory, so this cannot establish continuous tracking performance.
"""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np

from .check_live import require, validate


def pending(steps):
    tick = 0
    for motion in steps:
        tick += motion.get("steps", 0)
        if motion.get("label_conflict") is True:
            yield tick, tick - tick % 10


def probe(root, record):
    from agent_harness.manipulation import depth, geometry3d, rgb, rig
    from agent_harness.manipulation.printed_label import read_digit

    validate(record)
    require(record["benchmark"] == "RUABench" and record["native"]["valid"], "invalid run")
    identifier = record["id"]
    require(identifier.isalnum(), "invalid identifier")
    (source,) = (root / "agent" / identifier).glob("*/events.jsonl")
    events = source.read_bytes()
    require(hashlib.sha256(events).hexdigest() == record["trace"]["sha256"], "trace mismatch")
    rows = [json.loads(line) for line in events.splitlines()]
    require(rows[-1]["event"] == "end" and not rows[-1]["failed"], "unfinished")
    motions = [row["receipt"] for row in rows if row["event"] == "motion"]
    pairs = list(pending(motions))
    require(pairs == list(pending(record["trace"]["steps"])), "conflict clock")
    conflicts = [m for m in motions if m.get("label_conflict")]
    for (tick, frame), motion in zip(pairs, conflicts, strict=True):
        path = source.parent / f"public-{frame:05d}.npz"
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        with np.load(path, allow_pickle=False) as sample:
            rig.configure_public(**json.loads(str(sample["calibration"])))
            sensors = {k: sample[k] for k in ("pos", "opening", "quat", "depth_m")}
            sensors["images"] = tuple(sample["images"])
        data = rgb.observe(sensors)[0]
        geometry3d.augment(sensors, data["regions"])
        data["execution"] = motion
        before = sum(len(r.get("grasp_hypotheses", ())) for r in data["regions"])
        marked = depth.ExcludedContact().mark(sensors, data)
        after = sum(len(r.get("grasp_hypotheses", ())) for r in data["regions"])
        yield {
            "stop": tick,
            "frame": frame,
            "frame_sha256": digest,
            "digit": read_digit(sensors["images"][1]),
            "marked": marked,
            "points_before": before,
            "points_after": after,
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("episode", type=Path)
    args = parser.parse_args()
    print(json.dumps(list(probe(args.root, json.loads(args.episode.read_bytes()))), indent=2))
