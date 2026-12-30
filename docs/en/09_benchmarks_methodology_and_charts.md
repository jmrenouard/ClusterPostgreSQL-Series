# 09 — Benchmark Methodology, Workloads & Logarithmic Charts

**Series:** PostgreSQL Multi-Master & Active-Active Architectures  
**Author:** Jean-Marie Renouard (`jmrenouard`) — [LightPath](https://www.lightpath.fr)  
**License:** MIT License  
**Language:** [Version française](../fr/09_methodologie_benchmarks_et_graphiques.md)

---

## 1. Execution Harness & Controlled Isolation

Five runners under `env/multi-db-docker-env` (`v2.4.1` -> **`v2.8.0`**) generate **802 raw benchmark rows** sequentially on a 20-vCPU, 16.4 GiB WSL2 Docker host.
They collect **397 baseline rows** at `PG_SCALE=2` (**388 deduplicated** across **22 topologies**) plus **405 V5 tuned rows** at `PG_SCALE=20` across **23 topologies** (incl. `cockroach-rc` and `pg19-*`):
- `scripts/bench_pg_v2_runner.sh`: **187 rows** across 10 PG 17 & Distributed SQL topologies (`results/benchmark_summary.csv` `70`, `results/benchmark_extended_workloads.csv` `40`, `results/benchmark_wan_sweep.csv` `27`, `results/benchmark_concurrency_sweep.csv` `50`).
- `scripts/bench_pg18_runner.sh`: **87 rows** across 5 PG 18.6 native topologies (`results/benchmark_pg18.csv`).
- `scripts/bench_pg19_runner.sh`: **87 rows** across 5 PG 19.0 native topologies (`results/benchmark_pg19.csv`, [Ch. 15](15_postgresql_19_clustering_and_benchmarks.md)).
- `scripts/bench_yt_runner.sh`: **36 rows** (`18` `yt-cluster` `cc=half` + `18` `yt-cluster-async` `cc=nodes>=0`) on 3-node PG 18.7 (`results/benchmark_yt_cluster.csv`).
- `scripts/bench_pg_optimized_runner.sh` (`v2.8.0`): **405 rows** across all **23 topologies** at `PG_SCALE=20`, `sysbench 4x25k`, `pgbench -M prepared --max-tries=200`, `WARMUP_S=5`, `fillfactor=90`, and durable `fsync=on` (`results/benchmark_optimized.csv`, [Ch. 13](13_production_tuning_and_realistic_benchmarks.md)).

- **One-Stack Isolation:** Exactly one cluster runs at a time (`up -> setup -> warm-up -> suites -> down -v`) to eliminate RAM/NVMe noise across RocksDB, Pebble, `ytserv`, and PostgreSQL `shared_buffers`.
- **Zero NAT Skew:** `pgbench` and `sysbench` execute inside an ephemeral `bench_client` container (`multi-db-pgbench-sysbench:latest`) attached directly to each cluster's internal Docker bridge (`--cap-add NET_ADMIN`).
- **Dataset Parity & Reconciliation:** Baseline suites run at `PG_SCALE = 2` (`200,000` `pgbench_accounts`, `20` `pgbench_tellers`, `2` `pgbench_branches`, `sysbench 4x10k`), whereas V5 tuned runs scale 10x to `PG_SCALE = 20` (`2,000,000` accounts, `sysbench 4x25k`).
  Between write suites, `reset_ds()` zeroes balances and truncates `pgbench_history`.
  Next, `conv_chk()` verifies `SUM(abalance) - SUM(delta)` on every node (`balance_drift`).
- **Exact Tail Latency (`p95`):** Per-transaction logs (`pgbench -l`) yield exact mean, stddev, and 95th percentile (`lat_p95_ms`).

---

## 2. Schema Standardization Across Engines

Standard `pgbench -i` leaves `pgbench_history` **keyless**, breaking logical replication `UPDATE`/`DELETE` (`SQLSTATE 55000`) and Bucardo sync validation.
To evaluate all 22 baseline stacks fairly while testing keyless limits separately in `L2`, the harness injects an engine-idiomatic surrogate Primary Key `hid`:

| Topology Group | `pgbench_history` Surrogate PK & Distribution Adaptation | `sysbench` Adaptation |
| :--- | :--- | :--- |
| **`pg17-*`, `pg18/19-streaming/logical`, `yugabyte`** | `hid BIGSERIAL PRIMARY KEY` | Standard `sbtest1..4` (replicated on streaming/logical) |
| **`pg-birep` & `bucardo`** | Stepped sequence `INCREMENT BY 2 START WITH {1, 2}` (`BIGINT PK`) | Standard `sbtest1..4` (synced across nodes) |
| **`pg18/19-birep` & `yt-cluster*`** | Native PG 18/19 `hid UUID PRIMARY KEY DEFAULT uuidv7()` (`yt_setup()` on `yt*`) | `yt_setup('public.sbtest%')`, isolated `prep_sb()` before `E3` async (avoids `55000` `recon` lock) |
| **`pgedge` (Spock 5)** | `hid BIGINT PRIMARY KEY DEFAULT snowflake.nextval('snowflake.id_seq')` | Standard, `delta_apply` tested on `abalance` |
| **`citus`** | Composite `PRIMARY KEY(aid, hid)` + `create_distributed_table` (`bid`/`tid`/`aid`) | `create_distributed_table('sbtest1..4','id')` |
| **`cockroach`** | `hid INT8 DEFAULT unique_rowid() PRIMARY KEY` | Auto-fallback `--db-ps-mode=disable` if needed |

---

## 3. Complete Workload & Tool Specification

### 3.1 `pgbench` Suites (`A`, `B1`, `B2`, `C`, `D`, `G`, `H`)

All `pgbench` runs use `-n -r --max-tries=100 --failures-detailed -l` to count client-side `SQLSTATE 40001` retries explicitly (`55409`+`40001` in YT Cluster):

| Suite ID | Workload Profile | Clients / Streams | Window | Empirical Span Across 22 Baseline Topologies |
| :--- | :--- | :---: | :---: | :--- |
| **`A_single_rw`** | Standard TPC-B RW (`1` endpoint) | `8` (`1x8`, `-j 4`) | `15–20 s` | `24.65` (`yt-cluster`) to `841.13 TPS` (`pg18-birep`) |
| **`B1_disjoint_rw`** | Partitioned keys (`1..100k` vs `100k+1..200k`) | `8` (`2x4`, `-j 2`) | `15–20 s` | `49.87` (`yt-cluster`) to `984.19 TPS` (`pg18-birep`) |
| **`B2_overlap_rw`** | Full overlapping keyspace on `2` writers | `8` (`2x4`, `-j 2`) | `15–20 s` | `32.36` (`yt-cluster`, `0` drift) to `1,244.22 TPS` (`pg18-birep`, `+25,929`) |
| **`C_multinode_ro`** | `pgbench -S` Select-Only lookups | `16` (`2x8`/`1x16`) | `15–20 s` | `9,187.31` (`cockroach`) to `49,675.45 TPS` (`pg19-standalone`) |
| **`D_hot_conflict`** | `50` hot rows (`aid 1..50`, `delta 1..100`) | `8` (`2x4`/`1x8`) | `12–15 s` | `50.69` (`yt-cluster`, `0` drift) to `2,945.63 TPS`, CRDT `2,050.63` (`0` drift) |
| **`G_conc_c1..c32`** | Concurrency sweep ($c \in \{1, 4, 8, 16, 32\}$) | `1..32` | `8 s` | `17.37` (`yt-async c=32`) to `918.44 TPS` (`pg18-standalone c=8`, `c=32`: `827.24` `pgedge`, `823.41` `pg18-standalone`) |
| **`H_append_only_insert`** | Pure `INSERT INTO bench_append_events` | `8` (`2x4`/`1x8`) | `12 s` | `58.07` (`yt-cluster`) to `3,635.17 TPS` (`pg18-logical`), `yb=3,098.21` |

### 3.2 `sysbench` OLTP Suites (`E1–E4`, `--db-driver=pgsql`)

Cross-validation runs `sysbench --db-driver=pgsql --tables=4 --table-size=10000` across four Lua workloads: **`E_sysbench_oltp_rw`** (`oltp_read_write`, `8` threads, `15–20 s`), **`E2_sysbench_oltp_ro`** (`oltp_read_only`, `8` threads, `12 s`), **`E3_sysbench_oltp_wo`** (`oltp_write_only`, `8` threads, `12 s`), and **`E4_sysbench_point_select`** (`oltp_point_select`, `16` threads, `12 s`).

- **Critical `40001` & Async `55000` Handling:** Unlike MySQL runs using `--mysql-ignore-errors=all`, stock `sysbench --db-driver=pgsql` lacks `SQLSTATE 40001` retry loops (`1,715` errors alongside `2,067` commits on CockroachDB `E`, vs `1` error on YugabyteDB `READ COMMITTED` `115.72 TPS`).
  On unpatched `yt-cluster*`, `sysbench` `SAVEPOINT` rollbacks triggered `SQLSTATE 0A000` on `E` and sync `E3` (`28.45 TPS` async `E3` after isolated `prep_sb()` avoided `55000` `recon` locks).
  Point-select (`E4`) peaked at **`137,984.61 TPS`** (`0.12 ms` avg) on `pg18-logical` and **`134,188.19 TPS`** on `pg19-async-streaming` vs `9,731–15,496 TPS` on distributed engines.

### 3.3 WAN Latency Injection (`F_wan_netem_10ms / 25ms / 50ms`)

Linux `tc qdisc netem` emulates WAN RTT (`~20`, `~50`, and `~100 ms`) inside peer network namespaces.
Deterministic cleanup runs `tc qdisc del dev eth0 root`.
In YT Cluster `r_wan`, targeting a non-Leader node `wn` prevents Leader-affinity bypass:

```bash
docker run --rm --network container:<peer> --cap-add NET_ADMIN \
  multi-db-pgbench-sysbench:latest tc qdisc replace dev eth0 root netem delay 25ms
```

Under `50 ms` egress delay (`~100 ms` RTT), `PC/EC` stacks dropped to **`29.23 TPS`** (`pg18-sync`), **`26.44`** (`pg19-sync`), and **`17.69`** (`pg17-sync`).
Distributed and XA engines dropped to **`10.28`** (`citus`), **`7.36`** (`cockroach`), **`3.36`** (`yugabyte`), **`2.63`** (`yt-cluster-async`), and **`1.31 TPS`** (`yt-cluster`).
In contrast, `PA/EL` async stacks held `462.79–837.92 TPS` (`pg18-logical` `837.92`, `pg19-logical` `790.13`).

---

## 4. Why Logarithmic (`log10`) Scales Are Mathematically Mandatory

Across all **397 raw baseline rows**, measurements span **over five orders of magnitude**:
- **Throughput (`TPS`):** `1.31 TPS` (`yt-cluster`, `F_wan_netem_50ms`) to `137,984.61 TPS` (`pg18-logical`, `E4_sysbench_point_select`) — dynamic ratio $R_{\text{TPS}} = 137{,}984.61 / 1.31 \approx 105{,}332\times$ ($5.02$ decades, and `pgbench` `1.31` to `49,675.45 TPS` spans $4.58$ decades).
- **Latency (`ms`):** `0.120 ms` (`pg18-standalone` `E4` avg) to `13,095.533 ms` (`yt-cluster`, `F_wan_netem_50ms` `p95`, `4,962.905 ms` on `yugabyte`) — dynamic ratio $R_{\text{lat}} = 13{,}095.533 / 0.120 \approx 109{,}129\times$ ($5.04$ decades).

The decade span $D_{\text{decades}}$ and visual distance $\Delta y_{\log}$ between any two engines $(v_1, v_2)$ obey:

$$
D_{\text{decades}} = \log_{10}\!\left(\frac{v_{\max}}{v_{\min}}\right), \qquad \Delta y_{\log} = \log_{10}(v_2) - \log_{10}(v_1) = \log_{10}\!\left(\frac{v_2}{v_1}\right)
$$

On a linear axis scaled to `49,675` or `137,985 TPS`, a `60.05 TPS` sync WAN bar occupies `< 0.05%` pixel height and `1.31 TPS` disappears completely (`0.00095%`).
A `log10` axis maps every `2x` speedup to an identical step ($\log_{10}(2) \approx 0.301$), preserving multiplicative ratios across all decades.

---

## 5. Interactive Dashboard, 14 Logarithmic Charts & Master Traceability Matrix

Explore **23 topologies**, **388 deduplicated baseline rows** (`397` raw, `PG_SCALE=2`), and **405 V5 tuned rows** (`PG_SCALE=20`) in [**Interactive Benchmark Explorer (`dashboard/index.html`)**](../../dashboard/index.html).
It adds a Baseline/Optimized toggle, `log10`/linear axes, presets, and EN/FR UI.
It also includes limit matrices (`L1–L8`, `T11–T18`, `PG 18.6`, `PG 19.0`, `YT`), Popularity tab, and CSV export.

### 5.1 Master Benchmark-to-Chart Traceability Matrix

| Dataset / Runner | Raw CSV (`results/`) | Workloads / Suites | Topologies Covered | Rows |
| :--- | :--- | :--- | :--- | :---: |
| **`bench_pg_v2_runner.sh`** (`v2.2.0`) | `benchmark_summary.csv` | `A`, `B1`, `B2`, `C`, `D`, `E`, `F_25ms` | `10` PG 17 & DistSQL + `pgedge-delta-apply` (`D`) | `70` |
| **`bench_pg_v2_runner.sh`** (`v2.2.0`) | `benchmark_extended_workloads.csv` | `E2`, `E3`, `E4`, `H` | `10` PG 17 & DistSQL | `40` |
| **`bench_pg_v2_runner.sh`** (`v2.2.0`) | `benchmark_wan_sweep.csv` | `F_wan_netem_10ms/25ms/50ms` | `9` replicated PG 17 & DistSQL | `27` |
| **`bench_pg_v2_runner.sh`** (`v2.2.0`) | `benchmark_concurrency_sweep.csv` | `G_conc_c1/c4/c8/c16/c32` | `10` PG 17 & DistSQL | `50` |
| **`bench_pg18_runner.sh`** (`v2.3.0`) | `benchmark_pg18.csv` | All `18` (`15` on `pg18-standalone`, no WAN) | `5` PG 18.6 native (`worker` AIO, `uuidv7()`) | `87` |
| **`bench_pg19_runner.sh`** (`v2.8.0`) | `benchmark_pg19.csv` | All `18` (`15` on `pg19-standalone`, no WAN) | `5` PG 19.0 native (sequence sync, `REPACK`, `WAIT FOR LSN`) | `87` |
| **`bench_yt_runner.sh`** (`v2.4.1`) | `benchmark_yt_cluster.csv` | All `18` (`A`–`H`, `F_wan*`, `G_conc*`) | `yt-cluster` (`cc=half`) & `yt-cluster-async` (`nodes>=0`) | `36` |
| **`bench_pg_optimized_runner.sh`** (`v2.8.0`) | `benchmark_optimized.csv` | All `18` @ `PG_SCALE=20`, `-M prepared`, `5s` warm | All `23` topologies (incl. `cockroach-rc` and `pg19-*`) | `405` |
| **`collect_popularity.py`** + Tests | `project_popularity.csv` + `functional_limits_*.csv` | GitHub API metrics, `L1–L8` / `T11–T18` probes | `22` solutions (`19` GitHub repos), `31` matrix rows | `22` / `31` |

| Artifact (`assets/charts/` & `dashboard/`) | Input CSV(s) | Suites Visualized | Generator Script | Chapter Link |
| :--- | :--- | :--- | :--- | :--- |
| **`chart_01_tps_log_all_suites.png`** | All `7` baseline CSVs (`22` topos) | `A`, `B1`, `C`, `E1`, `H` | `scripts/generate_charts.py` | [Ch. 06](06_empirical_test_and_benchmark_results.md) |
| **`chart_02_latency_log_all_suites.png`** | All `7` baseline CSVs (`22` topos) | `A`, `B1`, `C`, `E1`, `F_25ms` (`avg`/`p95`) | `scripts/generate_charts.py` | [Ch. 06](06_empirical_test_and_benchmark_results.md) |
| **`chart_03_concurrency_sweep_log.png`** | `summary`+`conc`+`pg18`+`pg19`+`yt` | `G_conc_c1`, `c4`, `c8`, `c16`, `c32` | `scripts/generate_charts.py` | [Ch. 09 §5](#chart-03--concurrency-scalability-sweep-g_conc_c1c32-log10) |
| **`chart_04_wan_netem_sweep_log.png`** | `summary`+`wan`+`pg18`+`pg19`+`yt` | `0ms` (`A`), `10ms`, `25ms`, `50ms` | `scripts/generate_charts.py` | [Ch. 06](06_empirical_test_and_benchmark_results.md) |
| **`chart_05_sysbench_profile_log.png`** | `summary`+`ext`+`pg18`+`pg19`+`yt` | `E_rw`, `E2_ro`, `E3_wo`, `E4_pt` | `scripts/generate_charts.py` | [Ch. 09 §5](#chart-05--sysbench-workload-profile-e1e4-log10) |
| **`chart_06_streaming_vs_logical_vs_mm.png`** | All `7` baseline CSVs (`22` topos) | `A`, `C`, `F_wan_netem_25ms` | `scripts/generate_charts.py` | [Ch. 10](10_streaming_vs_logical_vs_multimaster.md) |
| **`chart_07_integrity_vs_throughput.png`** | `summary`+`pg18`+`pg19`+`yt` (`23` bars) | `D_hot_conflict` TPS vs drift | `scripts/generate_charts.py` | [Ch. 06](06_empirical_test_and_benchmark_results.md) |
| **`chart_08_popularity_stars_forks_log.png`** | `project_popularity.csv` (`19` repos) | Stars, forks, commits vs role | `scripts/generate_charts_v3.py` | [Ch. 11](11_ecosystem_popularity_and_vitality.md) |
| **`chart_09_popularity_commits_activity_log.png`** | `project_popularity.csv` (`19` repos) | 12m commits vs days idle | `scripts/generate_charts_v3.py` | [Ch. 11](11_ecosystem_popularity_and_vitality.md) |
| **`chart_10_pg18_vs_pg17_log.png`** | `summary`+`ext`+`wan` vs `benchmark_pg18.csv` | `A`, `C`, `E`, `E3`, `H`, `F_25ms` | `scripts/generate_charts_v3.py` | [Ch. 12](12_postgresql_18_clustering_and_benchmarks.md) |
| **`chart_11_yt_cluster_vs_multimaster_log.png`** | `yt_cluster`+`pg18`+`pg19`+`summary/ext/wan/conc` | `18/18` (`yt-*` vs `pg18-birep`/`pg19-birep`/`pgedge`/`yb`/`crdb`) | `scripts/generate_charts_v4.py` | [Ch. 06 §7](06_empirical_test_and_benchmark_results.md) · [#18](solutions/yt_cluster_lite.md) |
| **`chart_12_baseline_vs_optimized_log.png`** | `benchmark_optimized.csv` vs `7` baseline CSVs | `A`, `B2`, `D`, `E`, `H`, `F_25ms` (`PG_SCALE=2` vs `20`) | `scripts/generate_charts_v5.py` | [Ch. 13](13_production_tuning_and_realistic_benchmarks.md) · [Ch. 06 §8](06_empirical_test_and_benchmark_results.md) |
| **`chart_13_optimized_all_topologies_log.png`** | `benchmark_optimized.csv` (`405` rows) | `A`, `B1`, `C`, `E1`, `H`, `G_c1..32`, `F_0..50ms` (`23` topos) | `scripts/generate_charts_v5.py` | [Ch. 13](13_production_tuning_and_realistic_benchmarks.md) · [Ch. 06 §8](06_empirical_test_and_benchmark_results.md) |
| **`chart_14_pg19_vs_pg18_vs_pg17_log.png`** | `summary`+`ext`+`wan`+`pg18` vs `benchmark_pg19.csv` | `A`, `C`, `E`, `E3`, `H`, `F_25ms` across PG 17/18/19 | `scripts/generate_charts_v6.py` | [Ch. 15](15_postgresql_19_clustering_and_benchmarks.md) · [#19](solutions/pg19_native_clustering.md) |
| **`dashboard/index.html`** (`dashboard/*.js`) | `7` baseline + `benchmark_optimized.csv` + `5` limit + `popularity` | Dual-dataset `388` + `405` rows / `23` topos + presets | `scripts/build_dashboard.py` | [Ch. 06](06_empirical_test_and_benchmark_results.md) · [Ch. 13](13_production_tuning_and_realistic_benchmarks.md) |

### Chart 01 — Multi-Suite Throughput (`log10` TPS)
![Log10 Throughput Across Core Suites](../../assets/charts/chart_01_tps_log_all_suites.png)
*Compares `A_single_rw`, `B1_disjoint_rw`, `C_multinode_ro`, `E_sysbench_oltp_rw`, and `H_append_only_insert` across all 22 baseline topologies (`24.65` on `yt-cluster` to `49,675.45 TPS` on `pg19-standalone`).*

### Chart 02 — Average & Tail `p95` Latency (`log10` ms)
![Log10 Average and p95 Latency](../../assets/charts/chart_02_latency_log_all_suites.png)
*Reveals the `4+`-decade latency spread from `0.290 ms` (`pg19-standalone` `C`) and `0.388 ms` (`yt-cluster*` `C`) up to `6,551.65 ms` (`yt-cluster` `25 ms` WAN `p95`) and `2,984.07 ms` (`yugabyte`).*

### Chart 03 — Concurrency Scalability Sweep (`G_conc_c1..c32`, `log10`)
![Log10 Concurrency Scalability Sweep](../../assets/charts/chart_03_concurrency_sweep_log.png)
*Real 5-point curves (`c = 1..32`) across 22 topologies: `pgedge` (`827.24`) and `pg18-standalone` (`823.41`) lead at `c = 32`.*
*`cockroach` peaks at `c = 16` (`165.03`), while `yt-cluster` (`23.32`) and `yt-cluster-async` (`17.37 TPS`) remain bounded.*

### Chart 04 — WAN RTT Sensitivity Sweep (`tc netem 0/10/25/50 ms`, `log10`)
![Log10 WAN Latency Sensitivity Sweep](../../assets/charts/chart_04_wan_netem_sweep_log.png)

*Captures the PACELC split across `0/10/25/50 ms`.*
*Async PG stacks (`462.79–837.92 TPS`) stay flat, while sync PG (`17.69–29.23`), Citus (`10.28`), Raft (`3.36–7.36`), and YT (`1.31–2.63 TPS`) decay.*

### Chart 05 — `sysbench` Workload Profile (`E1–E4`, `log10`)
![Log10 Sysbench Workload Profile](../../assets/charts/chart_05_sysbench_profile_log.png)
*Contrasts all 22 topologies on `E1–E4`: native PG (`1,235–2,007` `E2`, `91.7k–138.0k` `E4`) vs distributed SQL (`9.7k–15.5k` `E4`) vs `yt-cluster*` (`28.45` `E3` async and `107.9k`/`125.3k TPS` `E4`).*

### Chart 06 — Streaming vs Native Logical vs Multi-Master (`log10`)

![Log10 Streaming vs Logical vs Multi-Master](../../assets/charts/chart_06_streaming_vs_logical_vs_mm.png)

*Contrasts 22 topologies across Chapter 10 tiers from PG 17, PG 18.6 (`814.63` `birep`), and PG 19.0 (`783.78`) to YT 1.21.23 and Raft.*

### Chart 07 — Data Integrity vs Throughput (Suite D Hot-Row Contention)
![Suite D Integrity vs Throughput](../../assets/charts/chart_07_integrity_vs_throughput.png)
*Exposes Lost Update drift (`-366,798` `bucardo`, `-247,809` `pgedge` LWW, `-107,336` `pg-birep`, `-95,197` `pg19-birep`, `-94,889` `pg18-birep`).*
*Shows **`0` drift** on `pgedge-delta-apply` (`2,050.63`), YT (`50.69`/`50.90`), streaming, logical, Citus, YugabyteDB, and CockroachDB.*

---

## 6. V3, V4, V5 & V6 Extensions: Ecosystem (`chart_08`–`09`), PG 18.6 (`chart_10`), YT (`chart_11`), Production Tuning (`chart_12`–`13`) & PG 19 (`chart_14`)

![Ecosystem Popularity Stars and Forks Log10](../../assets/charts/chart_08_popularity_stars_forks_log.png)

![Ecosystem Commits and Maintenance Vitality Log10](../../assets/charts/chart_09_popularity_commits_activity_log.png)

![PostgreSQL 18.6 vs PostgreSQL 17.11 Head-to-Head Log10](../../assets/charts/chart_10_pg18_vs_pg17_log.png)

![YT Cluster vs Active-Active Multi-Master and Raft Log10](../../assets/charts/chart_11_yt_cluster_vs_multimaster_log.png)

![Log10 Baseline vs Production-Tuned Throughput](../../assets/charts/chart_12_baseline_vs_optimized_log.png)

![Log10 Production-Tuned Panorama Across All 23 Topologies](../../assets/charts/chart_13_optimized_all_topologies_log.png)

![PostgreSQL 19.0 vs PG 18.6 vs PG 17.11 Log10](../../assets/charts/chart_14_pg19_vs_pg18_vs_pg17_log.png)

- **Ecosystem Vitality (`chart_08`–`09`, [Ch. 11](11_ecosystem_popularity_and_vitality.md)):** Live GitHub telemetry (`22` entries / `19` public repos spanning `3+` decades) separates core `Tier A/S` platforms (`postgres`, `cockroachdb`, `yugabytedb`, `citus`, `patroni`) from young `Tier C` tools like `DBinvent/yt-cluster-lite` (`15` stars, `0` forks, `60` commits, `2` contributors).
- **PG 18.6 & PG 19.0 Generational Shift (`chart_10`, `chart_14`, [Ch. 12](12_postgresql_18_clustering_and_benchmarks.md), [Ch. 15](15_postgresql_19_clustering_and_benchmarks.md)):** `87` PG 18.6 rows plus `87` PG 19.0 rows quantify AIO `worker`, `uuidv7()`, native sequence sync, `REPACK (CONCURRENTLY)`, and `WAIT FOR LSN` (`pg18-logical` `H=3,635.17`, `pg19-standalone` `C=49,675.45 TPS`).
- **YT Cluster Sync/Async vs Multi-Master (`chart_11`, [Ch. 06 §7](06_empirical_test_and_benchmark_results.md)):** `36` sequential rows (`18` `cc=half` + `18` `nodes>=0`) show YT's `2.0x–2.5x` WAN async speedup (`F_25ms` `2.02->5.08`, `F_50ms` `1.31->2.63 TPS`) with `0` drift.
  Native `E4` hits `125,262.95 TPS` while `ytserv` WAN RTT drops to `1.31–10.18 TPS`.
- **V5 Production-Tuned Realistic Scale (`chart_12`–`13`, [Ch. 13](13_production_tuning_and_realistic_benchmarks.md)):** `405` sequential rows (`v2.8.0`, `PG_SCALE=20`, `sysbench 4x25k`, `-M prepared`, `5s` warm-up, `fsync=on`) compare all `23` topologies.
  `pg18-birep` hits `3,953.26 TPS` (`G_c32`), `pg19-logical` `3,855.53` (`G_c32`), `pgedge` `2,293.45` (`D`, `0` drift), `cockroach` `352.47` (`A`), `cockroach-rc` `153.76` (`E`, `0` retries), and `yt-cluster-async` `116,207.43 TPS` (`E4`).
