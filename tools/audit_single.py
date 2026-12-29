"""Offline audit. Inputs are sealed episode logs. No simulator, model call or GPU."""
import argparse
import base64
import hashlib
import json
from pathlib import Path

from bench import paired_local as p
from bench.provider import canonical, digest


def check(flag, name):
    if not flag:
        raise ValueError(name)


def sha_file(path):
    with path.open("rb") as fd:
        return hashlib.file_digest(fd, "sha256").hexdigest()


def packet(file, stage, expected, imgs):
    row = p.read(file)
    system, context, schema = expected
    p.same([row["system"],row["context"],row["schema"]], [system,context,schema])
    p.same(row["images"], [digest(im) for im in imgs])
    p.same(row["model"], p.MODEL)
    parts=[dict(type="image_url",image_url={"url":"data:image/png;base64,"+base64.b64encode(im).decode()}) for im in imgs]
    parts.append(dict(type="text",text=canonical(context)))
    body=dict(model=p.MODEL,messages=[dict(role="system",content=system),dict(role="user",content=parts)],
              temperature=0,max_tokens=85,stream=False,seed=0,chat_template_kwargs=dict(enable_thinking=False),
              response_format=dict(type="json_schema",json_schema=dict(name="choice",strict=True,schema=schema)))
    p.same(digest(canonical(body).encode()),row["packet_sha256"])
    return dict(stage=stage,context=context,reply=json.loads(row["reply"]),ms=row["ms"],packet=row["packet_sha256"])


def step(folder, row, policy, hist, t):
    frame=row['frame']
    seq=frame['seq']
    p.same(seq,len(hist))
    p.same(row['start'],t)
    p.same(row['end']-t,len(row['controls']))
    imgs=[(folder/f"{seq:02d}-{i}.png").read_bytes() for i in range(3)]
    p.Boundary.check(frame,imgs)
    variant = policy if "memory_trace" in row else None
    if policy in ("nomem","nocf") and variant is None:
        raise ValueError("missing module trace")
    req=(p.c.reason.public(hist,frame,True,variant=variant) if variant
         else p.c.reason.public(hist,frame,policy=="rua"))
    calls=[]
    def transact(stage,payload):
        log=folder/f"{seq:02d}-{stage}.json"
        calls.append(packet(log,stage,p.grounding.prepare(stage,payload),imgs))
        return p.grounding.expand(stage,payload,p.read(log)["reply"])
    if policy!="bare":
        flags={"variant":variant} if variant else {}
        act,options=p.c.reason.deliberate(req,hist,frame,transact,**flags)
        p.same(calls[0]["reply"],dict(zip(("first","second"),row["alternatives"],strict=True)))
        p.same(row['evaluated'],calls[-1]["context"].get("estimates",[]))
        rejected={}
        p.grounding.actions(req,rejected=rejected)
        p.same(row["filtered_actions"],rejected)
        p.same(row["basis_seq"],seq)
        if variant:
            p.same(row["memory_trace"],p.c.recovery.trace(hist,frame,variant))
            p.same(row["memory"],{k:req["memory"][k] for k in ("bank_size","accepted","suspect","recalled")})
        if policy=="nocf":
            check(row["counterfactual"] is None and "estimates" not in calls[-1]["context"],"score leak")
        else:
            comparison=(p.c.recovery.compare(hist,frame,options,variant) if variant
                        else p.c.reason.review(hist,frame,options))
            p.same(row["counterfactual"],{k:comparison[k] for k in ("state_hash","baseline")})
    else:
        act=p.c.protocol.interpret(transact("direct",req))
        options=[act]
    p.same(calls[-1]["reply"]["first"],row["choice"])
    p.same([act,options],[row["action"],row["options"]])
    p.same(sum(z["ms"] for z in calls),row["ms"])
    hist.append(dict(action=act,frame=frame,options=options))
    return calls


def episode(root,spec):
    folder=root/spec["name"]
    res=p.read(folder/'result.json')
    p.same({k:res[k] for k in spec},spec)
    check(0<res["steps"]<=spec["case"]["limit"] and 0<res["turns"]<=p.MAX_DECISIONS,"budget")
    frames=folder/"frames.rgb"
    block=256*256*3*2
    p.same(frames.stat().st_size,block*(1+res['steps']))
    with frames.open("rb") as f:
        rgb0=digest(f.read(block))
    res.update(rgb0=rgb0,rgb_sha256=sha_file(frames),**p.read(folder/"runtime.json"))
    hist=[]
    controls=[]
    turns=[]
    ms=0
    first=None
    changes=[]
    track=11
    model_packets=[]
    for i in range(res['turns']):
        row=p.read(folder/f"turn-{i:02d}.json")
        d=row['frame']['data']
        if not i:
            if spec['policy']!='bare':
                f=folder/"mentions.json"
                r=packet(f,'mentions',p.grounding.language_request(d["instruction"]),[])
                p.same(p.grounding.queries(d["instruction"],p.read(f)["reply"]),d["language"])
                ms+=r['ms']
                res["mentions"]=r
                model_packets.append(r["packet"])
            else:
                check(not (folder/"mentions.json").exists(),"bare hints")
            res["images0"]=d["images"]
        else:
            p.same(d["execution"],turns[-1]["execution"])
            for k,v in turns[-1]["after"].items():
                p.same(d[k],v)
        if spec['policy']=='bare':
            check(not set(d).intersection({'language','matches','identity'}),"bare semantic hint")
        p.same(d["remaining"],spec["case"]["limit"]-len(controls))
        calls=step(folder,row,spec["policy"],hist,len(controls))
        model_packets.extend(c["packet"] for c in calls)
        ms+=row['ms']
        edits=0
        for cmd,sent in row["controls"]:
            p.same(cmd[:6],sent[:6])
            check(len(cmd)==len(sent)==7 and all(abs(x)<=1.000001 for x in cmd+sent),"control range")
            if cmd[6]>0 and row["action"]["skill"] in ("grasp","close") and first is None:
                first=(i,len(controls))
            if cmd!=sent:
                check(spec["condition"]=="miss" and first is not None and first[0]==i
                      and cmd[6]>0 and sent[6]==-1,"ineligible edit")
                changes.append(len(controls))
                edits+=1
            controls.append([cmd,sent])
        p.same(edits,row["injected_steps"])
        p.same(row["terminal"],bool(res["success"] and i+1==res["turns"]))
        rec={k:v for k,v in row.items() if k not in ("controls","frame")}
        rec.update(calls=calls,offset_s=track/20,images=d["images"],gap=d["opening_mm"],
                   identity=d.get("identity"),matches=d.get("matches"),seq=i)
        turns.append(rec)
        track+=33+row["end"]-row["start"]+7*int(edits>0)
    p.same(len(controls),res["steps"])
    p.same(ms,res["inference_ms"])
    p.same(res["success"],res["stop"]=="predicate")
    expected=spec["condition"]=="miss" and first is not None
    p.same(expected,bool(changes))
    p.same(expected,res["injected"])
    p.same(first[0] if expected else None,res["miss_turn"])
    if expected:
        p.same(changes,list(range(first[1],first[1]+len(changes))))
        check(len(changes) in [12,13],"whole closure only")
    res.update(changed_ticks=changes,details=turns,packets=model_packets,encoded_frames=track+37)
    return res,controls


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("root",type=Path)
    parser.add_argument("out",type=Path)
    parser.add_argument("--partial",action="store_true")
    args=parser.parse_args()
    root=args.root
    m=p.read(root/"manifest.json")
    from bench import lift_local as lift
    extra=m.get("suite")=="robosuite"
    p.same(m["episodes"],list(lift.plan() if extra else p.plan()))
    p.same(m["limit"],lift.DECISIONS if extra else p.MAX_DECISIONS)
    p.same(m["rua"],p.c.git("rev-parse","HEAD"))
    p.same(m["policy_hash"],digest(canonical(p.c.sources()).encode()))
    for k,v in m["evaluator"].items():
        p.same(sha_file(Path("bench")/k),v)
    probes=p.read(root/"isolation.json")
    check(len(probes)==2 and all(len(r["checks"])>=29 and all(x is True for x in r["checks"].values()) for r in probes),"isolation")
    p.c.rig.configure(lift.PROFILE if extra else 'floor')
    results={}
    controls={}
    for spec in m["episodes"]:
        if args.partial and not (root/spec["name"]/"result.json").exists():
            continue
        r,cmds=episode(root,spec)
        check(r["turns"]<=m["limit"],"decision cap")
        key=spec["condition"]+'-'+spec["policy"]
        results[key]=r
        controls[key]=cmds
        if not args.partial:
            vid=args.out/"videos"/(r["name"]+".mp4")
            meta=p.read(vid.with_suffix(".json"))
            p.same(meta["sha256"],sha_file(vid))
            p.same([meta["frames"],meta["sensor_frames"],meta["fps"]],[r["encoded_frames"],r["steps"]+1,20])
            r["video"]=meta
        print(key,r["steps"],r["success"],len(r["changed_ticks"]),len(r["packets"]))
    for field in ("initial","rgb0","images0"):
        p.same(len({canonical(r[field]) for r in results.values()}),1)
    for policy in ('bare','rua'):
        a,b='clean-'+policy,'miss-'+policy
        if b not in results: continue
        k=results[b]["miss_turn"]
        limit=results[b]["changed_ticks"][0] if k is not None else len(controls[b])
        same=controls[a][:limit]==controls[b][:limit]
        pa=results[a]['packets']
        pb=results[b]['packets']
        n=(k+1 if k is not None else results[b]['turns'])*(2 if policy=='rua' else 1)+int(policy=='rua')
        results[b].update(same_pre_fault_controls=same,same_pre_fault_packets=pa[:n]==pb[:n])
        print(policy,"matched before perturbation",same,pa[:n]==pb[:n])
    if not args.partial:
        p.save(args.out/"verified.json",dict(manifest=m,isolation=probes,results=results))


if __name__=="__main__":main()
