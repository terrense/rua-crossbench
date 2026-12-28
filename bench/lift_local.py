"""Bounded robosuite Lift check on pre-existing 1.4.0; no LIBERO asset calls."""
import argparse
import random
import time
from pathlib import Path
import numpy as np
from . import paired_local as p

DECISIONS=3
LIMIT=200
SEED=0
PROFILE="suite_table"
GOAL="Lift the cube above the table."


def plan():
    for cond in ("clean","miss"):
        for policy in ("bare","rua"):
            yield dict(name=f"lift-{SEED:02d}-{cond}-{policy}",task="lift",condition=cond,
                       init=SEED,policy=policy,case=dict(environment="Lift",seed=SEED,limit=LIMIT))


def start(case):
    import robosuite as suite
    if suite.__version__!="1.4.0" or case!=next(plan())["case"]:
        raise RuntimeError("unexpected configuration")
    random.seed(case["seed"])
    np.random.seed(case["seed"])
    w=suite.make("Lift",robots="Panda",controller_configs=suite.load_controller_config(default_controller="OSC_POSE"),
                 has_renderer=False,has_offscreen_renderer=True,use_camera_obs=True,use_object_obs=False,
                 reward_shaping=False,camera_names=["agentview","robot0_eye_in_hand"],camera_heights=256,
                 camera_widths=256,control_freq=p.env.HZ,horizon=case["limit"]+p.env.SETTLE)
    try:
        w.reset()
        if w.action_dim!=7: raise RuntimeError("wrong action dimension")
        for _ in range(p.env.SETTLE):
            s,success=step(w,np.array([0.]*6+[-1.]))
            if success: raise RuntimeError("premature success")
        return w,GOAL,s
    except BaseException:
        w.close()
        raise


def step(w,command):
    obs,reward,timeout,_=w.step(command)
    # robosuite done signals horizon, not task completion. Both signals below are evaluator-only.
    success=bool(w._check_success())
    if success != bool(reward>0): raise RuntimeError("sparse predicate mismatch")
    if timeout and w.timestep<LIMIT+p.env.SETTLE: raise RuntimeError("early stop")
    return p.env.sense(obs),success


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("root",type=Path)
    parser.add_argument("models",type=Path)
    parser.add_argument("--probe",action="store_true")
    a=parser.parse_args()
    if a.root.resolve().drive.upper()!="D:": raise ValueError("D drive only")
    if a.probe:
        w,_,s=start(next(plan())["case"])
        try:
            t,ok=step(w,np.array([0.]*6+[-1.]))
            print("reset",p.fingerprint(s),"shapes",[list(x.shape) for x in t["images"]],"action_dimension",w.action_dim,"predicate",ok)
        finally:w.close()
        return
    if p.c.git("status","--porcelain","--","agent_harness","training"): raise RuntimeError("dirty policy")
    import robosuite
    lib=Path(robosuite.__file__).parent
    a.root.mkdir(parents=True,exist_ok=True)
    jobs=list(plan())
    p.jail.DISTRO="Ubuntu-22.04"
    p.jail.LAUNCH=p.jail.LAUNCH.replace("python3.12","python3.10")
    m=dict(episodes=jobs,rua=p.c.git("rev-parse","HEAD"),policy_hash=p.digest(p.canonical(p.c.sources()).encode()),
           model=p.MODEL,clip=p.semantic.FILES,limit=DECISIONS,guest="Ubuntu-22.04/python3.10",
           seed=SEED,hz=p.env.HZ,official=False,suite="robosuite",version=robosuite.__version__,
           environment={k:p.digest((lib/k).read_bytes()) for k in ["environments/manipulation/lift.py",
                        "models/assets/arenas/table_arena.xml","controllers/config/osc_pose.json"]},
           evaluator={k:p.digest(Path(__file__).with_name(k).read_bytes()) for k in
                     ("lift_local.py","paired_local.py","contestant.py","env.py","full.py","jail.py","provider.py")})
    if (a.root/"manifest.json").exists():
        raise FileExistsError("This trial directory is reserved. No automatic repeats.")
    p.save(a.root/"manifest.json",m)
    p.save(a.root/"isolation.json",p.c.probe(a.root))
    engine=p.semantic.Semantic(a.models)
    first=None
    for job in jobs:
        d=a.root/job["name"]
        d.mkdir()
        clock=time.monotonic()
        res=p.run(job,d,engine,profile=PROFILE,reset=start,advance=step,decisions=DECISIONS)
        p.save(d/"runtime.json",dict(elapsed_seconds=round(time.monotonic()-clock,3)))
        if first is None:first=res["initial"]
        p.same(first,res["initial"])
        print("END",res["name"],res["success"],res["stop"],flush=True)


if __name__=="__main__":main()
