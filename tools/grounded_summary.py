"""Compare coverage and execution signals across locally validated receipts."""

import argparse
import json
from collections import Counter, defaultdict

if __package__:
    from .check_grounded import ROOT, check
else:
    from check_grounded import ROOT, check


def condition(record):
    trial = record["trial"]
    task = (
        trial.get("suite", record["benchmark"]),
        trial.get("task_id", trial.get("task")),
    )
    if task[1] is None:
        raise ValueError("missing task identifier")
    fields = ("seed", "trial", "split", "scene", "layout_id", "mode", "active_arm")
    return task, tuple(trial.get(field) for field in fields)


def summarize(records):
    """Never pool weights, revisions, protocols or applications of one arm."""
    groups = defaultdict(list)
    for record in records:
        key = (
            record["rua"],
            record["benchmark"],
            record["driver"],
            record["weights_sha256"],
            record.get("scope"),
            record["trial"].get("active_arm"),
            record["trial"].get("mode"),
        )
        groups[key].append(record)
    results = []
    for key, rows in sorted(groups.items(), key=lambda item: str(item[0])):
        tasks, conditions, wins = set(), set(), set()
        successes = novel = compared = in_place = 0
        blocked = Counter()
        for row in rows:
            identity = condition(row)
            if identity in conditions:
                raise ValueError(f"duplicate local condition in {row['id']}")
            conditions.add(identity)
            tasks.add(identity[0])
            native = row["native"]
            if native.get("success", native.get("status") == "success"):
                successes += 1
                wins.add(identity[0])
            trace = row["trace"]
            for item in trace.get("comparisons", []):
                if type(item.get("novel")) is bool:
                    compared += 1
                    novel += int(item["novel"])
            for step in trace["steps"]:
                in_place += int(step.get("lift_requested") is False)
                if step.get("status") == "blocked":
                    blocked[step["stage"]] += 1
        rua, benchmark, driver, weights, scope, arm, mode = key
        results.append(
            {
                "rua": rua,
                "benchmark": benchmark,
                "driver": driver,
                "weights_sha256": weights,
                "scope": scope,
                "active_arm": arm,
                "mode": mode,
                "distinct_tasks": len(tasks),
                "tasks_with_success": len(wins),
                "scored_conditions": len(conditions),
                "successes": successes,
                "choices_outside_menu": novel,
                "measured_choices": compared,
                "stationary_closure_requests": in_place,
                "blocked_by_stage": dict(sorted(blocked.items())),
                "records": sorted(row["id"] for row in rows),
            }
        )
    return results


def published():
    for path in sorted(ROOT.glob("*.json")):
        record = json.loads(path.read_bytes())
        check(record, path.stem)
        yield record


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", help="full RUA Git commit")
    args = parser.parse_args()
    selected = [
        r for r in published() if not args.revision or r["rua"] == args.revision
    ]
    if not selected:
        parser.error("no published records for this revision")
    print(json.dumps(summarize(selected), indent=2))
