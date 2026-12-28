"""Purely synthetic protocol regressions. No benchmark image, object or model key."""
import os,unittest,tempfile,json
from pathlib import Path
from unittest.mock import patch
import numpy as np
from PIL import Image,ImageDraw
from bench import pair,reason,rgb,env,jail,visual_api,provider

def sample(x=345,y=375):
    im=Image.new("RGB",(768,768),(194,190,186))
    p=ImageDraw.Draw(im)
    p.rectangle((x-23,y-22,x+23,y+22),fill=(17,31,68))
    return dict(images=[np.asarray(im),np.asarray(im)],pos=np.array([0,0,.245]),
                opening=.076,quat=np.array([1.,0,0,0]))

class SensorTests(unittest.TestCase):
    def test_translate(self):
        left=rgb.observe(sample(310))[0]["regions"]
        right=rgb.observe(sample(455))[0]["regions"]
        self.assertEqual(len(left),1)
        self.assertGreater(right[0]["u"]-left[0]["u"],176)
        self.assertLess(right[0]["xyz_mm"][1],left[0]["xyz_mm"][1])
    def test_prompt_does_not_select_object(self):
        # Geometry never sees an instruction, a score or an object id.
        for text in visual_api.PROMPTS.values():
            for term in ("soup","alphabet","basket","汤罐","篮筐","罐头","蓝罐","grasp(u="):
                self.assertNotIn(term,text.lower())
        a=sample()
        initial=pair.view(a,"one",0,0)
        a.update(success=True,reward=1,object_id="needle",target_xyz=[7,8,9],fault=True)
        self.assertEqual(pair.view(a,"one",0,0),initial)
        self.assertEqual(pair.view(a,"two",0,0)[1],initial[1])
    def test_decline_duplicate(self):
        with self.assertRaises(ValueError):reason.candidates('{"options":[{"skill":"open","args":{}},{"skill":"open","args":{}}]}')
        with self.assertRaises(ValueError):reason.choose('{"selected":true,"reason":"test"}',[{},{}])
    @unittest.skipUnless(os.environ.get("CROSSBENCH_RUN_WSL")=="1","needs WSL")
    def test_dual_exchange(self):
        with tempfile.TemporaryDirectory() as td:
            case=Path(td)
            (case/"input").mkdir()
            counter={"proposal":0,"direct":0,"selection":0}
            def fake(key,stage,payload,images,repair):
                counter[stage]+=1
                if stage=="direct":
                    self.assertNotIn("memory",payload)
                    raw='{"skill":"open","args":{},"reason":"test"}'
                elif stage=="proposal":
                    self.assertIn("memory",payload)
                    raw='{"options":[{"skill":"open","args":{}},{"skill":"wait","args":{"steps":3}}]}'
                else:
                    self.assertTrue(all(b["verified_clone"] for b in payload["comparison"]["branches"]))
                    raw='{"selected":1,"reason":"test"}'
                return dict(stage=stage,raw=raw,usage=dict(total_tokens=2,completion_tokens=1,prompt_tokens=1),
                            api_ms=1,model="fixture",request_sha256=provider.digest(visual_api.body(stage,payload,images)),repair=False)
            for policy in ["bare","rua"]:
                history=[]
                guest=jail.Jail(jail.pack(),case/(policy+".err"))
                try:
                    guest.send({"policy":policy,"budget":4})
                    self.assertEqual(guest.recv(),{"listening":True})
                    for i in range(2):
                        f,im=pair.view(sample(),"neutral",i,i*3)
                        with patch.object(visual_api,"query",side_effect=fake):
                            ans,h=pair.decide(None,case,guest,f,im,policy=="rua",history)
                        history.append(h)
                        self.assertEqual(ans["action"]["skill"],"wait" if policy=="rua" else "open")
                    guest.send({"end":True})
                    self.assertEqual(guest.p.wait(8),0)
                finally:guest.close()
            self.assertEqual(counter,{"direct":2,"selection":2,"proposal":2})
