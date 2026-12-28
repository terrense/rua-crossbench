"""Trusted LIBERO boundary. Fixed pilot, no episode index passed to policy."""
import os, random, subprocess, hashlib
from pathlib import Path
import numpy as np
from PIL import Image
PIN = "8f1084e3132a39270c3a13ebe37270a43ece2a01"
LIMIT=280
SETTLE=10
HZ=20

def configure():
    import yaml
    config=Path(os.environ["LIBERO_CONFIG_PATH"]).resolve()
    src=config.parent/"src"/"LIBERO"
    if subprocess.check_output(["git","-C",str(src),"rev-parse","HEAD"],text=True).strip()!=PIN:
        raise RuntimeError("unverified LIBERO revision")
    if subprocess.check_output(["git","-C",str(src),"status","--porcelain","--untracked-files=no"]):
        raise RuntimeError("modified LIBERO source")
    base=src/"libero"/"libero"
    config.mkdir(parents=True,exist_ok=True)
    (config.parent/"datasets").mkdir(exist_ok=True)
    paths=dict(benchmark_root=base,assets=base/"assets",bddl_files=base/"bddl_files",
               init_states=base/"init_files",datasets=config.parent/"datasets")
    (config/"config.yaml").write_text(yaml.safe_dump({k:v.as_posix() for k,v in paths.items()}))
    return base

def sense(obs):
    # Array copies: do not preserve a reference to the simulator or observation dictionary.
    views=[np.ascontiguousarray(obs[k][::-1,::-1]).copy() for k in
           ("agentview_image","robot0_eye_in_hand_image")]
    if not all(im.shape in ((256,256,3),(768,768,3)) and im.dtype==np.uint8 for im in views):
        raise ValueError("unexpected RGB stream")
    pos=np.array(obs["robot0_eef_pos"],float,copy=True).reshape(3)
    quat=np.array(obs["robot0_eef_quat"],float,copy=True).reshape(4)
    q=np.array(obs["robot0_gripper_qpos"],float,copy=True).reshape(2)
    if not np.isfinite(np.r_[pos,quat,q]).all():raise ValueError("invalid sensor")
    return dict(images=views,pos=pos,quat=quat,gripper_qpos=q.copy(),opening=abs(float(q[0]-q[1])))

def readings(s):
    return dict(xyz_mm=np.rint(s["pos"]*1000).astype(int).tolist(),
                quat_xyzw_1e4=np.rint(s["quat"]*10000).astype(int).tolist(),
                opening_mm=round(s["opening"]*1000))

def start(size=256):
    base=configure()
    import torch
    from libero.libero import benchmark
    from libero.libero.envs import OffScreenRenderEnv
    if Path(benchmark.__file__).resolve().parent.parent!=base:raise RuntimeError("wrong installation")
    random.seed(0)
    np.random.seed(0)
    suite=benchmark.get_benchmark_dict()["libero_object"](task_order_index=0)
    task=suite.get_task(0)
    with torch.serialization.safe_globals([np.core.multiarray._reconstruct,np.ndarray,np.dtype,
                                            type(np.dtype(np.float64)),type(np.dtype(np.float32))]):
        state=suite.get_task_init_states(0)[0]
    env=OffScreenRenderEnv(bddl_file_name=suite.get_task_bddl_file_path(0),
                           camera_heights=size,camera_widths=size,control_freq=HZ)
    try:
        env.seed(0)
        env.reset()
        env.set_init_state(state)
        for _ in range(SETTLE):
            obs,_,done,_=env.step([0.]*6+[-1.])
            if done or env.check_success():raise RuntimeError("invalid initial state")
        return env,task.language,sense(obs)
    except BaseException:
        env.close()
        raise

def step(env,action):
    obs,_,done,_=env.step(action)
    success=bool(env.check_success())
    if bool(done)!=success:raise RuntimeError("LIBERO terminal and success flags disagree")
    return sense(obs),success

if __name__=="__main__":
    env,lang,s=start(768)
    try:
        print(lang,readings(s))
        for i,img in enumerate(s["images"]):
            Image.fromarray(img).save(Path(os.environ["LIBERO_CONFIG_PATH"]).parent/f"rig3-{i}.png")
    finally:env.close()
