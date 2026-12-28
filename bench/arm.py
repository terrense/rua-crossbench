"""Task-independent, bounded OSC skills. Generator sees only public sensors."""
import numpy as np
from scipy.spatial.transform import Rotation
from .vision import locate

class Arm:
    def __init__(self):
        self.grip=-1
        self.yaw=0

    def target(self,s,xyz,limit=36):
        p=np.clip(np.asarray(xyz),[-.36,-.41,.015],[.32,.41,.40])
        ref=Rotation.from_euler("z",self.yaw,degrees=True)*Rotation.from_quat([1,0,0,0])
        stable=0
        for _ in range(limit):
            dp=p-s["pos"]
            dr=(ref*Rotation.from_quat(s["quat"]).inv()).as_rotvec()
            stable=stable+1 if np.linalg.norm(dp)<.004 and np.linalg.norm(dr)<.04 else 0
            if stable>=2:break
            s=yield np.r_[np.clip(dp*36,-1,1),np.clip(dr*3,-.6,.6),self.grip]
        return s

    def keep(self,s,n):
        for _ in range(n):
            s=yield np.array([0.,0.,0.,0.,0.,0.,self.grip])
        return s

    def execute(self,s,action):
        name,a=action["skill"],action["args"]
        if name=="wait":
            yield from self.keep(s,a["steps"])
        elif name in ("open","close"):
            self.grip=1 if name=="close" else -1
            yield from self.keep(s,12)
        elif name=="move":
            yield from self.target(s,s["pos"]+np.array([a[k] for k in "xyz"])/1000)
        else:
            x,y,z=locate(a["u"],a["v"],a["height"])
            if name=="grasp":
                self.grip=-1
                self.yaw=a["yaw"]
            elif name!="release":
                raise ValueError("unknown skill")
            travel=max(.216,z+.09,s["pos"][2])
            if s["pos"][2]<travel-.02:
                s=yield from self.target(s,[*s["pos"][:2],travel])
            s=yield from self.target(s,[x,y,travel])
            if name=="grasp":
                if s.get('images') and s['images'][1].shape==(768,768,3):
                    from .rgb import refine
                    x,y,z=refine(s,(x,y,z))
                s=yield from self.target(s,[x,y,max(.021,z)])
                self.grip=1
                s=yield from self.keep(s,13)
                yield from self.target(s,[x,y,max(.225,z+.13)])
            else:
                s=yield from self.target(s,[x,y,z+a["clearance"]/1000])
                self.grip=-1
                yield from self.keep(s,14)
