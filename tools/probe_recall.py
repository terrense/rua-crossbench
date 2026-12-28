"""Offline unit probe of the bank on observed and perturbed contexts, never a score."""
from pathlib import Path
import json,copy,sys
from bench import recovery

def read(p):
    return json.loads(p.read_text(encoding="utf8"))

def probe(folder):
    a=read(folder/"input"/"00.json")
    b=read(folder/"input"/"01.json")
    first=json.loads((folder/"decisions.jsonl").read_text(encoding="utf8").splitlines()[0])
    obs=recovery._frame(b["view"],1)
    fail=recovery._evidence(recovery._frame(a["view"],0),first["action"],obs)
    context=recovery._context(obs,fail)
    actual=read(folder/"bank.json")["entries"]
    close=copy.deepcopy(context)
    close["embodiment"]["anchor_mm"][0]+=8
    far=copy.deepcopy(context)
    far["embodiment"]["anchor_mm"][0]+=120
    other=copy.deepcopy(context)
    other["invariant"]["symptom"]="empty_closure"
    counts=dict(cold=len(recovery._recall([],context)),original_after_learning=len(recovery._recall(actual,context)),
                shift_8mm=len(recovery._recall(actual,close)),shift_120mm=len(recovery._recall(actual,far)),
                opposite_symptom=len(recovery._recall(actual,other)))
    return dict(scope="Offline lookup only. No guest, provider, simulator, new episode or task score.",
                archived_entries=len(actual),matches=counts)
if __name__=="__main__":
    print(json.dumps(probe(Path(sys.argv[1])),indent=2))
