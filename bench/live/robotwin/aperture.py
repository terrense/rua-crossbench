"""Experimental RGB-only estimate. Score both pads independently, or abstain."""

from dataclasses import dataclass
from itertools import product
from xml.etree import ElementTree as ET

import cv2
import numpy as np
from scipy.spatial.transform import Rotation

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


def _camera_box(rig, side):
    """Public wrist housing corners in the same parent frame as the jaws."""
    link = side + "_camera"
    joint = rig.urdf.find(f"joint[@name='{link}_joint']")
    collision = rig.urdf.find(f"link[@name='{link}']/collision")
    if joint is None or collision is None or joint.get("type") != "fixed":
        return None
    parent = joint.find("parent").get("link")
    if joint.find("child").get("link") != link or any(
        rig.urdf.find(f"joint[@name='{jaw}']/parent").get("link") != parent
        for jaw in rig.jaws[side]
    ):
        return None
    box = collision.find("geometry/box")
    if box is None:
        return None
    size = numbers(box, "size")
    if np.any(size <= 0):
        return None
    corners = np.array(list(product((-0.5, 0.5), repeat=3))) * size
    for element in (collision, joint):
        origin = element.find("origin")
        if origin is not None:
            r = Rotation.from_euler("xyz", numbers(origin, "rpy")).as_matrix()
            corners = corners @ r.T + numbers(origin, "xyz")
    return corners


def distances(view):
    gray = cv2.cvtColor(view.rgb, cv2.COLOR_RGB2GRAY)
    edges = cv2.Canny(cv2.GaussianBlur(gray, (3, 3), 0.8), 40, 100)
    return cv2.distanceTransform(255 - edges, cv2.DIST_L2, 3)


def fit(view, dist, world, *, housing=None):
    e = view.camera_from_world
    uv = (world @ e[:3, :3].T + e[:3, 3]) @ view.intrinsic.T
    if np.any(uv[:, :, 2] <= 0.001):
        return None
    hidden = None
    if housing is not None:
        box = (housing @ e[:3, :3].T + e[:3, 3]) @ view.intrinsic.T
        # A projected overlap only implies occlusion if the housing is
        # strictly in front of the finger over the entire travel interval.
        if (
            box.shape != (8, 3)
            or not np.isfinite(box).all()
            or box[:, 2].min() <= 0.001
            or box[:, 2].max() >= uv[:, :, 2].min()
        ):
            return None
        corners = np.rint(box[:, :2] / box[:, 2:]).astype(np.int32)
        hidden = np.zeros(dist.shape, np.uint8)
        cv2.fillConvexPoly(hidden, cv2.convexHull(corners), 1)
        # Keep a two-pixel uncertainty band around the collision envelope.
        # Only hide its interior. Never score the artificial cut as an edge.
        hidden = cv2.erode(hidden, np.ones((5, 5), np.uint8))
        if not hidden.any():
            return None
    pixels = uv[:, :, :2] / uv[:, :, 2:]
    scores = []
    reliable = np.zeros(len(pixels), dtype=bool)
    height, width = dist.shape
    for index, poly in enumerate(pixels):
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
        visible = xy[mask]
        if hidden is not None:
            covered = hidden[visible[:, 1], visible[:, 0]].astype(bool)
            visible = visible[~covered]
        if len(visible) < 10:
            scores.append(0.0)
            continue
        d = dist[visible[:, 1], visible[:, 0]]
        # A long clipped silhouette can have a short but discriminative
        # triangular tip in view. Require actual edge support in two dimensions.
        evidence = visible[d <= 1.5]
        area = (
            cv2.contourArea(cv2.convexHull(evidence.astype("f")))
            if len(evidence) >= 10
            else 0
        )
        if area < 14:
            scores.append(0.0)
            continue
        if hidden is not None:
            # Retain weaker matches as competing peaks, but require more
            # independent two-dimensional support to select a partial fit.
            reliable[index] = covered.any() and len(evidence) >= 20 and area >= 32
        scores.append(float(np.exp(-0.5 * (d / 1.2) ** 2).mean()))
    i = int(np.argmax(scores))
    alternative = max((s for j, s in enumerate(scores) if abs(i - j) > 8), default=0.0)
    if scores[i] < 0.65 or scores[i] - alternative < 0.16:
        return None
    if hidden is not None and (
        not reliable[i] or scores[i] < 0.85 or scores[i] - alternative < 0.20
    ):
        return None
    return i


class Aperture:
    housing = None

    def __init__(self, rig, side):
        self.side = side
        self.housing = _camera_box(rig, side)
        geometry = [_geometry(rig, name) for name in rig.jaws[side]]
        self.pads = [entry[0] for entry in geometry]
        self.sliders = [entry[1] for entry in geometry]

    def estimate(self, frame):
        pose = getattr(frame, self.side).ee_pose_wxyz
        views = (getattr(frame, self.side + "_wrist"), frame.head)
        maps = [distances(view) for view in views]
        rotation = rot(pose[3:]).T

        def sweep(index, points):
            _, axis, _, limit = self.pads[index]
            steps = np.linspace(0, limit, 97)
            world = (points[None] + axis * steps[:, None, None]) @ rotation + pose[:3]
            return steps, world

        def measure(index, points):
            steps, world = sweep(index, points)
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
            slider = self.sliders[i]
            values = measure(i, slider) if slider is not None else []
            if not values and self.housing is not None:
                steps, world = sweep(i, self.pads[i][0])
                box = self.housing @ rotation + pose[:3]
                j = fit(frame.head, maps[1], world, housing=box)
                if j is not None:
                    values = [float(steps[j])]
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
