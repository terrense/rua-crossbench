"""Offline consistency audit of the four paired RGB pilot episodes.

    python -B tools/check_pair.py runs/flash02 --out docs/flash02/audit.json
    python -B tools/check_pair.py docs/flash02/evidence

Requires the input PNGs, not the recording or simulator. An internally
consistent transcript is not a signed receipt or a physics verification.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.audit_requests import (Invalid, LIBERO_REV, TASK, check, check_step, encode,
                                  keys, lines, local, probes, read, readings, request_hash,
                                  same, sha)

# This pins prompts, settings, budget, version manifest and episode order.
PROTOCOL = "4b7a17269c85e77a8858882ce6cb0f5524c8691501e5a82b11a7956151028595"
REPAIR = "\n上一回答格式无效，严格使用所要求的结构、整数范围和不同的候选。"
# Frozen before resuming the rejected diagnostic proposal. Includes all twelve
# original API rows through the second invalid answer (not just their prompts).
BREAKPOINT = ("diagnostic-rua", 5)
PREFIX_COUNT = 12
PREFIX_SHA = "1278dec92866afe2201d10a4bf15d114c032067d5bc4bbe6d9d21bb47d0db056"
TOKENS = ("prompt_tokens", "completion_tokens", "total_tokens")


def rgb_frame(folder, seq, row, stroke, limit):
    """Rebuild an allowlisted frame. RGB-derived estimates are measurements."""
    stem = f"{seq:02d}"
    payload = read(folder / f"{stem}.json")
    data = payload["view"]["data"]
    boxes = data["regions"]
    check(type(boxes) is list and len(boxes) <= 10, "region count")
    for i, box in enumerate(boxes, 1):
        keys(box, "id u v width_px height_px width_mm z_hint_mm xyz_mm kind split")
        same(box["id"], i, "region id")
        check(box["kind"] in ("wide", "elongated", "round_top", "compact")
              and type(box["split"]) is bool, "region class")
        check(all(type(box[k]) is int for k in ("u", "v", "width_px", "height_px", "width_mm", "z_hint_mm"))
              and max(box["u"], box["v"]) <= 999 and min(box["u"], box["v"]) >= 0
              and 16 <= box["z_hint_mm"] <= 160 and 0 < box["width_px"] <= 300
              and 0 < box["height_px"] <= 300 and box["width_mm"] >= 0, "region dimensions")
        xyz = box["xyz_mm"]
        check(type(xyz) is list and len(xyz) == 3 and all(type(v) is int for v in xyz)
              and max(map(abs, xyz[:2])) < 440 and xyz[2] == box["z_hint_mm"], "region coordinates")
    check(type(data["hand_pixels"]) is int and 0 <= data["hand_pixels"] <= 1000
          and type(data["carried"]) is bool, "visual estimate")
    images = []
    sizes = ((768, 768), (768, 768), (1200, 324 * max(1, (len(boxes)+3)//4)))
    for index, (width, height) in enumerate(sizes):
        b = local(folder / f"{stem}-{index}.png").read_bytes()
        header = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + width.to_bytes(4, "big") + height.to_bytes(4, "big")
        check(b.startswith(header + b"\x08\x02") and b.endswith(b"IEND\xaeB\x60\x82"), "RGB PNG shape")
        images.append(b)
    public = dict(**readings(row["before"]), instruction=TASK, remaining=limit-row["start"],
                  hand_pixels=data["hand_pixels"], carried=data["carried"],
                  regions=boxes, images=[sha(pic) for pic in images])
    if stroke is not None:
        public["stroke"] = stroke
    return dict(seq=seq, data=public), payload, images


def usage(calls):
    return {k: sum(c["usage"][k] for c in calls) for k in TOKENS}


def response(stream, conf, seq, stage, payload, images, decode, *, resumed=False):
    """Retry only after a rejected answer. One audited proposal had extra retries."""
    limit = 4 if resumed and seq == BREAKPOINT[1] and stage == "proposal" else 1
    for attempt in range(limit + 1):
        repair = attempt > 0
        call = next(stream, None)
        check(call is not None, "missing API response")
        keys(call, "seq stage model usage api_ms repair raw request_sha256")
        same([call["seq"], call["stage"], call["repair"]], [seq, stage, repair], "stage or repair order")
        same(call["model"], conf["settings"]["model"], "non-pilot model")
        check(type(call["raw"]) is str and type(call["api_ms"]) is int and call["api_ms"] >= 0,
              "API record")
        tokens = call["usage"]
        check(all(type(tokens[k]) is int and tokens[k] >= 0 for k in TOKENS)
              and tokens["total_tokens"] == tokens["prompt_tokens"] + tokens["completion_tokens"]
              and tokens["prompt_tokens"] > 0, "API token accounting")
        system = conf["prompts"][stage] + (REPAIR if repair else "")
        hashed = request_hash(dict(settings=conf["settings"], system=system), payload, images)
        same(hashed, call["request_sha256"], "request SHA-256")
        try:
            return decode(call["raw"]), call
        except (ValueError, KeyError, TypeError):
            check(attempt < limit, "invalid repaired response")


def check_decision(folder, conf, seq, row, calls, rua, history, stroke, resumed):
    from bench import protocol, reason

    frame, request, images = rgb_frame(folder, seq, row, stroke, conf["steps"])
    public = reason.public(history, frame, rua)
    same(request, public, "view, public history or prefix memory")
    stream = iter(calls)
    if rua:
        options, first = response(stream, conf, seq, "proposal", public, images,
                                  reason.candidates, resumed=resumed)
        proposed = protocol.parse(first["raw"])["options"]
        branches = reason.review(history, frame, options)
        second = dict(**public, proposed=proposed, comparison=branches)
        same(read(folder / f"{seq:02d}-selection.json"), second, "comparison or proposal mismatch")
        selected, last = response(stream, conf, seq, "selection", second, images,
                                  lambda raw: reason.choose(raw, options))
        action = options[selected]
        same(row["proposed"], proposed, "proposal transcript")
        same(row["deliberation"], dict(**branches, selected=selected), "chosen index or branches")
        same(row["memory"], public["memory"], "memory transcript")
    else:
        check(set(public) == {"view", "history"}, "bare request schema")
        action, last = response(stream, conf, seq, "direct", public, images, protocol.interpret)
        options = [action]
    check(next(stream, None) is None, "extra API response")
    same(row["action"], action, "action disagrees with model output")
    same(row["raw"], last["raw"], "unmatched final response")
    same(row["model"], last["model"], "model mismatch")
    same(row["reason"], protocol.parse(last["raw"]).get("reason", ""), "reason mismatch")
    same(row["call_count"], len(calls), "call count")
    same(row["usage"], usage(calls), "token totals")
    same(row["request_sha256"], [c["request_sha256"] for c in calls], "request log")
    same(row["api_ms"], sum(c["api_ms"] for c in calls), "API duration")
    # Each request and the complete decision are rounded independently to milliseconds.
    check(type(row["elapsed_ms"]) is int and row["elapsed_ms"] >= 0
          and row["elapsed_ms"] + len(calls) >= row["api_ms"], "elapsed time")
    history.append(dict(frame=frame, action=action, options=options))


def terminal_bank(folder, history, latest, stroke, remaining):
    """The final view was never sent. Only its wrist evidence is recorded here."""
    from bench import recovery

    bank = read(folder / "bank.json")
    last = bank["summary"]["evidence"][-1]
    end = dict(seq=len(history), data=dict(**latest, stroke=stroke, instruction=TASK, remaining=remaining,
               carried=last["carried"], hand_pixels=last["hand_pixels"], regions=[]))
    summary = recovery.prepare(history, end)
    entries = recovery.export_bank(history, end)
    # Final regions are absent. Terminal-only lookup can depend on them, so
    # validate returned entries for provenance without asserting the exact hit set.
    if summary["suspect"] and history[-1]["action"]["skill"] == "grasp" and entries:
        recalled = bank["summary"]["recalled"]
        check(type(recalled) is list and len(recalled) <= 2, "terminal recall length")
        allowed = [dict(option=e["option"], observed_change=e["effect"],
                        verified_transitions=e["count"]) for e in entries]
        check(all(encode(x) in [encode(v) for v in allowed] for x in recalled), "terminal recall")
        summary["recalled"] = recalled
    same(bank, dict(visible_before_last=len(history)-1, entries=entries, summary=summary,
                    scope="Offline sensor-prefix audit through last action. Never imported."), "bank export")
    return len(entries)


def episode(folder, conf, name):
    condition, policy = name.split("-")
    rua = policy == "rua"
    folder = local(folder)
    check(not (folder / "aborted.json").exists(), "aborted episode")
    check(not any(folder.rglob("*.operator")), "operator input found")
    if not rua:
        check(not (folder / "bank.json").exists(), "bare memory export")
    result = read(folder / "result.json")
    check(re.fullmatch(r"[a-f0-9]{64}", result["initial"]), "initial digest")
    decisions = lines(folder / "decisions.jsonl")
    commands = lines(folder / "osc.jsonl")
    calls = lines(folder / "requests.jsonl")
    resumed = name == BREAKPOINT[0]
    if resumed:
        same(sha(encode(calls[:PREFIX_COUNT])), PREFIX_SHA, "original pre-resume requests changed")
    check(0 < len(decisions) <= conf["budget"] and len(commands) <= conf["steps"], "budget")
    inputs = local(folder / "input")
    suffixes = [".json", "-0.png", "-1.png", "-2.png"]
    if rua:
        suffixes.append("-selection.json")
    wanted = {f"{i:02d}{s}" for i in range(len(decisions)) for s in suffixes}
    check({p.name for p in inputs.iterdir()} == wanted, "unexpected or missing policy inputs")

    history, inhibited = [], []
    first_grasp = latest = stroke = None
    done = False
    cursor = next_call = 0
    for seq, row in enumerate(decisions):
        try:
            keys(row, "seq start end elapsed_ms before after stroke action usage api_ms call_count "
                      "model raw reason request_sha256" + (" deliberation proposed memory" if rua else ""))
            check(not done and cursor < conf["steps"], "post-terminal decision")
            same([row["seq"], row["start"]], [seq, cursor], "decision sequence")
            check(type(row["end"]) is int and cursor <= row["end"] <= len(commands), "step interval")
            if latest is not None:
                same(row["before"], latest, "observation continuity")
            latest = readings(row["before"])
            low = latest["xyz_mm"]
            count = row["call_count"]
            restart = (name, seq) == BREAKPOINT
            minimum, maximum = (4, 7) if restart else (2, 4) if rua else (1, 2)
            check(type(count) is int and minimum <= count <= maximum, "call range")
            check_decision(inputs, conf, seq, row, calls[next_call:next_call+count], rua, history, stroke,
                           resumed=restart)
            next_call += count

            if first_grasp is None and history[-1]["action"]["skill"] == "grasp":
                first_grasp = seq
            suppress = condition == "diagnostic" and seq == first_grasp
            while cursor < row["end"]:
                check(not done, "post-terminal control")
                step = commands[cursor]
                if check_step(step, cursor, seq, suppress):
                    inhibited.append(cursor+1)
                latest, done = step["reading"], step["done"]
                if latest["xyz_mm"][2] < low[2]:
                    low = latest["xyz_mm"]
                cursor += 1
            stroke = dict(low_xyz_mm=low, lift_mm=latest["xyz_mm"][2]-low[2])
            same(row["stroke"], stroke, "stroke telemetry")
            same(row["after"], latest, "final measurement")
        except Invalid as exc:
            raise Invalid(f"decision {seq}: {exc}") from None
    check(next_call == len(calls) and cursor == len(commands), "orphan calls or steps")
    check(done or cursor == conf["steps"] or len(history) == conf["budget"], "premature termination")
    stop = "official" if done else ("steps" if cursor == conf["steps"] else "calls")
    expected = dict(policy=policy, condition=condition, task=TASK, suite="libero_object",
                    task_index=0, init_index=0, seed=0, hz=20, settle=10, pin=LIBERO_REV,
                    initial=result["initial"], calls=len(history), steps=cursor, success=done,
                    stop=stop, inhibition_applied=bool(inhibited))
    same(result, expected, "result inconsistent with transcript")
    final_count = terminal_bank(folder, history, latest, stroke, conf["steps"]-cursor) if rua else None
    selected = [d["deliberation"]["selected"] for d in decisions] if rua else []
    info = dict(policy=policy, condition=condition, recorded_success=done, stop=stop, steps=cursor,
                decisions=len(history), requests=len(calls), stages=dict(Counter(c["stage"] for c in calls)),
                repairs=sum(c["repair"] for c in calls), request_sha256=[c["request_sha256"] for c in calls],
                first_grasp_seq=first_grasp, inhibited_osc_steps=inhibited, selected_indices=selected,
                nonfirst_selected=sum(i != 0 for i in selected),
                branches=sum(len(h["options"]) for h in history) if rua else 0,
                memory_prefixes_verified=len(history) if rua else 0,
                recall_decisions=[i for i, d in enumerate(decisions) if rua and d["memory"]["recalled"]],
                terminal_bank_entries=final_count, api_ms=sum(c["api_ms"] for c in calls),
                decision_ms=sum(row["elapsed_ms"] for row in decisions), **usage(calls))
    if resumed:
        additional = sum(c["stage"] == "proposal" and c["seq"] == BREAKPOINT[1]
                         for c in calls[PREFIX_COUNT:])
        check(1 <= additional <= 3, "unexpected resume size")
        info["resume"] = dict(seq=BREAKPOINT[1], stage="proposal", additional_repairs=additional,
                              original_requests=PREFIX_COUNT, original_requests_sha256=PREFIX_SHA)
    return result, info, history[0]["frame"]


def audit(root):
    conf = read(root / "protocol.json")
    same(sha(encode(conf)), PROTOCOL, "modified or unsupported protocol")
    # Verify the implementation used for offline recomputation before importing it.
    for module in ("__init__", "protocol", "reason", "recovery", "bank", "clone_verifier"):
        name = module + ".py"
        code = local(ROOT / "bench" / name).read_bytes().replace(b"\r\n", b"\n")
        same(sha(code), conf["code"][name], "recomputation code changed: " + name)
    isolation = probes(root)
    outcomes, episodes, first_requests = [], {}, {}
    first = None
    for name in conf["order"]:
        try:
            result, info, public = episode(root / name, conf, name)
            if outcomes:
                same(result["initial"], outcomes[0]["initial"], "initial sensor digest differs")
                same(public, first, "initial public frame differs")
            else:
                first = public
            digest = info["request_sha256"][0]
            same(digest, first_requests.setdefault(info["policy"], digest), "first prompt differs by condition")
            outcomes.append(result)
            episodes[name] = info
        except Invalid as exc:
            raise Invalid(f"{name}: {exc}") from None
    same(read(root / "summary.json"), outcomes, "summary disagreement")

    def total(field):
        return sum(e[field] for e in episodes.values())

    exposed = sum(bool(e["inhibited_osc_steps"]) for e in episodes.values())
    return dict(ok=True, protocol_sha256=PROTOCOL, isolation=isolation,
                model=conf["settings"]["model"], initial=outcomes[0]["initial"],
                first_public_frame_sha256=sha(encode(first)), max_decisions=conf["budget"],
                max_steps=conf["steps"], decisions_verified=total("decisions"),
                requests_verified=total("requests"), images_verified=3*total("decisions"),
                repairs=total("repairs"), commands_verified=total("steps"),
                branches_verified=total("branches"), prefixes_verified=total("memory_prefixes_verified"),
                diagnostic_exposed=exposed, both_diagnostics_exposed=exposed == 2,
                tokens={k: total(k) for k in TOKENS}, api_ms=total("api_ms"), episodes=episodes,
                scope="Recorded evidence consistency. No provider authentication, live isolation test or physics. "
                      "RGB-derived values and initial raw sensor hashes require render replay. Terminal bank "
                      "uses logged wrist evidence; terminal-only region recall cannot be independently rebuilt.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--out", type=Path, help="new report outside the evidence directory")
    args = parser.parse_args()
    root = args.root.resolve()
    if args.out:
        out = args.out.resolve()
        if out == root or root in out.parents or out.exists() or args.out.is_symlink():
            parser.error("choose a new output file outside the evidence directory")
    try:
        report = audit(root)
    except Invalid as exc:
        report = dict(ok=False, error=str(exc))
    except (KeyError, TypeError, IndexError, ValueError, OSError, RecursionError) as exc:
        report = dict(ok=False, error="missing or malformed evidence: " + type(exc).__name__)
    text = json.dumps(report, sort_keys=True, indent=2, allow_nan=False) + "\n"
    if args.out and report["ok"]:
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open("x", encoding="utf8") as stream:
            stream.write(text)
    sys.stdout.write(text)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
