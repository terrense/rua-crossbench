"""Tabulate local Panda task/mode coverage separately for each checkpoint."""

import argparse
import hashlib
import json
from collections import defaultdict
from pathlib import Path

NATIVE = "136e2f3a9f2f96f3555da96b5bf4e19ed114d116"
CATALOGUE_SHA = "a514f07f56d086c31c1d437e644fbb581b01cfe4f76b9c9e4941c881a6c6597c"
MODES = ("offline", "low", "medium", "realtime")
RECORDS = Path(__file__).resolve().parents[1] / "docs/live-rua/episodes"


def panda_tasks(upstream):
    # Public number ranges from ruabench/task/registry.py at NATIVE.
    raw = (upstream / "ruabench/task/catalogue.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != CATALOGUE_SHA:
        raise ValueError("expected the pinned native task catalogue")
    return {
        r["task_id"]: r["number"] for r in json.loads(raw) if 1 <= r["number"] <= 42
    }


def coverage(tasks, records):
    observed = defaultdict(set)
    for row in records:
        if row["benchmark"] != "RUABench" or not row["native"]["valid"]:
            continue
        n, t = row["native"], row["trial"]
        if (
            n["upstream_revision"] != NATIVE
            or not n["native_suite_validation"]
            or not n["official_summary_rechecked"]
        ):
            raise ValueError("unverified trial or unexpected upstream")
        if t["task"] not in tasks or t["mode"] not in MODES:
            raise ValueError("unknown task or mode")
        key = (row["rua"], t["checkpoint"])
        observed[key].add((t["task"], t["mode"]))
    for (revision, checkpoint), cells in sorted(observed.items()):
        yield {
            "rua": revision,
            "checkpoint": checkpoint,
            "unique_cells": len(cells),
            "possible_cells": len(tasks) * len(MODES),
            "by_mode": {mode: sum(m == mode for _, m in cells) for mode in MODES},
            "compositional_cells": sum(tasks[name] > 32 for name, _ in cells),
        }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("upstream", type=Path, help="Pinned RUABench checkout")
    args = p.parse_args()
    episodes = (json.loads(f.read_bytes()) for f in RECORDS.glob("*.json"))
    for summary in coverage(panda_tasks(args.upstream), episodes):
        print(json.dumps(summary, sort_keys=True))
