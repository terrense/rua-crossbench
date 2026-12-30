"""Static ALOHA jaw calibration. No sampled scene or drive state is used."""

from dataclasses import dataclass

import numpy as np

from .aperture import _geometry
from .policy import numbers

# STL has no embedded length unit. Compare to the metre, Z-up DAE in the
# same link frame, allowing ten micrometres for CAD export rounding.
_TOL = 1e-5
_STL = np.dtype([("normal", "<f4", 3), ("vertices", "<f4", (3, 3)), ("tag", "<u2")])


def _collision(rig, joint, visual):
    link = joint.find("child").get("link")
    parts = rig.urdf.findall(f"link[@name='{link}']/collision")
    if len(parts) != 1:
        raise ValueError("one finger collision mesh required")
    mesh = parts[0].find("geometry/mesh")
    origin = parts[0].find("origin")
    if (
        mesh is None
        or mesh.get("scale") is not None
        or origin is None
        or not np.allclose(numbers(origin, "xyz"), 0)
        or not np.allclose(numbers(origin, "rpy"), 0)
    ):
        raise ValueError("unsupported finger collision transform")
    path = (rig.folder / mesh.get("filename")).resolve()
    if not path.is_relative_to(rig.folder.resolve()) or path.suffix.lower() != ".stl":
        raise ValueError("unsupported collision mesh")
    with path.open("rb") as stream:
        header = stream.read(84)
        count = int.from_bytes(header[80:84], "little")
        if not count or path.stat().st_size != 84 + count * _STL.itemsize:
            raise ValueError("invalid binary STL")
        triangles = np.fromfile(stream, dtype=_STL, count=count)
    points = triangles["vertices"].reshape(-1, 3) + numbers(joint.find("origin"), "xyz")
    for fn in (np.min, np.max):
        if not np.allclose(fn(points, axis=0), fn(visual, axis=0), atol=_TOL, rtol=0):
            raise ValueError("STL and metre visual mesh disagree")
    return np.unique(points, axis=0)


def _inner_face(points, axis, bias):
    # At the closed mechanical stop, both inner faces meet the centre plane.
    # Keep the common axial segment which brackets the tool axis in Z.
    face = points[(np.abs(points @ axis) <= _TOL) & (points[:, 0] > bias)]
    if len(face) < 4:
        raise ValueError("no opposed finger contact face")
    start, end = face[:, 0].min(), face[:, 0].max()
    for x in (start, end):
        z = face[np.abs(face[:, 0] - x) <= _TOL, 2]
        if not z.min() < 0 < z.max():
            raise ValueError("finger face does not span the tool axis")
    return start, end


@dataclass(frozen=True)
class PadTCP:
    offset: np.ndarray
    envelope: np.ndarray
    radius: float

    @classmethod
    def calibrate(cls, rig, bias):
        faces, extremes = [], []
        for side, names in rig.jaws.items():
            parent = rig.urdf.find(f"joint[@name='{side}_camera_joint']/parent")
            for sign, name in zip((1, -1), names, strict=True):
                joint = rig.urdf.find(f"joint[@name='{name}']")
                pad, _, visual = _geometry(rig, name)
                _, axis, _, limit = pad
                if (
                    joint.find("parent").get("link") != parent.get("link")
                    or not np.allclose(axis, [0, sign, 0], atol=1e-7)
                    or not (np.isfinite(limit) and limit > 0)
                ):
                    raise ValueError("unsupported finger motion")
                points = _collision(rig, joint, visual)
                face = _inner_face(points, axis, bias)
                if not np.allclose(
                    face, _inner_face(visual, axis, bias), atol=_TOL, rtol=0
                ):
                    raise ValueError("visual and collision contact faces disagree")
                faces.append(face)
                # Linear prismatic motion has its lowest support at an endpoint.
                extremes.extend((points, points + limit * axis))
        start = max(lo for lo, _ in faces)
        end = min(hi for _, hi in faces)
        if end - start <= _TOL:
            raise ValueError("finger pads do not overlap")
        envelope = np.unique(np.vstack(extremes), axis=0)
        radius = float(np.linalg.norm(envelope, axis=1).max())
        return cls(np.array([(start + end) / 2, 0, 0]), envelope, radius)

    def guard(self, start, goal, initial, final, angle, plane_z):
        """Guard the nominal table during a Cartesian flange segment.

        Linear endpoint interpolation can overestimate clearance on a rotation
        arc. The chord error is bounded by radius * angle**2 / 8. This cannot
        certify IK tracking or a randomized surface not in the public inputs.
        """
        lower = min(
            start[2] + (self.envelope @ initial[2]).min(),
            goal[2] + (self.envelope @ final[2]).min(),
        )
        if lower - self.radius * angle**2 / 8 <= plane_z:
            raise ValueError("finger envelope intersects nominal work surface")
