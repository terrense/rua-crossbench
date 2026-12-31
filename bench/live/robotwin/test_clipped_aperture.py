"""Projection regressions for a fingertip grazing the wrist image boundary."""

import numpy as np
import pytest

from .aperture import distances, fit
from .interface import View


def scene(offset, flip, transpose):
    k = np.array([[500, 0, 64], [0, 500, 64], [0, 0, 1]], float)
    y, x = np.indices((128, 128))
    # A grazing triangular point, whose visible projection is tall yet
    # can be arbitrarily thin in its direction of travel.
    tip = 123 + offset
    if flip:
        x = 127 - x
    gray = np.where(x >= tip + np.abs(y - 64) / 5, 20, 200).astype(np.uint8)
    vertices = np.array([[tip, 64], [tip + 9, 19], [tip + 9, 109]], float)
    vertices = vertices[None] + np.arange(-48, 49)[:, None, None] * np.array([1, 0])
    if flip:
        vertices[:, :, 0] = 127 - vertices[:, :, 0]
    world = np.ones((*vertices.shape[:2], 3))
    world[:, :, :2] = (vertices - 64) / 500
    if transpose:
        world[:, :, :2] = world[:, :, [1, 0]]
        gray = gray.T
    return View(np.repeat(gray[:, :, None], 3, axis=2), k, np.eye(4)), world


@pytest.mark.parametrize("flip", [False, True])
@pytest.mark.parametrize("transpose", [False, True])
def test_two_pixel_border_sliver_cannot_measure_a_jaw(flip, transpose):
    # Support spans 24 pixels across travel, only two along it. There
    # is enough edge area to match an unrelated tangent at the boundary.
    view, world = scene(0, flip, transpose)
    assert fit(view, distances(view), world) is None


@pytest.mark.parametrize("flip", [False, True])
@pytest.mark.parametrize("transpose", [False, True])
def test_a_clipped_but_resolved_fingertip_still_measures(flip, transpose):
    view, world = scene(-4, flip, transpose)
    assert fit(view, distances(view), world) == 48
