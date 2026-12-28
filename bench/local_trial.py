"""One cold-start development episode, using local loopback only. No official scores."""
from pathlib import Path
import json, base64, argparse, time, urllib.request
from . import contestant as c, jail, env, suites
from .full import calibration,public,same,save,fingerprint
from .provider import NoRedirect,digest,canonical
from agent_harness.manipulation import compact
import numpy as np

MODEL='qwen35-local'
HOST='http://127.0.0.1:18089'
def local(stage,payload,images,folder,previous):
    if [digest(x) for x in images]!=payload['view']['data']['images']:raise ValueError("view")
    system,context,schema=compact.compact(stage,payload)
    if previous is not None:
        context['invalid_reply']=previous
        system+=' Previous reply was invalid. Follow the schema exactly.'
    body=[dict(type='image_url',image_url=dict(url='data:image/png;base64,'+base64.b64encode(im).decode()))
          for im in images]
    body.append(dict(type='text',text=canonical(context)))
    packet=dict(model=MODEL,messages=[dict(role='system',content=system),dict(role='user',content=body)],
          temperature=0,max_tokens=80,stream=False,seed=0,chat_template_kwargs=dict(enable_thinking=False),
          response_format=dict(type='json_schema',json_schema=dict(name='choice',strict=True,schema=schema)))
    start=time.monotonic()
    req=urllib.request.Request(HOST+'/v1/chat/completions',data=json.dumps(packet).encode(),
                               headers={'Content-Type':'application/json'})
    with urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect).open(req,timeout=200) as stream:
        result=json.load(stream)
    if result['model']!=MODEL: raise RuntimeError('unexpected local model')
    reply=result['choices'][0]['message']['content']
    print(stage,reply,flush=True)
    file=folder/f"{payload['view']['seq']:02d}-{stage}-{int(previous is not None)}.json"
    save(file,dict(model=MODEL,context=context,system=system,schema=schema,images=payload['view']['data']['images'],
              reply=reply,usage=result['usage'],ms=round(1000*(time.monotonic()-start))))
    return reply

class FormatStop(Exception):pass

def choose(client,policy,history,frame,images,folder):
    request=c.reason.public(history,frame,policy=='rua')
    client.send(frame)
    def ask(stage,payload):
        same(client.recv(25),dict(op='ask' if stage=='direct' else stage,**payload))
        invalid=None
        for _ in range(2):
            token=local(stage,payload,images,folder,invalid)
            try:raw=compact.expand(stage,payload,token)
            except (TypeError,ValueError,KeyError):
                invalid=token
                continue
            client.send(dict(raw=raw))
            return raw
        raise FormatStop
    if policy=='rua':
        act,options=c.reason.deliberate(request,history,frame,ask)
    else:
        act=c.protocol.interpret(ask('direct',request))
        options=[act]
    same(client.recv(),dict(op='act',action=act))
    return dict(action=act,options=options,frame=frame)

def main():
    p=argparse.ArgumentParser()
    p.add_argument('out',type=Path)
    p.add_argument('--index',required=True,type=int)
    p.add_argument('--policy',required=True,choices=['rua','bare'])
    a=p.parse_args()
    if not 0<=a.index<13:raise ValueError('previously observed development cases only')
    from .full import schedule
    case=schedule()[a.index]
    out=a.out
    if out.resolve().drive.upper() != 'D:': raise ValueError('use D drive')
    if c.git('status','--porcelain','--','agent_harness','training'):
        raise ValueError('commit the evaluated primary policy first')
    out.mkdir(exist_ok=False,parents=True)
    env.configure()
    profile=calibration(case)
    c.rig.configure(profile)
    save(out/'isolation.json',c.probe(out))
    manifest=dict(local_only=True,model=MODEL,policy=a.policy,case=case,
        driver=digest(Path(__file__).read_bytes()),protocol="development-v2",
        rua=c.git('rev-parse','HEAD'),code=digest(canonical(c.sources()).encode()),score_eligible=False)
    save(out/'manifest.json',manifest)
    w,task,s=suites.start(case)
    first=fingerprint(s)
    s=c.rig.normalize(s)
    arm=c.Arm()
    limit=case['limit']
    n=0
    done=False
    history=[]
    stroke=None
    client=None
    reason='horizon'
    budget_rejections=0
    try:
        client=jail.Jail(c.bundle(profile),out/'client.err')
        client.send(dict(policy=a.policy,budget=limit+1))
        same(client.recv(),dict(listening=True))
        while n<limit and not done:
            i=len(history)
            frame,images=public(s,task,i,limit-n,stroke)
            if i:frame['data']['execution']=arm.receipt()
            for j,img in enumerate(images):(out/f'{i:02d}-{j}.png').write_bytes(img)
            try:row=choose(client,a.policy,history,frame,images,out)
            except FormatStop:
                reason='invalid_choices'
                break
            history.append(row)
            low=env.readings(s)['xyz_mm']
            g=arm.execute(s,row['action'],remaining=limit-n)
            cmd=next(g)
            start=n
            controls=[]
            while n<limit:
                if cmd.shape!=(7,) or not np.isfinite(cmd).all() or max(abs(cmd))>1.000001:
                    raise RuntimeError('bad control')
                controls.append(cmd.tolist())
                raw,done=env.step(w,cmd)
                s=c.rig.normalize(raw)
                n+=1
                xyz=env.readings(s)['xyz_mm']
                if xyz[2]<low[2]:low=xyz
                if done:break
                try:cmd=g.send(s)
                except StopIteration:break
            stroke=dict(low_xyz_mm=low,lift_mm=xyz[2]-low[2])
            receipt=arm.receipt()
            if done:
                # The public reading is from the exact terminal tick. Do not
                # send another control or count a partial stroke as reached.
                receipt=dict(status="interrupted_by_predicate",stage=receipt["stage"],
                             skill=receipt["skill"],steps=n-start,**env.readings(s))
                from PIL import Image
                for camera,im in enumerate(s["images"]):
                    Image.fromarray(im).save(out/f'final-{camera}.png')
            save(out/f'turn-{i:02d}.json',dict(**row,execution=receipt,start=start,end=n,controls=controls))
            print(i,n,row['action'],receipt['status'],flush=True)
            if done:reason='predicate'
            # A failed task can be stopped early in development to avoid
            # expensive idle inference. No partial run is leaderboard data.
            budget_rejections=budget_rejections+1 if receipt["status"]=="insufficient_budget" else 0
            if not done and budget_rejections>=2:
                reason='development_limit'
                break
            if not done and (i>=15 or i>=2 and all(h['action']==row['action'] for h in history[-3:])
                             and receipt['status']!='reached'):
                reason='development_limit'
                break
        client.send(dict(end=True))
        if client.p.wait(timeout=15)!=0:raise RuntimeError('guest did not exit normally')
        result=dict(**manifest,steps=n,turns=len(history),initial=first,stop=reason,predicate=bool(done))
        save(out/'result.json',result)
        print(result,flush=True)
    finally:
        if client:client.close()
        w.close()
if __name__=='__main__':main()
