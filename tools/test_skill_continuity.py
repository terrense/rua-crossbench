"""Invariant checks without private evidence, a planner, model or simulator."""

import copy
import hashlib
import json
from collections import Counter

import pytest

from tools import audit_skill_continuity as audit


def reports():
    frozen = {"ok": True, "samples": 30, "unique_samples": 30, "turns_verified": 361}
    decisions = {"counts": {"decisions": 361}}
    old = {"frozen": frozen, "decisions": decisions, "cases": []}
    cases = []
    for i, n in enumerate((55, 210, 148)):
        item = {"id": i, "capture_sha256": str(i), "sampling_ticks": [10]}
        cases.append({**item, "counters": {"frames": n}})
        old["cases"].append({**item, "stages": {"frames": n}})
    base = {
        "frozen": frozen,
        "all": decisions,
        "failed": {},
        "rows": list(range(30)),
        "surfaces": {"cases": cases},
    }
    return copy.deepcopy(base), base, copy.deepcopy(old)


def test_same_frozen_cases():
    audit.verify(*reports())


@pytest.mark.parametrize(
    "changed",
    [
        "digest",
        "duration",
        "duplicate",
        "commands",
        "outcome",
        "skip",
        "interval",
        "raw",
    ],
)
def test_cannot_mix_archives(changed):
    replay, base, old = reports()
    sample = replay["surfaces"]["cases"][1]
    if changed == "digest":
        sample["capture_sha256"] = "different"
    elif changed == "duration":
        sample["counters"]["frames"] -= 1
    elif changed == "duplicate":
        sample["id"] = 0
    elif changed == "commands":
        replay["all"]["counts"]["decisions"] += 1
    elif changed == "outcome":
        replay["rows"][2] = 8
    elif changed == "skip":
        del old["cases"][0]
    elif changed == "interval":
        sample["sampling_ticks"] = [5]
    else:
        old["frozen"]["turns_verified"] = 352
    with pytest.raises(ValueError):
        audit.verify(replay, base, old)


def test_captures_must_match_in_tick_order_with_no_duplicates(tmp_path):
    a = tmp_path / "public-2.npz"
    b = tmp_path / "public-10.npz"
    a.write_bytes(b"A")
    b.write_bytes(b"B")
    source = {
        "sampling_ticks": [8],
        "stages": {"frames": 2},
        "capture_sha256": hashlib.sha256(b"AB").hexdigest(),
    }
    assert list(audit.verified_paths(tmp_path, source)) == [2, 10]
    a.write_bytes(b"C")
    with pytest.raises(ValueError, match="capture changed"):
        audit.verified_paths(tmp_path, source)
    (tmp_path / "public-02.npz").write_bytes(b"A")
    with pytest.raises(ValueError, match="duplicate"):
        audit.verified_paths(tmp_path, source)


def pose(tick, position, track, original=True):
    return {
        "tick": tick,
        "xyz_mm": [position, 0, 50],
        "measurement_pixel": [4, 7],
        "depth_contact": {"yaw": 0},
        "measured_xyz_mm": [position + 1, 2, 60],
        "original_pose": original,
        "track": {
            "track_id": track,
            "status": "continuous" if track is not None else "ambiguous",
        },
    }


@pytest.mark.parametrize(
    ("first", "second", "same"),
    [(2, 2, True), (1, 3, False), (None, None, None), (1, None, None)],
)
def test_missing_ids_never_establish_a_link(first, second, same):
    rows = [
        pose(0, 0, first),
        pose(10, 20, second),
        pose(10, 0, first, False),
        pose(30, 40, second),
    ]
    reference = [{"from_tick": 0, "to_tick": 10, "min_xy_distance_mm": 20}]
    pairs = audit.adjacent([0, 10, 20, 30], rows, reference)
    assert len(pairs) == 1 and pairs[0]["same_track"] is same
    rows[1]["xyz_mm"][0] = 3
    with pytest.raises(ValueError, match="adjacent"):
        audit.adjacent([0, 10, 20, 30], rows, reference)


def test_legacy_pose_requires_matching_tcp_and_surface():
    row = pose(0, 0, 2)
    key = audit.pose_key(0, row)
    row["measurement_pixel"][0] += 1
    assert key != audit.pose_key(0, row)
    row = pose(0, 0, 2)
    row["depth_contact"]["yaw"] = 10
    assert key != audit.pose_key(0, row)


def test_rejection_reasons_can_overlap_but_missing_rows_fail():
    counts = Counter(
        registered=3,
        clear=1,
        reject_occluded=2,
        reject_gaps=1,
        button_seen=2,
        button_ready=1,
        button_read_only=1,
    )
    sample = audit.totals()
    with pytest.raises(ValueError, match="accounting"):
        audit.note_shapes(sample["shapes"], counts, [])
    sample = audit.totals()
    audit.note_shapes(
        sample["shapes"],
        counts,
        [{"shape": "button", "reasons": ["reach", "local", "local"]}],
    )
    total = audit.totals()
    audit.combine(total, sample)
    assert total["shapes"]["raised"]["rejected"] == 2
    assert total["shapes"]["raised"]["reasons"] == {"occluded": 2, "gaps": 1}
    assert total["shapes"]["button"]["reasons"] == {"reach": 1, "local": 1}


def test_text_hash_normalizes_windows_checkout(tmp_path):
    f = tmp_path / "measurement.py"
    f.write_bytes(b"foo\r\nbar\r\n")
    digest = audit.text_digest(f)
    f.write_bytes(b"foo\nbar\n")
    assert audit.text_digest(f) == digest


def test_published_replay_preserves_candidates_and_separates_probes():
    data = json.loads(audit.OUTPUT.read_bytes())
    original = json.loads(audit.PRIOR.read_bytes())
    assert data["frozen"] == original["frozen"]
    assert data["verification"]["dispatches"] == 361
    assert data["verification"]["samples"] == 30
    assert data["verification"]["frames"] == 413
    assert data["verification"]["capture_hashes_match"]
    by_id = {c["id"]: c for c in original["cases"]}
    for case in data["cases"]:
        assert case["capture_sha256"] == by_id[case["id"]]["capture_sha256"]
    rows = [p for case in data["cases"] for p in case["poses"]]
    pairs = [p for case in data["cases"] for p in case["adjacent_positive_samples"]]
    assert len(rows) == 21 and all(p["original_pose"] for p in rows)
    assert len(pairs) == 4
    assert sum(p["same_track"] for p in pairs) == 1
    for p in pairs:
        assert p["same_label_probe"]["block_new_contact"] == (not p["same_track"])
    conflicts = [p for p in rows if p["visual_carried"] and p["opening_mm"] >= 70]
    assert len(conflicts) == 7
    assert all(p["load"]["status"] == "conflict" for p in conflicts)
    assert sum(p["load"]["depth"] == "clear" for p in conflicts) == 6
    totals = data["totals"]
    assert sum(totals["loads"].values()) == 413
    assert totals["loads"]["supported"] == totals["loads"]["empty"] == 0
    for shape in totals["shapes"].values():
        assert shape["seen"] == shape["ready"] + shape["rejected"]
        assert shape["bound"] <= shape["ready"]
    assert sum(s["bound"] for s in totals["shapes"].values()) == len(rows)
    assert all(
        audit.text_digest(audit.TOOLS / n) == digest
        for n, digest in data["files"]["audit"].items()
    )
