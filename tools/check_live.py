"""Audit public records internally. Does not replay physics or attest private files."""

import csv
import hashlib
import io
import json
import math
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


def validate_exclusions(trace):
    """A short-lived conflict must have a preceding rejected approach."""
    views = trace.get("views", [])
    if not any("label_excluded" in v for v in views):
        return
    age = None
    for i, view in enumerate(views):
        excluded = view.get("label_excluded")
        require(
            i <= len(trace["steps"]) and view["seq"] == i and type(excluded) is bool,
            "label observation",
        )
        if i:
            last = trace["steps"][i - 1]
            if last.get("label_conflict"):
                age = 0
            elif age is not None:
                age += last["steps"]
        if excluded:
            require(
                age is not None and age <= 36
                and view.get("depth_available") is True and view["depth_contacts"] > 0,
                "unverified exclusion",
            )
        else:
            age = None


def validate(record):
    b, trial, native = record["benchmark"], record["trial"], record["native"]
    if {"batch_sha256", "batch_row"} & record.keys():
        require(
            b != "RUABench"
            and sha(record.get("batch_sha256", ""))
            and type(record.get("batch_row")) is int
            and record["batch_row"] >= 0,
            "invalid batch reference",
        )
    require(
        record["submitted"] is False and sha(record["source_sha256"]), "local record"
    )
    require(
        b in ("RUABench", "LIBERO", "robosuite", "RoboCasa365"), "unknown benchmark"
    )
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
        endings = {"success", "stopped", "horizon"}
        if b == "RoboCasa365":
            endings.update(("terminated", "truncated"))
            counts = record.get("command_counts", {})
            for field in ("arm_commands", "base_commands", "jaw_switches"):
                require(
                    type(counts.get(field)) is int
                    and 0
                    <= counts[field]
                    <= native["steps"] - int(field == "jaw_switches"),
                    "Gym commands",
                )
            require(
                trial["suite"] == "robocasa365"
                and trial["robocasa"] == "1.0.1"
                and trial["split"] in {"pretrain", "target"}
                and 0 < native["steps"] <= trial["horizon"] <= trial["registry_horizon"]
                and trial["development_cap"]
                is (trial["horizon"] < trial["registry_horizon"]),
                "Gym trial",
            )
            if native["end"] in {"horizon", "stopped"}:
                require(
                    (native["end"] == "horizon")
                    == (native["steps"] == trial["horizon"]),
                    "Gym horizon",
                )
        require(native["end"] in endings, "native termination")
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
    validate_exclusions(t)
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
        if "label_read_tick" in action or "label_conflict" in action:
            tick = action.get("label_read_tick")
            phases = action["stage_steps"]
            approach = phases.get("raise", 0) + phases.get("transit", 0)
            require(
                action["skill"] == "grasp"
                and type(tick) is int
                and approach + 2 <= tick <= approach + phases.get("descend", 0),
                "invalid label read",
            )
            if "label_conflict" in action:
                require(
                    action["label_conflict"] is True
                    and action["stage"] == "descend"
                    and action["status"] == "blocked"
                    and action["steps"] == tick
                    and not phases.get("close")
                    and not phases.get("lift"),
                    "invalid label conflict",
                )
        if "track_start_tick" in action:
            start = action["track_start_tick"]
            require(
                type(start) is int
                and 0 <= start <= action["steps"]
                and action.get("track_samples", 0) >= 5
                and action["skill"] == "grasp"
                and action["stage_steps"].get("transit", 0) > 0,
                "invalid transit tracking evidence",
            )
        if {
            "track_handoff_tick",
            "track_handoff_age",
            "track_handoff_mm",
        } & action.keys():
            stages = action["stage_steps"]
            age = action.get("track_handoff_age")
            shift = action.get("track_handoff_mm")
            tick = action.get("track_handoff_tick")
            require(
                action["skill"] == "grasp"
                and type(tick) is int
                and tick > 0
                and tick == stages.get("raise", 0) + stages.get("transit", 0)
                and type(age) is int
                and 0 <= age <= 2
                and type(shift) is int
                and 0 <= shift <= 95,
                "invalid tracking handoff",
            )
        if "track_ambiguous" in action:
            require(
                action["track_ambiguous"] is True
                and action["skill"] == "grasp"
                and action["status"] == "blocked",
                "ambiguous track cannot continue",
            )
        if {
            "track_age_ticks",
            "rejected_shift_um",
            "track_stale",
            "track_shift_exceeded",
        } & action.keys():
            age, shift = action.get("track_age_ticks"), action.get("rejected_shift_um")
            require(
                action.get("track_expired") is True
                and action.get("status") == "blocked"
                and type(age) is int
                and 0 <= age <= action["steps"]
                and type(shift) is int
                and shift >= 0
                and action.get("track_stale") is (age > 18)
                and type(action.get("track_shift_exceeded")) is bool
                and (
                    shift == 95000 or action["track_shift_exceeded"] is (shift > 95000)
                )
                and (action["track_stale"] or action["track_shift_exceeded"]),
                "invalid tracking stop",
            )
        if "jaw" in action:
            stage = "close" if action["jaw"]["target_mm"] == 0 else "open"
            require(
                len(action["jaw"]["samples_mm"]) == action["stage_steps"][stage],
                "jaw samples",
            )
            if "settle_steps" in action["jaw"]:
                extra = action["jaw"]["settle_steps"]
                require(
                    stage == "close"
                    and action["skill"] == "grasp"
                    and type(extra) is int
                    and 1 <= extra <= 5
                    and action["stage_steps"][stage] == 13 + extra,
                    "unaccounted settling ticks",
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


def validate_contacts(record, report):
    """Cross-check replay aggregates against public motion receipts."""
    require(
        record["benchmark"] == "LIBERO"
        and report["controls_sha256"] == record["controls_sha256"],
        "contact provenance",
    )
    motions = record["trace"]["steps"]
    if "goal_audit" in report:
        validate_goal_audit(motions, report["goal_audit"])
    expected = {
        seq: step
        for seq, step in enumerate(motions, 1)
        if step.get("stage_steps", {}).get("lift")
    }
    require(
        report["checked_motion_endpoints"] == sum("status" in s for s in motions)
        and [item["seq"] for item in report["lifts"]] == list(expected),
        "contact coverage",
    )
    for item in report["lifts"]:
        step = expected[item["seq"]]
        ticks = step["stage_steps"]["lift"] + 1
        matched = item["bilateral_samples_in_lift"]
        require(
            item["lift_samples"] == ticks
            and abs(item["gap_at_close_mm"] - step["lift_z_gap_mm"][0][1]) <= 1
            and type(matched) is int
            and 0 <= matched <= ticks
            and (not matched or item["both_on_same_body_at_close"])
            and (not item["retained_bilateral_contact_at_lift_end"] or matched >= 2),
            "contact measurements",
        )


def validate_goal_audit(motions, audit):
    """The goal analysis can abstain, but never add a pick or a lift."""
    if audit["status"] == "abstained":
        require(audit["grasps"] == [], "goal abstention")
        return
    picks = {i: s for i, s in enumerate(motions, 1) if s["skill"] == "grasp"}
    require(
        audit["status"] == "resolved"
        and [g["seq"] for g in audit["grasps"]] == list(picks),
        "goal coverage",
    )
    for g in audit["grasps"]:
        step = picks[g["seq"]]
        require(g["verified"] is ("status" in step), "goal verification")
        if not g["verified"]:
            require(set(g) == {"seq", "verified"}, "unverified grasp evidence")
            continue
        n = step["stage_steps"].get("lift", 0)
        touched = g["target_contact_lift_samples"]
        both = g["target_bilateral_lift_samples"]
        peak = g["target_peak_rise_mm"]
        require(
            type(g["lift_samples"]) is int
            and g["lift_samples"] == n
            and type(touched) is int
            and type(both) is int
            and 0 <= both <= touched <= n
            and g["blocked_descent"]
            is (step["stage"] == "descend" and step["status"] == "blocked")
            and type(g["receiver_touched"]) is bool,
            "goal motion",
        )
        for phase, fields in [
            ("descend", ["descent_touched_target", "descent_touched_other"]),
            (
                "close",
                [
                    "target_contact_at_close",
                    "target_bilateral_at_close",
                    "other_contact_at_close",
                ],
            ),
            ("lift", ["target_contact_at_lift_end"]),
        ]:
            for field in fields:
                require(
                    type(g[field]) is bool
                    if step["stage_steps"].get(phase)
                    else g[field] is None,
                    "goal phase",
                )
        require(
            (not g["target_bilateral_at_close"] or g["target_contact_at_close"])
            and (not g["target_contact_at_lift_end"] or touched > 0)
            and (
                (type(peak) in (int, float) and math.isfinite(peak) and peak >= 0)
                if n
                else peak is None
            ),
            "goal contact",
        )


def index(root=ROOT, *, model=None):
    files = sorted((root / "episodes").glob("*.json"))
    require(files, "empty archive")
    output = io.StringIO()
    rows = csv.writer(output, lineterminator="\n")
    extra = (
        ["driver", "task", "scene_or_suite", "seed", "trial_or_mode"] if model else []
    )
    weights = None
    rows.writerow(
        [
            "id",
            "benchmark",
            "model",
            "rua",
            *extra,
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
        fields = []
        if model:
            require(record["model"] == model, "mixed model series")
            contacts = root / f"{file.stem}-contacts.json"
            if contacts.exists():
                validate_contacts(
                    record, json.loads(contacts.read_text(encoding="utf8"))
                )
            weights = weights or record["weights_sha256"]
            require(record["weights_sha256"] == weights, "mixed model weights")
            trial = record["trial"]
            fields = [
                record["driver"][:7],
                trial.get("task", trial.get("task_id")),
                trial.get("scene", trial.get("suite")),
                trial["seed"],
                trial.get("mode", trial.get("trial")),
            ]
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
                *fields,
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
    data = index(root, model=QWEN3 if root != ROOT else None)
    if sys.argv[1:] == ["--write"]:
        dest.write_text(data, encoding="utf8", newline="\n")
    else:
        require(
            not sys.argv[1:] and dest.read_text(encoding="utf8") == data,
            "index mismatch",
        )
    print(f"Validated {len(data.splitlines()) - 1} local records")
