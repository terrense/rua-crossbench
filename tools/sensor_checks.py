"""No paid model. Recreate *development* RGB observations and do isolated skill regression.
A target command is taken from a recorded model choice. A test harness can hand the
new controller an observed alternative. Never count these interventions as Agent scores.
"""
from pathlib import Path
import json, argparse
from bench import env,suites
from bench.full import read,save,calibration,public,fingerprint
from bench import contestant as c

def setup(root,i,policy):
    folder=root/'pairs'/i/policy
    r=read(folder/'result.json')
    case={k:r[k] for k in ('suite','task_index','init_index','limit')}
    c.rig.configure(calibration(case))
    w,task,s=suites.start(case)
    return w,task,c.rig.normalize(s),folder,fingerprint(s)==r['initial']

def initials(root,out):
    metrics=[]
    for f in sorted(root.glob('pairs/*/bare/result.json')):
        i=f.parent.parent.name
        w,task,s,d,identical=setup(root,i,'bare')
        try:
            old=read(d/'turn-000.json')['input']['view']
            frame,im=public(s,task,0,old['data']['remaining'],None)
            for j,b in enumerate(im):(out/f'{i}-{j}.png').write_bytes(b)
            save(out/f'{i}.json',frame)
            metrics.append(dict(index=i,exact_first=identical,old=len(old['data']['regions']),new=len(frame['data']['regions']),
                         openings=sum(bool(r.get('surface')) for r in frame['data']['regions'])))
            save(out/'coverage.json',metrics)
            print(metrics[-1],flush=True)
        finally:w.close()

def intervention(root,out,i,policy,seq,mode):
    w,task,s,d,identical=setup(root,i,policy)
    try:
        target=read(d/f'turn-{seq:03d}.json')
        act=target['action']
        arm=c.Arm()
        if seq and not identical:raise RuntimeError('prefix needs exact replay')
        for j in range(seq):
            move=read(d/f'turn-{j:03d}.json')
            for cmd in move['controls']:
                import numpy as np
                raw,done=env.step(w,np.array(cmd))
                s=c.rig.normalize(raw)
                if done:raise RuntimeError('early termination')
                if cmd[-1]:arm.grip=int(cmd[-1])
            if move['action']['skill']=='grasp':arm.yaw=move['action']['args']['yaw']
        obs,ims=public(s,task,seq,target['input']['view']['data']['remaining'],None)
        a=act['args']
        if seq:
            original=target['input']['view']['data']
            if any(original[k]!=v for k,v in env.readings(s).items()):
                raise RuntimeError('prefix telemetry mismatch')
        key=i+'-'+policy+'-'+str(seq)+'-'+mode
        from PIL import Image
        Image.fromarray(s['images'][0]).save(out/(key+'-sensor.png'))
        (out/(key+'-before.png')).write_bytes(ims[0])
        distance=lambda p:(p['u']-a['u'])**2+(p['v']-a['v'])**2
        if mode=='surface':
            proposals=[r['surface'] for r in obs['data']['regions'] if r.get('surface')]
        elif mode=='edge':
            proposals=[p for r in obs['data']['regions'] for p in r.get('edge_hypotheses',[])]
        else:proposals=[a]
        if not proposals:
            save(out/(key+'.json'),dict(available=False,obs=obs));return
        chosen=min(proposals,key=distance)
        if mode!='same' and distance(chosen)>150**2:
            save(out/(key+'.json'),dict(available=False,obs=obs));return
        command=dict(skill=act['skill'],args=chosen)
        controls=[]
        g=arm.execute(s,command,remaining=obs['data']['remaining'])
        cmd=next(g)
        while True:
            raw,done=env.step(w,cmd)
            controls.append(cmd.tolist())
            s=c.rig.normalize(raw)
            if done:break
            try:cmd=g.send(s)
            except StopIteration:break
        _,images=public(s,task,seq+1,0,None)
        (out/(key+'-after.png')).write_bytes(images[0])
        receipt=arm.receipt()
        if done:
            receipt=dict(status="interrupted_by_predicate",stage=receipt["stage"],skill=receipt["skill"],
                         steps=len(controls),target_mm=receipt["target_mm"],**env.readings(s))
        info=dict(available=True,exact_first=identical,case=i,policy=policy,seq=seq,method=mode,
                  previous=act,command=command,receipt=receipt,
                  steps=len(controls),official_predicate=bool(done),is_agent_score=False)
        print(info,flush=True)
        save(out/(key+'.json'),info)
    finally:w.close()

def main():
    p=argparse.ArgumentParser()
    p.add_argument('root',type=Path)
    p.add_argument('out',type=Path)
    p.add_argument('--initials',action='store_true')
    p.add_argument('--skill',nargs=4,action='append',default=[])
    a=p.parse_args()
    env.configure()
    a.out.mkdir(parents=True,exist_ok=True)
    if not (a.root/'PAUSE').exists():raise RuntimeError('closed development logs only')
    for i,policy,seq,mode in a.skill: intervention(a.root,a.out,i,policy,int(seq),mode)
    if a.initials:initials(a.root,a.out)
if __name__=='__main__':main()
