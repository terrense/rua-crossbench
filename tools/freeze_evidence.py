"""Read-only validation of published trials against a local, frozen campaign.

The checked-in manifest and shards anchor identities and digests. The offline
ledger supplies private paths only. Verdict authority stays with the original
runner, including after a missing final motion receipt. No model or simulator.
"""

import hashlib
import json
from collections import Counter
from pathlib import Path

PUBLIC = Path(__file__).resolve().parents[1] / "docs" / "qwen3" / "first30"
PINS = ("rua", "driver", "driver_twin", "model", "weights", "local_only")
VERDICTS = {"success": True, "failure": False, "unscored": None}
IDENTITY = ("id", "group", "bench", "task", "condition", "seed", "source")
RECEIPT = {
    "result": "status",
    "steps": "steps",
    "end": "actual_mm",
    "angle_mrad": "orientation_error_mrad",
    "stage": "stage",
    "gap": "opening_mm",
    "goal": "target_mm",
}


def _check(ok, why):
    if not ok:
        raise ValueError(why)


def _match(row, **fields):
    for k, value in fields.items():
        # False/0 and True/1 are different data on this wire.
        _check(type(row[k]) is type(value) and row[k] == value, f"mismatched {k}")


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _load(path, digest=None):
    data = path.read_bytes()
    if digest is not None:
        _check(_digest(data) == digest, "artifact hash mismatch")
    if path.suffix == ".jsonl":
        return [json.loads(line) for line in data.splitlines() if line.strip()]
    return json.loads(data)


def _index(rows):
    result, tasks = {}, set()
    for row in rows:
        i = row["id"]
        _check(type(i) is int and type(row["seed"]) is int, "invalid id or seed")
        # The frozen design allows one attempt per task, even across seeds.
        key = (row["group"], row["task"])
        _check(i not in result and key not in tasks, "duplicate sample")
        result[i] = row
        tasks.add(key)
    _check(result, "empty sample set")
    return result


def _shards(directory, manifest_hash, versions):
    rows, groups = [], set()
    for path in sorted((directory / "by-bench").glob("*.json")):
        shard = _load(path)
        group = shard["group"]
        _check(group not in groups and shard["results"], "empty or repeated shard")
        groups.add(group)
        _match(shard["schema"], manifest_sha256=manifest_hash, protocol="first30-disjoint-v1", **versions)
        for r in shard["results"]:
            _match(r, group=group)
            rows.append(r)
    return _index(rows)


def _one(matches):
    selected = list(matches)
    _check(len(selected) == 1, "missing or ambiguous raw trial")
    return selected[0]


def _cpu(rows, path, r, evidence, versions):
    plan = _load(path.with_name("plan.json"))
    _match(plan, revision=versions["rua"], driver_revision=versions["driver"], model=versions["model"])

    def task(row):
        if r["group"] == "libero":
            return f"{row['suite']}/{row['task_id']}"
        return row["task_id"]

    # Whole ledgers can be shared. Select a single raw trial before checking
    # its verdict. Unrelated blocked entries do not represent scored attempts.
    row = _one(t for t in rows if task(t) == r["task"] and t["trial"] == 0)
    _match(
        row,
        seed=r["seed"],
        success=r["success"],
        steps=r["commands"],
        session=Path(evidence["trace"]).parent.name,
        end=r["reason"],
    )
    if r["group"] == "casa":
        _match(row, suite="robocasa365", split=r["condition"])
    else:
        _match(r, condition=f"trial{row['trial']}")
        if r["group"] == "suite":
            _match(row, suite="robosuite")
    _check((row["end"] == "success") == (row["success"] is True), "contradictory terminal state")


def _native(row, r, e, versions, root):
    _match(
        row,
        valid=True,
        native_suite_validation=True,
        official_summary_rechecked=True,
        submitted=False,
        project_dirty=False,
        project_revision=versions["rua"],
        status=r["status"],
        native_verdict=r["success"],
        score=r["native_score"],
        points=r["milestones"],
    )
    scene, mode = r["condition"].split("/")
    _match(row["trial"], task=r["task"], seed=r["seed"], scene=scene, mode=mode)
    cohort = root.with_name("campaign" + r["source"])
    plan = _load(cohort / "panda.json")
    _match(plan, revision=versions["rua"], driver=versions["driver"], model=versions["model"])
    name = Path(e["result"]["artifact"]).parent.name
    _check(Path(e["trace"]).parent.parent.name == name, "mixed native attempts")
    job = {"task": r["task"], "name": name, "seed": r["seed"], "scene": scene}
    _match(_one(t for t in plan["jobs"] if t["name"] == name), **job)
    result = _one(t for t in _load(cohort / "native.jsonl") if t["task"] == r["task"])
    _match(result, status=r["status"], score=r["native_score"], **job)


def _twin(row, r, versions):
    profile, instructions = r["condition"].split("/")
    _match(
        row,
        task=r["task"],
        seed=r["seed"],
        profile=profile,
        instructions=instructions,
        rua=versions["rua"],
        driver=versions["driver_twin"],
        model=versions["model"],
        official_submission=False,
        commands_received=r["commands"],
        status=r["status"],
        episodes_verified=0,
        successes=None,
        blocked=r["reason"],
    )
    _match(r, success=None)


def _robot(rows, path, r, evidence, versions, root):
    plan = _load(root / "robots-plan.json")
    _match(
        plan,
        rua=versions["rua"],
        model=versions["model"],
        weights_sha256=versions["weights"],
        driver={"dojo": versions["driver"], "twin": versions["driver_twin"]},
        official_submission=False,
    )
    if path.name in {"dojo-fair.jsonl", "twin.jsonl"}:
        _check(r["task"] in plan["prior"][r["group"]], "unknown prior trial")
    else:
        job = _one(t for t in plan["jobs"][r["group"]] if t["task"] == r["task"])
        _match(job, seed=r["seed"])
    if path.name == "dojo-fair.jsonl":
        row = _one(t for t in rows if t["phase"] == "result" and t["task"] == r["task"])
        _match(row, seed=r["seed"], kind="uncertain", reason=r["reason"], pin=plan["dojo_pin"])
        _match(r, success=None)
        return
    if path.name == "twin.jsonl":
        _twin(_one(t for t in rows if t["task"] == r["task"]), r, versions)
        return

    row = _one(t for t in rows if t["task"] == r["task"] and t["group"] == r["group"])
    _match(
        row,
        seed=r["seed"],
        success=r["success"],
        official_submission=False,
        commands=r["commands"],
        status=r["status"],
        reason=evidence["result"]["reason"],
    )
    folder = Path(row["result_path"])
    _check(folder.name == row["attempt"], "mixed robot attempts")
    digests = r["evidence_sha256"]
    for name, digest in digests.items():
        _check(
            Path(name).name == name and _digest((folder / name).read_bytes()) == digest,
            "auxiliary hash mismatch",
        )
    if r["group"] == "twin":
        _check({"commands.jsonl", "request.json", "result.json"} <= digests.keys(), "missing robot proof")
        result = _load(folder / "result.json")
        _match(result, attempt=row["attempt"])
        _twin(result, r, versions)
        return

    # A native zero with an error, before the first command, is unscored.
    _check(
        {"commands.jsonl", "control.jsonl", "episodes.json", "_result.json"} <= digests.keys(),
        "missing zero-step proof",
    )
    _match(r, commands=0, success=None, reset_verified=True)
    reset, refusal = _load(folder / "commands.jsonl")
    start, error = _load(folder / "control.jsonl")
    _match(reset, event="reset", commands=0)
    _match(refusal, event="refusal", commands=0, reason=r["reason"], episode=reset["episode"])
    _match(start, event="start", actions=0)
    _match(error, event="error", actions=0, attempt=start["attempt"])
    _match(_load(folder / "episodes.json"), status="unscored")
    _check(_one(_load(folder / "_result.json")["details"].values())["error"], "missing native error")


def _trace(r, e):
    _match(e["summary"], closed=True, partial_line=False)
    for field in ("instruction", "queries", "budget", "observations", "motion", "tools", "visibility"):
        _match(e["summary"], **{field: r[field]})
    events = _load(Path(e["trace"]), r["agent_sha256"])
    counts = Counter(t["event"] for t in events)
    _check(counts == e["summary"]["event_counts"], "trace counts mismatch")
    _match(events[0], event="begin", instruction=r["instruction"])
    _match(events[-1], event="end", remaining=r["budget"]["remaining"], failed=r["budget"]["session_failed"])
    _match(
        r["budget"],
        used=r["commands"],
        dispatched=counts["dispatch"],
        receipts=counts["motion"],
        unverified=counts["motion_unverified"],
        stream_closed=bool(counts["stream_closed"]),
    )
    observations = {t["seq"]: t for t in events if t["event"] == "observe"}
    _check(len(observations) == counts["observe"], "duplicate observation")
    actions = [t for t in events if t["event"] == "dispatch"]
    replies = [t for t in events if t["event"] in {"motion", "motion_unverified"}]
    turns = zip(r["steps"], e["summary"]["turns"], actions, replies, strict=True)
    for i, (step, archived, dispatch, result) in enumerate(turns, 1):
        _match(dispatch, seq=i - 1)
        _match(result, seq=i)
        action = dispatch["action"]
        unverified = result["event"] == "motion_unverified"
        reply = {} if unverified else result["receipt"]
        _match(
            archived,
            turn=i,
            dispatch_seq=i - 1,
            action=action,
            receipt=None if unverified else reply,
            unverified=result if unverified else None,
            before=observations[i - 1],
            after=observations.get(i, {}),
            options=step["options"],
            displayed_rank=step["rank"],
            rejections=step["rejections"],
        )
        _match(
            step,
            turn=i,
            skill=action["skill"],
            arguments=action["args"],
            **{k: reply.get(v) for k, v in RECEIPT.items()},
        )


def _trial(r, e, versions, root):
    f = e["result"]
    _match(r, success=VERDICTS[r["status"]])
    _match(e, status=r["status"])
    _match(f, success=r["success"], seed=r["seed"], commands=r["commands"], score=r["native_score"])
    _check(type(r["commands"]) is int and r["commands"] >= 0, "invalid command count")
    digest = r["raw_sha256"]
    _check(digest, "missing raw hash")
    path = Path(f["artifact"])
    raw = _load(path, digest)
    if r["group"] in {"suite", "libero", "casa"}:
        _cpu(raw, path, r, e, versions)
    elif r["group"] == "native":
        _native(raw, r, e, versions, root)
    elif r["group"] in {"dojo", "twin"}:
        _robot(raw, path, r, e, versions, root)
    else:
        raise ValueError("unknown runner")
    if r["commands"] == 0:
        _check(
            r["group"] == "dojo"
            and path.name == "robots.jsonl"
            and not r["steps"]
            and not r.get("agent_sha256")
            and not e.get("trace"),
            "invalid zero-step trial",
        )
    else:
        _check(r.get("agent_sha256"), "missing agent hash")
        _trace(r, e)


def audit(records, evidence_path, *, public_dir=PUBLIC):
    """Require an exact frozen join or raise ValueError. Never emit local paths."""
    try:
        evidence_path = Path(evidence_path)
        public_dir = Path(public_dir)
        ledger = evidence_path.read_bytes()
        manifest = evidence_path.with_name("manifest.json").read_bytes()
        digest = _digest(manifest)
        _check(_digest((public_dir / "manifest.json").read_bytes()) == digest, "manifest mismatch")
        plan = json.loads(manifest)
        versions = {k: plan[k] for k in PINS}
        _match(versions, local_only=True)
        tasks = _index(plan["tasks"])
        private = _index(json.loads(ledger))
        public = _shards(public_dir, digest, versions)
        supplied = _index(records)
        _check(tasks.keys() == private.keys() == public.keys() == supplied.keys(), "incomplete sample set")
        seen_traces, closed, zero = set(), [], []
        statuses = Counter()
        for i in sorted(tasks):
            r, e = supplied[i], private[i]
            identity = {k: tasks[i][k] for k in IDENTITY}
            _match(r, **identity)
            _match(e, **identity)
            _check(r == public[i], "record differs from published shard")
            _trial(r, e, versions, evidence_path.parent)
            statuses[r["status"]] += 1
            if r["commands"] == 0:
                zero.append(i)
            else:
                _check(r["agent_sha256"] not in seen_traces, "duplicate agent trace")
                seen_traces.add(r["agent_sha256"])
                if r["success"] is True and r["budget"]["stream_closed"]:
                    closed.append(i)
        return {
            "ok": True,
            "samples": len(records),
            "unique_samples": len(tasks),
            "statuses": {s: statuses[s] for s in VERDICTS},
            "raw_verified": len(tasks),
            "agent_verified": len(seen_traces),
            "turns_verified": sum(len(row["steps"]) for row in records),
            "success_after_stream_close": closed,
            "zero_step_unscored": zero,
            "manifest_sha256": digest,
            "evidence_sha256": _digest(ledger),
            "versions": versions,
        }
    except (OSError, KeyError, TypeError, IndexError, AttributeError, json.JSONDecodeError) as exc:
        raise ValueError("incomplete or malformed frozen evidence") from exc
