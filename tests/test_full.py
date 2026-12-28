"""Offline public-boundary tests, no model request."""
from pathlib import Path
from unittest.mock import patch
from tempfile import TemporaryDirectory
import json, os, unittest
from tools.live import paired, cost, estimate

class TestAggregation(unittest.TestCase):
    def test_mismatch_not_scored(self):
        r=dict(suite='libero_object',task_index=0,init_index=0,policy='rua',initial='a')
        self.assertEqual(paired([r]),[])
        with self.assertRaises(ValueError):paired([r,r])
        with self.assertRaises(ValueError):paired([r,dict(r,policy='bare',initial='b')])

    def test_price(self):
        self.assertEqual(cost(dict(usage=dict(prompt_cache_hit_tokens=1000000,
            prompt_cache_miss_tokens=1000000,completion_tokens=1000000))),5.02)
        self.assertIsNone(estimate([]))

@unittest.skipUnless(os.getenv('RUA_HOME'), 'requires the pinned main repository')
class TestFull(unittest.TestCase):
    def setUp(self):
        from bench import full
        self.f=full

    def test_checkout_and_boundary(self):
        f=self.f
        self.assertEqual(len(f.c.verify()),40)
        data=f.c.bundle('study')['code']
        self.assertIn('agent_harness/manipulation/recovery.py',data)
        self.assertIn('training/counterfactual.py',data)
        self.assertNotIn('bench/env.py',data)
        self.assertNotIn('bench/guest.py',data)
        self.assertNotIn('libero_object',json.dumps(data))
        self.assertNotIn('libero_90',json.dumps(data))
        self.assertIn('episode.main',data['guest.py'])
        with self.assertRaises(ValueError): f.c.bundle('object task 1')

    def test_order(self):
        cases=self.f.schedule()
        self.assertEqual(len(cases),6500)
        self.assertEqual(len({(x['suite'],x['task_index']) for x in cases[:40]}),40)
        self.assertTrue(all(x['suite']=='libero_90' for x in cases[2000:]))
        self.assertTrue(all(x['init_index']==0 for x in cases[:40]))

    def test_duplicate_uses_journal_and_drift_stops(self):
        from bench.provider import digest,canonical
        f=self.f
        image=b'synthetic pixels'
        frame={'seq':0,'data':{'images':[digest(image)]}}
        cmd=dict(skill='wait',args={'steps':1})
        class Client:
            def send(self, data):pass
            def recv(self,*_):return next(self.stream)
            def reset(self):
                self.stream=iter([dict(op='ask',view=frame,history=[]),dict(op='act',action=cmd)])
                return self
        client=Client()
        with TemporaryDirectory() as temp, patch.object(f.c,'query',return_value=dict(raw=canonical(cmd))) as q:
            def go():return f.transact('ignored',client.reset(),Path(temp),[],frame,[image],'bare')
            self.assertEqual(go(),go())
            self.assertEqual(q.call_count,1)
            frame['data']['remaining']=22
            with self.assertRaises(RuntimeError):go()
            self.assertEqual(q.call_count,1)

    def test_drift_and_invalid_reply(self):
        f=self.f
        with self.assertRaises(ValueError):f.c.body('direct',{'view':{'data':{'images':['x']}}},[b'y'],False)
        with self.assertRaises(ValueError):f.c.reason.choose('{"selected":0,"reason":"x","score":1}',[{}])
        with self.assertRaises(ValueError):f.c.protocol.interpret('{"skill":"open","args":{"target":1}}')
        a=f.c.protocol.interpret('{"skill":"open","args":{"height":null}}')
        self.assertEqual(a['args'],{})
