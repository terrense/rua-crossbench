from types import SimpleNamespace

import numpy as np
import pytest

from . import aperture


def setup_jaws(monkeypatch, samples):
    estimator = aperture.Aperture.__new__(aperture.Aperture)
    estimator.side = "right"
    estimator.pads = [
        (np.array([[0.14, 0, 0]]), np.array([0, sign, 0]), 0.0, 0.048)
        for sign in (1, -1)
    ]
    estimator.sliders = [np.array([[0.08, 0, 0]])] * 2
    frame = SimpleNamespace(
        head=object(),
        right_wrist=object(),
        right=SimpleNamespace(ee_pose_wxyz=np.array([0, 0, 0, 1, 0, 0, 0])),
    )
    calls = []
    values = iter(samples)

    def fit(view, dist, world):
        calls.append(world[-1, 0])
        return next(values)

    monkeypatch.setattr(aperture, "fit", fit)
    monkeypatch.setattr(aperture, "distances", lambda view: None)
    return estimator, frame, calls


def test_two_tips_need_no_slider(monkeypatch):
    estimator, frame, calls = setup_jaws(monkeypatch, [60, 61, None, 56])
    assert estimator.estimate(frame).gap_m == pytest.approx(0.058)
    assert len(calls) == 4


def test_same_moving_link_and_independent_current_frame_only(monkeypatch):
    samples = [60, None, None, None, None, 57] + [None] * 4
    estimator, frame, calls = setup_jaws(monkeypatch, samples)
    assert estimator.estimate(frame).jaw_extensions_m == pytest.approx((0.03, 0.0285))
    np.testing.assert_allclose(calls[-1], [0.08, -0.048, 0])
    assert estimator.estimate(frame) is None


@pytest.mark.parametrize(
    "samples",
    [
        [None] * 4,
        [40, 55, None, None],
        [40, None, None, None, None, None],
        [76, None, None, None, None, 42],
        [None, None, 40, None, 44, 52],
    ],
)
def test_refuse_missing_or_conflicting_views(monkeypatch, samples):
    estimator, frame, _ = setup_jaws(monkeypatch, samples)
    assert estimator.estimate(frame) is None
