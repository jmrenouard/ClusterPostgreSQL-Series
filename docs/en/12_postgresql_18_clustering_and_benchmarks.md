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
- **`T14` / `T15` / `T16` / `T17`:** All 5 passed bit-identical `T14` (`md5=00493e3a`, `65,536 B` `BYTEA`, `JSONB`, UTF-8). `T15` RAW `p50/p95` measured `0.81/1.29 ms` (`standalone`), `3.99/4.84 ms` (`async`), `0.79/1.23 ms` (`sync`), `0.83/1.72 ms` (`logical`), and `0.79/1.30 ms` (`birep`). All 5 passed `T16` `SIGKILL` (`20/20`, `RPO=0`, `21/21`) and `T17` (`NO_DIRTY_READ`, `87-102 ms`).
- **`T18` Sequence Sync & `L7` WAL:** Physical streaming kept `66|true` (`next_id=67`, sync stalled on `wait_event=SyncRep`). `pg18-logical` and `pg18-birep` still left peer sequences at `1|false` -> **`SQLSTATE 23505`** (resolved in [Ch. 15 PG 19.0](15_postgresql_19_clustering_and_benchmarks.md)).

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
| **`standalone`** | 1,046.67 / 1,129.51 | **2,000.88** / 1,774.04 (+12.8%) | 1,382.15 / 1,784.36 | 130,850.73 / 143,147.96 | **80,108** / 52,496 (+52.6%) |
| **`async-streaming`** | **980.72** / 962.84 | 1,706.90 / 1,804.13 | **1,809.82** / 1,569.06 (+15.3%) | 126,416.90 / 148,022.41 | **87,903** / 28,693 (**3.06x**) |
| **`sync-streaming`** | 767.63 / 819.36 | **1,869.54** / 1,693.64 (+10.4%) | **1,184.57** / 370.71 (**3.20x**) | 122,246.91 / 124,105.25 | **75,629** / 39,697 (+90.5%) |
| **`logical`** | **1,027.84** / 595.81 (+72.5%) | 1,517.26 / 1,806.08 | **1,582.39** / 801.11 (**+97.5%**) | 131,542.35 / 146,564.77 | **69,827** / 52,816 (+32.2%) |
| **`birep`** | 1,055.55 / 1,105.32 | **2,053.07** / 1,658.72 (+23.8%) | **1,492.99** / 1,308.81 (+14.1%) | **146,907.74** / 141,203.99 | **70,470** / 65,881 (+7.0%) |

### 3.3 WAN RTT (`10 / 25 / 50 ms`) & Concurrency Sweep (`c = 1, 4, 8, 16, 32`)

| Topology Pair | WAN `10/25/50ms` PG 18 | WAN `10/25/50ms` PG 17 | Conc `c=1/4/8/16/32` PG 18 | Conc `c=1/4/8/16/32` PG 17 |
| :--- | :---: | :---: | :---: | :---: |
| **`standalone`** | N/A | N/A | 308.6 / 753.5 / 832.5 / 692.8 / 813.9 | 298.4 / 525.0 / 630.2 / 739.6 / 801.3 |
| **`async-streaming`** | 617.0 / 554.9 / 408.0 | 587.2 / 599.6 / 619.4 | 399.7 / 586.1 / 651.5 / 634.1 / 624.9 | 336.8 / 545.9 / 577.7 / 624.8 / 571.6 |
| **`sync-streaming`** | 113.7 / 41.6 / 25.6 | 121.8 / 57.0 / 25.8 | 286.8 / 315.1 / 307.0 / 425.2 / 305.2 | 89.9 / 238.2 / 410.8 / 424.7 / 425.0 |
| **`logical`** | **683.3 / 844.1 / 721.6** | 636.6 / 654.1 / 395.5 | 407.6 / 788.6 / 718.2 / 736.4 / 627.7 | 306.1 / 731.1 / 736.3 / 596.1 / 706.7 |
| **`birep`** | **763.8 / 747.4 / 782.6** | 274.5 / 824.0 / 223.3 | **334.7 / 689.2 / 799.8 / 790.5 / 721.5** | 201.0 / 196.6 / 162.4 / 337.6 / 254.4 |

### Performance Takeaways

1. **Decisive PG 18.6 Wins:** `substream=p`, `uuidv7()`, and I/O batching sped up `H_append_only` (`pg18-birep` **3.30x**, `pg18-logical` **+85.1%**, `pg18-sync` **+35.3%**). Write-heavy `sysbench` jumped (`pg18-sync` `E3` **3.20x**, `pg18-logical` `E` **+72.5%** / `E3` **+97.5%**), alongside `pg18-birep` `c=8` (**4.92x**), WAN `50 ms` (**3.50x**), and `T11` (+7% to **3.06x**).
2. **Honest Small-TX Overhead:** On tiny cached `pgbench` commits (`A`/`B1`/`B2`) and hot `C` scans, `data_checksums=on` + `io_method=worker` IPC trimmed peaks by `-8.5%` to `-41%`. This matches PG 17 (`checksums=off`, `sync`) and the AIO A/B probe (`290.75` vs `323.98 TPS`).
3. **Unchanged Physics:** `pg18-sync-streaming` still dropped `-94.9%` at `50 ms` WAN (`25.60 TPS`, `p95 = 766.21 ms`). `pg18-birep` still diverged on overlapping writes (`B2` `-338`, `D` `-83,252`).

---

## 4. Production Upgrade & Architecture Guidance (PG 16 -> 17 -> 18)

### 4.1 Upgrade Checklist (`PG 16/17 -> PG 18.6`)

1. **Docker Storage Layout:** Mount `/var/lib/postgresql` and resolve `$PGDATA` dynamically (`/var/lib/postgresql/18/docker`) in `pg_basebackup` and Patroni manifests.
2. **Checksums & AIO:** Enable checksums before `pg_upgrade` (`pg_checksums --enable`). Keep `io_method=worker` for scans and mixed I/O. Test `sync` on pure hot-RAM micro-OLTP, and whitelist `io_uring` in seccomp before switching.
3. **Sequence Sync Still Required:** Until PG 19 adds logical sequence sync, run scripted `setval()` (Ch. 10, Section 5.2) during every logical cutover to prevent `SQLSTATE 23505`.

### 4.2 Honest Decision Boundary: Native PG 18 vs Extensions & Distributed SQL

| Target Requirement | Native PG 18 Enough? | Recommended Architecture |
| :--- | :---: | :--- |
| Single-primary HA (`RPO=0` metro, 100% PG parity) | **Yes** | **PG 18 Streaming + Patroni** (`pg18-sync` +21.6% `A`, +90.5% `T11`) |
| Zero-downtime major upgrade / filtered feeds | **Yes (with `setval`)** | **PG 18 Logical** (`substream=p`, `pubgencols=s`, +72.5% `E`, +85.1% `H`) |
| Append-only / disjoint active-active multi-region | **Yes (`uuidv7()`)** | **PG 18 Birep (`origin=none`) + `uuidv7()` + `confl_*`** (2,066.70 TPS, 0 PK clash) |
| Overlapping counters, LWW, Auto-DDL, 3+ mesh | **No** | **pgEdge Spock 5 (`delta_apply` CRDT)** or **EDB PGD** (native PG 18 drifts -83,252 in D) |
| Global `RPO=0` ACID, global `UNIQUE`, cross-node FK | **No** | **YugabyteDB** or **CockroachDB** (`pg18-birep` still hits `23505` stalls & `T13` `23503x8`) |

---

**Navigation:** [Index](../../README.md) | [Ch. 09 - Benchmarks & Log10 Charts](09_benchmarks_methodology_and_charts.md) | [Ch. 10 - Streaming vs Logical vs Multi-Master](10_streaming_vs_logical_vs_multimaster.md) | [Ch. 11 - Ecosystem Popularity & Vitality](11_ecosystem_popularity_and_vitality.md) | [Version francaise](../fr/12_clustering_postgresql_18_et_benchmarks.md)
