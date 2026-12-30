"""Validate complete matched task sweeps against public episode records."""

import argparse
import json
import re
from pathlib import Path

from .audit_proposals import totals
from .check_live import require, validate


def read_sweep(path, tasks):
    report = json.loads(path.read_bytes())
    protocol = revision = batch = None
    table = {}
    decisions = []
    for i, item in enumerate(report["episodes"]):
        name = item["id"]
        require(re.fullmatch(r"[a-zA-Z0-9_-]+", name), "episode name")
        row = json.loads((path.parent / "episodes" / f"{name}.json").read_bytes())
        verdict, _ = validate(row)
        require(row["id"] == name and verdict != "invalid", "invalid episode")
        trace = row["trace"]
        steps = trace["steps"]
        sequence = item["decisions"]
        require(item["trace_sha256"] == trace["sha256"], "trace mismatch")
        require(totals(sequence) == item["summary"], "decision totals")
        require(len(steps) == len(sequence), "decision count")
        for seq, (step, decision) in enumerate(zip(steps, sequence, strict=True)):
            require(decision["seq"] == seq, "decision order")
            require(
                decision["dispatched_picks"] == int(step["skill"] == "grasp"),
                "dispatch mismatch",
            )
            require(
                0
                <= decision["off_menu_dispatched"]
                <= decision["off_menu_accepted"]
                <= decision["off_menu_proposals"]
                <= 1,
                "contact counts",
            )
            require(
                decision["off_menu_dispatched"] <= decision["dispatched_picks"],
                "off-menu dispatch",
            )
        decisions.extend(sequence)
        trial = row["trial"]
        key = trial["task_id"]
        require(key not in table, "duplicate task")
        table[key] = (name, verdict, row["native"]["steps"])
        params = (
            row["benchmark"],
            row["model"],
            row["weights_sha256"],
            row["driver"],
            trial["suite"],
            trial["trial"],
            trial["seed"],
            trial["horizon"],
            trial["warmup"],
            trace["turns"],
        )
        if protocol is None:
            protocol, revision, batch = params, row["rua"], row["batch_sha256"]
        require(params == protocol and revision == row["rua"], "mixed protocols")
        require(row["batch_sha256"] == batch and row["batch_row"] == i, "batch order")
    require(set(table) == set(range(tasks)), "incomplete task set")
    require(
        report["summary"] == {"episodes": tasks, **totals(decisions)}, "sweep totals"
    )
    return protocol, revision, table


def compare(paths, tasks):
    if not paths or tasks < 1:
        raise ValueError("provide one or more nonempty sweeps")
    sweeps = [read_sweep(p, tasks) for p in paths]
    require(len({p for p, _, _ in sweeps}) == 1, "unmatched protocols")
    return sweeps


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reports", type=Path, nargs="+")
    parser.add_argument("--tasks", type=int, required=True)
    args = parser.parse_args()
    runs = compare(args.reports, args.tasks)
    for _, rev, table in runs:
        print(
            rev[:7],
            sum(end == "success" for _, end, _ in table.values()),
            "/",
            len(table),
        )
    for task in range(args.tasks):
        print(task, *[" ".join(map(str, table[task])) for _, _, table in runs])
