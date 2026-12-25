#!/usr/bin/env python3
"""Generate Wave-6 PG 19.0 vs PG 18.6 vs PG 17.11 Log10 chart (chart_14)."""

from __future__ import annotations

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import chart_meta as cm

PG17 = ("benchmark_summary.csv", "benchmark_extended_workloads.csv", "benchmark_wan_sweep.csv")
PAIRS = [
    ("Stand-\nalone", "pg17-standalone", "pg18-standalone", "pg19-standalone"),
    ("Async\nStream", "pg17-async-streaming", "pg18-async-streaming", "pg19-async-streaming"),
    ("Sync\nStream", "pg17-sync-streaming", "pg18-sync-streaming", "pg19-sync-streaming"),
    ("Logical\nUni", "pg17-logical", "pg18-logical", "pg19-logical"),
    ("BiRep\nAA", "pg-birep", "pg18-birep", "pg19-birep"),
]
SUITES = [
    ("A_single_rw", "A: Single RW"),
    ("C_multinode_ro", "C: Multi-Node RO"),
    ("E_sysbench_oltp_rw", "E1: Sysbench RW"),
    ("E3_sysbench_oltp_wo", "E3: Sysbench WO"),
    ("H_append_only_insert", "H: Append Insert"),
    ("F_wan_netem_25ms", "F: WAN 25ms"),
]


def chart_14() -> None:
    """Render chart_14_pg19_vs_pg18_vs_pg17_log.png across 5 native clustering tiers."""
    idx, su_set = cm.load_csv_idx((*PG17, "benchmark_pg18.csv", "benchmark_pg19.csv"))
    e1 = cm.resolve_e1(su_set, "E_sysbench_oltp_rw")
    suites = [(e1 if k == "E_sysbench_oltp_rw" else k, lb) for k, lb in SUITES]

    fig, axes = cm.plt.subplots(2, 6, figsize=(20.2, 10.0), sharey="row", sharex="col")
    xs, w = list(range(len(PAIRS))), 0.27
    vkw = {"ha": "center", "va": "bottom", "rotation": 90}
    bars_cfg = (
        (-w, 1, "PostgreSQL 17.11", "#64748b", "#334155", "normal"),
        (0.0, 2, "PostgreSQL 18.6", "#0284c7", "#0369a1", "normal"),
        (w, 3, "PostgreSQL 19.0", "#059669", "#065f46", "bold"),
    )

    for ci, (su, slab) in enumerate(suites):
        for ri, (fld, ylo, yhi, mul) in enumerate((("tps", 18.0, 420000.0, 1.18), ("lat_p95_ms", 0.14, 2600.0, 1.22))):
            ax = axes[ri, ci]
            for off, p_idx, lb, fc, tc, wt in bars_cfg:
                vals = [cm.fnum(idx[p[p_idx]].get(su, {}).get(fld)) for p in PAIRS]
                ax.bar([x + off for x in xs], [v or cm.NAN for v in vals], w * 0.9, color=fc, label=lb, **cm.BKW)
                for i, v in enumerate(vals):
                    if v > 0:
                        ax.text(i + off, v * mul, cm.fval(v), size=5.5, color=tc, weight=wt, **vkw)
            for i, p in enumerate(PAIRS):
                if all(cm.fnum(idx[p[k]].get(su, {}).get(fld)) <= 0 for k in (1, 2, 3)):
                    ax.text(i, ylo * 1.7, "N/A\n(1n)", ha="center", va="bottom", size=6.6, color="#94a3b8", weight="bold")
            cm.log_axis(ax, "y")
            ax.set(xlim=(-0.62, 4.62), ylim=(ylo, yhi), xticks=xs)
            if ri == 0:
                ax.set_title(slab, size=9.4, pad=8)
                ax.tick_params(axis="x", labelbottom=False)
            else:
                ax.set_xticklabels([p[0] for p in PAIRS], size=7.2, weight="semibold")
            if ci == 0:
                ax.set_ylabel("Throughput TPS (Log10)" if ri == 0 else "p95 Latency ms (Log10)", size=9.1)

    hnd, _ = axes[0, 0].get_legend_handles_labels()
    fig.legend(handles=hnd, loc="upper center", bbox_to_anchor=(0.5, 0.915), ncol=3, fontsize=8.6)
    fig.subplots_adjust(top=0.84, bottom=0.10, hspace=0.14, wspace=0.14)
    cm.save_fig(
        fig,
        "chart_14_pg19_vs_pg18_vs_pg17_log.png",
        "PostgreSQL 19.0 vs 18.6 vs 17.11 Head-to-Head (5 Native Topologies, Log10)",
        "Top: Log10 TPS (higher is better) | Bottom: Log10 p95 Latency ms (lower is better) | Unified TLS verify-ca (PG_SCALE=2)",
        "LightPath | ClusterPostgreSQL-Series | Empirical Docker PoC: PG 19.0 vs PG 18.6 vs PG 17.11",
        sub_y=0.942, foot_y=0.008,
    )
    print("Rendered chart_14_pg19_vs_pg18_vs_pg17_log.png")


if __name__ == "__main__":
    chart_14()
