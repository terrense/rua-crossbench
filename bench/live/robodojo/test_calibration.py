"""Optional static CAD projection checks. No simulator is started."""

import os
import unittest

import cv2
import numpy as np
from scipy.spatial.transform import Rotation

from .aperture import Aperture
from .interface import X5Rig


class StaticRenderer:
    """Independent full CAD triangles and static USD mounts, no estimator templates."""

    def __init__(self, rig):
        from pxr import Usd, UsdGeom

        usd = Usd.Stage.Open(str(rig.model / "ARX.usd"), load=Usd.Stage.LoadNone)
        cache = UsdGeom.XformCache()

        def frame(name):
            return np.array(
                cache.GetLocalToWorldTransform(usd.GetPrimAtPath("/X5A/" + name))
            ).T

        base = np.linalg.inv(frame("link6"))
        local = np.eye(4)
        local[:3, :3] = Rotation.from_euler(
            "XYZ", [0, -80, -90], degrees=True
        ).as_matrix()
        local[2, 3] = 0.001
        self.mount = base @ frame("camera") @ local
        self.mesh = []
        for link in ("link7", "link8"):
            mesh = rig.model / f"meshes/{link}.STL"
            raw = np.fromfile(
                mesh,
                dtype=[("n", "f4", 3), ("v", "f4", (3, 3)), ("end", "u2")],
                offset=84,
            )
            points = raw["v"].reshape(-1, 3)
            self.mesh.append((np.c_[points, np.ones(len(points))], base @ frame(link)))

    def draw(self, q7, q8):
        image = np.full((480, 640), 192, np.uint8)
        for (mesh, frame), q in zip(self.mesh, [q7, -q8]):
            f = frame.copy()
            f[1, 3] += q
            vertices = mesh @ (np.linalg.inv(self.mount) @ f).T
            vertices = vertices.reshape(-1, 3, 4)
            xyz = vertices[(vertices[:, :, 2] < -0.001).all(axis=1)].reshape(-1, 4)
            px = xyz[:, :2] / (-xyz[:, 2:3]) * np.array([1, -1]) * 640 * 13 / 20.955 + [
                320,
                240,
            ]
            for tri in np.rint(px).astype(np.int32).reshape(-1, 3, 2):
                cv2.fillConvexPoly(image, tri, 30)
        noise = np.random.default_rng(930).normal(0, 3, image.shape)
        gray = cv2.GaussianBlur(
            np.clip(image + noise, 0, 255).astype(np.uint8), (5, 5), 0.8
        )
        data = cv2.imencode(".jpg", gray, [cv2.IMWRITE_JPEG_QUALITY, 88])[1]
        return cv2.imdecode(data, cv2.IMREAD_COLOR)


@unittest.skipUnless(
    os.environ.get("ROBODOJO_ROOT"), "set ROBODOJO_ROOT for static mesh checks"
)
class ProjectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rig = X5Rig(os.environ["ROBODOJO_ROOT"])
        cls.render = StaticRenderer(cls.rig)
        cls.aperture = Aperture(cls.rig)

    def test_unseen_widths(self):
        pairs = np.random.default_rng(421).uniform(0.00001, 0.04399, (89, 2))
        errors = []
        for l, r in pairs:
            value = self.aperture.estimate(self.render.draw(l, r))
            self.assertIsNotNone(value)
            errors.append(1000 * abs(value.gap_m - (l + r + 0.000807)))
        self.assertLess(max(errors), 1.5)
        for k in range(5):
            rng = np.random.default_rng(k)
            self.assertIsNone(
                self.aperture.estimate(
                    rng.integers(0, 256, (480, 640, 3), dtype=np.uint8)
                )
            )

    def test_static_camera_mount(self):
        np.testing.assert_allclose(
            self.render.mount[:3, 3], self.rig.wrist.origin, atol=1.0e-5
        )
        np.testing.assert_allclose(
            self.render.mount[:3, :3], self.rig.wrist.axes, atol=1.0e-5
        )

    def test_full_mesh_sweep(self):
        for q7, q8 in [
            (0, 0),
            (0.001, 0.0005),
            (0.0064, 0.0093),
            (0.015, 0.017),
            (0.0215, 0.029),
            (0.0374, 0.0426),
            (0.044, 0.044),
        ]:
            with self.subTest(q7=q7, q8=q8):
                estimate = self.aperture.estimate(self.render.draw(q7, q8))
                self.assertIsNotNone(estimate)
                self.assertLess(abs(estimate.gap_m - (q7 + q8 + 0.000807)), 0.0015)
                np.testing.assert_allclose(
                    estimate.jaw_extensions_m, [q7, q8], atol=0.0008
                )

    def test_occlusion_abstains(self):
        image = self.render.draw(0.0317, 0.026)
        image[:, :320] = 180
        self.assertIsNone(self.aperture.estimate(image))
        self.assertIsNone(self.aperture.estimate(np.zeros_like(image)))
