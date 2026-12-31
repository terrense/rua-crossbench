"""Frozen-trajectory diagnostics only. No model client, action loop or evaluator."""

import argparse
import hashlib
import json
import math
import sys
from collections import Counter
from itertools import permutations
from pathlib import Path

import cv2
import numpy as np
from freeze_evidence import audit

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "docs/qwen3/first30"
REPORT = PUBLIC.parent / "harness-replay"


def load(path):
    return json.loads(path.read_bytes())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require(cond, msg):
    if not cond:
        raise ValueError(msg)


def inspect_parts(tick, boxes, regions, landmarks, sensors):
    """Compare reference boxes AFTER observation, never passed to perception."""
    from agent_harness.manipulation.scene_geometry import measure

    rows = []
    for name, (x0, y0, x1, y1) in boxes.items():

        def inside(p, x0=x0, x1=x1, y0=y0, y1=y1):
            return x0 <= p[0] <= x1 and y0 <= p[1] <= y1

        uv = [
            round(((lo + hi) // 2 + 0.5) * 999 / 256) for lo, hi in ((x0, x1), (y0, y1))
        ]
        point = measure(sensors, *uv)
        rows.append(
            {
                "tick": tick,
                "part": name,
                "region": any(
                    inside(r["measurement"]["pixel"])
                    for r in regions
                    if r["measurement"].get("in_workspace")
                ),
                "landmark": any(inside(p["pixel"]) for p in landmarks),
                "manual_probe": point["status"],
                "probe_in_workspace": point.get("in_workspace"),
                "probe_xyz_mm": point.get("xyz_mm"),
                "probe_reason": point["reason"],
            }
        )
    return rows


def inspect_frames(paths, reference):
    from agent_harness.manipulation import rgb, rig, scene_geometry

    observer = scene_geometry.SurfaceObserver()
    result = Counter(
        eligible=0, alternatives=0, caps=0, associated=0, moving=0, motion_hints=0
    )
    parts, ticks, asked = [], [], {f["tick"]: f["boxes"] for f in reference}
    checksum = hashlib.sha256()
    for path in sorted(paths, key=lambda p: int(p.stem.split("-")[-1])):
        tick = int(path.stem.split("-")[-1])
        require(not ticks or ticks[-1] < tick, "invalid public capture sequence")
        ticks.append(tick)
        checksum.update(path.read_bytes())
        with np.load(path, allow_pickle=False) as src:
            rig.configure_public(**json.loads(str(src["calibration"])))
            sensors = {
                k: src[k] for k in ("pos", "quat", "depth_m", "images", "opening")
            }
        observer.advance(sensors, tick)
        regions = rgb.observe(sensors)[0]["regions"]
        stats = Counter(observer.observe(sensors, regions, tick))
        landmarks = observer.landmarks(sensors["images"][0])
        stats.update(frames=1, regions=len(regions), landmarks=len(landmarks))
        stats["caps"] = sum("depth_contact" in r for r in regions)
        stats["eligible"] = sum(
            scene_geometry.comparable_contact(r, r["measurement"].get("alternative"))
            for r in regions
        )
        for k in (
            "measured",
            "in_workspace",
            "associated",
            "moving",
            "alternatives",
            "caps",
            "motion_hints",
            "visible_features",
            "landmarks",
        ):
            stats[k + "_frames"] = int(stats[k] > 0)
        result.update(stats)
        if tick in asked:
            parts.extend(inspect_parts(tick, asked[tick], regions, landmarks, sensors))
    require(set(asked) <= set(ticks), "reference frame unavailable")
    return {
        "counters": result,
        "capture_sha256": checksum.hexdigest(),
        "inspection": parts,
        "inspected_ticks": sorted(asked),
        "sampling_ticks": sorted(set(np.diff(ticks).tolist())),
    }


def coverage(parts):
    return {
        "boxes": len(parts),
        "region": sum(r["region"] for r in parts),
        "region_or_landmark": sum(r["region"] or r["landmark"] for r in parts),
        "queried_center_measured": sum(r["manual_probe"] == "measured" for r in parts),
        "queried_center_within_workspace": sum(
            bool(r["probe_in_workspace"]) for r in parts
        ),
    }


def surfaces(records, private, reference):
    labels = {e["id"]: e for e in reference["cases"]}
    baseline = load(PUBLIC / "depth-audit.json")["data"]
    cases, total = [], Counter()
    for r in records:
        trace = private[r["id"]].get("trace")
        if not trace:
            continue
        paths = list(Path(trace).parent.glob("public-*.npz"))
        if not paths:
            continue
        info = labels.get(r["id"], {})
        row = inspect_frames(paths, info.get("frames", []))
        require(
            row["counters"]["frames"] == baseline[r["task"]]["sampled_frames"],
            "missing public capture",
        )
        total.update(row["counters"])
        cases.append(dict(id=r["id"], partition=info.get("partition"), **row))
    require(
        {r["task"] for r in records if r["id"] in {x["id"] for x in cases}}
        == set(baseline),
        "public capture manifest mismatch",
    )
    require(set(labels) <= {x["id"] for x in cases}, "missing inspection cases")
    return {
        "total": total,
        "cases": cases,
        "coverage": coverage([p for x in cases for p in x["inspection"]]),
        "partitions": {
            name: coverage(
                [p for x in cases if x["partition"] == name for p in x["inspection"]]
            )
            for name in sorted({e["partition"] for e in labels.values()})
        },
    }


def decisions(record, path):
    from agent_harness.manipulation import action_review, metric_policy, motion_evidence

    events = (
        [json.loads(line) for line in Path(path).read_bytes().splitlines() if line]
        if path
        else []
    )
    receipts = {e["seq"]: e["receipt"] for e in events if e["event"] == "motion"}
    counts, faults, checks, sites = Counter(), Counter(), Counter(), []
    for step in record["steps"]:
        turn = step["turn"]
        counts["decisions"] += 1
        order, options = step["order"], step["options"]
        original = order[step["rank"] - 1]
        require(
            options[original]["skill"] == step["skill"], "selection archive mismatch"
        )
        # Re-encode the same intended option, not the same letter, across presentations.
        for perm in permutations(order):
            choice = {"choice": "ABC"[perm.index(original)]}
            got = metric_policy.choice_index(choice, perm)
            require(got == original, "selection remap failed")
            counts["order_checks"] += 1
        counts["tool_rejections"] += len(step["rejections"])
        counts["zero_offset_errors"] += step["rejections"].count(
            "this tool requires zero offsets"
        )
        receipt = receipts.get(turn)
        if receipt is None:
            counts["no_receipt"] += 1
            sites.clear()
            continue
        detail = motion_evidence.describe(receipt)
        counts["receipts"] += 1
        counts["motion_window_unknown"] += int(detail["position_trend"] == "unknown")
        counts["co_motion_unknown"] += int(detail["co_motion"] == "unknown")
        checks[detail["next_check"]] += 1
        sites = [x for x in sites if turn - x[0] <= action_review.WINDOW]
        changed = action_review.scene_changed(receipt)
        if step["skill"] == "grasp":
            counts["grasp"] += 1
            counts[step["result"]] += 1
            preclose = receipt["status"] in {"blocked", "timeout"} and receipt.get(
                "stage"
            ) in {"raise", "transit", "descend"}
            require(
                preclose == ("grasp_before_jaw_block" in step["flags"]),
                "preclose classification mismatch",
            )
            if preclose:
                faults[detail["fault"]] += 1
                counts["before_jaw"] += 1
            # Use archived work-frame points. Reprojecting under today's camera would be invalid.
            xyz, yaw = step["position"], step["arguments"]["yaw"]
            require(
                len(xyz) == 3 and all(math.isfinite(x) for x in xyz),
                "invalid contact point",
            )
            n = sum(action_review.near(xyz, yaw, pos, angle) for _, pos, angle in sites)
            counts["similar_prior"] += int(n > 0)
            counts["two_similar_prior"] += int(n >= 2)
            if (
                step["result"] in ("blocked", "timeout", "empty_closure")
                and not changed
            ):
                sites.append((turn, xyz, yaw))
            else:
                sites.clear()
        if changed or step["skill"] in {"press", "release"}:
            sites.clear()
    return {
        "id": record["id"],
        "bench": record["bench"],
        "task": record["task"],
        "original": record["status"],
        "counts": counts,
        "preclose": faults,
        "recommendations": checks,
    }


def aggregate(rows):
    report = {}
    for key in ("counts", "preclose", "recommendations"):
        total = Counter()
        for row in rows:
            total.update(row[key])
        report[key] = total
    return report


def run(rua, evidence, labels):
    rua = rua.resolve()
    sys.path.insert(0, str(rua))
    import plan_replay
    from agent_harness import manipulation

    root = rua / "agent_harness/manipulation"
    require(Path(manipulation.__file__).resolve().parent == root, "wrong RUA package")
    records = sorted(
        [r for f in (PUBLIC / "by-bench").glob("*.json") for r in load(f)["results"]],
        key=lambda r: r["id"],
    )
    frozen = audit(records, evidence)
    index = {e["id"]: e for e in load(evidence)}
    plans = plan_replay.evaluate(records, evidence)
    rows = [decisions(r, index[r["id"]].get("trace")) for r in records]
    cv2.setNumThreads(1)
    vision = surfaces(records, index, load(labels))
    return {
        "mode": "Fixed development records. No new trajectories or model predictions. No rescoring.",
        "limitations": [
            "Order tests move a fixed choice with its option, not a model preference test.",
            "Similar sites are geometric diagnostics, not predicted interventions or outcomes.",
            "Inspection uses visible boxes, not object masks, ground-truth identities or grasp clearance.",
            "Manual probes use labelled centres and do not measure autonomous localisation.",
        ],
        "frozen": frozen,
        "version": {"opencv": cv2.__version__, "numpy": np.__version__},
        "files": {
            "manipulation": {p.name: digest(p) for p in sorted(root.glob("*.py"))},
            "audit": {
                p: digest(Path(__file__).with_name(p))
                for p in ("replay_harness.py", "freeze_evidence.py", "plan_replay.py")
            },
            "inspection": digest(labels),
        },
        "plans": plans,
        "surfaces": vision,
        "all": aggregate(rows),
        "failed": aggregate([r for r in rows if r["original"] == "failure"]),
        "rows": rows,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rua", type=Path, required=True)
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--labels", type=Path, default=REPORT / "inspection.json")
    parser.add_argument("--output", type=Path, default=REPORT / "summary.json")
    args = parser.parse_args()
    results = run(args.rua, args.evidence, args.labels)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(results, ensure_ascii=False, allow_nan=False, indent=2) + "\n",
        encoding="utf8",
    )
    for section in (
        results["all"]["counts"],
        results["failed"]["preclose"],
        results["surfaces"]["total"],
        results["surfaces"]["coverage"],
    ):
        print(dict(section))
