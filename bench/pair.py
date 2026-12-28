"""Isolated 4-episode RGB pilot. No demos, target metadata or operator input."""
from pathlib import Path
import argparse,json,time
import numpy as np
from . import env, jail, protocol, reason, recovery, rgb, visual_api
from .arm import Arm
from .provider import digest,canonical,token_input
from .run import BUDGET,write,append,require_same,record

PAIRS=("clean-rua","clean-bare","diagnostic-rua","diagnostic-bare")

def view(s,task,seq,n,stroke=None):
    aux,images=rgb.observe(s)
    d=dict(**env.readings(s),instruction=task,remaining=env.LIMIT-n,
           images=[digest(im) for im in images],**aux)
    if stroke is not None:d["stroke"]=stroke
    return dict(seq=seq,data=d),images

def motion(low,s):
    return {"low_xyz_mm":low,"lift_mm":env.readings(s)["xyz_mm"][2]-low[2]}

def validate(stage,raw,choices):
    if stage=="direct":return protocol.interpret(raw)
    if stage=="proposal":return reason.candidates(raw)
    if stage=="selection":return reason.choose(raw,choices)
    raise ValueError("stage")

def decide(key,case,client,frame,images,rua,history):
    idx=frame["seq"]
    src=case/"input"/f"{idx:02d}"
    request=reason.public(history,frame,rua)
    for i,img in enumerate(images):Path(f"{src}-{i}.png").write_bytes(img)
    write(src.with_suffix(".json"),request)
    client.send(frame)
    calls=[]
    def transact(stage,payload,options=None):
        op="ask" if stage=="direct" else stage
        require_same(client.recv(timeout=20),dict(op=op,**payload))
        for repair in (False,True):
            call=visual_api.query(key,stage,payload,images,repair)
            append(case/"requests.jsonl",dict(seq=idx,**call))
            calls.append(call)
            try:
                value=validate(stage,call["raw"],options)
                break
            except (TypeError,ValueError,KeyError):
                if repair:raise
        client.send(dict(raw=call["raw"]))
        return value
    audit={}
    if rua:
        options=transact("proposal",request)
        proposed=protocol.parse(calls[-1]["raw"])["options"]
        compared=reason.review(history,frame,options)
        final=dict(**request,proposed=proposed,comparison=compared)
        write(Path(f"{src}-selection.json"),final)
        selected=transact("selection",final,options)
        act=options[selected]
        audit.update(deliberation=dict(**compared,selected=selected),proposed=proposed,memory=request["memory"])
    else:
        act=transact("direct",request)
        options=[act]
    require_same(client.recv(),dict(op="act",action=act))
    choice=calls[-1]
    why=protocol.parse(choice["raw"]).get("reason","")
    metrics=dict(usage={t:sum(c["usage"][t] for c in calls) for t in
                  ("total_tokens","completion_tokens","prompt_tokens")},
                 api_ms=sum(c["api_ms"] for c in calls),call_count=len(calls),
                 model=choice["model"],raw=choice["raw"],reason=why,
                 request_sha256=[c["request_sha256"] for c in calls])
    return dict(action=act,**metrics,**audit),dict(frame=frame,action=act,options=options)

def rollout(key,case,name):
    rua=name.endswith("-rua")
    diagnostic=name.startswith("diagnostic")
    case.mkdir()
    for sub in ("frames","wrist","input"):(case/sub).mkdir()
    world,task,s=env.start(768)
    client=None
    try:
        client=jail.Jail(jail.pack(),case/"stderr.log")
        client.send(dict(policy="rua" if rua else "bare",budget=BUDGET+1))
        require_same(client.recv(),dict(listening=True))
        history=[]
        arm=Arm()
        n=0
        done=inhibited=False
        stroke=None
        record(case,s,n)
        initial=digest(b"".join(im.tobytes() for im in s["images"])+canonical(env.readings(s)).encode())
        for seq in range(BUDGET):
            if n>=env.LIMIT or done:break
            t=time.monotonic()
            frame,images=view(s,task,seq,n,stroke)
            ans,h=decide(key,case,client,frame,images,rua,history)
            elapsed=round((time.monotonic()-t)*1000)
            a=ans["action"]
            print(name,seq,n,a,ans["reason"],flush=True)
            history.append(h)
            begin=n
            before=env.readings(s)
            low=before["xyz_mm"]
            inhibit=diagnostic and not inhibited and a["skill"]=="grasp"
            gen=arm.execute(s,a)
            cmd=next(gen,None)
            while cmd is not None and n<env.LIMIT and not done:
                applied=cmd.copy()
                if inhibit and cmd[-1]>0:
                    applied[-1]=-1
                    inhibited=True
                s,done=env.step(world,applied)
                n+=1
                reading=env.readings(s)
                if reading["xyz_mm"][2]<low[2]:low=reading["xyz_mm"]
                record(case,s,n)
                append(case/"osc.jsonl",dict(seq=seq,n=n,requested=cmd.tolist(),applied=applied.tolist(),
                                            reading=reading,done=done))
                try:cmd=gen.send(s)
                except StopIteration:break
            stroke=motion(low,s)
            append(case/"decisions.jsonl",dict(seq=seq,start=begin,end=n,elapsed_ms=elapsed,
                      before=before,after=env.readings(s),stroke=stroke,**ans))
            print("step",n,env.readings(s)["opening_mm"],"mm",done,flush=True)
        client.send({"end":True})
        if client.p.wait(timeout=10)!=0:raise RuntimeError("guest failed to exit cleanly")
        # Never feed the terminal observation, score, or a previous run back to an agent.
        if rua:
            last,_=view(s,task,len(history),n,stroke)
            write(case/"bank.json",dict(visible_before_last=history[-1]["frame"]["seq"],
                entries=recovery.export_bank(history,last),summary=recovery.prepare(history,last),
                scope="Offline sensor-prefix audit through last action. Never imported."))
        result=dict(policy="rua" if rua else "bare",task=task,hz=env.HZ,steps=n,init_index=0,seed=0,success=done,
                    condition="diagnostic" if diagnostic else "clean",inhibition_applied=inhibited,
                    suite="libero_object",task_index=0,pin=env.PIN,initial=initial,settle=env.SETTLE,
                    calls=len(history),stop="official" if done else ("steps" if n>=env.LIMIT else "calls"))
        write(case/"result.json",result)
        print("FINISHED",name,n,done,flush=True)
        return result
    except Exception as e:
        write(case/"aborted.json",dict(error=type(e).__name__,status="unscored"))
        raise
    finally:
        if client:client.close()
        world.close()

def main():
    p=argparse.ArgumentParser()
    p.add_argument("root",type=Path)
    args=p.parse_args()
    root=args.root
    root.mkdir(exist_ok=False)
    key=token_input()
    write(root/"isolation.json",jail.probe(root))
    write(root/"protocol.json",dict(settings=visual_api.SETTINGS,prompts=visual_api.PROMPTS,
          budget=BUDGET,steps=env.LIMIT,hz=env.HZ,order=PAIRS,initial_memory="empty",resolution=768,
          code={f.name:digest(f.read_bytes()) for f in Path(__file__).parent.glob("*.py")}))
    results=[]
    for name in PAIRS:
        result=rollout(key,root/name,name)
        if results:require_same(results[0]["initial"],result["initial"])
        results.append(result)
        write(root/"summary.json",results)
if __name__=="__main__":main()
