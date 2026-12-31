"""Check the published snapshot without requiring the private frame archive."""

import hashlib
import json
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parents[1] / "docs/qwen3/registered-parts"


def load(name):
    return json.loads((HERE / name).read_bytes())


def test_same_cohort_and_capture_bytes():
    data = load("summary.json")
    old = load("../harness-replay/summary.json")
    assert data["frozen"] == old["frozen"]
    assert data["decisions"] == old["all"]
    assert data["role_review"] == old["plans"]["checks"]
    for file, key in (
        ("../harness-replay/summary.json", "original_report_sha256"),
        ("visible-bands.json", "bands_sha256"),
    ):
        assert hashlib.sha256((HERE / file).read_bytes()).hexdigest() == data[key]
    prior = {c["id"]: c for c in old["surfaces"]["cases"]}
    assert len(data["cases"]) == len(prior)
    assert {c["id"] for c in data["cases"]} == prior.keys()
    for case in data["cases"]:
        previous = prior[case["id"]]
        assert case["capture_sha256"] == previous["capture_sha256"]
        assert case["support"]["frames"] == previous["counters"]["frames"]
        assert case["sampling_ticks"] == previous["sampling_ticks"]


def test_cumulative_stages_and_conditional_counts():
    data = load("summary.json")
    for name, keys in {
        "raised": (
            "component",
            "rise",
            "footprint",
            "solid_core",
            "reach",
            "registered",
            "outer_clear",
            "clear",
        ),
        "caps": ("components", "shape", "height", "support", "visible", "generated"),
        "reliefs": ("components", "shape", "height", "support", "visible", "generated"),
    }.items():
        totals = Counter()
        for case in data["cases"]:
            stage = Counter(case["stages"][name])
            ordered = [stage[k] for k in keys]
            assert ordered == sorted(ordered, reverse=True) and ordered[-1] >= 0
            totals.update(stage)
        assert dict(totals) == data["stages"][name]
    checks = Counter()
    for case in data["cases"]:
        checks.update(case["contracts"])
        poses = case["stages"]["poses"]
        assert (
            len({p["tick"] for p in poses})
            == case["stages"]["raised"]["frames_with_pose"]
        )
        assert (
            sum(len(p["candidates"]) for p in poses)
            == case["stages"]["raised"]["clear"]
        )
    assert dict(checks) == data["checks"]
    assert checks["bound_regions"] == checks["unresolved_blocked"]
    assert (
        checks["conditional_track_initialized"]
        == checks["stale_track_blocked"]
        == checks["destination_blocked"]
    )
    assert (
        sum(v for k, v in checks.items() if k.startswith("conditional_"))
        == checks["bound_regions"]
    )


def test_signed_heights_and_closing_pose():
    for case in load("summary.json")["cases"]:
        for f in case["manual_probes"]:
            if f["support"]:
                assert (
                    f["measured"][2] - f["support"]["z0_mm"]
                    == f["support"]["height_mm"]
                )
        for p in case["stages"]["poses"]:
            for c in p["candidates"]:
                assert c["support_z_mm"] + 21 <= c["xyz_mm"][2] < c["depth_top_mm"]
                assert c["depth_contact"]["height"] == c["xyz_mm"][2]
                assert not c["finger_obstacle"]


def test_independent_pixel_alignment_uses_visible_reference():
    labels = load("visible-bands.json")
    (case,) = [c for c in load("summary.json")["cases"] if c["id"] == labels["case_id"]]
    y0, y1 = labels["y_bounds"]
    coverage = {f["tick"]: f["bands"] for f in labels["ridges"]}
    counts = Counter()
    for p in case["stages"]["poses"]:
        for c in p["candidates"]:
            x, y = c["measurement_pixel"]
            bands = coverage[p["tick"]]
            for inset in (0, 1):
                counts[inset] += int(
                    y0 + inset <= y <= y1 - inset
                    and any(
                        abs(x - (a * (y1 - y) + b * (y - y0)) / (y1 - y0)) <= w - inset
                        for a, b, w in bands
                    )
                )
    assert counts[0] == case["alignment"]["inside"]
    assert counts[1] == case["alignment"]["inside_inset"]
