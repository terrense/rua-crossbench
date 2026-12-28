"""Replay the public actions from the four evaluation logs; never contact an API."""
from pathlib import Path
import argparse,json
import numpy as np
from bench import env, pair, reason, recovery, protocol
from bench.arm import Arm
from bench.provider import canonical,digest
from bench.run import require_same as same

def read(path):
    return json.loads(path.read_text(encoding="utf8"))
def lines(path):
    return [json.loads(s) for s in path.read_text(encoding="utf8").splitlines()]

def replay(folder):
    result=read(folder/"result.json")
    decisions=lines(folder/"decisions.jsonl")
    actions=lines(folder/"osc.jsonl")
    rua=folder.name.endswith("-rua")
    diag=folder.name.startswith("diagnostic")
    arm=Arm()
    sim,task,s=env.start(768)
    try:
        same(digest(b"".join(im.tobytes() for im in s["images"])+canonical(env.readings(s)).encode()),
             result["initial"])
        same(task,result["task"])
        n=0
        done=blocked=False
        stroke=None
        history=[]
        for i,d in enumerate(decisions):
            if n>=env.LIMIT or done or i>=pair.BUDGET:raise ValueError("late decision")
            same(i,d["seq"])
            same(n,d["start"])
            frame,imgs=pair.view(s,task,i,n,stroke)
            same(reason.public(history,frame,rua),read(folder/"input"/f"{i:02d}.json"))
            for j,img in enumerate(imgs):
                if img!=(folder/"input"/f"{i:02d}-{j}.png").read_bytes():
                    raise ValueError(f"RGB differs at {i}-{j}")
            if rua:
                options=reason.candidates(canonical(dict(options=d["proposed"])))
                sel=reason.choose(d["raw"],options)
                same(dict(**reason.review(history,frame,options),selected=sel),d["deliberation"])
                action=options[sel]
            else:
                action=protocol.interpret(d["raw"])
                options=[action]
            same(action,d["action"])
            history.append(dict(frame=frame,action=action,options=options))
            same(d["before"],env.readings(s))
            low=d["before"]["xyz_mm"]
            inhibit=diag and not blocked and action["skill"]=="grasp"
            gen=arm.execute(s,action)
            cmd=next(gen,None)
            while cmd is not None and n<env.LIMIT and not done:
                row=actions[n]
                same([i,n+1],[row["seq"],row["n"]])
                np.testing.assert_allclose(cmd,row["requested"],atol=1e-10,rtol=0)
                applied=cmd.copy()
                if inhibit and cmd[-1]>0:
                    applied[-1]=-1
                    blocked=True
                np.testing.assert_allclose(applied,row["applied"],atol=1e-10,rtol=0)
                s,done=env.step(sim,applied)
                n+=1
                r=env.readings(s)
                same(r,row["reading"])
                same(done,row["done"])
                if r["xyz_mm"][2]<low[2]:low=r["xyz_mm"]
                try:cmd=gen.send(s)
                except StopIteration:break
            stroke=pair.motion(low,s)
            same(stroke,d["stroke"])
            same(d["end"],n)
            same(env.readings(s),d["after"])
        if rua:
            last,_=pair.view(s,task,len(history),n,stroke)
            bank=read(folder/"bank.json")
            same(recovery.export_bank(history,last),bank["entries"])
            same(recovery.prepare(history,last),bank["summary"])
        if not (done or n==env.LIMIT or len(history)==pair.BUDGET):
            raise ValueError("premature termination")
        same([blocked,n,done,len(history),n],
             [result["inhibition_applied"],result["steps"],result["success"],result["calls"],len(actions)])
        print("REPLAY OK",folder.name,n,"controls",len(history),"decisions","success",done,flush=True)
    finally:sim.close()

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("episodes",type=Path,nargs="+")
    for folder in p.parse_args().episodes:replay(folder)
