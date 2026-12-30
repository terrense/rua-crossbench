"""The visual shell and the collision proxy can have different centres."""

from itertools import product
from types import SimpleNamespace
from xml.etree import ElementTree as ET

import numpy as np
import pytest

from .aperture import distances, fit
from .test_visible_tip import scene
from .visual_housing import camera_visual


@pytest.mark.parametrize("index", [22, 48, 78])
def test_visual_shell_needs_an_independent_current_image_match(index):
    view, sweep, _ = scene(index)
    shell = np.array(list(product((-0.08, 0.08), (-0.03, 0.072), (0.5, 0.6))))
    view.rgb[49:] = 0
    view.rgb[49:101, 24:105] = 125
    dist = distances(view)
    assert fit(view, dist, sweep, housing=shell, visual_hull=True) == index
    # Identical image projection but no depth separation.
    assert fit(view, dist, sweep, housing=shell * 2, visual_hull=True) is None
    view.rgb[49:] = 125
    dist = distances(view)
    # The same finger edge is still there, but the housing is absent.
    assert fit(view, dist, sweep, housing=shell) == index
    assert fit(view, dist, sweep, housing=shell, visual_hull=True) is None


def rig(tmp_path, *, unit="1"):
    path = tmp_path / "body.dae"
    path.write_text(f"""
    <COLLADA>
        <asset><unit meter="{unit}"/><up_axis>Z_UP</up_axis></asset>
        <library_geometries>
            <geometry id="body"><mesh>
                <source id="positions">
                    <float_array id="coords">0 0 0 10 0 0 0 20 0 0 0 30</float_array>
                    <technique_common>
                        <accessor source="#coords" stride="3" count="4"/>
                    </technique_common>
                </source>
                <vertices><input semantic="POSITION" source="#positions"/></vertices>
            </mesh></geometry>
        </library_geometries>
        <library_visual_scenes><visual_scene id="main"><node>
            <matrix>0.001 0 0 0.1 0 0.001 0 0 0 0 0.001 0 0 0 0 1</matrix>
            <instance_geometry url="#body"/>
        </node></visual_scene></library_visual_scenes>
        <scene><instance_visual_scene url="#main"/></scene>
    </COLLADA>
    """)
    tree = ET.fromstring("""
    <robot>
        <joint name="left_camera_joint" type="fixed">
            <origin xyz="0.01 0.02 0.03" rpy="0 0 1.5707963267948966"/>
        </joint>
        <link name="left_camera"><visual>
            <origin xyz="0 0.02 0"/>
            <geometry><mesh filename="body.dae"/></geometry>
        </visual></link>
    </robot>
    """)
    return SimpleNamespace(folder=tmp_path, urdf=tree)


def test_visual_scene_node_scale_and_both_urdf_transforms(tmp_path):
    points = camera_visual(rig(tmp_path), "left")
    np.testing.assert_allclose(points.min(0), [-0.03, 0.12, 0.03])
    np.testing.assert_allclose(points.max(0), [-0.01, 0.13, 0.06])


def test_unverified_mesh_has_no_fallback(tmp_path):
    mount = rig(tmp_path, unit="0.001")
    assert camera_visual(mount, "left") is None
    assert camera_visual(mount, "right") is None
