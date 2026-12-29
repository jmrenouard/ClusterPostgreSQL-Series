<p align="center">
  <img alt="ClusterPostgreSQL-Series — Multi-Master & Active-Active Lab" src="assets/clusterpostgresql-series-logo.png" width="640">
</p>

# ClusterPostgreSQL-Series — PostgreSQL Multi-Master & Active-Active Architectures

**Author:** Jean-Marie Renouard (`jmrenouard`) | **Supported by:** [LightPath](https://www.lightpath.fr) | **License:** [MIT](LICENSE) | **Version française :** [README.fr.md](README.fr.md)

[![Study Website](https://img.shields.io/badge/website-postgresql--cluster.lightpath.fr-0088cc?style=flat-square)](https://postgresql-cluster.lightpath.fr/)
[![Docker Lab Docs](https://img.shields.io/badge/docker--lab-multi--db--docker--env.lightpath.fr-0088cc?style=flat-square)](https://multi-db-docker-env.lightpath.fr/)

**Websites:** [PostgreSQL Cluster Study (`postgresql-cluster.lightpath.fr`)](https://postgresql-cluster.lightpath.fr/) · [Live Explorer](https://postgresql-cluster.lightpath.fr/dashboard/index.html) · [Multi-DB Docker Lab (`multi-db-docker-env.lightpath.fr`)](https://multi-db-docker-env.lightpath.fr/)

This repository provides a comparative PostgreSQL study, a 40-criterion matrix, and 16 Docker Compose labs ([`jmrenouard/multi-db-docker-env`](https://github.com/jmrenouard/multi-db-docker-env) `v2.8.0`). The harness runs 18 functional/limit probes (`L1-L8`, `T11-T18`) plus PG 18.6 AIO, `uuidv7()`, PG 19.0 (`FOR ALL SEQUENCES`, `REPACK`, `WAIT`), and YT `T_REVERT` checks. We collected **802 raw benchmark rows** (**397 baseline `PG_SCALE=2`** / **388 deduplicated** + **405 V5 tuned `PG_SCALE=20`**) across **23 live PostgreSQL topologies** (`22` base + `pgedge-delta-apply` / `cockroach-rc`, `20` architecture sheets). The repo also stores **22 GitHub popularity rows** (`19` repos + `3` closed/managed), **14 `log10` charts**, and [**`dashboard/index.html`**](dashboard/index.html).

---

## Executive Summary

PostgreSQL is built on a **single-writer WAL engine** (`LSN`, `XID`, `ProcArray`, local heap pages). Turning PostgreSQL into an "active-active multi-master" system forces an unavoidable trade-off along the **PACELC** spectrum:

- **Asynchronous Logical & Trigger Meshes (`PA/EL`):** Nodes commit locally under `16 ms` even with `50 ms` WAN RTT (`515–756 TPS`). Contended workloads lose updates (`-107K` to `-367K` drift) or stall on `23505`. **CRDT Delta-Apply** avoids this (`spock.delta_apply` reached `2,050.63 TPS` with **`0` drift**).
- **Distributed Consensus Raft/Paxos (`PC/EC`):** Raft guarantees `RPO = 0` and `0` drift. Cross-node RTT cuts throughput (`-85%` to `-96%` under `25 ms` WAN delay). Clients need `SQLSTATE 40001` retries (`sysbench` failed `1,715` of `3,782` attempts on CockroachDB).
- **Single-Primary HA Control (`#15 Patroni + etcd`):** Remains the lowest-TCO, zero-conflict optimal choice for 80%+ of OLTP workloads.

---

## Empirical Benchmark & Limits Headline Matrix (`PG_SCALE = 2`)

Executed sequentially inside isolated Docker bridge networks on a 20-vCPU / 16.4 GiB host (`results/benchmark_summary.csv`, `results/functional_limits_matrix.csv`):

| Topology (Solution #) | Suite A Single RW (TPS) | Suite B2 Overlap RW (TPS) | Suite D Hot Conflict TPS (`Drift`) | Suite E `sysbench` TPS (`Failed`) | Suite F WAN `25ms` TPS | Verified SQLSTATE Limits |
| :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| **`pg17-standalone` (#15)** | `788.23` | `770.22` | `2,500.76` (`0`) | `1,064.38` (`103`) | N/A | `23505` (Single writer) |
| **`pg17-async-streaming` (#15)** | `542.93` | `546.39` | `2,122.43` (`0`) | `849.55` (`77`) | **`567.81`** (`0%`) | `25006` RO; WAL seq `66\|true` |
| **`pg17-sync-streaming` (#15)** | `482.52` | `489.56` | `1,274.59` (`0`) | `663.82` (`81`) | **`60.05`** (`-88%`) | `23505; 25006`; `17.69` @ `50ms` |
| **`pg17-logical` (#16 Uni)** | `687.72` | `546.61` | `2,339.61` (`0`) | `858.97` (`67`) | **`755.98`** (`0%`) | `55000`; seq trap `23505`; `T12` diverge |
| **`pg-birep` (#1 Native)** | `695.30` | `1,004.79` | `1,942.68` (**`-107,336`**) | `882.73` (`78`) | **`617.50`** (`-11%`) | `23505` halt; `55000` keyless |
| **`pgedge` (#2 Spock LWW)** | `665.73` | `1,017.54` | `1,989.65` (**`-247,809`**) | `961.57` (`81`) | **`713.82`** (`+7%`) | `23505` transdiscard; LWW loss |
| **`pgedge-delta-apply` (#2 CRDT)** | — | — | **`2,050.63` (`0` drift)** | — | — | Zero drift on delta columns |
| **`bucardo` (#9 Trigger)** | `642.69` | `991.07` | `982.18` (**`-366,798`**) | `874.65` (`62`) | **`514.83`** (`-20%`) | PK req; `23505` sync stall |
| **`citus` (#7 Sharded 2PC)** | `292.14` | `285.81` | `1,381.76` (`0`) | `72.58` (`6`) | **`18.84`** (`-94%`) | `0A000` non-dist `UNIQUE`; `40001` |
| **`yugabyte` (#5 DocDB Raft)** | `172.04` | `154.98` | `741.05` (`0`) | `115.72` (`1`) | **`6.85`** (`-96%`) | `40001` (`RR`); `0A000` `LISTEN`; `2/3` halt |
| **`cockroach` (#6 Pebble Raft)** | `145.25` | `139.50` | `371.27` (`0`) | `102.99` (**`1,715`**) | **`21.24`** (`-85%`) | `40001`; `XCEXF`; `42601`; `57014` (`2/3`) |

### PostgreSQL 18.6 & YT Cluster Target Topologies (`results/benchmark_pg18.csv`, `PG_SCALE = 2`)

Measured sequentially in the same isolated Docker harness on `PostgreSQL 18.6 (Debian 18.6-1.pgdg13+2)` with `io_method=worker` and `data_checksums=on` (see [Solution #17](docs/en/solutions/pg18_native_clustering.md) and [Chapter 12](docs/en/12_postgresql_18_clustering_and_benchmarks.md)):

| Topology (`#17` / `#18`) | `A_single_rw` TPS | `B2_overlap_rw` TPS (`Drift`) | `D_hot_conflict` TPS (`Drift`) | `E_sysbench_oltp_rw` TPS (`Failed`) | `H_append_only_insert` TPS | `F_wan_netem_25ms` TPS | Verified `SQLSTATE` Limits |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| **`pg18-standalone`** | `766.25` | `844.49` (`0`) | `2,526.00` (`0`) | `1,047.13` (`63`) | `3,495.86` | N/A | `23505`, `42601` (`FOR ALL SEQUENCES`) |
| **`pg18-async-streaming`** | `600.34` | `559.02` (`0`) | `2,219.53` (`0`) | `943.75` (`63`) | `2,577.13` | **`556.82`** | `25006` RO standby, WAL seq `66\|true` |
| **`pg18-sync-streaming`** | `508.40` | `483.81` (`0`) | `1,176.21` (`0`) | `704.41` (`57`) | `1,499.93` | **`51.72`** | `25006`, `SyncRep` stall, `29.23` @ `50ms` |
| **`pg18-logical`** | `749.63` | `725.16` (`0`) | `2,747.94` (`0`) | `853.18` (`56`) | **`3,635.17`** | **`735.02`** | `23505`, `42601`, `55000` (`substream=p`) |
| **`pg18-birep`** (`uuidv7()`) | `841.13` | `1,244.22` (**`+25,929`**) | `2,002.11` (**`-94,889`**) | `1,076.80` (`74`) | **`1,988.61`** (`1.33x`) | **`814.63`** | `23505`, `42601`, `55000`, `confl_*` (`10/10` `T13`) |
| **`yt-cluster`** (`#18` `cc=half`) | `24.65` | `32.36` (`0`) | `50.69` (`0`) | `0` (`0A000`) | `58.07` | `2.02` | `0A000`, `40001`, `55409`, `57P03` (`T_REVERT` OK) |
| **`yt-cluster-async`** (`#18` `nodes>=0`) | `25.67` | `39.19` (`0`) | `50.90` (`0`) | `0` (`0A000`) | `58.16` | `5.08` | `0A000`, `40001`, `55409` (`2.0x-2.5x` WAN vs `half`, `0` drift) |

*Note: `yt-cluster` / `yt-cluster-async` ran on 3-node `dbinvent/yt:1.21.23` (PG 18.7 + `yt_cluster 1.21` / `ytserv`, `results/benchmark_yt_cluster.csv`, `36` rows across 18 suites). See [Solution #18](docs/en/solutions/yt_cluster_lite.md) and [Chapter 06 §7](docs/en/06_empirical_test_and_benchmark_results.md).*

### PostgreSQL 19.0 Target Topologies (`results/benchmark_pg19.csv`, `PG_SCALE = 2`)

Measured sequentially on `PostgreSQL 19.0` with `FOR ALL SEQUENCES` / `REFRESH SEQUENCES`, `REPACK (CONCURRENTLY)`, `WAIT FOR LSN`, and adaptive AIO (`io_min_workers=2`, `io_max_workers=4`, see [Solution #19](docs/en/solutions/pg19_native_clustering.md) and [Chapter 15](docs/en/15_postgresql_19_clustering_and_benchmarks.md)):

| Topology (`#19` PG 19.0) | `A_single_rw` TPS | `B2_overlap_rw` TPS (`Drift`) | `D_hot_conflict` TPS (`Drift`) | `E_sysbench_oltp_rw` TPS (`Failed`) | `H_append_only_insert` TPS | `F_wan_netem_25ms` TPS | Verified `SQLSTATE` Limits |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| **`pg19-standalone`** | `807.12` | `758.79` (`0`) | `2,945.63` (`0`) | `1,029.77` (`61`) | `3,143.38` | N/A | `23505`, `REPACK (CONCURRENTLY)` PASS |
| **`pg19-async-streaming`** | `654.64` | `546.99` (`0`) | `2,494.81` (`0`) | `975.45` (`65`) | `2,223.59` | **`581.27`** | `25006`, `WAIT_FOR_LSN=PASS`, seq `66\|true` |
| **`pg19-sync-streaming`** | `522.88` | `514.18` (`0`) | `862.82` (`0`) | `677.83` (`77`) | `1,695.89` | **`37.12`** | `25006`, `WAIT_FOR_LSN=PASS`, `26.44` @ `50ms` |
| **`pg19-logical`** | `776.64` | `766.29` (`0`) | `2,282.21` (`0`) | `936.42` (`61`) | `2,774.20` | **`713.81`** | `23505`, `55000`, `FOR ALL SEQUENCES` (`75\|true`) |
| **`pg19-birep`** (`uuidv7()`) | `752.48` | `1,020.99` (**`+27,870`**) | `2,063.24` (**`-95,197`**) | `899.40` (`48`) | `2,335.14` | **`783.78`** | `23505`, `55000`, `confl_*`, `FOR ALL SEQUENCES` |

---

## Interactive Benchmark Explorer & Logarithmic Charts (`log10`)

Open [**`dashboard/index.html`**](dashboard/index.html) offline in any browser with zero CDN dependencies and an EN/FR switcher. Toggle **Baseline `PG_SCALE=2` (`388` rows)** vs **Tuned `PG_SCALE=20` (`405` rows)**, or open `compare`. Use 22-topology presets (`YT vs Multi-Master`), `log10`/linear axes, `L1-L8`/`T11-T18`/`PG 18.6`/`PG 19.0`/`YT` tabs, Popularity (`22` rows), and CSV export. Browse the **14 charts** in [Chapter 09](docs/en/09_benchmarks_methodology_and_charts.md) (`chart_01`-`07`), [Chapter 11](docs/en/11_ecosystem_popularity_and_vitality.md) (`chart_08`-`09`), and [Chapter 12](docs/en/12_postgresql_18_clustering_and_benchmarks.md) (`chart_10`). See [Chapter 06 §7–§9](docs/en/06_empirical_test_and_benchmark_results.md) (`chart_11`), [**Chapter 13 (`PG_SCALE=20`)**](docs/en/13_production_tuning_and_realistic_benchmarks.md) (`chart_12`-`13`), and [**Chapter 15 (`PG 19.0`)**](docs/en/15_postgresql_19_clustering_and_benchmarks.md) (`chart_14`).

> **Live Study Portal & PACELC Architecture Selector:** Visit [**`postgresql-cluster.lightpath.fr`**](https://postgresql-cluster.lightpath.fr/) ([Live Explorer](https://postgresql-cluster.lightpath.fr/dashboard/index.html)) or the hosted [**GitHub Pages Benchmark Explorer**](https://jmrenouard.github.io/ClusterPostgreSQL-Series/) (Pages workflow tracked in `#506`) or open the **PACELC Selector** tab locally to score all 22 base topologies + V5/CRDT variants (`24` profiles) across `RPO`, `WAN RTT`, write conflicts, and `TCO` with copyable `Makefile` / `./mdb` commands and EN/FR sheet links.

![Log10 Throughput All Suites](assets/charts/chart_01_tps_log_all_suites.png)

![Log10 Latency All Suites](assets/charts/chart_02_latency_log_all_suites.png)

![Streaming vs Logical vs Multi-Master Log10](assets/charts/chart_06_streaming_vs_logical_vs_mm.png)

![Ecosystem Popularity Stars and Forks Log10](assets/charts/chart_08_popularity_stars_forks_log.png)

![Ecosystem Commits and Maintenance Vitality Log10](assets/charts/chart_09_popularity_commits_activity_log.png)

![PostgreSQL 18.6 vs PostgreSQL 17.11 Head-to-Head Log10](assets/charts/chart_10_pg18_vs_pg17_log.png)

![YT Cluster vs Active-Active Multi-Master and Raft Log10](assets/charts/chart_11_yt_cluster_vs_multimaster_log.png)

![Log10 Baseline vs Production-Tuned Throughput](assets/charts/chart_12_baseline_vs_optimized_log.png)

![Log10 Production-Tuned Panorama Across All 23 Topologies](assets/charts/chart_13_optimized_all_topologies_log.png)

![PostgreSQL 19.0 vs PG 18.6 vs PG 17.11 Log10](assets/charts/chart_14_pg19_vs_pg18_vs_pg17_log.png)

> **V5 Production-Tuned Highlight (`PG_SCALE=20`, `405` rows across `23` topologies, `fsync=on`, `v2.8.0`):** Applying durable tunings (`fillfactor=90`, `wal_compression=lz4`, PG 18/19/YT `io_method=worker`/`4`, `-M prepared`, `5s` warm-up, Spock `delta_apply`, Citus `15.0` 1-shard colocation, Yugabyte `2026.1.3.3-b3` `RC + CACHE 1000` + HAProxy `:15470`, CockroachDB `v26.4.3` HAProxy `:15480` + `root` `PGOPTIONS` `cockroach-rc` (`READ COMMITTED`), YT `1.21.23` `YT_MAX_PREPARED=300` + parallel `ytctl` + Leader affinity + Lua `55409` hook) drives `pg18-birep` `G_c32` to `3,953.26 TPS` (`pg19-logical` `3,855.53 TPS`), keeps `pgedge` at **`0` drift** (`2,293.45 TPS` `D`), lifts CockroachDB `v26.4.3` **`2.43x`** on `A` (`352.47 TPS`) and `cockroach-rc` to `0` `40001` retries in `sysbench` (`153.76 TPS`), and reaches **`116,207.43 TPS`** on `yt-cluster-async` `E4` (`0` drift) — see [Chapter 13](docs/en/13_production_tuning_and_realistic_benchmarks.md).

---

## Complete Study Navigation (English & French)

See the [Diataxis Documentation Portal](docs/index.md) for a goal-based map across Tutorials, How-To Guides, Reference, and Explanation.
See [Tutorial 03](docs/en/01-tutorials/03-native-bidirectional-replication-pg17-19.md), [How-To 03](docs/en/02-how-to-guides/03-sync-bidirectional-special-objects.md), and [Reference 01](docs/en/03-reference/01-bidirectional-special-objects-catalog.md) for PG 17–19 bidirectional labs.

| Chapter | English (`docs/en/`) | Français (`docs/fr/`) |
| :--- | :--- | :--- |
| **00 — Syllabus** | [00 — Study Syllabus and Glossary](docs/en/00_study_syllabus_and_glossary.md) | [00 — Programme d'étude et glossaire](docs/fr/00_programme_etude_et_glossaire.md) |
| **01 — Taxonomy** | [01 — Executive Summary & Taxonomy](docs/en/01_executive_summary_and_taxonomy.md) | [01 — Synthèse et taxonomie](docs/fr/01_synthese_et_taxonomie.md) |
| **02 — Theory** | [02 — CAP, PACELC & Conflict Calculus](docs/en/02_theoretical_foundations_cap_pacelc_conflicts.md) | [02 — Fondements théoriques & conflits](docs/fr/02_fondements_theoriques_cap_pacelc_conflits.md) |
| **03a — Native/Ext** | [03a — Native Logical, Extensions & Baselines](docs/en/03a_solutions_native_and_extensions.md) | [03a — Solutions natives & extensions](docs/fr/03a_catalogue_natif_et_extensions.md) |
| **03b — Dist/Cloud** | [03b — Distributed SQL, Triggers & Cloud](docs/en/03b_solutions_distributed_triggers_cloud.md) | [03b — SQL distribué, triggers & cloud](docs/fr/03b_catalogue_distribue_triggers_cloud.md) |
| **04 — Matrices** | [04 — 40-Criterion Feature Comparison](docs/en/04_comprehensive_feature_comparison.md) | [04 — Étude comparative (40 critères)](docs/fr/04_etude_comparative_fonctionnalites.md) |
| **05 — Protocol** | [05 — PoC Architectures & Test Protocol](docs/en/05_poc_architectures_and_test_protocol.md) | [05 — Architectures PoC & protocole](docs/fr/05_architectures_poc_et_protocole_de_test.md) |
| **06 — Benchmarks** | [06 — Empirical Test & Benchmark Results](docs/en/06_empirical_test_and_benchmark_results.md) | [06 — Résultats de tests & benchmarks](docs/fr/06_resultats_tests_et_benchmarks.md) |
| **07 — Guide** | [07 — Decision Framework & Production Guide](docs/en/07_decision_framework_and_production_guide.md) | [07 — Guide de choix & architecture cible](docs/fr/07_guide_de_choix_et_architecture_cible.md) |
| **08 — Limits** | [08 — Limits & Failure Modes Catalog](docs/en/08_limits_and_failure_modes.md) | [08 — Limites & modes de défaillance](docs/fr/08_limites_et_modes_de_defaillance.md) |
| **09 — Charts** | [09 — Benchmarks Methodology & Log10 Charts](docs/en/09_benchmarks_methodology_and_charts.md) | [09 — Méthodologie benchmarks & graphiques](docs/fr/09_methodologie_benchmarks_et_graphiques.md) |
| **10 — 5-Tier** | [10 — Streaming vs Logical vs Multi-Master](docs/en/10_streaming_vs_logical_vs_multimaster.md) | [10 — Streaming vs Logique vs Multi-Maîtres](docs/fr/10_comparatif_streaming_logique_multimaster.md) |
| **11 — Popularity** | [11 — Ecosystem Popularity & Engineering Vitality](docs/en/11_ecosystem_popularity_and_vitality.md) | [11 — Popularité et vitalité de l'écosystème](docs/fr/11_popularite_et_vitalite_ecosysteme.md) |
| **12 — PG 18.6** | [12 — PostgreSQL 18.6 Clustering & Benchmarks](docs/en/12_postgresql_18_clustering_and_benchmarks.md) | [12 — Clustering PostgreSQL 18.6 et benchmarks](docs/fr/12_clustering_postgresql_18_et_benchmarks.md) |
| **13 — V5 Tuning** | [13 — Production Tuning & Realistic Scale Benchmarks](docs/en/13_production_tuning_and_realistic_benchmarks.md) | [13 — Optimisation de Production et Benchmarks Réalistes](docs/fr/13_optimisation_production_et_benchmarks_realistes.md) |
| **14 — TDE** | [14 — Transparent Data Encryption (TDE)](docs/en/14_transparent_data_encryption_tde.md) | [14 — Chiffrement Transparent (TDE)](docs/fr/14_chiffrement_transparent_tde.md) |
| **15 — PG 19.0** | [15 — PostgreSQL 19.0 Clustering & Benchmarks](docs/en/15_postgresql_19_clustering_and_benchmarks.md) | [15 — Clustering PostgreSQL 19.0 et benchmarks](docs/fr/15_clustering_postgresql_19_et_benchmarks.md) |
| **16 — Native Birep** | [16 — Native Bidirectional Logical Replication](docs/en/16_native_bidirectional_logical_replication.md) | [16 — Réplication logique bidirectionnelle native](docs/fr/16_replication_logique_bidirectionnelle_native.md) |

---

## Solutions Catalog & Architecture Sheets (`20` EN + FR Deep Dives)

Every evaluated solution has an EN (`docs/en/solutions/`) and FR (`docs/fr/solutions/`) sheet. Each sheet provides Mermaid diagrams, modes, strengths, weaknesses, and verified metrics or exclusion baselines.

> **Catalog ID Disambiguation (`#16` vs `#14`):** `pg17-logical` uses **`#16`** (`T3`, native uni-directional logical replication), whereas **`#14`** is reserved for Legacy Trigger Systems (`Slony-I / Londiste / RubyRep`); legacy CSV tables tag `pg17-logical` as `#14 Baseline`.

| Solution & Dedicated Sheet | Product / Docs Link | GitHub Repository | Brief Description |
| :--- | :--- | :--- | :--- |
| **[#1 — PostgreSQL 17 Bidirectional Logical](docs/en/solutions/pg17_bidirectional_logical.md)** | [PG 17 Docs](https://www.postgresql.org/docs/17/logical-replication-subscription.html) | [`postgres/postgres`](https://github.com/postgres/postgres) | Core PG 16/17+ active-active logical mesh using `origin = none` (`PA/EL`) with zero extensions, halting on `23505` PK collisions without autonomous conflict resolution. |
| **[#2 — pgEdge Platform / Spock v5](docs/en/solutions/pgedge_spock.md)** | [pgEdge Docs](https://docs.pgedge.com/) | [`pgEdge/spock`](https://github.com/pgEdge/spock) · [`snowflake`](https://github.com/pgEdge/snowflake) | Open-source logical multi-master extension (`PA/EL`) adding `LWW` resolution, `CRDT` `delta_apply` conflict-free numeric columns, Snowflake IDs, and auto-DDL propagation. |
| **[#3 — pglogical 2](docs/en/solutions/pglogical2.md)** | [pglogical Docs](https://www.enterprisedb.com/docs/pglogical/latest/) | [`2ndQuadrant/pglogical`](https://github.com/2ndQuadrant/pglogical) | Extension-based asynchronous logical replication (`PA/EL`) offering selective replication sets, configurable conflict policies, and `replicate_ddl_command` without CRDTs. |
| **[#4 — EDB Postgres Distributed (PGD/BDR)](docs/en/solutions/edb_pgd.md)** | [EDB PGD Docs](https://www.enterprisedb.com/docs/pgd/latest/) | Proprietary / N/A | Commercial `bdr` multi-master platform pairing async logical replication and CRDTs (`PA/EL`) with embedded Raft consensus (`CAMO`, Eager, Write-Lead `PC/EC`) and `pgd-proxy`. |
| **[#5 — YugabyteDB (YSQL + DocDB)](docs/en/solutions/yugabytedb.md)** | [YugabyteDB Docs](https://docs.yugabyte.com/) | [`yugabyte/yugabyte-db`](https://github.com/yugabyte/yugabyte-db) | Distributed SQL engine (`PC/EC`) pairing a forked PG C `YSQL` query layer with `DocDB` per-tablet Raft consensus (`RF=3`), HLC ordering, and Wait-on-Conflict `READ COMMITTED`. |
| **[#6 — CockroachDB](docs/en/solutions/cockroachdb.md)** | [CockroachDB Docs](https://www.cockroachlabs.com/docs/stable/) | [`cockroachdb/cockroach`](https://github.com/cockroachdb/cockroach) | Clean-room Go distributed SQL engine speaking `pgwire` over `Pebble` Multi-Raft ranges (`RF=3`, `PC/EC`), enforcing strict `SERIALIZABLE` isolation (`40001` retries) by default. |
| **[#7 — Citus](docs/en/solutions/citus.md)** | [Citus Docs](https://docs.citusdata.com/en/stable/) | [`citusdata/citus`](https://github.com/citusdata/citus) | Pure PostgreSQL horizontal sharding extension (`PC/EC`) orchestrating Coordinator + Worker hash shards, 2PC distributed transactions/reference tables, and optional `Citus MX`. |
| **[#8 — OpenTenBase / Postgres-XL / XC](docs/en/solutions/opentenbase_pgxl.md)** | [OpenTenBase Docs](https://docs.opentenbase.org/) | [`OpenTenBase/OpenTenBase`](https://github.com/OpenTenBase/OpenTenBase) | Shared-nothing MPP PostgreSQL fork (`PC/EC`) with stateless Coordinators, sharded Datanodes, and a centralized Global Transaction Manager (`GTM`) for 2PC (XC retired, XL dormant). |
| **[#9 — Bucardo 5](docs/en/solutions/bucardo.md)** | [Bucardo Site](https://bucardo.org/) | [`bucardo/bucardo`](https://github.com/bucardo/bucardo) | External Perl daemon (`PA/EL`) capturing row changes using `PL/Perl` triggers into `bucardo_delta` tables for asynchronous PK-mandatory multi-master batch sync. |
| **[#10 — SymmetricDS](docs/en/solutions/symmetricds.md)** | [SymmetricDS Docs](https://symmetricds.org/docs/overview/) | [`jumpmindinc/symmetric-ds`](https://github.com/jumpmindinc/symmetric-ds) | Java JVM trigger-based asynchronous engine (`PA/EL`) staging changes in `sym_data` for heterogeneous (PG/MySQL/Oracle/SQLite) HTTP/HTTPS edge and mesh batch sync. |
| **[#11 — PgPool-II](docs/en/solutions/pgpool_ii.md)** | [PgPool-II Docs](https://www.pgpool.net/docs/latest/en/html/) | [`pgpool/pgpool2`](https://github.com/pgpool/pgpool2) | C SQL proxy supporting single-primary `streaming_replication` load balancing/Watchdog HA alongside fragile statement-broadcast `replication` and `snapshot_isolation` (`PC/EC`) modes. |
| **[#12 — AWS Aurora Limitless (& MM v1)](docs/en/solutions/aws_aurora_limitless.md)** | [AWS Aurora Limitless Docs](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/limitless.html) | Proprietary / N/A | Managed AWS sharded engine (`PC/EC`) pairing Transaction Routers, Data Access Shards, 4/6 AZ storage quorum, and Time Sync MVCC 2PC (superseding retired Aurora MM v1). |
| **[#13 — GCP Spanner PG & AlloyDB](docs/en/solutions/gcp_spanner_alloydb.md)** | [Spanner PG](https://cloud.google.com/spanner/docs/postgresql-interface) · [AlloyDB](https://cloud.google.com/alloydb/docs) | Proprietary / N/A | Contrasts Spanner PG Interface (`PGAdapter`, Multi-Paxos + TrueTime external consistency `PC/EC`) with AlloyDB's single-primary disaggregated storage and read pools. |
| **[#14 — Legacy Trigger Systems (EOL)](docs/en/solutions/legacy_triggers.md)** | [Slony-I](https://slony.info/) · [Londiste](https://wiki.postgresql.org/wiki/Londiste_Tutorial_%28Skytools_2%29) | [`slony1-engine`](https://github.com/ssinger/slony1-engine) · [`londiste`](https://github.com/pgq/londiste) · [`rubyrep`](https://github.com/rubyrep/rubyrep) | Retired/EOL pre-`pgoutput` trigger/queue replicators (`PA/EL`) — single-origin cascading Slony-I/Londiste+PGQ and abandoned JRuby RubyRep — retained as historical baselines. |
| **[#15a — PostgreSQL 17 Standalone](docs/en/solutions/pg17_standalone.md)** | [PG 17 Docs](https://www.postgresql.org/docs/17/index.html) | [`postgres/postgres`](https://github.com/postgres/postgres) | Single-writer PostgreSQL 17 control baseline using local WAL `fsync` (`CA`) with zero replication overhead to quantify multi-master coordination cost. |
| **[#15b — PG 17 Physical Streaming & Patroni](docs/en/solutions/pg17_physical_streaming_patroni.md)** | [PG 17 HA](https://www.postgresql.org/docs/17/high-availability.html) · [Patroni](https://patroni.readthedocs.io/en/latest/) | [`postgres/postgres`](https://github.com/postgres/postgres) · [`patroni/patroni`](https://github.com/patroni/patroni) | Single-primary physical block-level WAL streaming (`async` `PA/EL` or `sync` `PC/EC` `RPO=0`) orchestrated by Patroni, `etcd` Raft DCS, and HAProxy failover. |
| **[#16 — PG 17 Uni-Directional Logical](docs/en/solutions/pg17_logical_unidirectional.md)** | [PG 17 Logical Docs](https://www.postgresql.org/docs/17/logical-replication.html) | [`postgres/postgres`](https://github.com/postgres/postgres) | Built-in PG 17 `pgoutput` publish/subscribe row replication (`PA/EL`) decoupling storage and major versions (`T3`, zero-downtime upgrades, selective filtering). |
| **[#17 - PostgreSQL 18.6 Native Clustering (AIO, uuidv7, Streaming & Logical)](docs/en/solutions/pg18_native_clustering.md)** | [PG 18 Docs](https://www.postgresql.org/docs/18/index.html) | [`postgres/postgres`](https://github.com/postgres/postgres) | Core PG 18.6 target stack across all 5 native tiers adding AIO `worker`, default `data_checksums=on`, native `uuidv7()` active-active PKs, 7 `confl_*` counters, `substream=p`, and `42601` sequence sync deferral. |
| **[#18 - YT Cluster & YT Cluster Lite](docs/en/solutions/yt_cluster_lite.md)** | [YT Overview](https://dbinvent.com/30p) / [Docker Hub](https://hub.docker.com/r/dbinvent/yt) / [agent.md](https://dbinvent.com/agent.md) / [Jepsen](https://dbinvent.com/cluster/articles/jepsen) | [`DBinvent/yt-cluster-lite`](https://github.com/DBinvent/yt-cluster-lite) | Unmodified PG 18 + row triggers + Rust `ytserv` XA 2PC (`cc=half`), zero drift (`55409`/`40001`), `DROP EXTENSION` reversibility; MIT embedded leaf/ext vs `dbinvent/yt` PolyForm/Commercial. |
| **[#19 - PostgreSQL 19.0 Native Clustering (Sequences, REPACK, WAIT & AIO)](docs/en/solutions/pg19_native_clustering.md)** | [PG 19 Docs](https://www.postgresql.org/docs/19/index.html) | [`postgres/postgres`](https://github.com/postgres/postgres) | Core PG 19.0 target stack across all 5 native tiers adding dynamic `wal_level`, `FOR ALL SEQUENCES` / `REFRESH SEQUENCES`, `REPACK (CONCURRENTLY)`, `WAIT FOR LSN`, adaptive AIO, and `max_locks=128`. |

---

## Reproducible Lab Stacks, `multi-db-docker-env` Submodule & `Makefile`

PoC topologies, `T11–T18` suites, and V2 benchmarks use [`jmrenouard/multi-db-docker-env`](https://github.com/jmrenouard/multi-db-docker-env) (`env/multi-db-docker-env`, [docs](https://multi-db-docker-env.lightpath.fr/)). See [`stacks/README.md`](stacks/README.md) and `results/` for mappings and raw CSV/JSON data:

| Submodule Compose (`env/multi-db-docker-env/`) | Topology | Primary Images |
| :--- | :--- | :--- |
| `docker-compose-pg17-baseline.yml` | PG 17 Standalone & Sync Streaming | `postgres:17` |
| `docker-compose-pg-streaming.yml` / `pg-logical.yml` | PG 17 Async Streaming & Uni-Logical | `postgres:17` |
| `docker-compose-pg-birep.yml` | PG 17 Bidirectional (`origin=none`) + HAProxy | `postgres:17`, `haproxy:lts-alpine` |
| `docker-compose-pgedge.yml` | 3-Node pgEdge Spock `5.0.15` + Snowflake + HAProxy | `ghcr.io/pgedge/pgedge-postgres:19-spock5-minimal` |
| `docker-compose-bucardo.yml` | 2-Node PG 18 (`plperl`) + Bucardo `5.6.0` Daemon | `multi-db-bucardo-pg18:latest`, `multi-db-bucardo-daemon:latest` |
| `docker-compose-citus.yml` | Citus `15.0.0-pg19` (1 Coordinator + 2 Workers) | `citusdata/citus:15.0.0-pg19`, `haproxy:lts-alpine` |
| `docker-compose-yugabyte.yml` | 3-Node YugabyteDB RF=3 YSQL + DocDB + HAProxy `:15470` | `yugabytedb/yugabyte:2026.1.3.3-b3`, `haproxy:lts-alpine` |
| `docker-compose-cockroach.yml` | 3-Node CockroachDB `v26.4.3` RF=3 Multi-Raft + HAProxy `:15480` | `cockroachdb/cockroach:latest-v26.4`, `haproxy:lts-alpine` |
| `docker-compose-pg18-streaming.yml` | PG 18.6 Standalone, Async & Sync Streaming (`AIO worker`) | `postgres:18` (`18.6`) |
| `docker-compose-pg18-logical.yml` | PG 18.6 Uni-Directional Logical (`substream=p`, `pubgencols=s`) | `postgres:18` (`18.6`) |
| `docker-compose-pg18-birep.yml` | PG 18.6 Bidirectional Logical (`origin=none`, `uuidv7()`) + HAProxy | `postgres:18` (`18.6`), `haproxy:lts-alpine` |
| `docker-compose-pg19-streaming.yml` | PG 19.0 Standalone, Async & Sync Streaming (`WAIT FOR LSN`) | `postgres:19` (`19.0`) |
| `docker-compose-pg19-logical.yml` | PG 19.0 Uni-Directional Logical (`FOR ALL SEQUENCES`) | `postgres:19` (`19.0`) |
| `docker-compose-pg19-birep.yml` | PG 19.0 Bidirectional Logical (`origin=none`, `uuidv7()`) + HAProxy | `postgres:19` (`19.0`), `haproxy:lts-alpine` |
| `docker-compose-yt-cluster.yml` | 3-Node YT Cluster `1.21.23` (`yt_cluster` + `ytserv` XA 2PC) | `dbinvent/yt:1.21.23` (`PG 18.7`) |
| `docker-compose-patroni.yml` / `pgpool.yml` | Submodule HA (`#15b` Patroni + `etcd`, `#11` PgPool-II) | `patroni-rhel8-postgresql`, `postgres:19`, `multi-db-pgpool` |

### Common Commands

```bash
# Initialize the multi-db-docker-env Git submodule (16 PG Compose stacks; v2.8.0 benchmark harness)
make init-env
make help

# Run unit tests (security, math, 14 charts, dual-dataset 23-topology dashboard) and Compose/Bash lint
make test && make lint

# Run topology lifecycle, benchmarks (V1/V2 + PG 18.6 + PG 19.0 + YT + V5 Scale=20), charts, and dashboard
cp .env.example .env
make build-bench-image  # Build multi-db-pgbench-sysbench:latest from scripts/Dockerfile.bench
make up-pgedge && make test-pgedge && make down-pgedge
make bench-all && make bench-pg18 && make bench-pg19 && make bench-yt-cluster && make bench-optimized && make popularity && make charts && make dashboard
make docs-build && make docs-check    # Build & verify EN/FR MkDocs Material portal in site/
make pages-build && make pages-check  # Stage & verify offline GitHub Pages bundle in _site/
```

---

## Governance, Security & Honest Scope

- **Living Registers:** Every engineering decision, bug RCA, dead-end, and simplification is tracked in [`docs/ACTION_LOGBOOK.md`](docs/ACTION_LOGBOOK.md) and [`docs/RCA_REGISTER.md`](docs/RCA_REGISTER.md).
- **Credential Hygiene:** Repository files hold zero real passwords or host paths. Containers read defaults from [`.env.example`](.env.example).
- **Threats to Validity:** Local benchmarks share one 20-vCPU / 16.4 GiB NVMe host. We modeled WAN delay with `tc netem` (`25 ms`), not separate regions (see [Chapter 05](docs/en/05_poc_architectures_and_test_protocol.md)).

---

## Support & Attribution

**Jean-Marie Renouard** (`jmrenouard`) authors this series under the [MIT License](LICENSE). **LightPath** provides engineering and infrastructure support:

<p align="center"><sub>Supported by</sub></p>

<p align="center"><a href="https://www.lightpath.fr"><img alt="Supported by LightPath" src="assets/lightpath-logo-light.svg#gh-light-mode-only" width="145"></a></p>

<p align="center"><a href="https://www.lightpath.fr"><img alt="Supported by LightPath" src="assets/lightpath-logo-dark.svg#gh-dark-mode-only" width="145"></a></p>
