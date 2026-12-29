from pathlib import Path
import os
import json, hashlib, csv, statistics, shutil, collections, io
out=Path(os.environ["ABLATE_VIEW"]).resolve()
work=Path(os.environ["ABLATE_WORK"]).resolve()
root=Path(os.environ["ABLATE_RAW"]).resolve()
read=lambda x:json.loads(x.read_bytes())
def sha(p):
 with p.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()
def store(name,x):
 (out/name).write_bytes((json.dumps(x,ensure_ascii=False,indent=2)+'\n').encode())
def table(name,rows):
 txt=io.StringIO()
 csvw=csv.DictWriter(txt,fieldnames=list(rows[0]),lineterminator="\n")
 csvw.writeheader()
 csvw.writerows(rows)
 (out/name).write_bytes(txt.getvalue().encode("utf-8-sig"))
def check(condition):
 if not condition:raise RuntimeError("run lineage")
pre=read(root/"manifest-preflight.json")
current=read(root/"manifest.json")
base=pre["evaluator"].pop("jail.py")
resume=current["evaluator"].pop("jail.py")
check(pre==current)
jail=Path('bench/jail.py').read_bytes()
check(hashlib.sha256(jail).hexdigest()==resume)
check(hashlib.sha256(jail.replace(b'("bare","rua","nomem","nocf")',b'("bare","rua")')).hexdigest()==base)
check(not (root/"interrupted-before-agent-003"/"turn-00.json").exists())
verified=read(out/'verified.json')
rows=verified['results']
check(len(rows)==32 and len(verified["comparisons"])==16)
check(len(verified['pairs'])==16)
acts=list(csv.DictReader((out/'evidence.csv').open(encoding='utf-8-sig')))
def ntrue(xs,field):return sum(x[field]=='True' for x in xs)
def breakdown(items):
 t=collections.Counter()
 fails=collections.Counter()
 stats=collections.Counter()
 for r in items:
    t["trials"]+=1
    t["passed"]+=int(r["success"])
    t["calls"]+=len(r["packets"])
    t["turns"]+=r["turns"]
    t["inference_ms"]+=r["inference_ms"]
    t["max_credits"]=max(t["max_credits"],max((turn.get("memory") or {}).get('bank_size',0) for turn in r["details"]))
    t["injected"]+=int(r["injected"])
    t["passed_after_injection"]+=int(r["success"] and r["injected"])
    for i,d in enumerate(r['details']):
        skill=d['action']['skill']
        e=d['execution']
        stats[e['status']]+=1
        if skill=='grasp' and e['status']=='reached':t['grip_lift_receipt']+=1
        if skill=='release' and e.get('transport_gap_lost'):t['transport_gap_stop']+=1
        if skill=='release':t['transport_calls']+=1
        if d.get('memory_trace'):
            a=d['memory_trace']
            if a['read_enabled'] and a['query_after_anomaly']:
                t['reads_with_nonempty_bank']+=int(a['bank_size']>0)
            x=a["last"]
            if x:
                check(x["basis"]+1==x["observed"]==i)
                if x['previous_failure']:
                    t['following_anomaly']+=1
                    if x["guard"]:fails["guard"]+=1
                    elif skill is None: raise ValueError()
                    elif not x["local_retry"]:fails["no_matching_local_retry"]+=1
                    elif not x["measured_hold"]:fails["no_measured_hold"]+=1
                    elif not a['verified_writes_enabled']:fails["writes_off"]+=1
                    elif not x["verified_gain"]:fails["no_positive_verified_gain"]+=1
                    elif x['written']:fails["admitted"]+=1
                    else:fails["unverified"]+=1
            t['unobserved_final']+=int(i==r["turns"]-1)
 return dict(totals=dict(t),statuses=dict(stats),memory=dict(fails))
cases=[]
for spec in verified['manifest']['episodes']:
 r=rows[spec["name"]]
 history=r["details"]
 candidates=[a for a in acts if a['episode']==r["name"]]
 check(len(candidates)==len(history))
 check(r['success']==(r['stop']=='predicate'))
 check([a['choice'] for a in candidates]==[d['choice'] for d in history])
 cases.append(dict(name=r["name"],task=r["task"],init=r["init"],condition=r["condition"],policy=r["policy"],
        official=int(r["success"]),stop=r["stop"],injected=int(r["injected"]),interference_steps=len(r["changed_ticks"]),
        control_steps=r["steps"],sim_s=r["steps"]/20,requests=len(r["packets"]),inference_s=round(r["inference_ms"]/1000,3),
        elapsed_s=r["elapsed_seconds"],decisions=r["turns"],queries=ntrue(candidates,'query'),
        writes=ntrue(candidates,'last_written'),recall=sum(bool(int(a["recall"] or 0)) for a in candidates),
        choices=" ".join(a["choice"] for a in candidates),
        sha256_initial=r["initial"],video="videos/"+r["name"]+".mp4"))
table('cases.csv',cases)
table('matched_prefixes.csv',verified["pairs"])
table('paired_ablations.csv',verified["comparisons"])
stats={p:breakdown([r for r in rows.values() if r['policy']==p]) for p in verified["totals"]}
matrix={}
for ablate in ["nomem","nocf"]:
 stats_pairs=[g for g in verified["comparisons"] if g["other"].endswith(ablate)]
 matrix[ablate]=dict(paired=len(stats_pairs),equal_control=sum(x["all_controls_equal"] for x in stats_pairs),
     equal_prompts=sum(x["model_requests_equal"] for x in stats_pairs),delta=dict(collections.Counter(x["pass_delta"] for x in stats_pairs)))
sample=list(csv.DictReader((work/'ablate32-resources.csv').open(encoding='utf-8-sig')))
resources={k:max(int(t[k]) for t in sample) for k in ("server_mib","eval_mib","vram_device_mib")}
resources["min_free_mib"]=min(int(t["available_mib"]) for t in sample)
resources['samples']=len(sample)
def vectors():
 seen=set()
 for a in acts:
    if not a["episode"].endswith("-rua") or a['skill']!="grasp":continue
    r=rows[a['episode']]
    t=r['details'][int(a['turn'])-1]
    key=(a["request"],a["choice"],a["observed"])
    if key in seen:continue
    seen.add(key)
    yield dict(episode=a["episode"],turn=a["turn"],choice=a['choice'],score=a['geometry'],
            verification=a['observed'],agreement=a['agreement'],request_sha256=a['request'])
unique=list(vectors())
table('cf_unique.csv',unique)
data=dict(build=read(root/'manifest.json')['rua'],resources=resources,policies=stats,
    paired=matrix,distinct_cf_outcomes=dict(collections.Counter(x['agreement'] for x in unique)),
    paired_prefix_matches=sum(x["controls_match"] and x["packets_match"] for x in verified["pairs"]),
    before_handshake=base,resume_handshake=resume,
    inference_s=round(sum(x['inference_s'] for x in cases),3),calls=sum(x['requests'] for x in cases),
    controls=sum(x['control_steps'] for x in cases),total_decisions=len(acts))
store('analysis.json',data)
for name in ["ablate32.log","ablate32-cont.log","ablate32-resources.csv","ablate32-host.json","ablate32-view.log",
             "tmp/ablate32_tests.log","tmp/ablate32-bench-tests.log"]:
 if (work/name).is_file():shutil.copyfile(work/name,out/Path(name).name)
for name in ["manifest.json","manifest-preflight.json","isolation.json"]:
 shutil.copyfile(root/name,out/name)
chain=[]
for sp in verified["manifest"]["episodes"]:
 folder=root/sp["name"]
 files={f.name:sha(f) for f in folder.iterdir() if f.is_file() and f.suffix in {'.json','.png','.rgb'}}
 chain.append({'name':folder.name,'files':files})
store('raw_digests.json',chain)
print(json.dumps(data,ensure_ascii=False))
