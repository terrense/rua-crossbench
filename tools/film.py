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
    label(draw, 334, 30, info["task"], 450 if "restart" in info else 680, 20)
    if "restart" in info:
        label(draw, 800, 30, f"第 {info['restart']} 步格式重试后续跑", 220, 17, GOLD, True)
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
    if mode in ("explain", "extra"):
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
    if mode == "extra":
        label(draw, 625, 676, f"动作执行前   夹爪开度  {before} mm", 438, 19, INK)
    else:
        label(draw, 625, 676, f"回放统计   夹爪开度（执行前 → 后）  {before} → {after} mm",
              438, 19, INK)
    elapsed = "人工选点用时" if info["policy"] == "operator" else "本轮实测决策耗时"
    label(draw, W - 30, 676, f"{elapsed}   {item['elapsed_ms']:,.1f} ms",
          325, 19, INK, right=True)
    draw.line((30, 697, W - 30, 697), "#314253")
    action = item["action"]
    manual = info["policy"] == "operator"
    label(draw, 30, 720, "控制动作", 142, 20, color, True)
    label(draw, 194, 720, action_text(action), 780, 22, INK, True)
    label(draw, 30, 760, "人工说明" if manual else "模型公开理由", 142, 20, color, True)
    reason_lines(draw, item.get("reason"))
    return canvas


BRANCHES_PER_PAGE = 4


def detail_path(folder, item):
    return Path(folder) / "input" / f"{item['seq']:02d}-2.png"


def review_pages(item):
    review = item.get("deliberation")
    if not review:
        return 0
    return max(1, math.ceil(len(review.get("branches", ())) / BRANCHES_PER_PAGE))


def hold_frames(folder, item, hz):
    """Decision still counts in display order: camera pair, optional crop, all review pages.

    Motion contributes item["end"] - item["start"] further frames, then the
    final episode result adds round(2 * hz) frames once, after all decisions.
    """
    seconds = min(6.0, max(2.2, len(item.get("reason") or "") / 12))
    pair = round(hz * seconds)
    detail = round(hz * 2.4) if detail_path(folder, item).is_file() else 0
    review = review_pages(item) * round(hz * 5)
    return pair, detail, review


def action_text(action):
    args = ", ".join(f"{k}={json.dumps(v, ensure_ascii=False)}" for k, v in action["args"].items())
    return f"{action['skill']}({args})"


def detail_frame(canvas, folder, item, manual):
    draw = ImageDraw.Draw(canvas)
    title = "局部放大拼图 · 选点画面" if manual else "模型输入 03 · 局部放大拼图"
    label(draw, 30, 68, title, 315, 21, GOLD, True)
    with Image.open(detail_path(folder, item)) as image:
        scaled = ImageOps.contain(image.convert("RGB"), (W - 60, SIZE), Image.Resampling.LANCZOS)
    canvas.paste(scaled, (30 + (W - 60 - scaled.width) // 2, TOP + (SIZE - scaled.height) // 2))
    return canvas.tobytes()


def review_frame(canvas, item, page):
    review = item["deliberation"]
    branches = review.get("branches", [])
    selected = review.get("selected")
    draw = ImageDraw.Draw(canvas)
    label(draw, 30, 68, "RUA 审议 · 候选动作", 310, 21, TEAL, True)
    draw.rounded_rectangle((30, 94, W - 30, 160), 10, fill=PANEL)
    label(draw, 54, 126, f"恢复记忆命中  {review.get('recalled', 0)} 条", 245, 23, INK, True)
    choice = f"选中第 {selected+1} 项" if selected in range(len(branches)) else "未记录选择"
    label(draw, 319, 126, f"{len(branches)} 个候选  /  {choice}", 340, 22, TEAL, True)
    label(draw, 690, 126, "候选结果与评分均为预测，非环境真值", 500, 23, GOLD, True)
    label(draw, W - 54, 126, f"第 {page+1} / {review_pages(item)} 页", 160, 20, MUTED, right=True)

    start = page * BRANCHES_PER_PAGE
    shown = branches[start:start + BRANCHES_PER_PAGE]
    if not shown:
        label(draw, 55, 258, "本轮未记录候选动作", 620, 23, MUTED)
        return canvas.tobytes()
    stride = min(154, 480 // len(shown))
    for offset, branch in enumerate(shown):
        index = start + offset
        chosen = index == selected
        x, y = 30, 174 + offset * stride
        mid = y + (stride - 10) // 2
        accent = TEAL if chosen else MUTED
        draw.rounded_rectangle((x, y, W - x, y + stride - 10), 10,
                               fill="#133933" if chosen else PANEL,
                               outline=TEAL if chosen else "#314253", width=2 if chosen else 1)
        label(draw, 56, mid - 17, f"{index+1:02d}", 80, 26, accent, True)
        label(draw, 56, mid + 17, "选中" if chosen else "备选", 85, 18, accent, True)
        label(draw, 151, mid - 21, action_text(branch["action"]), 985, 24, INK, True)
        label(draw, 151, mid + 21, "预测", 64, 20, accent, True)
        label(draw, 218, mid + 21, branch["outcome"], 942, 21, INK)
        label(draw, W - 64, mid, f"预评分   {branch['score']}", 180, 23, accent, True, right=True)
    return canvas.tobytes()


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
    if info["policy"]=="rua" and info["condition"]=="diagnostic" and (folder.parent/"continuation.json").exists():
        resume=json.loads((folder.parent/"continuation.json").read_text(encoding="utf8"))
        info["restart"]=resume["at_control"]
    hz, steps = info["hz"], info["steps"]
    base = shell(info)

    def clock(canvas, index):
        draw = ImageDraw.Draw(canvas)
        timer = f"仿真  {index / hz:.2f} s      步  {index:03d} / {steps:03d}"
        label(draw, RIGHT + SIZE, 68, timer, 340, 18, right=True)
        draw.rectangle((LEFT, 650, RIGHT + SIZE, 653), "#26394c")
        if steps and index:
            draw.rectangle((LEFT, 650, LEFT + round((RIGHT + SIZE - LEFT) * index / steps), 653),
                           POLICIES[info["policy"]][1])

    def frame(canvas, index, decision=None, selection=None):
        clock(canvas, index)
        draw = ImageDraw.Draw(canvas)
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
                duration, detail, review = hold_frames(folder, item, hz)
                raw = 0
                if item["action"]["skill"] in ("grasp", "release"):
                    # Let viewers inspect the original input before the replay marker appears.
                    raw = round(hz * 0.6)
                    for _ in range(raw):
                        stream.write(still)
                    still = frame(intro, item["start"], item["seq"], item["action"])
                for _ in range(duration - raw):
                    stream.write(still)
                if detail or review:
                    extra = panel(base, info, item, len(actions), "extra")
                    clock(extra, item["start"])
                    if detail:
                        zoom = detail_frame(extra.copy(), folder, item, info["policy"] == "operator")
                        for _ in range(detail):
                            stream.write(zoom)
                    pages = review_pages(item)
                    for page in range(pages):
                        table = review_frame(extra.copy(), item, page)
                        for _ in range(review // pages):
                            stream.write(table)
                stills += duration + detail + review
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
