"""Experimental RGB-only estimate. Score both pads independently, or abstain."""

from dataclasses import dataclass
from xml.etree import ElementTree as ET

import cv2
import numpy as np

from .policy import numbers, rot


@dataclass(frozen=True)
class Estimate:
    gap_m: float
    jaw_extensions_m: tuple
    source: str = "two_view_rgb_estimate"


def pad(rig, name):
    joint = rig.urdf.find(f"joint[@name='{name}']")
    link = joint.find("child").get("link")
    visual = rig.urdf.find(f"link[@name='{link}']/visual")
    path = (rig.folder / visual.find("geometry/mesh").get("filename")).resolve()
    if not path.is_relative_to(rig.folder.resolve()) or path.suffix.lower() != ".dae":
        raise ValueError("unsupported finger mesh")
    mesh = ET.parse(path)
    if (
        mesh.find(".//{*}up_axis").text != "Z_UP"
        or float(mesh.find(".//{*}unit").get("meter")) != 1
        or joint.get("type") != "prismatic"
        or float(joint.find("limit").get("lower")) != 0
        or not np.allclose(numbers(joint.find("origin"), "rpy"), 0)
        or not np.allclose(numbers(visual.find("origin"), "xyz"), 0)
        or not np.allclose(numbers(visual.find("origin"), "rpy"), 0)
    ):
        raise ValueError("unsupported finger geometry")
    raw = mesh.find(".//{*}mesh/{*}source/{*}float_array")
    vertices = np.fromstring(raw.text, sep=" ").reshape(-1, 3) + numbers(
        joint.find("origin"), "xyz"
    )
    axis = numbers(joint.find("axis"), "xyz")
    # Include the sloped distal edge. Cutting off the finger at the contact
    # face invents an internal boundary, especially in the wrist projection.
    tip = vertices[vertices[:, 0] > vertices[:, 0].max() - 0.04]
    return tip, axis, float((tip @ axis).min()), float(joint.find("limit").get("upper"))


def distances(view):
    gray = cv2.cvtColor(view.rgb, cv2.COLOR_RGB2GRAY)
    edges = cv2.Canny(cv2.GaussianBlur(gray, (3, 3), 0.8), 40, 100)
    return cv2.distanceTransform(255 - edges, cv2.DIST_L2, 3)


def fit(view, dist, world):
    e = view.camera_from_world
    uv = (world @ e[:3, :3].T + e[:3, 3]) @ view.intrinsic.T
    if np.any(uv[:, :, 2] <= 0.001):
        return None
    pixels = uv[:, :, :2] / uv[:, :, 2:]
    scores = []
    height, width = dist.shape
    for poly in pixels:
        hull = cv2.convexHull(poly.astype("f")).reshape(-1, 2)
        # Sample the projected perimeter without introducing a clipped image-border edge.
        edges = np.roll(hull, -1, axis=0) - hull
        lengths = np.linalg.norm(edges, axis=1)
        counts = np.clip(np.ceil(lengths * 1.5), 1, 192).astype(int)
        idx = np.repeat(np.arange(len(hull)), counts)
        frac = (np.arange(len(idx)) - (np.cumsum(counts) - counts)[idx]) / counts[idx]
        samples = hull[idx] + edges[idx] * frac[:, None]
        xy = np.unique(np.rint(samples).astype(int), axis=0)
        x, y = xy.T
        mask = (x >= 2) & (x < width - 2) & (y >= 2) & (y < height - 2)
        if mask.sum() < 10:
            scores.append(0.0)
            continue
        d = dist[y[mask], x[mask]]
        # A long clipped silhouette can have a short but discriminative
        # triangular tip in view. Require actual edge support in two dimensions.
        evidence = xy[mask][d <= 1.5]
        if (
            len(evidence) < 10
            or cv2.contourArea(cv2.convexHull(evidence.astype("f"))) < 14
        ):
            scores.append(0.0)
            continue
        scores.append(float(np.exp(-0.5 * (d / 1.2) ** 2).mean()))
    i = int(np.argmax(scores))
    alternative = max((s for j, s in enumerate(scores) if abs(i - j) > 8), default=0.0)
    if scores[i] < 0.65 or scores[i] - alternative < 0.16:
        return None
    return i


class Aperture:
    def __init__(self, rig, side):
        self.side = side
        self.pads = [pad(rig, name) for name in rig.jaws[side]]

    def estimate(self, frame):
        pose = getattr(frame, self.side).ee_pose_wxyz
        views = (getattr(frame, self.side + "_wrist"), frame.head)
        maps = [distances(view) for view in views]
        ext = []
        gap = 0.0
        for tip, axis, zero, limit in self.pads:
            steps = np.linspace(0, limit, 97)
            world = (tip[None, :, :] + axis * steps[:, None, None]) @ rot(
                pose[3:]
            ).T + pose[:3]
            choices = [fit(v, d, world) for v, d in zip(views, maps, strict=True)]
            values = [steps[i] for i in choices if i is not None]
            if not values or max(values) - min(values) > 0.003:
                return None
            ext.append(float(values[0]))
            gap += ext[-1] + zero
        return Estimate(gap, tuple(ext))
