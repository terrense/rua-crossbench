"""Check internal consistency of redacted live records, without scoring simulators."""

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


def main():
    files = sorted(ROOT.glob("*.json"))
    require(files, "missing records")
    for file in files:
        try:
            check(json.loads(file.read_bytes()), file.stem)
        except (ValueError, KeyError, TypeError) as error:
            raise ValueError(f"{file.name}: {error}") from error
    print(
        f"Checked {len(files)} local receipts. No simulator rerun or suite aggregate."
    )


if __name__ == "__main__":
    main()
