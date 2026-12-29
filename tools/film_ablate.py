"""Render a local LIBERO ablation log. No robot, evaluator or policy imports.

From repo root run
    python -B -m tools.film_ablate runs/ablate32 docs/ablate32
Invoke again to include later episodes. --watch N polls for at most N seconds.
Only completed result.json files are consumed. Keep sessions in separate folders.
"""

import argparse
import csv
import hashlib
import io
import json
import re
import subprocess
import time
from pathlib import Path

import imageio_ffmpeg
import numpy as np
from PIL import ImageDraw

from . import paired_film as pf
from .render_local import verify

LABELS = {
    "bare": "Qwen 直连",
    "rua": "Qwen + 完整 RUA",
    "nomem": "RUA · 关恢复记忆",
    "nocf": "RUA · 关反事实",
}
FRAME_BYTES = 256 * 256 * 3
INTRO, DECISION, RECEIPT, FAULT_EXTRA, END = 11, 21, 12, 7, 37


def check(value, message):
    if not value:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def write(path, data):
    # Keep the existing page usable across keyboard interrupts.
    temp = path.with_name(path.name + ".pending")
    temp.write_bytes(data)
    temp.replace(path)


def dump(data):
    return (json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n").encode()


class Views:
    """Seek one RGB image at a time to avoid keeping whole episodes in RAM."""

    def __init__(self, stream):
        self.stream = stream

    def __getitem__(self, key):
        tick, camera = key
        self.stream.seek((2 * tick + camera) * FRAME_BYTES)
        raw = self.stream.read(FRAME_BYTES)
        if len(raw) != FRAME_BYTES:
            raise ValueError("truncated camera frame")
        return np.frombuffer(raw, dtype=np.uint8).reshape((256, 256, 3))


def call(path, stage, hashes):
    item = read(path)
    check(item["images"] == hashes, f"{path} input mismatch")
    return dict(
        stage=stage,
        model=item["model"],
        system=item["system"],
        context=item["context"],
        reply=json.loads(item["reply"]),
        ms=item["ms"],
        packet=item["packet_sha256"],
        **{k: item[k] for k in ("cache_hit", "cached", "source_ms") if k in item},
    )


def load_episode(folder, spec, out):
    info = read(folder / "result.json")
    policy = spec["policy"]
    check(
        all(info[k] == spec[k] for k in ("name", "task", "policy", "init", "case", "condition")),
        "changed spec",
    )
    check(type(info["success"]) is bool and info["success"] == (info["stop"] == "predicate"), "bad predicate")
    check(info["turns"] > 0 and 0 < info["steps"] <= info["case"]["limit"], "empty or over budget")
    path = folder / "frames.rgb"
    check(path.stat().st_size == (info["steps"] + 1) * 2 * FRAME_BYTES, "raw frame count")
    info["rgb_sha256"] = digest(path)
    if policy != "bare":
        info["mentions"] = call(folder / "mentions.json", "mentions", [])
    images = out / "inputs" / spec["name"]
    images.mkdir(parents=True, exist_ok=True)
    cursor, ticks, fault_turns = INTRO, 0, []
    rows = []
    for seq in range(info["turns"]):
        row = read(folder / f"turn-{seq:02d}.json")
        data = row["frame"]["data"]
        check(row["frame"]["seq"] == seq and row["start"] == ticks < row["end"], "discontinuous turns")
        check(row["terminal"] == (info["success"] and seq + 1 == info["turns"]), "false terminal")
        cmds = row.pop("controls")
        check(len(cmds) == row["end"] - ticks, "control length")
        changed = [k for k, (a, b) in enumerate(cmds) if a != b]
        check(len(changed) == row["injected_steps"], "interference mismatch")
        if changed:
            fault_turns.append(seq)
        check(len(data["images"]) == 3, "expected image triplet")
        for i, expected in enumerate(data["images"]):
            name = f"{seq:02d}-{i}.png"
            raw = (folder / name).read_bytes()
            check(hashlib.sha256(raw).hexdigest() == expected, f"{name} image hash")
            if not (images / name).exists():
                write(images / name, raw)
            else:
                check(digest(images / name) == expected, "existing image does not match")
        stages = ["direct"] if policy == "bare" else ["proposal", "selection"]
        row["calls"] = [call(folder / f"{seq:02d}-{s}.json", s, data["images"]) for s in stages]
        check(row["calls"][-1]["reply"]["first"] == row["choice"], "changed choice")
        row["offset_s"] = cursor / pf.HZ
        row["seq"] = seq
        rows.append(row)
        cursor += DECISION + row["end"] - ticks + RECEIPT + FAULT_EXTRA * bool(changed)
        ticks = row["end"]
    check(ticks == info["steps"], "timeline does not reach end")
    check(fault_turns == ([info["miss_turn"]] if info["injected"] else []), "fault timeline")
    check(not fault_turns or spec["condition"] == "miss", "unexpected intervention")
    info.update(details=rows, encoded_frames=cursor + END)
    return info


def panel(base, info, row, number, phase, tint):
    img = pf._panel(base, info, row, number, phase, tint)
    d = ImageDraw.Draw(img)
    # Reuse the physical time rail and receipt layout. Show aperture and visual
    # evidence separately. No appearance comparison does not imply an empty jaw.
    d.rectangle((893, 201, 1123, 511), fill=pf.CARD)

    def line(y, text, ink=pf.INK, size=16):
        pf._text(d, 902, y, text, 214, size, ink)

    context = row["calls"][-1]["context"]
    mode = info["policy"]
    line(216, "模型提案" if row.get("alternatives") else "模型决策", pf.MUTED)
    line(241, "  /  ".join(row.get("alternatives", [])) or "直接选择")
    gap = row["frame"]["data"]["opening_mm"]
    line(275, f"开度 {gap} mm   余 {context['remaining']} 步")
    state = {"supported": "持物信号", "uncertain": "持物待核实", "unconfirmed": "持物未确认"}
    line(
        300,
        state.get(context.get("load"), "持物证据未知")
        + "  ·  "
        + pf.IDENTITY.get(context.get("appearance"), "未比对外观"),
        pf.MUTED,
    )
    if mode != "bare":
        branches = row.get("evaluated") or []
        line(336, "观测模型估计" if branches else "反事实比较关闭", pf.MUTED)
        for j, branch in enumerate(branches[:3]):
            line(
                359 + 22 * j,
                f"{branch['name']}    {branch['geometry']:+d}",
                tint if branch["name"] == row["choice"] else pf.INK,
                15,
            )
        memory = row.get("memory") or {}
        line(
            435,
            "恢复记忆关闭"
            if mode == "nomem"
            else f"记忆 {memory.get('bank_size', 0)} 条   召回 {len(memory.get('recalled') or [])} 条",
        )
    else:
        line(336, "单次模型选择", pf.MUTED)
        line(361, "无候选评分或恢复记忆")
    line(470, "本步请求耗时", pf.MUTED)
    line(496, f"{row['ms'] / 1000:.2f} s", pf.INK, 19)
    return img


def encode(folder, info, path):
    rows = info["details"]
    primary = "bare" if info["policy"] == "bare" else "rua"
    base, tint = pf._shell(dict(info, policy=primary), rows)
    draw = ImageDraw.Draw(base)
    draw.rectangle((540, 12, 748, 52), fill=pf.BG)
    pf._text(draw, 544, 32, LABELS[info["policy"]], 202, 21, tint, True)
    command = [
        imageio_ffmpeg.get_ffmpeg_exe(),
        "-loglevel",
        "error",
        "-n",
        "-f",
        "rawvideo",
        "-pixel_format",
        "rgb24",
        "-video_size",
        f"{pf.W}x{pf.H}",
        "-framerate",
        str(pf.HZ),
        "-i",
        "pipe:0",
        "-an",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-preset",
        "veryfast",
        "-threads",
        "1",
        "-crf",
        "22",
        "-movflags",
        "+faststart",
        str(path),
    ]
    with (folder / "frames.rgb").open("rb") as raw, subprocess.Popen(command, stdin=subprocess.PIPE) as proc:
        views = Views(raw)
        with proc.stdin as stream:

            def hold(row, n, phase, tick, frames, markers=None):
                view = panel(base, info, row, n, phase, tint)
                pixels = pf._compose(view, views, tick, info["steps"], tint, markers)
                for _ in range(frames):
                    stream.write(pixels)

            hold(rows[0], 1, "intro", 0, INTRO)
            for n, row in enumerate(rows, 1):
                hold(row, n, "intro", row["start"], DECISION, row)
                view = panel(base, info, row, n, "live", tint)
                for tick in range(row["start"] + 1, row["end"] + 1):
                    stream.write(pf._compose(view, views, tick, info["steps"], tint))
                hold(row, n, "end", row["end"], RECEIPT + FAULT_EXTRA * bool(row["injected_steps"]))
            hold(rows[-1], len(rows), "final", info["steps"], END)
    if proc.returncode:
        raise subprocess.CalledProcessError(proc.returncode, command)


def movie(folder, info, out):
    videos = out / "videos"
    videos.mkdir(exist_ok=True)
    path = videos / (info["name"] + ".mp4")
    meta = path.with_suffix(".json")
    source = hashlib.sha256(dump(info)).hexdigest()
    pending = meta.with_suffix(".encoding.json")
    if meta.exists() or (path.exists() and pending.exists()):
        old = read(meta if meta.exists() else pending)
        check(old["source_sha256"] == source, f"{path} mismatches input logs")
        check(digest(path) == old["sha256"], f"{path} changed after verification")
        if not meta.exists():
            pending.rename(meta)
        return old
    check(not path.exists(), f"{path} exists without metadata")
    part = path.with_name(f"{path.stem}-render-{time.time_ns()}.mp4")
    encode(folder, info, part)
    n = verify(part, info["encoded_frames"])
    result = {
        "sha256": digest(part),
        "fps": pf.HZ,
        "frames": n,
        "sensor_frames": info["steps"] + 1,
        "bytes": part.stat().st_size,
        "source_sha256": source,
    }
    write(pending, dump(result))
    part.rename(path)
    pending.rename(meta)
    return result


def publish(out, manifest, records):
    payload = dump({"manifest": manifest, "results": records, "labels": LABELS})
    template = Path(__file__).with_name("ablate_viewer.html").read_bytes()
    check(template.count(b"__DATA__") == 1, "bad page template")
    html = template.replace(b"__DATA__", payload.replace(b"<", b"\\u003c"))
    sheet = io.StringIO(newline="")
    writer = csv.writer(sheet, lineterminator="\n")
    writer.writerow(
        [
            "name",
            "step",
            "choice",
            "start_tick",
            "end_tick",
            "status",
            "phase",
            "before_mm",
            "after_mm",
            "injected_ticks",
            "request_ms",
            "bank_size",
            "recalls",
            "native_success",
        ]
    )
    for trial in records.values():
        for t in trial["details"]:
            memory = t.get("memory") or {}
            writer.writerow(
                [
                    trial["name"],
                    t["seq"] + 1,
                    t["choice"],
                    t["start"],
                    t["end"],
                    t["execution"]["status"],
                    t["execution"]["stage"],
                    t["frame"]["data"]["opening_mm"],
                    t["after"]["opening_mm"],
                    t["injected_steps"],
                    t["ms"],
                    memory.get("bank_size", ""),
                    len(memory.get("recalled") or []) if memory else "",
                    int(trial["success"]),
                ]
            )
    write(out / "replay.csv", sheet.getvalue().encode("utf-8-sig"))
    write(out / "replay.json", payload)
    write(out / "index.html", html)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("root", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--watch", type=int, default=0, metavar="SECONDS")
    args = ap.parse_args()
    check(args.watch >= 0, "negative watch time")
    manifest = read(args.root / "manifest.json")
    specs = manifest["episodes"]
    check(manifest["hz"] == pf.HZ, "frame rate mismatch")
    check(len({s["name"] for s in specs}) == len(specs) > 0, "duplicate or empty plan")
    for s in specs:
        check(s["policy"] in LABELS and s["condition"] in ("clean", "miss"), "unknown strategy or condition")
        check(re.fullmatch(r"[A-Za-z0-9_-]+", s["name"]), "invalid episode name")
    args.out.mkdir(parents=True, exist_ok=True)
    prior = args.out / "replay.json"
    if prior.exists():
        previous = read(prior)
        check(previous["manifest"] == manifest, "use an output folder unique to this experiment")
        check(
            all((args.root / n / "result.json").exists() for n in previous["results"]),
            "previous logs missing",
        )
    deadline = time.monotonic() + args.watch
    records, fingerprints = {}, {}
    first = True
    while True:
        changed = False
        for spec in specs:
            name = spec["name"]
            folder = args.root / name
            if name in records or not (folder / "result.json").is_file():
                continue
            info = load_episode(folder, spec, args.out)
            key = (info["task"], info["init"])
            initial = (info["case"], info["initial"], info["details"][0]["frame"]["data"]["images"])
            check(fingerprints.setdefault(key, initial) == initial, f"{name} not a paired reset")
            info["video"] = movie(folder, info, args.out)
            records[name] = info
            changed = True
            print(
                f"{name} | {info['steps'] + 1} sensor frames | {info['encoded_frames']} MP4 frames | {info['stop']}",
                flush=True,
            )
        if first or changed:
            publish(
                args.out, manifest, {s["name"]: records[s["name"]] for s in specs if s["name"] in records}
            )
            print(f"{len(records)}/{len(specs)} episodes available at {args.out}", flush=True)
        first = False
        left = deadline - time.monotonic()
        if len(records) == len(specs) or left <= 0:
            break
        time.sleep(min(10, left))


if __name__ == "__main__":
    main()
