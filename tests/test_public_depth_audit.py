"""Pair tracker diagnostics only on the same recorded frames and contact sites."""

from types import SimpleNamespace

import numpy as np
import pytest

from tools.audit_depth_tracking import audit


def test_preserve_pairing_across_versions_and_reject_substitutions(tmp_path):
    a, b = tmp_path / "a.npz", tmp_path / "b.npz"
    for value, file in enumerate((a, b)):
        np.savez(file, pos=np.zeros(3), depth_m=value, calibration="{}")
    contact = {"height": 31, "u": 1}
    camera = SimpleNamespace(configure_public=lambda: None)
    depth = SimpleNamespace(_caps=lambda s: [(None, {"depth_contact": contact})] if s["depth_m"] else [])
    legacy = SimpleNamespace(MovingContactTrack=SimpleNamespace(
        start=lambda s, args: None if "lift" in args else object()
    ))
    current = SimpleNamespace(MovingContactTrack=SimpleNamespace(start=lambda s, args: object()))
    baseline = audit([a, b], camera, depth, legacy)
    fixed = audit([b, a], camera, depth, current)
    assert baseline["pinch_starts"] == 0
    assert fixed == dict(baseline, pinch_starts=1)
    assert fixed["frames"] == 2 and fixed["frames_with_contacts"] == fixed["pick_starts"] == 1
    contact["u"] += 1
    key = "frames_and_contacts_sha256"
    assert audit([a, b], camera, depth, current)[key] != fixed[key]
    contact["u"] -= 1
    assert audit([a, a, b], camera, depth, current)[key] != fixed[key]
    with pytest.raises(ValueError, match="missing public observations"):
        audit([], camera, depth, current)
