"""Count pick options and dispatches in digest-matched local RUA traces.

Proposal menus, model suggestions and final shortlists are different sets.
Only explicit contact_proposal events count as off-menu suggestions. An added
visual option is a regular menu item. Dispatch records a skill request, not
grasp success. Region totals count sightings, not distinct objects.
"""

import argparse
import hashlib
import json
import re
from collections import Counter
from pathlib import Path


def pick_kind(name):
    if name.startswith(("grasp_", "angle")):
        return "grasp"
    if name.startswith("rim_"):
        return "rim"
    if name == "contact_refined":
        return "refined"
    return None


def decision_counts(seq, events):
    view = events["observe"]
    proposal, selection = events["proposal"], events["selection"]
    menu = proposal["candidates"]
    proposed = [proposal["choice"][key] for key in ("first", "second")]
    shortlist = selection["candidates"]
    selected = selection["choice"]["first"]
    if not all(
        isinstance(names, list)
        and all(isinstance(name, str) for name in names)
        and len(set(names)) == len(names)
        for names in (menu, proposed, shortlist)
    ):
        raise ValueError("invalid candidate list")
    if not set(proposed) <= set(menu) or selected not in shortlist:
        raise ValueError("decision outside recorded choices")
    attempts = events.get("contacts", [])
    retries = int("contact_retry" in events)
    if len(attempts) > 1 or retries > len(attempts):
        raise ValueError("invalid contact attempts")
    accepted = sum(attempts)
    if ("contact_refined" in shortlist) != bool(accepted):
        raise ValueError("contact admission mismatch")
    dispatched = events["dispatch"]["action"]["skill"] == "grasp"
    kind = pick_kind(selected)
    if bool(kind) != dispatched:
        raise ValueError("pick selection and dispatch disagree")
    for key in ("regions", "graspable_regions"):
        if type(view.get(key)) is not int or view[key] < 0:
            raise ValueError("missing or invalid region counts")
    kinds = Counter(map(pick_kind, menu))
    return {
        "seq": seq,
        "regions": view["regions"],
        "graspable_regions": view["graspable_regions"],
        "grasp_candidates": kinds["grasp"],
        "rim_candidates": kinds["rim"],
        "proposed_picks": sum(bool(pick_kind(n)) for n in proposed),
        "shortlisted_picks": sum(bool(pick_kind(n)) for n in shortlist),
        "selected_picks": int(bool(kind)),
        "dispatched_picks": int(dispatched),
        "off_menu_proposals": len(attempts),
        **({"off_menu_retries": retries} if retries else {}),
        "off_menu_accepted": accepted,
        "off_menu_dispatched": int(kind == "refined" and dispatched),
    }


def summarize(data):
    """Group source events by dispatch sequence, excluding the terminal view."""
    pending = {}
    decisions = []
    for line in data.splitlines():
        event = json.loads(line)
        kind = event["event"]
        if kind not in {"observe", "decision", "dispatch", "contact_proposal", "contact_retry"}:
            continue
        if event["seq"] != len(decisions):
            raise ValueError("unexpected decision sequence")
        if kind == "contact_proposal":
            if type(event.get("accepted")) is not bool:
                raise ValueError("missing contact admission")
            pending.setdefault("contacts", []).append(event["accepted"])
            continue
        if kind == "contact_retry" and "contacts" in pending:
            raise ValueError("late contact retry")
        if kind == "decision":
            kind = event["stage"]
            if kind not in {"proposal", "selection"}:
                continue
        if kind in pending:
            raise ValueError("duplicate decision event")
        pending[kind] = event
        if kind == "dispatch":
            if not {"observe", "proposal", "selection"} <= pending.keys():
                raise ValueError("incomplete decision")
            decisions.append(decision_counts(event["seq"], pending))
            pending = {}
    if not decisions or pending.keys() - {"observe"}:
        raise ValueError("unfinished decision")
    return decisions


def totals(decisions):
    counts = Counter()
    for row in decisions:
        counts.update({key: value for key, value in row.items() if key != "seq"})
        counts["decisions"] += 1
        counts["turns_with_pick"] += int(
            row["grasp_candidates"] + row["rim_candidates"] > 0
        )
        counts["turns_proposing_pick"] += int(row["proposed_picks"] > 0)
        counts["turns_shortlisting_pick"] += int(row["shortlisted_picks"] > 0)
    return dict(counts)


def audit(run_dir, episodes):
    requested = {}
    for path in episodes:
        record = json.loads(path.read_bytes())
        name = record["id"]
        digest = record["trace"]["sha256"]
        if not re.fullmatch(r"[A-Za-z0-9_-]+", name) or not re.fullmatch(
            r"[a-f0-9]{64}", digest
        ):
            raise ValueError("invalid public episode reference")
        if name in requested or digest in requested.values():
            raise ValueError("duplicate episode or trace")
        requested[name] = digest
    missing = set(requested.values())
    matched = {}
    for path in run_dir.rglob("events.jsonl"):
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
            if digest not in missing:
                continue
            stream.seek(0)
            data = stream.read()
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError("trace changed during audit")
        matched[digest] = summarize(data)
        missing.remove(digest)
        if not missing:
            break
    if missing or not requested:
        raise ValueError("missing digest-matched trace")
    reports = [
        {
            "id": name,
            "trace_sha256": digest,
            "summary": totals(matched[digest]),
            "decisions": matched[digest],
        }
        for name, digest in requested.items()
    ]
    counts = totals(row for rows in matched.values() for row in rows)
    return {"summary": {"episodes": len(reports), **counts}, "episodes": reports}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_dir", type=Path)
    parser.add_argument("--episodes", type=Path, nargs="+", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    report = audit(args.run_dir, args.episodes)
    with args.out.open("x", encoding="utf8", newline="\n") as out:
        print(json.dumps(report, indent=2), file=out)
    print(json.dumps(report["summary"]))
