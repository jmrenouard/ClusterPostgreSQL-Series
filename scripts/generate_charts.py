#!/usr/bin/env python3
"""Generate 7 publication-grade Log10 PNG benchmark charts from merged CSVs."""

from __future__ import annotations

import math
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from chart_meta import (
    COL, LBL, ORD, OUT_DIR, RES_DIR, SCOL, SLAB, fms, fnum, ftick, fval,
    load_csv_idx, log_axis, plt, resolve_e1, save_fig,
)
from matplotlib.ticker import FuncFormatter

load_data = load_csv_idx


def get_topos(idx: dict, delta: bool = False) -> list[str]:
    """Return ordered topology list present in idx."""
    seen = set(idx)
    out = [t for t in ORD if t in seen and (delta or t != "pgedge-delta-apply")]
    return out + [t for t in sorted(seen) if t not in out and (delta or t != "pgedge-delta-apply")]


def log_y(ax: plt.Axes, yl: str, ti: str, pad: int = 10) -> None:
    """Configure Log10 Y-axis with label and title."""
    log_axis(ax, "y")
    ax.set_ylabel(yl, fontsize=9, color="#0f172a")
    ax.set_title(ti, fontsize=9.8, color="#0f172a", pad=pad)


def draw_bars(ax: plt.Axes, topos: list[str], su: list[str], idx: dict, fld: str, yl: str, ti: str) -> None:
    """Draw grouped Log10 bar chart across topologies and suites."""
    ns, av, xs = max(len(su), 1), [], list(range(len(topos)))
    w = min(0.84 / ns, 0.24)
    rot = 88 if (ns >= 4 and len(topos) >= 10) else (72 if ns >= 3 else (45 if ns == 2 else 0))
    fsz = 4.3 if len(topos) >= 20 and ns >= 4 else (4.7 if len(topos) >= 14 and ns >= 4 else (5.2 if len(topos) >= 14 else (5.6 if len(topos) >= 10 and ns >= 4 else 6.3)))
    for si, s in enumerate(su):
        off, vals = (si - (ns - 1) / 2.0) * w, [fnum(idx[t].get(s, {}).get(fld)) for t in topos]
        bars = ax.bar([x + off for x in xs], [v or float("nan") for v in vals], w * 0.9, label=SLAB.get(s, s), color=SCOL[si % len(SCOL)], ec="#fff", lw=0.45)
        for b, v in zip(bars, vals):
            if v > 0:
                av.append(v)
                ax.text(b.get_x() + b.get_width() / 2.0, v * 1.14, fval(v), ha="center", va="bottom", fontsize=fsz, rotation=rot, color="#1e293b", weight="semibold")
    log_y(ax, yl, ti, 26)
    if av:
        ax.set_ylim(max(10 ** math.floor(math.log10(min(av)) - 0.15), 0.05), max(av) * (5.8 if rot else 2.6))
    ax.set_xticks(xs)
    ax.set_xticklabels([LBL.get(t, t) for t in topos], rotation=30, ha="right", fontsize=7.2)
    ax.legend(fontsize=7.4, ncol=min(ns, 5), loc="lower center", bbox_to_anchor=(0.5, 1.01))


def spread(items: list, gap: float = 0.085) -> list:
    """Shift closely clustered log10 endpoint labels upward to avoid collisions."""
    s = sorted([(math.log10(max(y, 1e-6)), t, c) for y, t, c in items], key=lambda p: p[0])
    for i in range(1, len(s)):
        if s[i][0] - s[i - 1][0] < gap:
            s[i] = (s[i - 1][0] + gap, s[i][1], s[i][2])
    return [(10 ** ly, t, c) for ly, t, c in s]


def draw_sweep(idx: dict, xl: list[str], seq: list[str], xlab: str, fn: str, ti: str, sub: str, ann: bool = False) -> None:
    """Render side-by-side Log10 TPS and Avg Latency sweep line charts."""
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(17.6, 7.2))
    et, el = [], []
    for t in get_topos(idx):
        pt = [(i, v) for i, s in enumerate(seq) if (v := fnum(idx[t].get(s, {}).get("tps"))) > 0]
        pl = [(i, v) for i, s in enumerate(seq) if (v := fnum(idx[t].get(s, {}).get("lat_avg_ms"))) > 0]
        c = COL.get(t, "#334155")
        ls = ":" if t.startswith("pg19-") else ("--" if t.startswith("pg18-") else ("-." if t.startswith("yt-") else "-"))
        for ax, p, mk, arr, fnf in ((a1, pt, "o" + ls, et, fval), (a2, pl, "s" + ls, el, fms)):
            if len(p) >= 2:
                ax.plot([x for x, _ in p], [y for _, y in p], mk, lw=1.6, ms=4.2, color=c, label=LBL.get(t, t))
                arr.append((p[-1][1], fnf(p[-1][1]), c))
    xr = len(xl) - 1
    for ax, yl, pti, pts in ((a1, "TPS (Log10)", "Throughput (Log10 TPS)", et), (a2, "Avg ms (Log10)", "Avg Latency (Log10 ms)", el)):
        log_y(ax, yl, pti)
        if ann and pts:
            sp = spread(pts, 0.058 if len(pts) >= 18 else (0.068 if len(pts) >= 13 else (0.08 if len(pts) >= 9 else 0.095)))
            ax.set_ylim(ax.get_ylim()[0], max(ax.get_ylim()[1], max(y for y, _, _ in sp) * 1.35))
            for y, txt, c in sp:
                ax.annotate(txt, (xr, y), (5, 0), textcoords="offset points", fontsize=6.2, color=c, weight="bold", va="center")
        ax.set_xticks(range(len(xl)))
        ax.set_xticklabels(xl, fontsize=8.4)
        if ann:
            ax.set_xlim(-0.15, xr + 0.65)
        ax.set_xlabel(xlab, fontsize=8.8, color="#334155")
    fig.legend(*a1.get_legend_handles_labels(), loc="lower center", ncol=6, fontsize=7.2, bbox_to_anchor=(0.5, 0.02))
    fig.subplots_adjust(top=0.84, bottom=0.25, wspace=0.22)
    save_fig(fig, fn, ti, sub)


def chart_07(idx: dict) -> None:
    """Render chart_07_integrity_vs_throughput.png for Suite D hot-row contention."""
    topos = [t for t in get_topos(idx, True) if "D_hot_conflict" in idx[t]]
    if not topos:
        return
    dr = [idx[t]["D_hot_conflict"] for t in topos]
    tps, rd = [fnum(r.get("tps")) for r in dr], [fnum(r.get("balance_drift")) for r in dr]
    ad = [abs(d) for d in rd]
    oks = [d == 0 and not any(k in r.get("convergence_status", "") for k in ("DIVERGED", "LOST_UPDATE")) for d, r in zip(ad, dr)]
    ys = list(range(len(topos)))
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(16.2, 9.6), sharey=True)
    for ax, xl, ti in ((a1, "Suite D TPS (Log10)", "Hot-Row TPS (Green=0 Drift, Red=Loss)"), (a2, "Abs Drift |delta| (Log10)", "Silent Drift (50-Key Contention)")):
        ax.set_xscale("log")
        ax.xaxis.set_major_formatter(FuncFormatter(ftick))
        ax.grid(True, "major", "x", color="#cbd5e1", lw=0.8)
        ax.set_xlabel(xl, fontsize=9)
        ax.set_title(ti, fontsize=9.6, pad=8)
    a1.barh(ys, tps, color=["#16a34a" if ok else "#dc2626" for ok in oks], ec="#fff", height=0.64)
    a1.set_xlim(10, max(max(tps, default=0.0) * 11.0, 100.0))
    a1.set_yticks(ys)
    a1.set_yticklabels([LBL.get(t, t) for t in topos], fontsize=8.2, weight="semibold")
    a1.invert_yaxis()
    for y, v, ok in zip(ys, tps, oks):
        a1.text(max(v, 10.0) * 1.12, y, f"{fval(v)} TPS ({'0 drift' if ok else 'LOST'})", va="center", fontsize=7.3, color="#166534" if ok else "#991b1b", weight="bold")
    a2.barh(ys, [d or 0 for d in ad], color=["#dc2626" if d > 0 else "#16a34a" for d in ad], ec="#fff", height=0.64)
    a2.set_xlim(1, max(max(ad, default=0.0), 1e3) * 18.0)
    for y, r, d in zip(ys, rd, ad):
        a2.text(1.5 if d == 0 else d * 1.25, y, "0 (EXACT)" if d == 0 else f"{'-' if r < 0 else '+'}{int(d):,} drift", va="center", fontsize=7.4, color="#166534" if d == 0 else "#991b1b", weight="bold")
    fig.subplots_adjust(top=0.85, bottom=0.11, wspace=0.07)
    save_fig(fig, "chart_07_integrity_vs_throughput.png", "Suite D Integrity vs Throughput (LWW vs delta_apply, YT & Raft)", "Async LWW masks silent loss; delta_apply, YT Cluster, streaming, logical & Raft keep 0 drift")


def main() -> None:
    """Build core charts 01-07 from merged benchmark CSVs."""
    idx, su = load_csv_idx()
    topos = get_topos(idx)
    e1 = resolve_e1(su)
    pk = lambda q: [s for s in q if s and s in su]
    sc = pk(("A_single_rw", "B1_disjoint_rw", "C_multinode_ro", e1, "H_append_only_insert"))
    sl = pk(("A_single_rw", "B1_disjoint_rw", "C_multinode_ro", e1, "F_wan_netem_25ms"))
    sb = pk((e1, "E2_sysbench_oltp_ro", "E3_sysbench_oltp_wo", "E4_sysbench_point_select"))
    n_t = len(topos)
    specs = [
        ("chart_01_tps_log_all_suites.png", (1, 1), (21.0, 7.0), {"top": 0.83, "bottom": 0.23}, f"PostgreSQL {n_t}-Topology Throughput (Log10)", "Core pgbench, Sysbench & Append-Only TPS (PG 17/18/19 + YT Cluster)", [(sc, "tps", "TPS (Log10)", f"Core Workloads (All {n_t} Topologies)")]),
        ("chart_02_latency_log_all_suites.png", (2, 1), (20.8, 10.8), {"top": 0.84, "bottom": 0.12, "hspace": 0.58}, f"Average and p95 Latency Across {n_t} Topologies (Log10)", "Log10 separates sub-ms reads from sync/2PC/Raft WAN consensus", [(sl, "lat_avg_ms", "Avg ms (Log10)", "Average Latency (ms)"), (sl, "lat_p95_ms", "p95 ms (Log10)", "p95 Latency (ms)")]),
        ("chart_05_sysbench_profile_log.png", (1, 2), (21.6, 6.8), {"top": 0.82, "bottom": 0.25, "wspace": 0.16}, "Sysbench OLTP Profile E1-E4 (Log10)", f"OLTP RW/RO/WO & Point-Select ({n_t} topologies)", [(sb, "tps", "Sysbench TPS (Log10)", "Sysbench TPS (E1-E4)"), (sb, "lat_p95_ms", "p95 ms (Log10)", "Sysbench p95 (E1-E4)")]),
        ("chart_06_streaming_vs_logical_vs_mm.png", (1, 2), (21.6, 6.8), {"top": 0.82, "bottom": 0.25, "wspace": 0.16}, "Streaming vs Logical vs Multi-Master & YT Cluster (Log10)", f"{n_t}-topology comparison across PG 17, PG 18.6, PG 19.0, YT 1.21.23 & Raft", [(pk(("A_single_rw", "C_multinode_ro", "F_wan_netem_25ms")), "tps", "TPS (Log10)", "TPS by Tier (LAN / RO / WAN 25ms)"), (pk(("A_single_rw", "F_wan_netem_25ms")), "lat_p95_ms", "p95 ms (Log10)", "p95 Latency (LAN vs WAN 25ms)")]),
    ]
    for fn, (nr, nc), fsz, adj, ti, sub, panels in specs:
        fig, axes = plt.subplots(nr, nc, figsize=fsz)
        for ax, (p, fld, yl, pti) in zip([axes] if nr * nc == 1 else list(axes.flat), panels):
            draw_bars(ax, topos, p, idx, fld, yl, pti)
        fig.subplots_adjust(**adj)
        save_fig(fig, fn, ti, sub)
    cm = {int(m.group(1)): s for s in su if (m := re.match(r"^G_conc_c?(\d+)$", s))}
    cs = sorted(cm)
    xl, seq = ([f"c={c}" for c in cs], [cm[c] for c in cs]) if cm else (["c=8", "c=16"], ["A_single_rw", "C_multinode_ro"])
    draw_sweep(idx, xl, seq, "Clients", "chart_03_concurrency_sweep_log.png", "Concurrency Scalability (c=1..32, Log10)", f"pgbench concurrency scaling ({n_t} topologies)", bool(cm))
    rm = {0: "A_single_rw", **{int(m.group(1)): s for s in su if (m := re.match(r"^F_wan_netem_(\d+)ms$", s))}}
    rtts = sorted(rm)
    draw_sweep(idx, [f"{r} ms" for r in rtts], [rm[r] for r in rtts], "Delay (tc netem)", "chart_04_wan_netem_sweep_log.png", "WAN Latency Sensitivity (0-50ms, Log10)", f"Sync/2PC/Raft collapse; async stays flat ({n_t} topologies)", True)
    chart_07(idx)
    print(f"Rendered 7 charts ({n_t} topologies x {len(su)} suites).")


if __name__ == "__main__":
    main()
