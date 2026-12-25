/* Shared topology metadata, suite names, and presets for Benchmark Explorer (zero CDN). */
(function () {
  "use strict";

  const TOPOS = [
    ["pg17-standalone", "PG17 Standalone", "#475569"],
    ["pg17-async-streaming", "PG17 Async Stream", "#0284c7"],
    ["pg17-sync-streaming", "PG17 Sync Stream", "#1d4ed8"],
    ["pg17-logical", "PG17 Logical Uni", "#0891b2"],
    ["pg-birep", "PG17 BiRep", "#0d9488"],
    ["pg18-standalone", "PG18 Standalone", "#0f172a"],
    ["pg18-async-streaming", "PG18 Async Stream", "#06b6d4"],
    ["pg18-sync-streaming", "PG18 Sync Stream", "#2563eb"],
    ["pg18-logical", "PG18 Logical Uni", "#14b8a6"],
    ["pg18-birep", "PG18 BiRep (uuidv7)", "#059669"],
    ["pg19-standalone", "PG19 Standalone", "#0369a1"],
    ["pg19-async-streaming", "PG19 Async Stream", "#0ea5e9"],
    ["pg19-sync-streaming", "PG19 Sync Stream", "#1e40af"],
    ["pg19-logical", "PG19 Logical Uni", "#10b981"],
    ["pg19-birep", "PG19 BiRep (uuidv7)", "#047857"],
    ["pgedge", "pgEdge Spock (LWW)", "#f59e0b"],
    ["pgedge-delta-apply", "pgEdge delta_apply", "#16a34a"],
    ["bucardo", "Bucardo 5.6", "#ea580c"],
    ["citus", "Citus 15.0", "#7c3aed"],
    ["yugabyte", "YugabyteDB Raft", "#db2777"],
    ["cockroach", "CockroachDB Raft", "#dc2626"],
    ["cockroach-rc", "CockroachDB (RC)", "#991b1b"],
    ["yt-cluster", "YT Cluster (cc=half)", "#4f46e5"],
    ["yt-cluster-async", "YT Cluster (async)", "#8b5cf6"],
  ];

  const SNAME = {
    CORE_ALL: "All Core Suites (A / B1 / C / E1)",
    SWEEP_CONC: "Concurrency Sweep Curve (c=1..32)",
    SWEEP_WAN: "WAN RTT Sensitivity Curve (tc netem 0-50ms)",
    A_single_rw: "A: Single-Node RW (c=8)",
    B1_disjoint_rw: "B1: Multi-Node Disjoint RW",
    B2_overlap_rw: "B2: Multi-Node Overlap RW",
    C_multinode_ro: "C: Multi-Node Read-Only (c=16)",
    D_hot_conflict: "D: 50-Key Hot-Row Conflict & Drift",
    E_sysbench_oltp_rw: "E1: Sysbench OLTP RW",
    E1_sysbench_oltp_rw: "E1: Sysbench OLTP RW",
    E2_sysbench_oltp_ro: "E2: Sysbench OLTP RO",
    E3_sysbench_oltp_wo: "E3: Sysbench OLTP WO",
    E4_sysbench_point_select: "E4: Sysbench Point Select",
    F_wan_netem_10ms: "F: WAN Netem 10ms RTT",
    F_wan_netem_25ms: "F: WAN Netem 25ms RTT",
    F_wan_netem_50ms: "F: WAN Netem 50ms RTT",
    G_conc_c1: "G: Concurrency c=1",
    G_conc_c4: "G: Concurrency c=4",
    G_conc_c8: "G: Concurrency c=8",
    G_conc_c16: "G: Concurrency c=16",
    G_conc_c32: "G: Concurrency c=32",
    H_append_only_insert: "H: Append-Only Bulk Insert",
  };

  const TO = TOPOS.map(([k]) => k);
  const PRESETS = {
    all: "ALL",
    clear: [],
    pg19_vs_pg18: TO.slice(0, 15),
    pg18_vs_pg17: TO.slice(0, 10),
    stream_logical: TO.slice(0, 5),
    active_active: [
      "pg-birep", "pg18-birep", "pg19-birep", "pgedge", "pgedge-delta-apply",
      "bucardo", "yugabyte", "cockroach", "cockroach-rc", "yt-cluster", "yt-cluster-async",
    ],
    raft_async: ["pg-birep", "pgedge", "bucardo", "yugabyte", "cockroach", "cockroach-rc"],
    yt_vs_mm: ["yt-cluster", "yt-cluster-async", "pg19-birep", "pg18-birep", "pgedge", "yugabyte", "cockroach", "cockroach-rc"],
  };

  window.LPChartsMeta = { TOPOS, SNAME, PRESETS };
})();
