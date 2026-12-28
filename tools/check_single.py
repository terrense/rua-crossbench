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
    for key,r in reports.items():
        name=r["name"]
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
    for folder in ("cpu-single","cpu-lift"):
        check(Path(__file__).resolve().parents[1]/"docs"/folder)
