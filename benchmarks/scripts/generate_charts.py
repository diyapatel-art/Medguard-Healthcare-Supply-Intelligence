"""Generate publication-grade SVG benchmark charts from generated CSV outputs."""

import csv
from pathlib import Path
from xml.sax.saxutils import escape


PALETTE = {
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


def _svg_header(width: int, height: int, title: str, subtitle: str) -> list[str]:
    return [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" style="font-family:Inter,Arial,sans-serif;background:{PALETTE["bg"]};">',
        f'<rect x="1" y="1" width="{width - 2}" height="{height - 2}" rx="12" fill="{PALETTE["card"]}" stroke="{PALETTE["border"]}"/>',
        f'<text x="28" y="36" font-size="18" font-weight="700" fill="{PALETTE["ink"]}">{escape(title)}</text>',
        f'<text x="28" y="56" font-size="12" fill="{PALETTE["muted"]}">{escape(subtitle)}</text>',
    ]


def build_stockout_chart(bm_dir: Path, charts_dir: Path) -> Path:
    with (bm_dir / "stockout_metrics.csv").open(encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))

    comp = [r for r in rows if r["abs_error_days"] != "N/A"][:14]
    w, h = 920, 440
    lines = _svg_header(
        w,
        h,
        "Stockout Prediction vs Ground-Truth Runway Error (Days)",
        "Deterministic 30-day baseline vs independent ground-truth ledger (0 data leakage; synthetic data)",
    )
    left, right, top, bottom = 210, w - 40, 82, h - 42
    max_val = max(
        [max(float(r["pred_days_until_stockout"]), float(r["actual_days_until_stockout"])) for r in comp] + [10.0]
    )
    row_h = (bottom - top) / max(1, len(comp))

    # Grid lines
    for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
        x = left + frac * (right - left)
        val = round(frac * max_val, 1)
        lines.append(f'<line x1="{x:.1f}" y1="{top}" x2="{x:.1f}" y2="{bottom}" stroke="#ECE7DC" stroke-width="1"/>')
        lines.append(f'<text x="{x:.1f}" y="{bottom + 18}" text-anchor="middle" font-size="11" fill="{PALETTE["muted"]}">{val}d</text>')

    # Legend
    lines.append(f'<rect x="{w - 260}" y="22" width="12" height="12" rx="2" fill="{PALETTE["teal"]}"/>')
    lines.append(f'<text x="{w - 242}" y="32" font-size="11" fill="{PALETTE["ink"]}">Predicted Days</text>')
    lines.append(f'<rect x="{w - 140}" y="22" width="12" height="12" rx="2" fill="{PALETTE["amber"]}"/>')
    lines.append(f'<text x="{w - 122}" y="32" font-size="11" fill="{PALETTE["ink"]}">Actual Days</text>')

    for idx, r in enumerate(comp):
        y0 = top + idx * row_h + 4
        bar_h = max(6.0, (row_h - 10) / 2)
        pw = (float(r["pred_days_until_stockout"]) / max_val) * (right - left)
        aw = (float(r["actual_days_until_stockout"]) / max_val) * (right - left)
        lines.append(f'<text x="{left - 8}" y="{y0 + bar_h + 2:.1f}" text-anchor="end" font-size="11" fill="{PALETTE["ink"]}">{escape(r["scenario_id"][:26])}</text>')
        lines.append(f'<rect x="{left}" y="{y0:.1f}" width="{pw:.1f}" height="{bar_h:.1f}" rx="3" fill="{PALETTE["teal"]}"/>')
        lines.append(f'<rect x="{left}" y="{y0 + bar_h + 2:.1f}" width="{aw:.1f}" height="{bar_h:.1f}" rx="3" fill="{PALETTE["amber"]}"/>')

    lines.append("</svg>")
    out = charts_dir / "stockout_accuracy_chart.svg"
    out.write_text("\n".join(lines), encoding="utf-8")
    return out


def build_counterfactual_chart(bm_dir: Path, charts_dir: Path) -> Path:
    with (bm_dir / "simulation_comparison.csv").open(encoding="utf-8") as fh:
        rows = [r for r in csv.DictReader(fh) if r["module"] == "COUNTERFACTUAL" and r["scenario_id"] in ("CF01_urgent_shortage_with_surplus", "CF03_cold_chain_blocked_procure_slow", "CF05_short_dated_transfer_expiry_risk")]

    w, h = 860, 390
    lines = _svg_header(
        w,
        h,
        "Counterfactual Strategy Comparison: Expected Shortage Days (14-Day Horizon)",
        "Lower is better; illustrates where redistribution helps vs where cold-chain/lead time leaves unmet shortage",
    )
    left, right, top, bottom = 70, w - 40, 90, h - 75
    scenarios = ["CF01_urgent_shortage_with_surplus", "CF03_cold_chain_blocked_procure_slow", "CF05_short_dated_transfer_expiry_risk"]
    strats = ["DO_NOTHING", "REDISTRIBUTE", "PROCURE", "HYBRID"]
    colors = {
        "DO_NOTHING": PALETTE["red"],
        "REDISTRIBUTE": PALETTE["sage"],
        "PROCURE": PALETTE["amber"],
        "HYBRID": PALETTE["teal"],
    }
    max_y = max([float(r["shortage_days_or_after"]) for r in rows] + [14.0])
    grp_w = (right - left) / len(scenarios)
    bar_w = (grp_w - 36) / len(strats)

    for idx, strat in enumerate(strats):
        lx = left + idx * 145
        lines.append(f'<rect x="{lx}" y="66" width="11" height="11" rx="2" fill="{colors[strat]}"/>')
        lines.append(f'<text x="{lx + 16}" y="76" font-size="11" fill="{PALETTE["ink"]}">{strat}</text>')

    for y_val in (0, 3.5, 7, 10.5, 14):
        y = bottom - (y_val / max_y) * (bottom - top)
        lines.append(f'<line x1="{left}" y1="{y:.1f}" x2="{right}" y2="{y:.1f}" stroke="#ECE7DC"/>')
        lines.append(f'<text x="{left - 8}" y="{y + 4:.1f}" text-anchor="end" font-size="11" fill="{PALETTE["muted"]}">{y_val}d</text>')

    for g_idx, sc in enumerate(scenarios):
        gx = left + g_idx * grp_w + 18
        lines.append(f'<text x="{gx + (grp_w - 36) / 2:.1f}" y="{bottom + 24}" text-anchor="middle" font-size="11" font-weight="600" fill="{PALETTE["ink"]}">{sc.split("_")[0]}: {sc.split("_", 1)[1][:22]}</text>')
        for s_idx, strat in enumerate(strats):
            match = next((r for r in rows if r["scenario_id"] == sc and r["strategy_or_type"] == strat), None)
            if match is None:
                continue
            val = float(match["shortage_days_or_after"])
            bh = (val / max_y) * (bottom - top)
            bx = gx + s_idx * bar_w
            by = bottom - bh
            lines.append(f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bar_w - 4:.1f}" height="{max(1.0, bh):.1f}" rx="4" fill="{colors[strat]}"/>')
            lines.append(f'<text x="{bx + (bar_w - 4) / 2:.1f}" y="{by - 5:.1f}" text-anchor="middle" font-size="10" fill="{PALETTE["ink"]}">{val}d</text>')

    lines.append("</svg>")
    out = charts_dir / "counterfactual_shortage_chart.svg"
    out.write_text("\n".join(lines), encoding="utf-8")
    return out


def build_performance_chart(bm_dir: Path, charts_dir: Path) -> Path:
    with (bm_dir / "performance_results.csv").open(encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))

    ops = [
        ("service:list_stockout_predictions", "Stockout Predictions", PALETTE["teal"]),
        ("service:analyze_expiry_and_fefo", "Expiry & FEFO", PALETTE["sage"]),
        ("service:run_network_simulation", "Digital Twin Simulation", PALETTE["amber"]),
        ("service:evaluate_redistribution_options", "Redistribution Eval", PALETTE["red"]),
    ]
    scales = ["5", "25", "100", "500"]
    w, h = 860, 400
    lines = _svg_header(
        w,
        h,
        "Backend Scaling Performance (5 -> 500 Synthetic Facilities)",
        "Measured wall-clock runtime (ms) on local SQLite benchmark datasets",
    )
    left, right, top, bottom = 75, w - 40, 95, h - 55
    max_ms = max(
        [float(r["elapsed_ms"]) for r in rows if r["operation"] in [o[0] for o in ops]] + [100.0]
    )

    for idx, (_, label, col) in enumerate(ops):
        lx = left + idx * 185
        lines.append(f'<rect x="{lx}" y="68" width="12" height="4" rx="2" fill="{col}"/>')
        lines.append(f'<text x="{lx + 17}" y="74" font-size="11" fill="{PALETTE["ink"]}">{escape(label)}</text>')

    for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
        y = bottom - frac * (bottom - top)
        lines.append(f'<line x1="{left}" y1="{y:.1f}" x2="{right}" y2="{y:.1f}" stroke="#ECE7DC"/>')
        lines.append(f'<text x="{left - 8}" y="{y + 4:.1f}" text-anchor="end" font-size="11" fill="{PALETTE["muted"]}">{int(round(frac * max_ms))}ms</text>')

    xs = [left + (i / (len(scales) - 1)) * (right - left - 30) + 15 for i in range(len(scales))]
    for x, sc in zip(xs, scales):
        lines.append(f'<text x="{x:.1f}" y="{bottom + 22}" text-anchor="middle" font-size="11" font-weight="600" fill="{PALETTE["ink"]}">{sc} facilities</text>')

    for op_key, _, col in ops:
        pts = []
        for x, sc in zip(xs, scales):
            m = next((r for r in rows if r["operation"] == op_key and r["facilities"] == sc), None)
            if m:
                y = bottom - (float(m["elapsed_ms"]) / max_ms) * (bottom - top)
                pts.append((x, y, float(m["elapsed_ms"])))
        if pts:
            poly = " ".join(f"{px:.1f},{py:.1f}" for px, py, _ in pts)
            lines.append(f'<polyline fill="none" stroke="{col}" stroke-width="2.5" points="{poly}"/>')
            for px, py, val in pts:
                lines.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="4.5" fill="{col}"/>')
                lines.append(f'<text x="{px:.1f}" y="{py - 9:.1f}" text-anchor="middle" font-size="10" fill="{PALETTE["ink"]}">{int(round(val))}ms</text>')

    lines.append("</svg>")
    out = charts_dir / "performance_scaling_chart.svg"
    out.write_text("\n".join(lines), encoding="utf-8")
    return out


def generate_all(bm_dir: Path) -> list[str]:
    charts_dir = bm_dir / "charts"
    charts_dir.mkdir(parents=True, exist_ok=True)
    generated = [
        str(build_stockout_chart(bm_dir, charts_dir)),
        str(build_counterfactual_chart(bm_dir, charts_dir)),
        str(build_performance_chart(bm_dir, charts_dir)),
    ]
    return generated


if __name__ == "__main__":
    bm = Path(__file__).resolve().parents[1]
    print(generate_all(bm))
