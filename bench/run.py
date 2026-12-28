"""One fixed held-in pilot only. Host owns reset, scoring, audit, and recording."""
import argparse,json,time,sys
from pathlib import Path
from PIL import Image
from . import guest,jail,env,vision,provider
from .arm import Arm
from .provider import canonical,digest

BUDGET=12
def write(path,record):
    path.write_text(canonical(record)+"\n",encoding="utf8")

def append(path,record):
    with path.open("a",encoding="utf8") as out:out.write(canonical(record)+"\n")

def require_same(a,b):
    if canonical(a)!=canonical(b):raise ValueError("guest traffic rejected")

def view(s,task,idx,remaining):
    boxes=vision.regions(s["images"][0])
    frames=[vision.render(s["images"][0],boxes),vision.render(s["images"][1])]
    data=dict(**env.readings(s),instruction=task,remaining=remaining,regions=boxes,
              images=[digest(im) for im in frames])
    return dict(seq=idx,data=data),frames

def record(folder,s,n):
    for name,im in zip(("frames","wrist"),s["images"]):
        Image.fromarray(im).save(folder/name/f"{n:05d}.jpg",quality=97,subsampling=0)

def operator(folder,idx):
    """Development console. Never counted as an evaluated model."""
    from .protocol import interpret,parse
    file=folder/"input"/f"{idx:02d}.operator"
    print("Awaiting one JSON action via",file,flush=True)
    deadline=time.monotonic()+600
    while time.monotonic()<deadline:
        if file.is_file():
            raw=file.read_text(encoding="utf-8-sig").strip()
            return dict(raw=raw,model="operator",action=interpret(raw),reason=parse(raw).get("reason",""))
        time.sleep(.25)
    raise TimeoutError("no operator input")

def decide(key,folder,client,frame,images,policy,history):
    idx=frame["seq"]
    expected=dict(op="ask",view=frame,history=history[-2:])
    if policy in ("rua","operator"):expected["memory"]=guest.memory(history,frame)
    client.send(frame)
    require_same(client.recv(),expected)
    expected.pop("op")
    for i,im in enumerate(images):(folder/"input"/f"{idx:02d}-{i}.png").write_bytes(im)
    write(folder/"input"/f"{idx:02d}.json",expected)
    answer=operator(folder,idx) if policy=="operator" else provider.query(key,expected,images)
    client.send(dict(raw=answer["raw"]))
    require_same(client.recv(),dict(op="act",action=answer["action"]))
    return answer

def rollout(key,folder,policy,drop):
    folder.mkdir()
    for sub in ("frames","wrist","input"):(folder/sub).mkdir()
    world,task,s=env.start()
    try:
        client=jail.Jail(jail.pack(),folder/"stderr.log")
        try:
            client.send(dict(policy="rua" if policy=="operator" else policy,budget=BUDGET+1))
            require_same(client.recv(),dict(listening=True))
            history=[]
            arm=Arm()
            n=0
            success=False
            dropped=False
            record(folder,s,n)
            initial=digest(b"".join(im.tobytes() for im in s["images"])+canonical(env.readings(s)).encode())
            for idx in range(BUDGET):
                if n>=env.LIMIT or success:break
                clock=time.monotonic()
                frame,imgs=view(s,task,idx,env.LIMIT-n)
                ans=decide(key,folder,client,frame,imgs,policy,history)
                elapsed=round((time.monotonic()-clock)*1000)
                action=ans["action"]
                print(folder.name,idx,n,ans["model"],ans.get("api_ms"),action,ans["reason"],flush=True)
                history.append(dict(frame=frame,action=action))
                begin=n
                before=env.readings(s)
                inhibit=drop and not dropped and action["skill"]=="grasp"
                skill=arm.execute(s,action)
                cmd=next(skill,None)
                while cmd is not None and n<env.LIMIT and not success:
                    applied=cmd.copy()
                    if inhibit and cmd[-1]>0:
                        applied[-1]=-1
                        dropped=True
                    s,success=env.step(world,applied)
                    n+=1
                    record(folder,s,n)
                    append(folder/"osc.jsonl",dict(seq=idx,n=n,requested=cmd.tolist(),applied=applied.tolist(),
                        reading=env.readings(s),done=success))
                    try:cmd=skill.send(s)
                    except StopIteration:break
                row=dict(seq=idx,start=begin,end=n,elapsed_ms=elapsed,before=before,after=env.readings(s),
                         **ans)
                append(folder/"decisions.jsonl",row)
                print(" ->",n,row["after"],"official",success,flush=True)
            client.send({"end":True})
            if client.p.wait(timeout=8)!=0:raise RuntimeError("unclean guest exit")
        finally:client.close()
        report=dict(policy=policy,task=task,hz=env.HZ,steps=n,init_index=0,seed=0,success=success,
                    condition="diagnostic" if drop else "clean",inhibition_applied=dropped,
                    suite="libero_object",task_index=0,pin=env.PIN,initial=initial,settle=env.SETTLE,
                    calls=len(history),stop="official" if success else ("steps" if n>=env.LIMIT else "calls"))
        write(folder/"result.json",report)
        print("FINISHED",folder.name,n,success,flush=True)
        return report
    except Exception as exc:
        write(folder/"aborted.json",dict(error=type(exc).__name__,status="unscored"))
        raise
    finally:world.close()

def main():
    p=argparse.ArgumentParser()
    p.add_argument("output",type=Path)
    p.add_argument("--condition",choices=["clean","diagnostic","both"],default="clean")
    p.add_argument("--operator",action="store_true",help="Local engineering mode only. Does not run DeepSeek.")
    args=p.parse_args()
    root=args.output
    root.mkdir(exist_ok=False)
    key=None if args.operator else provider.token_input()
    write(root/"isolation.json",jail.probe(root))
    write(root/"protocol.json",dict(settings=None if args.operator else provider.OPTIONS,
          system=None if args.operator else provider.SYSTEM,operator=args.operator,
          budget=BUDGET,steps=env.LIMIT,condition=args.condition,
          code={f.name:digest(f.read_bytes()) for f in Path(__file__).parent.glob("*.py")}))
    results=[]
    for condition in (["clean","diagnostic"] if args.condition=="both" else [args.condition]):
        for policy in (["operator"] if args.operator else ["rua","bare"]):
            row=rollout(key,root/f"{condition}-{policy}",policy,condition=="diagnostic")
            if results:require_same(results[0]["initial"],row["initial"])
            results.append(row)
            write(root/"summary.json",results)

if __name__=="__main__":main()
