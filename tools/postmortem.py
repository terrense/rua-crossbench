"""Scoring side only. Reconstruct sealed logs after end. Never import from a policy."""
import json, argparse
from pathlib import Path
from collections import Counter
import numpy as np
from bench import suites,env
import mujoco

def get(p):return json.loads(p.read_bytes())
def require(ok,name):
    if not ok: raise RuntimeError(name)
def reset(r):
    w,_,s=suites.start({k:r[k] for k in ('suite','task_index','init_index','limit')})
    return w,w.env._get_observations()
def sample(o,offset):
    return dict(pos=o['robot0_eef_pos']-offset,quat=o['robot0_eef_quat'],
         opening=abs(float(o['robot0_gripper_qpos'][0]-o['robot0_gripper_qpos'][1])))
def replay(folder):
    r=get(folder/'result.json')
    w,o=reset(r)
    try:
        a=w.env;m=a.sim.model;d=a.sim.data
        ids=a.obj_body_id
        roots={i:n for n,i in ids.items()}
        def name(g):
            if g<0:return 'none'
            b=m.geom_bodyid[g]
            while b:
                if b in roots:return roots[b]
                if str(m.body_id2name(b)).startswith(('robot','gripper')):return 'robot'
                b=m.body_parentid[b]
            return 'world'
        names=[name(g) for g in range(m.ngeom)]
        goals=a.parsed_problem['goal_state']
        wanted=list(dict.fromkeys(x[1] for x in goals if x[1] in ids))
        fingers=w.robots[0].gripper.important_geoms
        side={m.geom_name2id(g):f for f in ['left_finger','right_finger'] for g in fingers[f]}
        c=m.camera_name2id('agentview')
        origin=np.array(d.cam_xpos[c])
        # Static installation from the locked scene definitions. Post-run use only.
        offset=np.array([0.,0.,0.]) if origin[2]<.8 else np.array([0.,0.,.41]) if origin[2]<1. else np.array([-.2,0.,.867]) if origin[0]<.55 else np.array([0.,0.,.9])
        rot=d.cam_xmat[c].copy().reshape(3,3)
        def point(u,v):
            return rot@np.array([(.5-u/999)*.8284271247461901,(.5-v/999)*.8284271247461901,-1.])
        def ray(u,v):
            geom=np.array([-1],np.int32)
            direction=point(u,v)
            mujoco.mj_ray(m._model,d._data,origin,direction/np.linalg.norm(direction),
                   np.array([0,1,0,0,0,0],np.uint8),1,-1,geom)
            return names[geom[0]] if geom[0]>=0 else 'none'
        def positions():return {n:np.round((d.body_xpos[i]-offset)*1000,1).tolist() for n,i in ids.items()}
        trace=[]
        for idx,tpath in enumerate(sorted(folder.glob('turn-*.json'))):
            row=get(tpath)
            st=row['input']['view']['data']
            for k,v in env.readings(sample(o,offset)).items():require(st[k]==v,(tpath,k,v,st[k]))
            action=row['action'];args=action['args'];skill=action['skill']
            ref=positions()
            touch=Counter();pinch=Counter();peak=Counter()
            info=dict(i=idx,start=row['start'],end=row['end'],skill=skill,args=args,
                      opening=row['after']['opening_mm'],before=ref,regions=[ray(p['u'],p['v']) for p in st['regions']])
            if 'u' in args:
                u,v=args['u'],args['v']
                hit=ray(u,v)
                direction=point(u,v)
                dest=(origin-offset)*1000
                dest=dest+direction*(args['height']-dest[2])/direction[2]
                info.update(hit=hit,aim=dest.round(1).tolist(),aim_xy_mm={n:round(float(np.linalg.norm(dest[:2]-ref[n][:2])),1) for n in ids})
            prev=None
            for j,ctrl in enumerate(row['controls']):
                if skill=='grasp' and ctrl[6]>0 and 'close' not in info:
                    pos=(sample(o,offset)['pos']*1000).round(1)
                    info.update(close=pos.tolist(),err=round(float(np.linalg.norm(pos-np.array(info['aim']))),1),
                       xy_err=round(float(np.linalg.norm(pos[:2]-np.array(info['aim'][:2]))),1),
                       to_object={n:round(float(np.linalg.norm(pos[:2]-ref[n][:2])),1) for n in ids})
                if skill=='release' and ctrl[6]<0 and 'open' not in info:
                    info['open']=list(np.round((o['robot0_eef_pos']-offset)*1000,1))
                    info['at_open']=positions()
                o,_,done,_=w.step(np.array(ctrl))
                require(bool(done)==(row['terminal'] and j+1==len(row['controls'])),(tpath,j,'success'))
                both={'left_finger':set(),'right_finger':set()}
                for contact in d.contact:
                    g,h=contact.geom1,contact.geom2
                    if g in side:both[side[g]].add(names[h])
                    if h in side:both[side[h]].add(names[g])
                touch.update(set.union(*both.values()))
                pinch.update(set.intersection(*both.values()))
                for n,i in ids.items():
                    peak[n]=max(peak[n],round((d.body_xpos[i][2]-offset[2])*1000-ref[n][2],1))
                prev=ctrl
            require(row['after']==env.readings(sample(o,offset)),(tpath,'after',row['after'],env.readings(sample(o,offset))))
            final=positions()
            info.update(touch=dict(touch),pinch=dict(pinch),peak=dict(peak),
                     dz={n:round(final[n][2]-ref[n][2],1) for n in ids},
                     actual=row['after']['xyz_mm'])
            trace.append(info)
        return dict(index=folder.parent.name,policy=r['policy'],steps=r['steps'],calls=r['calls'],
          instruction=st['instruction'],goals=goals,targets=wanted,trace=trace,final=positions())
    finally:w.close()

def main():
    p=argparse.ArgumentParser()
    p.add_argument('root',type=Path)
    p.add_argument('out',type=Path)
    args=p.parse_args()
    require((args.root/'PAUSE').exists() and get(args.root/'status.json')['state']=='paused','seal required')
    env.configure()
    args.out.mkdir(exist_ok=True,parents=True)
    for path in sorted(args.root.glob('pairs/*/*/result.json')):
        q=path.parent
        out=args.out/(q.parent.name+'-'+q.name+'.json')
        if out.is_file():continue
        obj=replay(q)
        out.write_text(json.dumps(obj,ensure_ascii=False),encoding='utf8')
        print(q.parent.name,q.name,obj['goals'],[(v['hit'],v['pinch']) for v in obj['trace'] if v['skill']=='grasp'],flush=True)
if __name__=='__main__':main()
