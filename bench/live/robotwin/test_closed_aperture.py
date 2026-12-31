"""Independent projected-jaw evidence for an optically merged pinch."""

from types import SimpleNamespace

import numpy as np
import pytest

from .aperture import Aperture, _near_closed, distances
from .interface import View


def scene(ext=(0, 0), invert=False):
    # Two separately translating tapered fingers. In the wrist view the
    # tips stay distinct and the inner flanks overlap below them.
    k = np.array([[4000, 0, 160], [0, 4000, 80], [0, 0, 1]], dtype=float)
    y, x = np.indices((136, 320))
    mask = np.zeros_like(x, dtype=bool)
    sweeps = []
    pads = []
    for displacement, sign in zip(ext, (-1, 1), strict=True):
        if displacement is not None:
            u = sign * (x - 160) - displacement * 4000
            v = y - 80
            mask |= (v >= 0) & (u >= -0.4 * v) & (u <= 7 + 0.6 * v)
        vertices = np.array([[0, 0, 1], [7, 0, 1], [79, 120, 1], [-48, 120, 1]], float)
        vertices[:, 0] *= sign
        vertices[:, :2] /= 4000
        axis = np.array([sign, 0.0, 0.0])
        steps = np.linspace(0, 0.048, 97)
        sweeps.append((steps, vertices[None] + steps[:, None, None] * axis))
        pads.append((vertices, axis, 0.0, 0.048))
    gray = np.where(mask, 20, 200).astype(np.uint8)
    if invert:
        gray = 255 - gray
    view = View(np.repeat(gray[:, :, None], 3, axis=2), k, np.eye(4))
    return view, sweeps, pads


@pytest.mark.parametrize("ext", [(0, 0), (0, 0.0005), (0.001, 0.0005), (0.002, 0.002)])
@pytest.mark.parametrize("invert", [False, True])
def test_distinct_current_outer_flanks_and_caps(ext, invert):
    view, sweeps, _ = scene(ext, invert)
    assert _near_closed(view, distances(view), sweeps) == pytest.approx(ext)


@pytest.mark.parametrize(
    "ext", [(None, 0), (0, None), (None, None), (0, 0.002), (0.004, 0.004)]
)
def test_missing_opposite_or_uncoupled_or_too_wide(ext):
    view, sweeps, _ = scene(ext)
    assert _near_closed(view, distances(view), sweeps) is None


@pytest.mark.parametrize(
    "fault", ["duplicate", "cross", "cap", "flank", "shift", "behind"]
)
def test_merged_shape_must_still_prove_both_fingers(fault):
    view, sweeps, _ = scene((0.001, 0.001))
    if fault == "duplicate":
        sweeps[1] = sweeps[0]
    elif fault == "cross":
        view.rgb[100:120, 154:158] = 200
    elif fault == "cap":
        view.rgb[78:85] = 200
    elif fault == "flank":
        view.rgb[86:, 170:] = 200
    elif fault == "shift":
        view.rgb[:] = np.roll(view.rgb, 2, axis=1)
    elif fault == "behind":
        sweeps[0][1][..., 2] *= -1
    assert _near_closed(view, distances(view), sweeps) is None


def test_measured_merged_outline_is_not_used_on_the_next_blank_frame():
    estimator = Aperture.__new__(Aperture)
    estimator.side = "left"
    wrist, _, estimator.pads = scene((0, 0.0005))
    estimator.links = [p[0] for p in estimator.pads]
    estimator.sliders = [None, None]
    blank, _, _ = scene((None, None))
    frame = SimpleNamespace(
        left=SimpleNamespace(ee_pose_wxyz=np.array([0, 0, 0, 1, 0, 0, 0])),
        left_wrist=wrist,
        head=blank,
    )
    estimate = estimator.estimate(frame)
    assert estimate.jaw_extensions_m == pytest.approx((0, 0.0005))
    assert estimate.gap_m == pytest.approx(0.0005)
    frame.left_wrist = blank
    assert estimator.estimate(frame) is None
