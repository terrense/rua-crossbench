"""Export one public development episode. Omit images, commands, instructions and local paths."""

import argparse
import hashlib
import json
import math
from pathlib import Path


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def lines(path):
    return [json.loads(line) for line in path.read_text(encoding="utf8").splitlines()]


def read_episode(path, index=None):
    """Hash the selected bytes and the batch from the same ledger snapshot."""
    data = path.read_bytes()
    records = data.splitlines(keepends=True)
    if index is None:
        if len(records) != 1:
            raise ValueError("expected one episode without --row")
        return json.loads(records[0].decode("utf8")), {
            "source_sha256": hashlib.sha256(data).hexdigest()
        }
    if type(index) is not int or not 0 <= index < len(records):
        raise ValueError("episode row out of range")
    rows = [json.loads(raw.decode("utf8")) for raw in records]
    seen = set()
    for row in rows:
        try:
            key = (row["suite"], row["task_id"], row.get("split"), row["trial"], row["seed"])
            if key in seen:
                raise ValueError("duplicate episode in batch")
            seen.add(key)
        except (KeyError, TypeError) as error:
            raise ValueError("invalid batch episode identity") from error
    return rows[index], {
        "source_sha256": hashlib.sha256(records[index]).hexdigest(),
        "batch_sha256": hashlib.sha256(data).hexdigest(),
        "batch_row": index,
    }


def keep(d, names):
    return {k: d[k] for k in names.split() if k in d}


# Only these constant policy messages may enter the public histogram. An
# exception from another component could contain paths or prompt fragments.
REJECTION_CODES = {
    "translation needs 4 to 110 mm and zero yaw": "translation_arguments",
    "translation needs 4 to 60 mm and zero yaw": "contact_translation_arguments",
    "same stalled direction": "stalled_direction",
    "repeated vertical stop": "repeated_descent",
    "redundant jaw command": "redundant_jaw",
    "this tool requires zero offsets": "nonzero_offsets",
    "turn needs zero translation and 5 to 30 degrees in either direction": "turn_arguments",
    "ambiguous contact or finger clearance": "contact_clearance",
    "insufficient clearance for free translation": "translation_clearance",
    "same blocked contact": "blocked_contact",
    "same stalled approach": "stalled_approach",
    "visited endpoint": "visited_endpoint",
    "workspace or command budget": "workspace_or_budget",
}


def summarize(path):
    events = lines(path)
    if not events or events[0]["event"] != "begin":
        raise ValueError("no session start")
    trace = keep(events[0], "horizon turns")
    trace["sha256"] = digest(path)
    trace["calls"] = []
    trace["steps"] = []
    for row in events:
        kind = row["event"]
        if kind == "queries":
            intent = (row.get("phrases") or {}).get("intent")
            if intent in ("lift", "pull", "push", "rotate", "other"):
                trace["contact_intent"] = intent
        if kind == "inference":
            trace["calls"].append(
                keep(row, "seq stage model input_tokens output_tokens seconds")
            )
        elif kind == "tool_selection":
            trace.setdefault("comparisons", []).append(
                keep(row, "seq selected presentation novel")
            )
        elif kind in {"tool_rejected", "tool_fallback"}:
            trace[kind] = trace.get(kind, 0) + 1
            if kind == "tool_rejected":
                codes = trace.setdefault("rejection_counts", {})
                code = REJECTION_CODES.get(row.get("reason"), "other")
                codes[code] = codes.get(code, 0) + 1
        elif kind == "dispatch":
            if row["seq"] != len(trace["steps"]):
                raise ValueError("action sequence")
            dispatched = {"skill": row["action"]["skill"]}
            if row["action"].get("args", {}).get("lift") == 0:
                dispatched["lift_requested"] = False
            trace["steps"].append(dispatched)
        elif kind == "motion":
            action = trace["steps"][row["seq"] - 1]
            if action["skill"] != row["receipt"]["skill"]:
                raise ValueError("dispatch/receipt mismatch")
            if row["receipt"]["stage"] == "lift":
                action["end_z_mm"] = row["receipt"]["actual_mm"][2]
            action.update(
                keep(
                    row["receipt"],
                    "status stage steps stage_steps error_mm opening_mm "
                    "orientation_error_mrad jaw transport_gap_lost guarded_move min_gap_mm "
                    "extended_descent extended_lift extended_transit lift_z_gap_mm ramped_lift "
                    "lift_brake_at_mm lift_brake_steps lift_hold_samples contact_only contact_lost "
                    "thin_load_brakes transit_eta_steps track_recovered track_rejected_obstacle "
                    "track_samples track_start_tick track_expired velocity_um_per_tick "
                    "track_age_ticks rejected_shift_um track_stale track_shift_exceeded "
                    "track_handoff_tick track_handoff_age track_handoff_mm track_ambiguous "
                    "correction_mm finger_obstacle label_read_tick label_conflict",
                )
            )
        elif kind == "observe":
            trace.setdefault("views", []).append(
                keep(
                    row,
                    "seq regions depth_available depth_contacts graspable_regions "
                    "destination_conflicts obstructed_regions label_excluded",
                )
            )
            if row["seq"]:
                action = trace["steps"][row["seq"] - 1]
                action["identity"] = (row.get("identity") or {}).get("status")
                action["visual_carried"] = row.get("carried")
        elif kind == "motion_unverified":
            trace["unverified"] = keep(row, "stage reason")
        elif kind == "session_error":
            trace["error"] = row["kind"]
        elif kind == "loop_end":
            trace["loop"] = keep(row, "reason receipts")
        elif kind == "end":
            trace["remaining"] = row["remaining"]
    return trace


def verify_gym_controls(row, ticks):
    """RoboCasa reports success separately from Gym termination and truncation."""
    if not ticks or len(ticks) != row["steps"] or len(ticks) > row["horizon"]:
        raise ValueError("invalid Gym control count")
    for i, tick in enumerate(ticks, 1):
        if tick["step"] != i or not all(
            type(tick.get(k)) is bool for k in ("success", "terminated", "truncated")
        ):
            raise ValueError("invalid Gym control")
        end = next((k for k in ("success", "terminated", "truncated") if tick[k]), None)
        if end and i < len(ticks):
            raise ValueError("controls after Gym termination")
    expected = end or ("horizon" if len(ticks) == row["horizon"] else "stopped")
    if row["end"] != expected or row["success"] is not ticks[-1]["success"]:
        raise ValueError("invalid Gym termination")


def gym_activity(ticks):
    """Count commanded motion without assuming that it was achieved."""
    counts = {"arm_commands": 0, "base_commands": 0, "jaw_switches": 0}
    previous = None
    for tick in ticks:
        action = tick["action"]
        for key, size in (
            ("end_effector_position", 3),
            ("end_effector_rotation", 3),
            ("base_motion", 4),
            ("gripper_close", 1),
            ("control_mode", 1),
        ):
            part = action.get("action." + key)
            if (
                not isinstance(part, list)
                or len(part) != size
                or not all(
                    type(v) in (float, int) and math.isfinite(v) and abs(v) <= 1
                    for v in part
                )
            ):
                raise ValueError("invalid Gym action")
        jaw = action["action.gripper_close"][0]
        if jaw not in (0, 1) or action["action.control_mode"] != [0]:
            raise ValueError("invalid Gym command mode")
        counts["arm_commands"] += int(
            any(action["action.end_effector_position"])
            or any(action["action.end_effector_rotation"])
        )
        counts["base_commands"] += int(any(action["action.base_motion"]))
        counts["jaw_switches"] += int(previous is not None and jaw != previous)
        previous = jaw
    return counts


def export(args):
    index = getattr(args, "row", None)
    if index is not None and args.benchmark == "RUABench":
        raise ValueError("RUABench does not support --row")
    result = {
        "id": args.name if index is None else args.out.stem,
        "benchmark": args.benchmark,
        "submitted": False,
        "rua": args.rua,
        "driver": args.driver,
        "model": args.model,
    }
    if getattr(args, "weights_sha256", None):
        result["weights_sha256"] = args.weights_sha256
    if args.benchmark == "RUABench":
        checked = args.root / "runs" / args.name / "checked.json"
        native = read(checked)
        if native["submitted"] or native["scope"] != "local_development":
            raise ValueError("only local full-budget manifests")
        if args.rua and (
            native["project_dirty"] or native["project_revision"] != args.rua
        ):
            raise ValueError("project snapshot mismatch")
        result["native"] = keep(
            native,
            "status valid score infrastructure_reason native_suite_validation "
            "official_summary_rechecked project_sha256 project_dirty upstream_revision "
            "physics_steps sim_time_s rendered token_coverage token_entries observed_input_tokens "
            "observed_output_tokens preflight_sha256 receipt_sha256 process_wall_s",
        )
        result["trial"] = keep(
            native["trial"], "trial_id task scene seed mode budget execution checkpoint"
        )
        result["source_sha256"] = digest(checked)
        files = list((args.root / "agent" / args.name).glob("*/events.jsonl"))
    else:
        episode = args.root / args.name / "episodes.jsonl"
        row, provenance = read_episode(episode, index)
        result.update(provenance)
        result["trial"] = keep(row, "suite task_id trial seed horizon warmup")
        if args.benchmark == "RoboCasa365":
            result["trial"].update(
                keep(row, "split registry_horizon development_cap robocasa")
            )
        result["native"] = keep(row, "steps end success error")
        files = []
        if row["success"] is not None:
            folder = episode.parent / row["session"]
            controls = folder / "controls.jsonl"
            ticks = lines(controls)
            if args.benchmark == "RoboCasa365":
                verify_gym_controls(row, ticks)
                result["command_counts"] = gym_activity(ticks)
            elif len(ticks) != row["steps"] or any(
                step["step"] != i
                or step["done"] is not (i == len(ticks) and row["success"])
                for i, step in enumerate(ticks, 1)
            ):
                raise ValueError("invalid native termination sequence")
            result["controls_sha256"] = digest(controls)
            files.append(folder / "events.jsonl")
    if files:
        (trace,) = files
        result["trace"] = summarize(trace)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("name")
    parser.add_argument(
        "--row",
        type=int,
        help="Zero-based episodes.jsonl row. The output filename stem becomes the episode ID.",
    )
    parser.add_argument(
        "--benchmark",
        choices=["RUABench", "LIBERO", "robosuite", "RoboCasa365"],
        required=True,
    )
    parser.add_argument("--rua")
    parser.add_argument("--driver")
    parser.add_argument("--model", required=True)
    parser.add_argument("--weights-sha256")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    doc = export(args)
    with args.out.open("x", encoding="utf8", newline="\n") as f:
        print(json.dumps(doc, ensure_ascii=False, indent=2, allow_nan=False), file=f)
