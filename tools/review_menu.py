"""Offline, prefix-only menu replay. No model or environment calls."""
from pathlib import Path
import json

from agent_harness.manipulation import grounding, reason, rig


def inspect_prefix(folder,profile,index):
    rig.configure(profile)
    rows=[json.loads((folder/f"turn-{i:02d}.json").read_bytes()) for i in range(index+1)]
    history=[{k:x[k] for k in ("action","frame","options")} for x in rows[:-1]]
    frame=rows[-1]["frame"]
    original=json.loads((folder/f"{index:02d}-proposal.json").read_bytes())["context"]
    now=grounding.prepare("proposal",reason.public(history,frame,True))[1]
    return {"trial":folder.name,"turn":index+1,"before":original["actions"],"after":now["actions"],
            "load_before":original["load"],"load_after":now["load"],"policy_only":True}


if __name__=="__main__":
    review=[]
    for mode in ["clean","miss"]:
        case=inspect_prefix(Path(f"runs/cpu-lift/lift-00-{mode}-rua"),"suite_table",1)
        if "grasp_1" in case["before"] or "grasp_1" not in case["after"]:
            raise ValueError("transit retry")
        review.append(case)
        case=inspect_prefix(Path(f"runs/cpu-single/soup-08-{mode}-rua"),"floor",4)
        if case["load_after"]!="uncertain" or any(k.startswith(("grasp_","angle","rim")) for k in case["after"]):
            raise ValueError("unconfirmed release")
        review.append(case)
    print(json.dumps(review,indent=2))
