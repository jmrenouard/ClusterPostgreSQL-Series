"""Metadata constants for 23-topology PG_SCALE=20 V5 charts (chart_12, chart_13)."""

from __future__ import annotations

from chart_meta import TOPOS

OPT_ORD = [
    "pg17-standalone", "pg17-async-streaming", "pg17-sync-streaming", "pg17-logical", "pg-birep",
    "pg18-standalone", "pg18-async-streaming", "pg18-sync-streaming", "pg18-logical", "pg18-birep",
    "pg19-standalone", "pg19-async-streaming", "pg19-sync-streaming", "pg19-logical", "pg19-birep",
    "pgedge", "bucardo", "citus", "yugabyte", "cockroach", "cockroach-rc", "yt-cluster", "yt-cluster-async",
]

SHORT_LBL = {
    "pg17-standalone": "PG17 Stand.", "pg17-async-streaming": "PG17 Async",
    "pg17-sync-streaming": "PG17 Sync", "pg17-logical": "PG17 Logic.", "pg-birep": "PG17 BiRep",
    "pg18-standalone": "PG18 Stand.", "pg18-async-streaming": "PG18 Async",
    "pg18-sync-streaming": "PG18 Sync", "pg18-logical": "PG18 Logic.", "pg18-birep": "PG18 BiRep",
    "pg19-standalone": "PG19 Stand.", "pg19-async-streaming": "PG19 Async",
    "pg19-sync-streaming": "PG19 Sync", "pg19-logical": "PG19 Logic.", "pg19-birep": "PG19 BiRep",
    "pgedge": "pgEdge CRDT", "bucardo": "Bucardo 5.6", "citus": "Citus 15.0",
    "yugabyte": "YugabyteDB", "cockroach": "CRDB (Ser)", "cockroach-rc": "CRDB (RC)",
    "yt-cluster": "YT (half)", "yt-cluster-async": "YT (async)",
}

OPT_LBL = {**{k: v for k, v, _ in TOPOS}, "pgedge": "pgEdge (delta_apply)", "cockroach": "CockroachDB (Ser)"}

C12_SUITES = [
    ("A_single_rw", "A. Single-Node RW (c=8, Log10 TPS)", {
        "pg18-logical": ("ratio", 5.8), "cockroach": ("ratio", 6.2), "pg19-standalone": ("ratio", 5.8),
    }),
    ("B2_overlap_rw", "B2. Multi-Node Overlap RW (c=8, Log10 TPS)", {
        "pg-birep": ("drift", 6.2), "pgedge": ("crdt", 7.2), "pg19-logical": ("ratio", 5.8),
    }),
    ("D_hot_conflict", "D. 50-Key Hot Conflict (Log10 TPS & Integrity)", {
        "pgedge": ("crdt", 11.5), "pg19-birep": ("drift", 7.0), "bucardo": ("drift", 5.8),
    }),
    ("E_sysbench_oltp_rw", "E1. Sysbench OLTP RW (4x10k vs 4x25k, Log10 TPS)", {
        "pg19-standalone": ("val", 5.8), "cockroach-rc": ("rc", 9.5),
    }),
    ("H_append_only_insert", "H. Append-Only Bulk Insert (uuidv7 / CACHE 1000)", {
        "pg19-standalone": ("val", 6.2), "yugabyte": ("val", 6.0),
    }),
    ("F_wan_netem_25ms", "F. WAN Netem 25 ms RTT (Log10 TPS)", {
        "pg19-birep": ("ratio", 6.2), "pg18-sync-streaming": ("ratio", 6.2), "yugabyte": ("ratio", 6.2),
    }),
]

FOOT_12 = "LightPath | ClusterPostgreSQL-Series | Baseline (388 rows, PG_SCALE=2) vs Production-Tuned (405 rows, PG_SCALE=20, fsync=on)"
FOOT_13 = "LightPath | ClusterPostgreSQL-Series | Production-Tuned V5 Panorama (23 topologies, 405 rows, PG_SCALE=20, 4x25k Sysbench)"
