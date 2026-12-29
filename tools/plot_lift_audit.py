"""Plot hand and entity movement using the checked offline lift audit only."""

import json
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "docs/qwen3"


def svg(records):
    rows = [(run, lift) for run, data in records.items() for lift in data["lifts"]]
    height = 168 + 74 * len(rows)
    chart = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 {height}" role="img">',
        "<title>Vertical hand displacement and maximum rise among logged centres</title>",
        f'<rect width="960" height="{height}" rx="16" fill="#f5f8fc"/>',
        '<g font-family="Segoe UI, Helvetica, sans-serif" fill="#152b44">',
        '<text x="28" y="39" font-size="23" font-weight="700">What moved during the lift?</text>',
        '<text x="28" y="68" font-size="15" fill="#51677e">Local RUABench observations · all distances in millimetres</text>',
    ]
    for x, title in (
        (28, "Run / action"),
        (200, "Hand rise"),
        (585, "Largest centre rise"),
        (791, "Gap at start → end"),
    ):
        chart.append(
            f'<text x="{x}" y="108" font-size="15" font-weight="600">{title}</text>'
        )
    max_rise = max(1, max(row["hand_rise_mm"] for _, row in rows))
    for i, (key, row) in enumerate(rows):
        y = 151 + 74 * i
        mm = row["hand_rise_mm"]
        label = f"{escape(key)} / {row['seq']}"
        gap = f"{row['initial_gap_mm']} → {row['final_gap_mm']}"
        peak = row["max_logged_center_rise_mm"]
        chart.extend(
            [
                f'<path d="M28 {y - 30}H932" stroke="#d8e2ea"/>',
                f'<text x="28" y="{y + 6}" font-size="17">{label}</text>',
                f'<rect x="200" y="{y - 7}" width="293" height="14" rx="4" fill="#d7ebe9"/>',
                f'<rect x="200" y="{y - 7}" width="{max(0, mm) * 293 / max_rise:.1f}" height="14" rx="4" fill="#087f78"/>',
                f'<text x="511" y="{y + 6}" font-size="18" font-weight="600">{mm}</text>',
                f'<text x="585" y="{y + 6}" font-size="18" font-weight="600">{peak:.2f}</text>',
                f'<text x="791" y="{y + 6}" font-size="18" fill="#9c440d" font-weight="600">{gap}</text>',
            ]
        )
    chart.extend(
        [
            f'<text x="28" y="{height - 20}" fill="#51677e" font-size="14">Peak centre rise is measured across all logged entities. It cannot identify the grasped object.</text>',
            "</g></svg>",
        ]
    )
    return "\n".join(chart) + "\n"


if __name__ == "__main__":
    records = json.loads((ROOT / "lift-audit.json").read_text(encoding="utf8"))
    (ROOT / "lift-audit.svg").write_text(svg(records), encoding="utf8", newline="\n")
