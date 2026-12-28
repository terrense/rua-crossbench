"""Paired LIBERO evaluator. Frozen policy, fail-closed transport, resumable request journal."""
import argparse, json, os, shutil, time, traceback
from pathlib import Path
import numpy as np
from . import env, jail, suites
from . import contestant as c
from .provider import token_input, canonical, digest

def save(path,data):
    tmp=path.with_suffix('.pending')
    tmp.write_bytes((canonical(data)+'\n').encode())
    for _ in range(10):
        try:tmp.replace(path);return
        except PermissionError:time.sleep(.2)
    raise RuntimeError('unable to commit checkpoint')

def read(path):return json.loads(path.read_text(encoding='utf8'))

def same(a,b):
    if canonical(a)!=canonical(b):raise RuntimeError('unexpected or changed public message')

def schedule():
    # Cycle tasks before repeating an initial-state index, separate the pretraining pool.
    return sorted(suites.cases(),key=lambda s:(s['suite']=='libero_90',s['init_index'],
                  s['task_index'],list(suites.SUITES).index(s['suite'])))

def calibration(case):
    # Only the static sensor installation, no BDDL objects, goals or initial state.
    suite=suites._suite(case['suite'])
    desc=Path(suite.get_task_bddl_file_path(case['task_index']))
    with desc.open(encoding='utf8') as f:
        mount=f.readline().strip().lower().split()[-1].rstrip(')')
    return {'libero_floor_manipulation':'floor','libero_tabletop_manipulation':'table',
            'libero_kitchen_tabletop_manipulation':'table','libero_study_tabletop_manipulation':'study',
            'libero_living_room_tabletop_manipulation':'living'}[mount]

def public(s,task,seq,remaining,stroke):
    aux,images=c.rgb.observe(s)
    data=dict(**env.readings(s),instruction=task,remaining=remaining,
              images=[digest(im) for im in images],**aux)
    if stroke is not None:data['stroke']=stroke
    return dict(seq=seq,data=data),images

class BadOutput(Exception):pass

def transact(key,client,folder,history,frame,images,policy):
    rua=policy=='rua'
    idx=frame['seq']
    req=c.reason.public(history,frame,rua)
    client.send(frame)
    calls=[]
    def exchange(stage,public_data,interpret):
        same(client.recv(20),dict(op='ask' if stage=='direct' else stage,**public_data))
        for attempt in range(3):
            payload=c.body(stage,public_data,images,attempt>0)
            name=folder/f'{idx:03d}-{stage}-{attempt}.json'
            signature=digest(payload)
            if name.exists():
                line=read(name)
                same(line['signature'],signature)
            else:
                line=dict(signature=signature,stage=stage,seq=idx,attempt=attempt,**c.query(key,payload))
                save(name,line)
            calls.append(line)
            try:val=interpret(line['raw'])
            except (KeyError,TypeError,ValueError):continue
            client.send(dict(raw=line['raw']))
            return val
        raise BadOutput
    if rua:
        options=exchange('proposal',req,c.reason.candidates)
        detail=dict(**req,proposed=c.protocol.parse(calls[-1]['raw'])['options'],
                    comparison=c.reason.review(history,frame,options))
        selected=exchange('selection',detail,lambda text:c.reason.choose(text,options))
        act=options[selected]
    else:
        detail=req
        act=exchange('direct',req,c.protocol.interpret)
        options=[act]
    same(client.recv(),dict(op='act',action=act))
    return dict(frame=frame,action=act,options=options),detail

def fingerprint(s):
    return digest(b''.join(im.tobytes() for im in s['images'])+canonical(env.readings(s)).encode())

def episode(key,case,policy,folder,package,profile,initial=None):
    folder.mkdir(parents=True,exist_ok=True)
    c.rig.configure(profile)
    world,task,s=suites.start(case)
    client=None
    try:
        first=fingerprint(s)
        if initial is not None:same(first,initial)
        s=c.rig.normalize(s)
        client=jail.Jail(package,folder/f'guest-{time.time_ns()}.err')
        limit=case['limit']
        client.send(dict(policy=policy,budget=limit+1))
        same(client.recv(),dict(listening=True))
        history=[]
        n=0
        done=False
        stroke=None
        arm=c.Arm()
        stop='horizon'
        while n<limit and not done:
            idx=len(history)
            frame,images=public(s,task,idx,limit-n,stroke)
            for i,image in enumerate(images):
                image_file=folder/f'{idx:03d}-{i}.png'
                if image_file.exists():same(digest(image_file.read_bytes()),digest(image))
                else:image_file.write_bytes(image)
            try:decision,detail=transact(key,client,folder,history,frame,images,policy)
            except BadOutput:
                stop='invalid_model_output'
                break
            history.append(decision)
            low=env.readings(s)['xyz_mm']
            start=n
            gen=arm.execute(s,decision['action'])
            cmd=next(gen,None)
            controls=[]
            while cmd is not None and n<limit and not done:
                if cmd.shape!=(7,) or not np.isfinite(cmd).all() or max(abs(cmd))>1.000001:
                    raise RuntimeError('bad control')
                controls.append(cmd.tolist())
                s,done=env.step(world,cmd)
                s=c.rig.normalize(s)
                n+=1
                pos=env.readings(s)['xyz_mm']
                if pos[2]<low[2]:low=pos
                try:cmd=gen.send(s)
                except StopIteration:break
            if n==start:raise RuntimeError('controller did not advance')
            stroke=dict(low_xyz_mm=low,lift_mm=pos[2]-low[2])
            trace=dict(start=start,end=n,action=decision['action'],input=detail,controls=controls,
                       after=env.readings(s),stroke=stroke,terminal=done)
            path=folder/f'turn-{idx:03d}.json'
            if path.exists():same(read(path),trace)
            else:save(path,trace)
            print(policy,n,decision['action']['skill'],done,flush=True)
        if done:stop='official_success'
        client.send(dict(end=True))
        if client.p.wait(10)!=0:raise RuntimeError('unclean client exit')
        calls=[read(p) for p in folder.glob('[0-9]*-*.json')]
        usage={k:sum(r['usage'].get(k,0) for r in calls) for k in
               ('prompt_cache_hit_tokens','prompt_cache_miss_tokens','completion_tokens','prompt_tokens','total_tokens')}
        if usage['prompt_cache_hit_tokens']+usage['prompt_cache_miss_tokens']!=usage['prompt_tokens']:
            raise RuntimeError('unexpected billing schema')
        result=dict(**case,policy=policy,initial=first,steps=n,success=bool(done),stop=stop,calls=len(calls),
                    api_ms=sum(r['api_ms'] for r in calls),usage=usage,turns=len(history))
        save(folder/'result.json',result)
        return result
    finally:
        if client:client.close()
        world.close()

def totals(rows):
    out={}
    for p in ('rua','bare'):
        out[p]={}
        for name in ('four','libero_90',*list(suites.SUITES)[:4]):
            these=[r for r in rows if r['policy']==p and
                   ((r['suite']!='libero_90') if name=='four' else r['suite']==name)]
            out[p][name]=dict(success=sum(int(r['success']) for r in these),finished=len(these),
                 target=2000 if name=='four' else suites.SUITES[name][0]*50,
                 invalid=sum(r['stop']=='invalid_model_output' for r in these),
                 calls=sum(r['calls'] for r in these),tokens=sum(r['usage']['total_tokens'] for r in these))
    return out

def run(root,key,reserve,preflight):
    env.configure()
    pin=c.verify()
    inventory=suites.inventory()
    cases=schedule()
    profiles={p: c.bundle(p) for p in c.rig.PROFILES}
    mounts={(case['suite'],case['task_index']):calibration(case) for case in cases if case['init_index']==0}
    proto=dict(rua=pin,source_hash=digest(canonical(c.sources()).encode()),
        evaluator={f:digest((Path(__file__).parent/f).read_bytes().replace(b'\r\n',b'\n')) for f in
               ('full.py','env.py','jail.py','suites.py','contestant.py','provider.py')},
        suites=suites.SUITES,inputs=inventory['input_sha256'],libero=env.PIN,resolution=256,settle=10,
        controls='Panda OSC 20Hz',settings=c.SETTINGS,attempts=3,seed=0,memory='cold',
        order=digest(canonical(cases).encode()),timeout='simulator paused during inference',
        policies=['rua','bare'],development_overlap='libero_object 0 initial state 0')
    checks=c.probe(root)
    save(root/'isolation.json',checks)
    if preflight:
        print(pin,len(cases),len(mounts),set(mounts.values()))
        return
    proto['hosted']=c.model(key)
    lock=root/'protocol.json'
    if lock.exists():same(read(lock),proto)
    else:save(lock,proto)
    save(root/'inventory.json',inventory)
    save(root/'schedule.json',cases)
    results=[]
    for i,case in enumerate(cases):
        parent=root/'pairs'/f'{i:04d}'
        initial=None
        profile=mounts[case['suite'],case['task_index']]
        for policy in (('rua','bare') if i%2==0 else ('bare','rua')):
            folder=parent/policy
            target=folder/'result.json'
            if target.exists():
                r=read(target)
                same({k:r[k] for k in case},case)
                same(r['policy'],policy)
                if initial is not None:same(r['initial'],initial)
            else:
                if initial is None or not results or i%5==0:
                    funds=c.balance(key)
                if (root/'PAUSE').exists() or funds<=reserve+.25 or shutil.disk_usage(root).free<4*1024**3:
                    save(root/'status.json',dict(state='paused',finished=len(results),total=13000,
                         balance=funds,reason='operator, funds or disk guard',summary=totals(results)))
                    return
                save(root/'status.json',dict(state='running',finished=len(results),total=13000,
                     current=case,policy=policy,balance=funds,summary=totals(results)))
                print('START',i,policy,case,flush=True)
                r=episode(key,case,policy,folder,profiles[profile],profile,initial)
                print('RESULT',canonical(r),flush=True)
            initial=r['initial']
            results.append(r)
        if i%5==0 or not (root/'pairs'/f'{i+1:04d}').exists():
            save(root/'progress.json',dict(finished=len(results),total=13000,summary=totals(results)))
    save(root/'status.json',dict(state='complete',finished=len(results),total=13000,summary=totals(results)))

def main():
    p=argparse.ArgumentParser()
    p.add_argument('root',type=Path)
    p.add_argument('--reserve',type=float,default=5.)
    p.add_argument('--preflight',action='store_true')
    args=p.parse_args()
    root=args.root.resolve()
    if root.drive.upper()!='D:' or args.reserve<0:raise ValueError('D drive required and nonnegative reserve')
    root.mkdir(exist_ok=True,parents=True)
    import msvcrt
    with (root/'run.lock').open('ab') as handle:
        handle.seek(0)
        msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
        key=None if args.preflight else token_input()
        try:run(root,key,args.reserve,args.preflight)
        except BaseException as exc:
            if not args.preflight:
                status=read(root/'status.json') if (root/'status.json').exists() else {}
                status.update(state='interrupted',error=type(exc).__name__)
                if 'DeepSeek HTTP ' in str(exc):status['error']=str(exc)
                save(root/'status.json',status)
            raise

if __name__=='__main__':main()
