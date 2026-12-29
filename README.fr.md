<p align="center">
  <img alt="ClusterPostgreSQL-Series — Laboratoire Multi-Maîtres et Actif-Actif" src="assets/clusterpostgresql-series-logo.png" width="640">
</p>

# ClusterPostgreSQL-Series : Étude comparative, PoCs reproductibles et benchmarks PostgreSQL Multi-Maîtres

> **Auteur** : Jean-Marie Renouard (`jmrenouard`) | **Soutenu par** : [LightPath](https://www.lightpath.fr) | **Licence** : MIT | [English Version (`README.md`)](README.md)

[![Site Web de l'étude](https://img.shields.io/badge/site--web-postgresql--cluster.lightpath.fr-0088cc?style=flat-square)](https://postgresql-cluster.lightpath.fr/fr/)
[![Docs Lab Docker](https://img.shields.io/badge/lab--docker-multi--db--docker--env.lightpath.fr-0088cc?style=flat-square)](https://multi-db-docker-env.lightpath.fr/latest/fr/)

**Sites web :** [Étude Cluster PostgreSQL (`postgresql-cluster.lightpath.fr`)](https://postgresql-cluster.lightpath.fr/fr/) · [Explorateur en ligne](https://postgresql-cluster.lightpath.fr/dashboard/index.html) · [Labo Docker Multi-DB (`multi-db-docker-env.lightpath.fr`)](https://multi-db-docker-env.lightpath.fr/latest/fr/)

Ce dépôt présente une étude comparative de **16 solutions PostgreSQL** (7 familles, **20 fiches**) et **23 topologies Docker** (`10` PG 17/distribuées, `5` PostgreSQL 18.6, `5` PostgreSQL 19.0, `2` YT Cluster `1.21.23`, `cockroach-rc` avec [`jmrenouard/multi-db-docker-env`](https://github.com/jmrenouard/multi-db-docker-env) `v2.8.0`, `16` piles). La suite couvre **18 sondes (`L1–L8`, `T11–T18`)**, PG 18.6 AIO, PG 19.0 (`REPACK CONCURRENTLY`, `FOR ALL SEQUENCES`, `WAIT FOR LSN`), `uuidv7()`, conflits et `T_REVERT` YT Cluster. Nous publions **802 mesures brutes** (**397 baseline `PG_SCALE=2`** / **388 dédupliquées** + **405 V5 `PG_SCALE=20`**). Le dépôt inclut **22 entrées de télémétrie GitHub** (`19` publics + `3` fermés/managés), **14 graphiques `log10`** et [**`dashboard/index.html`**](dashboard/index.html).

---

## 1. Synthèse des résultats empiriques (`PG_SCALE = 2`)

Nous avons exécuté les tests séquentiellement sur hôte Docker WSL2 (20 vCPU, 16,4 Go RAM) dans un pont isolé sans biais NAT. Une clé primaire artificielle protège `pgbench_history`.

| Topologie | Famille (`#`) | Suite A : Single RW (TPS) | Suite B2 : Overlap RW (TPS) | Suite D : Hot 50c (TPS) | Dérive solde (`Suite D`) | Suite E : `sysbench` (TPS) | Suite F : `netem 25ms` (TPS) | Limites `SQLSTATE` vérifiées |
|:---|:---|---:|---:|---:|---:|---:|---:|:---|
| **`pg17-standalone`** | Baseline (`#15`) | 788,23 | 770,22 | 2 500,76 | **0** | 1 064,38 | N/A | `23505` |
| **`pg17-async-streaming`** | Stream Async (`#15`) | 542,93 | 546,39 | 2 122,43 | **0** | 849,55 | **567,81** | `25006` RO ; seq `66\|true` |
| **`pg17-sync-streaming`** | Stream Sync (`#15`) | 482,52 | 489,56 | 1 274,59 | **0** | 663,82 | **60,05** (-88 %) | `23505`, `25006` |
| **`pg17-logical`** | Logique Uni (`#16`) | 687,72 | 546,61 | 2 339,61 | **0** | 858,97 | **755,98** | `55000`, piège seq `23505` |
| **`pg-birep`** | Logique natif (`#1`) | 695,30 | 1 004,79 | 1 942,68 | **-107 336** (Diverge) | 882,73 | **617,50** | `23505`, `55000` |
| **`pgedge` (LWW)** | Extension (`#2`) | 665,73 | 1 017,54 | 1 989,65 | **-247 809** (Lost Upd.) | 961,57 | **713,82** | `23505` (`transdiscard`) |
| **`pgedge-delta-apply`** | CRDT (`#2`) | - | - | **2 050,63** | **0** (Exact x3 nœuds) | - | - | Protège `+delta` |
| **`bucardo`** | Triggers Perl (`#9`) | 642,69 | 991,07 | 982,18 | **-366 798** (Lost Upd.) | 874,65 | **514,83** | `23505`, rejet sans PK |
| **`citus`** | Sharding MPP (`#7`) | 292,14 | 285,81 | 1 381,76 | **0** | 72,58 | **18,84** (-94 %) | `0A000`, `40001` |
| **`yugabyte`** | Raft DocDB (`#5`) | 172,04 | 154,98 | 741,05 | **0** | 115,72 | **6,85** (-96 %) | `40001`, `23505`, `0A000` |
| **`cockroach`** | Raft Pebble (`#6`) | 145,25 | 139,50 | 371,27 | **0** | 102,99 | **21,24** (-85 %) | `40001`, `XCEXF`, `42601`, `57014` |

### Topologies cibles PostgreSQL 18.6 (`results/benchmark_pg18.csv`, `PG_SCALE = 2`)

Mesures séquentielles dans le même harnais Docker isolé sur `PostgreSQL 18.6 (Debian 18.6-1.pgdg13+2)` avec `io_method=worker` (`io_workers=3`) et `data_checksums=on` par défaut (voir [Fiche #17](docs/fr/solutions/pg18_native_clustering.md) et [Chapitre 12](docs/fr/12_clustering_postgresql_18_et_benchmarks.md)) :

| Topologie (`#17` PG 18.6) | `A_single_rw` (TPS) | `B2_overlap_rw` TPS (`Dérive`) | `D_hot_conflict` TPS (`Dérive`) | `E_sysbench_oltp_rw` TPS (`Échecs`) | `H_append_only_insert` (TPS) | `F_wan_netem_25ms` (TPS) | Limites `SQLSTATE` vérifiées |
|:---|---:|---:|---:|---:|---:|---:|:---|
| **`pg18-standalone`** | 766,25 | 844,49 (`0`) | 2 526,00 (`0`) | 1 047,13 (`63`) | 3 495,86 | N/A | `23505`, `42601` (`FOR ALL SEQUENCES`) |
| **`pg18-async-streaming`** | 600,34 | 559,02 (`0`) | 2 219,53 (`0`) | 943,75 (`63`) | 2 577,13 | **556,82** | `25006` RO, WAL seq `66\|true` |
| **`pg18-sync-streaming`** | 508,40 | 483,81 (`0`) | 1 176,21 (`0`) | 704,41 (`57`) | 1 499,93 | **51,72** | `25006`, gel `SyncRep`, `29,23` @ `50ms` |
| **`pg18-logical`** | 749,63 | 725,16 (`0`) | 2 747,94 (`0`) | 853,18 (`56`) | **3 635,17** | **735,02** | `23505`, `42601`, `55000` (`substream=p`) |
| **`pg18-birep`** (`uuidv7()`) | 841,13 | 1 244,22 (**`25 929`**) | 2 002,11 (**`-94 889`**) | 1 076,80 (`74`) | **1 988,61** | **814,63** | `23503`, `23505`, `42601`, `55000`, 7 `confl_*` |
| **`yt-cluster`** (`#18` `cc=half`) | 24,65 | 32,36 (`0`) | 50,69 (`0`) | `N/A` (`0A000`) | 58,07 | 2,02 | `0A000`, `40001`, `55409`, `57P03` (`T_REVERT` OK) |
| **`yt-cluster-async`** (`#18` `nodes>=0`) | 25,67 | 39,19 (`0`) | 50,90 (`0`) | `N/A` (`28,45` `E3`) | 58,16 | 5,08 | `0A000`, `40001`, `55409`, `57P03` (dérive `0`) |

*Note : `yt-cluster` / `yt-cluster-async` exécutés sur 3 nœuds `dbinvent/yt:1.21.23` (PG 18.7 + `yt_cluster 1.21` / `ytserv`, `results/benchmark_yt_cluster.csv`, `36` lignes sur 18 suites). Voir [Fiche #18](docs/fr/solutions/yt_cluster_lite.md) et [Chapitre 06 §7](docs/fr/06_resultats_tests_et_benchmarks.md).*

### Topologies cibles PostgreSQL 19.0 (`results/benchmark_pg19.csv`, `PG_SCALE = 2`)

Mesures séquentielles sur `PostgreSQL 19.0 (Debian 19.0-2.pgdg13+1)` avec AIO adaptative (`io_min_workers=2`, `io_max_workers=4`), `wal_level` dynamique, `REPACK (CONCURRENTLY)`, `WAIT FOR LSN` et `FOR ALL SEQUENCES` / `REFRESH SEQUENCES` (voir [Fiche #19](docs/fr/solutions/pg19_native_clustering.md) et [Chapitre 15](docs/fr/15_clustering_postgresql_19_et_benchmarks.md)) :

| Topologie (`#19` PG 19.0) | `A_single_rw` (TPS) | `B2_overlap_rw` TPS (`Dérive`) | `D_hot_conflict` TPS (`Dérive`) | `E_sysbench_oltp_rw` TPS (`Échecs`) | `H_append_only_insert` (TPS) | `F_wan_netem_25ms` (TPS) | Limites `SQLSTATE` vérifiées |
|:---|---:|---:|---:|---:|---:|---:|:---|
| **`pg19-standalone`** | 807,12 | 758,79 (`0`) | 2 945,63 (`0`) | 1 029,77 (`61`) | 3 143,38 | N/A | `23505` (`wal_level` dyn., `REPACK CONCURRENTLY`) |
| **`pg19-async-streaming`** | 654,64 | 546,99 (`0`) | 2 494,81 (`0`) | 975,45 (`65`) | 2 223,59 | **581,27** | `25006` RO, `WAIT FOR LSN=PASS`, seq `66\|true` |
| **`pg19-sync-streaming`** | 522,88 | 514,18 (`0`) | 862,82 (`0`) | 677,83 (`77`) | 1 695,89 | **37,12** | `25006` RO, `WAIT FOR LSN=PASS`, `26,44` @ `50ms` |
| **`pg19-logical`** | 776,64 | 766,29 (`0`) | 2 282,21 (`0`) | 936,42 (`61`) | **2 774,20** | **713,81** | `23505`, `55000` (`REFRESH SEQUENCES` `75\|true`) |
| **`pg19-birep`** (`uuidv7()`) | 752,48 | 1 020,99 (**`27 870`**) | 2 063,24 (**`-95 197`**) | 899,40 (`48`) | **2 335,14** | **783,78** | `23505`, `55000` (`L1` `23505` seq, `confl_*`) |

---

## 1b. Explorateur HTML interactif et graphiques logarithmiques (`log10`)

Ouvrez [**`dashboard/index.html`**](dashboard/index.html) hors-ligne (**bascule `PG_SCALE=2` (`388` lignes) / `PG_SCALE=20` (`405` lignes)**, vue `compare`). Explorez les 23 topologies (`YT vs Multi-Maître`), l'échelle `log10`, les matrices (`L1–L8`, `T11–T18`, `PG 18.6`, `PG 19.0`, `YT`), Popularité (22 entrées) et l'export CSV. Consultez les **14 graphiques** aux chapitres [09](docs/fr/09_methodologie_benchmarks_et_graphiques.md), [11](docs/fr/11_popularite_et_vitalite_ecosysteme.md), [12](docs/fr/12_clustering_postgresql_18_et_benchmarks.md), [15](docs/fr/15_clustering_postgresql_19_et_benchmarks.md), [06 §7–§9](docs/fr/06_resultats_tests_et_benchmarks.md) et [**13 (`PG_SCALE=20`)**](docs/fr/13_optimisation_production_et_benchmarks_realistes.md).

> **Portail Web & Sélecteur PACELC :** Visitez [**`postgresql-cluster.lightpath.fr`**](https://postgresql-cluster.lightpath.fr/fr/) ([Explorateur en ligne](https://postgresql-cluster.lightpath.fr/dashboard/index.html)) ou l'[**Explorateur GitHub Pages**](https://jmrenouard.github.io/ClusterPostgreSQL-Series/), ou ouvrez l'onglet **Sélecteur PACELC** en local pour classer les 22 topologies + variantes V5/CRDT (`24` lignes) selon `RPO`, `WAN RTT`, conflits d'écriture et `TCO`, avec commandes `Makefile` / `./mdb` copiables et fiches EN/FR.

![Débit Log10 toutes suites](assets/charts/chart_01_tps_log_all_suites.png)

![Latence Log10 toutes suites](assets/charts/chart_02_latency_log_all_suites.png)

![Streaming vs Logique vs Multi-Maîtres Log10](assets/charts/chart_06_streaming_vs_logical_vs_mm.png)

![Popularité Écosystème Étoiles et Forks Log10](assets/charts/chart_08_popularity_stars_forks_log.png)

![Commits et Vitalité Écosystème Log10](assets/charts/chart_09_popularity_commits_activity_log.png)

![Comparatif PostgreSQL 18.6 vs PostgreSQL 17.11 Log10](assets/charts/chart_10_pg18_vs_pg17_log.png)

![Comparatif YT Cluster vs Multi-Maîtres et Raft Log10](assets/charts/chart_11_yt_cluster_vs_multimaster_log.png)

![Comparatif Log10 Baseline vs Optimisé](assets/charts/chart_12_baseline_vs_optimized_log.png)

![Panorama Log10 Optimisé sur 23 Topologies](assets/charts/chart_13_optimized_all_topologies_log.png)

![Comparatif PostgreSQL 19.0 vs 18.6 vs 17 Log10](assets/charts/chart_14_pg19_vs_pg18_vs_pg17_log.png)

> **Synthèse V5 Optimisé (`PG_SCALE=20`, `405` lignes sur `23` topologies, `fsync=on`, `v2.8.0`) :** Les réglages durables (`fillfactor=90`, `wal_compression=lz4`, PG 18/19/YT `io_method=worker`, `-M prepared`, chauffe `5s`, Spock `delta_apply`, Citus `15.0` 1-shard, Yugabyte `2026.1.3.3` `RC + CACHE 1000` + `:15470`, CockroachDB `v26.4.3` `:15480` + `root` `PGOPTIONS` `cockroach-rc` (`READ COMMITTED`), YT `1.21.23` `YT_MAX_PREPARED=300` + Leader + hook `55409`) portent `pg18-birep` `G_c32` à `3 953,26 TPS` (`pg19-logical` `3 855,53`), gardent `pgedge` à **`0` dérive** (`2 293,45 TPS` `D`), accélèrent CockroachDB `v26.4.3` de **`2,43x`** en `A` (`352,47 TPS`, `0` retry `40001` pour `cockroach-rc` à `153,76 TPS` en `sysbench`), et placent `yt-cluster-async` `E4` à **`116 207,43 TPS`** (`0` dérive) — voir [Chapitre 13](docs/fr/13_optimisation_production_et_benchmarks_realistes.md).

### Trois conclusions clés
1. **L'illusion de la performance asynchrone** : En écriture concurrente (`B2` et `D`), les solutions LWW sans CRDT perdent jusqu'à **49,0 %** des mises à jour (`bucardo`: `-366 798`). Le mode natif `pg-birep` diverge aussi (`-107 336`). Seul **`spock.delta_apply`** (`#2`) préserve une dérive `0` à 2 050,63 TPS sur compteurs numériques.
2. **Le mur physique de la latence WAN** : L'injection de 25 ms de latence (`Suite F`) effondre les moteurs **PC/EC** (`yugabyte` à 6,85 TPS, `cockroach` à 21,24 TPS). `citus` chute à 18,84 TPS et `pg17-sync-streaming` à 60,05 TPS. À l'inverse, les piles asynchrones **PA/EL** restent entre 515 et 756 TPS localement.
3. **La robustesse du mono-primaire** : Hors besoin impératif d'écriture multi-régions ou de sharding massif, **Patroni + etcd + HAProxy (`#15`)** reste optimal. Il garantit 100 % de compatibilité PostgreSQL (`PostGIS`, `pgvector`, `SERIAL`, `LISTEN/NOTIFY`, `pg_advisory_lock`, PITR `pgBackRest`) sans conflit Write-Write.

---

## 2. Plan complet de l'étude (Français / Anglais)

Consultez le [Portail documentaire Diátaxis](docs/index.md) pour parcourir tutoriels, guides pratiques, références et explications.
Suivez le [Tutoriel 03](docs/fr/01-tutoriels/03-replication-bidirectionnelle-native-pg17-19.md), le [Guide 03](docs/fr/02-guides-pratiques/03-synchroniser-objets-speciaux-bidirectionnel.md) et la [Référence 01](docs/fr/03-reference/01-catalogue-objets-speciaux-bidirectionnels.md).

| # | Document Français (`docs/fr/`) | Document Anglais (`docs/en/`) | Thème couvert |
|:-:|:---|:---|:---|
| **00** | [Programme d'étude et glossaire](docs/fr/00_programme_etude_et_glossaire.md) | [Study Syllabus & Glossary](docs/en/00_study_syllabus_and_glossary.md) | Programme en 4 modules (01–16), labos Docker et glossaire de 47 termes |
| **01** | [Synthèse exécutive et taxonomie](docs/fr/01_synthese_et_taxonomie.md) | [Executive Summary & Taxonomy](docs/en/01_executive_summary_and_taxonomy.md) | Problématique WAL unique, taxonomie 7 familles / 15 solutions, Mermaid |
| **02** | [Fondements théoriques (CAP, PACELC, conflits)](docs/fr/02_fondements_theoriques_cap_pacelc_conflits.md) | [Theoretical Foundations](docs/en/02_theoretical_foundations_cap_pacelc_conflicts.md) | CAP/PACELC, 4 classes de conflits, équations RPO/RTO, RTT WAN, HLC |
| **03a** | [Catalogue : natif PG, extensions et baselines](docs/fr/03a_catalogue_natif_et_extensions.md) | [Native & Extension Solutions](docs/en/03a_solutions_native_and_extensions.md) | `#1` PG natif, `#2` pgEdge/Spock 5, `#3` pglogical 2, `#4` EDB PGD (Com.), `#15` Baselines |
| **03b** | [Catalogue : SQL distribué, MPP, triggers, Cloud](docs/fr/03b_catalogue_distribue_triggers_cloud.md) | [Distributed, Triggers & Cloud](docs/en/03b_solutions_distributed_triggers_cloud.md) | `#5` Yugabyte, `#6` Cockroach, `#7` Citus, `#8` OpenTenBase, `#9`–`#14` Triggers/Proxys/Cloud |
| **04** | [Étude comparative fonctionnelle (40 critères)](docs/fr/04_etude_comparative_fonctionnalites.md) | [Feature Comparison (40 Criteria)](docs/en/04_comprehensive_feature_comparison.md) | 6 matrices croisant les 18 solutions sur 40 critères techniques |
| **05** | [Architectures PoC et protocole de test](docs/fr/05_architectures_poc_et_protocole_de_test.md) | [PoC Architectures & Test Protocol](docs/en/05_poc_architectures_and_test_protocol.md) | Hôte WSL2, réseau Docker isolé, surrogate PK, protocoles 10/8 points, biais |
| **06** | [Résultats empiriques des tests et benchmarks](docs/fr/06_resultats_tests_et_benchmarks.md) | [Empirical Test & Benchmark Results](docs/en/06_empirical_test_and_benchmark_results.md) | Suites A–F (`pgbench`, `sysbench`, `netem 25ms`), `delta_apply`, dérives |
| **07** | [Guide de choix, anti-patterns et architecture](docs/fr/07_guide_de_choix_et_architecture_cible.md) | [Decision Framework & Guide](docs/en/07_decision_framework_and_production_guide.md) | Arbre de décision Mermaid, 5 anti-patterns, dimensionnement, PITR, migration |
| **08** | [Limites empiriques et modes de défaillance](docs/fr/08_limites_et_modes_de_defaillance.md) | [Limits & Failure Modes](docs/en/08_limits_and_failure_modes.md) | Catalogue `L1`–`L8` + `T11`–`T18`, `SQLSTATE` vérifiés (`23505`, `55000`, `40001`, `25006`) |
| **09** | [Méthodologie benchmarks et graphiques Log10](docs/fr/09_methodologie_benchmarks_et_graphiques.md) | [Benchmarks Methodology & Charts](docs/en/09_benchmarks_methodology_and_charts.md) | Protocole `pgbench`/`sysbench`/`netem`, échelles `log10`, 7 PNG et `dashboard/` |
| **10** | [Streaming Physique vs Logique vs Multi-Maîtres](docs/fr/10_comparatif_streaming_logique_multimaster.md) | [Streaming vs Logical vs Multi-Master](docs/en/10_streaming_vs_logical_vs_multimaster.md) | 5 niveaux, matrice 25 critères, piège séquences `23505`, upgrades PG 15->17->18 |
| **11** | [Popularité, Présence Git et Vitalité de l'Écosystème](docs/fr/11_popularite_et_vitalite_ecosysteme.md) | [Ecosystem Popularity & Vitality](docs/en/11_ecosystem_popularity_and_vitality.md) | Télémétrie GitHub API (22 entrées, 19 dépôts publics), étoiles, commits 12m, `chart_08`–`09` |
| **12** | [Évolution du Clustering PostgreSQL 18.6 et Benchmarks](docs/fr/12_clustering_postgresql_18_et_benchmarks.md) | [PostgreSQL 18.6 Clustering & Benchmarks](docs/en/12_postgresql_18_clustering_and_benchmarks.md) | PG 16->17->18, AIO `worker`/`io_uring`, `uuidv7()`, 7 `confl_*`, 87 mesures PG 18.6, `chart_10` |
| **13** | [Optimisation de Production et Benchmarks Réalistes (`PG_SCALE=20`)](docs/fr/13_optimisation_production_et_benchmarks_realistes.md) | [Production Tuning & Realistic Scale Benchmarks](docs/en/13_production_tuning_and_realistic_benchmarks.md) | `fillfactor=90`, `lz4`, `-M prepared`, `delta_apply`, Citus `15.0` 1-shard, CRDB `v26.4.3`/RC, PG 19.0, YT `1.21.23` (`v2.8.0`), `chart_12`–`13` |
| **14** | [Chiffrement Transparent (TDE) et Données au Repos](docs/fr/14_chiffrement_transparent_tde.md) | [Transparent Data Encryption (TDE)](docs/en/14_transparent_data_encryption_tde.md) | Hiérarchie `KEK`/`DEK`, `pg_tde` 2.1, KMS (`KMIP`/`OpenBao`/cloud) et matrice TDE sur 18 architectures |
| **15** | [Clustering PostgreSQL 19.0 et Benchmarks](docs/fr/15_clustering_postgresql_19_et_benchmarks.md) | [PostgreSQL 19.0 Clustering & Benchmarks](docs/en/15_postgresql_19_clustering_and_benchmarks.md) | `wal_level` dynamique, `FOR ALL SEQUENCES`, `REPACK`, `WAIT FOR LSN`, AIO, `87` mesures, `chart_14` |
| **16** | [Réplication logique bidirectionnelle native](docs/fr/16_replication_logique_bidirectionnelle_native.md) | [Native Bidirectional Logical Replication](docs/en/16_native_bidirectional_logical_replication.md) | PG 17–19, `origin = none`, amorçage, 10 objets spéciaux (`PASS=148`), triggers, LOBs |

---

## 2b. Catalogue des solutions et fiches techniques (`20` fiches FR + EN)

Chaque solution étudiée dispose d'une fiche technique d'environ 1 à 2 pages A4 en français (`docs/fr/solutions/`) et en anglais (`docs/en/solutions/`). Chaque fiche inclut des schémas Mermaid, les principes internes, les modes d'implémentation, les forces/faiblesses et les métriques vérifiées.

> **Désambiguïsation des ID (`#16` vs `#14`) :** `pg17-logical` porte l'ID **`#16`** (`N3`, réplication logique unidirectionnelle native), tandis que **`#14`** est réservé aux systèmes historiques à triggers (`Slony-I / Londiste / RubyRep`) ; certains tableaux CSV historiques mentionnent encore `#14 Baseline` pour `pg17-logical`.

| Solution et fiche dédiée | Lien produit / doc | Dépôt GitHub | Description brève |
| :--- | :--- | :--- | :--- |
| **[#1 — PG 17 Logique Bidirectionnelle](docs/fr/solutions/pg17_bidirectional_logical.md)** | [Doc PG 17](https://www.postgresql.org/docs/17/logical-replication-subscription.html) | [`postgres/postgres`](https://github.com/postgres/postgres) | Maillage actif-actif natif PG 16/17+ avec `origin = none` (`PA/EL`) sans extension externe, s'arrêtant sur collision `23505` faute de résolution automatique. |
| **[#2 — Plateforme pgEdge / Spock v5](docs/fr/solutions/pgedge_spock.md)** | [Doc pgEdge](https://docs.pgedge.com/) | [`pgEdge/spock`](https://github.com/pgEdge/spock) · [`snowflake`](https://github.com/pgEdge/snowflake) | Extension logique multi-maîtres open-source (`PA/EL`) intégrant résolution `LWW`, colonnes `CRDT` `delta_apply`, identifiants Snowflake et réplication DDL automatique. |
| **[#3 — pglogical 2](docs/fr/solutions/pglogical2.md)** | [Doc pglogical](https://www.enterprisedb.com/docs/pglogical/latest/) | [`2ndQuadrant/pglogical`](https://github.com/2ndQuadrant/pglogical) | Extension historique de réplication logique asynchrone (`PA/EL`) offrant jeux sélectifs, politiques de conflits et `replicate_ddl_command` sans CRDT. |
| **[#4 — EDB Postgres Distributed (PGD/BDR)](docs/fr/solutions/edb_pgd.md)** | [Doc EDB PGD](https://www.enterprisedb.com/docs/pgd/latest/) | Propriétaire / N/A | Plateforme commerciale `bdr` combinant réplication logique asynchrone/CRDT (`PA/EL`) et consensus Raft embarqué (`CAMO`, Eager, Write-Lead `PC/EC`) par `pgd-proxy`. |
| **[#5 — YugabyteDB (YSQL + DocDB)](docs/fr/solutions/yugabytedb.md)** | [Doc YugabyteDB](https://docs.yugabyte.com/) | [`yugabyte/yugabyte-db`](https://github.com/yugabyte/yugabyte-db) | SGBD SQL distribué (`PC/EC`) associant un fork C PostgreSQL (`YSQL`) au moteur transactionnel `DocDB` Raft par tablet (`RF=3`), horloge HLC et `READ COMMITTED` pessimiste. |
| **[#6 — CockroachDB](docs/fr/solutions/cockroachdb.md)** | [Doc CockroachDB](https://www.cockroachlabs.com/docs/stable/) | [`cockroachdb/cockroach`](https://github.com/cockroachdb/cockroach) | Moteur SQL distribué en Go compatible `pgwire` sur stockage `Pebble` Multi-Raft (`RF=3`, `PC/EC`), imposant l'isolation stricte `SERIALIZABLE` (boucles `40001`). |
| **[#7 — Citus](docs/fr/solutions/citus.md)** | [Doc Citus](https://docs.citusdata.com/en/stable/) | [`citusdata/citus`](https://github.com/citusdata/citus) | Extension pure PostgreSQL de sharding horizontal (`PC/EC`) orchestrant Coordinateur et Workers par hachage, 2PC distribué, tables de référence et routage `Citus MX`. |
| **[#8 — OpenTenBase / Postgres-XL / XC](docs/fr/solutions/opentenbase_pgxl.md)** | [Doc OpenTenBase](https://docs.opentenbase.org/) | [`OpenTenBase/OpenTenBase`](https://github.com/OpenTenBase/OpenTenBase) | Fork MPP *shared-nothing* (`PC/EC`) articulé autour de Coordinateurs, Datanodes shardés et d'un *Global Transaction Manager* (`GTM`) pour MVCC/2PC global (XC retiré, XL gelé). |
| **[#9 — Bucardo 5](docs/fr/solutions/bucardo.md)** | [Site Bucardo](https://bucardo.org/) | [`bucardo/bucardo`](https://github.com/bucardo/bucardo) | Daemon Perl externe (`PA/EL`) capturant les mutations par triggers `PL/Perl` dans `bucardo_delta` pour une synchronisation multi-maîtres asynchrone (PK obligatoire). |
| **[#10 — SymmetricDS](docs/fr/solutions/symmetricds.md)** | [Doc SymmetricDS](https://symmetricds.org/docs/overview/) | [`jumpmindinc/symmetric-ds`](https://github.com/jumpmindinc/symmetric-ds) | Moteur Java JVM asynchrone par triggers (`PA/EL`) accumulant les changements dans `sym_data` pour la synchronisation hétérogène par lots HTTP/HTTPS. |
| **[#11 — PgPool-II](docs/fr/solutions/pgpool_ii.md)** | [Doc PgPool-II](https://www.pgpool.net/docs/latest/en/html/) | [`pgpool/pgpool2`](https://github.com/pgpool/pgpool2) | Proxy SQL en C gérant répartition de charge et HA Watchdog en `streaming_replication` mono-primaire, ainsi que les modes diffusion SQL et `snapshot_isolation` (`PC/EC`). |
| **[#12 — AWS Aurora Limitless (& MM v1)](docs/fr/solutions/aws_aurora_limitless.md)** | [Doc AWS Limitless](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/limitless.html) | Propriétaire / N/A | Moteur shardé managé AWS (`PC/EC`) associant *Transaction Routers*, *Data Access Shards*, quorum stockage 4/6 AZ et MVCC Time Sync 2PC (succédant à Aurora MM v1 retiré). |
| **[#13 — GCP Spanner PG & AlloyDB](docs/fr/solutions/gcp_spanner_alloydb.md)** | [Spanner PG](https://cloud.google.com/spanner/docs/postgresql-interface) · [AlloyDB](https://cloud.google.com/alloydb/docs) | Propriétaire / N/A | Distingue l'interface PG de Cloud Spanner (`PGAdapter`, Multi-Paxos + TrueTime `PC/EC`) du modèle mono-primaire à stockage désagrégé d'AlloyDB. |
| **[#14 — Systèmes historiques à triggers (EOL)](docs/fr/solutions/legacy_triggers.md)** | [Slony-I](https://slony.info/) · [Londiste](https://wiki.postgresql.org/wiki/Londiste_Tutorial_%28Skytools_2%29) | [`slony1-engine`](https://github.com/ssinger/slony1-engine) · [`londiste`](https://github.com/pgq/londiste) · [`rubyrep`](https://github.com/rubyrep/rubyrep) | Réplicateurs historiques pré-`pgoutput` en fin de vie (`PA/EL`) — arbres mono-origine Slony-I/Londiste+PGQ et RubyRep abandonné — conservés à titre de référence historique. |
| **[#15a — PostgreSQL 17 Standalone](docs/fr/solutions/pg17_standalone.md)** | [Doc PG 17](https://www.postgresql.org/docs/17/index.html) | [`postgres/postgres`](https://github.com/postgres/postgres) | Ligne de base mono-écrivain PostgreSQL 17 sur WAL local (`CA`) sans surcharge de réplication, servant à mesurer le coût de coordination multi-maîtres. |
| **[#15b — PG 17 Streaming Physique & Patroni](docs/fr/solutions/pg17_physical_streaming_patroni.md)** | [PG 17 HA](https://www.postgresql.org/docs/17/high-availability.html) · [Patroni](https://patroni.readthedocs.io/en/latest/) | [`postgres/postgres`](https://github.com/postgres/postgres) · [`patroni/patroni`](https://github.com/patroni/patroni) | Streaming physique WAL par blocs mono-primaire (`async` `PA/EL` ou `sync` `PC/EC` `RPO=0`) orchestré par Patroni, `etcd` Raft et HAProxy. |
| **[#16 — PG 17 Logique Unidirectionnelle](docs/fr/solutions/pg17_logical_unidirectional.md)** | [Doc PG 17 Logique](https://www.postgresql.org/docs/17/logical-replication.html) | [`postgres/postgres`](https://github.com/postgres/postgres) | Réplication logique native unidirectionnelle par publication/abonnement (`pgoutput`, `PA/EL`) découplant stockage et versions majeures (`N3`, upgrades sans coupure). |
| **[#17 — Clustering Natif PostgreSQL 18.6 (AIO, uuidv7, Streaming & Logique)](docs/fr/solutions/pg18_native_clustering.md)** | [Doc PG 18](https://www.postgresql.org/docs/18/index.html) | [`postgres/postgres`](https://github.com/postgres/postgres) | Pile cible native PG 18.6 sur les 5 niveaux ajoutant AIO `worker`, `data_checksums=on`, clés `uuidv7()` actif-actif, 7 compteurs `confl_*`, `substream=p` et report `42601` de synchro des séquences. |
| **[#18 — YT Cluster & YT Cluster Lite](docs/fr/solutions/yt_cluster_lite.md)** | [Aperçu YT](https://dbinvent.com/30p) · [Docker Hub](https://hub.docker.com/r/dbinvent/yt) · [agent.md](https://dbinvent.com/agent.md) · [Jepsen](https://dbinvent.com/cluster/articles/jepsen) | [`DBinvent/yt-cluster-lite`](https://github.com/DBinvent/yt-cluster-lite) | PG 18 non modifié + triggers + daemon Rust `ytserv` XA 2PC (`cc=half`), dérive zéro (`55409`/`40001`), réversibilité `DROP EXTENSION` ; feuille/ext embarquée MIT vs `dbinvent/yt` PolyForm/Commercial. |
| **[#19 — Clustering Natif PostgreSQL 19.0 (Séquences, REPACK, WAIT & AIO)](docs/fr/solutions/pg19_native_clustering.md)** | [Doc PG 19](https://www.postgresql.org/docs/19/index.html) | [`postgres/postgres`](https://github.com/postgres/postgres) | Pile cible native PG 19.0 sur les 5 niveaux ajoutant `wal_level` dynamique, `FOR ALL SEQUENCES` / `REFRESH SEQUENCES`, `REPACK (CONCURRENTLY)`, `WAIT FOR LSN`, AIO adaptative et `max_locks=128`. |

---

## 3. Démarrage rapide, sous-module `multi-db-docker-env` et `Makefile`

Les piles opérationnelles, la suite étendue (`T11–T18`) et les benchmarks V2 s'appuient sur [`jmrenouard/multi-db-docker-env`](https://github.com/jmrenouard/multi-db-docker-env) sous **`env/multi-db-docker-env`** ([site doc](https://multi-db-docker-env.lightpath.fr/latest/fr/)). Voir [`stacks/README.md`](stacks/README.md) pour la délégation source unique de vérité et `results/` pour les jeux de données bruts.

### Commandes `Makefile` essentielles

```bash
make init-env        # Initialise le sous-module Git env/multi-db-docker-env (16 piles; harnais v2.8.0)
make test && make lint  # Valide gouvernance, sécurité, LaTeX, 14 graphiques, Bash et 16 Compose
cp .env.example .env
make build-bench-image  # Construit multi-db-pgbench-sysbench:latest (scripts/Dockerfile.bench)
make up-pgedge && make setup-pgedge && make test-pgedge && make down-pgedge
make bench-all && make bench-pg18 && make bench-pg19 && make bench-yt-cluster && make bench-optimized && make popularity && make charts && make dashboard
make pages-build && make pages-check  # Génère et vérifie le bundle statique hors-ligne GitHub Pages (_site/)
```

### Piles Docker disponibles (`env/multi-db-docker-env` `v2.8.0` — voir [`stacks/README.md`](stacks/README.md))

- `pg17-baseline` / `pg-streaming` / `pg-logical` (Standalone, Streaming Async/Sync, Logique Uni PG 17)
- `pg-birep` (`#1` PG 17 natif `origin = none`), `pgedge` (`#2` Spock 5.0.15 / PG 19 + Snowflake), `bucardo` (`#9` Bucardo 5.6.0 / PG 18)
- `citus` (`#7` Citus 15.0 / PG 19), `yugabyte` (`#5` YugabyteDB `2026.1.3.3-b3` RF=3 + HAProxy `:15470`), `cockroach` (`#6` CockroachDB `v26.4.3` RF=3 + HAProxy `:15480` + `cockroach-rc`)
- `patroni` (`#15b` Patroni PG 19 + `etcd v3.5.17` + HAProxy), `pgpool` (`#11` PgPool-II `4.7.4` PG 19 + Watchdog/HAProxy)
- `pg18-streaming` / `pg18-logical` / `pg18-birep` (PostgreSQL 18.6 : Standalone, Async/Sync, Logique Uni, BiRep `uuidv7()`)
- `pg19-streaming` / `pg19-logical` / `pg19-birep` (PostgreSQL 19.0 : Standalone, Async/Sync, Logique Uni `FOR ALL SEQUENCES`, BiRep `uuidv7()`)
- `yt-cluster` (`#18` YT Cluster `1.21.23` sur PG 18.7 : 3 nœuds `dbinvent/yt:1.21.23` XA 2PC `cc=half` / `nodes>=0`)

Les sorties brutes sont publiées dans `results/` (`benchmark_summary.csv`, `benchmark_extended_workloads.csv`, `benchmark_wan_sweep.csv`, `benchmark_concurrency_sweep.csv`, `benchmark_pg18.csv`, `benchmark_pg19.csv`, `benchmark_yt_cluster.csv`, `benchmark_optimized.csv`, `functional_limits_matrix.csv`, `extended_functional_matrix.csv`, `functional_limits_pg18.csv`, `functional_limits_pg19.csv`, `functional_limits_yt_cluster.csv`, `project_popularity.csv`).

---

## 4. Transparence méthodologique et gouvernance

- **Honnêteté expérimentale** : Les échecs et limitations (`XCEXF`, `0A000`, `55000`, `42601`, `57014`, perte de mises à jour en LWW) sont conservés tels quels dans les matrices et analysés sans masquage.
- **Registres vivants** : Les décisions, incidents et pistes d'évolution sont maintenus dans [docs/ACTION_LOGBOOK.md](docs/ACTION_LOGBOOK.md) et [docs/RCA_REGISTER.md](docs/RCA_REGISTER.md).
- **Licence** : Distribué sous licence MIT ([LICENSE](LICENSE)) - Copyright (c) 2026 Jean-Marie Renouard.

---

## 5. Soutien et attribution

**Jean-Marie Renouard** (`jmrenouard`) maintient cette série technique open-source sous licence [MIT](LICENSE), avec le soutien de **LightPath** :

<p align="center"><sub>Soutenu par</sub></p>

<p align="center"><a href="https://www.lightpath.fr"><img alt="Soutenu par LightPath" src="assets/lightpath-logo-light.svg#gh-light-mode-only" width="145"></a></p>

<p align="center"><a href="https://www.lightpath.fr"><img alt="Soutenu par LightPath" src="assets/lightpath-logo-dark.svg#gh-dark-mode-only" width="145"></a></p>
