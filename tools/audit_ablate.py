"""Independent export from the raw logs. No model, simulator, hosted provider or score input to policy."""
import argparse
import csv
import io
import json
from collections import Counter,defaultdict
from pathlib import Path
from PIL import Image
import numpy as np
from bench import ablate, paired_local as p
from bench.provider import digest,canonical
from tools.audit_single import episode, check, sha_file

# Only used in the independent check of the public projections.
CAMERA={"libero_object":"floor","libero_spatial":"table"}


def pairing(a,b,ca,cb):
    k=b["miss_turn"]
    count=b["changed_ticks"][0] if k is not None else len(cb)
    match=ca[:count]==cb[:count]
    stop=(k+1 if k is not None else b["turns"])
    n=stop*(2 if b["policy"]!="bare" else 1)+int(b["policy"]!="bare")
    same=b["packets"][:n]==a["packets"][:n]
    if k is None:
        same=same and b["packets"]==a["packets"]
        match=match and ca==cb
    return dict(prefix_ticks=count,prefix_packets=n,controls_match=match,packets_match=same)


def verify_images(folder,row,raw):
    """Reconstruct the two input cameras, not the wrist crop at rounded poses."""
    t=row["seq"]
    raw.seek(2*256*256*3*row["start"])
    im=np.frombuffer(raw.read(2*256*256*3),dtype=np.uint8).reshape(2,256,256,3)
    wrist=np.asarray(Image.open(folder/f"{t:02d}-1.png"))
    check(np.array_equal(im[1],wrist),"wrist mismatch")
    d=p.read(folder/f"turn-{t:02d}.json")["frame"]["data"]
    state=dict(images=list(im),pos=np.asarray(d['xyz_mm'])/1000.,quat=np.asarray(d['quat_xyzw_1e4'])/10000.)
    info,pics=p.c.rgb.observe(state)
    p.same([digest(x) for x in pics[:2]],d["images"][:2])
    p.same(info["hand_pixels"],d["hand_pixels"])
    p.same([r["id"] for r in info["regions"]],[r["id"] for r in d["regions"]])


def describe(turn,nxt):
    if turn["action"]["skill"]!="grasp":
        return "not_grasp"
    if turn["injected_steps"]:
        return "perturbed"
    if turn["execution"]["status"] in {"empty_closure","close_unconfirmed"}:
        return "empty"
    if turn["execution"]["status"]!="reached":
        return "incomplete"
    if nxt and nxt.get("memory_trace",{}).get("last",{}).get("measured_hold"):
        return "hold"
    return "unconfirmed"


def classify(outcome,score):
    if score is None:return "off"
    if outcome not in ("empty","hold"):return "unscored"
    if score==0:return "abstain"
    return "agree" if (score>0)==(outcome=="hold") else "disagree"


def claims(res):
    details=res["details"]
    for i,t in enumerate(details):
        nxt=details[i+1] if i+1<len(details) else None
        score=next((z["geometry"] for z in t.get("evaluated",[]) if z["name"]==t["choice"]),None)
        outcome=describe(t,nxt)
        trace=t.get("memory_trace",{})
        last=trace.get("last") or {}
        mem=t.get("memory") or {}
        yield dict(episode=res["name"],turn=i+1,choice=t["choice"],skill=t["action"]["skill"],
                   phase=t["execution"]["stage"],status=t["execution"]["status"],tick=t["end"],
                   opening_mm=t["after"]["opening_mm"],edits=t["injected_steps"],geometry=score,
                   observed=outcome,agreement=classify(outcome,score),
                   last_anomaly=last.get("previous_failure"),last_local_retry=last.get("local_retry"),
                   last_gain=last.get("verified_gain"),last_confirmed=last.get("measured_hold"),
                   last_written=last.get("written"),bank_size=mem.get("bank_size"),
                   query=trace.get("query_after_anomaly"),recall=trace.get("recalled_count"),
                   recalled_action_match=any(r["option"]==t["action"] for r in mem.get("recalled",[])),
                   prior_decision_ms=sum(z["ms"] for z in details[:i]),ms=t["ms"],
                   basis_seq=i,basis_images=digest(canonical(t["images"]).encode()),
                   request=t["calls"][-1]["packet"])


def metrics(reports):
    out={}
    for policy in ablate.POLICIES:
        trials=[r for r in reports if r['policy']==policy]
        clean=[r for r in trials if r["condition"]=="clean"]
        miss=[r for r in trials if r["condition"]=="miss"]
        hit=[r for r in miss if r["injected"]]
        actions=[c for r in trials for c in claims(r)]
        out[policy]=dict(episodes=len(trials),success=sum(r["success"] for r in trials),
                         clean_success=sum(r["success"] for r in clean),clean=len(clean),
                         miss_success=sum(r["success"] for r in miss),miss=len(miss),
                         injected=len(hit),recovered=sum(r["success"] for r in hit),
                         turns=len(actions),calls=sum(len(r["packets"]) for r in trials),
                         inference_ms=sum(r["inference_ms"] for r in trials),
                         writes=sum(bool(a["last_written"]) for a in actions),
                         queries=sum(bool(a["query"]) for a in actions),
                         recall_turns=sum(bool(a["recall"]) for a in actions),
                         recall_matches=sum(a["recalled_action_match"] for a in actions),
                         signals=dict(Counter(a["observed"] for a in actions if a["skill"]=="grasp")),
                         calibration=dict(Counter(a["agreement"] for a in actions if a["skill"]=="grasp")))
    return out


def run(root,out,partial=False):
    m=p.read(root/"manifest.json")
    p.same(m["episodes"],list(ablate.plan()))
    p.same(m["limit"],ablate.LIMIT)
    p.same(m["rua"],p.c.git("rev-parse","HEAD"))
    p.same(m["policy_hash"],digest(canonical(p.c.sources()).encode()))
    for k,v in m["evaluator"].items():
        p.same(sha_file(Path("bench")/k),v)
    probes=[p.read(x) for x in sorted(root.glob("isolation*.json"))]
    check(probes and all(len(b)==2 and all(len(r["checks"])>=29 and all(x is True for x in r["checks"].values())
          for r in b) for b in probes),"isolation")
    results,controls,initial={},{},{}
    groups=defaultdict(dict)
    for spec in m["episodes"]:
        name=spec["name"]
        folder=root/name
        if partial and not (folder/"runtime.json").exists():continue
        p.c.rig.configure(CAMERA[spec["case"]["suite"]])
        r,cmds=episode(root,spec)
        check(r["turns"]<=m["limit"],"decision cap")
        fields=[r[k] for k in ("case","initial","rgb0","images0")]
        key=spec["task"],spec["init"]
        p.same(initial.setdefault(key,fields),fields)
        groups[key+(spec["condition"],)][spec["policy"]]=name
        with (folder/"frames.rgb").open("rb") as raw:
            for row in r["details"]:
                verify_images(folder,row,raw)
                if spec["policy"]=="nomem":
                    check(not row["memory"]["bank_size"] and not row["memory"]["recalled"],"unexpected bank")
                if spec["policy"]=="nocf":
                    check(not row["evaluated"] and not row["counterfactual"],"unexpected forecasts")
                if spec["policy"]!="bare":
                    p.same(row["memory_trace"]["read_enabled"],spec["policy"]!="nomem")
        if not partial:
            vid=out/"videos"/(name+".mp4")
            meta=p.read(vid.with_suffix(".json"))
            p.same(sha_file(vid),meta["sha256"])
            p.same([meta["frames"],meta["sensor_frames"],meta["fps"]],[r["encoded_frames"],r["steps"]+1,20])
            r["video"]=meta
        results[name],controls[name]=r,cmds
    pairs=[]
    for (task,index,cond),g in groups.items():
        if cond!="miss":continue
        other=groups.get((task,index,"clean"),{})
        for policy,b in g.items():
            if policy not in other:
                check(partial,"missing clean trial")
                continue
            a=other[policy]
            pairs.append(dict(clean=a,miss=b,**pairing(results[a],results[b],controls[a],controls[b])))
    variants=[]
    for g in groups.values():
        if "rua" not in g:continue
        left=g["rua"]
        for variant in ("nomem","nocf"):
            if variant not in g:continue
            right=g[variant]
            a,b=results[left],results[right]
            diff=next((i for i,(x,y) in enumerate(zip(a["details"],b["details"])) if x["action"]!=y["action"]),None)
            variants.append(dict(full=left,other=right,all_controls_equal=controls[left]==controls[right],
                                 model_requests_equal=a["packets"]==b["packets"],
                                 first_action_divergence=None if diff is None else diff+1,
                                 pass_delta=int(a["success"])-int(b["success"])))
    totals=metrics(list(results.values()))
    print(len(results),"audited,",len(pairs),"pairs,",sum(not (a["controls_match"] and a["packets_match"]) for a in pairs),"divergent")
    print(json.dumps(totals))
    if not partial:
        check(len(results)==32 and len(pairs)==16 and len(initial)==4,"incomplete")
        review=p.read(out/"replay.json")
        p.same(review["manifest"],m)
        p.same(sorted(review["results"]),sorted(results))
        for name,r in results.items():
            replay=review["results"][name]
            for k in ["success","turns","stop","steps","video","rgb_sha256","initial"]:
                p.same(r[k],replay[k])
            for t,q in zip(r["details"],replay["details"],strict=True):
                p.same(t["choice"],q["choice"])
                for i,sha in enumerate(t["images"]):
                    p.same(sha_file(out/"inputs"/name/f"{t['seq']:02d}-{i}.png"),sha)
        rows=[x for r in results.values() for x in claims(r)]
        buf=io.StringIO()
        w=csv.DictWriter(buf,fieldnames=list(rows[0]),lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
        (out/"evidence.csv").write_bytes(buf.getvalue().encode("utf-8-sig"))
        p.save(out/"verified.json",dict(manifest=m,probes=probes,results=results,
                                       pairs=pairs,comparisons=variants,totals=totals))
    return results,pairs,variants

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("root",type=Path)
    parser.add_argument("out",type=Path)
    parser.add_argument("--partial",action="store_true")
    opt=parser.parse_args()
    run(opt.root,opt.out,opt.partial)
