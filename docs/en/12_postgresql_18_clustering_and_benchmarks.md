# 12 - PostgreSQL 18 Clustering Evolution & Empirical Benchmarks

**Series:** PostgreSQL Multi-Master & Active-Active Architectures  
**Author:** Jean-Marie Renouard (`jmrenouard`) - [LightPath](https://www.lightpath.fr)  
**Copyright:** Copyright (c) 2026 Jean-Marie Renouard  
**License:** MIT License  
**Links:** [Version francaise](../fr/12_clustering_postgresql_18_et_benchmarks.md) | [Ch. 10 - Streaming vs Logical vs Multi-Master](10_streaming_vs_logical_vs_multimaster.md) | [Ch. 11 - Ecosystem Popularity & Vitality](11_ecosystem_popularity_and_vitality.md) | [Ch. 15 - PG 19.0 Clustering](15_postgresql_19_clustering_and_benchmarks.md)

---

## 1. PostgreSQL 16 -> 17 -> 18 Clustering Evolution

We deployed **`PostgreSQL 18.6 (Debian 18.6-1.pgdg13+2)`** across all five native clustering tiers (`pg18-standalone`, `pg18-async-streaming`, `pg18-sync-streaming`, `pg18-logical`, `pg18-birep`), collecting **87 sequential benchmark rows** ([`results/benchmark_pg18.csv`](../../results/benchmark_pg18.csv)) and **5 x 26 functional probes** ([`results/functional_limits_pg18.csv`](../../results/functional_limits_pg18.csv), log [`results/logs/pg18-benchmark.log`](../../results/logs/pg18-benchmark.log)).

```mermaid
flowchart LR
    PG16["PG 16<br/>birep origin=none<br/>sync I/O, checksums off"] --> PG17["PG 17<br/>6 confl_* counters<br/>failover slots, sync I/O"]
    PG17 --> PG18["PG 18.6 Native Stack<br/>PGDATA=/var/lib/postgresql/18/docker<br/>data_checksums=on"]
    PG18 --> AIO["AIO Subsystem<br/>io_method=worker (3 workers)<br/>-18.5% cold scan | io_uring EPERM"]
    PG18 --> UUID["Native uuidv7()<br/>RFC 9562 time-ordered PK<br/>50/50 active-active, 0x 23505"]
    PG18 --> CONF["7 confl_* Counters<br/>+confl_multiple_unique_conflicts<br/>substream=p & pubgencols=s"]
    PG18 --> GAPS["Remaining Native Gaps<br/>FOR ALL SEQUENCES -> 42601 (PG 19)<br/>No auto LWW/CRDT or DDL repl."]
```

### PostgreSQL 16 vs PostgreSQL 17 vs PostgreSQL 18 Clustering Matrix

| Capability / Default | PostgreSQL 16 | PostgreSQL 17 (`17.11`) | PostgreSQL 18 (`18.6`) |
| :--- | :--- | :--- | :--- |
| **Docker `PGDATA` / `VOLUME`** | `/var/lib/postgresql/data` | `/var/lib/postgresql/data` | **`/var/lib/postgresql/18/docker`**, `VOLUME /var/lib/postgresql` |
| **Default `data_checksums`** | `off` | `off` | **`on`** at `initdb` (silent corruption protection) |
| **AIO (`io_method`)** | `sync` only | `sync` only | **`worker` (`io_workers=3`)** default; `sync`; `io_uring` (`EPERM` default Docker seccomp) |
| **Active-Active PK Gen** | Stepped `SERIAL` / ext | Stepped / `snowflake` | **Native `uuidv7()`** (RFC 9562 time-ordered UUID) |
| **Conflict Telemetry** | Apply error count | 6 `confl_*` counters | **7 `confl_*` counters** (+`confl_multiple_unique_conflicts`) |
| **Logical Apply & Gen Cols** | `streaming=on` opt-in | `streaming=parallel` opt-in | **`substream=p` default**; `publish_generated_columns=stored` (`s`); virtual default |
| **Logical Sequence Sync** | None (`23505` trap) | None (`23505` trap) | **Still absent (`SQLSTATE 42601` on `FOR ALL SEQUENCES` / `REFRESH SEQUENCES`; PG 19)** |
| **Birep LWW / CRDT / DDL** | Manual (`origin=none`) | Manual (`origin=none`) | **Still manual**: no auto LWW/CRDT, no DDL repl. (`TRUNCATE` only) |

---

## 2. Empirical PG 18.6 Functional, AIO & Conflict Findings

We quantify AIO latency shift $\Delta_{\text{AIO}}$ and generational speedup $S_{18/17}$ as:

$$
\Delta_{\text{AIO}} = \frac{t_{\text{worker}} - t_{\text{sync}}}{t_{\text{sync}}} \times 100\%, \qquad S_{18/17} = \frac{\text{TPS}_{\text{PG18}}}{\text{TPS}_{\text{PG17}}}
$$

### 2.1 Controlled AIO `io_method` A/B Probe (`pg18-standalone`)

- **Cold post-checkpoint scan:** `worker` (`829.4 ms`) beat `sync` (`1,018.3 ms`) by **$\Delta_{\text{AIO}} = -18.5\%$** (parallel read-ahead on uncached pages).
- **Warm OS-cached avg:** `385.0 ms` (`worker`) vs `352.5 ms` (`sync`) (`+9.2%` worker-IPC overhead on hot RAM cache).
- **Small `fsync` `pgbench` RW:** `290.75` (`worker`) vs `323.98 TPS` (`sync`) (`-10.3%`, combining IPC + default `data_checksums=on`).
- **`io_method=io_uring`:** Startup fails (`EPERM`) under Docker's default seccomp profile.

### 2.2 Native `uuidv7()` Active-Active Proof (`pg18-birep`)

- **50/50 Dual-Node Convergence:** `id UUID PRIMARY KEY DEFAULT uuidv7()` converged **50/50 concurrent dual-node inserts** (`0` `23505`, `0` B-tree ordering inversions) vs naive `SERIAL` (`23505`, `confl_insert_exists=1`).
- **`H_append_only_insert`:** Two `pg18-birep` writers hit **`1,988.61 TPS`** (`PASS_CONVERGED`, `23,834/23,834`) beside PG 17 `2,257.24 TPS`, while `pg18-logical` jumped to **`3,635.17 TPS`** (`+22.3%` over PG 17 `2,971.58 TPS`).

### 2.3 Live `pg_stat_subscription_stats` Verification & `L1-L8` / `T11-T18` Highlights

| Counter (`pg_stat_subscription_stats`) | `pg18-logical` | `pg18-birep` | Live Trigger & Observed Outcome |
| :--- | :---: | :---: | :--- |
| `confl_insert_exists` | `0` (23505 on probe) | `0` (23505 on probe) | `SERIAL` + `UNIQUE(email)` rejected (`SQLSTATE 23505`) before apply counter increment |
| `confl_update_origin_differs` | **0** | **1** | Concurrent `+100/-30` Lost Update recorded on `pg18-birep` |
| `confl_update_missing` | **1** | **1** | `T12` `UPDATE` vs `DELETE` (`logical` diverged, `birep` converged to `DELETED`) |
| `confl_delete_missing` | **1** | **1** | Remote `DELETE` targeting an already-deleted subscriber tuple |
| `confl_delete_origin_differs` | 0 | **0** | Tested alongside `confl_delete_missing` in `T12` probe |
| `confl_multiple_unique_conflicts` *(PG 18)* | 0 | **0** | PG 18 counter schema present in `pg_stat_subscription_stats` |

Key `L1-L8` / `T11-T18` results (`results/functional_limits_pg18.csv`):
- **`T11` Bulk 10k:** `pg18-logical` led at **`85,858 rows/s`** (`116 ms`, catch-up `293.8 ms`), followed by `pg18-async-streaming` `80,729` (`124 ms`, `97.2 ms`), `pg18-birep` `80,019` (`125 ms`, `301.6 ms`), `pg18-standalone` `76,240` (`131 ms`), and `pg18-sync-streaming` `74,175` (`135 ms`, `115.5 ms`).
- **`T13` Cross-Node FK Race:** `pg18-standalone`, `pg18-logical`, and `pg18-birep` passed **`10/10`** (`0` FK errors), while streaming standbys rejected writes (`25006x10`).
- **`T14` / `T15` / `T16` / `T17`:** All 5 passed bit-identical `T14` (`md5=00493e3a`, `65,536 B` `BYTEA`, `JSONB`, UTF-8).
  `T15` RAW `p50/p95` measured `0.81/1.29 ms` (`standalone`), `3.99/4.84 ms` (`async`), `0.79/1.23 ms` (`sync`), `0.83/1.72 ms` (`logical`), and `0.79/1.30 ms` (`birep`).
  All 5 passed `T16` `SIGKILL` (`20/20`, `RPO=0`, `21/21`) and `T17` (`NO_DIRTY_READ`, `87-102 ms`).
- **`T18` Sequence Sync & `L7` WAL:** Physical streaming kept `66|true` (`next_id=67`, sync stalled on `wait_event=SyncRep`).
  `pg18-logical` and `pg18-birep` still left peer sequences at `1|false` -> **`SQLSTATE 23505`** (resolved in [Ch. 15 PG 19.0](15_postgresql_19_clustering_and_benchmarks.md)).

---

## 3. Head-to-Head Benchmarks: PostgreSQL 18.6 vs PostgreSQL 17.11

All 87 PG 18.6 rows ran sequentially at `PG_SCALE=2` in the identical `bench_client` harness (`results/benchmark_pg18.csv` vs `benchmark_summary.csv`, `benchmark_extended_workloads.csv`, `benchmark_wan_sweep.csv`, `benchmark_concurrency_sweep.csv`).

![PostgreSQL 18.6 vs PostgreSQL 17.11 Log10 Benchmark Comparison](../../assets/charts/chart_10_pg18_vs_pg17_log.png)

### 3.1 Core `pgbench` & `H_append_only` (TPS: PG 18.6 / PG 17.11)

| Topology Pair | `A_single_rw` | `B1_disjoint` | `B2_overlap` (Drift) | `C_ro` (16c) | `D_hot_conflict` (Drift) | `H_append_only` (Ratio) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **`standalone`** | 766.25 / 788.23 | 858.63 / 877.26 | **844.49** / 770.22 (0) | **49,599.55** / 40,865.51 | **2,526.00** / 2,500.76 (0) | **3,495.86** / 3,344.79 (**1.05x**) |
| **`async-streaming`** | **600.34** / 542.93 | **638.70** / 546.05 | **559.02** / 546.39 (0) | **46,875.78** / 38,179.27 | **2,219.53** / 2,122.43 (0) | **2,577.13** / 2,273.61 (**1.13x**) |
| **`sync-streaming`** | **508.40** / 482.52 | 485.15 / 515.60 | 483.81 / 489.56 (0) | **46,561.24** / 34,744.97 | 1,176.21 / 1,274.59 (0) | **1,499.93** / 1,207.38 (**1.24x**) |
| **`logical`** | **749.63** / 687.72 | **904.08** / 520.57 | **725.16** / 546.61 (0) | **46,929.45** / 35,414.57 | **2,747.94** / 2,339.61 (0) | **3,635.17** / 2,971.58 (**+22.3%**) |
| **`birep`** | **841.13** / 695.30 | **984.19** / 903.34 | **1,244.22** / 1,004.79 (+25,929 / +44,992) | **46,349.54** / 36,037.71 | **2,002.11** / 1,942.68 (-94,889 / -107,336) | 1,988.61 / 2,257.24 (0.88x) |

### 3.2 `sysbench` (`E`, `E2`, `E3`, `E4`) & `T11` Bulk 10k (PG 18.6 / PG 17.11)

| Topology Pair | `E_oltp_rw` TPS | `E2_oltp_ro` TPS | `E3_oltp_wo` TPS | `E4_point_select` QPS | `T11` Bulk 10k (`rows/s`) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **`standalone`** | 1,047.13 / 1,064.38 | **2,007.44** / 1,515.02 (+32.5%) | 1,890.07 / 2,167.33 | **131,618.05** / 119,469.95 | 76,240 / 86,468 (-11.8%) |
| **`async-streaming`** | **943.75** / 849.55 (+11.1%) | **1,997.26** / 1,722.65 (+15.9%) | **1,547.64** / 1,232.97 (+25.5%) | **132,902.93** / 117,421.55 | 80,729 / 81,101 (-0.5%) |
| **`sync-streaming`** | **704.41** / 663.82 (+6.1%) | **2,000.64** / 1,543.31 (+29.6%) | **1,163.78** / 926.85 (+25.6%) | **136,051.28** / 105,757.24 | 74,175 / 76,666 (-3.2%) |
| **`logical`** | 853.18 / 858.97 (-0.7%) | **1,974.80** / 1,694.81 (+16.5%) | 1,632.25 / 1,859.22 (-12.2%) | **137,984.61** / 107,316.38 | **85,858** / 83,460 (+2.9%) |
| **`birep`** | **1,076.80** / 882.73 (+22.0%) | **1,981.37** / 1,235.16 (+60.4%) | **2,009.80** / 1,872.31 (+7.3%) | **135,820.26** / 91,698.16 | **80,019** / 61,788 (+29.5%) |

### 3.3 WAN RTT (`10 / 25 / 50 ms`) & Concurrency Sweep (`c = 1, 4, 8, 16, 32`)

| Topology Pair | WAN `10/25/50ms` PG 18 | WAN `10/25/50ms` PG 17 | Conc `c=1/4/8/16/32` PG 18 | Conc `c=1/4/8/16/32` PG 17 |
| :--- | :---: | :---: | :---: | :---: |
| **`standalone`** | N/A | N/A | **416.0 / 811.8 / 918.4 / 781.5 / 823.4** | 407.8 / 788.1 / 756.0 / 739.8 / 782.8 |
| **`async-streaming`** | **681.6 / 556.8 / 664.4** | 541.2 / 567.8 / 462.8 | **373.6 / 563.5 / 629.4 / 666.0 / 526.1** | 335.9 / 560.9 / 525.3 / 622.6 / 539.3 |
| **`sync-streaming`** | **132.0 / 51.7 / 29.2** | 122.2 / 60.1 / 17.7 | **259.0 / 487.8 / 463.8 / 387.3 / 402.0** | 215.6 / 291.5 / 410.5 / 401.1 / 295.5 |
| **`logical`** | **783.2 / 735.0 / 837.9** | 796.5 / 756.0 / 773.3 | **393.5 / 697.5 / 804.7 / 776.8 / 806.3** | 334.6 / 542.3 / 706.8 / 691.7 / 776.6 |
| **`birep`** | **756.3 / 814.6 / 779.0** | 710.6 / 765.9 / 717.1 | 370.9 / 668.3 / 742.4 / 691.4 / 785.4 | 391.1 / 795.3 / 694.8 / 788.8 / 809.3 |

### Performance Takeaways

1. **Broad PG 18.6 Throughput Gains:** `substream=p`, `uuidv7()`, and I/O batching pushed PG 18.6 ahead on `C` read-only (`+21.4%` to `+34.0%`), `E2` RO (`+15.9%` to `+60.4%`), and `E4` (`131.6k–138.0k QPS`).
  Meanwhile, `pg18-logical` jumped on `B1` (`+73.7%`) and `H` (`+22.3%`, `3,635.17 TPS`), and `pg18-birep` led `A` (`841.13`), `B2` (`1,244.22`), and `T11` (`+29.5%`).
2. **Honest Small-TX Overhead:** Default `data_checksums=on` + `io_method=worker` IPC slightly trimmed pure write bursts where PG 17 cached cleanly (`pg18-birep` `H` `-11.9%`, `pg18-logical` `E3` `-12.2%`, `pg18-standalone` `E3` `-12.8%`).
  This aligns with the controlled AIO A/B probe (`290.75` vs `323.98 TPS`).
3. **Unchanged Physics:** `pg18-sync-streaming` still dropped `-94.3%` at `50 ms` WAN (`29.23 TPS`, `p95 = 727.62 ms`).
  `pg18-birep` still diverged on overlapping writes (`B2` `+25,929`, `D` `-94,889`).

---

## 4. Production Upgrade & Architecture Guidance (PG 16 -> 17 -> 18)

### 4.1 Upgrade Checklist (`PG 16/17 -> PG 18.6`)

1. **Docker Storage Layout:** Mount `/var/lib/postgresql` and resolve `$PGDATA` dynamically (`/var/lib/postgresql/18/docker`) in `pg_basebackup` and Patroni manifests.
2. **Checksums & AIO:** Enable checksums before `pg_upgrade` (`pg_checksums --enable`).
  Keep `io_method=worker` for scans and mixed I/O.
  Test `sync` on pure hot-RAM micro-OLTP, and whitelist `io_uring` in seccomp before switching.
3. **Sequence Sync Still Required on PG 18:** Until [PG 19.0 (`Ch. 15`)](15_postgresql_19_clustering_and_benchmarks.md) adds logical sequence sync, run scripted `setval()` (Ch. 10, Section 5.2) during every logical cutover to prevent `SQLSTATE 23505`.

### 4.2 Honest Decision Boundary: Native PG 18 vs Extensions & Distributed SQL

| Target Requirement | Native PG 18 Enough? | Recommended Architecture |
| :--- | :---: | :--- |
| Single-primary HA (`RPO=0` metro, 100% PG parity) | **Yes** | **PG 18 Streaming + Patroni** (`pg18-sync` +5.4% `A`, `46.5k` `C` QPS) |
| Zero-downtime major upgrade / filtered feeds | **Yes (with `setval`)** | **PG 18 Logical** (`substream=p`, `pubgencols=s`, +73.7% `B1`, +22.3% `H`) |
| Append-only / disjoint active-active multi-region | **Yes (`uuidv7()`)** | **PG 18 Birep (`origin=none`) + `uuidv7()` + `confl_*`** (1,988.61 TPS `H`, 0 PK clash) |
| Overlapping counters, LWW, Auto-DDL, 3+ mesh | **No** | **pgEdge Spock 5 (`delta_apply` CRDT)** or **EDB PGD** (native PG 18 drifts -94,889 in D) |
| Global `RPO=0` ACID, global `UNIQUE`, cross-node FK | **No** | **YugabyteDB** or **CockroachDB** (`pg18-birep` still hits `23505` sequence traps) |

---

**Navigation:** [Index](../../README.md) | [Ch. 09 - Benchmarks & Log10 Charts](09_benchmarks_methodology_and_charts.md) | [Ch. 10 - Streaming vs Logical vs Multi-Master](10_streaming_vs_logical_vs_multimaster.md) | [Ch. 11 - Ecosystem Popularity & Vitality](11_ecosystem_popularity_and_vitality.md) | [Ch. 15 - PG 19.0 Clustering](15_postgresql_19_clustering_and_benchmarks.md) | [Version francaise](../fr/12_clustering_postgresql_18_et_benchmarks.md)
