"""Check internal consistency of redacted live records, without scoring simulators."""

import argparse
import json
import math
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "docs" / "qwen3" / "grounded"


def require(valid, message):
    if not valid:
        raise ValueError(message)


def check(record, name):
    require(record["id"] == name and record["submitted"] is False, "identity or scope")
    for key in ("rua", "driver"):
        require(re.fullmatch("[0-9a-f]{40}", record[key]), "revision")
    trace = record["trace"]
    for digest in (record["weights_sha256"], record["source_sha256"], trace["sha256"]):
        require(re.fullmatch("[0-9a-f]{64}", digest), "hash format")
    require(
        trace["calls"] and all(c["model"] == record["model"] for c in trace["calls"]),
        "model usage",
    )
    if "rejection_counts" in trace:
        counts = list(trace["rejection_counts"].values())
        require(
            all(type(n) is int and n > 0 for n in counts)
            and sum(counts) == trace["tool_rejected"],
            "rejection histogram",
        )
    native = record["native"]
    kind = record["benchmark"]
    spent = trace["horizon"] - trace["remaining"]
    require(0 < spent <= trace["horizon"], "invalid budget")
    require(0 < len(trace["steps"]) <= trace["turns"], "decision count")
    if kind == "RUABench":
        require(
            native["valid"] is True
            and native["official_summary_rechecked"] is True
            and native["native_suite_validation"] is True,
            "Panda verification",
        )
        require(
            native["status"] in {"failure", "success"}
            and type(native["score"]) in {float, int}
            and 0 <= native["score"] <= 100,
            "Panda verdict",
        )
        success = native["status"] == "success"
    else:
        require(kind in {"RoboDojo", "LIBERO", "RoboCasa365", "robosuite"}, "benchmark")
        require(spent == native["steps"], "native step count")
        success = native["success"]
        require(success is (native["end"] == "success"), "termination")
        if kind == "RoboDojo":
            require(
                record["scope"] == "single_arm_local_pilot"
                and record["trial"]["measured_opening"] is False
                and math.isfinite(native["score"]),
                "pilot conditions",
            )
            for key in ("applied_log_sha256", "command_log_sha256"):
                require(re.fullmatch("[0-9a-f]{64}", record[key]), "pilot hash")
        else:
            require(re.fullmatch("[0-9a-f]{64}", record["controls_sha256"]), "controls")
    # Native success may interrupt an in-flight skill before its receipt.
    incomplete = [i for i, step in enumerate(trace["steps"]) if "steps" not in step]
    reported = sum(s.get("steps", 0) for s in trace["steps"])
    if incomplete:
        require(
            success and incomplete == [len(trace["steps"]) - 1] and reported < spent,
            "unexplained missing motion receipt",
        )
    else:
        require(reported == spent, "control totals")


def check_interruption(row):
    """Check the exported recovery timeline independently of task verdicts."""
    require(
        row["status"] == "unscored"
        and row["episodes_verified"] == 0
        and row["successes"] is None
        and row["official_score"] is None
        and row["official_submission"] is False
        and row["measured_opening"] is False,
        "mislabelled camera interruption",
    )
    require(0 < row["commands"] <= row["horizon"], "command count")
    require(len(row["attempts"]) == row["recovery_steps"], "recovery count")
    last = tick = 0
    bursts = []
    for sample in row["attempts"]:
        n, k = sample["command"], sample["tick"]
        require(last < n <= row["commands"] and 1 <= k <= 7, "out of order")
        if k == 1:
            bursts.append(1)
        else:
            require(tick + 1 == k and last + 1 == n, "missing recovery control")
            bursts[-1] = k
        last, tick = n, k
        control = sample["osc"]
        require(
            len(control) == 7
            and all(math.isfinite(v) for v in control)
            and control[-1] == 0
            and math.hypot(*control[:3]) * 0.05 <= 0.0100001
            and math.hypot(*control[3:6]) * 0.3 <= 0.0550001,
            "recovery motion limit",
        )
        if sample["source"] == "occluded":
            require(sample["gap_mm"] is None, "imputed gap")
        else:
            require(
                sample["source"] == "two_view_rgb_estimate"
                and 0 <= sample["gap_mm"] <= 96,
                "invalid optical gap",
            )
    confirmed = [e["ticks"] for e in row["confirmed"]]
    require(
        confirmed == bursts or (last == row["commands"] and confirmed == bursts[:-1]),
        "inconsistent recovery confirmation",
    )


def coverage(rows):
    """Report task identities separately from episode counts across revisions."""
    groups = {}
    for row in rows:
        task, native = row["trial"], row["native"]
        key = task["task"] if "task" in task else (task["suite"], task["task_id"])
        success = (
            native["status"] == "success"
            if row["benchmark"] == "RUABench"
            else native["success"]
        )
        groups.setdefault(row["benchmark"], []).append((key, success))
    return {
        name: {
            "scored": len(entries),
            "distinct_tasks": len({k for k, _ in entries}),
            "successes": sum(ok for _, ok in entries),
            "distinct_tasks_with_success": len({k for k, ok in entries if ok}),
        }
        for name, entries in sorted(groups.items())
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--coverage", action="store_true")
    args = parser.parse_args()
    files = sorted(ROOT.glob("*.json"))
    require(files, "missing records")
    records = {}
    for file in files:
        try:
            row = json.loads(file.read_bytes())
            check(row, file.stem)
            require(row["source_sha256"] not in records, "duplicate source")
            records[row["source_sha256"]] = row
        except (ValueError, KeyError, TypeError) as error:
            raise ValueError(f"{file.name}: {error}") from error
    interruptions = sorted((ROOT.parent / "diagnostics").glob("twin*.json"))
    for file in interruptions:
        try:
            check_interruption(json.loads(file.read_bytes()))
        except (ValueError, KeyError, TypeError) as error:
            raise ValueError(f"{file.name}: {error}") from error
    if args.coverage:
        print(
            json.dumps(
                {
                    "local_cross_revision": coverage(records.values()),
                    "separate_unscored_twin_diagnostics": len(interruptions),
                },
                indent=2,
            )
        )
        return
    print(
        f"Checked {len(files)} local receipts. No simulator rerun or suite aggregate."
    )


if __name__ == "__main__":
    main()
