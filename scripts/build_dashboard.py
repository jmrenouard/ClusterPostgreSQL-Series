#!/usr/bin/env python3
"""Build offline-capable JS data bundles for the HTML Benchmark Explorer."""

from __future__ import annotations

import csv
import json
import math
import pathlib
from datetime import datetime, timezone

try:
    from scripts.pacelc_catalog import emit_pacelc_bundle
except ImportError:
    from pacelc_catalog import emit_pacelc_bundle

ROOT = pathlib.Path(__file__).resolve().parents[1]
RES = ROOT / "results"
DASH = ROOT / "dashboard"

BENCH_CSVS = (
    "benchmark_summary.csv",
    "benchmark_extended_workloads.csv",
    "benchmark_wan_sweep.csv",
    "benchmark_concurrency_sweep.csv",
)
MATRIX_CSV = RES / "functional_limits_matrix.csv"
EXT_MATRIX_CSV = RES / "extended_functional_matrix.csv"
PG18_BENCH_CSV = RES / "benchmark_pg18.csv"
PG18_MATRIX_CSV = RES / "functional_limits_pg18.csv"
PG19_BENCH_CSV = RES / "benchmark_pg19.csv"
PG19_MATRIX_CSV = RES / "functional_limits_pg19.csv"
YT_BENCH_CSV = RES / "benchmark_yt_cluster.csv"
YT_MATRIX_CSV = RES / "functional_limits_yt_cluster.csv"
OPT_BENCH_CSV = RES / "benchmark_optimized.csv"
POPULARITY_CSV = RES / "project_popularity.csv"

MAX_SHARD_BYTES = 10500
POP_NUM_COLS = {
    "account_public_repos",
    "stars",
    "forks",
    "watchers",
    "open_issues",
    "total_commits",
    "commits_12m",
    "contributors",
}

BENCH_FIELDS = [
    "topology",
    "suite",
    "clients",
    "duration_s",
    "tps",
    "qps",
    "lat_avg_ms",
    "lat_p95_ms",
    "tx_committed",
    "retries_40001",
    "convergence_status",
    "balance_drift",
]


def parse_num(val: str) -> float | int | str:
    """Convert numeric strings cleanly while preserving N/A, labels, and non-finite strings."""
    s = (val or "").strip()
    if not s or s.upper() == "N/A":
        return ""
    try:
        f = float(s)
        if not math.isfinite(f):
            return s
        if f.is_integer() and "." not in s:
            return int(f)
        return round(f, 3)
    except ValueError:
        return s


def read_csv_rows(path: pathlib.Path) -> list[dict[str, str]]:
    """Read CSV file into list of dicts if present."""
    if not path.is_file():
        return []
    with path.open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def pack_bench_row(r: dict[str, str]) -> list[object]:
    """Pack one benchmark CSV dict into compact BENCH_FIELDS list."""
    return [
        r.get("topology", "").strip(),
        r.get("suite", "").strip(),
        parse_num(r.get("clients", "")),
        parse_num(r.get("duration_s", "")),
        parse_num(r.get("tps", "")),
        parse_num(r.get("qps", "")),
        parse_num(r.get("lat_avg_ms", "")),
        parse_num(r.get("lat_p95_ms", "")),
        parse_num(r.get("tx_committed", "")),
        parse_num(r.get("retries_40001", "")),
        r.get("convergence_status", "").strip(),
        parse_num(r.get("balance_drift", "0")),
    ]


def load_bench_rows(paths: tuple[pathlib.Path, ...]) -> list[list[object]]:
    """Merge benchmark CSV paths deduplicated by (topology, suite)."""
    seen: set[tuple[str, str]] = set()
    out: list[list[object]] = []
    for path in paths:
        for r in read_csv_rows(path):
            topo = r.get("topology", "").strip()
            suite = r.get("suite", "").strip()
            key = (topo, suite)
            if not topo or not suite or key in seen:
                continue
            seen.add(key)
            out.append(pack_bench_row(r))
    return out


def dump_js_chunk(var_name: str, payload: object, header: str) -> str:
    """Serialize compact deterministic ASCII JS assignment."""
    body = json.dumps(payload, ensure_ascii=True, separators=(",", ":"))
    return f"/* {header} */\nwindow.{var_name}={body};\n"


def shard_rows(rows: list[list[object]], max_bytes: int = MAX_SHARD_BYTES, n_shards: int = 3) -> list[list[list[object]]]:
    """Split row arrays evenly by byte size across balanced shards."""
    shards: list[list[list[object]]] = [[] for _ in range(n_shards)]
    if not rows:
        return shards
    sizes = [len(json.dumps(r, ensure_ascii=True, separators=(",", ":"))) + 1 for r in rows]
    overheads = [400] + [90] * (n_shards - 1)
    pos = 0
    n = len(rows)
    for idx in range(n_shards):
        if pos >= n:
            break
        if idx == n_shards - 1:
            shards[idx] = rows[pos:]
            break
        rem_shards = n_shards - idx
        rem_bytes = sum(sizes[pos:]) + sum(overheads[idx:])
        budget = rem_bytes / rem_shards
        cur = overheads[idx]
        max_pos = min(n, max(pos + 1, n - (rem_shards - 1)))
        while pos < max_pos:
            r_len = sizes[pos]
            if shards[idx] and cur + r_len > budget and (cur + r_len - budget) >= (budget - cur):
                break
            shards[idx].append(rows[pos])
            cur += r_len
            pos += 1
    return shards


def emit_bench_bundles(
    rows: list[list[object]],
    pg18_rows: list[list[object]],
    pg19_rows: list[list[object]],
    yt_rows: list[list[object]],
    yt_matrix: list[dict[str, str]],
    pop_count: int,
) -> list[pathlib.Path]:
    """Emit V2 shards, PG 18.6, PG 19.0, and YT Cluster bundles (< 13.5 KB each)."""
    topos = sorted({str(r[0]) for r in rows if r[0] != "pgedge-delta-apply"})
    pg18_topos = sorted({str(r[0]) for r in pg18_rows})
    pg19_topos = sorted({str(r[0]) for r in pg19_rows})
    yt_topos = sorted({str(r[0]) for r in yt_rows})
    suites = sorted({str(r[1]) for r in rows + pg18_rows + pg19_rows + yt_rows})
    meta = {
        "cols": BENCH_FIELDS,
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
        "row_count": len(rows),
        "topology_count": len(topos),
        "pg18_row_count": len(pg18_rows),
        "pg18_topology_count": len(pg18_topos),
        "pg19_row_count": len(pg19_rows),
        "pg19_topology_count": len(pg19_topos),
        "yt_row_count": len(yt_rows),
        "yt_topology_count": len(yt_topos),
        "total_row_count": len(rows) + len(pg18_rows) + len(pg19_rows) + len(yt_rows),
        "total_topology_count": len(topos) + len(pg18_topos) + len(pg19_topos) + len(yt_topos),
        "popularity_count": pop_count,
        "suite_count": len(suites),
    }
    shards = shard_rows(rows, MAX_SHARD_BYTES)
    p1 = DASH / "data_bench.js"
    p2 = DASH / "data_bench_2.js"
    p3 = DASH / "data_bench_3.js"
    p18 = DASH / "data_bench_pg18.js"
    p18_2 = DASH / "data_bench_pg18_2.js"
    p19 = DASH / "data_bench_pg19.js"
    pyt = DASH / "data_bench_yt.js"

    p1_txt = (
        dump_js_chunk("LP_BENCH_META", meta, "Auto-generated by scripts/build_dashboard.py")
        + "\n\n\n\n"
        + f"window.LP_BENCH_ROWS_1={json.dumps(shards[0], ensure_ascii=True, separators=(',', ':'))};\n"
    )
    p2_txt = dump_js_chunk("LP_BENCH_ROWS_2", shards[1], "Benchmark shard 2 (build_dashboard.py)")
    p3_txt = dump_js_chunk("LP_BENCH_ROWS_3", shards[2], "Benchmark shard 3 (build_dashboard.py)")
    mid18 = (len(pg18_rows) + 1) // 2
    p18_p1 = json.dumps(pg18_rows[:mid18], ensure_ascii=True, separators=(",", ":"))
    p18_txt = "/* PG 18.6 bench part 1/2 (87 rows) */\n" + f"window.LP_BENCH_ROWS_PG18={p18_p1}.concat(window.LP_BENCH_ROWS_PG18_P2||[]);\n"
    p18_2_txt = dump_js_chunk("LP_BENCH_ROWS_PG18_P2", pg18_rows[mid18:], "PG 18.6 bench part 2/2")
    p19_txt = dump_js_chunk("LP_BENCH_ROWS_PG19", pg19_rows, "PostgreSQL 19.0 benchmark rows (87 rows)")
    yt_mat_json = json.dumps(pack_matrix(yt_matrix), ensure_ascii=True, separators=(",", ":"))
    pyt_txt = dump_js_chunk("LP_BENCH_ROWS_YT", yt_rows, "YT Cluster 1.21.23 benchmark & limits bundle") + "\n\n\n\n" + f"window.LP_MATRIX_YT={yt_mat_json};\n"

    for p, txt in ((p1, p1_txt), (p2, p2_txt), (p3, p3_txt), (p18, p18_txt), (p18_2, p18_2_txt), (p19, p19_txt), (pyt, pyt_txt)):
        p.write_text(txt, encoding="utf-8", newline="\n")
    return [p1, p2, p3, p18, p18_2, p19, pyt]


def emit_opt_bundles(opt_rows: list[list[object]], n_shards: int = 6) -> list[pathlib.Path]:
    """Emit Production-Tuned PG_SCALE=20 rows: 318 non-PG19 in shards 1-4, 87 PG19 in shards 5-6."""
    topos = sorted({str(r[0]) for r in opt_rows})
    suites = sorted({str(r[1]) for r in opt_rows})
    meta = {
        "cols": BENCH_FIELDS,
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
        "pg_scale": 20,
        "row_count": len(opt_rows),
        "topology_count": len(topos),
        "suite_count": len(suites),
    }
    non19 = [r for r in opt_rows if not str(r[0]).startswith("pg19-")]
    pg19 = [r for r in opt_rows if str(r[0]).startswith("pg19-")]
    if len(non19) >= 220 and pg19 and n_shards == 6:
        # Keep non-PG19 in shards 1-4 (64/77/89/88) and PG19 in shards 5-6.
        n1 = min(64, max(1, (len(non19) + 4) // 5))
        n2 = min(77, max(1, (len(non19) - n1) // 3))
        n3 = (len(non19) - n1 - n2 + 1) // 2
        mid19 = (len(pg19) + 1) // 2
        chunks = [non19[:n1], non19[n1 : n1 + n2], non19[n1 + n2 : n1 + n2 + n3], non19[n1 + n2 + n3 :], pg19[:mid19], pg19[mid19:]]
    else:
        step = max(1, (len(opt_rows) + n_shards - 1) // n_shards)
        chunks = [opt_rows[i * step : (i + 1) * step] for i in range(n_shards)]
    out: list[pathlib.Path] = []
    for idx, chunk in enumerate(chunks, 1):
        p = DASH / f"data_bench_opt_{idx}.js"
        arr = json.dumps(chunk, ensure_ascii=True, separators=(",", ":"))
        if idx == 1:
            txt = dump_js_chunk("LP_BENCH_OPT_META", meta, f"Opt shard {idx}/{n_shards}") + f"window.LP_BENCH_OPT_ROWS={arr};\n"
        else:
            txt = f"/* Opt shard {idx}/{n_shards} */\nwindow.LP_BENCH_OPT_ROWS=(window.LP_BENCH_OPT_ROWS||[]).concat({arr});\n"
        p.write_text(txt, encoding="utf-8", newline="\n")
        out.append(p)
    return out


def pack_matrix(rows: list[dict[str, str]], num_cols: set[str] | None = None) -> dict[str, object]:
    """Pack CSV dict rows into compact {cols, rows} tabular form."""
    if not rows:
        return {"cols": [], "rows": []}
    cols = [k for k in rows[0].keys() if k and k != "report_source"]
    nums = num_cols or set()
    packed = [[parse_num(r.get(c) or "") if c in nums else (r.get(c) or "").strip() for c in cols] for r in rows]
    return {"cols": cols, "rows": packed}


def emit_matrix_and_pop_bundles(
    core_rows: list[dict[str, str]],
    ext_rows: list[dict[str, str]],
    pg18_rows: list[dict[str, str]],
    pg19_rows: list[dict[str, str]],
    pop_rows: list[dict[str, str]],
) -> list[pathlib.Path]:
    """Emit L1-L8, T11-T18, PG 18.6, PG 19.0 matrix, and popularity bundles."""
    p18_pack = pack_matrix(pg18_rows)
    p18_p1 = json.dumps({"cols": p18_pack["cols"], "rows": p18_pack["rows"][:3]}, ensure_ascii=True, separators=(",", ":"))
    p18_p2 = {"cols": p18_pack["cols"], "rows": p18_pack["rows"][3:]}
    p18_1 = DASH / "data_matrix_pg18.js"
    p18_1.write_text(
        "/* PG 18.6 matrix part 1/2 */\n"
        + f"window.LP_MATRIX_PG18=(function(m){{m.rows=m.rows.concat((window.LP_MATRIX_PG18_P2&&window.LP_MATRIX_PG18_P2.rows)||[]);return m;}})({p18_p1});\n",
        encoding="utf-8",
        newline="\n",
    )
    p18_2 = DASH / "data_matrix_pg18_2.js"
    p18_2.write_text(dump_js_chunk("LP_MATRIX_PG18_P2", p18_p2, "PG 18.6 matrix part 2/2"), encoding="utf-8", newline="\n")
    specs = (
        (DASH / "data_matrix.js", "LP_MATRIX_CORE", pack_matrix(core_rows), "Functional limits matrix (L1-L8)"),
        (DASH / "data_matrix_ext.js", "LP_MATRIX_EXT", pack_matrix(ext_rows), "Extended resilience matrix (T11-T18)"),
        (DASH / "data_matrix_pg19.js", "LP_MATRIX_PG19", pack_matrix(pg19_rows), "PostgreSQL 19.0 capabilities & limits matrix"),
        (DASH / "data_popularity.js", "LP_POPULARITY", pack_matrix(pop_rows, POP_NUM_COLS), "GitHub ecosystem popularity & vitality telemetry"),
    )
    out: list[pathlib.Path] = [p18_1, p18_2]
    for path, var, payload, header in specs:
        path.write_text(dump_js_chunk(var, payload, header), encoding="utf-8", newline="\n")
        out.append(path)
    return out


def main() -> None:
    """Build all offline JS data bundles for dashboard/."""
    DASH.mkdir(parents=True, exist_ok=True)
    bench_rows = load_bench_rows(tuple(RES / n for n in BENCH_CSVS))
    pg18_bench = load_bench_rows((PG18_BENCH_CSV,))
    pg19_bench = load_bench_rows((PG19_BENCH_CSV,))
    yt_bench = load_bench_rows((YT_BENCH_CSV,))
    opt_bench = load_bench_rows((OPT_BENCH_CSV,))
    core_matrix = read_csv_rows(MATRIX_CSV)
    ext_matrix = read_csv_rows(EXT_MATRIX_CSV)
    pg18_matrix = read_csv_rows(PG18_MATRIX_CSV)
    pg19_matrix = read_csv_rows(PG19_MATRIX_CSV)
    yt_matrix = read_csv_rows(YT_MATRIX_CSV)
    pop_rows = read_csv_rows(POPULARITY_CSV)
    emitted = (
        emit_bench_bundles(bench_rows, pg18_bench, pg19_bench, yt_bench, yt_matrix, len(pop_rows))
        + emit_opt_bundles(opt_bench)
        + emit_matrix_and_pop_bundles(core_matrix, ext_matrix, pg18_matrix, pg19_matrix, pop_rows)
        + [emit_pacelc_bundle(DASH)]
    )
    print(
        f"Built bundles ({len(bench_rows)} V2 + {len(pg18_bench)} PG18 + {len(pg19_bench)} PG19 + {len(yt_bench)} YT + {len(opt_bench)} Opt bench, "
        f"{len(core_matrix)} L1-L8, {len(ext_matrix)} T11-T18, "
        f"{len(pg18_matrix)} PG18 + {len(pg19_matrix)} PG19 + {len(yt_matrix)} YT matrix, {len(pop_rows)} popularity):"
    )
    for p in emitted:
        sz = p.stat().st_size
        print(f"  {p.relative_to(ROOT)}: {sz} bytes")
        if sz >= 13500:
            raise SystemExit(f"ERROR: {p.name} exceeds 13,500 bytes ({sz})")


if __name__ == "__main__":
    main()
