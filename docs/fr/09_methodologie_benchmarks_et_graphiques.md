# 09 — Méthodologie des Benchmarks, Charges et Graphiques Logarithmiques

**Série :** Architectures PostgreSQL Multi-Maîtres & Active-Active  
**Auteur :** Jean-Marie Renouard (`jmrenouard`) — [LightPath](https://www.lightpath.fr)  
**Licence :** MIT License  
**Langue :** [English version](../en/09_benchmarks_methodology_and_charts.md)

---

## 1. Harnais d'exécution et isolation expérimentale

Cinq scripts de `env/multi-db-docker-env` (`v2.4.1` -> **`v2.8.0`**) produisent **802 lignes brutes** sur hôte Docker WSL2 (20 vCPU, 16,4 Gio RAM).
Ils collectent **397 lignes baseline** à `PG_SCALE=2` (**388 dédupliquées**, **22 topologies**) et **405 lignes V5 optimisées** à `PG_SCALE=20` (**23 topologies**, incl. `cockroach-rc` et `pg19-*`) :
- `scripts/bench_pg_v2_runner.sh` : **187 lignes** sur 10 topologies PG 17 et SQL distribué (`results/benchmark_summary.csv` `70`, `results/benchmark_extended_workloads.csv` `40`, `results/benchmark_wan_sweep.csv` `27`, `results/benchmark_concurrency_sweep.csv` `50`).
- `scripts/bench_pg18_runner.sh` : **87 lignes** sur 5 topologies natives PG 18.6 (`results/benchmark_pg18.csv`).
- `scripts/bench_pg19_runner.sh` : **87 lignes** sur 5 topologies natives PG 19.0 (`results/benchmark_pg19.csv`, [Ch. 15](15_clustering_postgresql_19_et_benchmarks.md)).
- `scripts/bench_yt_runner.sh` : **36 lignes** (`18` `yt-cluster` `cc=half` + `18` `yt-cluster-async` `cc=nodes>=0`) sur 3 nœuds PG 18.7 (`results/benchmark_yt_cluster.csv`).
- `scripts/bench_pg_optimized_runner.sh` (`v2.8.0`) : **405 lignes** sur **23 topologies** à `PG_SCALE=20`, `sysbench 4x25k`, `pgbench -M prepared --max-tries=200`, `WARMUP_S=5`, `fillfactor=90` et `fsync=on` (`results/benchmark_optimized.csv`, [Ch. 13](13_optimisation_production_et_benchmarks_realistes.md)).

- **Isolation stricte :** Une seule pile tourne à la fois (`up -> setup -> chauffe -> suites -> down -v`) pour exclure toute contention RAM/NVMe entre RocksDB, Pebble, `ytserv` et `shared_buffers`.
- **Zéro biais NAT :** `pgbench` et `sysbench` tournent dans un conteneur éphémère `bench_client` (`multi-db-pgbench-sysbench:latest`) relié au pont Docker interne de chaque cluster (`--cap-add NET_ADMIN`).
- **Parité de jeu et réconciliation :** Les baselines tournent à `PG_SCALE = 2` (`200 000` comptes, `sysbench 4x10k`), tandis que V5 passe à `PG_SCALE = 20` (`2 000 000` comptes, `sysbench 4x25k`).
  Entre chaque suite d'écriture, `reset_ds()` réinitialise les soldes.
  Ensuite, `conv_chk()` contrôle `SUM(abalance) - SUM(delta)` sur chaque nœud (`balance_drift`).
- **Latence exacte (`p95`) :** Les journaux par transaction (`pgbench -l`) fournissent moyenne, écart-type et 95e centile (`lat_p95_ms`).

---

## 2. Adaptations de schéma par moteur

Par défaut, `pgbench -i` crée `pgbench_history` **sans clé primaire**, ce qui bloque `UPDATE`/`DELETE` en logique (`SQLSTATE 55000`) et Bucardo.
Pour comparer les 22 piles baseline équitablement tout en testant `L2` à part, l'initialiseur ajoute une clé primaire artificielle `hid` idiomatique :

| Groupe de topologies | Clé primaire artificielle `pgbench_history` et distribution | Adaptation `sysbench` |
| :--- | :--- | :--- |
| **`pg17-*`, `pg18/19-streaming/logical`, `yugabyte`** | `hid BIGSERIAL PRIMARY KEY` | Standard `sbtest1..4` (répliqué en streaming/logique) |
| **`pg-birep` et `bucardo`** | Séquence décalée `INCREMENT BY 2 START WITH {1, 2}` (`BIGINT PK`) | Standard `sbtest1..4` (synchronisé entre nœuds) |
| **`pg18/19-birep` et `yt-cluster*`** | Natif PG 18/19 `hid UUID PRIMARY KEY DEFAULT uuidv7()` (`yt_setup()` sur `yt*`) | `yt_setup('public.sbtest%')`, `prep_sb()` isolé avant `E3` async (évite `55000` `recon`) |
| **`pgedge` (Spock 5)** | `hid BIGINT PRIMARY KEY DEFAULT snowflake.nextval('snowflake.id_seq')` | Standard, `delta_apply` validé sur `abalance` |
| **`citus`** | Clé composite `PRIMARY KEY(aid, hid)` + `create_distributed_table` (`bid`/`tid`/`aid`) | `create_distributed_table('sbtest1..4','id')` |
| **`cockroach`** | `hid INT8 DEFAULT unique_rowid() PRIMARY KEY` | Repli auto `--db-ps-mode=disable` si requis |

---

## 3. Spécification complète des outils et charges

### 3.1 Suites `pgbench` (`A`, `B1`, `B2`, `C`, `D`, `G`, `H`)

Chaque suite `pgbench` utilise `-n -r --max-tries=100 --failures-detailed -l` pour mesurer les retries `SQLSTATE 40001` (`55409`+`40001` pour YT Cluster) :

| Suite | Profil de charge | Clients / Flux | Durée | Plage empirique sur 22 topologies baseline |
| :--- | :--- | :---: | :---: | :--- |
| **`A_single_rw`** | TPC-B standard (`1` nœud cible) | `8` (`1x8`, `-j 4`) | `15–20 s` | `24,65` (`yt-cluster`) à `841,13 TPS` (`pg18-birep`) |
| **`B1_disjoint_rw`** | Clés partitionnées (`1..100k` vs `100k+1..200k`) | `8` (`2x4`, `-j 2`) | `15–20 s` | `49,87` (`yt-cluster`) à `984,19 TPS` (`pg18-birep`) |
| **`B2_overlap_rw`** | Chevauchement complet sur `2` écrivains | `8` (`2x4`, `-j 2`) | `15–20 s` | `32,36` (`yt-cluster`, `0`) à `1 244,22 TPS` (`pg18-birep`, `+25 929`) |
| **`C_multinode_ro`** | `pgbench -S` lecture seule | `16` (`2x8`/`1x16`) | `15–20 s` | `9 187,31` (`cockroach`) à `49 675,45 TPS` (`pg19-standalone`) |
| **`D_hot_conflict`** | `50` comptes chauds (`aid 1..50`, `delta 1..100`) | `8` (`2x4`/`1x8`) | `12–15 s` | `50,69` (`yt-cluster`, `0`) à `2 945,63 TPS`, CRDT `2 050,63` (`0`) |
| **`G_conc_c1..c32`** | Balayage concurrence ($c \in \{1, 4, 8, 16, 32\}$) | `1..32` | `8 s` | `17,37` (`yt-async c=32`) à `918,44 TPS` (`pg18-standalone c=8`, `c=32` : `827,24` `pgedge`, `823,41` `pg18-standalone`) |
| **`H_append_only_insert`** | Pur `INSERT INTO bench_append_events` | `8` (`2x4`/`1x8`) | `12 s` | `58,07` (`yt-cluster`) à `3 635,17 TPS` (`pg18-logical`), `yb=3 098,21` |

### 3.2 Suites `sysbench` OLTP (`E1–E4`, `--db-driver=pgsql`)

La validation croisée exécute `sysbench --db-driver=pgsql --tables=4 --table-size=10000` sur quatre profils Lua : **`E_sysbench_oltp_rw`** (`oltp_read_write`, `8` threads, `15–20 s`), **`E2_sysbench_oltp_ro`** (`oltp_read_only`, `8` threads, `12 s`), **`E3_sysbench_oltp_wo`** (`oltp_write_only`, `8` threads, `12 s`) et **`E4_sysbench_point_select`** (`oltp_point_select`, `16` threads, `12 s`).

- **Contraste critique `40001` et `0A000` asynchrone :** Contrairement à MySQL (`--mysql-ignore-errors=all`), `sysbench --db-driver=pgsql` ne ré-essaie pas `SQLSTATE 40001` (`1 715` erreurs pour `2 067` commits sous CockroachDB `E`, contre `1` erreur en `READ COMMITTED` YugabyteDB `115,72 TPS`).
  Sur `yt-cluster*` non patché, les `SAVEPOINT` `sysbench` déclenchent `SQLSTATE 0A000` en `E` et `E3` sync (`28,45 TPS` `E3` async une fois `prep_sb()` isolé sans verrou `55000` `recon`).
  En `E4`, `pg18-logical` atteint **`137 984,61 TPS`** (`0,12 ms` moy.) et `pg19-async-streaming` **`134 188,19 TPS`** contre `9 731–15 496 TPS` en moteurs distribués.

### 3.3 Injection de latence WAN (`F_wan_netem_10ms / 25ms / 50ms`)

La physique WAN (`~20`, `~50` et `~100 ms` RTT) s'émule avec `tc qdisc netem` sur les pairs et se nettoie avec `tc qdisc del dev eth0 root`.
Dans `bench_yt_runner.sh`, cibler un nœud non-Leader `wn` empêche le contournement Leader :

```bash
docker run --rm --network container:<peer> --cap-add NET_ADMIN \
  multi-db-pgbench-sysbench:latest tc qdisc replace dev eth0 root netem delay 25ms
```

À `50 ms` unidirectionnels (`~100 ms` RTT), `PC/EC` et `ytserv` tombent à **`29,23 TPS`** (`pg18-sync`), **`26,44`** (`pg19-sync`) et **`17,69`** (`pg17-sync`).
Les moteurs distribués chutent à **`10,28`** (`citus`), **`7,36`** (`cockroach`), **`3,36`** (`yugabyte`), **`2,63`** (`yt-cluster-async`) et **`1,31 TPS`** (`yt-cluster`).
En face, `PA/EL` maintient `462,79–837,92 TPS` (`pg18-logical` `837,92`, `pg19-logical` `790,13`).

---

## 4. Pourquoi les échelles logarithmiques (`log10`) sont indispensables

Sur les **397 mesures baseline brutes**, les écarts couvrent **plus de cinq ordres de grandeur** :
- **Débit (`TPS`) :** de `1,31 TPS` (`yt-cluster`, `F_wan_netem_50ms`) à `137 984,61 TPS` (`pg18-logical`, `E4_sysbench_point_select`) — rapport $R_{\text{TPS}} = 137{,}984.61 / 1.31 \approx 105{,}332\times$ ($5,02$ décades, `pgbench` `1,31` à `49 675,45 TPS` couvrant $4,58$ décades).
- **Latence (`ms`) :** de `0,120 ms` (`pg18-standalone` `E4` moy.) à `13 095,533 ms` (`yt-cluster`, `F_wan_netem_50ms` `p95`, `4 962,905 ms` sur `yugabyte`) — rapport $R_{\text{lat}} = 13{,}095.533 / 0.120 \approx 109{,}129\times$ ($5,04$ décades).

L'étendue $D_{\text{décades}}$ et la distance visuelle $\Delta y_{\log}$ entre deux mesures $(v_1, v_2)$ obéissent à :

$$
D_{\text{décades}} = \log_{10}\!\left(\frac{v_{\max}}{v_{\min}}\right), \qquad \Delta y_{\log} = \log_{10}(v_2) - \log_{10}(v_1) = \log_{10}\!\left(\frac{v_2}{v_1}\right)
$$

Sur un axe linéaire à `49 675` ou `137 985 TPS`, une barre à `60,05 TPS` représente `< 0,05 %` de hauteur et `1,31 TPS` disparaît (`0,00095 %`).
L'axe `log10` associe à tout gain `2x` un pas constant ($\log_{10}(2) \approx 0,301$), préservant tous les rapports relatifs.

---

## 5. Explorateur interactif, 14 graphiques logarithmiques et Matrice de traçabilité

Explorez **23 topologies**, **388 lignes baseline dédupliquées** (`397` brutes, `PG_SCALE=2`) et **405 lignes V5 optimisées** (`PG_SCALE=20`) dans [**Explorateur interactif hors-ligne (`dashboard/index.html`)**](../../dashboard/index.html).
Il inclut bascule Baseline/Optimisé, axes `log10`/linéaire, préréglages, UI EN/FR, matrices `L1–L8`/`T11–T18`/`PG 18.6`/`PG 19.0`/`YT`, onglet Popularité et export CSV.

### 5.1 Matrice maîtresse de traçabilité Benchmarks -> Graphiques

| Jeu de données / Runner | CSV brut (`results/`) | Suites couvertes | Topologies cibles | Lignes |
| :--- | :--- | :--- | :--- | :---: |
| **`bench_pg_v2_runner.sh`** (`v2.2.0`) | `benchmark_summary.csv` | `A`, `B1`, `B2`, `C`, `D`, `E`, `F_25ms` | `10` PG 17 & SQL dist. + `pgedge-delta-apply` (`D`) | `70` |
| **`bench_pg_v2_runner.sh`** (`v2.2.0`) | `benchmark_extended_workloads.csv` | `E2`, `E3`, `E4`, `H` | `10` PG 17 & SQL dist. | `40` |
| **`bench_pg_v2_runner.sh`** (`v2.2.0`) | `benchmark_wan_sweep.csv` | `F_wan_netem_10ms/25ms/50ms` | `9` topologies PG 17 & SQL dist. répliquées | `27` |
| **`bench_pg_v2_runner.sh`** (`v2.2.0`) | `benchmark_concurrency_sweep.csv` | `G_conc_c1/c4/c8/c16/c32` | `10` PG 17 & SQL dist. | `50` |
| **`bench_pg18_runner.sh`** (`v2.3.0`) | `benchmark_pg18.csv` | Les `18` (`15` sur `pg18-standalone`, hors WAN) | `5` piles natives PG 18.6 (`worker` AIO, `uuidv7()`) | `87` |
| **`bench_pg19_runner.sh`** (`v2.8.0`) | `benchmark_pg19.csv` | Les `18` (`15` sur `pg19-standalone`, hors WAN) | `5` piles natives PG 19.0 (séquences, `REPACK`, `WAIT FOR LSN`) | `87` |
| **`bench_yt_runner.sh`** (`v2.4.1`) | `benchmark_yt_cluster.csv` | Les `18` (`A`–`H`, `F_wan*`, `G_conc*`) | `yt-cluster` (`cc=half`) & `yt-cluster-async` (`nodes>=0`) | `36` |
| **`bench_pg_optimized_runner.sh`** (`v2.8.0`) | `benchmark_optimized.csv` | Les `18` à `PG_SCALE=20`, `-M prepared`, chauffe `5s` | Les `23` topologies (incl. `cockroach-rc` et `pg19-*`) | `405` |
| **`collect_popularity.py`** + Tests | `project_popularity.csv` + `functional_limits_*.csv` | Télémétrie GitHub API, sondes `L1–L8` / `T11–T18` | `22` solutions (`19` dépôts Git), `31` lignes limites | `22` / `31` |

| Artefact (`assets/charts/` et `dashboard/`) | CSV source(s) | Suites représentées | Script générateur | Chapitre lié |
| :--- | :--- | :--- | :--- | :--- |
| **`chart_01_tps_log_all_suites.png`** | Les `7` CSV baseline (`22` topos) | `A`, `B1`, `C`, `E1`, `H` | `scripts/generate_charts.py` | [Ch. 06](06_resultats_tests_et_benchmarks.md) |
| **`chart_02_latency_log_all_suites.png`** | Les `7` CSV baseline (`22` topos) | `A`, `B1`, `C`, `E1`, `F_25ms` (`avg`/`p95`) | `scripts/generate_charts.py` | [Ch. 06](06_resultats_tests_et_benchmarks.md) |
| **`chart_03_concurrency_sweep_log.png`** | `summary`+`conc`+`pg18`+`pg19`+`yt` | `G_conc_c1`, `c4`, `c8`, `c16`, `c32` | `scripts/generate_charts.py` | [Ch. 09 §5](#graphique-03--balayage-de-concurrence-g_conc_c1c32-log10) |
| **`chart_04_wan_netem_sweep_log.png`** | `summary`+`wan`+`pg18`+`pg19`+`yt` | `0ms` (`A`), `10ms`, `25ms`, `50ms` | `scripts/generate_charts.py` | [Ch. 06](06_resultats_tests_et_benchmarks.md) |
| **`chart_05_sysbench_profile_log.png`** | `summary`+`ext`+`pg18`+`pg19`+`yt` | `E_rw`, `E2_ro`, `E3_wo`, `E4_pt` | `scripts/generate_charts.py` | [Ch. 09 §5](#graphique-05--profil-sysbench-e1e4-log10) |
| **`chart_06_streaming_vs_logical_vs_mm.png`** | Les `7` CSV baseline (`22` topos) | `A`, `C`, `F_wan_netem_25ms` | `scripts/generate_charts.py` | [Ch. 10](10_comparatif_streaming_logique_multimaster.md) |
| **`chart_07_integrity_vs_throughput.png`** | `summary`+`pg18`+`pg19`+`yt` (`23` barres) | `D_hot_conflict` TPS vs dérive | `scripts/generate_charts.py` | [Ch. 06](06_resultats_tests_et_benchmarks.md) |
| **`chart_08_popularity_stars_forks_log.png`** | `project_popularity.csv` (`19` dépôts) | Étoiles, forks, commits par rôle | `scripts/generate_charts_v3.py` | [Ch. 11](11_popularite_et_vitalite_ecosysteme.md) |
| **`chart_09_popularity_commits_activity_log.png`** | `project_popularity.csv` (`19` dépôts) | Commits 12m vs jours sans push | `scripts/generate_charts_v3.py` | [Ch. 11](11_popularite_et_vitalite_ecosysteme.md) |
| **`chart_10_pg18_vs_pg17_log.png`** | `summary`+`ext`+`wan` vs `benchmark_pg18.csv` | `A`, `C`, `E`, `E3`, `H`, `F_25ms` | `scripts/generate_charts_v3.py` | [Ch. 12](12_clustering_postgresql_18_et_benchmarks.md) |
| **`chart_11_yt_cluster_vs_multimaster_log.png`** | `yt_cluster`+`pg18`+`pg19`+`summary/ext/wan/conc` | `18/18` (`yt-*` vs `pg18-birep`/`pg19-birep`/`pgedge`/`yb`/`crdb`) | `scripts/generate_charts_v4.py` | [Ch. 06 §7](06_resultats_tests_et_benchmarks.md) · [#18](solutions/yt_cluster_lite.md) |
| **`chart_12_baseline_vs_optimized_log.png`** | `benchmark_optimized.csv` vs `7` CSV baseline | `A`, `B2`, `D`, `E`, `H`, `F_25ms` (`PG_SCALE=2` vs `20`) | `scripts/generate_charts_v5.py` | [Ch. 13](13_optimisation_production_et_benchmarks_realistes.md) · [Ch. 06 §8](06_resultats_tests_et_benchmarks.md) |
| **`chart_13_optimized_all_topologies_log.png`** | `benchmark_optimized.csv` (`405` lignes) | `A`, `B1`, `C`, `E1`, `H`, `G_c1..32`, `F_0..50ms` (`23` topos) | `scripts/generate_charts_v5.py` | [Ch. 13](13_optimisation_production_et_benchmarks_realistes.md) · [Ch. 06 §8](06_resultats_tests_et_benchmarks.md) |
| **`chart_14_pg19_vs_pg18_vs_pg17_log.png`** | `summary`+`ext`+`wan`+`pg18` vs `benchmark_pg19.csv` | `A`, `C`, `E`, `E3`, `H`, `F_25ms` sur PG 17/18/19 | `scripts/generate_charts_v6.py` | [Ch. 15](15_clustering_postgresql_19_et_benchmarks.md) · [#19](solutions/pg19_native_clustering.md) |
| **`dashboard/index.html`** (`dashboard/*.js`) | `7` baseline + `benchmark_optimized.csv` + `5` limites + `popularity` | Explorateur dual `388` + `405` lignes / `23` topos | `scripts/build_dashboard.py` | [Ch. 06](06_resultats_tests_et_benchmarks.md) · [Ch. 13](13_optimisation_production_et_benchmarks_realistes.md) |

### Graphique 01 — Débit multi-suites (`log10` TPS)
![Débit Log10 sur les suites principales](../../assets/charts/chart_01_tps_log_all_suites.png)
*Compare `A_single_rw`, `B1_disjoint_rw`, `C_multinode_ro`, `E_sysbench_oltp_rw` et `H_append_only_insert` sur les 22 topologies baseline (`24,65` sur `yt-cluster` à `49 675,45 TPS` sur `pg19-standalone`).*

### Graphique 02 — Latence moyenne et `p95` (`log10` ms)
![Latence moyenne et p95 en Log10](../../assets/charts/chart_02_latency_log_all_suites.png)
*Expose plus de `4` décades de latence, de `0,290 ms` (`pg19-standalone` `C`) et `0,388 ms` (`yt-cluster*` `C`) à `6 551,65 ms` (`yt-cluster` WAN `25 ms` `p95`) et `2 984,07 ms` (`yugabyte`).*

### Graphique 03 — Balayage de concurrence (`G_conc_c1..c32`, `log10`)
![Courbes de concurrence en Log10](../../assets/charts/chart_03_concurrency_sweep_log.png)
*Courbes à 5 points (`c = 1..32`) sur 22 topologies : `pgedge` (`827,24`) et `pg18-standalone` (`823,41`) dominent à `c = 32`.*
*`cockroach` culmine à `c = 16` (`165,03`), tandis que `yt-cluster` (`23,32`) et `yt-cluster-async` (`17,37 TPS`) restent plafonnés.*

### Graphique 04 — Sensibilité RTT WAN (`tc netem 0/10/25/50 ms`, `log10`)
![Sensibilité WAN en Log10](../../assets/charts/chart_04_wan_netem_sweep_log.png)

*Bifurcation PACELC sur `0/10/25/50 ms`.*
*Les piles async PG (`462,79–837,92 TPS`) restent stables tandis que sync PG (`17,69–29,23`), Citus (`10,28`), Raft (`3,36–7,36`) et YT (`1,31–2,63 TPS`) décroissent.*

### Graphique 05 — Profil `sysbench` (`E1–E4`, `log10`)
![Profil Sysbench en Log10](../../assets/charts/chart_05_sysbench_profile_log.png)
*Compare les 22 topologies sur `E1–E4` : PG natif (`1 235–2 007` `E2`, `91,7k–138,0k` `E4`) face au SQL distribué (`9,7k–15,5k` `E4`) et `yt-cluster*` (`28,45` `E3` async et `107,9k`/`125,3k TPS` `E4`).*

### Graphique 06 — Streaming vs Logique Natif vs Multi-Maîtres (`log10`)
![Comparatif Streaming vs Logique vs Multi-Maîtres](../../assets/charts/chart_06_streaming_vs_logical_vs_mm.png)
*Compare les 22 topologies selon les 5 niveaux du Chapitre 10 : PG 17, PG 18.6 (`pg18-birep` `814,63`, `pg18-logical` `735,02`), PG 19.0 (`pg19-birep` `783,78`), YT 1.21.23 et Raft.*

### Graphique 07 — Intégrité des données vs Débit (Suite D Lignes Chaudes)
![Intégrité vs Débit Suite D](../../assets/charts/chart_07_integrity_vs_throughput.png)
*Pertes silencieuses (`-366 798` `bucardo`, `-247 809` `pgedge` LWW, `-107 336` `pg-birep`, `-95 197` `pg19-birep`, `-94 889` `pg18-birep`) face à **`0` dérive** sur `pgedge-delta-apply` (`2 050,63 TPS`), `yt-cluster` (`50,69`), `yt-cluster-async` (`50,90`), streaming, logique, Citus, YugabyteDB et CockroachDB.*

---

## 6. Extensions V3, V4, V5 et V6 : Télémétrie (`chart_08`–`09`), PG 18.6 (`chart_10`), YT (`chart_11`), Optimisation (`chart_12`–`13`) et PG 19 (`chart_14`)

![Popularité Écosystème Étoiles et Forks Log10](../../assets/charts/chart_08_popularity_stars_forks_log.png)

![Commits et Vitalité Écosystème Log10](../../assets/charts/chart_09_popularity_commits_activity_log.png)

![Comparatif PostgreSQL 18.6 vs PostgreSQL 17.11 Log10](../../assets/charts/chart_10_pg18_vs_pg17_log.png)

![Comparatif YT Cluster vs Multi-Maîtres et Raft Log10](../../assets/charts/chart_11_yt_cluster_vs_multimaster_log.png)

![Comparatif Log10 Baseline vs Optimisé](../../assets/charts/chart_12_baseline_vs_optimized_log.png)

![Panorama Log10 Optimisé sur 23 Topologies](../../assets/charts/chart_13_optimized_all_topologies_log.png)

![Comparatif PostgreSQL 19.0 vs PG 18.6 vs PG 17.11 Log10](../../assets/charts/chart_14_pg19_vs_pg18_vs_pg17_log.png)

- **Vitalité écosystème (`chart_08`–`09`, [Ch. 11](11_popularite_et_vitalite_ecosysteme.md)) :** Télémétrie GitHub (`22` entrées / `19` dépôts publics sur `3+` décades) distinguant le socle `Tier A/S` (`postgres`, `cockroachdb`, `yugabytedb`, `citus`, `patroni`) d'outils `Tier C` jeunes comme `DBinvent/yt-cluster-lite` (`15` étoiles, `0` fork, `60` commits, `2` contributeurs).
- **Saut générationnel PG 18.6 et PG 19.0 (`chart_10`, `chart_14`, [Ch. 12](12_clustering_postgresql_18_et_benchmarks.md), [Ch. 15](15_clustering_postgresql_19_et_benchmarks.md)) :** `87` mesures PG 18.6 plus `87` mesures PG 19.0 quantifiant AIO `worker`, `uuidv7()`, synchronisation native des séquences, `REPACK (CONCURRENTLY)` et `WAIT FOR LSN` (`pg18-logical` `H=3 635,17`, `pg19-standalone` `C=49 675,45 TPS`).
- **YT Cluster Sync/Async vs Multi-Maîtres (`chart_11`, [Ch. 06 §7](06_resultats_tests_et_benchmarks.md)) :** `36` mesures (`18` `cc=half` + `18` `nodes>=0`) chiffrant le gain async WAN `2,0x–2,5x` à `0` dérive (`F_25ms` `2,02->5,08`, `F_50ms` `1,31->2,63 TPS`), les lectures `E4` (`125 262,95 TPS`) et l'atténuation WAN `ytserv` (`1,31–10,18 TPS`).
- **Échelle réaliste optimisée V5 (`chart_12`–`13`, [Ch. 13](13_optimisation_production_et_benchmarks_realistes.md)) :** `405` mesures (`v2.8.0`, `PG_SCALE=20`, `sysbench 4x25k`, `-M prepared`, `5s` chauffe, `fsync=on`) comparant les gains sur les `23` topologies : `pg18-birep` `G_c32` (`3 953,26 TPS`), `pg19-logical` `G_c32` (`3 855,53`), `pgedge` `delta_apply` (`2 293,45 TPS`, `0` dérive en `D`), `cockroach` `v26.4` (`352,47 TPS` `A`), `cockroach-rc` (`153,76 TPS` `E`, `0` retry `40001`) et `yt-cluster-async` (`116 207,43 TPS` `E4`).
