"""Audit public records internally. Does not replay physics or attest private files."""

import csv
import hashlib
import io
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "docs/live-rua"
QWEN3 = "Qwen3-1.7B-Q8_0"


def require(condition, description):
    if not condition:
        raise ValueError(description)


def sha(text, length=64):
    return bool(re.fullmatch(f"[a-f0-9]{{{length}}}", text))


def validate(record):
    b, trial, native = record["benchmark"], record["trial"], record["native"]
    require(
        record["submitted"] is False and sha(record["source_sha256"]), "local record"
    )
    require(b in ("RUABench", "LIBERO", "robosuite"), "unknown benchmark")
    if record["model"] in {"q4_k_m", QWEN3}:
        require(sha(record["rua"], 40) and sha(record["driver"], 40), "revision")
        if record["model"] == QWEN3:
            require(sha(record.get("weights_sha256", "")), "weights")
    else:
        require(
            record["model"] == "bf16" and record["rua"] is None, "diagnostic provenance"
        )
    if b == "RUABench":
        require(
            trial["mode"] == "offline" and sha(native["project_sha256"]),
            "Panda manifest",
        )
        if not native["valid"]:
            require(
                native["score"] is None and native["infrastructure_reason"],
                "infra score",
            )
            return "invalid", ""
        require(
            native["native_suite_validation"] and native["official_summary_rechecked"],
            "native validation missing",
        )
        require(
            not native["project_dirty"] and native["infrastructure_reason"] is None,
            "provenance",
        )
        require(0 <= native["score"] <= 100, "score")
        require(
            0 < native["physics_steps"] <= trial["budget"]["max_env_steps"], "physics"
        )
        require(0 < native["sim_time_s"] <= trial["budget"]["max_sim_time_s"], "clock")
        verdict, score = native["status"], native["score"]
    else:
        if native["end"] == "error":
            require(native["success"] is None and native["error"], "error score")
            return "invalid", ""
        require(
            native["end"] in {"success", "stopped", "horizon"}, "native termination"
        )
        require(native["success"] is (native["end"] == "success"), "success mismatch")
        require(sha(record["controls_sha256"]), "controls")
        verdict, score = native["end"], int(native["success"])
    t = record["trace"]
    if record["model"] == QWEN3:
        require(
            t["calls"] and all(c["model"] == QWEN3 for c in t["calls"]), "wrong model"
        )
    used = t["horizon"] - t["remaining"]
    require(sha(t["sha256"]) and 0 <= used <= t["horizon"], "trace")
    require(len(t["steps"]) <= t["turns"] and not t.get("error"), "loop")
    if b != "RUABench":
        require(
            used == native["steps"] and t["horizon"] == trial["horizon"],
            "control budget",
        )
    else:
        for key in ("input_tokens", "output_tokens"):
            require(sum(c[key] for c in t["calls"]) == native["observed_" + key], key)
    completed = 0
    for i, action in enumerate(t["steps"]):
        if "status" not in action:
            require(i == len(t["steps"]) - 1 and not t.get("loop"), "missing receipt")
            continue
        completed += action["steps"]
        if "stage_steps" in action:
            require(
                sum(action["stage_steps"].values()) == action["steps"],
                "motion breakdown",
            )
        if "jaw" in action:
            stage = "close" if action["jaw"]["target_mm"] == 0 else "open"
            require(
                len(action["jaw"]["samples_mm"]) == action["stage_steps"][stage],
                "jaw samples",
            )
        if "lift_z_gap_mm" in action:
            samples = action["lift_z_gap_mm"]
            require(
                len(samples) == min(24, action["stage_steps"].get("lift", 0)) + 1
                and all(len(p) == 2 and all(type(x) is int for x in p) for p in samples)
                and samples[0][1] == action["jaw"]["samples_mm"][-1],
                "lift feedback",
            )
        if action.get("transport_gap_lost"):
            require(
                action["status"] in {"empty_closure", "close_unconfirmed"}, "false hold"
            )
    require(completed <= used, "receipt exceeds budget")
    if t.get("loop"):
        require(
            t["loop"] == {"reason": "budget_turns", "receipts": t["turns"]},
            "loop reason",
        )
        require(completed == used and len(t["steps"]) == t["turns"], "completed loop")
    return verdict, score


def index(root=ROOT):
    files = sorted((root / "episodes").glob("*.json"))
    require(files, "empty archive")
    output = io.StringIO()
    rows = csv.writer(output, lineterminator="\n")
    rows.writerow(
        [
            "id",
            "benchmark",
            "model",
            "rua",
            "outcome",
            "score",
            "commands",
            "model_calls",
            "receipts",
            "record_sha256",
        ]
    )
    for file in files:
        raw = file.read_bytes()
        record = json.loads(raw)
        require(record["id"] == file.stem, "file mismatch")
        outcome, score = validate(record)
        t = record.get("trace")
        receipts = (
            " ".join(
                f"{step['skill']}/{step.get('stage', '-')}/{step.get('status', 'unverified')}"
                for step in t["steps"]
            )
            if t
            else ""
        )
        rows.writerow(
            [
                file.stem,
                record["benchmark"],
                record["model"],
                (record["rua"] or "")[:7],
                outcome,
                score,
                t["horizon"] - t["remaining"] if t else "",
                len(t["calls"]) if t else "",
                receipts,
                hashlib.sha256(raw).hexdigest(),
            ]
        )
    return output.getvalue()


if __name__ == "__main__":
    root = ROOT
    if sys.argv[1:2] == ["--qwen3"]:
        root = ROOT.parent / "qwen3"
        del sys.argv[1]
    dest = root / "episodes.csv"
    data = index(root)
    if sys.argv[1:] == ["--write"]:
        dest.write_text(data, encoding="utf8", newline="\n")
    else:
        require(
            not sys.argv[1:] and dest.read_text(encoding="utf8") == data,
            "index mismatch",
        )
    print(f"Validated {len(data.splitlines()) - 1} local records")
