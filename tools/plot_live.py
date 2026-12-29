"""Rebuild the local Q4 timeline from checked public summaries with the stdlib."""

import json
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "docs/live-rua"
COLORS = {
    "grasp": "#087f78",
    "move": "#5275cd",
    "release": "#a0640d",
    "open": "#83539c",
    "close": "#83539c",
    "wait": "#727e90",
}
NAMES = {
    "bc1b3fb": "Baseline",
    "7fce6a1": "Jaw feedback",
    "22308f4": "Recovery + depth¹",
    "8f55c4f": "Ramped lift",
    "f7f2356": "Viewpoint guard",
    "3ee5e7d": "Default speed",
}
INK = "#152b44"
MUTED = "#51677e"
LEFT = 250
SCALE = 1.14


def plot(files):
    rows = []
    for path in files:
        r = json.loads(path.read_bytes())
        n, trial = r["native"], r["trial"]
        if r["model"] != "q4_k_m" or "trace" not in r:
            continue
        if r["benchmark"] == "RUABench":
            if not n["valid"]:
                continue
            name = "RUABench   /   " + trial["trial_id"]
            score = f"{n['score']} / 100"
            success = n["status"] == "success"
        else:
            if n["success"] is None:
                continue
            name = (
                f"LIBERO   /   {trial['suite']} · task {trial['task_id']} · initial {trial['trial']}"
                if r["benchmark"] == "LIBERO"
                else f"robosuite   /   {trial['task_id']} · seed {trial['seed']}"
            )
            score = "Pass" if n["success"] else "Fail"
            success = n["success"]
        rows.append((name, r, score, success))
    doc = []

    def txt(x, y, value, size=15, weight=400, color=INK, anchor="start"):
        doc.append(
            f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" '
            f'text-anchor="{anchor}" fill="{color}">{escape(str(value))}</text>'
        )

    def rect(x, y, w, h, fill):
        doc.append(
            f'<rect x="{x:.2f}" y="{y}" width="{w:.2f}" height="{h}" fill="{fill}"/>'
        )

    txt(36, 49, "RUA   /   Control steps by skill", 29, 700)
    txt(
        36,
        78,
        "Local development episodes     ·     20 Hz     ·     Qwen2.5-3B-Instruct Q4_K_M     ·     6 decisions maximum",
        16,
        400,
        MUTED,
    )
    for x, label, color in [
        (36, "Grasp", COLORS["grasp"]),
        (154, "Move", COLORS["move"]),
        (262, "Release", COLORS["release"]),
        (404, "Open / close", COLORS["open"]),
        (568, "Interrupted skill", "#c1463b"),
        (782, "Native stop before receipt", MUTED),
    ]:
        if x == 568:
            doc.append(f'<circle cx="{x + 7}" cy="111" r="5" fill="{color}"/>')
        elif x == 782:
            txt(x, 116, "◇", 18, 700, color)
        else:
            rect(x, 104, 14, 14, color)
        txt(x + 23, 117, label, 15, 500)
    y = 146
    for name in dict.fromkeys(row[0] for row in rows):
        rect(28, y, 1084, 34, "#e6edf5")
        txt(40, y + 23, name, 16, 700)
        txt(1008, y + 23, "Steps", 14, 600, MUTED, "end")
        txt(1095, y + 23, "Result", 14, 600, MUTED, "end")
        y += 35
        for group, r, score, success in rows:
            if group != name:
                continue
            t = r["trace"]
            used = t["horizon"] - t["remaining"]
            txt(40, y + 24, r["id"], 14, 700)
            txt(111, y + 24, NAMES[r["rua"][:7]], 14, 500, MUTED)
            rect(LEFT, y + 12, t["horizon"] * SCALE, 14, "#edf2f7")
            for tick in range(0, t["horizon"] + 1, 100):
                rect(LEFT + tick * SCALE, y + 9, 1, 20, "#d0dce8")
            total = 0
            markers = []
            for s in t["steps"]:
                length = s.get("steps", used - total)
                x = LEFT + SCALE * total
                width = length * SCALE
                doc.append(
                    f"<g><title>{escape(s['skill'])} · {length} steps · "
                    f"{escape(s.get('status', 'not confirmed'))}</title>"
                )
                rect(x, y + 12, max(0.5, width - 1), 14, COLORS[s["skill"]])
                total += length
                if "status" not in s:
                    txt(x + width, y + 25, "◇", 18, 700, INK, "middle")
                elif s["status"] != "reached":
                    markers.append(
                        f'<circle cx="{x + width:.2f}" cy="{y + 19}" r="4.75" '
                        'stroke="white" stroke-width="1.5" fill="#c1463b"/>'
                    )
                doc.append("</g>")
            doc.extend(markers)
            if total != used:
                raise ValueError("unaccounted controls")
            txt(1008, y + 24, used, 15, 600, INK, "end")
            txt(
                1095, y + 24, score, 15, 700, "#087f78" if success else "#9a4435", "end"
            )
            y += 37
        y += 8
    for tick in range(0, 601, 100):
        txt(LEFT + tick * SCALE, y + 10, tick, 13, 500, MUTED, "middle")
    txt(
        40,
        y + 43,
        "Tracks show each policy budget. Simulator time after the final command is excluded.",
        15,
        400,
        MUTED,
    )
    txt(
        40,
        y + 67,
        "¹ Depth is available only in RUABench. Native Lift success measures height, not retention or delivery.",
        15,
        400,
        MUTED,
    )
    height = y + 90
    return "\n".join(
        [
            (
                f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1140 {height}" width="1140" height="{height}" '
                'font-family="Segoe UI, DejaVu Sans, sans-serif" role="img">'
            ),
            "<title>RUA local episodes, measured steps by skill and native result</title>",
            '<rect width="100%" height="100%" fill="#ffffff"/>',
            *doc,
            "</svg>",
            "",
        ]
    )


if __name__ == "__main__":
    chart = plot(sorted((ROOT / "episodes").glob("*.json")))
    (ROOT / "control-steps.svg").write_text(chart, encoding="utf8", newline="\n")
