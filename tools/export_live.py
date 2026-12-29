"""Export one public development episode. Omit images, commands, instructions and local paths."""

import argparse
import hashlib
import json
from pathlib import Path


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def lines(path):
    return [json.loads(line) for line in path.read_text(encoding="utf8").splitlines()]


def keep(d, names):
    return {k: d[k] for k in names.split() if k in d}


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
        if kind == "inference":
            trace["calls"].append(
                keep(row, "seq stage model input_tokens output_tokens seconds")
            )
        elif kind == "dispatch":
            if row["seq"] != len(trace["steps"]):
                raise ValueError("action sequence")
            trace["steps"].append({"skill": row["action"]["skill"]})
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
                    "track_samples track_start_tick track_expired velocity_um_per_tick "
                    "correction_mm finger_obstacle",
                )
            )
        elif kind == "observe":
            trace.setdefault("views", []).append(
                keep(
                    row,
                    "seq regions depth_available depth_contacts graspable_regions "
                    "destination_conflicts obstructed_regions",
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


def export(args):
    result = {
        "id": args.name,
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
        (row,) = lines(episode)
        result["trial"] = keep(row, "suite task_id trial seed horizon warmup")
        result["native"] = keep(row, "steps end success error")
        result["source_sha256"] = digest(episode)
        files = []
        if row["success"] is not None:
            folder = episode.parent / row["session"]
            controls = folder / "controls.jsonl"
            ticks = lines(controls)
            if len(ticks) != row["steps"] or any(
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
        "--benchmark", choices=["RUABench", "LIBERO", "robosuite"], required=True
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
