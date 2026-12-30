"""Occluding surface of the published ALOHA wrist camera, in the hand frame."""

from functools import lru_cache
from xml.etree import ElementTree as ET

import numpy as np
from scipy.spatial import ConvexHull, QhullError
from scipy.spatial.transform import Rotation

from .policy import numbers


@lru_cache(maxsize=4)
def _visual_hull(path):
    """Read the static, metre/Z-up COLLADA subset shipped with the wrist."""
    # Multiple scene nodes, including differently scaled geometry, make
    # reading just the first position array or assuming a centred box wrong.
    bodies = {}
    meshes = []
    scene = None
    target = None
    metric = False
    for _, element in ET.iterparse(path):
        tag = element.tag.rsplit("}", 1)[-1]
        if tag == "asset":
            metric = (
                element.findtext("{*}up_axis") == "Z_UP"
                and float(element.find("{*}unit").get("meter")) == 1
            )
        elif tag == "geometry":
            mesh = element.find("{*}mesh")
            ref = mesh.find("{*}vertices/{*}input[@semantic='POSITION']").get("source")
            source = mesh.find(f"{{*}}source[@id='{ref[1:]}']")
            raw = source.find("{*}float_array")
            accessor = source.find("{*}technique_common/{*}accessor")
            if (
                accessor.get("source") != "#" + raw.get("id")
                or accessor.get("stride") != "3"
                or int(accessor.get("offset", "0")) != 0
            ):
                return None
            points = np.fromstring(raw.text, sep=" ").reshape(-1, 3)
            if len(points) != int(accessor.get("count")):
                return None
            bodies["#" + element.get("id")] = points
            element.clear()
        elif tag == "visual_scene":
            if scene is not None:
                return None
            scene = "#" + element.get("id")
            for node in element.findall("{*}node"):
                if node.find("{*}instance_light") is not None:
                    continue
                if len(node) != 2 or node.find("{*}matrix") is None:
                    return None
                matrix = np.fromstring(node.findtext("{*}matrix"), sep=" ").reshape(
                    4, 4
                )
                if not np.allclose(matrix[3], (0, 0, 0, 1)):
                    return None
                ref = node.find("{*}instance_geometry").get("url")
                meshes.append(bodies[ref] @ matrix[:3, :3].T + matrix[:3, 3])
        elif tag == "instance_visual_scene":
            target = element.get("url")
    if not metric or not meshes or target != scene:
        return None
    vertices = np.vstack(meshes)
    return vertices[ConvexHull(vertices).vertices]


def camera_visual(rig, side):
    """Optional refinement. An unsupported visual cannot supply new evidence."""
    name = side + "_camera"
    link = rig.urdf.find(f"link[@name='{name}']")
    joint = rig.urdf.find(f"joint[@name='{name}_joint']")
    if link is None or joint is None or len(link.findall("visual")) != 1:
        return None
    visual = link.find("visual")
    mesh = visual.find("geometry/mesh")
    if mesh is None or mesh.get("scale") is not None:
        return None
    try:
        path = (rig.folder / mesh.get("filename")).resolve()
        if (
            not path.is_relative_to(rig.folder.resolve())
            or path.suffix.lower() != ".dae"
        ):
            return None
        points = _visual_hull(path)
        if points is None:
            return None
        for node in (visual, joint):
            origin = node.find("origin")
            if origin is not None:
                basis = Rotation.from_euler("xyz", numbers(origin, "rpy")).as_matrix()
                points = points @ basis.T + numbers(origin, "xyz")
        return points
    except (
        AttributeError,
        KeyError,
        ValueError,
        TypeError,
        OSError,
        ET.ParseError,
        QhullError,
    ):
        return None
