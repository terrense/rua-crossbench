"""Check public metric frames on one archived trajectory.

All heights are millimetres in the adapter's original work frame. No
calibration offset is estimated from task labels or simulator state.
"""

import json
from contextvars import copy_context
from pathlib import Path

import numpy as np
from scipy.spatial.transform import Rotation


def _finger_returns(s, points):
    """Nearest visible point around each projected inner pad centre.

    The fingers close along tool Y. The predicted inner pad centres lie at
    plus and minus half the measured opening from the measured TCP. Depth
    can see the pad exterior, surrounding objects or background instead.
    """
    from agent_harness.manipulation.vision import project

    axis = Rotation.from_quat(s["quat"]).as_matrix()[:, 1]
    for sign in (-1, 1):
        center = s["pos"] + sign * 0.5 * float(s["opening"]) * axis
        u, v = project(center, 999)
        x, y = (round(t * 256 / 999 - 0.5) for t in (u, v))
        if not (5 <= x <= 250 and 5 <= y <= 250):
            continue
        patch = points[y - 5 : y + 6, x - 5 : x + 6]
        valid = patch[np.isfinite(patch).all(axis=2) & (patch[..., 2] != -1000)]
        if not len(valid):
            continue
        errors = valid - 1000 * center
        distances = np.linalg.norm(errors, axis=1)
        index = int(distances.argmin())
        yield float(distances[index]), float(errors[index, 2])


def _quantile(values, q):
    return round(float(np.quantile(values, q)), 3) if len(values) else None


def _levels(samples):
    """Group adjacent quantized estimates for reporting, never for motion."""
    groups = []
    for z0, tick, heights in sorted(samples, key=lambda item: item[0]):
        if not groups or z0 - groups[-1][0][0] > 3:
            groups.append([])
        groups[-1].append((z0, tick, heights))
    rows = []
    for group in groups:
        z = np.concatenate([item[2] for item in group])
        height = _quantile(z, 0.5)
        rows.append(
            {
                "z0_mm": height,
                "frames": len({r[1] for r in group}),
                "samples": len(z),
                "p95_abs_residual_mm": _quantile(abs(z - height), 0.95),
            }
        )
    return rows


def _audit(paths):
    from agent_harness.manipulation import depth, rig, support_surfaces

    previous = -1
    samples, fingers, calibrations = [], [], set()
    seen = multiple = frames = 0
    for path in map(Path, paths):
        tick = int(path.stem.rsplit("-", 1)[-1])
        if tick <= previous:
            raise ValueError("expected a strictly increasing capture sequence")
        previous = tick
        with np.load(path, allow_pickle=False) as source:
            calibration = json.loads(str(source["calibration"]))
            rig.configure_public(**calibration)
            points = depth._points(source["depth_m"])
            telemetry = {k: source[k] for k in ("pos", "quat", "opening")}
        calibrations.add((rig.OFFSET, rig.CAM, rig.ROT, rig.SPAN))
        planes = support_surfaces.find(points, 1000 * telemetry["pos"])
        frames += 1
        seen += bool(planes)
        multiple += int(bool(planes) and planes[-1].z0_mm - planes[0].z0_mm > 6)
        for plane in planes:
            samples.append((plane.z0_mm, tick, points[..., 2][plane.mask]))
        fingers.extend(_finger_returns(telemetry, points))
    if not frames:
        raise ValueError("no public depth captures")
    distance = [d for d, _ in fingers]
    return {
        "frames": frames,
        "fixed_front_calibration": len(calibrations) == 1,
        "support_frames": seen,
        "multi_level_frames": multiple,
        "levels": _levels(samples),
        "finger_nearest": {
            "samples": len(fingers),
            "unavailable": frames * 2 - len(fingers),
            "median_mm": _quantile(distance, 0.5),
            "p95_mm": _quantile(distance, 0.95),
            "z_median_mm": _quantile([z for _, z in fingers], 0.5),
        },
        "notes": [
            (
                "Visible connected surfaces measured in the recorded work frame. "
                "Cross-frame grouping within 3 mm does not assign object identity."
            ),
            (
                "Finger distances use the nearest depth return inside an 11 by 11 pixel patch. "
                "They are consistency diagnostics, not ground truth or calibration corrections."
            ),
        ],
    }


def audit(paths):
    """Read one strictly ordered sequence. Keep the caller's rig unchanged."""
    return copy_context().run(_audit, paths)
