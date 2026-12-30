# 13 — Optimisation de Production et Benchmarks Réalistes (`PG_SCALE=20`)

**Série :** Architectures PostgreSQL Multi-Maîtres & Active-Active | **Auteur :** Jean-Marie Renouard (`jmrenouard`) — [LightPath](https://www.lightpath.fr) (MIT)  
**Liens :** [English version](../en/13_production_tuning_and_realistic_benchmarks.md) · [Ch. 06](06_resultats_tests_et_benchmarks.md) · [Ch. 09](09_methodologie_benchmarks_et_graphiques.md) · [Ch. 12](12_clustering_postgresql_18_et_benchmarks.md) · [Ch. 15](15_clustering_postgresql_19_et_benchmarks.md) · [Dashboard](../../dashboard/index.html)

---

## 1. Passage de `PG_SCALE=2` aux réglages durables de production (`v2.8.0`)

Les suites V1–V6 ([Ch. 06](06_resultats_tests_et_benchmarks.md), [Ch. 09](09_methodologie_benchmarks_et_graphiques.md)) testaient les défauts à `PG_SCALE=2` (`200k` lignes), `sysbench` `4x10k`, protocole simple et `0s` de chauffe.
Avec `env/multi-db-docker-env` **`v2.8.0`** (`scripts/bench_pg_optimized_runner.sh`), les 16 piles PG appliquent des **réglages durables** (`fsync=on`, `full_page_writes=on`, `RPO=0` en sync/Raft/XA), produisant **405 lignes** sur **23 topologies** (`3` standalone x `15` + `20` répliquées x `18`) dans [`results/benchmark_optimized.csv`](../../results/benchmark_optimized.csv) ([log v2.6.1 archivé](../../results/logs/benchmark-optimized.log), [log v2.8.0 `pg19-birep`](../../results/logs_optimized/pg19-birep.log), [`pg19-standalone`](../../results/logs_optimized/pg19-standalone.log), [log `yt-cluster`](../../results/logs_optimized/yt-cluster.log)) :

- **Volume 10x & Sysbench 2,5x :** `PG_SCALE=20` (`2M` `pgbench_accounts`, `20` agences, `200` guichets) + `sysbench` `4x25k` (`100k` lignes) sous plafond `15 Gio` (`2048m` x3 Citus, `3072m` x3 Yugabyte/Cockroach).
- **Préparé + Chauffe + HOT :** `pgbench -M prepared --max-tries=200` après `WARMUP_S=5` (`A`–`D`, `F`, `G_conc_c1`), plus `WITH (fillfactor=90)` sur `pgbench_{accounts,branches,tellers}` (omis sur DocDB LSM YugabyteDB).
- **Retries & HAProxy :** `sysbench` utilise `/tmp/sb_wrap.lua` (`sql_error_ignorable` sur `55409`/`40001`/`40P01` + `ROLLBACK`).
  YugabyteDB (`2026.1.3.3-b3`, `:15470`) et CockroachDB (`v26.4.3`, `:15480`) utilisent HAProxy TCP, ajoutant `cockroach-rc` (`READ COMMITTED`).

```mermaid
flowchart LR
    B["Baseline V1-V6 (397 lignes)<br/>PG_SCALE=2, 4x10k, simple, 0s warm"] --> T["Réglages durables v2.8.0<br/>fillfactor=90, wal_compression=lz4<br/>-M prepared, chauffe 5s, fsync=on"]
    T --> N["PG 17/18/19 natif + Spock 5.0.15<br/>io_method=worker/4, delta_apply<br/>0 dérive pgedge B2 et D"]
    T --> D["SQL Distribué et Sharding<br/>Citus 15.0 1-shard, YB 2026.1.3.3-b3<br/>CRDB v26.4.3 HAProxy + PGOPTIONS RC"]
    T --> Y["YT Cluster 1.21.23 (PG 18.7)<br/>YT_MAX_PREPARED=300, ytctl par.<br/>Affinité Leader + hook Lua 55409"]
```

Nous mesurons le multiplicateur $G_{\text{opt}}$ et le gain sur queue `p95` $R_{p95}$ par suite :

$$
G_{\text{opt}} = \frac{\text{TPS}_{\text{opt}}(\text{scale}=20)}{\text{TPS}_{\text{base}}(\text{scale}=2)}, \qquad R_{p95} = \frac{p95_{\text{base}}}{p95_{\text{opt}}}
$$

---

## 2. Cahier d'optimisation durable par solution (`23` topologies)

|Groupe (`#`)|Optimisations Compose, DDL et Runtime (`v2.8.0`)|Piège d'ingénierie vérifié|
|:---|:---|:---|
|**PG 17** (`pg17-*`, `pg-birep`) (`#15`, `#16`, `#1`)|`shared_buffers=512MB`, `effective_cache_size=2GB`, `work_mem=16MB`, `maintenance_work_mem=128MB`, `max_connections=200`, `wal_compression=lz4`, `wal_buffers=16MB`, `max_wal_size=2GB`, `min_wal_size=512MB`, `checkpoint_completion_target=0.9`, `random_page_cost=1.1`, `effective_io_concurrency=16`, `jit=off`, `fillfactor=90`, `logical_decoding_work_mem=256MB`, `max_parallel_apply_workers_per_subscription=4`.|`io_method`/`io_workers` échouent sur PG 17 (`17.11`). Limiter à PG 18/19/YT. `pg-birep` garde `INCREMENT BY 2` `hid` et dérive `-108117` en `D`.|
|**PG 18.6** (`pg18-*`) (`#17`)|GUC PG 17 + `io_method=worker`, `io_workers=4`, `data_checksums=on`, `uuidv7()` natif sur `pg18-birep`.|`io_uring` bloqué (`EPERM`) sous seccomp Docker. `pg18-birep` diverge toujours en `D` (`-123160`).|
|**PG 19.0** (`pg19-*`) (`#19`)|GUC PG 18 + `io_min_workers=2`, `io_max_workers=4`, `effective_wal_level` auto `replica->logical`, `FOR ALL SEQUENCES`, `REPACK (CONCURRENTLY)`.|Le sync de séquences exige `REFRESH SEQUENCES` manuel. `pg19-birep` diverge en `D` (`-103725`) sous LWW.|
|**pgEdge Spock `5.0.15`** (`pgedge`, `17.12`) (`#2`)|`wal_compression=lz4`, `logical_decoding_work_mem=256MB`, `spock.batch_inserts=on`, `spock.use_spi=off`, `spock.synchronous_commit=off`, `spock.feedback_frequency=200`, `spock.save_resolutions=on`, `snowflake.node=1..3`, `log_old_value=true`, `spock.delta_apply`.|Drainer `pgbench_history` sur les pairs avant remise à zéro sur `hs[0]` pour éviter un delta `-old` faux (`0` dérive sur 18 suites).|
|**Bucardo `5.6.0`** (`bucardo`, PG `17/18`) (`#9`)|GUC PG 17 + `autovacuum_naptime=5s`, `autovacuum_vacuum_scale_factor=0.05`, `autovacuum_vacuum_cost_limit=2000`, `quick_delta_check=1 ctl_sleep=0.1 kid_sleep=0.1 autokick=1`.|Exclut `sbtest*` (`_sb_prepare`). Incompatible PG 19 (`escape_string_warning` supprimé). LWW perd des maj (`-2424` `B2`, `-345485` `D`).|
|**Citus `15.0.0-pg19`** (`citus`) (`#7`)|`2048m`/nœud, `shared_buffers=512MB`, `wal_compression=lz4`, `jit=off`, `citus.shard_count=32`, `citus.max_adaptive_executor_pool_size=16`, `citus.multi_shard_modify_mode=parallel`, distribution 1-shard (`aid`, `bid`, `tid`).|Colocaliser sur `bid` force un fan-out 32 shards sur `WHERE aid=:aid`. `DROP TABLE` autocommit évite les deadlocks.|
|**YugabyteDB `2026.1.3.3-b3`** (`yugabyte`) (`#5`)|`3072m` (`master` `512MiB`, `tserver` `1.5GiB`), `yb_enable_read_committed_isolation=true`, `enable_wait_queues=true`, `ysql_enable_packed_row=true`, `ysql_num_shards_per_tserver=1`, `CACHE 1000`, HAProxy `:15470`.|`COPY` risque l'OOM à `PG_SCALE=20`, d'où lots `INSERT` `50k`. `sysbench` `4x25k` paie HAProxy et le scan distribué.|
|**CockroachDB `v26.4.3`** (`cockroach`, `cockroach-rc`) (`#6`)|`3072m`, `--cache=1GiB --max-sql-memory=1GiB`, HAProxy `:15480` (`/health?ready=1`), `/tmp/sb_wrap.lua` `40001`. `cockroach-rc` : `sql.txn.read_committed_isolation.enabled=true` + `root` via `PGOPTIONS=-c default_transaction_isolation=read\ committed`.|`sql.defaults.default_transaction_isolation` invalide (`42P02`). `ALTER ROLE ALL` ignore `root` (`42501`). `PGOPTIONS` impose RC.|
|**YT Cluster `1.21.23`** (`yt-cluster*`, PG `18.7`) (`#18`)|`YT_MAX_PREPARED=300` + GUC PG 18 (`shared_buffers=512MB`, `wal_compression=lz4`, `io_method=worker`, `io_workers=4`, `jit=off`), jetons `ytctl` `cc=half` et `cc=nodes>=0` parallèles, Leader (`yt_info('o')`), hook `55409`.|Ne jamais écraser `shared_preload_libraries` en CLI (`conf.d/yt.conf`). `pgbench` échoue sur `55409` (`RC=2`), d'où `YT_RETRY_PY`.|

---

## 3. Face-à-face Avant (`PG_SCALE=2`) vs Après (`PG_SCALE=20`) sur `23` topologies

![Comparatif Log10 Baseline vs Optimisé](../../assets/charts/chart_12_baseline_vs_optimized_log.png)
![Panorama Log10 Optimisé sur 23 Topologies](../../assets/charts/chart_13_optimized_all_topologies_log.png)

Mesures verbatim `results/benchmark_optimized.csv` (`405` lignes, `PG_SCALE=20`, `p95` exacte uniquement) vs baselines `PG_SCALE=2` (`cockroach-rc` vs `cockroach` `v26.4.3` Serializable) :

|Topologie (`Scale=20`)|`A` RW (`Base->Opt`)|`B2` (`Dérive`)|`D` Chaud 50 (`Dérive`)|`E` SB (`Fl/Rt`)|`H` Append|`F` `25ms`|`G` `c=32`|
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

## 4. Cinq enseignements architecturaux sous charge réaliste (`PG_SCALE=20`)

1. **Préparé + LZ4 + `fillfactor=90` libèrent la concurrence (`1.7x-6.7x`) :** Sans re-parsing et avec 10 % HOT, `pg18-standalone` `A` monte à **`2.50x`** (`1912.36`) et `pg19-logical` `G_conc_c32` à **`5.53x`** (`3855.53`).
  En `G_conc_c32`, `pg17-sync-streaming` bondit **`6.71x`** (`1981.60`) et `pg19-async-streaming` **`5.74x`** (`3085.44`).
  En `25ms` WAN, `pg19-sync-streaming` quintuple (**`5.39x`**, `199.90 TPS`).
2. **pgEdge Spock `5.0.15` `delta_apply` tient `0` dérive à `2293.45 TPS` :** `spock.delta_apply` atteint **`1432.11 TPS`** (`B2`) et **`2293.45 TPS`** (`D`) avec **`0` dérive** sur 3 nœuds.
  Face à lui, `pg-birep` (`-108117`), `pg18-birep` (`-123160`), `pg19-birep` (`-103725`) et `bucardo` (`-2424` `B2`, `-345485` `D`) dérivent.
  `PG_SCALE=20` dilue les collisions `B2` sur `birep`, mais `D` confirme la corruption LWW sur clés chaudes.
3. **Essor du SQL distribué (`CRDB v26.4.3`, `YB 2026.1.3.3-b3`, `Citus 15.0`) :** CockroachDB `v26.4.3` + HAProxy `:15480` bondit **`2.43x`** en `A` (`352.47 TPS`) et **`4.93x`** en `25ms` WAN (`104.67`).
  `cockroach-rc` (`PGOPTIONS` RC) supprime les `834` retries `40001` V5 de `sysbench` (`115.25->153.76 TPS`, `rt=0`, contre `102.99` / `1 715` échecs V2).
  YugabyteDB (`2026.1.3.3-b3`, `:15470`, `CACHE 1000`) atteint `296.80` (`A`), `566.21` (`G_conc_c32`) et **`3117.98`** (`H`), tandis que Citus `15.0.0-pg19` atteint `449.05` (`A`) et `1059.54` (`G_conc_c32`).
4. **Régressions honnêtes d'échelle `10x`/`2.5x` :** `sysbench` `4x25k` plafonne les scans sur `citus` (`72.58->69.67`) et `yugabyte` (`115.72->71.80`, `tserver 1.5GiB` + HAProxy).
  `pg18-standalone` et `pg19-sync` restent proches en `H` (`3495.86->2933.91` et `1695.89->1575.84`) sous tas 10x plus grand.
  En revanche, `pg19-standalone` progresse en `H` (`3143.38->3741.93`) grâce aux workers AIO configurables (`io_min_workers=2`, `io_max_workers=4`).
5. **YT Cluster `1.21.23` (`PG 18.7`) en XA :** `YT_MAX_PREPARED=300`, `ytctl` parallèle et le hook `55409` débloquent `sysbench` `E` (`0->23.98` sync, `0->27.89` async).
  `B2` atteint `50.72` / `51.08 TPS` avec `0` dérive.
  En `A` (`27.74` / `27.65 TPS`), `H` (`58.13` / `58.17`) et `25ms` WAN (`3.50` / `8.83`), les triggers XA restent loin derrière CockroachDB (`352.47`) et pgEdge Spock (`1784.63`).

---

**Navigation :** [Index](../../README.fr.md) · [Ch. 06](06_resultats_tests_et_benchmarks.md) · [Ch. 09](09_methodologie_benchmarks_et_graphiques.md) · [Ch. 12](12_clustering_postgresql_18_et_benchmarks.md) · [Ch. 15](15_clustering_postgresql_19_et_benchmarks.md) · [Dashboard](../../dashboard/index.html) · [English version](../en/13_production_tuning_and_realistic_benchmarks.md)
