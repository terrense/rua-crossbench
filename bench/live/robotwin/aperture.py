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
    return pad, slider, vertices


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


def _gray(view):
    gray = cv2.cvtColor(view.rgb, cv2.COLOR_RGB2GRAY)
    return cv2.GaussianBlur(gray, (3, 3), 0.8)


def distances(view):
    edges = cv2.Canny(_gray(view), 40, 100)
    return cv2.distanceTransform(255 - edges, cv2.DIST_L2, 3)


def _perimeter(poly, *, oriented=False):
    # Sample the projected perimeter without introducing a clipped image-border edge.
    hull = cv2.convexHull(poly.astype("f")).reshape(-1, 2)
    edges = np.roll(hull, -1, axis=0) - hull
    lengths = np.linalg.norm(edges, axis=1)
    counts = np.clip(np.ceil(lengths * 1.5), 1, 192).astype(int)
    idx = np.repeat(np.arange(len(hull)), counts)
    frac = (np.arange(len(idx)) - (np.cumsum(counts) - counts)[idx]) / counts[idx]
    samples = np.rint(hull[idx] + edges[idx] * frac[:, None]).astype(int)
    if not oriented:
        return np.unique(samples, axis=0)
    xy, first = np.unique(samples, axis=0, return_index=True)
    normals = np.column_stack((edges[:, 1], -edges[:, 0]))
    normals /= np.maximum(lengths[:, None], 1e-6)
    return xy, normals[idx[first]]


def _link_edges(view, dist, pixels, index):
    """Require current-image gradients on both flanks and a transverse edge."""
    xy, normals = _perimeter(pixels[index], oriented=True)
    x, y = xy.T
    height, width = dist.shape
    if (
        (x < 2).any()
        or (x >= width - 2).any()
        or (y < 2).any()
        or (y >= height - 2).any()
    ):
        return False
    # Resolve flanks along this joint's projected travel, independent of the
    # wrist attitude. A near end-on projection cannot constrain displacement.
    travel = pixels[-1].mean(axis=0) - pixels[0].mean(axis=0)
    length = np.linalg.norm(travel)
    if length <= 3:
        return False
    # Reject a broken or multiply superimposed silhouette. Ignore the outer
    # uncertainty band (twice the 1.5-pixel edge tolerance) and count strong
    # interior edges relative to the projected link's short dimension.
    hull = cv2.convexHull(xy.astype(np.int32))
    interior = np.zeros(dist.shape, dtype=np.uint8)
    cv2.fillConvexPoly(interior, hull, 1)
    interior = cv2.erode(interior, np.ones((7, 7), np.uint8))
    if np.count_nonzero((dist == 0) & (interior != 0)) >= min(cv2.minAreaRect(hull)[1]):
        return False
    along = normals @ (travel / length)
    diagonal = np.sqrt(0.5)
    parts = (along > diagonal, along < -diagonal, np.abs(along) <= diagonal)
    gray = _gray(view)
    gradient = np.column_stack(
        [cv2.Sobel(gray, cv2.CV_32F, a, b)[y, x] for a, b in ((1, 0), (0, 1))]
    )
    strength = np.linalg.norm(gradient, axis=1)
    normal = (gradient * normals).sum(axis=1)
    edge = (dist[y, x] <= 1.5) & (strength >= 40)
    # Contrast may point inward or outward, but it must agree around the
    # contour. A single line or an unrelated crossing cannot support a fit.
    for sign in (1, -1):
        aligned = edge & (sign * normal >= diagonal * strength)
        if all((aligned & part).sum() >= max(10, 0.4 * part.sum()) for part in parts):
            return True
    return False


def _in_clear_view(view, link, housing):
    """A head-only estimate of a fully exposed link can be cross-checked."""
    e = view.camera_from_world
    polygons = []
    for points in (link, housing):
        uv = (points @ e[:3, :3].T + e[:3, 3]) @ view.intrinsic.T
        if (uv[:, 2] <= 0.001).any():
            return False
        polygons.append(cv2.convexHull((uv[:, :2] / uv[:, 2:]).astype("f")))
    x, y, w, h = cv2.boundingRect(polygons[0])
    height, width = view.rgb.shape[:2]
    return (
        x >= 2
        and y >= 2
        and x + w <= width - 2
        and y + h <= height - 2
        and cv2.intersectConvexConvex(*polygons)[0] == 0
    )


def _supported_housing(projected, dist):
    # Before using the visual shell to mask a partial jaw, verify its
    # independently projected boundary against this same head image.
    xy = _perimeter(projected)
    x, y = xy.T
    h, w = dist.shape
    visible = xy[(x >= 2) & (x < w - 2) & (y >= 2) & (y < h - 2)]
    if len(visible) < 40 or len(visible) * 2 < len(xy):
        return False
    d = dist[visible[:, 1], visible[:, 0]]
    return (d <= 1.5).mean() >= 0.95


def fit(view, dist, world, *, housing=None, whole_link=False, visual_hull=False):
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
            (not visual_hull and box.shape != (8, 3))
            or not np.isfinite(box).all()
            or box[:, 2].min() <= 0.001
            or box[:, 2].max() >= uv[:, :, 2].min()
        ):
            return None
        projected = box[:, :2] / box[:, 2:]
        if visual_hull and not _supported_housing(projected, dist):
            return None
        corners = np.rint(projected).astype(np.int32)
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
    unresolved = np.zeros(len(pixels), dtype=bool)
    travel = pixels[-1].mean(axis=0) - pixels[0].mean(axis=0)
    edge_tolerance = 1.5
    height, width = dist.shape
    for index, poly in enumerate(pixels):
        xy = _perimeter(poly)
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
        evidence = visible[d <= edge_tolerance]
        area = (
            cv2.contourArea(cv2.convexHull(evidence.astype("f")))
            if len(evidence) >= 10
            else 0
        )
        if area < 14:
            scores.append(0.0)
            continue
        if not mask.all():
            # A long sliver at the image border can have substantial area
            # yet fit a single background edge. Require support wider than
            # its uncertainty band along the projected slide axis. Keep the
            # score as a competitor: never promote a weaker peak in its place.
            unresolved[index] = np.ptp(evidence @ travel) <= (
                2 * edge_tolerance * np.linalg.norm(travel)
            )
        if hidden is not None:
            # Retain weaker matches as competing peaks, but require more
            # independent two-dimensional support to select a partial fit.
            reliable[index] = covered.any() and len(evidence) >= 20 and area >= 32
        scores.append(float(np.exp(-0.5 * (d / 1.2) ** 2).mean()))
    i = int(np.argmax(scores))
    alternative = max((s for j, s in enumerate(scores) if abs(i - j) > 8), default=0.0)
    if unresolved[i] or scores[i] < 0.65 or scores[i] - alternative < 0.16:
        return None
    if hidden is not None and (
        not reliable[i] or scores[i] < 0.85 or scores[i] - alternative < 0.20
    ):
        return None
    if whole_link and not _link_edges(view, dist, pixels, i):
        return None
    return i


def _outer_fit(pixels, dist, gradient):
    """Locate one jaw from its outward flank and transverse tip, not the seam."""
    direction = pixels[-1].mean(0) - pixels[0].mean(0)
    length = np.linalg.norm(direction)
    if length <= 3:
        return None
    direction /= length
    height, width = dist.shape
    scores = np.zeros(len(pixels))
    evidence = {}
    for i, poly in enumerate(pixels):
        xy, normals = _perimeter(poly, oriented=True)
        x, y = xy.T
        visible = (x >= 2) & (x < width - 2) & (y >= 2) & (y < height - 2)
        along = normals @ direction
        flank = visible & (along >= 0.5)
        end = visible & (np.abs(along) <= 0.25)
        if flank.sum() < 20 or end.sum() < 4:
            continue
        # Require both parts of this finger to be supported by gradients
        # of one polarity. Never count the projected image border.
        g = gradient[y[visible], x[visible]]
        magnitude = np.linalg.norm(g, axis=1)
        signed = (g * normals[visible]).sum(1)
        distance = dist[y[visible], x[visible]]
        support = (magnitude >= 40) & (distance <= 1.5)
        for sign in (-1, 1):
            good = support & (sign * signed >= 0.75 * magnitude)
            outer = good[flank[visible]]
            tip = good[end[visible]]
            if outer.mean() < 0.85 or tip.sum() < max(3, 0.6 * len(tip)):
                continue
            hit = np.zeros(len(xy), dtype=bool)
            hit[visible] = good
            evidence[i] = (sign, xy[flank & hit], xy[end & hit])
            scores[i] = (
                outer * np.exp(-0.5 * (distance[flank[visible]] / 1.2) ** 2)
            ).mean()
    best = int(scores.argmax())
    alt = scores[np.abs(np.arange(len(scores)) - best) > 1]
    if scores[best] < 0.75 or scores[best] - alt.max(initial=0) < 0.20:
        return None
    return best, evidence[best]


def _near_closed(view, dist, sweeps):
    """The inner edges disappear at closure. Require two independent outer fits."""
    gray = _gray(view)
    gradient = np.dstack(
        [cv2.Sobel(gray, cv2.CV_32F, a, b) for a, b in ((1, 0), (0, 1))]
    )
    e = view.camera_from_world
    values, evidence, masks = [], [], []
    for steps, world in sweeps:
        uv = (world @ e[:3, :3].T + e[:3, 3]) @ view.intrinsic.T
        if (uv[:, :, 2] <= 0.001).any():
            return None
        pixels = uv[:, :, :2] / uv[:, :, 2:]
        found = _outer_fit(pixels, dist, gradient)
        if found is None:
            return None
        i, support = found
        # Match across the entire mechanical stroke, but only admit the
        # near-stop interval (one existing 3 mm agreement tolerance per jaw).
        if steps[i] > 0.003:
            return None
        values.append(float(steps[i]))
        evidence.append(support)
        mask = np.zeros(dist.shape, np.uint8)
        cv2.fillConvexPoly(mask, cv2.convexHull(np.rint(pixels[i]).astype(np.int32)), 1)
        masks.append(mask)
    # A shifted camera image can simulate one jaw extending as the other
    # retracts. For ALOHA's coupled slides, veto a mismatch larger than one
    # sampling interval. Never copy or average the independent measurements.
    resolution = max(steps[1] - steps[0] for steps, _ in sweeps)
    if abs(values[0] - values[1]) > resolution + 1e-9:
        return None
    if evidence[0][0] != evidence[1][0] or not np.any(masks[0] & masks[1]):
        return None
    for i, (_, flank, end) in enumerate(evidence):
        other = masks[1 - i]
        if (other[flank[:, 1], flank[:, 0]] == 0).sum() < 20 or (
            other[end[:, 1], end[:, 0]] == 0
        ).sum() < 3:
            return None
    # Check the union only as a veto. A crossing through a pad or a missing
    # boundary (including an optically resolved central gap) is contradictory.
    mask = masks[0] | masks[1]
    interior = cv2.erode(mask, np.ones((5, 5), np.uint8))
    if np.any((dist == 0) & (interior != 0)):
        return None
    outline = mask - cv2.erode(mask, np.ones((3, 3), np.uint8))
    outline[:2] = outline[-2:] = 0
    outline[:, :2] = outline[:, -2:] = 0
    if not outline.any() or (dist[outline != 0] <= 1.5).mean() < 0.95:
        return None
    return values


class Aperture:
    housing = None
    links = None
    rig = None

    def __init__(self, rig, side):
        self.side = side
        self.rig = rig
        self.housing = _camera_box(rig, side)
        geometry = [_geometry(rig, name) for name in rig.jaws[side]]
        self.pads = [entry[0] for entry in geometry]
        self.sliders = [entry[1] for entry in geometry]
        self.links = [entry[2] for entry in geometry]

    def estimate(self, frame):
        pose = getattr(frame, self.side).ee_pose_wxyz
        views = (getattr(frame, self.side + "_wrist"), frame.head)
        maps = [distances(view) for view in views]
        rotation = rot(pose[3:]).T
        wrist_seen = set()
        whole = {}

        def sweep(index, points):
            _, axis, _, limit = self.pads[index]
            steps = np.linspace(0, limit, 97)
            world = (points[None] + axis * steps[:, None, None]) @ rotation + pose[:3]
            return steps, world

        def measure(index, points):
            steps, world = sweep(index, points)
            choices = [fit(v, d, world) for v, d in zip(views, maps, strict=True)]
            if choices[0] is not None:
                wrist_seen.add(index)
            return [float(steps[i]) for i in choices if i is not None]

        def complete(index):
            steps, world = sweep(index, self.links[index])
            j = fit(frame.head, maps[1], world, whole_link=True)
            whole[index] = None if j is None else float(steps[j])
            return whole[index]

        readings = [measure(i, p[0]) for i, p in enumerate(self.pads)]

        def closed_estimate():
            if self.links is None or any(
                v > 0.003 for values in readings for v in values
            ):
                return None
            values = _near_closed(
                views[0], maps[0], [sweep(i, pad[0]) for i, pad in enumerate(self.pads)]
            )
            if values is None or any(
                abs(v - values[i]) > 0.001
                for i, samples in enumerate(readings)
                for v in samples
            ):
                return None
            ext = tuple(
                samples[0] if samples else values[i]
                for i, samples in enumerate(readings)
            )
            gap = sum(e + p[2] for e, p in zip(ext, self.pads, strict=True))
            return Estimate(gap, ext)

        # Preserve every valid tip fit. Neither disagreements nor two missing
        # tips can be repaired by inferring a symmetric or previous opening.
        if len(readings) != 2:
            return None
        if not any(readings):
            return closed_estimate()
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
            if not values and self.links is not None:
                # A side-on wrist exposes a single continuous outline. The
                # cuts between the slider and pad are not physical edges.
                value = complete(i)
                if value is not None:
                    values = [value]
            if not values:
                near = closed_estimate()
                if near is not None:
                    return near
                # The published collision box and visual camera shell have
                # different origins. Use the latter only when its outline
                # matches the head image and the wrist sees the other jaw.
                if self.rig is None or self.housing is None or 1 - i not in wrist_seen:
                    return None
                from .visual_housing import camera_visual

                shell = camera_visual(self.rig, self.side)
                if shell is None:
                    return None
                steps, world = sweep(i, self.pads[i][0])
                j = fit(
                    frame.head,
                    maps[1],
                    world,
                    housing=shell @ rotation + pose[:3],
                    visual_hull=True,
                )
                if j is None:
                    return None
                values = [float(steps[j])]
            if max(values) - min(values) > 0.003:
                return None
            # Image displacement along the slide axis can mimic jaw travel.
            # Veto asymmetric fallback fits without filling in either value.
            pair = values + readings[1 - i]
            if max(pair) - min(pair) > 0.003:
                return None
            readings[i] = values
        if self.links is not None and self.housing is not None:
            # A shifted head image can make an unrelated edge look like a pad.
            # Require independent agreement when that entire link is in view.
            box = self.housing @ rotation + pose[:3]
            for i, values in enumerate(readings):
                if i in wrist_seen or i in whole:
                    continue
                link = self.links[i] + self.pads[i][1] * values[0]
                if _in_clear_view(frame.head, link @ rotation + pose[:3], box):
                    verified = complete(i)
                    if verified is None or abs(verified - values[0]) > 0.003:
                        return None
        ext = tuple(v[0] for v in readings)
        gap = sum(e + p[2] for e, p in zip(ext, self.pads, strict=True))
        return Estimate(gap, ext)
