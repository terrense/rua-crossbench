"""Conservative wrist silhouette fit for the ARX-X5 static finger mesh.

The input consists solely of wrist RGB pixels. Return None for insufficient or
ambiguous edge support. This estimator is experimental.
"""

from dataclasses import dataclass

import cv2
import numpy as np

from .interface import _rgb, _urdf_transform


@dataclass(frozen=True)
class VisualOpening:
    gap_m: float
    jaw_extensions_m: tuple
    weakest_edge_support: float
    source: str = "wrist_rgb_estimate"


class Aperture:
    def __init__(self, rig):
        self.shape = rig.wrist.shape
        self.templates = []
        self.zero = []
        self.steps = np.arange(89, dtype=float) * 0.0005
        height, width = self.shape
        for name in rig.robot["gripper_joints_name"]:
            joint = rig.urdf.find(f"joint[@name='{name}']")
            limit = joint.find("limit")
            if (
                joint.get("type") != "prismatic"
                or float(limit.get("lower")) != 0
                or float(limit.get("upper")) != self.steps[-1]
            ):
                raise ValueError("unexpected X5 finger travel")
            link = joint.find("child").get("link")
            path = rig.urdf.find(f"link[@name='{link}']/visual/geometry/mesh").get(
                "filename"
            )
            if not (rig.model / path).resolve().is_relative_to(rig.model.resolve()):
                raise ValueError("mesh outside robot asset tree")
            dtype = [("n", "<f4", 3), ("v", "<f4", (3, 3)), ("end", "<u2")]
            raw = np.fromfile(rig.model / path, dtype=dtype, offset=84)["v"].reshape(
                -1, 3
            )
            tf = _urdf_transform(joint)
            pts = raw @ tf[:3, :3].T + tf[:3, 3]
            # Distal 15 mm of the X5 fingers, along the link's +x axis.
            tip = pts[pts[:, 0] >= pts[:, 0].max() - 0.0151]
            axis = tf[:3, :3] @ np.fromstring(joint.find("axis").get("xyz"), sep=" ")
            if (
                not np.allclose(axis, [0, 1 if not self.zero else -1, 0], atol=1.0e-7)
                or len(tip) < 10
            ):
                raise ValueError("unexpected finger mesh")
            self.zero.append(float(np.min(tip @ axis)))
            projections = []
            for travel in self.steps:
                xyz = (tip + axis * travel - rig.wrist.origin) @ rig.wrist.axes
                if np.any(xyz[:, 2] >= -0.005):
                    raise ValueError("finger outside calibrated camera")
                uv = xyz[:, :2] / (-xyz[:, 2:]) * np.array(
                    [1, -1]
                ) * rig.wrist.focal + [width / 2, height / 2]
                projections.append(cv2.convexHull(np.rint(uv).astype(np.int32)))
            y0 = max(int(poly[:, :, 1].min()) for poly in projections) + 6
            y1 = min(int(poly[:, :, 1].max()) for poly in projections) - 6
            rows = np.arange(y0, y1, 2)
            if len(rows) < 20 or not 0 <= y0 < y1 < height:
                raise ValueError("insufficient aperture visibility")
            edges = []
            # The proximal linkage occludes the outer pad edge in the wrist view.
            # Use the full mesh silhouette over the distal vertical interval.
            for travel in self.steps:
                mask = np.zeros((height, width), np.uint8)
                xyz = (
                    (pts + axis * travel - rig.wrist.origin) @ rig.wrist.axes
                ).reshape(-1, 3, 3)
                visible = xyz[(xyz[:, :, 2] < -0.001).all(axis=1)].reshape(-1, 3)
                uv = visible[:, :2] / (-visible[:, 2:]) * np.array(
                    [1, -1]
                ) * rig.wrist.focal + [width / 2, height / 2]
                triangles = np.rint(uv).astype(np.int32).reshape(-1, 3, 2)
                near = (triangles[:, :, 1].max(axis=1) >= y0) & (
                    triangles[:, :, 1].min(axis=1) <= y1
                )
                for tri in triangles[near]:
                    cv2.fillConvexPoly(mask, tri, 1)
                line = mask[rows]
                if not np.all(line.any(axis=1)):
                    raise ValueError("missing pad edge")
                edges.append(
                    np.stack(
                        [line.argmax(axis=1), width - 1 - line[:, ::-1].argmax(axis=1)]
                    )
                )
            cols = np.array(edges)
            if (((cols > 3) & (cols < width - 4)).sum(axis=2) < 15).any():
                raise ValueError("insufficient visible edge length")
            self.templates.append((rows, cols))
        if len(self.templates) != 2:
            raise ValueError("opposed fingers required")

    def estimate(self, rgb):
        gray = cv2.cvtColor(_rgb(rgb, self.shape), cv2.COLOR_RGB2GRAY)
        edges = cv2.Canny(cv2.GaussianBlur(gray, (3, 3), 0.8), 32, 82)
        if not cv2.countNonZero(edges):
            return None
        dist = cv2.distanceTransform(255 - edges, cv2.DIST_L2, 3)
        fingers = []
        support = []
        for rows, cols in self.templates:
            d = dist[rows[None, None, :], cols]
            valid = (cols > 3) & (cols < dist.shape[1] - 4)
            agreement = np.mean(np.exp(-0.5 * (d / 1.75) ** 2), axis=2, where=valid)
            score = agreement.mean(axis=1)
            idx = int(np.argmax(score))
            confidence = float(agreement[idx].min())
            other = score[np.abs(self.steps - self.steps[idx]) > 0.0025]
            if (
                confidence < 0.42
                or score[idx] < 0.58
                or float(score[idx] - other.max()) < 0.17
            ):
                return None
            support.append(confidence)
            fingers.append(float(self.steps[idx]))
        return VisualOpening(
            sum(fingers) + sum(self.zero), tuple(fingers), min(support)
        )
