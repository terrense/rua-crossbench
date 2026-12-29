"""Local paired diagnostic. The guest can only consume the public observation protocol."""
import argparse
import base64
import json
import random
import shutil
import time
import urllib.request
from pathlib import Path
import numpy as np
from . import contestant as c, jail, env, suites
from .full import calibration, public, same, save, fingerprint, read
from .provider import NoRedirect, digest, canonical
from agent_harness.manipulation import grounding, semantic

MODEL = 'qwen35-local'
ENDPOINT = 'http://127.0.0.1:18089/v1/chat/completions'
SEED = 1228
INIT = sorted(random.Random(SEED).sample(range(1,50),3))
MAX_DECISIONS=8

def plan():
    """One predetermined initial condition. Never enqueue another task."""
    start=INIT[0]
    suite='libero_object'
    for fault in ('clean','miss'):
        for policy in ('bare','rua'):
            name=f'soup-{start:02d}-{fault}-{policy}'
            yield dict(name=name,task='soup',policy=policy,condition=fault,init=start,
                       case=dict(suite=suite,task_index=0,init_index=start,limit=suites.SUITES[suite][1]))

def ask(system,context,schema,images,log):
    body=[dict(type='image_url',image_url=dict(url='data:image/png;base64,'+base64.b64encode(im).decode())) for im in images]
    body.append(dict(type='text',text=canonical(context)))
    packet=dict(model=MODEL,messages=[dict(role='system',content=system),dict(role='user',content=body)],
                temperature=0,max_tokens=85,stream=False,seed=0,chat_template_kwargs=dict(enable_thinking=False),
                response_format=dict(type='json_schema',json_schema=dict(name='choice',strict=True,schema=schema)))
    start=time.monotonic()
    wire=canonical(packet).encode()
    req=urllib.request.Request(ENDPOINT,data=wire,headers={'Content-Type':'application/json'})
    with urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect).open(req,timeout=200) as stream:
        result=json.load(stream)
    if result['model']!=MODEL: raise RuntimeError('unexpected local model')
    reply=result['choices'][0]['message']['content']
    entry=dict(model=MODEL,context=context,system=system,schema=schema,images=[digest(b) for b in images],
               packet_sha256=digest(wire),reply=reply,usage=result['usage'],ms=round(1000*(time.monotonic()-start)))
    save(log,entry)
    return reply,entry['ms']

class Boundary:
    DATA=set("xyz_mm quat_xyzw_1e4 opening_mm instruction remaining images hand_pixels carried regions stroke execution language matches identity".split())
    @classmethod
    def check(cls,frame,images):
        if set(frame)!={'seq','data'} or set(frame['data'])-cls.DATA: raise ValueError('non-public fields')
        d=frame['data']
        if len(images)!=3 or d["images"]!=[digest(x) for x in images]:raise ValueError('image binding')
        # Fail closed on extra nested records, including renamed private fields.
        keys = {
            "": cls.DATA,
            ".regions[]": set(("id u v width_px height_px width_mm xyz_mm z_hint_mm kind split "
                "center_span_exceeds_jaw edge_hypotheses surface grasp_mode grasp_xyz_mm "
                "stereo_confidence stereo_matches stereo_top_mm grasp_hypotheses prior_region unmatched_number").split()),
            ".regions[].grasp_hypotheses[]": {"u", "v", "height", "yaw"},
            ".regions[].edge_hypotheses[]": {"u", "v", "height", "yaw"},
            ".regions[].surface": {"u", "v", "height", "clearance"},
            ".execution": set(("skill status stage steps estimated_steps actual_mm target_mm error_mm "
                "opening_mm orientation_error_mrad grip_changed retreat_mm settling_steps "
                "transport_gap_lost correction_mm").split()),
            ".language": {"subject","destination"},
            ".matches": {"subject","destination"},
            ".stroke": {"lift_mm","low_xyz_mm"},
            ".identity": set(("status gap_mm front_color held_text_milli similarity_milli source_change "
               "source_text_milli wrist_change wrist_color").split()),
        }
        for role in ("subject","destination"):
            prefix=".matches."+role
            keys[prefix]={"best_id","margin_milli","ranking","status"}
            keys[prefix+".ranking[]"]={"id","score_milli"}
        def walk(x,path=""):
            if type(x) is dict:
                if path not in keys or set(x)-keys[path]:
                    raise ValueError("non-public field at "+path)
                for k,v in x.items():
                    walk(v,path+"."+k)
            elif type(x) is list:
                for y in x:
                    walk(y,path+"[]")
            elif type(x) not in (str,int,bool,type(None)):
                raise ValueError("not a sensor value")
        walk(d)


def choose(client,policy,history,frame,images,folder):
    Boundary.check(frame,images)
    if policy not in ("bare", *c.recovery.VARIANTS):
        raise ValueError("unknown policy")
    request=c.reason.public(history,frame,policy!='bare',variant=policy)
    client.send(frame)
    details=dict(ms=0,alternatives=[])
    def call(stage,payload):
        same(client.recv(25),dict(op='ask' if stage=='direct' else stage,**payload))
        spec=grounding.prepare(stage,payload)
        if stage=="selection":
            exclusions={}
            grounding.actions(payload,rejected=exclusions)
            details["filtered_actions"]=exclusions
            details["basis_seq"]=payload["view"]["seq"]
            comparison=payload["comparison"]
            details["counterfactual"]=({k:comparison[k] for k in ("state_hash","baseline")}
                                        if comparison is not None else None)
            details["evaluated"]=spec[1].get("estimates",[])
            details["memory_trace"]=c.recovery.trace(history,frame,policy)
            if (policy=="nocf") != (comparison is None):
                raise ValueError("counterfactual isolation failed")
            if policy=="nomem" and (payload["memory"]["bank_size"] or payload["memory"]["recalled"]):
                raise ValueError("memory isolation failed")
            details['visual_candidate']=spec[1].get('visual_candidate')
            details['memory']={k:payload['memory'][k] for k in ('bank_size','accepted','suspect','recalled')}
        token,ms=ask(*spec,images,folder/f"{frame['seq']:02d}-{stage}.json")
        details['ms']+=ms
        raw=grounding.expand(stage,payload,token)
        msg=json.loads(token)
        if stage=='proposal':
            details['alternatives']=[msg['first'],msg['second']]
        else:
            details['choice']=msg['first']
        client.send(dict(raw=raw))
        return raw
    if policy!='bare':
        act,options=c.reason.deliberate(request,history,frame,call,variant=policy)
    else:
        act=c.protocol.interpret(call('direct',request))
        options=[act]
    same(client.recv(),dict(op='act',action=act))
    return dict(action=act,options=options,frame=frame,**details)

def record(fd,sensors):
    for im in sensors["images"]:
        if im.shape!=(256,256,3) or im.dtype!=np.uint8:raise ValueError("frame")
        fd.write(im.tobytes())

class FirstMiss:
    """Only the scorer can modify commands. A failed approach is not an injection."""
    def __init__(self,enabled):
        self.pending=enabled
        self.turn=None
    def apply(self,command,seq,action,receipt):
        if command.shape!=(7,) or not np.isfinite(command).all() or max(abs(command))>1.000001:
            raise RuntimeError('invalid control')
        sent=command.copy()
        if action['skill'] in ('grasp','close') and receipt['stage']=='close' and command[6]>0:
            if self.pending:
                self.turn,self.pending=seq,False
            if self.turn==seq:
                sent[6]=-1.
        return sent

def run(spec,folder,engine,*,profile=None,reset=suites.start,advance=env.step,decisions=MAX_DECISIONS):
    case=spec["case"]
    policy=spec["policy"]
    if profile is None: profile=calibration(case)
    c.rig.configure(profile)
    w,task,raw=reset(case)
    client=None
    first=fingerprint(raw)
    sensor=c.rig.normalize(raw)
    arm=c.Arm()
    fault=FirstMiss(spec['condition']=='miss')
    history=[]
    stroke=None
    n=0
    limit=case['limit']
    done=False
    stop="horizon"
    inference=0
    try:
        phrases={}
        if policy!='bare':
            reply,ms=ask(*grounding.language_request(task),[],folder/'mentions.json')
            phrases=grounding.queries(task,reply)
            inference+=ms
            print("phrases",phrases,flush=True)
        observer=grounding.Observer(engine if policy!='bare' else None,phrases)
        client=jail.Jail(c.bundle(profile),folder/'guest.err')
        client.send(dict(policy=policy,budget=limit+1))
        same(client.recv(),dict(listening=True))
        with (folder/'frames.rgb').open('wb') as movie:
            record(movie,sensor)
            while n<limit and not done:
                # Both policies stop with less than two ticks for distinct observation options.
                if limit-n<2:
                    stop="budget"
                    break
                seq=len(history)
                frame,images=public(sensor,task,seq,limit-n,stroke)
                if seq:frame["data"]["execution"]=arm.receipt()
                observer.enrich(sensor,frame["data"])
                for j,b in enumerate(images):(folder/f'{seq:02d}-{j}.png').write_bytes(b)
                row=choose(client,policy,history,frame,images,folder)
                inference+=row["ms"]
                observer.remember(sensor,frame["data"],row['action'])
                history.append(row)
                g=arm.execute(sensor,row['action'],remaining=limit-n)
                cmd=next(g)
                low=env.readings(sensor)['xyz_mm']
                start=n
                controls=[]
                changes=0
                while n<limit:
                    sent=fault.apply(cmd,seq,row["action"],arm.receipt())
                    changes+=int(cmd[6]!=sent[6])
                    controls.append([cmd.tolist(),sent.tolist()])
                    raw,done=advance(w,sent)
                    sensor=c.rig.normalize(raw)
                    record(movie,sensor)
                    n+=1
                    xyz=env.readings(sensor)['xyz_mm']
                    if xyz[2]<low[2]:low=xyz
                    if done:break
                    try:cmd=g.send(sensor)
                    except StopIteration:break
                stroke=dict(low_xyz_mm=low,lift_mm=xyz[2]-low[2])
                rec=arm.receipt()
                if done:
                    stop="predicate"
                    rec=dict(status='interrupted_by_predicate',stage=rec['stage'],steps=n-start,**env.readings(sensor))
                save(folder/f'turn-{seq:02d}.json',dict(**row,start=start,end=n,execution=rec,injected_steps=changes,
                    controls=controls,after=env.readings(sensor),terminal=bool(done)))
                print(spec["name"],seq,n,row["choice"],rec["status"],changes,flush=True)
                if not done and n<limit and seq+1>=decisions:
                    stop="decision_limit"
                    break
        client.send(dict(end=True))
        if client.p.wait(timeout=15)!=0:raise RuntimeError("guest error")
        res=dict(**spec,steps=n,turns=len(history),initial=first,stop=stop,success=bool(done),
                 injected=fault.turn is not None,miss_turn=fault.turn,inference_ms=inference,leaderboard=False)
        save(folder/'result.json',res)
        return res
    finally:
        if client:client.close()
        w.close()

def main():
    p=argparse.ArgumentParser()
    p.add_argument('root',type=Path)
    p.add_argument('models',type=Path)
    p.add_argument('--count',type=int,default=4)
    a=p.parse_args()
    if a.root.resolve().drive.upper()!='D:' or not 1<=a.count<=4:raise ValueError("development scope")
    if c.git('status','--porcelain','--','agent_harness','training'):raise RuntimeError('dirty policy')
    # Equivalent mount, PID, UID and syscall isolation on the working WSL runtime.
    jail.DISTRO="Ubuntu-22.04"
    jail.LAUNCH=jail.LAUNCH.replace("python3.12","python3.10")
    env.configure()
    a.root.mkdir(parents=True,exist_ok=True)
    cases=list(plan())
    meta=dict(guest="Ubuntu-22.04/python3.10",rua=c.git('rev-parse','HEAD'),policy_hash=digest(canonical(c.sources()).encode()),
              evaluator={k:digest(Path(__file__).with_name(k).read_bytes()) for k in
                         ('paired_local.py','jail.py','contestant.py','full.py','env.py','suites.py','provider.py')},
              seed=SEED,episodes=cases,libero=env.PIN,model=MODEL,clip=semantic.FILES,
              hz=env.HZ,limit=MAX_DECISIONS,official=False)
    manifest=a.root/'manifest.json'
    if manifest.exists():same(read(manifest),meta)
    else:save(manifest,meta)
    save(a.root/'isolation.json',c.probe(a.root))
    print('Isolation probes passed',flush=True)
    engine=semantic.Semantic(a.models)
    known={}
    for job in cases[:a.count]:
        if shutil.disk_usage('C:/').free<2*1024**3 or shutil.disk_usage(a.root).free<8*1024**3:
            raise OSError("disk guard")
        d=a.root/job['name']
        if (d/'result.json').exists():
            result=read(d/'result.json')
        else:
            if d.exists():
                d.rename(d.with_name(d.name+'-interrupted-'+str(time.time_ns())))
            d.mkdir()
            print("START",job["name"],time.strftime("%Y-%m-%dT%H:%M:%S%z"),flush=True)
            tic=time.monotonic()
            result=run(job,d,engine)
            save(d/'runtime.json',dict(elapsed_seconds=round(time.monotonic()-tic,3)))
        key=job["task"],job["init"]
        same(known.setdefault(key,result["initial"]),result["initial"])
        print("END",result['name'],result['success'],result['stop'],flush=True)

if __name__=='__main__':main()
