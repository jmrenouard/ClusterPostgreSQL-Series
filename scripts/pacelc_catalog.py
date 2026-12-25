#!/usr/bin/env python3
"""Generate offline PACELC metadata bundle (dashboard/data_pacelc.js)."""

from __future__ import annotations

import json
import pathlib

COLS = [
    "topology", "solution_id", "pacelc_class", "rpo_zero", "ha", "multi_writer",
    "conflict_profile", "tco_tier", "nodes", "dataset_scope",
    "make_cmd", "mdb_cmd", "caveat_keys", "sheet_slug",
]

# Bilingual [EN, FR] operational caveats (7-bit ASCII escapes).
CAVEATS: dict[str, list[str]] = {
    "sp": ["No HA; add Patroni+etcd.", "Sans HA ; Patroni+etcd."],
    "ar": ["Async PA/EL: RPO>0.", "Async PA/EL : RPO>0."],
    "sw": ["Sync PC/EC: WAN -85..-96%.", "Sync PC/EC : WAN -85..-96%."],
    "r09": ["RCA-009: No SERIAL (23505).", "RCA-009 : sans SERIAL (23505)."],
    "r18": ["RCA-018: No FOR ALL SEQ (42601).", "RCA-018 : sans FOR ALL SEQ (42601)."],
    "r19": ["PG 19: manual REFRESH SEQ, WAIT LSN.", "PG 19 : REFRESH SEQ manuel, WAIT LSN."],
    "r08": ["RCA-008: SQL_ASCII (54000).", "RCA-008 : SQL_ASCII (54000)."],
    "lw": ["LWW loses hot writes.", "LWW perd les conflits."],
    "cd": ["delta_apply: 0 drift (V5).", "delta_apply : 0 d\u00e9rive (V5)."],
    "bk": ["Perl triggers: PK req, -367K.", "Triggers Perl : PK req, -367K."],
    "ci": ["2PC: shard key in PK (0A000).", "2PC : cl\u00e9 shard en PK (0A000)."],
    "r41": ["Retry loop 40001 (+55409 YT).", "Retry 40001 (+55409 YT)."],
    "cr": ["V5 RC+HAProxy: 0 40001.", "V5 RC+HAProxy : 0 40001."],
    "r22": ["RCA-022: No SAVEPOINT (0A000), 57P03.", "RCA-022 : sans SAVEPOINT, 57P03."],
    "a08": ["APP-008: Closed ytserv, BF=1.", "APP-008 : ytserv ferm\u00e9, BF=1."],
}

# topo|sid|pacelc|profile|tco|nodes|stack|slug|caveats
_ROWS = """
pg17-standalone|#15a|CA|single|low|1|pg17-baseline|pg17_standalone|sp
pg17-async-streaming|#15b|PA/EL|single|low|2|pg-streaming|pg17_physical_streaming_patroni|ar
pg17-sync-streaming|#15b|PC/EC|single|low|2|pg17-baseline|pg17_physical_streaming_patroni|sw
pg17-logical|#16|PA/EL|single|low|2|pg-logical|pg17_logical_unidirectional|ar,r09
pg-birep|#1|PA/EL|disjoint|medium|2|pg-birep|pg17_bidirectional_logical|ar,lw,r09
pgedge|#2|PA/EL|lww_crdt|medium|3|pgedge|pgedge_spock|ar,lw,cd,r08,r09
bucardo|#9|PA/EL|lww_trig|medium|3|bucardo|bucardo|ar,bk,r09
citus|#7|PC/EC|sharded_2pc|high|3|citus|citus|ci,sw
yugabyte|#5|PC/EC|raft|high|3|yugabyte|yugabytedb|sw,r41
cockroach|#6|PC/EC|raft_ser|high|3|cockroach|cockroachdb|sw,r41
pg18-standalone|#17|CA|single|low|1|pg18-streaming|pg18_native_clustering|sp,r18
pg18-async-streaming|#17|PA/EL|single|low|2|pg18-streaming|pg18_native_clustering|ar
pg18-sync-streaming|#17|PC/EC|single|low|2|pg18-streaming|pg18_native_clustering|sw
pg18-logical|#17|PA/EL|single|low|2|pg18-logical|pg18_native_clustering|ar,r18
pg18-birep|#17|PA/EL|uuidv7|medium|2|pg18-birep|pg18_native_clustering|ar,lw,r18
pg19-standalone|#19|CA|single|low|1|pg19-streaming|pg19_native_clustering|sp,r19
pg19-async-streaming|#19|PA/EL|single|low|2|pg19-streaming|pg19_native_clustering|ar,r19
pg19-sync-streaming|#19|PC/EC|single|low|2|pg19-streaming|pg19_native_clustering|sw,r19
pg19-logical|#19|PA/EL|single|low|2|pg19-logical|pg19_native_clustering|ar,r19
pg19-birep|#19|PA/EL|uuidv7|medium|2|pg19-birep|pg19_native_clustering|ar,lw,r19
yt-cluster|#18|PC/EC|xa_sync|high|3|yt-cluster|yt_cluster_lite|sw,r41,r22,a08
yt-cluster-async|#18|PA/EL|xa_async|high|3|yt-cluster|yt_cluster_lite|ar,r41,r22,a08
pgedge-delta-apply|#2|PA/EL|crdt|medium|3|pgedge|pgedge_spock|ar,cd,r08
cockroach-rc|#6|PC/EC|raft_rc|high|3|cockroach|cockroachdb|sw,cr
""".strip().splitlines()
_SCOPES = {"pgedge-delta-apply": "baseline", "cockroach-rc": "optimized"}


def _commands(topo: str, stack: str) -> tuple[str, str]:
    """Return verified Makefile and multi-db-docker-env ./mdb commands."""
    if stack == "pg17-baseline":
        mk, mdb = "make up-pg17-baseline setup-pg17-baseline", "./mdb up pg17-baseline"
    else:
        mk, mdb = f"make up-{stack} setup-{stack} test-{stack}", f"./mdb up {stack} && ./mdb setup {stack}"
    if topo.endswith("-streaming"):
        mdb += " (HA: ./mdb up patroni)"
    return mk, mdb


def build_pacelc_catalog() -> dict[str, object]:
    """Build deterministic PACELC catalog for all 22 topologies + V5/CRDT variants."""
    rows = []
    for line in _ROWS:
        t, sid, pcls, prof, tco, n_s, stack, slug, ck = line.split("|")
        nodes, keys = int(n_s), ck.split(",")
        if unknown := set(keys) - CAVEATS.keys():
            raise ValueError(f"Unknown caveat keys for {t}: {sorted(unknown)}")
        mk, mdb = _commands(t, stack)
        rows.append([
            t, sid, pcls, pcls != "PA/EL", nodes > 1 and not t.endswith("-logical"),
            prof != "single", prof, tco, nodes, _SCOPES.get(t, "both"), mk, mdb, keys, slug,
        ])
    return {
        "version": 1,
        "base_count": 22,
        "sheet_prefix": {"en": "docs/en/solutions/", "fr": "docs/fr/solutions/"},
        "cols": COLS,
        "rows": rows,
        "caveats": CAVEATS,
    }


def emit_pacelc_bundle(dash_dir: pathlib.Path) -> pathlib.Path:
    """Write offline ASCII JS PACELC catalog bundle to dash_dir/data_pacelc.js."""
    body = json.dumps(build_pacelc_catalog(), ensure_ascii=True, separators=(",", ":")).replace("],", "],\n").replace('"caveats":', '\n"caveats":')
    out = dash_dir / "data_pacelc.js"
    out.write_text(f"/* Auto-generated by scripts/pacelc_catalog.py */\nwindow.LP_PACELC_CATALOG={body};\n", encoding="utf-8", newline="\n")
    return out
