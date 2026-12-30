"""Head-camera geometry and optional offline replay of public RGB traces."""

import json
import os
from contextvars import copy_context
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from .interface import View, observe
from .policy import WORK, AlohaRig, square
from .test_policy import packet, rig


@pytest.mark.parametrize(
    "width,height,fx,fy,cx,cy,span",
    [
        (320, 240, 360, 360, 160, 120, 320 / 360),
        (240, 320, 360, 360, 120, 160, 320 / 360),
        (320, 240, 400, 240, 160, 120, 1.0),
        (320, 240, 400, 400, 144, 130, 352 / 400),
        (256, 256, 320, 320, 128, 128, 0.8),
    ],
)
def test_full_native_rays_and_neutral_padding(width, height, fx, fy, cx, cy, span):
    raw = packet()
    head = raw["vision"]["cam_head"]
    y, x = np.indices((height, width))
    # Source coordinates encoded as intensities make a reprojection error
    # distinguishable from a missing crop or anisotropic resize.
    head["color"] = np.stack((x // 2, y // 2, np.zeros_like(x)), axis=-1).astype("u1")
    head["intrinsic_matrix"] = np.array([[fx, 0, cx], [0, fy, cy], [0, 0, 1]])
    mount = rig()
    original = mount.prepare(observe(packet()), "right")
    frame = observe(raw)
    measured = mount.prepare(frame, "right")
    image = measured["images"][0]
    np.testing.assert_array_equal(measured["images"][1], original["images"][1])
    for key in ("pos", "quat"):
        np.testing.assert_array_equal(measured[key], original[key])
    assert mount.calibration()["span"] == pytest.approx(span)
    j, i = np.indices((256, 256))
    u = cx + (0.5 - (i + 0.5) / 256) * span * fx
    v = cy - (0.5 - (j + 0.5) / 256) * span * fy
    inside = (u >= 0) & (u <= width - 1) & (v >= 0) & (v <= height - 1)
    outside = (u < -1) | (u > width) | (v < -1) | (v > height)
    np.testing.assert_allclose(image[..., 0][inside], u[inside] / 2, atol=1.1)
    np.testing.assert_allclose(image[..., 1][inside], v[inside] / 2, atol=1.1)
    assert np.all(image[outside] == 192)
    for rays, extent, focal in ((u, width, fx), (v, height, fy)):
        assert rays.min() <= span * focal / 256
        assert rays.max() >= extent - span * focal / 256


def _read_frame(path):
    record = json.loads(path.read_bytes())
    data = {}
    for key in ("head", "left_wrist", "right_wrist"):
        view = record["views"][key]
        rgb = cv2.imread(str(path.with_name(f"{path.stem}-{key}.png")))
        data[key] = View(
            cv2.cvtColor(rgb, cv2.COLOR_BGR2RGB),
            np.asarray(view["intrinsic"]),
            np.asarray(view["camera_from_world"]),
        )
    for side in ("left", "right"):
        data[side] = SimpleNamespace(ee_pose_wxyz=np.asarray(record["pose_wxyz"][side]))
    return SimpleNamespace(**data), record["active_arm"]


@pytest.mark.skipif(
    not (os.getenv("ROBOTWIN_ROOT") and os.getenv("ROBOTWIN_PUBLIC_FRAMES")),
    reason="set ROBOTWIN_ROOT and ROBOTWIN_PUBLIC_FRAMES for public trace replay",
)
def test_replay_head_regions_in_native_pixels():
    """Pass public_frames directories separated by the platform path separator.

    Run with pytest -s and a pinned RUA package. The output contains public
    pixel coordinates for visual checks, never object labels or task scores.
    """
    copy_context().run(_replay)


def _replay():
    from agent_harness.manipulation import rgb
    from agent_harness.manipulation import rig as sensor_rig

    mount = AlohaRig(os.environ["ROBOTWIN_ROOT"])
    for index, folder in enumerate(
        os.environ["ROBOTWIN_PUBLIC_FRAMES"].split(os.pathsep)
    ):
        files = sorted(Path(folder).glob("[0-9]*.json"))
        assert files
        for path in files:
            frame, arm = _read_frame(path)
            s = mount.prepare(frame, arm)
            k = frame.head.intrinsic
            h, w = frame.head.rgb.shape[:2]
            old = min(w / k[0, 0], h / k[1, 1])
            calibration = mount.calibration()
            record = {"trace": index, "frame": int(path.stem)}
            for mode, span in (("crop", old), ("full", calibration["span"])):
                sensor_rig.configure_public(**dict(calibration, span=span))
                head = square(frame.head, span)
                if mode == "full":
                    np.testing.assert_array_equal(head, s["images"][0])
                data, _ = rgb.observe(dict(s, images=(head, s["images"][1])))
                record[mode] = {
                    "carried": data["carried"],
                    "centers": [
                        [
                            round(k[0, 2] + (0.5 - r["u"] / 999) * span * k[0, 0]),
                            round(k[1, 2] - (0.5 - r["v"] / 999) * span * k[1, 1]),
                        ]
                        for r in data["regions"]
                    ],
                }
                for region, pixel in zip(
                    data["regions"], record[mode]["centers"], strict=True
                ):
                    # Independently send the RUA ray through the supplied
                    # head extrinsics. Pixel centres above are integer rounded.
                    ray = WORK.T @ sensor_rig.ray(region["u"], region["v"])
                    uv = k @ frame.head.camera_from_world[:3, :3] @ ray
                    np.testing.assert_allclose(uv[:2] / uv[2], pixel, atol=0.501)
            print(json.dumps(record))
