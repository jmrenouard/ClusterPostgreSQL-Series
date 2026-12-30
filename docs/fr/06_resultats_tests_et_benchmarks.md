# Résultats empiriques des tests et benchmarks comparatifs

> **Auteur** : Jean-Marie Renouard (`jmrenouard`) - [LightPath](https://www.lightpath.fr) | **Licence** : MIT

Ce chapitre rapporte les mesures empiriques collectées séquentiellement dans notre laboratoire Docker WSL2 (20 vCPU, 16,4 Go RAM) à échelle uniforme (`PG_SCALE = 2`, soit $200\,000$ lignes `pgbench_accounts`, clé primaire artificielle `hid` sur `pgbench_history`).
Les jeux de données complets sont archivés dans `results/benchmark_summary.csv`, `results/benchmark_summary_part1.json` et `results/benchmark_summary_part2.json`.

---

## 1. Synthèse des suites TPC-B (`pgbench` A, B1, B2, C)

Les quatre premières suites comparent le débit sur un nœud (`A`), l'écriture disjointe (`B1`) et l'écriture chevauchante (`B2`).
La Suite `C` mesure la lecture pure (`16` clients).

| Topologie | A : Single RW (TPS / lat) | B1 : Disjoint RW (TPS / lat) | B2 : Overlap RW (TPS / lat) | Dérive B2 (`balance_drift`) | C : Read-Only 16c (TPS / lat) |
|:---|---:|---:|---:|---:|---:|
| **`pg17-standalone`** | 788,23 / 10,13 ms | 877,26 / 9,10 ms | 770,22 / 10,37 ms | **0** (Mono) | 40 865,51 / 0,36 ms |
| **`pg17-async-streaming`** | 542,93 / 14,72 ms | 546,05 / 14,62 ms | 546,39 / 14,62 ms | **0** (Async) | 38 179,27 / 0,40 ms |
| **`pg17-sync-streaming`** | 482,52 / 16,56 ms | 515,60 / 15,49 ms | 489,56 / 16,32 ms | **0** (Sync) | 34 744,97 / 0,44 ms |
| **`pg17-logical` (`#16`)** | 687,72 / 11,62 ms | 520,57 / 15,34 ms | 546,61 / 14,62 ms | **0** (Logique) | 35 414,57 / 0,43 ms |
| **`pg-birep` (`#1`)** | 695,30 / 11,49 ms | 903,34 / 8,84 ms | 1 004,79 / 7,95 ms | **+44 992 (Diverge)** | 36 037,71 / 0,42 ms |
| **`pgedge` LWW (`#2`)** | 665,73 / 12,00 ms | 907,42 / 8,80 ms | 1 017,54 / 7,85 ms | **-41 154 (Lost Upd.)** | 40 672,59 / 0,37 ms |
| **`bucardo` (`#9`)** | 642,69 / 12,43 ms | 816,62 / 9,78 ms | 991,07 / 8,06 ms | **-308 387 (Lost Upd.)** | 39 647,01 / 0,38 ms |
| **`citus` (`#7`)** | 292,14 / 27,35 ms | 279,05 / 28,63 ms | 285,81 / 27,96 ms | **0** (Converge) | 15 924,95 / 0,98 ms |
| **`yugabyte` (`#5`)** | 172,04 / 46,42 ms | 168,20 / 47,51 ms | 154,98 / 51,52 ms | **0** (Converge) | 11 582,07 / 1,37 ms |
| **`cockroach` (`#6`)** | 145,25 / 54,91 ms | 143,35 / 55,72 ms | 139,50 / 56,81 ms | **0** (148 retries `40001`) | 9 187,31 / 1,72 ms |

*Désambiguïsation des ID : `#16` (`N3`) désigne `pg17-logical` (le fichier historique `results/functional_limits_matrix.csv` mentionne `#14 Baseline`), tandis que `#14` est réservé aux systèmes historiques à triggers (`Slony-I / Londiste / RubyRep`).*

### Enseignements majeurs des suites A à C
1. **L'illusion de la vitesse en asynchrone sous chevauchement (`B2`)** : `pgedge` (1 017,54 TPS) et `pg-birep` (1 004,79 TPS) devancent `bucardo` (991,07 TPS) sur `B2`, car chaque nœud acquitte localement sans coordination.
  Mais le bilan comptable révèle l'ampleur de la corruption : `bucardo` perd/fausse le solde global de `-308 387` (`acc=256728` vs `exp_delta=565115`), `pgedge` LWW de `-41 154` (`1061503` vs `1102657`), et `pg-birep` laisse les deux nœuds diverger durablement (`node1=678983` vs `node2=593871`, `branches=-16153` vs `-34572`, `exp_delta=633991`).
2. **Convergence parfaite des systèmes à coordination** : `pg17-sync-streaming`, `citus`, `yugabyte` et `cockroach` maintiennent une dérive **rigoureusement nulle (`0`)**.
  Sous CockroachDB (`SERIALIZABLE`), `pgbench` absorbe 167 (`A`), 240 (`B1`) et 148 (`B2`) ré-essais `SQLSTATE 40001`.
3. **Coût de la réplication synchrone physique (`pg17-sync-streaming`)** : La garantie `RPO = 0` réduit le débit d'écriture de `38,8 %` (482,52 vs 788,23 TPS en Suite A).
  Le standby garde 34 745 TPS en lecture seule (`C`).

---

## 2. Suite D : Contention sur ligne chaude et validation de `spock.delta_apply`

La Suite D concentre 8 clients concurrents sur 50 comptes chauds (`aid = random(1, 50)`) durant 15 s (`+1..100` par transaction), maximisant la probabilité de collisions simultanées sur un même tuple.

| Topologie | TPS | Lat. moy. (ms) | p95 (ms) | Tx validées | Attendu (`exp_delta`) | Observé (`abalance`) | Dérive (`drift`) | Statut |
|:---|---:|---:|---:|---:|---:|---:|---:|:---|
| **`pg17-standalone`** | 2 500,76 | 3,180 | 4,647 | 37 473 | 1 880 824 | 1 880 824 | **0** | `PASS_SINGLE_PRIMARY` |
| **`pg17-logical`** | 2 339,61 | 3,392 | 5,109 | 35 150 | 1 772 514 | 1 772 514 | **0** | `PASS_SINGLE_PRIMARY` |
| **`pg17-async-streaming`** | 2 122,43 | 3,749 | 5,813 | 31 786 | 1 607 298 | 1 607 298 | **0** | `PASS_SINGLE_PRIMARY` |
| **`pgedge` (LWW défaut)** | 1 989,65 | 4,001 | 6,045 | 29 808 | 1 507 909 | 1 260 100 | **-247 809** | `LOST_UPDATE` (-16,4 %) |
| **`pgedge-delta-apply`** | **2 050,63** | 3,882 | 5,711 | 30 728 | **1 557 577** | **1 557 577 (x3)** | **0** | **`PASS_CONVERGED`** |
| **`citus`** | 1 381,76 | 5,775 | 8,784 | 20 719 | 1 052 350 | 1 052 350 | **0** | `PASS_CONVERGED` |
| **`bucardo`** | 982,18 | 8,135 | 17,521 | 14 728 | 747 939 | 381 141 | **-366 798** | `LOST_UPDATE` (-49,0 %) |
| **`pg17-sync-streaming`** | 1 274,59 | 6,263 | 9,656 | 19 103 | 960 772 | 960 772 | **0** | `PASS_SINGLE_PRIMARY` |
| **`pg-birep`** | 1 942,68 | 4,098 | 6,164 | 29 101 | 1 467 452 | n1=1360116 / n2=1360097 | **-107 336** | `DIVERGED` |
| **`yugabyte`** | 741,05 | 10,775 | 16,924 | 11 084 | 558 845 | 558 845 | **0** | `PASS_CONVERGED` |
| **`cockroach`** | 371,27 | 21,499 | 44,712 | 5 574 | 279 485 | 279 485 | **0** | `PASS_CONVERGED` |

### Preuve empirique du Delta-Apply CRDT
Sous LWW, `bucardo_latest` perd **49,0 %** (`-366 798` sur `747 939`), `pgedge` (`1 989,65 TPS`) perd **16,4 %** (`-247 809`), et `pg-birep` diverge (`1 360 116` vs `1 360 097`).
Avec `log_old_value = true` et `delta_apply_function = spock.delta_apply` sur `pgbench_accounts.abalance`, **`pgedge-delta-apply` maintient 2 050,63 TPS (+3,1 % vs LWW)**.
La dérive vaut exactement **`0`** sur les 3 nœuds (`1 557 577` partout).

---

## 3. Suite E (`sysbench`) et Suite F (`tc netem 25ms` simulé WAN)

La Suite E mesure un profil OLTP multi-requêtes (`sysbench oltp_read_write`, 4 tables $\times$ 10 000 lignes, 8 threads, 20 s).
La Suite F injecte **25 ms** de délai unidirectionnel (`tc qdisc ... netem delay 25ms`, ~50 ms RTT) sur les pairs.

| Topologie | E : `sysbench` TPS | E : `sysbench` QPS | E : Lat. avg / p95 | E : Erreurs ignorées | F : TPS sous `netem 25ms` | F : Lat. avg / p95 (`netem`) | Ratio F / A |
|:---|---:|---:|---:|---:|---:|---:|---:|
| **`pg17-standalone`** | 1 064,38 | 21 380,22 | 7,51 / 8,90 ms | 103 | N/A | N/A | N/A |
| **`pg17-async-streaming`** | 849,55 | 17 060,14 | 9,41 / 11,87 ms | 77 | **567,81** | 14,07 / 35,27 ms | +4,6 % |
| **`pg17-sync-streaming`** | 663,82 | 13 349,30 | 12,04 / 17,63 ms | 81 | **60,05** | 132,38 / 330,72 ms | **-87,6 %** |
| **`pg17-logical`** | 858,97 | 17 239,60 | 9,31 / 10,65 ms | 67 | **755,98** | 10,57 / 26,20 ms | +9,9 % |
| **`pg-birep` (`#1`)** | 882,73 | 17 724,83 | 9,05 / 12,08 ms | 78 | **617,50** | 12,94 / 32,14 ms | -11,2 % |
| **`pgedge` (`#2`)** | 961,57 | 19 304,29 | 8,31 / 10,09 ms | 81 | **713,82** | 11,19 / 26,80 ms | +7,2 % |
| **`bucardo` (`#9`)** | 874,65 | 17 548,76 | 9,14 / 11,45 ms | 62 | **514,83** | 15,52 / 43,33 ms | -19,9 % |
| **`citus` (`#7`)** | 72,58 | 1 456,92 | 110,05 / 132,49 ms | 6 (sur 1 466 ; 1 460 val.) | **18,84** | 420,52 / 863,51 ms | **-93,6 %** |
| **`yugabyte` (`#5`)** | 115,72 | 2 315,19 | 68,96 / 90,78 ms | **1** (sur 2 326 ; 2 325 val.) | **6,85** | 1 131,76 / 2 984,07 ms | **-96,0 %** |
| **`cockroach` (`#6`)** | 102,99 | 3 677,03 | 77,53 / 204,11 ms | **1 715** (sur 3 782 ; 2 067 val.) | **21,24** | 372,83 / 2 078,04 ms | **-85,4 %** (25 retries) |

### Analyse de l'effondrement WAN et du comportement `sysbench`
1. **Validation physique de l'équation WAN (`Suite F`)** : L'ajout de 25 ms effondre toute architecture **PC/EC** (`yugabyte` 172,04 -> **6,85 TPS**, `-96,0 %`, `p95` `2,98 s`).
  `cockroach` tombe à **21,24 TPS** (`p95` `2,08 s`), `citus` à **18,84 TPS** (`p95` `863,51 ms`) et `pg17-sync-streaming` à **60,05 TPS**.
  À l'opposé, les architectures **PA/EL** (`pg17-logical` 755,98 TPS, `pgedge` 713,82 TPS, `pg-birep` 617,50 TPS, `bucardo` 514,83 TPS) conservent une latence locale sous 16 ms.
2. **Piège `sysbench` sous `SERIALIZABLE` (`Suite E`)** : `pgbench --max-tries=100` gère les ré-essais `40001` sur CockroachDB.
  À l'inverse, `sysbench oltp_read_write` ne ré-essaie pas et subit **1 715 erreurs** (`tx_failed`), limitant le débit à 102,99 TPS (`p95` `204,11 ms`).
  Sous `yugabyte` (`read_committed` activé dans l'image `2026.1.3.0`), le mode *Wait-on-Conflict* absorbe la charge avec **1 seule erreur ignorée** (`2 325` val.), au prix d'une latence moyenne de 68,96 ms.
3. **Surcharge de coordination multi-requêtes** : Sur `citus`, une transaction TPC-B modifie `accounts`, `tellers` et `branches` sur plusieurs workers.
  Ce coût d'orchestration limite le débit local à 292,14 TPS (`A`) et 72,58 TPS (`E`), vs 788,23 TPS (`A`) en standalone.

---

## 4. Synthèse visuelle : Débit local vs WAN vs Intégrité comptable

- **Zone à risque silencieux** (`#1`, `#2 LWW`, `#9`) : Débit local élevé et insensibilité au RTT WAN, mais **dérive financière garantie** dès que deux nœuds écrivent sur des clés communes.
- **Compromis applicatif ciblé** (`#2 Spock Delta-Apply`) : Garde les performances locales avec une dérive nulle sur les compteurs CRDT.
  N'offre toutefois aucune cohérence globale sur FK ou `UNIQUE`.
- **Zone ACID distribuée** (`#5`, `#6`, `#7`, `#15 sync`) : Intégrité comptable stricte (`balance_drift = 0`), mais soumission directe aux lois de la latence RTT inter-nœuds et obligation d'implémenter le retry `40001` pour les moteurs optimistes/sérialisables.

---

## 5. Balayages étendus V2 (`E2–E4`, `H`, WAN `10/25/50 ms`, `c=1..32`) et Graphiques Log10

Les 187 mesures sur 10 topologies (`benchmark_extended_workloads.csv`, `benchmark_wan_sweep.csv`, `benchmark_concurrency_sweep.csv`) confirment ces tendances.
Consultez le [Chapitre 09](09_methodologie_benchmarks_et_graphiques.md), le [Chapitre 10](10_comparatif_streaming_logique_multimaster.md) et [**`dashboard/index.html`**](../../dashboard/index.html) :

- **`sysbench` étendu (`E2–E4`) et `H_append_only` :** PG natif atteint `1 235–1 723` (`E2`), `927–2 167` (`E3`, `pg17-sync` `926,85`) et `91 698–120 460 TPS` (`E4`).
  Les moteurs distribués atteignent `66–650` (`E2`), `344–612` (`E3`) et `9 731–15 496 TPS` (`E4`).
  L'append-only (`H`) brille sur `yugabyte` (`3 098,21 TPS`) et `pg-birep` (`2 257,24`) près de `standalone` (`3 344,79`).
- **Balayage WAN (`10 -> 25 -> 50 ms`) :** Les piles asynchrones restent stables (`pg17-async` `541,2->567,8->462,8`, `pgedge` `766->714->642`, `bucardo` `656,6->514,8->684,1 TPS`), tandis que les moteurs `PC/EC` décrochent (`pg17-sync` `122,2->60,1->17,7`, `citus` `43,9->18,8->10,3`, `cockroach` `40,8->21,2->7,4`, `yugabyte` `16,1->6,9->3,4 TPS`, `p95 = 4 962,9 ms`).
- **Concurrence (`c = 1..32`) :** `standalone` grimpe de `408` à `783 TPS`, et `pg17-sync` culmine à `c = 8` (`410,5`, puis `295,5 TPS` à `c = 32`).
  `cockroach` culmine à `c = 16` (`165,03`) puis recule à `127,66 TPS` (`300` retries, `p95 = 1 203 ms`) à `c = 32`.

![Débit Log10 toutes suites](../../assets/charts/chart_01_tps_log_all_suites.png)
![Latence Log10 toutes suites](../../assets/charts/chart_02_latency_log_all_suites.png)
![Sensibilité WAN Log10](../../assets/charts/chart_04_wan_netem_sweep_log.png)
![Intégrité vs Débit](../../assets/charts/chart_07_integrity_vs_throughput.png)

---

## 6. Extension V3 : Benchmarks PostgreSQL 18.6 et Vitalité de l'Écosystème

- **Face-à-face PostgreSQL 18.6 ([Ch. 12](12_clustering_postgresql_18_et_benchmarks.md)) :** **87 mesures séquentielles supplémentaires** sur les 5 piles natives PG 18.6 ([`results/benchmark_pg18.csv`](../../results/benchmark_pg18.csv), [`results/functional_limits_pg18.csv`](../../results/functional_limits_pg18.csv)) évaluent l'AIO (`-18,5 %` sur scan froid), `data_checksums=on`, `substream=p` et `uuidv7()`.
  En `H_append_only`, `pg18-birep` atteint **`1 988,61 TPS`** (`1,33x` vs `pg18-sync-streaming` `1 499,93`) et `pg18-logical` **`3 635,17 TPS`** (`+22,3 %` vs PG 17 `2 971,58`).
  `pg18-sync-streaming` gagne `+5,4 %` en `A` (`508,40`) et `+25,6 %` en `E3` (`1 163,78`), avec `T11` à **`85 858 lignes/s`** (`pg18-logical`) et **`80 729 lignes/s`** (`pg18-async-streaming`).
- **Vitalité Git et graphiques Log10 V3 ([Ch. 11](11_popularite_et_vitalite_ecosysteme.md)) :** Croisez performances et cadence d'ingénierie GitHub (`22` entrées) avec [`chart_08_popularity_stars_forks_log.png`](../../assets/charts/chart_08_popularity_stars_forks_log.png), [`chart_09_popularity_commits_activity_log.png`](../../assets/charts/chart_09_popularity_commits_activity_log.png) et [`chart_10_pg18_vs_pg17_log.png`](../../assets/charts/chart_10_pg18_vs_pg17_log.png).

---

## 7. Extension V4 : YT Cluster 1.21.23 (`cc=half` et `cc=nodes>=0`) vs Multi-Maîtres et Raft (18/18 Suites)

La complétion des **36 lignes** de [`results/benchmark_yt_cluster.csv`](../../results/benchmark_yt_cluster.csv) (`18` `yt-cluster` + `18` `yt-cluster-async` sur `dbinvent/yt:1.21.23`, PG 18.7, [Fiche #18](solutions/yt_cluster_lite.md)) couvre 18 suites.
Elle compare YT à `pg18-birep`, `pgedge` (LWW), `yugabyte` et `cockroach` :

| Topologie (`PG_SCALE=2`) | `A` RW (`c=8`) | `B1` Disjoint | `B2` Overlap (`Dérive`) | `D` Chaud 50 (`Dérive`) | `C` RO (`c=16`) | `E1` SB RW | `E3` SB WO | `E4` Point Sel | `H` Append `uuidv7()` | WAN `10->25->50ms` | `G` `c=1->4->32` |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`yt-cluster`** (`cc=half`) | `24,65` | `49,87` | `32,36` (`0`) | `50,69` (`0`) | `39 071,39` | `N/A (lim)` | `N/A (lim)` | `107 903,42` | `58,07` | `4,68->2,02->1,31` | `30,47->27,01->23,32` |
| **`yt-cluster-async`** (`nodes>=0`) | **`25,67`** | **`52,25`** | **`39,19`** (`0`) | **`50,90`** (`0`) | `39 024,70` | `N/A (lim)` | **`28,45`** | **`125 262,95`** | **`58,16`** | `10,18->5,08->2,63` | `31,14->27,32->17,37` |
| **`pg18-birep`** (`origin=none`) | `841,13` | `984,19` | `1 244,22` (`25 929`) | `2 002,11` (**`-94 889`**) | `46 349,54` | `1 076,80` | `2 009,80` | `135 820,26` | `1 988,61` | `756,30->814,63->778,97` | `370,88->668,25->785,37` |
| **`pgedge`** (`Spock LWW`) | `665,73` | `907,42` | `1 017,54` (`-41 154`) | `1 989,65` (**`-247 809`**) | `40 672,59` | `961,57` | `1 626,68` | `120 460,48` | `2 084,29` | `765,71->713,82->641,94` | `368,05->762,83->827,24` |
| **`yugabyte`** (`DocDB Raft`) | `172,04` | `168,20` | `154,98` (`0`) | `741,05` (`0`) | `11 582,07` | `115,72` | `381,18` | `12 080,84` | **`3 098,21`** | `16,05->6,85->3,36` | `83,08->174,11->102,56` |
| **`cockroach`** (`Pebble Raft`) | `145,25` | `143,35` | `139,50` (`0`) | `371,27` (`0`) | `9 187,31` | `102,99` | `343,83` | `9 731,32` | `654,63` | `40,76->21,24->7,36` | `75,12->150,01->127,66` |

![Comparatif YT Cluster vs Multi-Maîtres et Raft Log10](../../assets/charts/chart_11_yt_cluster_vs_multimaster_log.png)

### Quatre enseignements empiriques sur YT Cluster
1. **Sync vs Async dans YT Cluster :** Passer de `cc=half` à `cc=nodes>=0` accélère le WAN **`2,0x` à `2,5x`** (`10ms : 4,68->10,18`, `25ms : 2,02->5,08`, `50ms : 1,31->2,63 TPS`).
  `E3` atteint `28,45 TPS` avec **`0` dérive**.
  Le coût reste plus de retries (`B2` : `341` vs `261`, `G_c32` : `44` vs `97`) et `RPO > 0`.
2. **Lectures au niveau de PG natif (`125,3k` `E4`), écritures en retrait face à Raft :** Les lectures atteignent **`125 262,95 TPS`** (`E4`, `12,9x` CockroachDB) et `39 071,39 TPS` (`C`).
  Le checkin `ytserv` place `yt-cluster` (`cc=half`) sous CockroachDB en `A` (`24,65` vs `145,25 TPS`) et `14,6x` sous YugabyteDB en `D` (`50,69` vs `741,05`).
  Pourtant YT garde `0` dérive face à `pg18-birep` (`-94 889`) et `pgedge` LWW (`-247 809`).
3. **Affinité Leader WAN et limites `sysbench` `E1`/`E3` (`0A000` / `55409`) :** Sur WAN (`10/25/50 ms`), `yt-cluster` chute `4,68 -> 2,02 -> 1,31 TPS`.
  Le mode `yt-cluster-async` paie le checkin Leader (`10,18 -> 5,08 -> 2,63 TPS`).
  En `E1`, `SQLSTATE 0A000` (`SAVEPOINT` absent) déclenche `EXPECTED_LIMITATION_UNSUPPORTED`.
  Sous `cc=nodes>=0`, `E3` atteint **`28,45 TPS`** (`0` dérive).
4. **Traçabilité visuelle sur 22 topologies :** Les 22 topologies de base (`397` brutes / `388` dédupliquées) figurent dans [`chart_01`](../../assets/charts/chart_01_tps_log_all_suites.png)–[`chart_07`](../../assets/charts/chart_07_integrity_vs_throughput.png) (`PG17–19` + `YT`).
  Le filtrage interactif passe par [`dashboard/index.html`](../../dashboard/index.html) et la lignée CSV au [Chapitre 09](09_methodologie_benchmarks_et_graphiques.md).

---

## 8. Synthèse V5 des benchmarks optimisés de production (`PG_SCALE=20`, `v2.8.0`, `405` lignes)

Dans `env/multi-db-docker-env` **`v2.8.0`**, [`scripts/bench_pg_optimized_runner.sh`](https://github.com/jmrenouard/multi-db-docker-env) a réexécuté toutes les suites sous **réglages durables de production** (`fsync=on`, `PG_SCALE=20` = `2M` comptes, `sysbench` `4x25k`, `pgbench -M prepared --max-tries=200`, `WARMUP_S=5`, `fillfactor=90`, `wal_compression=lz4`, PG 18/19/YT `io_method=worker`, Spock `delta_apply`, Citus `15.0` colocalisation 1-shard, Yugabyte `2026.1.3.3` `RC` + `CACHE 1000` + HAProxy `:15470`, CockroachDB `v26.4.3` HAProxy `:15480` + `cockroach-rc` `root` `PGOPTIONS` (`READ COMMITTED`), YT `1.21.23` `YT_MAX_PREPARED=300` + affinité Leader + hook Lua `55409`), ajoutant **405 lignes** sur **23 topologies** dans [`results/benchmark_optimized.csv`](../../results/benchmark_optimized.csv) ([log v2.6.1 archivé](../../results/logs/benchmark-optimized.log), [log v2.8.0 `pg19-birep`](../../results/logs_optimized/pg19-birep.log), [`pg19-standalone`](../../results/logs_optimized/pg19-standalone.log), [log `yt-cluster`](../../results/logs_optimized/yt-cluster.log)).
Le cahier complet figure au [**Chapitre 13 — Optimisation de Production et Benchmarks Réalistes**](13_optimisation_production_et_benchmarks_realistes.md).

![Comparatif Log10 Baseline vs Optimisé](../../assets/charts/chart_12_baseline_vs_optimized_log.png)
![Panorama Log10 Optimisé sur 23 Topologies](../../assets/charts/chart_13_optimized_all_topologies_log.png)

| Mesure représentative (`PG_SCALE=2 -> 20`) | Baseline (`Scale=2`) | Optimisé (`Scale=20`) | Gain et levier technique |
| :--- | :---: | :---: | :--- |
| **`pgedge`** (`A_single_rw` / `D_hot_conflict`) | `665.73` / `1989.65` (`-247809`) | **`1784.63`** / **`2293.45`** (**`0` dérive**) | **`2.68x`** (`A`), **`0` dérive** avec `spock.delta_apply` face à `pg18-birep` (`-123160`) |
| **`pg18-birep`** / **`pg-birep`** (`G_conc_c32`) | `785.37` / `809.27` | **`3953.26`** / **`1680.20`** | **`5.03x`** / **`2.08x`** (`-M prepared` + `fillfactor=90` + WAL `lz4`) |
| **`pg18-sync-streaming`** (`F_25ms` WAN / `c=32`) | `51.72` (`p95 400.47ms`) / `401.99` | **`184.56`** (`p95 71.59ms`) / **`1767.30`** | **`3.57x`** WAN (`p95` `5.6x` plus rapide), **`4.40x`** (`G_conc_c32`) |
| **`pg19-logical`** / **`pg19-birep`** (`A` / `c=32`) | `776.64` / `752.48` | **`1607.88`** / **`1699.28`** (`3855.53` / `3345.89`) | **`2.07x`** / **`2.26x`** (`A`), PG 19 AIO + WAL `lz4` |
| **`citus` `15.0`** (`A_single_rw` / `G_c32` / `E_sb`) | `292.14` / `313.46` / `72.58` | **`449.05`** / **`1059.54`** / `69.67` | **`1.54x`** / **`3.38x`** (colocalisation 1-shard, scan `4x25k` `sb`) |
| **`yugabyte`** (`A_single_rw` / `G_c32` / `H_app`) | `172.04` / `102.56` / `3098.21` | **`296.80`** / **`566.21`** / **`3117.98`** | **`1.73x`** (`A`), **`5.52x`** (`G_c32`), `RC + CACHE 1000 + :15470` |
| **`cockroach` `v26.4.3`** (`A_single_rw` / `G_c32`) | `145.25` (`v24.3`) / `127.66` | **`352.47`** (`rt=0`) / **`459.20`** | **`2.43x`** (`p95 203.45->50.21ms`), **`3.60x`** avec HAProxy `:15480` |
| **`cockroach-rc`** (`E_sysbench_rw` vs CRDB) | `102.99` (`fl=1715`) / `115.25` (`rt=834`) | **`153.76`** (`fl=0, rt=0`, `p95 82.96ms`) | **`1.49x`** vs base, **`1.33x`** vs `v26.4.3` Serializable (`0` retry `40001`) |
| **`yt-cluster`** / **`-async`** (`A` / `E4` / `H`) | `24.65` / `125262.95` / `58.16` | **`27.74`** / **`116207.43`** / **`58.17`** | **`1.13x`** (`yt` `A`), `0.14ms` moy. / `0.32ms` `p95` (`E4`) |

### Enseignements clés de la campagne `PG_SCALE=20`
1. **Préparé + HOT + `lz4` dominent sur PG natif :** Sans re-parsing et avec HOT, PG 17–19 async/logique/mono + Spock atteint `1343.46–1912.36 TPS` (`A`).
  En `G_conc_c32`, le débit grimpe à `1680.20–3953.26 TPS` malgré `2M` de comptes (`10x`).
2. **`delta_apply` préserve `0` dérive là où LWW échoue encore :** À `2293.45 TPS` sur `D_hot_conflict`, `pgedge` garde **`0` dérive** (`B2` et `D`).
  En face, `pg-birep` (`-108117`), `pg18-birep` (`-123160`), `pg19-birep` (`-103725`) et `bucardo` (`-345485`) perdent des incréments.
3. **HAProxy + RC propulsent le SQL distribué (`1,5x–5,5x`), hors scans `4x25k` :** CockroachDB `v26.4.3` + `cockroach-rc` suppriment les aborts `40001` (`rt=0`) sous `sysbench`.
  Des tables `sysbench` `2.5x` plus grandes (`100k` lignes) bornent les scans sur `citus` (`69.67 TPS`) et `yugabyte` (`71.80 TPS`).
4. **Traçabilité duale complète (`802` mesures brutes) :** Comparez Baseline (`397` / `388` dédupliquées sur `22` topologies) et Optimisé (`405` lignes sur `23` topologies) dans [**`dashboard/index.html`**](../../dashboard/index.html) et retrouvez les recettes au [**Chapitre 13**](13_optimisation_production_et_benchmarks_realistes.md) et au [**Chapitre 09**](09_methodologie_benchmarks_et_graphiques.md).

---

## 9. Extension V6 : Benchmarks PostgreSQL 19.0 ([Ch. 15](15_clustering_postgresql_19_et_benchmarks.md))

[`results/benchmark_pg19.csv`](../../results/benchmark_pg19.csv) (`87` lignes) et [`results/functional_limits_pg19.csv`](../../results/functional_limits_pg19.csv) (`5` lignes, [Fiche #19](solutions/pg19_native_clustering.md)) ajoutent les mesures natives PostgreSQL 19.0 sur 5 modes (`87` baseline + `87` optimisées).
On relève `pg19-standalone` (`807.12 A` / `49675.45 C`), `pg19-logical` (`776.64 A`, `FOR ALL SEQUENCES` / `REFRESH SEQUENCES`), `pg19-birep` (`752.48 A`, `-95197` dérive `D`, `3345.89` `c32`) et `pg19-sync-streaming` (`522.88 A`, `WAIT_FOR_LSN`, `REPACK (CONCURRENTLY)`).

![PostgreSQL 19.0 vs 18.6 vs 17 Log10](../../assets/charts/chart_14_pg19_vs_pg18_vs_pg17_log.png)
