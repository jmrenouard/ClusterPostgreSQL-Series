# 06 — Empirical Test and Benchmark Results

**Series:** PostgreSQL Multi-Master & Active-Active Architectures  
**Author:** Jean-Marie Renouard (`jmrenouard`) — [LightPath](https://www.lightpath.fr)  
**License:** MIT License

---

## 1. Executed Test Configuration & Dataset Parity

All benchmarks ran sequentially on a 20-vCPU, 16.4 GiB WSL2 Docker host.
An isolated `bench_client` container (`multi-db-pgbench-sysbench:latest`) attached directly to each cluster bridge network.
Every topology ran at **`PG_SCALE = 2`** (`200,000` `pgbench_accounts`, `20` `pgbench_tellers`, `2` `pgbench_branches`) after warm-up.
Each used a standard surrogate PK on `pgbench_history` (stepped `BIGINT` on `pg-birep`/`bucardo`, `snowflake.nextval()` on `pgedge`, composite `PRIMARY KEY(aid, hid)` on `citus`, `unique_rowid()` on `cockroach`, `BIGSERIAL` elsewhere).

*Methodological note:* Chapter 05 defines `PG_BENCH_SCALE=10` as an initial target.
Instead, the live matrix used `PG_SCALE=2` so all eight topologies (including CockroachDB and Bucardo) initialized cleanly without host RAM throttling.

---

## 2. Core Throughput & Latency Results (Suites A, B1, B2, C)

The table below lists verbatim metrics from `results/benchmark_summary.csv`.
It covers `pgbench` Single-Node RW (`Suite A`, `8` clients, `20 s`), Disjoint RW (`Suite B1`, `2x4`), Overlap RW (`Suite B2`, `2x4`), and Select-Only (`Suite C`, `16` clients, `20 s`).

| Topology | Suite A TPS (`avg ms`) | Suite B1 Disjoint TPS (`avg ms`) | Suite B2 Overlap TPS (`avg ms`) | B2 Retries (`40001`) | B2 Balance Drift | Suite C RO TPS (`avg ms`) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **#15 `pg17-standalone`** | `788.23` (`10.13`) | `877.26` (`9.10`) | `770.22` (`10.37`) | `0` | `0` | **`40,865.51`** (`0.356`) |
| **#15 `pg17-async-streaming`** | `542.93` (`14.72`) | `546.05` (`14.62`) | `546.39` (`14.62`) | `0` | `0` | `38,179.27` (`0.398`) |
| **#15 `pg17-sync-streaming`** | `482.52` (`16.56`) | `515.60` (`15.49`) | `489.56` (`16.32`) | `0` | `0` | `34,744.97` (`0.436`) |
| **#16 `pg17-logical`** | `687.72` (`11.62`) | `520.57` (`15.34`) | `546.61` (`14.62`) | `0` | `0` | `35,414.57` (`0.425`) |
| **#1 `pg-birep`** | `695.30` (`11.49`) | `903.34` (`8.84`) | `1,004.79` (`7.95`) | `0` | **`+44,992` (Diverged)** | `36,037.71` (`0.420`) |
| **#2 `pgedge` (Spock 5)** | `665.73` (`12.00`) | `907.42` (`8.80`) | `1,017.54` (`7.85`) | `0` | **`-41,154` (Lost)** | `40,672.59` (`0.372`) |
| **#9 `bucardo`** | `642.69` (`12.43`) | `816.62` (`9.78`) | `991.07` (`8.06`) | `0` | **`-308,387` (Lost)** | `39,647.01` (`0.383`) |
| **#7 `citus`** | `292.14` (`27.35`) | `279.05` (`28.63`) | `285.81` (`27.96`) | `0` | `0` | `15,924.95` (`0.978`) |
| **#5 `yugabyte`** | `172.04` (`46.42`) | `168.20` (`47.51`) | `154.98` (`51.52`) | `0` | `0` | `11,582.07` (`1.373`) |
| **#6 `cockroach`** | `145.25` (`54.91`) | `143.35` (`55.72`) | `139.50` (`56.81`) | `148` | `0` | `9,187.31` (`1.715`) |

*Catalog ID disambiguation: `#16` (`T3`) designates `pg17-logical` (legacy `results/functional_limits_matrix.csv` tags it `#14 Baseline`), whereas `#14` is reserved for Legacy Trigger Systems (`Slony-I / Londiste / RubyRep`).*

### Key Insights from Suites A–C

1. **Synchronous WAL Penalty (`#15`):** Enabling `synchronous_commit=on` against one local standby cuts `pg17-standalone` RW throughput by **`38.8%`** (`788.23 -> 482.52 TPS`).
  It also raises `p95` latency (`24.45 -> 42.65 ms`), showing the `fsync` + network floor.
2. **Disjoint Partitioning vs Overlap (`B1` vs `B2`):** Under strict disjoint key ranges (`B1`), `pg-birep` (`903.34 TPS`), `pgedge` (`907.42 TPS`), and `bucardo` (`816.62 TPS`) achieved **zero balance drift** (`0`).
  Once multi-node runs touched overlapping accounts (`B2`), raw TPS rose (`1,004.79` / `1,017.54` / `991.07 TPS`) because async writers skipped locks.
  That corrupted balances by `+44,992`, `-41,154`, and `-308,387` units!
  Notably, `pg-birep` did not even converge (`node1: 678,983` vs `node2: 593,871` vs expected `633,991`).
3. **Read-Only Scaling (`Suite C`):** Native PostgreSQL heap engines sustained `34,745–40,866 TPS` at `<= 0.44 ms` average latency (`16` clients).
  Coordinator/LSM engines traded raw point-lookup speed for distributed routing: Citus (`15,924.95 TPS`), YugabyteDB (`11,582.07 TPS`), and CockroachDB (`9,187.31 TPS`).
4. **Wait-on-Conflict vs Optimistic `SERIALIZABLE`:** YugabyteDB (`READ COMMITTED`) ran Suites A–C with **`0` `40001` retries**, beating CockroachDB (`SERIALIZABLE`) by **`1.2x`** on Suite A (`172.04` vs `145.25 TPS`).
  CockroachDB logged `167` (`A`), `240` (`B1`), and `148` (`B2`) serialization retries (`p95 = 203.45 ms` in Suite A).

---

## 3. Suite D — Hot-Row Contention & `spock.delta_apply` Validation

Suite D (`15 s`, `8` total clients targeting `50` hot accounts `aid = 1..50` with `abalance = abalance + delta`) empirically isolates **non-commutative Lost Updates** versus CRDTs and consensus serialization:

| Topology | TPS | `lat_avg_ms` (`p95`) | Expected `SUM(delta)` | Observed `SUM(abalance)` | `balance_drift` | Convergence Verdict |
| :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| **`pg17-standalone`** | `2,500.76` | `3.18` (`4.65`) | `1,880,824` | `1,880,824` | `0` | `PASS_SINGLE_PRIMARY` |
| **`pg17-async-streaming`** | `2,122.43` | `3.75` (`5.81`) | `1,607,298` | `1,607,298` | `0` | `PASS_SINGLE_PRIMARY` |
| **`pg17-sync-streaming`** | `1,274.59` | `6.26` (`9.66`) | `960,772` | `960,772` | `0` | `PASS_SINGLE_PRIMARY` |
| **`pg17-logical`** | `2,339.61` | `3.39` (`5.11`) | `1,772,514` | `1,772,514` | `0` | `PASS_SINGLE_PRIMARY` |
| **`pg-birep`** | `1,942.68` | `4.10` (`6.16`) | `1,467,452` | `n1: 1,360,116 / n2: 1,360,097` | **`-107,336`** | **`EXPECTED_LIMITATION_DIVERGED`** |
| **`pgedge` (Default LWW)** | `1,989.65` | `4.00` (`6.05`) | `1,507,909` | `1,260,100` (all 3) | **`-247,809`** | **`EXPECTED_LIMITATION_LOST_UPDATE`** |
| **`pgedge-delta-apply`** | **`2,050.63`** | `3.88` (`5.71`) | `1,557,577` | `1,557,577` (all 3) | **`0`** | **`PASS_CONVERGED` (CRDT)** |
| **`bucardo`** | `982.18` | `8.14` (`17.52`) | `747,939` | `381,141` (both) | **`-366,798`** | **`EXPECTED_LIMITATION_LOST_UPDATE`** |
| **`citus`** | `1,381.76` | `5.78` (`8.78`) | `1,052,350` | `1,052,350` | `0` | `PASS_CONVERGED` |
| **`yugabyte`** | `741.05` | `10.78` (`16.92`) | `558,845` | `558,845` | `0` | `PASS_CONVERGED` |
| **`cockroach`** | `371.27` | `21.50` (`44.71`) | `279,485` | `279,485` | `0` | `PASS_CONVERGED` |

This experiment yields a definitive architectural result:
- **Silent Corruption Under Async LWW:** `pgedge` LWW looked fast among async LWW peers (`1,989.65 TPS`), yet silently discarded **`16.4%`** (`-247,809`) of committed credits.
  `bucardo` lost **`49.0%`** (`-366,798`) of committed money!
  `pg-birep` diverged even between its two nodes (`-107,336` on `node1`, `-107,355` on `node2`).
- **CRDT Delta-Apply Proof:** Enabling `ALTER TABLE pgbench_accounts ALTER COLUMN abalance SET (log_old_value=true, delta_apply_function=spock.delta_apply)` preserved **`2,050.63 TPS`** on 3 writers with **`0` balance drift**.
  That delivers `2.8x` YugabyteDB throughput and `5.5x` CockroachDB while remaining `PA/EL`.

---

## 4. Suite E (`sysbench` OLTP) & Suite F (WAN `tc netem 25ms`)

To avoid single-benchmark bias (`pgbench`) and sub-millisecond Docker loopback illusions, Suites E (`sysbench oltp_read_write`, `4` tables x `10,000` rows, `8` threads, `20 s`) and F (`tc qdisc replace dev eth0 root netem delay 25ms` on peer/standby/worker/voter containers, `~50 ms` effective RTT) stress multi-statement queries and real WAN physics:

| Topology | Suite E `sysbench` TPS | Suite E QPS (`p95 ms`) | Suite E `tx_failed` | Suite A Local TPS | Suite F `netem 25ms` TPS (`p95 ms`) | WAN Drop |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **`pg17-standalone`** | `1,064.38` | `21,380.22` (`8.90`) | `103` | `788.23` | N/A | N/A |
| **`pg17-async-streaming`** | `849.55` | `17,060.14` (`11.87`) | `77` | `542.93` | **`567.81`** (`35.27`) | `+4.6%` |
| **`pg17-sync-streaming`** | `663.82` | `13,349.30` (`17.63`) | `81` | `482.52` | **`60.05`** (`330.72`) | **`-87.6%`** |
| **`pg17-logical`** | `858.97` | `17,239.60` (`10.65`) | `67` | `687.72` | **`755.98`** (`26.20`) | `+9.9%` |
| **`pg-birep`** | `882.73` | `17,724.83` (`12.08`) | `78` | `695.30` | **`617.50`** (`32.14`) | `-11.2%` |
| **`pgedge` (Spock 5)** | `961.57` | `19,304.29` (`10.09`) | `81` | `665.73` | **`713.82`** (`26.80`) | `+7.2%` |
| **`bucardo`** | `874.65` | `17,548.76` (`11.45`) | `62` | `642.69` | **`514.83`** (`43.33`) | `-19.9%` |
| **`citus`** | `72.58` | `1,456.92` (`132.49`) | `6` (of `1,466`; `1,460` comm.) | `292.14` | **`18.84`** (`863.51`) | **`-93.6%`** |
| **`yugabyte`** | `115.72` | `2,315.19` (`90.78`) | **`1`** (of `2,326`; `2,325` comm.) | `172.04` | **`6.85`** (`2,984.07`) | **`-96.0%`** |
| **`cockroach`** | `102.99` | `3,677.03` (`204.11`) | **`1,715`** (of `3,782`; `2,067` comm.) | `145.25` | **`21.24`** (`2,078.04`) | **`-85.4%`** |

### Two Critical Production Realities Exposed by Suites E & F

1. **Client Drivers Without Retry Loops Collapse Under `SERIALIZABLE` (`Suite E`):** `pgbench --max-tries=100` masked CockroachDB `40001` aborts in Suites A–B2.
  By contrast, stock `sysbench` lacks `40001` retries and suffered **`1,715` errors alongside `2,067` commits (`45.3%` exposure)** at `204.11 ms` `p95`.
  Meanwhile, YugabyteDB's `READ COMMITTED` Wait-on-Conflict sustained **`1` ignored error** (`115.72 TPS`, `2,325` commits).
2. **PACELC `EC` Tax Over WAN (`Suite F`):** Adding `25 ms` one-way delay (`~50 ms` RTT) onto peer nodes crushed synchronous consensus engines.
  Measured drops match Chapter 02's latency equation:
   - `pg17-sync-streaming` collapsed by `-87.6%` (`60.05 TPS`, `avg = 132.38 ms`).
   - `citus` collapsed by `-93.6%` (`18.84 TPS`, `avg = 420.52 ms`) as multi-shard TPC-B statements paid cross-worker RTTs and 2PC overhead.
   - `yugabyte` (`6.85 TPS`, `avg = 1,131.76 ms`, `p95 = 2,984.07 ms`) and `cockroach` (`21.24 TPS`, `avg = 372.83 ms`, `25` retries) dropped `-96.0%` and `-85.4%` because each TPC-B transaction touched multiple non-colocated tablets/ranges (`accounts`, `tellers`, `branches`, `history`), paying repeated `2 * RTT` distributed commit trips.
   - Asynchronous `PA/EL` systems (`pg17-logical` `755.98 TPS`, `pgedge` `713.82 TPS`, `pg-birep` `617.50 TPS`, `bucardo` `514.83 TPS`) committed locally without waiting for WAN round-trips.

---

## 5. Extended V2 Sweeps (`E2–E4`, `H`, WAN `10/25/50 ms`, `c=1..32`) & Log10 Charts

Expanded 10-topology sweeps (`187` rows total) confirm those trends.
See [Chapter 09](09_benchmarks_methodology_and_charts.md) for methodology, [Chapter 10](10_streaming_vs_logical_vs_multimaster.md) for tiers, and [**`dashboard/index.html`**](../../dashboard/index.html) to explore:

- **`sysbench` `E2–E4` & `H`:** Native PG reached `1,235–1,723` (`E2`), `927–2,167` (`E3`, `pg17-sync` `926.85`), and `91.7k–120.5k TPS` (`E4`) vs distributed `66–650` (`E2`), `344–612` (`E3`), `9.7k–15.5k` (`E4`).
  Append-only `H` hit `3,345` (`standalone`), `3,098` (`yugabyte`), and `2,257` (`pg-birep`).
- **WAN (`10 -> 25 -> 50 ms`):** Async stayed flat (`pg17-async` `541->568->463`, `pgedge` `766->714->642`, `bucardo` `657->515->684`) while `PC/EC` fell steeply (`pg17-sync` `122.2->60.1->17.7`, `citus` `43.9->18.8->10.3`, `cockroach` `40.8->21.2->7.4`, `yugabyte` `16.1->6.9->3.4 TPS`, `p95=4,963 ms`).
- **Concurrency (`c=1..32`):** `standalone` scaled `408->783`, while `pg17-sync` peaked at `c=8` (`410.5`, `295.5` at `c=32`).
  `cockroach` peaked at `c=16` (`165.0`) then fell to `127.7` (`300` retries, `p95=1,203 ms`) at `c=32`.

![Log10 Throughput All Suites](../../assets/charts/chart_01_tps_log_all_suites.png)
![Log10 Latency All Suites](../../assets/charts/chart_02_latency_log_all_suites.png)
![Log10 WAN Netem Sweep](../../assets/charts/chart_04_wan_netem_sweep_log.png)
![Integrity vs Throughput](../../assets/charts/chart_07_integrity_vs_throughput.png)

---

## 6. V3 Extension: PostgreSQL 18.6 Benchmarks & Ecosystem Vitality

- **PostgreSQL 18.6 Head-to-Head ([Ch. 12](12_postgresql_18_clustering_and_benchmarks.md)):** An additional **87 sequential rows** across all 5 native PG 18.6 stacks ([`results/benchmark_pg18.csv`](../../results/benchmark_pg18.csv), [`results/functional_limits_pg18.csv`](../../results/functional_limits_pg18.csv)) quantify AIO (`-18.5%` cold scan), default `data_checksums=on`, `substream=p`, and `uuidv7()`.
  In `H_append_only`, `pg18-birep` hit **`1,988.61 TPS`** (`1.33x` vs `pg18-sync-streaming` `1,499.93`) and `pg18-logical` **`3,635.17 TPS`** (`+22.3%` vs PG 17 `2,971.58`).
  `pg18-sync-streaming` gained `+5.4%` on `A` (`508.40`) and `+25.6%` on `E3` (`1,163.78`), while `T11` hit **`85,858 rows/s`** (`pg18-logical`) and **`80,729 rows/s`** (`pg18-async-streaming`).
- **Ecosystem Vitality & V3 Log10 Charts ([Ch. 11](11_ecosystem_popularity_and_vitality.md)):** Pair empirical throughput with live GitHub engineering cadence (`22` rows) in [`chart_08_popularity_stars_forks_log.png`](../../assets/charts/chart_08_popularity_stars_forks_log.png), [`chart_09_popularity_commits_activity_log.png`](../../assets/charts/chart_09_popularity_commits_activity_log.png), and [`chart_10_pg18_vs_pg17_log.png`](../../assets/charts/chart_10_pg18_vs_pg17_log.png).

---

## 7. V4 Extension: YT Cluster 1.21.23 (`cc=half` & `cc=nodes>=0`) vs Multi-Master & Raft (18/18 Suites)

Completed empirical coverage in [`results/benchmark_yt_cluster.csv`](../../results/benchmark_yt_cluster.csv) adds `36` rows (`18` `yt-cluster` + `18` `yt-cluster-async` on `dbinvent/yt:1.21.23`, PG 18.7, [Solution #18](solutions/yt_cluster_lite.md)).
This enables an 18-suite comparison against `pg18-birep`, `pgedge` (LWW), `yugabyte`, and `cockroach`:

| Topology (`PG_SCALE=2`) | `A` RW (`c=8`) | `B1` Disjoint | `B2` Overlap (`Drift`) | `D` Hot 50 (`Drift`) | `C` RO (`c=16`) | `E1` SB RW | `E3` SB WO | `E4` Point Sel | `H` Append `uuidv7()` | WAN `10->25->50ms` | `G` `c=1->4->32` |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`yt-cluster`** (`cc=half`) | `24.65` | `49.87` | `32.36` (`0`) | `50.69` (`0`) | `39,071.39` | `N/A (lim)` | `N/A (lim)` | `107,903.42` | `58.07` | `4.68->2.02->1.31` | `30.47->27.01->23.32` |
| **`yt-cluster-async`** (`nodes>=0`) | **`25.67`** | **`52.25`** | **`39.19`** (`0`) | **`50.90`** (`0`) | `39,024.70` | `N/A (lim)` | **`28.45`** | **`125,262.95`** | **`58.16`** | `10.18->5.08->2.63` | `31.14->27.32->17.37` |
| **`pg18-birep`** (`origin=none`) | `841.13` | `984.19` | `1,244.22` (`25,929`) | `2,002.11` (**`-94,889`**) | `46,349.54` | `1,076.80` | `2,009.80` | `135,820.26` | `1,988.61` | `756.30->814.63->778.97` | `370.88->668.25->785.37` |
| **`pgedge`** (`Spock LWW`) | `665.73` | `907.42` | `1,017.54` (`-41,154`) | `1,989.65` (**`-247,809`**) | `40,672.59` | `961.57` | `1,626.68` | `120,460.48` | `2,084.29` | `765.71->713.82->641.94` | `368.05->762.83->827.24` |
| **`yugabyte`** (`DocDB Raft`) | `172.04` | `168.20` | `154.98` (`0`) | `741.05` (`0`) | `11,582.07` | `115.72` | `381.18` | `12,080.84` | **`3,098.21`** | `16.05->6.85->3.36` | `83.08->174.11->102.56` |
| **`cockroach`** (`Pebble Raft`) | `145.25` | `143.35` | `139.50` (`0`) | `371.27` (`0`) | `9,187.31` | `102.99` | `343.83` | `9,731.32` | `654.63` | `40.76->21.24->7.36` | `75.12->150.01->127.66` |

![YT Cluster vs Active-Active Multi-Master and Raft Log10](../../assets/charts/chart_11_yt_cluster_vs_multimaster_log.png)

### Four Empirical Takeaways for YT Cluster
1. **Sync vs Async Within YT Cluster:** Switching from `cc=half` to `cc=nodes>=0` speeds WAN writes **`2.0x` to `2.5x`** (`10ms: 4.68->10.18`, `25ms: 2.02->5.08`, `50ms: 1.31->2.63 TPS`) and enables `E3` (`28.45 TPS`) with **`0` drift**.
  Trade-offs include retry churn (`B2`: `341` vs `261`, `G_c32`: `44` vs `97`) and `RPO > 0` async exposure.
2. **Reads Match Native PG (`125.3k` `E4`), Writes Trail Raft on LAN:** Native local reads hit **`125,262.95 TPS`** (`E4`, `12.9x` CockroachDB) and `39,071.39 TPS` (`C`).
  Trigger + Rust `ytserv` checkin caps `yt-cluster` (`cc=half`) below CockroachDB on `A` (`24.65` vs `145.25 TPS`) and `14.6x` below YugabyteDB on `D` (`50.69` vs `741.05`).
  Still, YT keeps `0` drift unlike `pg18-birep` (`-94,889`) or `pgedge` LWW (`-247,809`).
3. **WAN `ytserv` Leader Affinity & `sysbench` `E1`/`E3` Limits (`0A000` / `55409`):** At `10/25/50ms` WAN, `yt-cluster` drops `4.68 -> 2.02 -> 1.31 TPS` while `yt-cluster-async` hits `10.18 -> 5.08 -> 2.63 TPS`.
  Multi-statement `E1` hits `SQLSTATE 0A000` (`SAVEPOINT` unsupported), whereas `E3` reaches **`28.45 TPS`** (`0` drift) under `cc=nodes>=0`.
4. **Full 22-Topology Visual Traceability:** All 22 baseline topologies (`397` raw / `388` deduplicated rows) render across [`chart_01`](../../assets/charts/chart_01_tps_log_all_suites.png)–[`chart_07`](../../assets/charts/chart_07_integrity_vs_throughput.png) (`PG17` + `PG18` + `PG19` + `YT`).
  Interactive filtering uses presets in [`dashboard/index.html`](../../dashboard/index.html) with CSV lineage in [Chapter 09](09_benchmarks_methodology_and_charts.md).

---

## 8. V5 Production-Tuned Benchmark Summary (`PG_SCALE=20`, `v2.8.0`, `405` Rows)

In `env/multi-db-docker-env` **`v2.8.0`**, [`scripts/bench_pg_optimized_runner.sh`](https://github.com/jmrenouard/multi-db-docker-env) re-ran all suites under **durable production tunings** (`fsync=on`, `PG_SCALE=20` = `2M` accounts, `sysbench` `4x25k`, `pgbench -M prepared --max-tries=200`, `WARMUP_S=5`, `fillfactor=90`, `wal_compression=lz4`, PG 18/19/YT `io_method=worker`, Spock `delta_apply`, Citus `15.0` 1-shard colocation, Yugabyte `2026.1.3.3` `RC` + `CACHE 1000` + HAProxy `:15470`, CockroachDB `v26.4.3` HAProxy `:15480` + `cockroach-rc` `root` `PGOPTIONS` (`READ COMMITTED`), YT `1.21.23` `YT_MAX_PREPARED=300` + Leader affinity + Lua `55409` hook), adding **405 rows** across **23 topologies** in [`results/benchmark_optimized.csv`](../../results/benchmark_optimized.csv) ([archived v2.6.1 log](../../results/logs/benchmark-optimized.log), [v2.8.0 `pg19-birep` log](../../results/logs_optimized/pg19-birep.log), [`pg19-standalone`](../../results/logs_optimized/pg19-standalone.log), [`yt-cluster` log](../../results/logs_optimized/yt-cluster.log)).
Complete tables live in [**Chapter 13 — Production Tuning & Realistic Scale Benchmarks**](13_production_tuning_and_realistic_benchmarks.md).

![Log10 Baseline vs Production-Tuned Throughput](../../assets/charts/chart_12_baseline_vs_optimized_log.png)
![Log10 Production-Tuned Panorama Across All 23 Topologies](../../assets/charts/chart_13_optimized_all_topologies_log.png)

| Representative Metric (`PG_SCALE=2 -> 20`) | Baseline (`Scale=2`) | Tuned (`Scale=20`) | Speedup & Key Engineering Driver |
| :--- | :---: | :---: | :--- |
| **`pgedge`** (`A_single_rw` / `D_hot_conflict`) | `665.73` / `1989.65` (`-247809`) | **`1784.63`** / **`2293.45`** (**`0` drift**) | **`2.68x`** (`A`), **`0` drift** using `spock.delta_apply` vs `pg18-birep` (`-123160`) |
| **`pg18-birep`** / **`pg-birep`** (`G_conc_c32`) | `785.37` / `809.27` | **`3953.26`** / **`1680.20`** | **`5.03x`** / **`2.08x`** (`-M prepared` + `fillfactor=90` + `lz4` WAL) |
| **`pg18-sync-streaming`** (`F_25ms` WAN / `c=32`) | `51.72` (`p95 400.47ms`) / `401.99` | **`184.56`** (`p95 71.59ms`) / **`1767.30`** | **`3.57x`** WAN (`p95` `5.6x` faster), **`4.40x`** (`G_conc_c32`) |
| **`pg19-logical`** / **`pg19-birep`** (`A` / `c=32`) | `776.64` / `752.48` | **`1607.88`** / **`1699.28`** (`3855.53` / `3345.89`) | **`2.07x`** / **`2.26x`** (`A`), PG 19 AIO + `lz4` WAL |
| **`citus` `15.0`** (`A_single_rw` / `G_c32` / `E_sb`) | `292.14` / `313.46` / `72.58` | **`449.05`** / **`1059.54`** / `69.67` | **`1.54x`** / **`3.38x`** (1-shard colocation, `4x25k` `sb` scan) |
| **`yugabyte`** (`A_single_rw` / `G_c32` / `H_app`) | `172.04` / `102.56` / `3098.21` | **`296.80`** / **`566.21`** / **`3117.98`** | **`1.73x`** (`A`), **`5.52x`** (`G_c32`), `RC + CACHE 1000 + :15470` |
| **`cockroach` `v26.4.3`** (`A_single_rw` / `G_c32`) | `145.25` (`v24.3`) / `127.66` | **`352.47`** (`rt=0`) / **`459.20`** | **`2.43x`** (`p95 203.45->50.21ms`), **`3.60x`** using HAProxy `:15480` |
| **`cockroach-rc`** (`E_sysbench_rw` vs CRDB) | `102.99` (`fl=1715`) / `115.25` (`rt=834`) | **`153.76`** (`fl=0, rt=0`, `p95 82.96ms`) | **`1.49x`** vs base, **`1.33x`** vs `v26.4.3` Serializable (`0` `40001` retries) |
| **`yt-cluster`** / **`-async`** (`A` / `E4` / `H`) | `24.65` / `125262.95` / `58.16` | **`27.74`** / **`116207.43`** / **`58.17`** | **`1.13x`** (`yt` `A`), `0.14ms` avg / `0.32ms` `p95` (`E4`) |

### Key Takeaways from the `PG_SCALE=20` Campaign
1. **Prepared + HOT + `lz4` Dominate Native PG:** Removing parse overhead and enabling HOT lifts PG 17–19 async/logical/single + Spock `A` to `1343.46–1912.36 TPS` (`2.1x–2.7x`).
  Concurrency `c=32` hits `1680.20–3953.26 TPS` despite a `10x` larger dataset (`2M` accounts).
2. **`delta_apply` Fixes Async Arithmetic While LWW Still Breaks:** At `2293.45 TPS` on `D_hot_conflict`, `pgedge` holds **`0` drift** (`B2` and `D`).
  By contrast, `pg-birep` (`-108117`), `pg18-birep` (`-123160`), `pg19-birep` (`-103725`), and `bucardo` (`-345485`) lose hot increments.
3. **HAProxy + RC Unlock Distributed SQL (`1.5x–5.5x`), Except Heavy `4x25k` Scans:** CockroachDB `v26.4.3` + `cockroach-rc` clear write `40001` aborts in `sysbench` (`rt=0`).
  Larger `2.5x` `sysbench` tables (`100k` rows) keep range scans bounded on `citus` (`69.67 TPS`) and `yugabyte` (`71.80 TPS`).
4. **Full Dual-Dataset Lineage (`802` Total Raw Rows):** Compare Baseline (`397` raw / `388` dedup across `22` topologies) vs Tuned (`405` rows across `23` topologies) interactively in [**`dashboard/index.html`**](../../dashboard/index.html) and inspect all recipes in [**Chapter 13**](13_production_tuning_and_realistic_benchmarks.md) and [**Chapter 09**](09_benchmarks_methodology_and_charts.md).

---

## 9. V6 Extension: PostgreSQL 19.0 Benchmarks ([Ch. 15](15_postgresql_19_clustering_and_benchmarks.md))

[`results/benchmark_pg19.csv`](../../results/benchmark_pg19.csv) (`87` rows) and [`results/functional_limits_pg19.csv`](../../results/functional_limits_pg19.csv) (`5` rows, [Solution #19](solutions/pg19_native_clustering.md)) add native PostgreSQL 19.0 measurements across all 5 clustering modes (`87` baseline + `87` tuned rows).
Highlights include `pg19-standalone` (`807.12 A` / `49,675.45 C`), `pg19-logical` (`776.64 A`, `FOR ALL SEQUENCES` / `REFRESH SEQUENCES`), `pg19-birep` (`752.48 A`, `-95,197` drift `D`, tuned `3,345.89` `c32`), and `pg19-sync-streaming` (`522.88 A`, `WAIT_FOR_LSN`, online `REPACK (CONCURRENTLY)`).

![PostgreSQL 19.0 vs 18.6 vs 17 Log10](../../assets/charts/chart_14_pg19_vs_pg18_vs_pg17_log.png)
