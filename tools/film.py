"""Render one recorded LIBERO policy, offline. Use the exact recorded model images for decision holds when available."""
import argparse
import json
import math
from functools import lru_cache
from pathlib import Path
import subprocess

import imageio_ffmpeg
from PIL import Image, ImageDraw, ImageFont, ImageOps

W, H = 1440, 810
SIZE, TOP = 560, 88
LEFT, RIGHT = 148, 732
BG, PANEL = "#0d1520", "#172332"
INK, MUTED, TEAL, GOLD = "#f3f7fa", "#afc2d4", "#59e0c4", "#ffc776"
ORANGE = "#ff9c3a"
POLICIES = {
    "rua": ("DeepSeek + RUA", TEAL),
    "bare": ("DeepSeek 直连", GOLD),
    "operator": ("人工选点 · 非模型跑分", "#90c9ff"),
}


@lru_cache(None)
def font(size, bold=False):
    for candidate in (
        "C:/Windows/Fonts/msyhbd.ttc" if bold else "C:/Windows/Fonts/msyh.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/System/Library/Fonts/PingFang.ttc",
    ):
        if Path(candidate).is_file():
            return ImageFont.truetype(candidate, size)
    raise RuntimeError("Install Microsoft YaHei, Noto Sans CJK or PingFang")


def label(draw, x, y, text, width, size=21, color=INK, bold=False, right=False):
    text = " ".join(str(text).split())
    while size > 16 and font(size, bold).getlength(text) > width:
        size -= 1
    face = font(size, bold)
    if face.getlength(text) > width:
        n = min(len(text), width)
        while n and face.getlength(text[:n] + "…") > width:
            n -= 1
        text = text[:n] + "…"
    draw.text((x, y), text, color, font=face, anchor="rm" if right else "lm")


def reason_lines(draw, reason):
    text = " ".join((reason or "").split()) or "无文字说明"
    x, width = 194, W - 224
    for size in (22, 20, 18, 16):
        face = font(size)
        if face.getlength(text) <= width:
            n = len(text)
            break
        # Fit a near-single-line explanation without hanging punctuation.
        if size > 18 and font(size - 2).getlength(text) <= width:
            continue
        n = min(len(text), width)
        while n and face.getlength(text[:n]) > width:
            n -= 1
        if face.getlength(text[n:]) <= width:
            breaks = [i for i in range(n, n // 2, -1)
                      if text[i-1] in "；，。！？、, " and face.getlength(text[i:]) <= width]
            if breaks:
                n = breaks[0]
            elif text[n:n+1] in "，。！？、,.":
                n -= 1
            break
    label(draw, x, 760, text[:n], width, size)
    if text[n:]:
        label(draw, x, 787, text[n:], width, size)


def mark_selection(image, action):
    """Overlay normalized image coordinates on a resized *copy*, never on the input file."""
    args = action["args"]
    x = round(args["u"] * (image.width - 1) / 999)
    y = round(args["v"] * (image.height - 1) / 999)
    draw = ImageDraw.Draw(image)
    # Leave the target center visible. Pillow clips strokes at image boundaries.
    for radius, color, width in ((16, "#2d1608", 5), (15, ORANGE, 3)):
        draw.ellipse((x - radius, y - radius, x + radius, y + radius), outline=color, width=width)
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            draw.line((x + dx * 10, y + dy * 10, x + dx * 23, y + dy * 23), color, width)


def shell(info):
    canvas = Image.new("RGB", (W, H), BG)
    draw = ImageDraw.Draw(canvas)
    policy, color = POLICIES[info["policy"]]
    draw.rectangle((0, 0, W, 3), color)
    draw.rectangle((0, 655, W, H), PANEL)
    label(draw, 30, 30, "LIBERO", 96, 24, INK, True)
    label(draw, 138, 30, policy, 181, 21, color, True)
    label(draw, 334, 30, info["task"], 680, 20)
    condition = info.get("condition")
    if condition == "diagnostic":
        draw.rounded_rectangle((1030, 12, 1307, 49), 6, fill="#632d2f")
        label(draw, 1043, 30, "干扰测试 · 首次抓取禁闭合", 251, 19, "#ffd7c0", True)
    elif condition == "clean":
        label(draw, 1300, 30, "官方原生工况", 250, 19, MUTED, True, right=True)
    label(draw, W - 30, 30, f"初态  {info['init_index']:02d}", 90, 18, MUTED, right=True)
    return canvas


def panel(base, info, item, count, mode):
    canvas = base.copy()
    draw = ImageDraw.Draw(canvas)
    color = POLICIES[info["policy"]][1]
    if mode == "explain":
        timing = "选点用时" if info["policy"] == "operator" else "推理耗时"
        status, tint = f"插入说明帧 · 定格时长不代表{timing}", GOLD
    elif mode == "finish":
        if info["success"]:
            status, tint = "结束定格 · 任务成功", TEAL
        else:
            stop = {"steps": "仿真步数用尽", "calls": "决策次数用尽"}.get(info.get("stop"), "回合结束")
            status, tint = f"结束定格 · 任务失败 · {stop}", "#ffab93"
    else:
        status, tint = "仿真回放 · 原速 1×", TEAL
    label(draw, LEFT + SIZE, 68, status, 345, 18, tint, True, right=True)
    if item is None:
        label(draw, LEFT, 701, "本次无决策记录", 850)
        return canvas
    label(draw, 30, 676, f"决策  {item['seq']+1:02d} / {count:02d}", 150, 20, color, True)
    final = mode == "finish"
    pose = item["after" if final else "before"]
    xyz = ", ".join(str(v) for v in pose["xyz_mm"])
    note = "结束读数" if final else "本轮输入"
    label(draw, 194, 676, f"{note}   XYZ ({xyz}) mm", 404, 19, MUTED)
    before, after = item["before"]["opening_mm"], item["after"]["opening_mm"]
    label(draw, 625, 676, f"回放统计   夹爪开度（执行前 → 后）  {before} → {after} mm",
          438, 19, INK)
    elapsed = "人工选点用时" if info["policy"] == "operator" else "本轮实测决策耗时"
    label(draw, W - 30, 676, f"{elapsed}   {item['elapsed_ms']:,.1f} ms",
          325, 19, INK, right=True)
    draw.line((30, 697, W - 30, 697), "#314253")
    action = item["action"]
    args = ", ".join(f"{k}={json.dumps(v, ensure_ascii=False)}" for k, v in action["args"].items())
    manual = info["policy"] == "operator"
    label(draw, 30, 720, "控制动作", 142, 20, color, True)
    label(draw, 194, 720, f"{action['skill']}({args})", 780, 22, INK, True)
    label(draw, 30, 760, "人工说明" if manual else "模型公开理由", 142, 20, color, True)
    reason_lines(draw, item.get("reason"))
    return canvas


def read_run(folder):
    info = json.loads((folder / "result.json").read_text(encoding="utf-8-sig"))
    rows = (folder / "decisions.jsonl").read_text(encoding="utf-8-sig").splitlines()
    actions = [json.loads(row) for row in rows if row.strip()]
    if info["hz"] <= 0 or type(info["success"]) is not bool:
        raise ValueError("Invalid frame rate or result")
    boundary = 0
    for i, row in enumerate(actions):
        if (row["seq"] != i or row["start"] != boundary or row["end"] < boundary
                or row["elapsed_ms"] < 0 or not math.isfinite(row["elapsed_ms"])):
            raise ValueError(f"Invalid decision or discontinuous frame sequence at row {i}")
        boundary = row["end"]
    if boundary != info["steps"]:
        raise ValueError("Last decision must end at result.steps")
    for view in ("frames", "wrist"):
        for index in range(boundary + 1):
            path = folder / view / f"{index:05d}.jpg"
            if not path.is_file():
                raise FileNotFoundError(path)
    return info, actions


def render(folder, target):
    if target.exists():
        raise FileExistsError(target)
    if target.suffix.lower() != ".mp4":
        raise ValueError("Specify a new .mp4 target")
    info, actions = read_run(folder)
    hz, steps = info["hz"], info["steps"]
    base = shell(info)

    def frame(canvas, index, decision=None, selection=None):
        draw = ImageDraw.Draw(canvas)
        timer = f"仿真  {index / hz:.2f} s      步  {index:03d} / {steps:03d}"
        label(draw, RIGHT + SIZE, 68, timer, 340, 18, right=True)
        views = (("frames", LEFT, "主相机"), ("wrist", RIGHT, "腕部相机"))
        for slot, (view, x, name) in enumerate(views):
            path = folder / view / f"{index:05d}.jpg"
            tint = MUTED
            if decision is not None:
                # Missing snapshots fall back per camera, never labelled as model input.
                snapshot = folder / "input" / f"{decision:02d}-{slot}.png"
                if snapshot.is_file():
                    path = snapshot
                    name += "   选点画面 · 定格" if info["policy"] == "operator" else "   模型输入 · 定格"
                    tint = GOLD
                else:
                    name += "   原画面 · 定格"
            draw.rectangle((x, 60, x + 4, 77), tint)
            label(draw, x + 14, 68, name, 195, 18, tint, True)
            with Image.open(path) as img:
                scaled = ImageOps.contain(img.convert("RGB"), (SIZE, SIZE), Image.Resampling.LANCZOS)
                if slot == 0 and selection is not None:
                    mark_selection(scaled, selection)
                    kind = "抓取" if selection["skill"] == "grasp" else "释放"
                    label(draw, W - 30, 720, f"橙色准星 · {kind}选点 · 仅回放标记（0–999）",
                          410, 19, ORANGE, True, right=True)
                canvas.paste(scaled, (x + (SIZE - scaled.width) // 2, TOP + (SIZE - scaled.height) // 2))
        draw.rectangle((LEFT, 650, RIGHT + SIZE, 653), "#26394c")
        if steps and index:
            draw.rectangle((LEFT, 650, LEFT + round((RIGHT + SIZE - LEFT) * index / steps), 653),
                           POLICIES[info["policy"]][1])
        return canvas.tobytes()

    command = [
        imageio_ffmpeg.get_ffmpeg_exe(), "-loglevel", "error", "-n",
        "-f", "rawvideo", "-pixel_format", "rgb24", "-video_size", f"{W}x{H}",
        "-framerate", str(hz), "-i", "pipe:0", "-an", "-c:v", "libx264",
        "-pix_fmt", "yuv420p", "-preset", "veryfast", "-crf", "16",
        "-movflags", "+faststart", str(target),
    ]
    stills = 0
    with subprocess.Popen(command, stdin=subprocess.PIPE) as process:
        with process.stdin as stream:
            for item in actions:
                # Hold only the shared boundary. Never repeat a movement tick.
                intro = panel(base, info, item, len(actions), "explain")
                still = frame(intro.copy(), item["start"], item["seq"])
                seconds = min(6.0, max(2.2, len(item.get("reason") or "") / 12))
                duration = round(hz * seconds)
                raw = 0
                if item["action"]["skill"] in ("grasp", "release"):
                    # Let viewers inspect the original input before the replay marker appears.
                    raw = round(hz * 0.6)
                    for _ in range(raw):
                        stream.write(still)
                    still = frame(intro, item["start"], item["seq"], item["action"])
                for _ in range(duration - raw):
                    stream.write(still)
                stills += duration
                moving = panel(base, info, item, len(actions), "move")
                for index in range(item["start"] + 1, item["end"] + 1):
                    stream.write(frame(moving.copy(), index))
            finish = panel(base, info, actions[-1] if actions else None, len(actions), "finish")
            last = frame(finish, steps)
            for _ in range(round(2 * hz)):
                stream.write(last)
            stills += round(2 * hz)
    if process.returncode:
        raise subprocess.CalledProcessError(process.returncode, command)
    print(f"{target} | simulation {steps / hz:.2f}s + annotated holds {stills / hz:.2f}s")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_dir", type=Path)
    parser.add_argument("new_target", type=Path)
    args = parser.parse_args()
    render(args.run_dir, args.new_target)
