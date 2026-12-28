"""Development regression using public sensor prefixes only. No calls or step()."""
import json
from pathlib import Path
from agent_harness.manipulation import compact, reason, rig

root=Path('runs/libero-full01')
def read(p):
    return json.loads(p.read_bytes())

def main():
    if read(root/'status.json')['state']!='paused' or not (root/'PAUSE').is_file():
        raise RuntimeError('sealed logs required')
    rig.configure("floor")
    d=root/'pairs/0000/rua'
    history=[]
    for i in range(3):
        row=read(d/f'turn-{i:03d}.json')
        request=row['input']
        if i==2:
            current=reason.public(history,request['view'],True)['memory']
            assert request['memory']['accepted']==[1] and current['accepted']==[]
            print("Different local targets, accepted indices",request['memory']['accepted'],"->",current["accepted"])
            break
        opts=[b['action'] for b in request['comparison']['branches']]
        history.append(dict(action=row["action"],options=opts,frame=request['view']))
    trial=Path('runs/postmortem/tiny-rua')
    history=[]
    vetoes=[]
    for f in sorted(trial.glob('turn-*.json')):
        row=read(f)
        req=reason.public(history,row['frame'],True)
        available=compact.available(req)
        assert len(available)>1
        if row["action"] not in available.values():
            vetoes.append(row['frame']['seq'])
        if row['frame']['seq']==3:
            assert not any(a['skill']=='grasp' for a in available.values())
            assert any(a['skill']=='release' for a in available.values())
        history.append(row)
    assert 3 in vetoes
    print("Previously selected proposals now excluded at zero-based indices",vetoes)
    after_pick=read(Path("runs/postmortem/local-v2/turn-01.json"))["frame"]
    assert compact.hold_state(after_pick["data"])=="uncertain"
    print("Conflicting first pick is now marked uncertain")
    print("Fixed-prefix test only. No prediction about later trajectories.")

if __name__=='__main__': main()
