"""Generate clean SVG charts for Milestone 4.3 Robustness Report."""

import csv
from pathlib import Path
from xml.sax.saxutils import escape


def _bar_chart_svg(
    *,
    title: str,
    subtitle: str,
    bars: list[tuple[str, float, str, str]],  # (label, value_0_to_1, color, value_text)
    out_path: Path,
) -> None:
    w, h = 760, max(280, 95 + len(bars) * 44)
    left, right, top = 260, 70, 74
    bar_max_w = w - left - right

    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">',
        '<rect width="100%" height="100%" fill="#FBF9F4" rx="10" />',
        f'<text x="24" y="34" font-family="Segoe UI, Arial, sans-serif" font-size="16" font-weight="700" fill="#343B35">{escape(title)}</text>',
        f'<text x="24" y="54" font-family="Segoe UI, Arial, sans-serif" font-size="11.5" fill="#778078">{escape(subtitle)}</text>',
    ]
    for tick in (0.0, 0.25, 0.5, 0.75, 1.0):
        tx = left + tick * bar_max_w
        lines.append(f'<line x1="{tx:.1f}" y1="{top - 8}" x2="{tx:.1f}" y2="{h - 24}" stroke="#E4DDD0" stroke-width="1" />')
        lines.append(
            f'<text x="{tx:.1f}" y="{h - 8}" text-anchor="middle" font-family="Segoe UI, Arial, sans-serif" font-size="10.5" fill="#778078">{int(tick * 100)}%</text>'
        )

    for i, (label, val, color, val_text) in enumerate(bars):
        y = top + i * 44
        bw = max(2.0, min(1.0, val) * bar_max_w)
        lines.append(
            f'<text x="{left - 12}" y="{y + 18}" text-anchor="end" font-family="Segoe UI, Arial, sans-serif" font-size="12" font-weight="600" fill="#343B35">{escape(label)}</text>'
        )
        lines.append(f'<rect x="{left}" y="{y + 4}" width="{bar_max_w}" height="22" rx="4" fill="#EFE8DA" />')
        lines.append(f'<rect x="{left}" y="{y + 4}" width="{bw:.1f}" height="22" rx="4" fill="{color}" />')
        lines.append(
            f'<text x="{left + bw + 8:.1f}" y="{y + 19}" font-family="Segoe UI, Arial, sans-serif" font-size="11.5" font-weight="600" fill="#343B35">{escape(val_text)}</text>'
        )

    lines.append("</svg>")
    out_path.write_text("\n".join(lines), encoding="utf-8")


def generate_all_charts(m43_dir: Path) -> list[str]:
    charts_dir = m43_dir / "charts"
    charts_dir.mkdir(parents=True, exist_ok=True)
    generated: list[str] = []

    # 1. Factorial PO Reliability x Delivery Delay Recall Chart
    with (m43_dir / "factorial_cell_summary.csv").open("r", encoding="utf-8") as fh:
        cells = list(csv.DictReader(fh))
    po_labels = {
        "high_rel_x_ontime_po": "High Rel (0.96) + On-Time PO",
        "high_rel_x_delayed_po": "High Rel (0.96) + Delayed PO",
        "low_rel_x_ontime_po": "Low Rel (0.65) + On-Time PO",
        "low_rel_x_severe_delay_po": "Low Rel (0.65) + Severe Delay (+7d)",
    }
    bars1 = []
    for key, pretty in po_labels.items():
        row = next((c for c in cells if c["group_key"] == key), None)
        if row:
            rec = float(row["recall"])
            prec = float(row["precision"])
            color = "#C26D53" if rec < 0.7 else ("#76A6A0" if prec >= 0.85 else "#D39D4E")
            bars1.append(
                (pretty, rec, color, f"Recall {rec:.1%} | Prec {prec:.1%} (FP={row['fp']}, FN={row['fn']})")
            )
    p1 = charts_dir / "factorial_rel_delay_recall.svg"
    _bar_chart_svg(
        title="Unconfounded Supplier Reliability x Delay Recall (PO Scenarios)",
        subtitle="Held-out factorial split (FACTORIAL_UNTOUCHED) decoupling score from transit delay",
        bars=bars1,
        out_path=p1,
    )
    generated.append(p1.name)

    # 2. Controlled Ablation F1 Chart on Untouched Factorial
    with (m43_dir / "ablation_results.csv").open("r", encoding="utf-8") as fh:
        ab_rows = [r for r in csv.DictReader(fh) if r["dataset"] == "M43_FACTORIAL_UNTOUCHED_432"]
    ab_names = {
        "FULL_M42": "Full Milestone 4.2 Baseline",
        "NO_SUPPLIER_RELIABILITY": "Ablate Supplier Reliability",
        "NO_RECENT_TREND": "Ablate Recent 7d Surge Trend",
        "NO_LEAD_UNCERTAINTY_SLACK": "Ablate Lead-Time Slack + Z-Buffer",
        "NO_REPORTING_GUARD": "Ablate M4.2 Reporting Gap Guard",
        "NO_INCOMING_ORDERS": "Ablate Incoming PO/Transfer Info",
    }
    bars2 = []
    for r in ab_rows:
        f1 = float(r["f1"])
        rec = float(r["recall"])
        df1 = float(r["delta_f1_vs_full"])
        col = "#4E6E58" if r["ablation_mode"] == "FULL_M42" else ("#C26D53" if df1 < -0.02 else "#76A6A0")
        bars2.append(
            (ab_names.get(r["ablation_mode"], r["ablation_mode"]), f1, col, f"F1 {f1:.3f} ({df1:+.3f}) | Rec {rec:.3f}")
        )
    p2 = charts_dir / "ablation_f1_comparison.svg"
    _bar_chart_svg(
        title="Controlled Single-Signal Ablation Impact (F1 Score)",
        subtitle="Held-out Factorial Split (N=432) comparing signal contribution vs FULL_M42",
        bars=bars2,
        out_path=p2,
    )
    generated.append(p2.name)

    # 3. Stress Suite Recall by Stress Type
    with (m43_dir / "stress_test_results.csv").open("r", encoding="utf-8") as fh:
        st_rows = list(csv.DictReader(fh))
    types = list(dict.fromkeys(r["stress_type"] for r in st_rows))
    bars3 = []
    for st_t in types:
        sub = [r for r in st_rows if r["stress_type"] == st_t]
        tp = sum(1 for r in sub if r["outcome"] == "TP")
        fn = sum(1 for r in sub if r["outcome"] == "FN")
        fp = sum(1 for r in sub if r["outcome"] == "FP")
        tn = sum(1 for r in sub if r["outcome"] == "TN")
        acc = (tp + tn) / len(sub)
        col = "#C26D53" if fn > 0 else ("#D39D4E" if fp > 0 else "#76A6A0")
        bars3.append((st_t.replace("_", " ").title(), acc, col, f"Acc {acc:.0%} (TP={tp},FP={fp},FN={fn},TN={tn})"))
    p3 = charts_dir / "stress_suite_accuracy.svg"
    _bar_chart_svg(
        title="Unseen Multi-Seed Stress Suite Outcomes by Scenario Class",
        subtitle="3 seeds x 13 adversarial failure & boundary scenarios (N=39, synthetic ledgers)",
        bars=bars3,
        out_path=p3,
    )
    generated.append(p3.name)
    return generated
