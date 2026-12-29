"""Synthetic protocol checks only, no physical manipulation scores."""
import copy
import inspect
import numpy as np
import pytest
from bench import paired_local as p


@pytest.mark.parametrize("flag",[True,False])
def test_first_closure_only(flag):
    fault=p.FirstMiss(flag)
    cmd=np.array([.1,.2,0.,0.,0.,0.,1.])
    act=dict(skill="grasp")
    stages=["transit","descend","close","close","lift","close"]
    for i,(name,turn) in enumerate(zip(stages,[0,0,1,1,1,2],strict=True)):
        out=fault.apply(cmd,turn,act,dict(stage=name))
        assert cmd[-1]==1.
        assert out[-1]==(-1 if flag and i in (2,3) else 1)
        assert np.array_equal(cmd[:6],out[:6])
    assert fault.turn==(1 if flag else None)


def test_no_close_no_recovery_denominator():
    fault=p.FirstMiss(True)
    cmd=np.array([.1,.2,0.,0.,0.,0.,-1.])
    for _ in range(2):
        assert np.array_equal(fault.apply(cmd,1,dict(skill="grasp"),dict(stage="descend")),cmd)
    assert fault.turn is None


@pytest.mark.parametrize("bad",["arbitrary_note","future_pose","bddl","condition","reward","qpos","object_pos","contacts","init_index","score","target_id","injected"])
def test_hidden_nested(bad):
    pics=[b"a",b"b",b"c"]
    frame=dict(seq=0,data=dict(images=list(map(p.digest,pics)),regions=[dict(id=1)]))
    p.Boundary.check(frame,pics)
    with pytest.raises(ValueError): p.Boundary.check(frame,pics[::-1])
    twin=copy.deepcopy(frame)
    twin["data"]["regions"][0][bad]=1
    with pytest.raises(ValueError): p.Boundary.check(twin,pics)


def test_bounded_local_eval():
    plan=list(p.plan())
    assert len(plan)==4 and len(set(str(x["case"]) for x in plan))==1
    assert {(x["policy"],x["condition"]) for x in plan}=={(p,c) for p in ("bare","rua") for c in ("clean","miss")}
    assert p.ENDPOINT=="http://127.0.0.1:18089/v1/chat/completions"
    assert "ProxyHandler({})" in inspect.getsource(p.ask)
    assert "NoRedirect" in inspect.getsource(p.ask)


def test_detect_edited_decisions():
    """Stored fixture only. Never contact the guest, robot or model."""
    import json
    from pathlib import Path
    from tools.check_single import check_decisions

    page = Path(__file__).resolve().parents[1]/"docs/recheck-lift/verified.json"
    source=json.loads(page.read_bytes())["results"]["miss-rua"]
    check_decisions(source, detailed=True)

    def verify(change, error):
        row=copy.deepcopy(source)
        change(row["details"][-1])
        with pytest.raises(ValueError, match=error):
            check_decisions(row, detailed=True)

    verify(lambda t: t.update(basis_seq=0), "observation version")
    verify(lambda t: t["calls"][0]["context"].update(previous="reached"), "stale receipt")
    verify(lambda t: t["calls"][0]["context"].update(remaining=1000), "stale budget")
    verify(lambda t: t["filtered_actions"].update({t["choice"]:"blocked"}), "rejected option")
    verify(lambda t: t.update(action={"skill":"wait","args":{"steps":1}}), "choice mismatch")
    verify(lambda t: t.update(terminal=False), "false terminal")
