"""Negative controls for sensor isolation, payload equivalence and action parsing."""
import base64,json,io,unittest,tempfile
from unittest.mock import patch,MagicMock
from pathlib import Path
import numpy as np
from PIL import Image
from bench import env,provider,protocol,run

def sensors():
    return dict(agentview_image=np.full((256,256,3),155,dtype=np.uint8),
                robot0_eye_in_hand_image=np.zeros((256,256,3),dtype=np.uint8),
                robot0_eef_pos=np.array([.01,0.,.15]),robot0_eef_quat=[1,0,0,0],
                robot0_gripper_qpos=[.03,-.03])

class TestBroker(unittest.TestCase):
    def test_opaque_hidden_state(self):
        obs=sensors()
        a=run.view(env.sense(obs),"task",0,280)
        obs.update(object_state=[1],privileged="never_send",reward=1,success=True,
                   bddl="never_send",target_pos=[0,0,0],fault=True,depth=[3],segmentation=[1])
        b=run.view(env.sense(obs),"task",0,280)
        self.assertEqual(a,b)
        self.assertEqual(set(a[0]["data"]),{"instruction","remaining","regions","images",
                                         "xyz_mm","quat_xyzw_1e4","opening_mm"})
        self.assertNotIn("never_send",str(b[0]))
    def test_copy_no_aliases(self):
        obs=sensors()
        pub=env.sense(obs)
        obs["agentview_image"].fill(0)
        obs["robot0_eef_pos"].fill(0)
        self.assertEqual(pub["images"][0].min(),155)
        self.assertAlmostEqual(pub["pos"][0],.01)
    def test_eyes_required(self):
        obs=sensors()
        del obs["robot0_eye_in_hand_image"]
        with self.assertRaises(KeyError):env.sense(obs)
    def test_pixels_affect_request(self):
        obs=sensors()
        x=run.view(env.sense(obs),"task",0,280)
        obs["robot0_eye_in_hand_image"][0,0,0]=255
        y=run.view(env.sense(obs),"task",0,280)
        self.assertNotEqual(x[0],y[0])
        with self.assertRaises(ValueError):provider.query("dummy",dict(view=x[0]),y[1])
    def test_reject_guest_fields(self):
        f,imgs=run.view(env.sense(sensors()),"task",0,280)
        jail=MagicMock()
        jail.recv.return_value=dict(op="ask",view=f,history=[],score=0)
        with patch.object(provider,"query") as model, self.assertRaises(ValueError):
            run.decide("dummy",None,jail,f,imgs,"bare",[])
        model.assert_not_called()
    def test_exact_two_images(self):
        f,imgs=run.view(env.sense(sensors()),"task",0,280)
        request=dict(view=f,history=[])
        raw='{"skill":"open","args":{}}'
        payload=dict(model="deepseek-flash",choices=[dict(message=dict(content=raw))])
        with patch.object(provider.urllib.request,"build_opener") as op:
            op.return_value.open.return_value=io.BytesIO(json.dumps(payload).encode())
            reply=provider.query("dummy",request,imgs)
            sent=op.return_value.open.call_args[0][0]
        self.assertEqual(sent.full_url,"https://api.deepseek.com/v1/chat/completions")
        body=json.loads(sent.data)
        self.assertEqual(body["model"],"deepseek-flash")
        content=body["messages"][1]["content"]
        self.assertEqual(len(content),3)
        self.assertEqual(json.loads(content[0]["text"]),request)
        self.assertEqual([base64.b64decode(c["image_url"]["url"].split(",")[1]) for c in content[1:]],imgs)
        self.assertEqual(reply["raw"],raw)
    def test_illegal_action(self):
        for raw in ('{"skill":"open","args":{},"score":1}',
                    '{"skill":"open","args":{},"skill":"close"}',
                    '{"skill":"wait","args":{"steps":true}}',
                    '{"skill":"wait","args":{"steps":21}}',
                    '{"skill":"wait","args":{"steps":2.0}}',
                    '{"skill":"inspect_world","args":{}}'):
            with self.assertRaises(ValueError):protocol.interpret(raw)
    def test_action_integrity(self):
        f,imgs=run.view(env.sense(sensors()),"task",0,280)
        jail=MagicMock()
        jail.recv.side_effect=[dict(op="ask",view=f,history=[]),
                               dict(op="act",action=dict(skill="close",args={}))]
        response=dict(raw='{"skill":"open","args":{}}',action=dict(skill="open",args={}))
        with tempfile.TemporaryDirectory() as td:
            (Path(td)/"input").mkdir()
            with patch.object(provider,"query",return_value=response),self.assertRaises(ValueError):
                run.decide("dummy",Path(td),jail,f,imgs,"bare",[])
