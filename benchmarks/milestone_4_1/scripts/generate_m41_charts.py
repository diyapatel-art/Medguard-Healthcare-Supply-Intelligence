"""Generate SVG comparison & sensitivity charts for Milestone 4.1."""

import csv
from pathlib import Path
from xml.sax.saxutils import escape

PAL = {
    "bg": "#FBF9F4",
    "card": "#FFFFFF",
    "border": "#D8D2C5",
    "ink": "#343B35",
    "muted": "#6D766E",
    "sage": "#4C6B4E",
    "teal": "#3D6D67",
    "amber": "#C48A28",
    "red": "#B83C34",
}


def _header(w: int, h: int, title: str, subtitle: str) -> list[str]:
    return [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" style="font-family:Inter,Arial,sans-serif;background:{PAL["bg"]};">',
        f'<rect x="1" y="1" width="{w - 2}" height="{h - 2}" rx="12" fill="{PAL["card"]}" stroke="{PAL["border"]}"/>',
        f'<text x="26" y="34" font-size="17" font-weight="700" fill="{PAL["ink"]}">{escape(title)}</text>',
        f'<text x="26" y="54" font-size="12" fill="{PAL["muted"]}">{escape(subtitle)}</text>',
    ]


def build_split_comparison_chart(bm_dir: Path, charts_dir: Path) -> Path:
    with (bm_dir / "stockout_baseline_vs_improved.csv").open(encoding="utf-8") as fh:
        rows = [r for r in csv.DictReader(fh) if r["scope"] == "SPLIT:FINAL_TEST"]

    base = next(r for r in rows if r["model"] == "BASELINE_M4")
    imp = next(r for r in rows if r["model"] == "IMPROVED_M41")

    w, h = 840, 380
    lines = _header(
        w,
        h,
        "Untouched FINAL_TEST (N=40): Baseline vs Milestone 4.1 Improved",
        "Lower MAE/RMSE is better; higher Precision/Recall/F1 is better (held-out synthetic ledgers)",
    )
    metrics = [
        ("Precision", float(base["precision"]) * 100, float(imp["precision"]) * 100, "%"),
        ("Recall", float(base["recall"]) * 100, float(imp["recall"]) * 100, "%"),
        ("F1 Score", float(base["f1"]) * 100, float(imp["f1"]) * 100, "%"),
        ("MAE (×10)", float(base["mae_days"]) * 10, float(imp["mae_days"]) * 10, ""),
        ("RMSE (×10)", float(base["rmse_days"]) * 10, float(imp["rmse_days"]) * 10, ""),
    ]

    lines.append(f'<rect x="{w - 270}" y="22" width="12" height="12" rx="2" fill="{PAL["amber"]}"/>')
    lines.append(f'<text x="{w - 252}" y="32" font-size="11" fill="{PAL["ink"]}">Baseline (M4)</text>')
    lines.append(f'<rect x="{w - 155}" y="22" width="12" height="12" rx="2" fill="{PAL["teal"]}"/>')
    lines.append(f'<text x="{w - 137}" y="32" font-size="11" fill="{PAL["ink"]}">Improved (M4.1)</text>')

    left, right, top, bottom = 70, w - 40, 88, h - 55
    max_y = max([max(b, i) for _, b, i, _ in metrics] + [100.0])
    grp_w = (right - left) / len(metrics)
    bw = 42

    for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
        y = bottom - frac * (bottom - top)
        lines.append(f'<line x1="{left}" y1="{y:.1f}" x2="{right}" y2="{y:.1f}" stroke="#ECE7DC"/>')

    for idx, (label, b_v, i_v, unit) in enumerate(metrics):
        cx = left + (idx + 0.5) * grp_w
        bh = (b_v / max_y) * (bottom - top)
        ih = (i_v / max_y) * (bottom - top)
        lines.append(f'<rect x="{cx - bw - 3:.1f}" y="{bottom - bh:.1f}" width="{bw}" height="{max(1.0, bh):.1f}" rx="4" fill="{PAL["amber"]}"/>')
        lines.append(f'<rect x="{cx + 3:.1f}" y="{bottom - ih:.1f}" width="{bw}" height="{max(1.0, ih):.1f}" rx="4" fill="{PAL["teal"]}"/>')
        b_lbl = f"{b_v:.1f}%" if unit == "%" else f"{b_v / 10:.2f}d"
        i_lbl = f"{i_v:.1f}%" if unit == "%" else f"{i_v / 10:.2f}d"
        lines.append(f'<text x="{cx - bw / 2 - 3:.1f}" y="{bottom - bh - 5:.1f}" text-anchor="middle" font-size="10" fill="{PAL["ink"]}">{b_lbl}</text>')
        lines.append(f'<text x="{cx + bw / 2 + 3:.1f}" y="{bottom - ih - 5:.1f}" text-anchor="middle" font-size="10" fill="{PAL["ink"]}">{i_lbl}</text>')
        lines.append(f'<text x="{cx:.1f}" y="{bottom + 20}" text-anchor="middle" font-size="11" font-weight="600" fill="{PAL["ink"]}">{escape(label)}</text>')

    lines.append("</svg>")
    out = charts_dir / "stockout_baseline_vs_improved_metrics.svg"
    out.write_text("\n".join(lines), encoding="utf-8")
    return out


def build_fn_fp_chart(bm_dir: Path, charts_dir: Path) -> Path:
    with (bm_dir / "stockout_baseline_vs_improved.csv").open(encoding="utf-8") as fh:
        rows = [r for r in csv.DictReader(fh) if r["scope"].startswith("SPLIT:")]

    w, h = 820, 360
    lines = _header(
        w,
        h,
        "Missed Urgent Stockouts (FN) & False Alarms (FP) Across Splits",
        "Lower FN and FP counts indicate stronger emergency alert detection without alarm fatigue",
    )
    splits = ["DEV", "CALIBRATION", "FINAL_TEST"]
    left, right, top, bottom = 70, w - 40, 88, h - 55
    grp_w = (right - left) / len(splits)
    max_y = max([max(int(r["fn"]), int(r["fp"])) for r in rows] + [12])

    bars_meta = [
        ("Base FN", PAL["red"]),
        ("Impr FN", PAL["sage"]),
        ("Base FP", PAL["amber"]),
        ("Impr FP", PAL["teal"]),
    ]
    for i, (lbl, col) in enumerate(bars_meta):
        lx = left + i * 130
        lines.append(f'<rect x="{lx}" y="66" width="11" height="11" rx="2" fill="{col}"/>')
        lines.append(f'<text x="{lx + 15}" y="76" font-size="11" fill="{PAL["ink"]}">{lbl}</text>')

    for idx, sp in enumerate(splits):
        b = next(r for r in rows if r["scope"] == f"SPLIT:{sp}" and r["model"] == "BASELINE_M4")
        im = next(r for r in rows if r["scope"] == f"SPLIT:{sp}" and r["model"] == "IMPROVED_M41")
        vals = [int(b["fn"]), int(im["fn"]), int(b["fp"]), int(im["fp"])]
        gx = left + idx * grp_w + 35
        bw = 34
        for j, (v, (_, col)) in enumerate(zip(vals, bars_meta)):
            bh = (v / max_y) * (bottom - top)
            bx = gx + j * (bw + 6)
            lines.append(f'<rect x="{bx:.1f}" y="{bottom - bh:.1f}" width="{bw}" height="{max(1.0, bh):.1f}" rx="4" fill="{col}"/>')
            lines.append(f'<text x="{bx + bw / 2:.1f}" y="{bottom - bh - 5:.1f}" text-anchor="middle" font-size="10" fill="{PAL["ink"]}">{v}</text>')
        lines.append(f'<text x="{gx + 75:.1f}" y="{bottom + 20}" text-anchor="middle" font-size="11" font-weight="600" fill="{PAL["ink"]}">{sp}</text>')

    lines.append("</svg>")
    out = charts_dir / "stockout_fn_fp_across_splits.svg"
    out.write_text("\n".join(lines), encoding="utf-8")
    return out


def build_sensitivity_chart(bm_dir: Path, charts_dir: Path) -> Path:
    with (bm_dir / "sensitivity_analysis.csv").open(encoding="utf-8") as fh:
        rows = [r for r in csv.DictReader(fh) if r["axis"] == "3_medicine_criticality"]

    w, h = 820, 360
    lines = _header(
        w,
        h,
        "Counterfactual Sensitivity: Paracetamol 30u Net Benefit vs Criticality Tier",
        "Demonstrates transparent rank crossover: DO_NOTHING wins for minor gaps, intervention wins when criticality rises",
    )
    left, right, top, bottom = 90, w - 40, 88, h - 55
    vals = [float(r["redist_net_ref_inr"]) for r in rows]
    max_abs = max([abs(v) for v in vals] + [500.0])
    zero_y = top + (bottom - top) * 0.65

    lines.append(f'<line x1="{left}" y1="{zero_y:.1f}" x2="{right}" y2="{zero_y:.1f}" stroke="{PAL["ink"]}" stroke-width="1.5"/>')
    lines.append(f'<text x="{left - 8}" y="{zero_y + 4:.1f}" text-anchor="end" font-size="11" fill="{PAL["ink"]}">INR 0</text>')

    grp_w = (right - left) / len(rows)
    for idx, r in enumerate(rows):
        v = float(r["redist_net_ref_inr"])
        cx = left + (idx + 0.5) * grp_w
        if v >= 0:
            bar_h = (v / max_abs) * (zero_y - top)
            by = zero_y - bar_h
            col = PAL["sage"]
        else:
            bar_h = (abs(v) / max_abs) * (bottom - zero_y)
            by = zero_y
            col = PAL["red"]
        lines.append(f'<rect x="{cx - 32:.1f}" y="{by:.1f}" width="64" height="{max(2.0, bar_h):.1f}" rx="4" fill="{col}"/>')
        ty = by - 6 if v >= 0 else by + bar_h + 13
        lines.append(f'<text x="{cx:.1f}" y="{ty:.1f}" text-anchor="middle" font-size="10" fill="{PAL["ink"]}">{v:+.0f} ({r["recommended_strategy"]})</text>')
        lines.append(f'<text x="{cx:.1f}" y="{bottom + 20}" text-anchor="middle" font-size="10" font-weight="600" fill="{PAL["ink"]}">{escape(r["param_value"])}</text>')

    lines.append("</svg>")
    out = charts_dir / "counterfactual_sensitivity_chart.svg"
    out.write_text("\n".join(lines), encoding="utf-8")
    return out


def generate_all(bm_dir: Path) -> list[str]:
    charts_dir = bm_dir / "charts"
    charts_dir.mkdir(parents=True, exist_ok=True)
    return [
        str(build_split_comparison_chart(bm_dir, charts_dir)),
        str(build_fn_fp_chart(bm_dir, charts_dir)),
        str(build_sensitivity_chart(bm_dir, charts_dir)),
    ]


if __name__ == "__main__":
    bm = Path(__file__).resolve().parents[1]
    print(generate_all(bm))
