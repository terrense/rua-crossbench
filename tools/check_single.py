"""Portable evidence integrity check, no simulator or third-party dependency."""
import hashlib
import json
from pathlib import Path


def expect(ok, message):
    if not ok:
        raise ValueError(message)


def digest(file):
    with file.open("rb") as fd:
        return hashlib.file_digest(fd, "sha256").hexdigest()


def check_decisions(r, *, detailed):
    """Cross-check the exported transcript without importing the policy or simulator."""
    calls = [r["mentions"]] if r.get("mentions") else []
    for i, t in enumerate(r["details"]):
        calls.extend(t["calls"])
        expect(t["terminal"] == (r["success"] and i+1 == len(r["details"])), "false terminal")
        expect(t["ms"] == sum(c["ms"] for c in t["calls"]), "inference accounting")
        for c in t["calls"]:
            ctx = c["context"]
            expect(c["reply"]["first"] in ctx["actions"], "reply not offered")
            expect(ctx["remaining"] == r["case"]["limit"] - t["start"], "stale budget")
            previous = r["details"][i-1]["execution"]["status"] if i else "none"
            expect(ctx["previous"] == previous, "stale receipt")
        if detailed and r["policy"] == "rua":
            propose, select = t["calls"]
            expect(t["basis_seq"] == i, "incorrect observation version")
            expect(not set(t["filtered_actions"]).intersection(propose["context"]["actions"]), "rejected option offered")
            expect([propose["reply"][k] for k in ("first","second")] == t["alternatives"], "changed proposal")
            chosen = select["context"]["actions"]
            expect(chosen[:2] == t["alternatives"], "proposal replaced")
            expect(t["evaluated"] == select["context"]["estimates"], "comparison mismatch")
            expect([x["name"] for x in t["evaluated"]] == chosen, "comparison order")
            expect(t["options"][chosen.index(t["choice"])] == t["action"], "choice mismatch")
            expect(len(t["counterfactual"]["state_hash"]) == 64, "missing state hash")
    expect([c["packet"] for c in calls] == r["packets"], "packet order")
    expect(sum(c["ms"] for c in calls) == r["inference_ms"], "inference total")


def check(root):
    data = json.loads((root/"verified.json").read_bytes())
    reports = data["results"]
    keys = {env+"-"+actor for env in ("clean","miss") for actor in ("bare","rua")}
    expect(set(reports) == keys, "incomplete pairing")
    expect(len({r["initial"] for r in reports.values()}) == 1, "different resets")
    expect(len(data["isolation"]) == 2, "probe count")
    for probe in data["isolation"]:
        expect(len(probe["checks"]) >= 29 and all(v is True for v in probe["checks"].values()),"isolation")
    fields = {"task_id","target_id","ground_truth","condition","case","qpos","qvel","contacts",
              "injected","state","segmentation","reward","predicate","success","score","bddl"}
    def public(x):
        if isinstance(x,dict):
            expect(not fields.intersection(x), "unexpected key in model context")
            for v in x.values():
                public(v)
        if isinstance(x,list):
            for v in x:
                public(v)

    n = 0
    detailed = root.name.startswith(("release-", "recheck-"))
    for field in ("images0", "rgb0"):
        expect(len({json.dumps(r[field],sort_keys=True) for r in reports.values()})==1, "different cameras")
    for key,r in reports.items():
        name=r["name"]
        check_decisions(r, detailed=detailed)
        expect(key == r["condition"] + "-" + r["policy"], "incorrect assignment")
        expect(Path(name).name==name and name.endswith(key), "case name")
        expect(r["case"] == data["manifest"]["episodes"][0]["case"], "different condition")
        expect(r["success"] == (r["stop"]=="predicate"), "outcome")
        expect(r["steps"] <= r["case"]["limit"],"limit")
        expect(0<len(r["details"])==r["turns"]<=data["manifest"]["limit"], "decisions")
        expect(r["video"]["frames"] == r["encoded_frames"] and r["video"]["sensor_frames"]==r["steps"]+1,"frames")
        expect(digest(root/"videos"/(name+".mp4"))==r["video"]["sha256"],"video hash")
        expect((key.startswith("miss") or not r["injected"]) and r["injected"]==bool(r["changed_ticks"]), "fault assignment")
        if r["injected"]:
            expect(r["same_pre_fault_controls"] and r["same_pre_fault_packets"],"divergent prefix")
            other = reports["clean-"+r["policy"]]
            closure = r["miss_turn"]
            k = (closure + 1) * (2 if r["policy"]=="rua" else 1) + int(bool(r.get("mentions")))
            expect(other["packets"][:k] == r["packets"][:k], "changed prefix")
            step = r["details"][closure]
            ticks = r["changed_ticks"]
            expect(ticks == list(range(ticks[0], ticks[-1]+1)), "split fault")
            expect(step["start"] <= ticks[0] <= ticks[-1] < step["end"], "wrong injection turn")
        t=0
        n_edited=0
        for seq,turn in enumerate(r["details"]):
            expect(turn["seq"]==seq and t==turn["start"]<turn["end"],"timeline")
            n_edited+=turn["injected_steps"]
            t=turn["end"]
            stages=["proposal","selection"] if r["policy"]=="rua" else ["direct"]
            expect([c["stage"] for c in turn["calls"]]==stages,"model stages")
            expect(turn["calls"][-1]["reply"]["first"]==turn["choice"], "choice")
            for c in turn["calls"]:
                public(c["context"])
            for j in range(3):
                expected=turn["images"][j]
                expect(digest(root/"inputs"/name/f"{seq:02d}-{j}.png")==expected,"image hash")
            n+=1
        expect(n_edited==len(r["changed_ticks"]) and t==r["steps"], "intervals")
    print(f"Stored evidence checked: {len(keys)} trials, {n} turns. No policy or simulator executed.")


if __name__=="__main__":
    for folder in ("cpu-single","cpu-lift","recheck-lift","recheck-object","release-object"):
        check(Path(__file__).resolve().parents[1]/"docs"/folder)
