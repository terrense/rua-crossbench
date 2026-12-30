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


def _geometry(rig, name):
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
    pad = tip, axis, float((tip @ axis).min()), float(joint.find("limit").get("upper"))
    # The ALOHA slider and pad belong to the same translating link. Separate
    # their silhouettes so the intervening shaft or housing cannot bridge them.
    x = vertices[:, 0]
    slider = vertices[x <= x.min() + np.ptp(x) * 0.25]
    if len(slider) < 4 or slider[:, 0].max() >= tip[:, 0].min():
        slider = None
    return pad, slider


def pad(rig, name):
    return _geometry(rig, name)[0]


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
        geometry = [_geometry(rig, name) for name in rig.jaws[side]]
        self.pads = [entry[0] for entry in geometry]
        self.sliders = [entry[1] for entry in geometry]

    def estimate(self, frame):
        pose = getattr(frame, self.side).ee_pose_wxyz
        views = (getattr(frame, self.side + "_wrist"), frame.head)
        maps = [distances(view) for view in views]
        rotation = rot(pose[3:]).T

        def measure(index, points):
            _, axis, _, limit = self.pads[index]
            steps = np.linspace(0, limit, 97)
            world = (points[None] + axis * steps[:, None, None]) @ rotation + pose[:3]
            choices = [fit(v, d, world) for v, d in zip(views, maps, strict=True)]
            return [float(steps[i]) for i in choices if i is not None]

        readings = [measure(i, p[0]) for i, p in enumerate(self.pads)]
        # Preserve every valid tip fit. Neither disagreements nor two missing
        # tips can be repaired by inferring a symmetric or previous opening.
        if len(readings) != 2 or not any(readings):
            return None
        if any(v and max(v) - min(v) > 0.003 for v in readings):
            return None
        if not all(readings):
            i = readings.index([])
            if self.sliders[i] is None:
                return None
            values = measure(i, self.sliders[i])
            if not values or max(values) - min(values) > 0.003:
                return None
            # Image displacement along the slide axis can mimic jaw travel.
            # Veto asymmetric fallback fits without filling in either value.
            pair = values + readings[1 - i]
            if max(pair) - min(pair) > 0.003:
                return None
            readings[i] = values
        ext = tuple(v[0] for v in readings)
        gap = sum(e + p[2] for e, p in zip(ext, self.pads, strict=True))
        return Estimate(gap, ext)
