"""Render a complete 20 Hz two-camera run, with additional editorial pauses.

The private recorder supplies the raw observation at reset and after every
control. Only freeze frames have a replay marker. They do not replace any
control frame. Camera images and action records are never sent to a model.
"""
import argparse
import json
from pathlib import Path
import subprocess

import imageio_ffmpeg
import numpy as np
from PIL import Image, ImageDraw

from .film import font

W, H, HZ = 1152, 648, 20
SIZE, TOP, LEFT, RIGHT = 416, 104, 22, 454
BG, CARD, INK = "#0b1521", "#152637", "#eef4f8"
MUTED, MINT, BLUE, AMBER, SALMON = "#aec2d3", "#5fe2be", "#8bcaff", "#ffc678", "#ff9d91"
SKILL = {"grasp": "抓取", "release": "运送并松爪", "open": "张开夹爪", "close": "闭合夹爪",
         "wait": "等待", "move": "移动"}
STATUS = {
    "blocked": "运动受阻", "reached": "技能已执行", "timeout": "动作超时",
    "insufficient_budget": "剩余步数不足", "empty_closure": "空闭信号",
    "out_of_bounds": "超出工作范围", "open_unconfirmed": "未确认张开",
    "close_unconfirmed": "未确认闭合", "interrupted_by_predicate": "触发官方终局",
    "running": "动作尚未结束", "horizon": "步数耗尽", "predicate": "满足任务要求",
    "decision_limit": "达到决策上限", "development_limit": "达到开发上限", "invalid_choices": "候选无效",
    "budget": "预算耗尽", "stalled": "未观察到进展", "success": "任务完成",
}
IDENTITY = {"supported": "外观相符", "uncertain": "身份待确认", "mismatch": "外观不符"}


def _read(folder):
    def read(name):
        return json.loads((folder / name).read_text(encoding="utf-8-sig"))

    info = read("result.json")
    turns = [read(f"turn-{i:02d}.json") for i in range(info["turns"])]
    path = folder / "frames.rgb"
    shape = (info["steps"] + 1, 2, 256, 256, 3)
    if path.stat().st_size != int(np.prod(shape)):
        raise ValueError("Frame count differs from reset plus all control ticks")
    if type(info["success"]) is not bool:
        raise ValueError("Missing official success flag")
    end = 0
    for row in turns:
        if row["start"] != end or row["end"] < row["start"]:
            raise ValueError("Discontinuous control log")
        end = row["end"]
    if end != info["steps"]:
        raise ValueError("Missing final control interval")
    return info, turns, np.memmap(path, dtype=np.uint8, mode="r", shape=shape)


def _text(draw, x, y, text, width, size=17, color=INK, bold=False, right=False):
    text = " ".join(str(text).split())
    while size > 14 and font(size, bold).getlength(text) > width:
        size -= 1
    face = font(size, bold)
    if face.getlength(text) > width:
        while text and face.getlength(text + "…") > width:
            text = text[:-1]
        text += "…"
    draw.text((x, y), text, fill=color, font=face, anchor="rm" if right else "lm")


def _shell(info, turns):
    title = {"soup": "汤罐入筐", "bowl": "黑碗放盘", "lift": "提起方块"}.get(info["task"], info["task"])
    rua = info["policy"] == "rua"
    team = "Qwen + RUA" if rua else "Qwen 直连"
    color = MINT if rua else BLUE
    fault = info["condition"] == "miss"
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    _text(d, 22, 32, "robosuite" if info["task"]=="lift" else "LIBERO", 100, 23, color, True)
    d.line((133, 18, 133, 48), "#355068", 2)
    _text(d, 153, 32, title, 232, 26, INK, True)
    _text(d, 400, 32, f"初态  {info['init']:02d}", 120, 18, MUTED)
    _text(d, 552, 32, team, 211, 22, color, True)
    _text(d, 868, 32, "本地 0.8B", 114, 17, MUTED, right=True)
    d.rounded_rectangle((886, 14, W-22, 50), 9, fill="#322c25" if fault else "#15333b")
    _text(d, 905, 32, "首次抓空测试" if fault else "正常工况", 199, 18, AMBER if fault else MINT, True)
    d.line((22, 63, W-22, 63), "#263c4e", 1)
    for x, name in ((LEFT, "01   工作区相机"), (RIGHT, "02   腕部相机")):
        d.rectangle((x, 77, x+4, 92), fill=color)
        _text(d, x+14, 84, name, 215, 17, INK, True)
        d.rectangle((x-1, TOP-1, x+SIZE, TOP+SIZE), outline="#344e63")
    d.rounded_rectangle((886, 72, W-22, 520), 14, fill=CARD)
    d.rounded_rectangle((LEFT, 539, W-22, 625), 12, fill=CARD)
    rail = W-44
    d.rectangle((22, 528, W-22, 532), fill="#263d53")
    for row in turns[1:]:
        x = 22 + round(row["start"] * rail / max(info["steps"], 1))
        d.rectangle((x, 526, x+1, 534), fill=MUTED)
    return img, color


def _detail(a):
    p = a["args"]
    if a["skill"] in ("grasp", "release"):
        detail = f"归一化图点  {p['u']}, {p['v']}   ·   高 {p['height']} mm"
        if "yaw" in p:
            return detail + f"   ·   偏航 {p['yaw']}°"
        return detail + f"   ·   余量 {p['clearance']} mm"
    if a["skill"] == "move":
        return "位移  " + "  ".join(f"{k.upper()} {p[k]:+d}" for k in "xyz") + " mm"
    if a["skill"] == "wait":
        return f"保持 {p['steps']} 个控制步"
    return "原位操作夹爪"


def _rank(data, name):
    ranking = (data.get("matches") or {}).get(name, {}).get("ranking", [])
    return "   ".join("#" + str(x["id"]) for x in ranking[:3]) or "—"


def _panel(shell, info, row, n, phase, color):
    img = shell.copy()
    d = ImageDraw.Draw(img)
    intro, final = phase == "intro", phase == "final"
    label = {"intro": "决策定格", "live": "执行中", "end": "回执定格", "final": "终局定格"}[phase]
    _text(d, 870, 84, label, 140, 16, color, True, True)
    if row is not None:
        a = row["action"]
        data = row["frame"]["data"]
        args = a["args"]
        def line(y, text, size=17, ink=INK, bold=False):
            _text(d, 902, y, text, 211, size, ink, bold)
        line(98, f"决策    {n:02d}  /  {info['turns']:02d}", 17, color, True)
        line(137, SKILL.get(a["skill"], a["skill"]), 25, INK, True)
        line(170, row.get("choice") or a["skill"], 20, color, True)
        d.line((902, 194, 1112, 194), "#30485e")
        line(216, "模型提案" if row.get("alternatives") else "决策方式", 16, MUTED)
        line(242, "  /  ".join(map(str, row.get("alternatives") or [])) or "直接选择")
        line(280, "决策前传感器", 16, MUTED)
        gap = data.get("opening_mm", "—")
        line(306, f"开度 {gap} mm   余 {data.get('remaining','—')} 步", 16)
        identity = (data.get("identity") or {}).get("status")
        line(332, IDENTITY.get(identity, "未提供持物证据"), 17,
             AMBER if identity in ("uncertain", "mismatch") else INK)
        d.line((902, 356, 1112, 356), "#30485e")
        line(380, "视觉候选排序" if data.get("matches") else "直连组无语义排序", 16, MUTED)
        line(407, "物体   " + _rank(data, "subject"))
        line(434, "落点   " + _rank(data, "destination"))
        line(470, "本步推理耗时", 16, MUTED)
        line(496, f"{row.get('ms',0)/1000:.2f} s", 19, INK, True)
        if intro:
            _text(d, 438, 84, "编号与选点为回放标记", 196, 15, AMBER, right=True)
        status = row["execution"]["status"]
        if intro or phase == "live":
            s, tint = "发出指令" if intro else "动作执行", color
            note = "仿真在推理时暂停" if intro else "20 Hz  ·  原速"
        else:
            s = STATUS.get(status, status)
            tint = MINT if status == "reached" else AMBER
            gap_after = row.get("after",{}).get("opening_mm")
            note = "执行后开度  " + str(gap_after) + " mm" if gap_after is not None else "回执仅表示技能状态"
            if row.get("injected_steps",0):
                note = f"本步屏蔽闭爪 {row['injected_steps']} 步" + (f"   ·   开度 {gap_after} mm" if gap_after is not None else "")
        _text(d, 42, 563, s, 240, 21, tint, True)
        _text(d, 282, 563, note, 400, 17, MUTED)
        _text(d, 42, 600, _detail(a), 725, 18)
    if final:
        passed = info["success"]
        d.rounded_rectangle((LEFT, 539, W-22, 625), 12, fill="#143630" if passed else "#322735")
        _text(d, 42, 562, "官方判定通过" if passed else "官方未通过", 232, 23, MINT if passed else SALMON, True)
        stop = info.get("stop", "")
        _text(d, 288, 562, STATUS.get(stop, stop), 405, 18, INK)
        note = "正常工况"
        if info["condition"] == "miss":
            note = "首次闭爪已干扰" if info["injected"] else "首次闭爪未触发"
        _text(d, 42, 601, f"{note}    /    共 {n} 次决策    /    仿真 {info['steps']/HZ:.2f} 秒" + (f"    /    推理 {info['inference_ms']/1000:.1f} 秒" if "inference_ms" in info else ""), 704, 17)
    return img


def _numbers(d, row):
    # Separate callouts from close neighbors. Mark the ID of the command,
    # never a hidden target identity. All geometry comes from this RGB frame.
    a = row["action"]["args"]
    occupied = []
    regions = row["frame"]["data"].get("regions", [])
    centers = [(LEFT + round(r["u"] * (SIZE-1) / 999),
                TOP + round(r["v"] * (SIZE-1) / 999)) for r in regions]
    for r,(x,y) in zip(regions,centers,strict=True):
        picked = (a in r.get("grasp_hypotheses", []) or r.get("surface") == a or
                  ("u" in a and a["u"] == r["u"] and a["v"] == r["v"]))
        tint = AMBER if picked else MINT
        offsets = [(20,-23),(-20,-23),(20,23),(-20,23),(0,-36),(0,36),(40,0),(-40,0)]
        options = [(min(LEFT+SIZE-15,max(LEFT+14,x+dx)),
                    min(TOP+SIZE-14,max(TOP+14,y+dy))) for dx,dy in offsets]
        def overlap(p):
            cx,cy = p
            labels = sum(abs(z-cx)<27 and abs(t-cy)<24 for z,t in occupied)
            objects = sum(abs(z-cx)<16 and abs(t-cy)<14 for z,t in centers)
            return 8*labels + objects
        cx,cy = min(options,key=overlap)
        occupied.append((cx,cy))
        d.line((x,y,cx,cy),BG,3)
        d.line((x,y,cx,cy),tint,1)
        d.ellipse((x-2,y-2,x+2,y+2),outline=BG,fill=tint)
        d.rounded_rectangle((cx-12,cy-10,cx+12,cy+10),5,fill=BG,outline=tint)
        d.text((cx,cy-1),str(r["id"]),font=font(14,True),fill=tint,anchor="mm")


def _compose(panel, views, k, total, color, marker=None):
    img = panel.copy()
    for cam,x in enumerate((LEFT, RIGHT)):
        img.paste(Image.fromarray(views[k, cam]).resize((SIZE, SIZE), Image.Resampling.BILINEAR), (x, TOP))
    d = ImageDraw.Draw(img)
    if marker:
        _numbers(d,marker)
        marker = marker["action"]["args"]
    if marker and "u" in marker:
        x = LEFT + round(marker["u"]*(SIZE-1)/999)
        y = TOP + round(marker["v"]*(SIZE-1)/999)
        for ink, width in ((BG, 4), (AMBER, 2)):
            d.ellipse((x-8, y-8, x+8, y+8), outline=ink, width=width)
            for dx,dy in ((0,1),(0,-1),(1,0),(-1,0)):
                d.line((x+dx*11,y+dy*11,x+dx*18,y+dy*18), ink, width)
    if k:
        d.rectangle((LEFT, 528, LEFT+round((W-44)*k/total), 532), fill=color)
    d.text((1106, 564), f"{k:03d}  /  {total:03d}", fill=INK, font=font(21, True), anchor="rm")
    d.text((1106, 600), f"{k/HZ:.2f} s", fill=MUTED, font=font(18), anchor="rm")
    return img.tobytes()


def render(folder: Path, path: Path):
    """Write one MP4. Additional holds never drop or interpolate control ticks."""
    folder, path = Path(folder), Path(path)
    if path.suffix.lower() != ".mp4" or path.exists():
        raise ValueError("Choose a new MP4 path")
    info, turns, views = _read(folder)
    path.parent.mkdir(exist_ok=True, parents=True)
    base, tint = _shell(info, turns)
    proc_args = [
        imageio_ffmpeg.get_ffmpeg_exe(), "-loglevel", "error", "-n",
        "-f", "rawvideo", "-pixel_format", "rgb24", "-video_size", f"{W}x{H}",
        "-framerate", str(HZ), "-i", "pipe:0", "-an", "-c:v", "libx264",
        "-pix_fmt", "yuv420p", "-preset", "veryfast", "-threads", "2",
        "-crf", "22", "-movflags", "+faststart", str(path),
    ]
    count = 0
    with subprocess.Popen(proc_args, stdin=subprocess.PIPE) as proc:
        with proc.stdin as stream:
            def still(item, number, phase, tick, repeats, marker=None):
                nonlocal count
                overlay = _panel(base, info, item, number, phase, tint)
                buf = _compose(overlay, views, tick, info["steps"], tint, marker)
                for _ in range(repeats):
                    stream.write(buf)
                count += repeats

            if turns:
                still(turns[0], 1, "intro", 0, 11)
            for i,row in enumerate(turns,1):
                still(row, i, "intro", row["start"], 21, row)
                main = _panel(base, info, row, i, "live", tint)
                for k in range(row["start"]+1, row["end"]+1):
                    stream.write(_compose(main, views, k, info["steps"], tint))
                    count += 1
                still(row, i, "end", row["end"], 19 if row.get("injected_steps") else 12)
            still(turns[-1] if turns else None, len(turns), "final", info["steps"], 37)
    if proc.returncode:
        raise subprocess.CalledProcessError(proc.returncode, proc_args)
    print(f"{path.name} | {info['steps']+1} raw observations | {count} encoded frames at {HZ} Hz")
    return count


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    render(args.folder, args.path)
