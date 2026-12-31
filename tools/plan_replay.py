"""Read-only audit of archived language and action records with the selected RUA.

The caller supplies a local evidence index and selects RUA on the import path.
No policy session, model, environment or evaluation backend is created.
"""

import hashlib
import itertools
import json
from collections import Counter
from pathlib import Path

from agent_harness.manipulation import focus, task_plan


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _public_frame(obs):
    return {
        "opening_mm": obs["opening_mm"],
        "carried": obs["carried"],
        "identity": obs.get("identity"),
        "matches": {k: {"status": v[0]} for k, v in obs.get("matches", {}).items()},
    }


def _by_seq(events, tag):
    selected = [r for r in events if r["event"] == tag]
    by_seq = {r["seq"]: r for r in selected}
    _require(len(selected) == len(by_seq), f"duplicate {tag} sequence")
    return by_seq


def _replay(record, events):
    budget = record["budget"]
    _require(
        events and events[0]["event"] == "begin" and events[-1]["event"] == "end",
        "incomplete event stream",
    )
    begin = events[0]
    _require(
        begin["instruction"] == record["instruction"]
        and begin["horizon"] == budget["horizon"]
        and begin["turns"] == budget["turns"]
        and events[-1]["remaining"] == budget["remaining"]
        and begin["horizon"] - events[-1]["remaining"] == record["commands"],
        "instruction or control budget mismatch",
    )
    _require(
        all(type(r["seq"]) is int and r["seq"] >= 0 for r in events)
        and all(a["seq"] <= b["seq"] for a, b in itertools.pairwise(events)),
        "invalid event sequence",
    )
    instruction = begin["instruction"]
    dispatch = _by_seq(events, "dispatch")
    receipts = _by_seq(events, "motion")
    missing = _by_seq(events, "motion_unverified")
    observations = _by_seq(events, "observe")
    refocus = _by_seq(events, "refocus")
    n = len(dispatch)
    _require(
        n == len(record["steps"]) == budget["dispatched"] == events[-1]["seq"]
        and set(dispatch) == set(range(n))
        and len(receipts) == budget["receipts"]
        and len(missing) == budget["unverified"]
        and set(missing) <= {n}
        and not set(missing).intersection(receipts)
        and set(receipts).union(missing) == set(range(1, n + 1))
        and set(observations) == {0, *receipts}
        and set(refocus) <= set(receipts).intersection(dispatch),
        "decision or receipt sequence mismatch",
    )
    queries = [r["phrases"] for r in events if r["event"] == "queries"]
    _require(queries == [record["queries"]], "language triple mismatch")
    old = queries[0]
    plan = task_plan.TaskPlan(
        instruction, task_plan.PlanStep.extract(instruction, old, {})
    )
    ctx = plan.context()
    corrections = [k for k in old if old[k] != ctx["active"][k]]
    checks = Counter()
    reviews = []
    state = focus.TransferFocus(instruction)
    used = sum(1 for r in events if r["event"] == "visibility_probe")
    for seq, step in enumerate(record["steps"]):
        act = dispatch[seq]["action"]
        before = _public_frame(observations[seq])
        _require(
            step["turn"] == seq + 1
            and step["skill"] == act["skill"]
            and step["arguments"] == act["args"]
            and step["before_gap"] == before["opening_mm"],
            "archived command mismatch",
        )
        if seq + 1 in missing:
            _require(step["result"] is None, "unverified action has a result")
            checks["missing_receipt"] += 1
            continue
        m = receipts[seq + 1]["receipt"]
        _require(
            m["skill"] == act["skill"]
            and step["result"] == m["status"]
            and step["stage"] == m.get("stage")
            and step["steps"] == m["steps"]
            and step["goal"] == m.get("target_mm")
            and step["end"] == m.get("actual_mm")
            and step["gap"] == m.get("opening_mm"),
            "archived motion mismatch",
        )
        after = dict(_public_frame(observations[seq + 1]), execution=m)
        checks["paired_receipts"] += 1
        used += m["steps"]
        _require(used <= budget["used"], "control horizon exceeded")
        if seq + 1 not in dispatch:
            # The final observation does not trigger a new planning call.
            checks["terminal_receipts"] += 1
            continue
        after["remaining"] = begin["horizon"] - used
        _require(after["remaining"] > 0, "decision after control horizon")
        state.remember(act, before)
        release = focus.released(state.pending, after)
        # Current association precedes a request to change visual referents.
        request = plan.review(after, released=release)
        if plan.challenge == "reacquire":
            checks["reacquire"] += 1
        if request is not None:
            reviews.append(seq + 1)
        if seq + 1 in refocus:
            _require(release, "refocus without recorded release")
            new = refocus[seq + 1]["phrases"]
            plan.revise(task_plan.PlanStep.extract(instruction, new, {}))
            checks["recorded_refocus"] += 1
        plan.observe(after)
        if release:
            _require(
                plan.progress == "transfer_unverified", "unverified transfer credited"
            )
            checks["transfer_unverified"] += 1
        checks["reviewed_receipts"] += 1
        _require(
            plan.progress
            in {
                "unverified",
                "contact_only",
                "transfer_unverified",
                "effect_unverified",
                "interrupted",
            },
            "unverified effect credited",
        )
    _require(len(reviews) <= task_plan.MAX_REVISIONS, "review budget exceeded")
    return {
        "checks": dict(checks),
        "changed_roles": corrections,
        "actor_hint": ctx["actor"],
        "quantities": ctx["quantities"],
        "review_after": reviews,
    }


def evaluate(records, evidence_path):
    """Return JSON-ready audit data. 'verified' refers to the trace, not the task."""
    index = json.loads(evidence_path.read_bytes())
    by_id = {row["id"]: row for row in index}
    _require(
        len(index) == len(by_id) == len(records)
        and len({r["id"] for r in records}) == len(records)
        and set(by_id) == {r["id"] for r in records},
        "evidence manifest mismatch",
    )
    skipped, details, aggregate = [], [], Counter()
    for r in sorted(records, key=lambda row: row["id"]):
        item = by_id[r["id"]]
        _require(
            all(
                r[k] == item[k]
                for k in (
                    "group",
                    "bench",
                    "task",
                    "seed",
                    "condition",
                    "source",
                    "status",
                )
            ),
            "evidence identity mismatch",
        )
        if not item.get("trace"):
            _require(
                r["commands"] == 0
                and r["status"] == "unscored"
                and not r.get("queries")
                and not r["steps"]
                and not r.get("agent_sha256"),
                "missing action trace",
            )
            reason = "no_language_or_actions"
            skipped.append({"id": r["id"], "reason": reason})
            details.append(
                {
                    "id": r["id"],
                    "sha256": None,
                    "status": "skipped",
                    "reason": reason,
                    "checks": {},
                    "changed_roles": [],
                    "actor_hint": None,
                    "quantities": [],
                    "review_after": [],
                }
            )
            continue
        content = Path(item["trace"]).read_bytes()
        digest = hashlib.sha256(content).hexdigest()
        _require(digest == r["agent_sha256"], "agent trace SHA-256 mismatch")
        events = [json.loads(line) for line in content.splitlines() if line.strip()]
        result = _replay(r, events)
        aggregate.update(result["checks"])
        details.append(dict(id=r["id"], sha256=digest, status="verified", **result))
    return {
        "mode": "Recorded triples and receipts only. Review requests are counted without calling a model.",
        "cases": len(records),
        "triples": len(details) - len(skipped),
        "skipped": skipped,
        "checks": dict(aggregate),
        "changed_roles": {
            str(r["id"]): r["changed_roles"] for r in details if r["changed_roles"]
        },
        "quantities": {
            str(r["id"]): r["quantities"] for r in details if r["quantities"]
        },
        "actor_hints": {
            str(r["id"]): r["actor_hint"] for r in details if r["actor_hint"]
        },
        "review_count": sum(len(r["review_after"]) for r in details),
        "review_after": {
            str(r["id"]): r["review_after"] for r in details if r["review_after"]
        },
        "rows": details,
    }
