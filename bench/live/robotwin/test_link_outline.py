"""Independent image evidence for the intact moving finger silhouette."""

import json
import os
from itertools import product
from pathlib import Path

import numpy as np
import pytest

from .aperture import Aperture, _in_clear_view, distances, fit
from .interface import View
from .policy import AlohaRig
from .test_head_view import _read_frame


def outline(index=48, invert=False):
    # One continuous translating link. Splitting it into separate pad and
    # slider silhouettes would invent a pair of transverse lines.
    k = np.array([[250, 0, 64], [0, 250, 64], [0, 0, 1]], dtype=float)
    travel = np.linspace(-0.12, 0.12, 97)
    y, x = np.indices((128, 128))
    center = 64 + 250 * travel[index]
    inside = (abs(x - center) < 10) & (abs(y - 64) < 22)
    gray = np.where(inside, 20, 200).astype(np.uint8)
    if invert:
        gray = 255 - gray
    image = np.repeat(gray[:, :, None], 3, axis=2)
    points = np.array(
        list(product((-0.04, 0.04), (-0.088, -0.064, 0.064, 0.088), (1.0,)))
    )
    sweep = points[None] + travel[:, None, None] * np.array([1, 0, 0])
    return View(image, k, np.eye(4)), sweep


@pytest.mark.parametrize("index", [12, 48, 90])
@pytest.mark.parametrize("invert", [False, True])
def test_link_motion_is_measured_with_either_contrast_polarity(index, invert):
    view, sweep = outline(index, invert)
    dist = distances(view)
    for subset in (sweep[0, :, 1] < 0, sweep[0, :, 1] > 0):
        assert fit(view, dist, sweep[:, subset]) is None
    assert fit(view, dist, sweep, whole_link=True) == pytest.approx(index, abs=1)


def test_conflicting_gradients_reject_an_otherwise_strong_fit():
    view, sweep = outline()
    inside = view.rgb[:, :, 0] < 100
    view.rgb[:, :64] = 0
    view.rgb[:, 64:] = 255
    view.rgb[inside] = 127
    dist = distances(view)
    assert fit(view, dist, sweep) is not None
    assert fit(view, dist, sweep, whole_link=True) is None


def test_crossing_background_inside_matching_outer_edges_rejects():
    view, sweep = outline()
    view.rgb[:, 61:67] = 200
    dist = distances(view)
    assert fit(view, dist, sweep) is not None
    assert fit(view, dist, sweep, whole_link=True) is None


def test_clear_projection_excludes_housing_and_clipped_links():
    view, sweep = outline()
    link = sweep[48]
    assert _in_clear_view(view, link, link + [0.12, 0, 0])
    assert not _in_clear_view(view, link, link * 0.5)
    assert not _in_clear_view(view, link + [0.26, 0, 0], link)


@pytest.mark.parametrize("fault", ["clip", "blank", "multiple", "end_on"])
def test_link_requires_an_unclipped_unique_shape_and_visible_motion(fault):
    view, sweep = outline()
    if fault == "clip":
        view.rgb[:] = np.roll(view.rgb, -56, axis=1)
        sweep[:, :, 0] -= 56 / 250
    elif fault == "blank":
        view.rgb[:] = 128
    elif fault == "multiple":
        view.rgb[:] = np.minimum(
            np.roll(view.rgb, -18, axis=1), np.roll(view.rgb, 18, axis=1)
        )
    else:
        sweep[:] = sweep[48]
    assert fit(view, distances(view), sweep, whole_link=True) is None


@pytest.mark.skipif(
    not (os.getenv("ROBOTWIN_ROOT") and os.getenv("ROBOTWIN_PUBLIC_FRAMES")),
    reason="set ROBOTWIN_ROOT and ROBOTWIN_PUBLIC_FRAMES to replay public frames",
)
def test_public_replay_independent_of_previous_frames():
    """Report incremental fits without treating historical gaps as labels."""
    rig = AlohaRig(os.environ["ROBOTWIN_ROOT"])
    for folder in os.environ["ROBOTWIN_PUBLIC_FRAMES"].split(os.pathsep):
        files = sorted(Path(folder).glob("[0-9]*.json"))
        assert files
        for path in files:
            frame, side = _read_frame(path)
            # Start with a fresh estimator to rule out a carried-forward gap.
            estimator = Aperture(rig, side)
            current = estimator.estimate(frame)
            estimator.links = None
            prior = estimator.estimate(frame)
            if prior is not None:
                assert current == prior
            elif current is not None:
                a, b = current.jaw_extensions_m
                assert abs(a - b) <= 0.003
                print(
                    json.dumps(
                        {"frame": path.stem, "side": side, "extensions_m": [a, b]}
                    )
                )
