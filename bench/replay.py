"""Offline audit using fresh LIBERO. Does not load a checkpoint or call a model."""
from pathlib import Path
import json, argparse
import numpy as np
from . import env,guest
from .arm import Arm
from .protocol import interpret,parse
from .provider import digest,canonical
from .run import view,require_same,BUDGET

def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))

def lines(path):
    return [json.loads(s) for s in path.read_text(encoding="utf-8-sig").splitlines()]

def check(ok,reason):
    if not ok:raise ValueError(reason)

def audit(folder):
    result=load(folder/"result.json")
    decisions=lines(folder/"decisions.jsonl")
    commands=lines(folder/"osc.jsonl")
    policy=result["policy"]
    diagnostic=result["condition"]=="diagnostic"
    check(policy in ("operator","rua","bare") and result["condition"] in ("clean","diagnostic"),"arm")
    check(0<len(decisions)<=BUDGET and len(decisions)==result["calls"],"decision budget")
    check(len(commands)<=env.LIMIT and len(commands)==result["steps"],"step budget")
    check(result["pin"]==env.PIN and result["init_index"]==result["task_index"]==result["seed"]==0
          and result["suite"]=="libero_object" and result["hz"]==env.HZ and result["settle"]==env.SETTLE,"protocol")
    sim,lang,s=env.start()
    try:
        check(result["task"]==lang,"language")
        check(digest(b"".join(im.tobytes() for im in s["images"])+canonical(env.readings(s)).encode())
              ==result["initial"],"initial observation")
        arm=Arm()
        n=0
        done=dropped=False
        history=[]
        for i,d in enumerate(decisions):
            check(not done and n<env.LIMIT and d["seq"]==i and d["start"]==n,"boundary")
            require_same(env.readings(s),d["before"])
            frame,images=view(s,lang,i,env.LIMIT-n)
            data=dict(view=frame,history=history[-2:])
            if policy!="bare":data["memory"]=guest.memory(history,frame)
            require_same(data,load(folder/"input"/f"{i:02d}.json"))
            for j,img in enumerate(images):
                path=folder/"input"/f"{i:02d}-{j}.png"
                if path.exists():check(path.read_bytes()==img,"image mismatch")
            a=interpret(d["raw"])
            require_same(a,d["action"])
            require_same(d["reason"],parse(d["raw"]).get("reason",""))
            check((policy=="operator")== (d["model"]=="operator"),"operator provenance")
            history.append(dict(frame=frame,action=a))
            suppress=diagnostic and not dropped and a["skill"]=="grasp"
            gen=arm.execute(s,a)
            command=next(gen,None)
            while command is not None and n<env.LIMIT and not done:
                step=commands[n]
                check(step["seq"]==i and step["n"]==n+1,"command sequence")
                np.testing.assert_allclose(command,step["requested"],atol=1e-10,rtol=0)
                applied=command.copy()
                if suppress and command[-1]>0:
                    applied[-1]=-1
                    dropped=True
                np.testing.assert_allclose(applied,step["applied"],atol=1e-10,rtol=0)
                s,done=env.step(sim,applied)
                require_same(env.readings(s),step["reading"])
                require_same(done,step["done"])
                n+=1
                try:command=gen.send(s)
                except StopIteration:break
            require_same(n,d["end"])
            require_same(env.readings(s),d["after"])
        check(done or n==env.LIMIT or len(history)==BUDGET,"premature end")
        require_same(dropped,result["inhibition_applied"])
        require_same(n,len(commands))
        require_same(done,result["success"])
        require_same(result["stop"],"official" if done else ("steps" if n>=env.LIMIT else "calls"))
        print("REPLAY OK",folder,n,"steps",len(history),"decisions; success",done,flush=True)
    finally:sim.close()

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("episodes",nargs="+",type=Path)
    for episode in parser.parse_args().episodes:audit(episode)
