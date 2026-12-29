"""Synthetic paired schedule, tamper detection, and calibration denominators."""
import copy
import pytest
from bench import ablate
from tools import audit_ablate as aa


def test_complete_factorial_design():
    jobs = list(ablate.plan())
    assert ablate.INITIAL == [10,31] and not set(ablate.INITIAL).intersection(ablate.EXCLUDE)
    assert len(jobs) == len({j["name"] for j in jobs}) == 32
    assert len({(j["task"],j["init"],j["policy"],j["condition"]) for j in jobs}) == 32
    for j in jobs:
        assert j["case"]["init_index"] == j["init"] and j["case"]["task_index"] == 0
        assert j["case"]["limit"] == (280 if j["task"]=="soup" else 220)


def test_changing_actions_after_closure_not_a_prefix_failure():
    a=dict(policy="rua",packets=["text","pre","choice","after"],turns=2)
    b=dict(a,miss_turn=0,changed_ticks=[1,2,3],packets=["text","pre","choice","new"])
    trace=aa.pairing(a,b,[0,1,1,1],[0,-1,-1,-1])
    assert trace["packets_match"] and trace["controls_match"]
    b["packets"][2]="secret"
    assert not aa.pairing(a,b,[0],[0])["packets_match"]
    assert not aa.pairing(a,b,[0],[1])["controls_match"]


def test_no_injection_requires_the_entire_trace():
    a=dict(policy="bare",packets=["a","b"],turns=2)
    b=dict(a,miss_turn=None,changed_ticks=[])
    assert not aa.pairing(a,b,[0,9],[0])["controls_match"]
    assert aa.pairing(a,b,[0,9],[0,9])["packets_match"]


@pytest.mark.parametrize("status,score,out",[
    ("hold",2,"agree"),("hold",-1,"disagree"),("empty",2,"disagree"),
    ("empty",-2,"agree"),("hold",0,"abstain"),("empty",0,"abstain"),
    ("perturbed",2,"unscored"),("incomplete",-2,"unscored"),
    ("unconfirmed",1,"unscored"),("not_grasp",0,"unscored"),("hold",None,"off")
])
def test_conservative_denominator(status,score,out):
    assert aa.classify(status,score)==out


def test_postconditions_have_no_oracle_fallback():
    reached=dict(action={"skill":"grasp"},injected_steps=0,execution={"status":"reached"})
    receipt={"memory_trace":{"last":{"measured_hold":True}}}
    assert aa.describe(reached,receipt)=="hold"
    assert aa.describe(reached,None)=="unconfirmed"
    wrong=copy.deepcopy(reached)
    wrong["injected_steps"]=13
    assert aa.describe(wrong,receipt)=="perturbed"
    wrong.update(injected_steps=0,execution={"status":"blocked"})
    assert aa.describe(wrong,receipt)=="incomplete"
