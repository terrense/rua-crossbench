"""Cumulative geometry gates over one archived sequence. No task or score input.

The cap and relief prefixes mirror the pre-existing public-depth geometry gates
up to their support tests. Count final hypotheses from the actual generators,
before any language matching. The raised-part counters are emitted by the new
generator itself and can count one component on several proposed planes.
"""

import json
from collections import Counter

import cv2
import numpy as np


def _prefix(points, *, relief):
    """Count components surviving each original gate in its original order."""
    from agent_harness.manipulation import depth

    z = np.ascontiguousarray(points[:, :, 2])
    kernel = np.ones((3, 3), np.uint8)
    keep = (z >= 26) & (z <= 260)
    if not relief:
        keep &= cv2.dilate(z, kernel) - cv2.erode(z, kernel) <= 4
    _, labels, stats, _ = cv2.connectedComponentsWithStats(keep.astype(np.uint8))
    stages = Counter(components=0, shape=0, height=0, support=0, visible=0)
    min_count, min_span, margin = (36, 5, 6) if relief else (20, 3, 5)
    for label in np.argsort(-stats[1:, 4])[:32] + 1:
        stages["components"] += 1
        x, y, w, h, count = map(int, stats[label])
        if (
            count < min_count or min(w, h) < min_span
            or min(x, y, 256 - x - w, 256 - y - h) < margin
        ):
            continue
        stages["shape"] += 1
        roi = np.s_[y - 5:y + h + 5, x - 5:x + w + 5]
        core = labels[roi] == label
        heights = z[roi]
        if relief:
            top = round(float(np.max(heights[core])))
            low = round(float(np.min(heights[core])))
            if not 8 <= top - low <= 36:
                continue
            mask = core
        else:
            top = round(float(np.median(heights[core])))
            if np.ptp(heights[core]) > 7:
                continue
            mask = cv2.dilate(core.astype(np.uint8), kernel).astype(bool) & (abs(heights - top) <= 4)
        stages["height"] += 1
        rim = cv2.dilate(mask.astype(np.uint8), kernel, iterations=4).astype(bool) & ~mask
        if relief:
            if not np.all(abs(heights[rim]) <= 15):
                continue
        elif depth._support_height(heights, mask, rim, top) is None:
            continue
        stages["support"] += 1
        if relief or np.mean(heights[rim] > top + 6) <= 0.05:
            stages["visible"] += 1
    return stages


def audit(paths):
    """Read one strictly ordered list of public-NNNNN.npz files and return JSON data."""
    from agent_harness.manipulation import depth, raised_contacts, rig

    caps, reliefs = Counter(), Counter()
    raised = Counter(frames_with_pose=0, frames_with_rejection=0, clear=0)
    poses = []
    previous, frames = -1, 0
    for path in paths:
        tick = int(path.stem.split("-")[-1])
        if tick <= previous:
            raise ValueError("expected strictly increasing control ticks")
        previous = tick
        frames += 1
        with np.load(path, allow_pickle=False) as archive:
            rig.configure_public(**json.loads(str(archive["calibration"])))
            sensors = {key: archive[key] for key in ("pos", "depth_m")}
        points = depth._points(sensors["depth_m"])
        caps.update(_prefix(points, relief=False))
        reliefs.update(_prefix(points, relief=True))
        caps["generated"] += sum(1 for _ in depth._caps(sensors))
        reliefs["generated"] += sum(1 for _ in depth._reliefs(sensors, points=points))
        rejected = []
        parts = raised_contacts.discover(sensors, points=points, counts=raised, rejected=rejected)
        raised["frames_with_rejection"] += int(bool(rejected))
        if parts:
            raised["frames_with_pose"] += 1
            poses.append({"tick": tick, "candidates": parts})
    if not frames:
        raise ValueError("no captured public frames")
    if any(c["generated"] > c["visible"] for c in (caps, reliefs)):
        raise ValueError("original filters differ from recorded support prefix")
    return {"frames": frames, "caps": dict(caps), "reliefs": dict(reliefs),
            "raised": dict(raised), "poses": poses}
