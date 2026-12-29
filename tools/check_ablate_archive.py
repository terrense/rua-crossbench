"""Verify the published development archive offline. No model or environment access."""
from pathlib import Path
import csv
import hashlib
import json
from itertools import product

BASE = Path(__file__).resolve().parents[1]
ROOT = BASE / "docs" / "ablate32-full"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read(name):
    return json.loads((ROOT / name).read_bytes())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    manifest = read("manifest.json")
    lines = (ROOT / "SHA256SUMS.txt").read_text(encoding="utf-8").splitlines()
    hashes = dict(reversed(line.split("  ", 1)) for line in lines)
    files = {p.relative_to(ROOT).as_posix() for p in ROOT.rglob("*") if p.is_file()}
    require(len(hashes) == len(lines) and set(hashes) == files - {"SHA256SUMS.txt"}, "inventory")
    for name, expected in hashes.items():
        path = ROOT / name
        require(path.resolve().is_relative_to(ROOT.resolve()) and digest(path) == expected, name)
    data = read("verified.json")
    review = read("replay.json")
    require(manifest == data["manifest"] == review["manifest"], "manifest mismatch")
    require(manifest["official"] is False, "development protocol")
    require(len(data["probes"]) == 2 and all(
        len(pair) == 2 and all(len(a["checks"]) >= 29 and all(x is True for x in a["checks"].values())
                               for a in pair) for pair in data["probes"]), "isolation records")
    names = {"-".join(parts) for parts in product(("soup", "bowl"), ("10", "31"),
             ("clean", "miss"), ("bare", "rua", "nomem", "nocf"))}
    with (ROOT / "cases.csv").open(encoding="utf-8-sig", newline="") as stream:
        entries = list(csv.DictReader(stream))
    cases = {x["name"]: x for x in entries}
    require(len(entries) == 32 and names == set(cases) == set(data["results"]) ==
            set(review["results"]) == {q["name"] for q in manifest["episodes"]}, "case coverage")
    initial = {}
    turns = controls = requests = 0
    for name in sorted(names):
        result = data["results"][name]
        case = cases[name]
        summary = review["results"][name]
        key = (result["task"], result["init"])
        require(initial.setdefault(key, result["initial"]) == result["initial"] ==
                case["sha256_initial"], name)
        require(result["success"] == (result["stop"] == "predicate") ==
                bool(int(case["official"])) == summary["success"], name)
        require(result["injected"] == (result["condition"] == "miss") ==
                bool(result["changed_ticks"]), name)
        video = result["video"]
        source = {k: v for k, v in summary.items() if k != "video"}
        packet = (json.dumps(source, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n").encode()
        require(video["sha256"] == hashes[f"videos/{name}.mp4"] and
                video["sensor_frames"] == result["steps"] + 1 and
                video["source_sha256"] == hashlib.sha256(packet).hexdigest() and
                summary["rgb_sha256"] == result["rgb_sha256"] and
                read(f"videos/{name}.json") == video == summary["video"], name)
        require(len(result["details"]) == result["turns"] <= manifest["limit"], name)
        for seq, (a, b) in enumerate(zip(result["details"], summary["details"], strict=True)):
            require(seq == a["seq"] and a["choice"] == b["choice"], name)
            require(len(a["images"]) == 3 and a["images"] == b["frame"]["data"]["images"], name)
            for j, image in enumerate(a["images"]):
                require(hashes[f"inputs/{name}/{seq:02d}-{j}.png"] == image, name)
            if result["policy"] == "nocf":
                require(not a["evaluated"] and not a["counterfactual"], name)
            if result["policy"] == "nomem":
                require(not a["memory"]["recalled"] and not a["memory"]["bank_size"], name)
        turns += result["turns"]
        controls += result["steps"]
        requests += len(result["packets"])
    require((turns, controls, requests) == (224, 7226, 408), "run totals")
    require(len(data["pairs"]) == 16 and all(
        pair["controls_match"] and pair["packets_match"] for pair in data["pairs"]), "pairing")
    print(f"Archive OK: {len(hashes)} digests, 32 episodes, 16 pairs, {turns} decisions. "
          "No new benchmark run.")


if __name__ == "__main__":
    main()
