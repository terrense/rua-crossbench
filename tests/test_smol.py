"""Protocol tests use public synthetic images only and never need a simulator."""
import unittest

import numpy as np

from bench.smol import observation, verify


class TestSmolSensors(unittest.TestCase):
    def setUp(self):
        im = np.zeros((256, 256, 3), dtype=np.uint8)
        im[0, 0, 1] = 255
        self.sensors = dict(images=[im, 255 - im], pos=[.15, .2, .25], quat=[1,0,0,0],
                            gripper_qpos=[.035,-.021], instruction="move the object")

    def test_feature_order_and_orientation(self):
        result = observation(**self.sensors)
        self.assertEqual(set(result), {"observation.state","task","observation.images.image",
                                       "observation.images.image2"})
        state = result["observation.state"]
        self.assertEqual(state.dtype, np.float32)
        np.testing.assert_allclose(state,[.15,.2,.25,np.pi,0,0,.035,-.021],atol=1e-6)
        for name, pix in (("image",[0,1,0]), ("image2",[1,0,1])):
            im = result["observation.images."+name]
            self.assertEqual(im.shape, (3,256,256))
            self.assertEqual(im.dtype, np.float32)
            np.testing.assert_array_equal(im[:,0,0], pix)
        self.sensors["images"][0].fill(0)
        self.assertEqual(result["observation.images.image"][1,0,0], 1)

    def test_identity(self):
        self.sensors["quat"]=[0,0,0,1]
        np.testing.assert_array_equal(observation(**self.sensors)["observation.state"][3:6], [0,0,0])

    def test_reject_extra_metadata_or_missing_sensors(self):
        for k in ("success","reward","task_id","instance","segmentation","scene","object_state"):
            with self.assertRaises(TypeError):
                observation(**self.sensors, **{k:0})
        self.sensors.pop("gripper_qpos")
        with self.assertRaises(TypeError):
            observation(**self.sensors, opening=.056)

    def test_invalid_shapes_and_values(self):
        for k,v in (("quat",[0]*4),("quat",[0,0,0,np.inf]),("gripper_qpos",[.05]),
                    ("pos",[0,0,np.nan]),("instruction",""),("images",[np.zeros((2,2))]*2)):
            with self.assertRaises(ValueError):
                observation(**{**self.sensors, k:v})

    def test_partial_checkpoint_fails_closed_before_framework_imports(self):
        from io import BytesIO
        from unittest.mock import patch
        with patch("pathlib.Path.open", return_value=BytesIO(b"cancelled")):
            with self.assertRaisesRegex(ValueError, "model.safetensors"):
                verify("unused")
