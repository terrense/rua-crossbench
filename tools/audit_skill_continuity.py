"""Compare registered parts and sampled continuity on the frozen development set.

This script never calls a model, runs a policy session, creates an environment
or writes to the input reports. Its only output is a separate derived summary.
"""

import argparse
import hashlib
import itertools
import json
import math
import sys
from collections import Counter
from pathlib import Path

import numpy as np

TOOLS = Path(__file__).resolve().parent
DOCS = TOOLS.parent / "docs/qwen3"
BASE = DOCS / "harness-replay"
PRIOR = DOCS / "registered-parts/summary.json"
OUTPUT = DOCS / "skill-continuity/summary.json"
SHAPES = ("raised", "thin_plate", "button", "cylinder", "side_loop")


def require(test, message):
    if not test:
        raise ValueError(message)


def text_digest(path):
    """Digest textual files consistently across LF and CRLF checkouts."""
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def verify(replay, base, prior):
    for key in ("frozen", "all", "rows", "failed"):
        require(replay[key] == base[key], f"archived {key} changed")
    frozen = replay["frozen"]
    require(
        frozen == prior["frozen"] and prior["decisions"] == replay["all"],
        "prior history differs",
    )
    require(
        frozen["ok"]
        and frozen["samples"] == frozen["unique_samples"] == len(replay["rows"]) == 30,
        "different sample set",
    )
    require(
        frozen["turns_verified"] == replay["all"]["counts"]["decisions"] == 361,
        "different dispatch count",
    )
    cases = replay["surfaces"]["cases"]
    original = {c["id"]: c for c in base["surfaces"]["cases"]}
    registered = {c["id"]: c for c in prior["cases"]}
    require(
        len(cases) == len(original) == len(registered) == 3
        and len(prior["cases"]) == len(base["surfaces"]["cases"]) == 3
        and {c["id"] for c in cases} == set(original) == set(registered),
        "capture case mismatch",
    )
    for c in cases:
        a, b = original[c["id"]], registered[c["id"]]
        require(
            c["capture_sha256"] == a["capture_sha256"] == b["capture_sha256"],
            "capture hash mismatch",
        )
        require(
            c["sampling_ticks"] == a["sampling_ticks"] == b["sampling_ticks"],
            "sampling interval changed",
        )
        require(
            c["counters"]["frames"] == a["counters"]["frames"] == b["stages"]["frames"],
            "capture count mismatch",
        )
    require(sum(c["counters"]["frames"] for c in cases) == 413, "incomplete captures")


def verified_paths(directory, source):
    ordered = sorted(
        directory.glob("public-*.npz"), key=lambda p: int(p.stem.split("-")[-1])
    )
    ticks = [int(p.stem.split("-")[-1]) for p in ordered]
    require(
        len(set(ticks)) == len(ordered) == source["stages"]["frames"],
        "missing or duplicate tick",
    )
    require(
        sorted({b - a for a, b in itertools.pairwise(ticks)})
        == source["sampling_ticks"],
        "tick mismatch",
    )
    checksum = hashlib.sha256()
    for path in ordered:
        checksum.update(path.read_bytes())
    require(
        checksum.hexdigest() == source["capture_sha256"],
        "capture changed before observation",
    )
    return dict(zip(ticks, ordered, strict=True))


def totals():
    def tracks():
        return Counter(
            observations=0,
            new=0,
            continuous=0,
            reidentified=0,
            ambiguous=0,
            unmeasured=0,
            velocity_valid=0,
        )

    return {
        "frames": 0,
        "tracks": tracks(),
        "candidate_tracks": tracks(),
        "loads": Counter(unknown=0, conflict=0, supported=0, empty=0),
        "load_reasons": Counter(),
        "aperture": Counter(),
        "visual": Counter(),
        "comparison": Counter(),
        "shapes": {
            k: {
                "seen": 0,
                "ready": 0,
                "rejected": 0,
                "bound": 0,
                "reasons": Counter(),
                "rejected_top_mm": Counter(),
                "rejected_support_mm": Counter(),
                "rejected_material_offset_mm": Counter(),
            }
            for k in SHAPES
        },
    }


def combine(output, values):
    for key, value in values.items():
        if isinstance(value, dict):
            combine(output[key], value)
        else:
            output[key] += value


def note_track(counter, record):
    counter["observations"] += 1
    counter[record["status"]] += 1
    counter["velocity_valid"] += int("velocity_um_per_tick" in record)


def note_shapes(dest, counts, rejected):
    """Account for each generator separately, before deduplication in scan."""
    ridge = dest["raised"]
    ridge["seen"] += counts["registered"]
    ridge["ready"] += counts["clear"]
    ridge["rejected"] += counts["registered"] - counts["clear"]
    for k, v in counts.items():
        if k.startswith("reject_"):
            ridge["reasons"][k.removeprefix("reject_")] += v
    require(counts["registered"] >= counts["clear"], "invalid registered part counts")
    by_shape = Counter()
    for r in rejected:
        kind = r.get("shape")
        if kind is None:
            continue
        by_shape[kind] += 1
        dest[kind]["reasons"].update(sorted(set(r["reasons"])))
        for field, label in (
            ("depth_top_mm", "rejected_top_mm"),
            ("support_z_mm", "rejected_support_mm"),
            ("material_offset_mm", "rejected_material_offset_mm"),
        ):
            if field in r:
                dest[kind][label][str(r[field])] += 1
    for kind in SHAPES[1:]:
        seen, ready, refused = (
            counts[kind + suffix] for suffix in ("_seen", "_ready", "_read_only")
        )
        require(
            seen == ready + refused and refused == by_shape[kind],
            "shape rejection accounting mismatch",
        )
        dest[kind]["seen"] += seen
        dest[kind]["ready"] += ready
        dest[kind]["rejected"] += refused


def pose_key(tick, part):
    """Bind a legacy sample to its original visible point AND commanded TCP."""
    return (
        tick,
        tuple(part["measurement_pixel"]),
        tuple(part["xyz_mm"]),
        tuple(sorted(part.get("depth_contact", {}).items())),
    )


def adjacent(ticks, rows, reference):
    """Nearest pose pair at adjacent archived samples, never a motion estimate."""
    by_tick = {}
    for row in rows:
        if row["original_pose"]:
            by_tick.setdefault(row["tick"], []).append(row)
    out = []
    for start, end in itertools.pairwise(ticks):
        if start not in by_tick or end not in by_tick:
            continue

        def distance(pair):
            return math.dist(pair[0]["xyz_mm"][:2], pair[1]["xyz_mm"][:2])

        first, second = min(
            itertools.product(by_tick[start], by_tick[end]), key=distance
        )
        a, b = first["track"]["track_id"], second["track"]["track_id"]
        out.append(
            {
                "from_tick": start,
                "to_tick": end,
                "min_xy_distance_mm": round(distance((first, second)), 2),
                "from_track": a,
                "to_track": b,
                "same_track": None if a is None or b is None else a == b,
                "to_status": second["track"]["status"],
                "measured_xy_distance_mm": round(
                    math.dist(
                        first["measured_xyz_mm"][:2], second["measured_xyz_mm"][:2]
                    ),
                    2,
                ),
            }
        )
    expected = [
        {k: row[k] for k in ("from_tick", "to_tick", "min_xy_distance_mm")}
        for row in out
    ]
    require(expected == reference, "adjacent original pairs changed")
    return out


def check_continuity(pairs, poses):
    """Isolate the guard with the same assumed label at both ends of a pair.

    Do not synthesize a full trajectory, call a model, infer identity, or
    award a physical contact. Other regions are deliberately withheld.
    """
    from agent_harness.manipulation.target_guard import TargetGuard

    for pair in pairs:
        guard = TargetGuard()
        for key in ("from", "to"):
            tick, uid = pair[key + "_tick"], pair[key + "_track"]
            candidates = [
                p
                for p in poses
                if p["tick"] == tick
                and p["original_pose"]
                and p["track"]["track_id"] == uid
            ]
            if len(candidates) != 1 or uid is None:
                pair["same_label_probe"] = None
                break
            p = candidates[0]
            result = guard.update(
                {
                    "control_tick": tick,
                    "opening_mm": p["opening_mm"],
                    "carried": p["visual_carried"],
                    "language": {"subject": "same assumed role"},
                    "matches": {"subject": {"status": "candidate", "best_id": 1}},
                    "regions": [
                        {
                            "id": 1,
                            "track": p["track"],
                            "measurement": {"xyz_mm": p["measured_xyz_mm"]},
                        }
                    ],
                }
            )
        else:
            pair["same_label_probe"] = result


def inspect_case(paths, prior):
    from agent_harness.manipulation import contact_shapes, part_skill, rgb
    from agent_harness.manipulation.load_evidence import LoadObserver
    from agent_harness.manipulation.object_tracks import ObjectTracks
    from audit_registered_parts import read

    tracker, observer = ObjectTracks(), LoadObserver()
    stats = totals()
    poses = []
    for tick, path in paths.items():
        sensors = read(path)
        data = rgb.observe(sensors)[0]
        data.update(
            control_tick=tick,
            depth_available=True,
            xyz_mm=np.rint(1000 * sensors["pos"]).astype(int).tolist(),
            opening_mm=round(1000 * float(sensors["opening"])),
        )
        counts = Counter()
        planes = part_skill.scan(sensors, data, counts=counts)
        tracker.update(data)
        observer.advance(sensors, tick)
        load = observer.describe(data)
        stats["frames"] += 1
        stats["loads"][load["status"]] += 1
        stats["load_reasons"][load["reason"]] += 1
        stats["aperture"][load["depth"]] += 1
        stats["visual"]["carried" if data["carried"] else "no_cue"] += 1
        rejected = data.get("part_rejections", [])
        # The planner sees a bounded summary of rejections. Recover omitted
        # reasons from the same geometry pass only if this frame hit the cap.
        refused = sum(counts[k + "_read_only"] for k in SHAPES[1:])
        if sum("shape" in r for r in rejected) < refused:
            rejected = []
            contact_shapes.discover(sensors, planes=planes, rejected=rejected)
        note_shapes(stats["shapes"], counts, rejected)
        for r in data.get("observed_parts", []):
            note_track(stats["tracks"], r["track"])
        for r in data["regions"]:
            p = r.get("raised_geometry")
            if not p:
                continue
            kind = p.get("shape", "raised")
            stats["shapes"][kind]["bound"] += 1
            note_track(stats["tracks"], r["track"])
            note_track(stats["candidate_tracks"], r["track"])
            poses.append(
                {
                    "tick": tick,
                    "shape": kind,
                    "xyz_mm": p["xyz_mm"],
                    "measurement_pixel": p["measurement_pixel"],
                    "measured_xyz_mm": r["measurement"]["xyz_mm"],
                    "track": r["track"],
                    "depth_contact": p.get("depth_contact", {}),
                    "press_pose": p.get("press_pose"),
                    "visual_carried": bool(data["carried"]),
                    "opening_mm": data["opening_mm"],
                    "load": load,
                }
            )

    # Compare to prior geometric fingerprints only after observing all captures.
    old = [
        pose_key(p["tick"], c)
        for p in prior["stages"]["poses"]
        for c in p["candidates"]
    ]
    require(len(set(old)) == len(old), "duplicate old pose")
    missing = set(old)
    for row in poses:
        key = pose_key(row["tick"], row)
        row["original_pose"] = key in missing
        missing.discard(key)
    require(not missing, "old geometric pose missing")
    pairs = adjacent(paths, poses, prior["adjacent_positive_samples"])
    check_continuity(pairs, poses)
    stats["comparison"].update(
        original=len(old),
        matched=len(old) - len(missing),
        added=len(poses) - len(old),
        adjacent=len(pairs),
        same_track=sum(p["same_track"] is True for p in pairs),
        different_track=sum(p["same_track"] is False for p in pairs),
        unresolved=sum(p["same_track"] is None for p in pairs),
    )
    return {
        "id": prior["id"],
        "capture_sha256": prior["capture_sha256"],
        "sampling_ticks": prior["sampling_ticks"],
        "totals": stats,
        "poses": poses,
        "adjacent_positive_samples": pairs,
    }


def audit(rua, evidence):
    sys.path.insert(0, str(TOOLS))
    from replay_harness import load, run

    base, prior = load(BASE / "summary.json"), load(PRIOR)
    replay = run(rua, evidence, BASE / "inspection.json")
    verify(replay, base, prior)
    private = {r["id"]: r for r in load(evidence)}
    cases, overall = [], totals()
    for case in prior["cases"]:
        paths = verified_paths(Path(private[case["id"]]["trace"]).parent, case)
        result = inspect_case(paths, case)
        cases.append(result)
        combine(overall, result["totals"])
    require(
        overall["frames"] == 413
        and overall["comparison"]["original"] == 21
        and overall["comparison"]["adjacent"] == 4,
        "unexpected baseline coverage",
    )
    code = rua.resolve() / "agent_harness/manipulation"
    return {
        "mode": "Frozen public samples. No policy calls, inference, actions or rescoring.",
        "limits": [
            "Only three recorded sequences have depth. Repeated parts count as observations, not distinct objects.",
            "Geometry and track IDs do not establish semantic identity, safe physical execution or task success.",
            "Aperture depth is a camera cue. Original gap provenance is absent. No intervening ticks are reconstructed.",
            "Adjacent distances compare old pose coordinates and fresh measurements separately. A jump is not an object velocity.",
            "Each same_label_probe is an isolated two-frame guard test with an assumed subject, not a model decision.",
            "Raised counts start at registration. Other shapes start at shape proposals. Rejection reasons may overlap.",
        ],
        "frozen": replay["frozen"],
        "version": replay["version"],
        "verification": {
            "samples": len(replay["rows"]),
            "dispatches": replay["all"]["counts"]["decisions"],
            "sequences": len(cases),
            "frames": overall["frames"],
            "capture_hashes_match": True,
            "derived_plans_unchanged": replay["plans"] == base["plans"],
        },
        "files": {
            "text_hash": "sha256-lf",
            "manipulation": {p.name: text_digest(p) for p in sorted(code.glob("*.py"))},
            "audit": {
                name: text_digest(TOOLS / name)
                for name in (
                    *replay["files"]["audit"],
                    "audit_registered_parts.py",
                    Path(__file__).name,
                )
            },
            "prior": {
                str(p.relative_to(DOCS).as_posix()): text_digest(p)
                for p in (BASE / "summary.json", PRIOR)
            },
        },
        "totals": overall,
        "cases": cases,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rua", type=Path, required=True)
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--check-only", action="store_true")
    args = parser.parse_args()
    report = audit(args.rua, args.evidence)
    payload = json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2)
    if not args.check_only:
        OUTPUT.parent.mkdir(parents=True, exist_ok=True)
        OUTPUT.write_text(payload + "\n", encoding="utf8")
    print(json.dumps(report["verification"]), json.dumps(report["totals"]))
