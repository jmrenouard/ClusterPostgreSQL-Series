# 13 - Production Tuning & Realistic Scale Benchmarks (`PG_SCALE=20`)

**Series:** PostgreSQL Multi-Master & Active-Active | **Author:** Jean-Marie Renouard (`jmrenouard`) - [LightPath](https://www.lightpath.fr) (MIT)  
**Links:** [Version francaise](../fr/13_optimisation_production_et_benchmarks_realistes.md) | [Ch. 06](06_empirical_test_and_benchmark_results.md) | [Ch. 09](09_benchmarks_methodology_and_charts.md) | [Ch. 12](12_postgresql_18_clustering_and_benchmarks.md) | [Ch. 15](15_postgresql_19_clustering_and_benchmarks.md) | [Dashboard](../../dashboard/index.html)

---

## 1. From `PG_SCALE=2` Defaults to Durable Production Tuning (`v2.8.0`)

Baseline V1-V6 campaigns ([Ch. 06](06_empirical_test_and_benchmark_results.md), [Ch. 09](09_benchmarks_methodology_and_charts.md)) tested defaults at `PG_SCALE=2` (`200k` rows), `sysbench` `4x10k`, simple protocol, and `0s` warm-up.
In `env/multi-db-docker-env` **`v2.8.0`** (`scripts/bench_pg_optimized_runner.sh`), all 16 PG Compose stacks apply **durable tunings** (`fsync=on`, `full_page_writes=on`, `RPO=0` on sync/Raft/XA), collecting **405 rows** across **23 topologies** (`3` standalone x `15` + `20` replicated x `18`) in [`results/benchmark_optimized.csv`](../../results/benchmark_optimized.csv) ([archived v2.6.1 log](../../results/logs/benchmark-optimized.log), [v2.8.0 `pg19-birep` log](../../results/logs_optimized/pg19-birep.log), [`pg19-standalone`](../../results/logs_optimized/pg19-standalone.log), [`yt-cluster` log](../../results/logs_optimized/yt-cluster.log)):

- **10x Dataset & 2.5x Sysbench:** `PG_SCALE=20` (`2M` `pgbench_accounts`, `20` branches, `200` tellers) + `sysbench` `4x25k` (`100k` rows) under `15 GiB` RAM caps (`2048m` x3 Citus, `3072m` x3 Yugabyte/Cockroach).
- **Prepared + Warm-Up + HOT:** `pgbench -M prepared --max-tries=200` after `WARMUP_S=5` (`A`-`D`, `F`, `G_conc_c1`), plus `WITH (fillfactor=90)` on `pgbench_{accounts,branches,tellers}` (omitted on Yugabyte DocDB LSM).
- **Retries & HAProxy:** `sysbench` uses `/tmp/sb_wrap.lua` (`sql_error_ignorable` for `55409`/`40001`/`40P01` + `ROLLBACK`).
  YugabyteDB (`:15470`) and CockroachDB `v26.4.3` (`:15480`) use HAProxy TCP, adding `cockroach-rc` (`READ COMMITTED`).

```mermaid
flowchart LR
    B["Baseline V1-V6 (397 rows)<br/>PG_SCALE=2, 4x10k, simple, 0s warm"] --> T["v2.8.0 Durable Tuning<br/>fillfactor=90, wal_compression=lz4<br/>-M prepared, 5s warmup, fsync=on"]
    T --> N["Native PG 17/18/19 + Spock<br/>io_method=worker/4, delta_apply<br/>0 drift on pgedge B2 and D"]
    T --> D["DistSQL and Shards<br/>Citus 15.0 1-shard, YB 2026.1.3.3<br/>CRDB v26.4.3 HAProxy + PGOPTIONS RC"]
    T --> Y["YT Cluster 1.21.23<br/>YT_MAX_PREPARED=300, ytctl par.<br/>Leader affinity + 55409 Lua hook"]
```

We quantify throughput multiplier $G_{\text{opt}}$ and `p95` speedup $R_{p95}$ per suite as:

$$
G_{\text{opt}} = \frac{\text{TPS}_{\text{opt}}(\text{scale}=20)}{\text{TPS}_{\text{base}}(\text{scale}=2)}, \qquad R_{p95} = \frac{p95_{\text{base}}}{p95_{\text{opt}}}
$$

---

## 2. Per-Solution Durable Tuning Playbook (All `23` Topologies)

|Group (`#`)|Verified Compose, DDL & Runtime Tunings (`v2.8.0`)|Critical Caveat Verified|
|:---|:---|:---|
|**PG 17** (`pg17-*`, `pg-birep`) (`#15`, `#16`, `#1`)|`shared_buffers=512MB`, `effective_cache_size=2GB`, `work_mem=16MB`, `maintenance_work_mem=128MB`, `max_connections=200`, `wal_compression=lz4`, `wal_buffers=16MB`, `max_wal_size=2GB`, `min_wal_size=512MB`, `checkpoint_completion_target=0.9`, `random_page_cost=1.1`, `effective_io_concurrency=16`, `jit=off`, `fillfactor=90`, logical/birep add `logical_decoding_work_mem=256MB`, `max_parallel_apply_workers_per_subscription=4`, `max_logical_replication_workers=8`, `max_worker_processes=16`.|`io_method`/`io_workers` fail on PG 17 (`17.11`), keep on PG 18/19/YT only. `pg-birep` keeps `INCREMENT BY 2` `hid` and drifts `-108117` in `D`.|
|**PG 18.6** (`pg18-*`) (`#17`)|PG 17 GUCs + `io_method=worker`, `io_workers=4`, `data_checksums=on`, native `uuidv7()` `hid` on `pg18-birep`.|`io_uring` fails (`EPERM`) in Docker seccomp, `pg18-birep` still diverges in `D` (`-123160`).|
|**PG 19.0** (`pg19-*`) (`#19`)|PG 18 GUCs + `effective_wal_level` auto-switch, native `FOR ALL SEQUENCES` + `REFRESH SEQUENCES`, `REPACK (CONCURRENTLY)`, `WAIT FOR LSN`.|`pg19-birep` still diverges in `D` (`-103725`). Needs explicit `REFRESH SEQUENCES` after bulk increments.|
|**pgEdge Spock 5.0.15** (`pgedge`, PG `17–19`) (`#2`)|`wal_compression=lz4`, `logical_decoding_work_mem=256MB`, `spock.batch_inserts=on`, `spock.use_spi=off`, `spock.synchronous_commit=off`, `spock.feedback_frequency=200`, `spock.save_resolutions=on`, `snowflake.node=1..3`, `SET (log_old_value=true, delta_apply_function=spock.delta_apply)` on `abalance`/`bbalance`/`tbalance`.|Drain peer `pgbench_history` before resetting `hs[0]` so `-old` delta applies cleanly (`0` drift across 18 suites).|
|**Bucardo 5.6.0** (`bucardo`, `17`–`18`) (`#9`)|PG 17 GUCs + `autovacuum_naptime=5s`, `autovacuum_vacuum_scale_factor=0.05`, `autovacuum_analyze_scale_factor=0.05`, `autovacuum_vacuum_cost_limit=2000`, `autovacuum_max_workers=4`, `bucardo set quick_delta_check=1 ctl_sleep=0.1 kid_sleep=0.1`, `autokick=1 stayalive=1 kidsalive=1`.|`sync_pgbench` skips `sbtest*`. PG 19 breaks Bucardo on `escape_string_warning`. LWW loses updates (`-2424` `B2`, `-345485` `D`).|
|**Citus `15.0.0-pg19`** (`citus`) (`#7`)|`2048m`/node, `shared_buffers=512MB`, `effective_cache_size=1536MB`, `wal_compression=lz4`, `jit=off`, `citus.shard_count=32`, `citus.max_adaptive_executor_pool_size=16`, `citus.multi_shard_modify_mode=parallel`, `citus.local_shared_pool_size=50`, **1-shard-per-stmt**: `branches(bid)`, `tellers(tid)`, `accounts(aid)`, `history(aid, colocate_with=>'pgbench_accounts')`.|`bid`-colocated DDL forced 32-shard scatter on `WHERE aid=:aid`. Autocommit `DROP TABLE` avoids deadlocks.|
|**YugabyteDB `2026.1.3.3-b3`** (`yugabyte`) (`#5`)|`3072m` (`master` `512MiB`, `tserver` `1.5GiB`), `yb_enable_read_committed_isolation=true`, `enable_wait_queues=true`, `ysql_enable_packed_row=true`, `yb_num_shards_per_tserver=1`, `ysql_num_shards_per_tserver=1`, `ysql_max_connections=300`, `ysql_pg_conf_csv={yb_enable_cbo=on,jit=off}`, `CACHE 1000`, HAProxy `:15470`.|`COPY` risks OOM at `PG_SCALE=20`, chunked `50k` `INSERT`s load safely. `sysbench` `4x25k` pays HAProxy + scan cost.|
|**CockroachDB `v26.4.3`** (`cockroach`, `cockroach-rc`) (`#6`)|Upgraded `v25.4->v26.4.3` (`3072m`), `--cache=1GiB --max-sql-memory=1GiB`, HAProxy `:15480` (`/health?ready=1`), `/tmp/sb_wrap.lua` `40001`. `cockroach-rc`: `SET CLUSTER SETTING sql.txn.read_committed_isolation.enabled=true` + `root` using `PGOPTIONS=-c default_transaction_isolation=read\ committed`.|`sql.defaults.default_transaction_isolation` invalid (`42P02`), `ALTER ROLE ALL` skips `root` (`42501`), `PGOPTIONS` enforces RC.|
|**YT Cluster `1.21.23`** (`yt-cluster*`, PG `18.7`) (`#18`)|`YT_MAX_PREPARED=300` + PG 18 GUCs (`shared_buffers=512MB`, `wal_compression=lz4`, `io_method=worker`, `io_workers=4`, `jit=off`), `ytctl` tokens `CgPIAQE=` (`cc=half`, `parallel_apply_conns=4`) and `CgcSAhACyAEB` (`cc=nodes>=0` + parallel), Leader affinity (`yt_info('o')`), `/tmp/sb_wrap.lua` (`55409`).|Never pass `-c shared_preload_libraries=...` on CLI (clobbers `conf.d/yt.conf`). `pgbench` aborts on `55409` (`RC=2`), needing `YT_RETRY_PY`.|

---

## 3. Before (`PG_SCALE=2`) vs. After (`PG_SCALE=20`) Across All `23` Topologies

![Log10 Baseline vs Production-Tuned Throughput](../../assets/charts/chart_12_baseline_vs_optimized_log.png)
![Log10 Production-Tuned Panorama Across All 23 Topologies](../../assets/charts/chart_13_optimized_all_topologies_log.png)

Verbatim `results/benchmark_optimized.csv` (`405` rows, `PG_SCALE=20`, exact `p95` tail latencies only) vs `PG_SCALE=2` baselines (`cockroach-rc` vs `cockroach` Serializable):

|Topology (`Scale=20`)|`A` RW (`Base->Opt`)|`B2` (`Drift`)|`D` Hot 50 (`Drift`)|`E` SB (`Fl/Rt`)|`H` Append|`F` `25ms`|`G` `c=32`|
|:---|:---:|:---:|:---:|:---:|:---:|:---:|:---:|
|`pg17-standalone`|788.23->1632.12 (2.07x)|770.22->1734.04 (0)|2500.76->2457.21 (0)|1064.38(103)->900.80(0/22)|3344.79->3091.10|N/A|782.79->3643.91 (4.66x)|
|`pg17-async-streaming`|542.93->1343.46 (2.47x)|546.39->1289.46 (0)|2122.43->1773.77 (0)|849.55(77)->858.81(0/19)|2273.61->2292.03|567.81->1433.68|539.28->3046.39 (5.65x)|
|`pg17-sync-streaming`|482.52->848.42 (1.76x)|489.56->1018.37 (0)|1274.59->1169.26 (0)|663.82(81)->611.73(0/39)|1207.38->1245.28|60.05->201.61 (3.36x)|295.52->1981.60 (6.71x)|
|`pg17-logical`|687.72->1629.17 (2.37x)|546.61->1809.58 (0)|2339.61->2419.68 (0)|858.97(67)->931.98(0/17)|2971.58->3346.53|755.98->1832.87|776.57->3683.64 (4.74x)|
|`pg-birep`|695.30->1631.86 (2.35x)|1004.79(44992)->1447.06(1496)|1942.68(-107336)->2379.88(-108117)|882.73(78)->890.32(0/22)|2257.24->2184.56|765.87->1474.16|809.27->1680.20 (2.08x)|
|`pg18-standalone`|766.25->1912.36 (2.50x)|844.49->1829.28 (0)|2526.00->2762.24 (0)|1047.13(63)->889.74(0/20)|3495.86->2933.91|N/A|823.41->3666.21 (4.45x)|
|`pg18-async-streaming`|600.34->1454.33 (2.42x)|559.02->1331.96 (0)|2219.53->1976.68 (0)|943.75(63)->837.79(0/22)|2577.13->2136.76|556.82->1322.58|526.14->2779.00 (5.28x)|
|`pg18-sync-streaming`|508.40->915.03 (1.80x)|483.81->920.57 (0)|1176.21->1235.80 (0)|704.41(57)->618.47(0/27)|1499.93->1559.40|51.72->184.56 (3.57x)|401.99->1767.30 (4.40x)|
|`pg18-logical`|749.63->1826.53 (2.44x)|725.16->1726.03 (0)|2747.94->2561.94 (0)|853.18(56)->869.20(0/31)|3635.17->3488.41|735.02->1826.23|806.31->3424.88 (4.25x)|
|`pg18-birep`|841.13->1631.12 (1.94x)|1244.22(25929)->1561.23(0)|2002.11(-94889)->2571.56(-123160)|1076.80(74)->877.40(0/26)|1988.61->1991.44|814.63->1564.16|785.37->3953.26 (5.03x)|
|`pg19-standalone`|807.12->1797.43 (2.23x)|758.79->1944.11 (0)|2945.63->2531.91 (0)|1029.77(61)->997.93(0/20)|3143.38->3741.93|N/A|797.11->2714.70 (3.41x)|
|`pg19-async-streaming`|654.64->1471.32 (2.25x)|546.99->1288.29 (0)|2494.81->2321.86 (0)|975.45(65)->854.21(0/18)|2223.59->2648.89|581.27->1423.95|537.31->3085.44 (5.74x)|
|`pg19-sync-streaming`|522.88->905.56 (1.73x)|514.18->996.09 (0)|862.82->1251.17 (0)|677.83(77)->679.20(0/30)|1695.89->1575.84|37.12->199.90 (5.39x)|445.20->2010.22 (4.52x)|
|`pg19-logical`|776.64->1607.88 (2.07x)|766.29->1970.31 (0)|2282.21->2387.98 (0)|936.42(61)->953.10(0/23)|2774.20->3412.19|713.81->1646.73|697.64->3855.53 (5.53x)|
|`pg19-birep`|752.48->1699.28 (2.26x)|1020.99(27870)->1451.84(0)|2063.24(-95197)->2233.27(-103725)|899.40(48)->917.60(0/28)|2335.14->1945.96|783.78->1907.18|717.72->3345.89 (4.66x)|
|`pgedge`|665.73->1784.63 (2.68x)|1017.54(-41154)->1432.11(0)|1989.65(-247809)->2293.45(0)|961.57(81)->796.91(0/25)|2084.29->2353.89|713.82->1627.94|827.24->3596.47 (4.35x)|
|`bucardo`|642.69->623.82|991.07(-308387)->1053.55(-2424)|982.18(-366798)->1162.01(-345485)|874.65(62)->926.32(0/19)|1037.30->1050.66|514.83->764.29|599.07->692.37|
|`citus`|292.14->449.05 (1.54x)|285.81->555.19 (0)|1381.76->1610.00 (0)|72.58(6)->69.67(0/2)|2160.83->2327.88|18.84->29.17|313.46->1059.54 (3.38x)|
|`yugabyte`|172.04->296.80 (1.73x)|154.98->240.70 (0)|741.05->693.33 (0)|115.72(1)->71.80(0/1)|3098.21->3117.98|6.85->19.70 (2.88x)|102.56->566.21 (5.52x)|
|`cockroach`|145.25->352.47 (2.43x)|139.50->381.74 (0)|371.27->673.24 (0)|102.99(1715)->115.25(0/834)|654.63->1407.46|21.24->104.67 (4.93x)|127.66->459.20 (3.60x)|
|`cockroach-rc`|145.25->266.45 (1.83x)|139.50->345.18 (0)|371.27->609.12 (0)|102.99(1715)->153.76(0/0)|654.63->1142.40|21.24->60.30 (2.84x)|127.66->349.16 (2.74x)|
|`yt-cluster`|24.65->27.74 (1.13x)|32.36->50.72 (0)|50.69->50.35 (0)|0(0)->23.98(0/10)|58.07->58.13|2.02->3.50|23.32->27.99|
|`yt-cluster-async`|25.67->27.65 (1.08x)|39.19->51.08 (0)|50.90->50.68 (0)|0(0)->27.89(0/5)|58.16->58.17|5.08->8.83|17.37->28.93|

---

## 4. Five Architectural Insights Under Tuned `PG_SCALE=20` Load

1. **Prepared + LZ4 + `fillfactor=90` Boost Native Scaling (`1.7x-6.7x`):** Cutting parse CPU with 10% HOT headroom lifted `pg17-logical` `A` **`2.37x`** (`1629.17`) and `pg18-logical` `A` **`2.44x`** (`1826.53`).
  Concurrency `G_conc_c32` hit **`5.03x`** on `pg18-birep` (`3953.26`) and **`5.53x`** on `pg19-logical` (`3855.53`), while `pg19-sync` `25ms` WAN jumped **`5.39x`** (`199.90 TPS`).
  `pg18-sync` `25ms` WAN gained **`3.57x`** (`184.56 TPS`, `p95` `400.468->71.588ms`).
2. **pgEdge Spock 5 `delta_apply` Holds `0` Drift at `2293.45 TPS`:** `spock.delta_apply` reached **`1432.11 TPS`** (`B2`) and **`2293.45 TPS`** (`D`) with **`0` drift** across 3 nodes.
  By contrast, `pg-birep` (`-108117`), `pg18-birep` (`-123160`), `pg19-birep` (`-103725`), and `bucardo` (`-2424` `B2`, `-345485` `D`) drifted.
  Though `PG_SCALE=20` eliminated `B2` drift on `pg18/19-birep`, `D` proves async LWW still corrupts hot rows.
3. **Distributed SQL Resurgence (`v26.4.3`, `RC`, `2026.1.3.3`, Citus `15.0`):** CockroachDB `v26.4.3` + HAProxy `:15480` surged **`2.43x`** on `A` (`352.47 TPS`, `0` retries, `p95` `203.447->50.211ms`) and **`4.93x`** on `F_25ms` (`104.67 TPS`, `p95` `2078.042->193.156ms`).
  `cockroach-rc` (`PGOPTIONS` RC) cleared all `834` V5 `sysbench` `40001` retries (`115.25->153.76 TPS`, `rt=0`, `p95` `179.94->82.96ms`, vs `102.99` / `1,715` failed in V2 baseline).
  YugabyteDB (`:15470`, `CACHE 1000`) hit `296.80` (`A`), `566.21` (`G_conc_c32`), `19.70` (`F_25ms`), and **`3117.98`** (`H`), while Citus 15.0 1-shard hit `449.05` (`A`) and `1059.54` (`G_conc_c32`).
4. **Honest `10x`/`2.5x` Scale & Scan Regressions:** `sysbench` `4x25k` cut scan TPS on 32-shard `citus` (`72.58->69.67`) and `yugabyte` (`115.72->71.80`, `E2` `221.97->120.00`, `1.5GiB` tserver + HAProxy).
  `B1_disjoint_rw` dipped slightly on `pg17-standalone` (`877.26->833.58`) and `pg17-async` (`546.05->521.33`) under 10x heap/index size.
5. **YT Cluster Gains Within XA Bounds:** `YT_MAX_PREPARED=300`, parallel `ytctl` tokens, Leader routing, and `/tmp/sb_wrap.lua` resolved the baseline `0A000` `sysbench` error.
  All `36` optimized rows kept **`0` drift** and `0` failed transactions (`23.98`/`27.89 TPS` on `E`).
  `yt-cluster-async` hit `116207.43 TPS` on `E4` (`0.14ms` avg / `0.32ms` `p95`), and `F_25ms` rose `1.73x-1.74x`.
  Still, XA triggers trail CockroachDB `12.7x` on `A` (`27.74` vs `352.47`) and drop to `1.87 TPS` (`p95=6020.883ms`) at `50ms` WAN.

---

**Navigation:** [Index](../../README.md) | [Ch. 06](06_empirical_test_and_benchmark_results.md) | [Ch. 09](09_benchmarks_methodology_and_charts.md) | [Ch. 12](12_postgresql_18_clustering_and_benchmarks.md) | [Ch. 15](15_postgresql_19_clustering_and_benchmarks.md) | [Dashboard](../../dashboard/index.html) | [Version francaise](../fr/13_optimisation_production_et_benchmarks_realistes.md)
