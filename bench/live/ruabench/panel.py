"""Plan or audit a local offline Panda panel. Never infer success from a filename."""

import argparse
import math
from collections import Counter
from pathlib import Path
from statistics import fmean

from .native_env import (
    NATIVE_REV,
    UPSTREAM,
    catalogue,
    digest,
    load,
    require,
)

SCENES = ("warehouse", "laboratory", "home")


def conditions(prefix, upstream=UPSTREAM):
    import re

    require(
        re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,22}", prefix), "invalid run prefix"
    )
    rows = catalogue(upstream).values()
    return [
        {
            "task": row["task_id"],
            "seed": seed,
            "scene": scene,
            "name": f"{prefix}-{row['number']:02d}-{index}-{seed}",
        }
        for seed in range(5)
        for index, scene in enumerate(SCENES)
        for row in rows
        if 1 <= row["number"] <= 42
    ]


def receipt(job, header, root):
    folder = root / job["name"]
    check = folder / "checked.json"
    if not check.is_file():
        return {"status": "unfinished" if folder.is_dir() else "pending"}
    data = load(check)
    preflight = folder / "preflight.json"
    require(
        not data["submitted"]
        and data["scope"] == "local_development"
        and data["upstream_revision"] == NATIVE_REV
        and data["project_revision"] == header["revision"]
        and not data["project_dirty"]
        and data["preflight_sha256"] == digest(preflight)
        and data["receipt_sha256"] == digest(folder / "receipt.json"),
        "unmatched native run or changed evidence",
    )
    model = load(preflight)["request"]["model"]
    require(
        data["trial"]["mode"] == header["tier"] == "offline"
        and all(data["trial"][k] == job[k] for k in ("task", "scene", "seed"))
        and model["name"] == header["model"]
        and model["control_horizon"] == header["horizon"]
        and model.get("empty_view_hold_steps", 0) == header.get("empty_view_hold_steps", 0)
        and model["max_turns"] == header["turns"],
        "wrong task, tier, model or budget",
    )
    if not data["valid"]:
        return {"status": "unscored"}
    score = data["score"]
    require(
        data["native_suite_validation"] is True
        and data["official_summary_rechecked"] is True
        and data["verdict_source"] == "RUABench.TaskResult.status"
        and type(score) in (int, float)
        and math.isfinite(score)
        and 0 <= score <= 100,
        "invalid native verdict",
    )
    return {
        "status": "success" if data["status"] == "success" else "failure",
        "score": score,
        "checkpoint": data["trial"]["checkpoint"],
    }


def summary(header, root, jobs):
    require(header["jobs"] == jobs, "ledger does not match requested catalog")
    rows = [receipt(job, header, root) for job in jobs]
    checkpoints = {r["checkpoint"] for r in rows if "checkpoint" in r}
    require(len(checkpoints) <= 1, "mixed checkpoints in one panel")
    counts = Counter(r["status"] for r in rows)
    total = counts["success"] + counts["failure"]
    report = {
        "planned": len(jobs),
        "scored": total,
        "counts": counts,
        "completed_panel": None,
    }
    # Each task has the same number of scenes, each scene five seeds.
    # Avoid averaging different task mixtures when the panel is partial.
    if total == len(jobs) and total > 0:
        report["completed_panel"] = {
            "local_success_rate": counts["success"] / total,
            "local_mean_score": fmean(r["score"] for r in rows),
        }
    return report


def main():
    import json

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prefix", required=True)
    parser.add_argument("--plan", type=Path)
    parser.add_argument("--runs", type=Path)
    args = parser.parse_args()
    jobs = conditions(args.prefix)
    if bool(args.plan) != bool(args.runs):
        parser.error("pass --plan and --runs together to audit existing evidence")
    result = summary(load(args.plan), args.runs, jobs) if args.plan else jobs
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
