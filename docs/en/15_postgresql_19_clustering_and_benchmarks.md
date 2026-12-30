# 15 - PostgreSQL 19.0 Clustering Evolution & Empirical Benchmarks

**Series:** PostgreSQL Multi-Master & Active-Active Architectures  
**Author:** Jean-Marie Renouard (`jmrenouard`) - [LightPath](https://www.lightpath.fr)  
**Copyright:** Copyright (c) 2026 Jean-Marie Renouard  
**License:** MIT License  
**Links:** [Version francaise](../fr/15_clustering_postgresql_19_et_benchmarks.md) | [Ch. 12 - PG 18 Clustering](12_postgresql_18_clustering_and_benchmarks.md) | [Ch. 13 - Production Tuning](13_production_tuning_and_realistic_benchmarks.md) | [Solution #19](solutions/pg19_native_clustering.md)

---

## 1. PostgreSQL 17 -> 18 -> 19 Clustering Evolution

We deployed **`PostgreSQL 19.0 (Debian 19.0-2.pgdg13+1)`** across all five native clustering tiers (`pg19-standalone`, `pg19-async-streaming`, `pg19-sync-streaming`, `pg19-logical`, `pg19-birep`).
The campaign collected **87 baseline rows** at `PG_SCALE=2` ([`results/benchmark_pg19.csv`](../../results/benchmark_pg19.csv)), **87 production-tuned rows** at `PG_SCALE=20` ([`results/benchmark_optimized.csv`](../../results/benchmark_optimized.csv)), and **5 x 26 functional probes** ([`results/functional_limits_pg19.csv`](../../results/functional_limits_pg19.csv)).

```mermaid
flowchart LR
    PG17["PG 17<br/>6 confl_* counters<br/>sync I/O, checksums off"] --> PG18["PG 18<br/>io_method=worker (3)<br/>uuidv7(), 7 confl_*"]
    PG18 --> PG19["PG 19.0 Native Stack<br/>PGDATA=/var/lib/postgresql/19/docker<br/>data_checksums=on"]
    PG19 --> DYN["Dynamic wal_level<br/>replica to logical online<br/>REPACK (CONCURRENTLY)"]
    PG19 --> SEQ["Logical Sequences<br/>FOR ALL SEQUENCES<br/>REFRESH SEQUENCES"]
    PG19 --> WAIT["WAIT FOR LSN & AIO<br/>io_min=2 io_max=4<br/>max_locks_per_tx=128"]
    PG19 --> GAPS["Remaining Core Gaps<br/>Snapshot-only seq sync<br/>No auto LWW/CRDT or DDL"]
```

### PostgreSQL 17 vs PostgreSQL 18 vs PostgreSQL 19 Clustering Matrix

| Capability / Default | PostgreSQL 17 | PostgreSQL 18 | PostgreSQL 19 (`19.0`) |
| :--- | :--- | :--- | :--- |
| **Docker `PGDATA` & Checksums** | `/var/lib/postgresql/data`, `off` | `/var/lib/postgresql/18/docker`, **`on`** | **`/var/lib/postgresql/19/docker`**, **`on`** |
| **AIO (`io_method=worker`)** | `sync` only | `io_workers=3` | **`io_min_workers=2`, `io_max_workers=4`** (auto-scaling) |
| **Dynamic `wal_level`** | Restart needed (`replica -> logical`) | Restart needed | **Online `effective_wal_level` (`replica -> logical`)** |
| **Logical Sequence Sync (`T18`)** | Absent (`23505` trap) | `SQLSTATE 42601` | **`FOR ALL SEQUENCES` + `ALTER SUBSCRIPTION ... REFRESH SEQUENCES`** |
| **Online Compaction & Read Wait** | External `pg_repack` / custom poll | External `pg_repack` / custom poll | **Native `REPACK (CONCURRENTLY)` & `WAIT FOR LSN`** |
| **Lock Table & Active-Active PK** | `max_locks=64`, stepped/`snowflake` | `max_locks=64`, **`uuidv7()`** | **`max_locks_per_transaction=128`**, **`uuidv7()`** |
| **Birep LWW / CRDT / DDL** | Manual (`origin=none`) | Manual (`origin=none`) | **Manual**: snapshot-only seq sync, no auto LWW/CRDT or DDL |

---

## 2. Empirical PG 19.0 Feature, Sequence Sync & Conflict Findings

We define the generational speedup $S_{19/18}$ and durable tuning multiplier $G_{\text{opt}}$ as:

$$
S_{19/18} = \frac{\text{TPS}_{\text{PG19}}}{\text{TPS}_{\text{PG18}}}, \qquad G_{\text{opt}} = \frac{\text{TPS}_{\text{opt}}(\text{scale}=20)}{\text{TPS}_{\text{base}}(\text{scale}=2)}
$$

### 2.1 Verified PG 19 Core Enhancements (`results/functional_limits_pg19.csv`)

- **Dynamic `wal_level` & `REPACK (CONCURRENTLY)` (`pg19-standalone`):** Online slot creation promoted `effective_wal_level` from `replica` to `logical` with zero restart (`PASS`).
  `REPACK (CONCURRENTLY)` reclaimed table bloat online without `pg_repack` (`PASS`), and `io_method=worker` exposed `io_min_workers=2` / `io_max_workers=4`.
- **`WAIT FOR LSN` (`pg19-async/sync-streaming`):** Standby sessions paused deterministically until WAL replay reached target `LSN` (`WAIT_FOR_LSN=PASS`), preserving read-your-own-writes consistency without polling loops.
- **Logical Sequence Sync (`T18` Breakthrough & Limit):** Both `pg19-logical` and `pg19-birep` created `FOR ALL SEQUENCES` publications and ran `ALTER SUBSCRIPTION ... REFRESH SEQUENCES`, bringing subscriber sequences to **`75|true` (`next_id=76`)** (`PASS`).
  Because `REFRESH SEQUENCES` captures a snapshot rather than streaming live `nextval()` calls, concurrent `SERIAL` inserts on `pg19-birep` (`L1`) still hit **`SQLSTATE 23505`** (`EXPECTED_LIMITATION`).
  Active-active writers still require **`uuidv7()`** (`50/50` convergence, `ok=True`) or stepped strides.

### 2.2 Live `pg_stat_subscription_stats` & `L1–L8` / `T11–T18` Matrix

| Metric / Probe | `pg19-logical` | `pg19-birep` | Streaming / Standalone Highlights |
| :--- | :---: | :---: | :--- |
| **`pg_stat_subscription_stats`** | `update_missing=1`, `delete_missing=1` | `update_origin_differs=1`, `update_missing=1`, `delete_missing=1` | `confl_insert_exists=0` under `uuidv7()` |
| **`T11` Bulk 10k (`rows/s` / catchup)** | `75,100` (`133 ms`, `306.6 ms`) | `70,158` (`143 ms`, `297.4 ms`) | `standalone` **`83,008`**, `async` `66,982` (`96.0 ms`), `sync` `64,184` (`96.5 ms`) |
| **`T12` `UPDATE` vs `DELETE`** | Diverged (`pub=upd_n1`, `sub=DELETED`) | Converged (`DELETED` / `DELETED`) | Streaming rejected standby `DELETE` (`25006`) |
| **`T13` Cross-Node FK & `T14` MD5** | `10/10` FK OK, `md5=00493e3a` | `10/10` FK OK, `md5=00493e3a` | Streaming standby `25006x10`, 5/5 `T14` bit-identical (`65,536 B`) |
| **`T15` Lag `p50/p95/max` (ms)** | **`0.82 / 1.44 / 1.46`** | **`0.85 / 1.40 / 1.63`** | `standalone` `0.78/1.37/2.16`, `async` `3.85/4.44/4.54`, `sync` `1.10/1.69/2.08` |
| **`T16` `SIGKILL` & `T17` Open TX** | `20/20 RPO=0`, `96 ms` | `20/20 RPO=0`, `95 ms` | 5/5 `RPO=0`, `21/21` recovery, `NO_DIRTY_READ` (`94–113 ms`) |

---

## 3. Three-Way Benchmarks: PG 19.0 vs PG 18.6 vs PG 17.11

All PG 19.0 runs executed sequentially in the unified TLS `bench_client` harness (`results/benchmark_pg19.csv` and `results/benchmark_optimized.csv`).
Only `Avg`, `Stddev`, and `p95` latencies are recorded.

![PostgreSQL 19.0 vs 18.6 vs 17.11 Log10 Benchmark Comparison](../../assets/charts/chart_14_pg19_vs_pg18_vs_pg17_log.png)

### 3.1 Baseline `PG_SCALE=2`: Core `pgbench` & `H_append_only` (PG 19.0 / PG 18.6 / PG 17.11)

| Tier | `A_single_rw` | `B1_disjoint_rw` | `B2_overlap_rw` (Drift) | `C_multinode_ro` | `D_hot_conflict` (Drift) | `H_append_only` |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **`standalone`** | **807.12** / 766.25 / 788.23 | 757.61 / 858.63 / 877.26 | 758.79 / 844.49 / 770.22 (0) | **49,675.45** / 49,599.55 / 40,865.51 | **2,945.63** / 2,526.00 / 2,500.76 (0) | 3,143.38 / 3,495.86 / 3,344.79 |
| **`async-stream`** | **654.64** / 600.34 / 542.93 | 545.57 / 638.70 / 546.05 | 546.99 / 559.02 / 546.39 (0) | 46,363.25 / 46,875.78 / 38,179.27 | **2,494.81** / 2,219.53 / 2,122.43 (0) | 2,223.59 / 2,577.13 / 2,273.61 |
| **`sync-stream`** | **522.88** / 508.40 / 482.52 | 409.68 / 485.15 / 515.60 | **514.18** / 483.81 / 489.56 (0) | 35,460.86 / 46,561.24 / 34,744.97 | 862.82 / 1,176.21 / 1,274.59 (0) | **1,695.89** / 1,499.93 / 1,207.38 |
| **`logical`** | **776.64** / 749.63 / 687.72 | 745.13 / 904.08 / 520.57 | **766.29** / 725.16 / 546.61 (0) | 38,221.03 / 46,929.45 / 35,414.57 | 2,282.21 / 2,747.94 / 2,339.61 (0) | 2,774.20 / 3,635.17 / 2,971.58 |
| **`birep`** | 752.48 / 841.13 / 695.30 | 888.42 / 984.19 / 903.34 | 1,020.99 (`27870`) / 1,244.22 (`25929`) / 1,004.79 (`44992`) | 40,140.76 / 46,349.54 / 36,037.71 | **2,063.24** (`-95197`) / 2,002.11 (`-94889`) / 1,942.68 (`-107336`) | **2,335.14** / 1,988.61 / 2,257.24 |

### 3.2 Baseline `PG_SCALE=2`: `sysbench`, WAN (`10/25/50 ms`) & Concurrency (`c=1..32`)

| Tier | `E_rw` / `E2_ro` / `E3_wo` (PG 19) | `E4_point_select` (PG 19 / 18 / 17) | WAN `10/25/50 ms` (PG 19) | `G_conc_c1 / c8 / c32` (PG 19) |
| :--- | :---: | :---: | :---: | :---: |
| **`standalone`** | 1,029.77 / 1,858.40 / **2,064.72** | **131,927.09** / 131,618.05 / 119,469.95 | N/A | 399.60 / 813.87 / 797.11 |
| **`async-stream`** | **975.45** / 1,982.17 / 1,489.11 | **134,188.19** / 132,902.93 / 117,421.55 | 565.15 / **581.27** / 517.42 | 376.74 / 544.28 / 537.31 |
| **`sync-stream`** | 677.83 / 1,601.57 / 1,133.04 | 115,033.94 / 136,051.28 / 105,757.24 | 128.80 / 37.12 / 26.44 | 234.95 / 453.75 / **445.20** |
| **`logical`** | **936.42** / 1,743.72 / **1,940.99** | 113,185.80 / 137,984.61 / 107,316.38 | **809.75** / 713.81 / 790.13 | 350.87 / 716.47 / 697.64 |
| **`birep`** | 899.40 / 1,518.38 / 1,716.48 | 113,033.60 / 135,820.26 / 91,698.16 | 651.58 / 783.78 / 718.24 | **405.91** / **826.54** / 717.72 |

### 3.3 Production-Tuned `PG_SCALE=20` (`results/benchmark_optimized.csv`: PG 19 / PG 18 / PG 17)

| Tier (`Scale=20`) | `A_single_rw` | `B2_overlap_rw` | `D_hot_conflict` (Drift) | `E_sysbench` | `H_append_only` | `F_wan_25ms` | `G_conc_c32` |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`standalone`** | 1,797.43 / 1,912.36 / 1,632.12 | **1,944.11** / 1,829.28 / 1,734.04 | 2,531.91 / 2,762.24 / 2,457.21 | **997.93** / 889.74 / 900.80 | **3,741.93** / 2,933.91 / 3,091.10 | N/A | 2,714.70 / 3,666.21 / 3,643.91 |
| **`async-stream`** | **1,471.32** / 1,454.33 / 1,343.46 | 1,288.29 / 1,331.96 / 1,289.46 | **2,321.86** / 1,976.68 / 1,773.77 | **854.21** / 837.79 / 858.81 | **2,648.89** / 2,136.76 / 2,292.03 | **1,423.95** / 1,322.58 / 1,433.68 | **3,085.44** / 2,779.00 / 3,046.39 |
| **`sync-stream`** | 905.56 / 915.03 / 848.42 | 996.09 / 920.57 / 1,018.37 | **1,251.17** / 1,235.80 / 1,169.26 | **679.20** / 618.47 / 611.73 | **1,575.84** / 1,559.40 / 1,245.28 | **199.90** / 184.56 / 201.61 | **2,010.22** / 1,767.30 / 1,981.60 |
| **`logical`** | 1,607.88 / 1,826.53 / 1,629.17 | **1,970.31** / 1,726.03 / 1,809.58 | 2,387.98 / 2,561.94 / 2,419.68 | **953.10** / 869.20 / 931.98 | 3,412.19 / 3,488.41 / 3,346.53 | 1,646.73 / 1,826.23 / 1,832.87 | **3,855.53** / 3,424.88 / 3,683.64 |
| **`birep`** | **1,699.28** / 1,631.12 / 1,631.86 | 1,451.84 / 1,561.23 / 1,447.06 | 2,233.27 (`-103725`) / 2,571.56 / 2,379.88 | **917.60** / 877.40 / 890.32 | 1,945.96 / 1,991.44 / 2,184.56 | **1,907.18** / 1,564.16 / 1,474.16 | 3,345.89 / 3,953.26 / 1,680.20 |

### Key Performance Takeaways

1. **PG 19.0 Gains at Both Scales:** At `PG_SCALE=2`, `pg19-birep` led `H_append_only` at **`2,335.14 TPS`** ($S_{19/18} = 1.17$), and `pg19-logical` jumped in `E3` (`1,940.99`, $+18.9\%$).
  At `PG_SCALE=20`, PG 19 swept all five `E_sysbench` suites (`+2.0%` to `+12.2%` vs PG 18) and pushed `pg19-standalone` `H_append_only` to **`3,741.93 TPS`** ($+27.5\%$) and `pg19-logical` `G_conc_c32` to **`3,855.53 TPS`**.
2. **Sub-Millisecond Logical Visibility (`T15`):** `pg19-logical` (`0.82 ms` p50, `1.44 ms` p95) and `pg19-birep` (`0.85 ms` p50, `1.40 ms` p95) sustain sub-millisecond apply lag, matching PG 18 (`0.79–0.83 ms` p50).
3. **Unchanged Replication Physics:** `pg19-sync-streaming` still dropped to `37.12 TPS` (`25 ms`) / `26.44 TPS` (`50 ms`), while `pg19-birep` still drifted **`27,870`** (`B2`) and **`-95,197`** (`D` Scale=2) / **`-103,725`** (`D` Scale=20).

---

## 4. Production Upgrade & Architecture Guidance (PG 17/18 -> PG 19.0)

1. **Storage & AIO:** Mount `/var/lib/postgresql` (`PGDATA=/var/lib/postgresql/19/docker`).
  Keep `io_method=worker` (`io_min_workers=2`, `io_max_workers=4`) and `data_checksums=on`.
2. **Zero-Downtime Logical Migrations:** Activate `logical` replication online without a primary restart, run `FOR ALL SEQUENCES` + `REFRESH SEQUENCES` at cutover, and verify standby reads using `WAIT FOR LSN`.
3. **Honest Architecture Boundary:** Use **PG 19 Streaming + Patroni** for single-primary `RPO=0` HA, **PG 19 Logical** for cutovers, and **PG 19 Birep + `uuidv7()`** for append-only meshes.
  Shared counters and global `UNIQUE` constraints still require **pgEdge Spock (`delta_apply`)**, **EDB PGD**, **YugabyteDB**, or **CockroachDB**.

---

**Navigation:** [Index](../../README.md) | [Ch. 12 - PG 18 Clustering](12_postgresql_18_clustering_and_benchmarks.md) | [Ch. 13 - Production Tuning](13_production_tuning_and_realistic_benchmarks.md) | [Ch. 16 - Native Bidirectional](16_native_bidirectional_logical_replication.md) | [Ref 01 - Special Objects](03-reference/01-bidirectional-special-objects-catalog.md) | [Solution #19](solutions/pg19_native_clustering.md) | [Version francaise](../fr/15_clustering_postgresql_19_et_benchmarks.md)
