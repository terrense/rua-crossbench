"""Synthetic ledgers only. No local archive, simulation or inference dependencies."""

import hashlib
import json
from collections import Counter

import pytest

from tools.freeze_evidence import audit


def save(path, value):
    path.parent.mkdir(exist_ok=True, parents=True)
    if path.suffix == ".jsonl":
        data = "".join(json.dumps(r) + "\n" for r in value)
    else:
        data = json.dumps(value)
    path.write_bytes(data.encode())
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def frozen(tmp_path):
    root = tmp_path / "local"
    public = tmp_path / "published"
    versions = {
        "rua": "A",
        "driver": "B",
        "driver_twin": "C",
        "model": "Q",
        "weights": "W",
        "local_only": True,
    }
    one = {
        "id": 7,
        "group": "suite",
        "bench": "robosuite",
        "task": "example",
        "condition": "trial0",
        "seed": 0,
        "source": "X",
    }
    two = {
        "id": 8,
        "group": "dojo",
        "bench": "RoboDojo",
        "task": "other",
        "condition": "X5/pilot",
        "seed": 2,
        "source": "X",
    }
    plan = dict(tasks=[one, two], **versions)
    digest = save(root / "manifest.json", plan)
    save(public / "manifest.json", plan)
    schema = dict(manifest_sha256=digest, protocol="first30-disjoint-v1", **versions)

    save(root / "plan.json", {"revision": "A", "driver_revision": "B", "model": "Q"})
    episodes = root / "episodes.jsonl"
    raw = {
        "task_id": "example",
        "trial": 0,
        "seed": 0,
        "success": True,
        "steps": 1,
        "session": "run",
        "end": "success",
        "suite": "robosuite",
    }
    trace = root / "run" / "events.jsonl"
    events = [
        {"event": "begin", "instruction": "inspect"},
        {"event": "observe", "seq": 0},
        {"event": "dispatch", "seq": 0, "action": {"skill": "wait", "args": {"steps": 1}}},
        {"event": "stream_closed"},
        {"event": "motion_unverified", "seq": 1},
        {"event": "end", "remaining": 4, "failed": False},
    ]
    step = {
        "turn": 1,
        "options": [],
        "rank": None,
        "rejections": [],
        "skill": "wait",
        "arguments": {"steps": 1},
        "result": None,
        "steps": None,
        "end": None,
        "angle_mrad": None,
        "stage": None,
        "gap": None,
        "goal": None,
    }
    budget = {
        "used": 1,
        "remaining": 4,
        "dispatched": 1,
        "receipts": 0,
        "unverified": 1,
        "stream_closed": True,
        "session_failed": False,
    }
    common = {
        "instruction": "inspect",
        "queries": {},
        "observations": {},
        "motion": {},
        "tools": {},
        "visibility": {},
        "budget": budget,
    }
    winner = dict(
        one,
        status="success",
        success=True,
        commands=1,
        native_score=None,
        reason="success",
        raw_sha256=save(episodes, [raw]),
        agent_sha256=save(trace, events),
        steps=[step],
        **common,
    )
    logged = dict(
        one,
        status="success",
        result={"seed": 0, "success": True, "commands": 1, "score": None, "artifact": str(episodes)},
        trace=str(trace),
        summary=dict(
            common,
            closed=True,
            partial_line=False,
            event_counts=Counter(v["event"] for v in events),
            turns=[
                {
                    "turn": 1,
                    "dispatch_seq": 0,
                    "action": events[2]["action"],
                    "receipt": None,
                    "unverified": events[4],
                    "before": events[1],
                    "after": {},
                    "options": [],
                    "displayed_rank": None,
                    "rejections": [],
                }
            ],
        ),
    )

    save(
        root / "robots-plan.json",
        {
            "rua": "A",
            "model": "Q",
            "weights_sha256": "W",
            "official_submission": False,
            "driver": {"dojo": "B", "twin": "C"},
            "jobs": {"dojo": [two]},
        },
    )
    robots = root / "robots.jsonl"
    folder = root / "attempt"
    row = {
        "task": "other",
        "group": "dojo",
        "seed": 2,
        "success": None,
        "commands": 0,
        "official_submission": False,
        "reason": "no score",
        "status": "unscored",
        "attempt": "attempt",
        "result_path": str(folder),
    }
    files = {
        "commands.jsonl": [
            {"event": "reset", "commands": 0, "episode": 1},
            {"event": "refusal", "commands": 0, "episode": 1, "reason": "missing"},
        ],
        "control.jsonl": [
            {"event": "start", "attempt": "a", "actions": 0},
            {"event": "error", "attempt": "a", "actions": 0},
        ],
        "episodes.json": {"status": "unscored"},
        "_result.json": {"score": 0, "details": {"0": {"error": "sensor error", "success": False}}},
    }
    unscored = dict(
        two,
        status="unscored",
        success=None,
        native_score=None,
        reason="missing",
        commands=0,
        reset_verified=True,
        steps=[],
        raw_sha256=save(robots, [row]),
        evidence_sha256={k: save(folder / k, v) for k, v in files.items()},
    )
    zero = dict(
        two,
        status="unscored",
        result={
            "seed": 2,
            "success": None,
            "commands": 0,
            "score": None,
            "artifact": str(robots),
            "reason": "no score",
        },
    )
    save(root / "evidence.json", [zero, logged])
    for r in (winner, unscored):
        save(
            public / "by-bench" / (r["group"] + ".json"),
            {"schema": schema, "group": r["group"], "results": [r]},
        )

    return [winner, unscored], root / "evidence.json", public


def test_runner_verdict_survives_stream_close_and_zero_is_unscored(frozen):
    records, path, public = frozen
    before = path.read_bytes()
    report = audit(records, path, public_dir=public)
    assert report["statuses"] == {"success": 1, "failure": 0, "unscored": 1}
    assert report["success_after_stream_close"] == [7]
    assert report["zero_step_unscored"] == [8]
    assert report["raw_verified"] == 2 and report["agent_verified"] == 1
    assert report["turns_verified"] == 1
    assert str(path.parent) not in json.dumps(report)
    assert path.read_bytes() == before


def test_private_observation_must_match_frozen_trace(frozen):
    records, path, public = frozen
    archive = json.loads(path.read_bytes())
    archive[-1]["summary"]["turns"][0]["before"]["invented"] = True
    save(path, archive)
    with pytest.raises(ValueError, match="before"):
        audit(records, path, public_dir=public)


@pytest.mark.parametrize(
    "case", ["missing", "same_id", "refill_seed", "wrong_seed", "false_as_int", "edited_step"]
)
def test_reject_record_drift(frozen, case):
    records, path, public = frozen
    if case == "missing":
        records.pop()
    elif case == "same_id":
        records.append(dict(records[0], task="different"))
    elif case == "refill_seed":
        records.append(dict(records[0], seed=1, id=9))
    elif case == "wrong_seed":
        records[0]["seed"] = 9
    elif case == "false_as_int":
        records[0]["success"] = 1
    else:
        records[0]["steps"][0]["result"] = "reached"
    with pytest.raises(ValueError):
        audit(records, path, public_dir=public)


@pytest.mark.parametrize(
    "name", ["episodes.jsonl", "run/events.jsonl", "attempt/control.jsonl", "manifest.json"]
)
def test_byte_change_even_if_json_equivalent(frozen, name):
    records, path, public = frozen
    target = path.parent / name
    target.write_bytes(target.read_bytes() + b" ")
    with pytest.raises(ValueError):
        audit(records, path, public_dir=public)


@pytest.mark.parametrize(
    "case", ["shard_version", "worker_version", "raw_verdict", "ambiguous_raw", "invented_reply"]
)
def test_consistency_checks_beyond_hashes(frozen, case):
    records, path, public = frozen
    shard_path = public / "by-bench" / "suite.json"
    shard = json.loads(shard_path.read_bytes())
    if case == "shard_version":
        shard["schema"]["weights"] = "new-model"
    elif case == "worker_version":
        save(path.parent / "plan.json", {"revision": "A", "driver_revision": "new-driver", "model": "Q"})
    elif case == "invented_reply":
        records[0]["steps"][0]["result"] = "reached"
    else:
        episodes = path.parent / "episodes.jsonl"
        raw = json.loads(episodes.read_bytes())
        rows = [dict(raw, success=False)] if case == "raw_verdict" else [raw, raw]
        records[0]["raw_sha256"] = save(episodes, rows)
    shard["results"] = [records[0]]
    save(shard_path, shard)
    with pytest.raises(ValueError):
        audit(records, path, public_dir=public)
