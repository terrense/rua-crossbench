"""Audit measurement, part geometry and tool binding on frozen public captures.

No simulator, model, policy session, task score or new action. The positive
association below is injected solely for an isolated interface check after the
unmodified geometry pass. It is not a prediction of referent accuracy.
"""

import argparse
import hashlib
import itertools
import json
import sys
from collections import Counter
from pathlib import Path

import audit_contact_stages
import audit_support_surfaces
import numpy as np
from replay_harness import PUBLIC, digest, load, require, run

OUT = PUBLIC.parent / "registered-parts"


def alignment(refs, poses):
    """Audit the visible reference pixel, never the lower TCP pose."""
    y0, y1 = refs["y_bounds"]
    labels = {r["tick"]: r["bands"] for r in refs["ridges"]}
    rows = []
    for p in poses:
        for c in p["candidates"]:
            x, y = c["measurement_pixel"]
            if p["tick"] not in labels:
                continue
            fraction = (y - y0) / (y1 - y0)
            error, width = min(
                (abs(x - a - (b - a) * fraction), half_width)
                for a, b, half_width in labels[p["tick"]]
            )
            rows.append(
                {
                    "tick": p["tick"],
                    "pixel": [x, y],
                    "horizontal_error_px": round(error, 3),
                    "inside": y0 <= y <= y1 and error <= width,
                    "inside_inset": y0 + 1 <= y <= y1 - 1 and error <= width - 1,
                }
            )
    return {
        "selected_positive_frames": len(labels),
        "checked": len(rows),
        "inside": sum(r["inside"] for r in rows),
        "inside_inset": sum(r["inside_inset"] for r in rows),
        "rows": rows,
    }


def read(path):
    from agent_harness.manipulation import rig

    with np.load(path, allow_pickle=False) as src:
        rig.configure_public(**json.loads(str(src["calibration"])))
        return {k: src[k] for k in ("pos", "quat", "depth_m", "images", "opening")}


def probes(paths, refs):
    from agent_harness.manipulation import depth, scene_geometry, support_surfaces

    out = []
    for frame in refs:
        s = read(paths[frame["tick"]])
        planes = support_surfaces.find(depth._points(s["depth_m"]), 1000 * s["pos"])
        for part, (x0, y0, x1, y1) in frame["boxes"].items():
            uv = [
                round(((lo + hi) // 2 + 0.5) * 999 / 256)
                for lo, hi in ((x0, x1), (y0, y1))
            ]
            m = scene_geometry.measure(s, *uv)
            h = (
                support_surfaces.relative(planes, m["xyz_mm"])
                if m.get("xyz_mm")
                else None
            )
            out.append(
                {
                    "tick": frame["tick"],
                    "label": part,
                    "probe_uv": uv,
                    "measured": m.get("xyz_mm"),
                    "in_workspace": m.get("in_workspace"),
                    "support": h,
                }
            )
    return out


def binding_check(path, pose, record):
    from agent_harness.manipulation import (
        geometry3d,
        grounding,
        metric_policy,
        part_skill,
        reason,
        rgb,
    )
    from agent_harness.manipulation.tracking import MovingContactTrack

    s = read(path)
    d = rgb.observe(s)[0]
    d.update(
        control_tick=pose["tick"],
        instruction=record["instruction"],
        depth_available=True,
        xyz_mm=np.rint(1000 * s["pos"]).astype(int).tolist(),
        opening_mm=round(1000 * float(s["opening"])),
        remaining=record["budget"]["horizon"] - pose["tick"],
        language=record["queries"],
    )
    part_skill.scan(s, d)
    geometry3d.augment(s, d["regions"])
    checks = Counter()
    for candidate in pose["candidates"]:
        matches = [r for r in d["regions"] if r.get("raised_geometry") == candidate]
        if len(matches) != 1:
            checks["unbound_geometry"] += 1
            continue
        checks["bound_regions"] += 1
        r = matches[0]
        # A geometric consistency test only. Move a mathematical TCP, not the
        # real observation or robot. This cannot test physical reach or occlusion.
        fixed = dict(s, pos=np.asarray(candidate["xyz_mm"]) / 1000, opening=0.08)
        check = part_skill.wrist_check(
            fixed, candidate, candidate["depth_contact"]["yaw"], closing=True
        )
        checks["ideal_wrist_" + check["reason"]] += 1
        key = "part_" + str(r["id"])
        d["matches"] = {}
        request = reason.public([], {"seq": 0, "data": d}, True)
        require(
            key not in grounding.actions(request),
            "contact exposed without semantic association",
        )
        checks["unresolved_blocked"] += 1
        # No model is called and no archived role is assigned to a newly observed region.
        # A fixture explicitly supplies an assumed match only to test downstream invariants.
        d["matches"] = {"subject": {"status": "candidate", "best_id": r["id"]}}
        if why := part_skill.refusal(d, r):
            checks["conditional_" + why] += 1
            continue
        anchors = metric_policy._anchors(request)[0]
        name = "pinch_" + str(r["id"])
        if name not in anchors:
            checks["conditional_policy_veto"] += 1
            continue
        require("pick_" + str(r["id"]) not in anchors, "part exposes unverified lift")
        raw = json.dumps({"tool": name, "dx": 0, "dy": 0, "dz": 0, "dyaw": 0})
        _, action = metric_policy.compile_tool(request, anchors, raw)
        part = part_skill.binding(d, action)
        require(part == candidate and action["args"]["lift"] == 0, "pinch pose changed")
        track = MovingContactTrack.start(s, action["args"], part=part)
        require(
            track is not None and track.measured_relief,
            "controller cannot bind measured part",
        )
        require(
            not track.confirmed(0, np.asarray(part["xyz_mm"]) / 1000),
            "single-frame closure",
        )
        checks["conditional_track_initialized"] += 1
        track.observe(10, s)
        require(track.lost, "a skipped control interval was treated as continuous")
        checks["stale_track_blocked"] += 1
        d["matches"]["destination"] = {"best_id": r["id"], "status": "candidate"}
        require(
            key not in grounding.actions(request),
            "destination allowed as a raised contact",
        )
        checks["destination_blocked"] += 1
    return checks


def spacing(paths, poses):
    """Report the observed jumps without inferring identity between different frames."""
    candidates = {r["tick"]: r["candidates"] for r in poses}
    observed = sorted(paths)
    pairs = []
    for t0, t1 in itertools.pairwise(observed):
        if not (candidates.get(t0) and candidates.get(t1)):
            continue
        distances = [
            np.linalg.norm(np.subtract(left["xyz_mm"][:2], right["xyz_mm"][:2]))
            for left in candidates[t0]
            for right in candidates[t1]
        ]
        pairs.append(
            {
                "from_tick": t0,
                "to_tick": t1,
                "min_xy_distance_mm": round(float(min(distances)), 2),
            }
        )
    return pairs


def checked_captures(paths, case, record, probes_for_case):
    checksum = hashlib.sha256()
    for path in paths:
        checksum.update(path.read_bytes())
    require(checksum.hexdigest() == case["capture_sha256"], "capture hash changed")
    by_tick = {int(f.stem.split("-")[-1]): f for f in paths}
    support = audit_support_surfaces.audit(paths)
    stages = audit_contact_stages.audit(paths)
    require(
        len(paths) == len(by_tick) == support["frames"] == stages["frames"],
        "capture count mismatch",
    )
    interfaces = Counter()
    for pose in stages["poses"]:
        interfaces.update(binding_check(by_tick[pose["tick"]], pose, record))
    return {
        "id": case["id"],
        "capture_sha256": case["capture_sha256"],
        "sampling_ticks": case["sampling_ticks"],
        "support": support,
        "stages": stages,
        "contracts": dict(interfaces),
        "adjacent_positive_samples": spacing(by_tick, stages["poses"]),
        "manual_probes": probes(by_tick, probes_for_case),
    }


def audit(rua, evidence):
    labels = OUT.parent / "harness-replay/inspection.json"
    prior = load(labels.parent / "summary.json")
    replay = run(rua, evidence, labels)
    for section in ("frozen", "plans", "failed", "all", "rows"):
        require(prior[section] == replay[section], f"archived {section} checks changed")
    records = {
        r["id"]: r
        for f in (PUBLIC / "by-bench").glob("*.json")
        for r in load(f)["results"]
    }
    original = {r["id"]: r["capture_sha256"] for r in prior["surfaces"]["cases"]}
    frames = {r["id"]: r["frames"] for r in load(labels)["cases"]}
    private = {r["id"]: r for r in load(evidence)}
    cases = []
    for case in replay["surfaces"]["cases"]:
        idx = case["id"]
        require(case["capture_sha256"] == original[idx], "wrong source frames")
        paths = sorted(
            Path(private[idx]["trace"]).parent.glob("public-*.npz"),
            key=lambda p: int(p.stem.split("-")[-1]),
        )
        cases.append(checked_captures(paths, case, records[idx], frames.get(idx, [])))
    require({c["id"] for c in cases} == set(original), "missing trajectories")
    # Manual bands are read only after all geometric candidates and controls have been recorded.
    bands = load(OUT / "visible-bands.json")
    for c in cases:
        if c["id"] == bands["case_id"]:
            c["alignment"] = alignment(bands, c["stages"]["poses"])
    stages = {}
    for k in ("caps", "reliefs", "raised"):
        total = Counter()
        for c in cases:
            total.update(c["stages"][k])
        stages[k] = dict(total)
    checks = Counter()
    for c in cases:
        checks.update(c["contracts"])
    replay["files"]["audit"].update(
        {
            p: digest(Path(__file__).with_name(p))
            for p in (
                "audit_registered_parts.py",
                "audit_contact_stages.py",
                "audit_support_surfaces.py",
            )
        }
    )
    return {
        "mode": "Stored observations only. No new execution or score.",
        "limits": [
            "Only three archived sequences contain registered depth. Views of one part recur.",
            "A fixture injects a subject match for interface testing only. Real semantics are unverified.",
            "Public images are ten control ticks apart. No per-tick continuity or successful closure inferred.",
            "Manual bands were drawn on selected positive images. They cannot estimate recall.",
        ],
        "frozen": replay["frozen"],
        "files": replay["files"],
        "version": replay["version"],
        "original_report_sha256": digest(labels.parent / "summary.json"),
        "bands_sha256": digest(OUT / "visible-bands.json"),
        "checks": checks,
        "stages": stages,
        "cases": cases,
        "decisions": replay["all"],
        "role_review": replay["plans"]["checks"],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rua", type=Path, required=True)
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=OUT / "summary.json")
    args = parser.parse_args()
    sys.path.insert(0, str(args.rua.resolve()))
    report = audit(args.rua, args.evidence)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2) + "\n",
        encoding="utf8",
    )
    print(report["stages"], report["checks"])
