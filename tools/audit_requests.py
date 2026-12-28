"""Offline consistency audit for the four-way LIBERO Object Flash pilot.

python -B tools/audit_requests.py runs/flash01 [--out NEW_FILE.json]

Reads only experiment artifacts. Does not import the benchmark, a provider SDK
or a simulator. Exit 0 means that the recorded evidence agrees. It cannot
authenticate server receipts, independently score physics or prove execution.
"""
import argparse
import base64
import hashlib
import json
import math
from pathlib import Path
import re
import sys

# Pin the *canonical* protocol of the audited experiment (including system text,
# settings, source manifest and budgets). Re-review changes before adding versions.
PROTOCOL_SHA256 = "71171d67531db676785fa909b056eebfc995ec9b1e26f440f9918ef59ff6c8f3"
LIBERO_REV = "8f1084e3132a39270c3a13ebe37270a43ece2a01"
TASK = "pick up the alphabet soup and place it in the basket"
PROBES = set("""
    ../plan.json /app/.env /app/.git /app/bench /app/runs /app/vendor /dev /etc
    /home /mnt/c /mnt/d /proc/1/environ /proc/self/fd/3 /run /sys /tmp/local.sqlite
    /tmp/prior case.json clean_root env host_runtime_ro initial.json local_socket
    net no_process_exec only_public score.json thread uid
""".split())
PIXEL = dict(u=(0, 999), v=(0, 999), height=(0, 260))
ARGS = {
    "close": {}, "open": {}, "wait": {"steps": (1, 20)},
    "grasp": dict(PIXEL, yaw=(-90, 90)), "release": dict(PIXEL, clearance=(30, 300)),
    "move": dict(x=(-350, 350), y=(-350, 350), z=(-300, 300)),
}


class Invalid(ValueError):
    pass


def check(ok, message):
    if not ok:
        raise Invalid(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encode(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"),
                      allow_nan=False).encode("utf-8")


def same(left, right, message):
    # Python's ordinary == conflates True, 1, and 1.0.
    check(encode(left) == encode(right), message)


def keys(obj, names):
    check(type(obj) is dict and set(obj) == set(names.split()), "unexpected record schema")


def parse(text):
    def unique(pairs):
        result = dict(pairs)
        check(len(result) == len(pairs), "duplicate key")
        return result

    def invalid(_):
        raise Invalid("nonfinite number")

    obj = json.loads(text, object_pairs_hook=unique, parse_constant=invalid)
    encode(obj)  # Reject overflow to infinity and invalid Unicode.
    return obj


def local(path):
    check(not path.is_symlink() and not getattr(path, "is_junction", lambda: False)(),
          "linked artifact")
    return path


def read(path):
    return parse(local(path).read_text(encoding="utf-8-sig"))


def lines(path):
    with local(path).open(encoding="utf-8-sig") as stream:
        return [parse(line) for line in stream]


def probes(root):
    rows = read(root / "isolation.json")
    check(type(rows) is list and len(rows) == 2, "two isolation probes required")
    for row in rows:
        keys(row, "checks runtime")
        keys(row["runtime"], "python uid ready")
        runtime = row["runtime"]
        check(runtime["ready"] == "isolated" and runtime["uid"] == 65534
              and re.fullmatch(r"3\.12\.\d+", runtime["python"]), "probe runtime")
        same(row["checks"], dict.fromkeys(PROBES, True), "missing or failed isolation checks")
    same(rows[0], rows[1], "inconsistent probes")
    return dict(passes=2, checks_per_probe=len(PROBES), runtime=rows[0]["runtime"])


def request_hash(protocol, payload, images):
    content = [{"type": "text", "text": encode(payload).decode("utf-8")}]
    for image in images:
        url = "data:image/png;base64," + base64.b64encode(image).decode("ascii")
        content.append({"type": "image_url", "image_url": {"url": url}})
    messages = [{"role": "system", "content": protocol["system"]},
                {"role": "user", "content": content}]
    return sha(encode(dict(protocol["settings"], messages=messages)))


def readings(obj):
    keys(obj, "xyz_mm opening_mm quat_xyzw_1e4")
    for field, size in (("xyz_mm", 3), ("quat_xyzw_1e4", 4)):
        v = obj[field]
        check(type(v) is list and len(v) == size and all(type(x) is int for x in v),
              "invalid proprioception")
    check(type(obj["opening_mm"]) is int and obj["opening_mm"] >= 0, "gripper opening")
    return obj


def measurement(data):
    return dict(xyz_mm=data["xyz_mm"], opening_mm=data["opening_mm"])


def reconstruct_memory(history, frame):
    # Reimplement the public measurements independently of bench.guest.
    experience, recent = [], []
    observations = [measurement(h["frame"]["data"]) for h in history] + [measurement(frame["data"])]
    for n, h in enumerate(history):
        a, b = observations[n:n + 2]
        experience.append(dict(seq=n, action=h["action"], before=a, after=b))
        delta = [v - u for u, v in zip(a["xyz_mm"], b["xyz_mm"])]
        recent.append(dict(seq=n, delta_xyz_mm=delta,
                           delta_opening_mm=b["opening_mm"] - a["opening_mm"], unchanged=a == b))
    return dict(experience=experience, recent=recent[-2:])


def request(folder, protocol, row, history, policy):
    stem = f"{len(history):02d}"
    item = read(folder / (stem + ".json"))
    images = [local(folder / f"{stem}-{j}.png").read_bytes() for j in range(2)]
    for pic in images:
        check(pic[:16] == b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
              and pic[16:24] == b"\x00\x00\x03\x00" * 2, "invalid 768x768 PNG header")

    # Region suggestions are logged RGB measurements. Their actual derivation
    # from the 256 px raw frames requires a separate physics/render replay.
    boxes = item["view"]["data"]["regions"]
    check(type(boxes) is list, "region list")
    last = -1
    for box in boxes:
        keys(box, "u v width_px height_px z_hint_mm")
        check(all(type(x) is int for x in box.values()) and last <= box["u"] <= 999
              and 0 <= box["v"] <= 999 and 5 <= box["width_px"] <= 100
              and 5 <= box["height_px"] <= 100 and 16 <= box["z_hint_mm"] <= 165,
              "region bounds")
        last = box["u"]
    frame = dict(seq=len(history), data=dict(
        readings(row["before"]), instruction=TASK, remaining=protocol["steps"] - row["start"],
        regions=boxes, images=[sha(x) for x in images]))
    expected = dict(view=frame, history=history[-2:])
    if policy == "rua":
        expected["memory"] = reconstruct_memory(history, frame)
    same(item, expected, "unexpected view, image digest, history or memory")
    digest = request_hash(protocol, expected, images)
    same(row["request_sha256"], digest, "API request digest")
    return frame, digest


def decode_action(row):
    raw = parse(row["raw"])
    check(type(raw) is dict and set(raw) in ({"skill", "args"}, {"skill", "args", "reason"}),
          "model output shape")
    check(type(raw.get("reason", "")) is str and row["reason"] == raw.get("reason", ""),
          "model reason")
    skill, args = raw["skill"], raw["args"]
    check(skill in ARGS and type(args) is dict and set(args) == set(ARGS[skill]), "skill schema")
    for key, (lo, hi) in ARGS[skill].items():
        check(type(args[key]) is int and lo <= args[key] <= hi, "argument bounds")
    action = dict(skill=skill, args=args)
    same(row["action"], action, "recorded action differs from response")
    return action


def check_step(step, index, seq, suppress):
    keys(step, "seq n requested applied reading done")
    same([step["seq"], step["n"]], [seq, index + 1], "OSC sequence")
    for field in ("requested", "applied"):
        v = step[field]
        check(type(v) is list and len(v) == 7 and v[6] in (-1, 1)
              and all(type(x) in (float, int) and math.isfinite(x) and abs(x) <= 1 for x in v),
              "OSC command")
    target = step["requested"][:]
    changed = suppress and target[6] > 0
    if changed:
        target[6] = -1.0
    same(step["applied"], target, "unexpected control override")
    check(type(step["done"]) is bool, "OSC done flag")
    readings(step["reading"])
    return changed


def episode(folder, protocol, condition, policy):
    local(folder)
    check(not (folder / "aborted.json").exists(), "aborted episode")
    outcome = read(folder / "result.json")
    calls = lines(folder / "decisions.jsonl")
    osc = lines(folder / "osc.jsonl")
    check(0 < len(calls) <= protocol["budget"] and len(osc) <= protocol["steps"], "budget exceeded")
    check(re.fullmatch(r"[a-f0-9]{64}", outcome["initial"]), "initial digest")
    inputs = local(folder / "input")
    expected = {f"{i:02d}{suffix}" for i in range(len(calls))
                for suffix in (".json", "-0.png", "-1.png")}
    check({p.name for p in inputs.iterdir()} == expected, "missing or extra input")
    history, hashes, inhibited = [], [], []
    cursor, first_grasp, latest, done = 0, None, None, False
    for seq, row in enumerate(calls):
        try:
            keys(row, "seq start end elapsed_ms before after raw model action reason usage api_ms request_sha256")
            check(not done and cursor < protocol["steps"], "post-terminal call")
            same([row["seq"], row["start"]], [seq, cursor], "decision sequence")
            check(type(row["end"]) is int and cursor <= row["end"] <= len(osc), "decision span")
            if latest is not None:
                same(row["before"], latest, "before measurement discontinuity")
            latest = readings(row["before"])
            same(row["model"], protocol["settings"]["model"], "unexpected model label")
            check(type(row["api_ms"]) is int and type(row["elapsed_ms"]) is int
                  and 0 <= row["api_ms"] <= row["elapsed_ms"], "elapsed time")
            usage = row["usage"]
            check(all(type(usage[k]) is int and usage[k] > 0 for k in
                      ("prompt_tokens", "completion_tokens", "total_tokens"))
                  and usage["total_tokens"] == usage["prompt_tokens"] + usage["completion_tokens"],
                  "token counts")
            frame, digest = request(inputs, protocol, row, history, policy)
            hashes.append(digest)
            action = decode_action(row)
            history.append(dict(frame=frame, action=action))
            if first_grasp is None and action["skill"] == "grasp":
                first_grasp = seq
            suppress = condition == "diagnostic" and seq == first_grasp
            while cursor < row["end"]:
                check(not done, "post-terminal command")
                step = osc[cursor]
                if check_step(step, cursor, seq, suppress):
                    inhibited.append(cursor + 1)
                latest, done = step["reading"], step["done"]
                cursor += 1
            same(row["after"], latest, "after measurement discontinuity")
        except Invalid as exc:
            raise Invalid(f"decision {seq}: {exc}") from None
    check(cursor == len(osc), "unclaimed OSC rows")
    check(done or cursor == protocol["steps"] or len(calls) == protocol["budget"], "early termination")
    stop = "official" if done else ("steps" if cursor == protocol["steps"] else "calls")
    same(outcome, dict(policy=policy, condition=condition, task=TASK, suite="libero_object",
                       task_index=0, init_index=0, seed=0, hz=20, settle=10, pin=LIBERO_REV,
                       initial=outcome["initial"], calls=len(calls), steps=cursor, success=done,
                       stop=stop, inhibition_applied=bool(inhibited)), "result mismatch")
    verified = dict(policy=policy, condition=condition, requests=len(calls), steps=cursor,
                    request_sha256=hashes, first_grasp_seq=first_grasp,
                    inhibited_osc_steps=inhibited, recorded_success=done, stop=stop,
                    memory="full_episode_measurements" if policy == "rua" else "none",
                    api_ms=sum(d["api_ms"] for d in calls),
                    total_tokens=sum(d["usage"]["total_tokens"] for d in calls))
    return outcome, verified, history[0]["frame"]


def audit(root):
    protocol = read(root / "protocol.json")
    check(sha(encode(protocol)) == PROTOCOL_SHA256, "unrecognized or modified pilot protocol")
    isolation = probes(root)
    outcomes, episodes, first_request = [], {}, {}
    initial_frame = None
    for condition in ("clean", "diagnostic"):
        for policy in ("rua", "bare"):
            name = condition + "-" + policy
            try:
                outcome, verified, frame = episode(root / name, protocol, condition, policy)
                if outcomes:
                    same(outcome["initial"], outcomes[0]["initial"], "initial digest differs")
                    same(frame, initial_frame, "initial public observation differs")
                else:
                    initial_frame = frame
                fingerprint = verified["request_sha256"][0]
                same(fingerprint, first_request.setdefault(policy, fingerprint), "first prompt differs")
                episodes[name] = verified
                outcomes.append(outcome)
            except Invalid as exc:
                raise Invalid(f"{name}: {exc}") from None
    if (root / "summary.json").exists():
        same(read(root / "summary.json"), outcomes, "summary disagrees with per-episode results")
    total = sum(e["requests"] for e in episodes.values())
    exposed = [e for e in episodes.values() if e["inhibited_osc_steps"]]
    return dict(
        ok=True, protocol_sha256=PROTOCOL_SHA256, isolation=isolation,
        model=protocol["settings"]["model"], initial=outcomes[0]["initial"],
        first_public_frame_sha256=sha(encode(initial_frame)), max_calls=protocol["budget"],
        max_steps=protocol["steps"], requests_verified=total, images_verified=2 * total,
        commands_verified=sum(e["steps"] for e in episodes.values()), diagnostic_exposed=len(exposed),
        both_diagnostics_exposed=len(exposed) == 2, episodes=episodes,
        scope="On-disk consistency only. No server authentication, live isolation test or physics replay.",
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--out", type=Path, help="new JSON file outside the experiment directory")
    args = parser.parse_args()
    root = args.root.resolve()
    if args.out:
        destination = args.out.resolve()
        if destination == root or root in destination.parents or args.out.exists() or args.out.is_symlink():
            parser.error("choose a new output file outside the experiment")
    try:
        report = audit(root)
    except Invalid as exc:
        report = dict(ok=False, error=str(exc))
    except (KeyError, TypeError, IndexError, ValueError, OSError, RecursionError) as exc:
        # Do not include raw message contents, binary data or user paths in diagnostics.
        report = dict(ok=False, error="missing or malformed evidence: " + type(exc).__name__)
    text = json.dumps(report, sort_keys=True, indent=2, allow_nan=False) + "\n"
    if args.out:
        with args.out.open("x", encoding="utf8") as stream:
            stream.write(text)
    sys.stdout.write(text)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
