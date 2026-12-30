"""Validate complete matched task sweeps against public episode records."""

import argparse
import json
import re
from collections import Counter
from pathlib import Path

from .audit_proposals import totals
from .check_live import require, validate, validate_contacts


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
            retries = decision.get("off_menu_retries", 0)
            requested = decision["off_menu_proposals"]
            calls = sum(
                c["stage"] == "contact" and c["seq"] == seq for c in trace["calls"]
            )
            require(0 <= retries <= requested and calls == requested + retries, "contact calls")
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


def contact_totals(folder, table):
    """Keep physical evidence separate from command and selection counts."""
    counts = Counter()
    for name, _, _ in table.values():
        episode = json.loads((folder / "episodes" / f"{name}.json").read_bytes())
        report = json.loads((folder / f"{name}-contacts.json").read_bytes())
        validate_contacts(episode, report)
        goal = report["goal_audit"]
        counts[goal["status"]] += 1
        for item in goal["grasps"]:
            if not item["verified"]:
                counts["unverified"] += 1
                continue
            counts["grasp"] += 1
            if item["blocked_descent"]:
                counts["blocked"] += 1
                target = item["descent_touched_target"]
                other = item["descent_touched_other"]
                key = ("target" if target else "") + ("_other" if other else "")
                counts["blocked_" + (key.strip("_") or "neither")] += 1
            if item["target_contact_at_close"] is not None:
                counts["close"] += 1
                counts["target_at_close"] += item["target_contact_at_close"]
                counts["target_bilateral_at_close"] += item["target_bilateral_at_close"]
            if item["lift_samples"]:
                counts["lift_attempted"] += 1
                counts["target_at_lift_end"] += item["target_contact_at_lift_end"]
    return dict(counts)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reports", type=Path, nargs="+")
    parser.add_argument("--tasks", type=int, required=True)
    parser.add_argument("--contacts", action="store_true", help="Check and count replay evidence")
    args = parser.parse_args()
    runs = compare(args.reports, args.tasks)
    for path, (_, rev, table) in zip(args.reports, runs, strict=True):
        print(
            rev[:7],
            sum(end == "success" for _, end, _ in table.values()),
            "/",
            len(table),
        )
        if args.contacts:
            print(json.dumps(contact_totals(path.parent, table), sort_keys=True))
    for task in range(args.tasks):
        print(task, *[" ".join(map(str, table[task])) for _, _, table in runs])
