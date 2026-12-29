"""Fixed development sample. One fresh, sealed policy and simulator per job."""
import argparse
import hashlib
import random
import shutil
import time
from pathlib import Path
from . import paired_local as p
from . import jail,env,suites

SEED=1229
EXCLUDE=(0,8,12,21)
INITIAL=sorted(random.Random(SEED).sample([i for i in range(50) if i not in EXCLUDE],2))
POLICIES=("rua","bare","nomem","nocf")
TASKS={"soup":("libero_object",0),"bowl":("libero_spatial",0)}
LIMIT=8

def plan():
    # Rotate the order in every block. Neither the order nor the condition
    # is sent over the policy transport or the model connection.
    for i,init in enumerate(INITIAL):
        for j,(task,(suite,index)) in enumerate(TASKS.items()):
            for k,condition in enumerate(("clean","miss")):
                offset=(2*i+j+2*k)%4
                for policy in POLICIES[offset:]+POLICIES[:offset]:
                    yield dict(name=f"{task}-{init:02d}-{condition}-{policy}",
                               task=task,init=init,policy=policy,condition=condition,
                               case=dict(suite=suite,task_index=index,init_index=init,
                                         limit=suites.SUITES[suite][1]))

def digest(path):
    with path.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()

def manifest(models):
    jobs=list(plan())
    refs=[Path(__file__).with_name(f+".py") for f in
        ("ablate","paired_local","jail","contestant","full","env","suites","provider")]
    local=models.parent/"localq"
    assets={f.name:digest(f) for f in [local/"native/llama-server.exe",*sorted((local/"model").glob("*.gguf"))]}
    clip={f:digest(models/f) for f in p.semantic.FILES}
    p.same(clip,p.semantic.FILES)
    return dict(seed=SEED,exclude=list(EXCLUDE),episodes=jobs,limit=LIMIT,hz=env.HZ,official=False,
                guest="Ubuntu-22.04/python3.10",rua=p.c.git("rev-parse","HEAD"),
                policy_hash=p.digest(p.canonical(p.c.sources()).encode()),
                evaluator={f.name:digest(f) for f in refs},clip=clip,assets=assets,
                libero=env.PIN,model=p.MODEL,inference_seed=0,temperature=0,
                schedule="separate resets, no response cache, paused physics",
                variants=dict(nomem="bank read and write off, short feedback retained",
                              nocf="no clones or scores, no unverified bank writes"))

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("root",type=Path)
    parser.add_argument("models",type=Path)
    a=parser.parse_args()
    root=a.root
    if root.resolve().drive.upper()!="D:" or root.name!="ablate32":raise ValueError("output")
    if p.c.git("status","--porcelain","--","agent_harness","training"):raise ValueError("dirty RUA")
    jail.DISTRO="Ubuntu-22.04"
    jail.LAUNCH=jail.LAUNCH.replace("python3.12","python3.10")
    env.configure()
    root.mkdir(parents=True,exist_ok=True)
    meta=manifest(a.models)
    if (root/"manifest.json").exists():p.same(p.read(root/"manifest.json"),meta)
    else:p.save(root/"manifest.json",meta)
    probes=p.c.probe(root)
    if not all(len(r["checks"])>=29 for r in probes):raise RuntimeError("isolation")
    file=root/"isolation.json"
    if file.exists():file=root/f"isolation-resume-{time.time_ns()}.json"
    p.save(file,probes)
    print("PROBES",len(probes),[len(x["checks"]) for x in probes],flush=True)
    engine=p.semantic.Semantic(a.models)
    known={}
    for n,job in enumerate(meta["episodes"],1):
        if shutil.disk_usage(root).free<8*1024**3 or shutil.disk_usage("C:/").free<2*1024**3:raise OSError("disk guard")
        folder=root/job["name"]
        if (folder/"result.json").exists():
            record=p.read(folder/"result.json")
            p.same({k:record[k] for k in job},job)
        else:
            if folder.exists():raise RuntimeError(f"inspect interrupted attempt at {folder} before resuming")
            folder.mkdir()
            print("START",n,job["name"],time.strftime("%Y-%m-%dT%H:%M:%S%z"),flush=True)
            tick=time.monotonic()
            record=p.run(job,folder,engine,decisions=LIMIT)
            p.save(folder/"runtime.json",dict(elapsed_seconds=round(time.monotonic()-tick,3)))
        key=(job["task"],job["init"])
        p.same(known.setdefault(key,record["initial"]),record["initial"])
        print("END",n,job["name"],record["success"],record["stop"],flush=True)
    print("COMPLETE",len(meta["episodes"]),flush=True)

if __name__=="__main__":main()
