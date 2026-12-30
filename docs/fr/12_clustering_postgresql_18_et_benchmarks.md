# 12 — Évolution du Clustering PostgreSQL 18 et Benchmarks Empiriques

**Série :** Architectures PostgreSQL Multi-Maîtres & Active-Active  
**Auteur :** Jean-Marie Renouard (`jmrenouard`) — [LightPath](https://www.lightpath.fr)  
**Copyright :** Copyright (c) 2026 Jean-Marie Renouard  
**Licence :** MIT License  
**Liens :** [English version](../en/12_postgresql_18_clustering_and_benchmarks.md) · [Ch. 10 — Streaming vs Logique vs Multi-Maîtres](10_comparatif_streaming_logique_multimaster.md) · [Ch. 11 — Popularité et Vitalité](11_popularite_et_vitalite_ecosysteme.md) · [Ch. 15 — Clustering PG 19.0](15_clustering_postgresql_19_et_benchmarks.md)

---

## 1. Évolution du clustering : PostgreSQL 16 -> 17 -> 18

Nous avons déployé **`PostgreSQL 18.6 (Debian 18.6-1.pgdg13+2)`** sur les cinq topologies natives (`pg18-standalone`, `pg18-async-streaming`, `pg18-sync-streaming`, `pg18-logical`, `pg18-birep`), collectant **87 lignes de benchmarks séquentiels** ([`results/benchmark_pg18.csv`](../../results/benchmark_pg18.csv)) et **5 x 26 sondes fonctionnelles** ([`results/functional_limits_pg18.csv`](../../results/functional_limits_pg18.csv), journal [`results/logs/pg18-benchmark.log`](../../results/logs/pg18-benchmark.log)).

```mermaid
flowchart LR
    PG16["PG 16<br/>birep origin=none<br/>I/O sync, checksums off"] --> PG17["PG 17<br/>6 compteurs confl_*<br/>failover slots, I/O sync"]
    PG17 --> PG18["PG 18.6 Pile Native<br/>PGDATA=/var/lib/postgresql/18/docker<br/>data_checksums=on"]
    PG18 --> AIO["Sous-système AIO<br/>io_method=worker (3 workers)<br/>-18,5 % scan froid | io_uring EPERM"]
    PG18 --> UUID["uuidv7() Natif<br/>PK RFC 9562 ordonnée<br/>50/50 actif-actif, 0x 23505"]
    PG18 --> CONF["7 Compteurs confl_*<br/>+confl_multiple_unique_conflicts<br/>substream=p et pubgencols=s"]
    PG18 --> GAPS["Limites Natives Persistantes<br/>FOR ALL SEQUENCES -> 42601 (PG 19)<br/>Sans LWW/CRDT ni DDL auto"]
```

### Matrice évolutive PostgreSQL 16 vs PostgreSQL 17 vs PostgreSQL 18

| Capacité / Défaut | PostgreSQL 16 | PostgreSQL 17 (`17.11`) | PostgreSQL 18 (`18.6`) |
| :--- | :--- | :--- | :--- |
| **Docker `PGDATA` / `VOLUME`** | `/var/lib/postgresql/data` | `/var/lib/postgresql/data` | **`/var/lib/postgresql/18/docker`**, `VOLUME /var/lib/postgresql` |
| **Défaut `data_checksums`** | `off` | `off` | **`on`** à `initdb` (détection de corruption silencieuse) |
| **AIO (`io_method`)** | `sync` seul | `sync` seul | **`worker` (`io_workers=3`)** défaut ; `sync` ; `io_uring` (`EPERM` seccomp Docker) |
| **Clés PK actif-actif** | `SERIAL` décalé / ext. | Décalé / `snowflake` | **`uuidv7()` natif** (UUID RFC 9562 chronologique) |
| **Télémétrie conflits** | Erreurs apply seules | 6 compteurs `confl_*` | **7 compteurs `confl_*`** (+`confl_multiple_unique_conflicts`) |
| **Apply & col. générées** | `streaming=on` opt-in | `streaming=parallel` opt-in | **`substream=p` défaut** ; `publish_generated_columns=stored` (`s`) ; virtuel défaut |
| **Sync séquences (`T18`)** | Absent (`23505`) | Absent (`23505`) | **Absent (`SQLSTATE 42601` sur `FOR ALL SEQUENCES` / `REFRESH SEQUENCES` ; PG 19)** |
| **LWW / CRDT / DDL birep** | Manuel (`origin=none`) | Manuel (`origin=none`) | **Toujours manuel** : sans LWW/CRDT auto ni DDL (`TRUNCATE` seul) |

---

## 2. Constats empiriques PG 18.6 : AIO, `uuidv7()` et compteurs de conflits

Nous mesurons la variation AIO $\Delta_{\text{AIO}}$ et le ratio générationnel $S_{18/17}$ selon :

$$
\Delta_{\text{AIO}} = \frac{t_{\text{worker}} - t_{\text{sync}}}{t_{\text{sync}}} \times 100\%, \qquad S_{18/17} = \frac{\text{TPS}_{\text{PG18}}}{\text{TPS}_{\text{PG17}}}
$$

### 2.1 Sonde contrôlée A/B `io_method` (`pg18-standalone`)

- **Scan froid post-checkpoint :** `worker` (`829,4 ms`) bat `sync` (`1 018,3 ms`) de **$\Delta_{\text{AIO}} = -18,5\%$** (prefetch parallèle).
- **Scan chaud cache OS :** `385,0 ms` (`worker`) vs `352,5 ms` (`sync`) (`+9,2 %` IPC sur pages en RAM).
- **Micro-OLTP `pgbench` `fsync` :** `290,75` (`worker`) vs `323,98 TPS` (`sync`) (`-10,3 %`, IPC + `data_checksums=on`).
- **`io_method=io_uring` :** Rejeté (`EPERM`) sous le profil seccomp Docker par défaut.

### 2.2 Preuve actif-actif avec `uuidv7()` (`pg18-birep`)

- **Convergence 50/50 :** `id UUID PRIMARY KEY DEFAULT uuidv7()` converge **50/50 insertions bi-nœuds** (`0` `23505`, `0` inversion B-tree) vs `SERIAL` (`23505`, `confl_insert_exists=1`).
- **`H_append_only_insert` :** Deux écrivains `pg18-birep` atteignent **`1 988,61 TPS`** (`PASS_CONVERGED`, `23 834/23 834`) face à PG 17 `2 257,24 TPS`, tandis que `pg18-logical` monte à **`3 635,17 TPS`** (`+22,3 %` sur PG 17 `2 971,58 TPS`).

### 2.3 Vérification en direct `pg_stat_subscription_stats` et `L1-L8` / `T11-T18`

| Compteur (`pg_stat_subscription_stats`) | `pg18-logical` | `pg18-birep` | Déclencheur réel et effet observé |
| :--- | :---: | :---: | :--- |
| `confl_insert_exists` | `0` (`23505` sur sonde) | `0` (`23505` sur sonde) | Collision `SERIAL` + `UNIQUE(email)` rejetée (`SQLSTATE 23505`) avant incrément |
| `confl_update_origin_differs` | **0** | **1** | *Lost Update* concurrent `+100/-30` comptabilisé sur `pg18-birep` |
| `confl_update_missing` | **1** | **1** | `T12` `UPDATE` vs `DELETE` (`logical` diverge ; `birep` converge vers `DELETED`) |
| `confl_delete_missing` | **1** | **1** | `DELETE` distant sur une ligne déjà supprimée côté abonné |
| `confl_delete_origin_differs` | 0 | **0** | Testé avec `confl_delete_missing` lors de la sonde `T12` |
| `confl_multiple_unique_conflicts` *(PG 18)* | 0 | **0** | Colonne PG 18 présente dans `pg_stat_subscription_stats` |

Résultats clés `L1-L8` / `T11-T18` (`results/functional_limits_pg18.csv`) :
- **`T11` Bulk 10k :** `pg18-logical` mène à **`85 858 lignes/s`** (`116 ms`, rattrapage `293,8 ms`), devant `pg18-async-streaming` `80 729` (`124 ms`, `97,2 ms`), `pg18-birep` `80 019` (`125 ms`, `301,6 ms`), `pg18-standalone` `76 240` (`131 ms`) et `pg18-sync-streaming` `74 175` (`135 ms`, `115,5 ms`).
- **`T13` Course FK inter-nœuds :** `pg18-standalone`, `pg18-logical` et `pg18-birep` valident **`10/10`** (`0` erreur FK), tandis que le streaming rejette l'écriture (`25006x10`).
- **`T14` / `T15` / `T16` / `T17` :** Tous valident `T14` bit-identique (`md5=00493e3a`, `BYTEA` `65 536 o`, `JSONB`, UTF-8).
  Le lag RAW `T15` mesure `0,81/1,29 ms` (`standalone`), `3,99/4,84 ms` (`async`), `0,79/1,23 ms` (`sync`), `0,83/1,72 ms` (`logical`) et `0,79/1,30 ms` (`birep`).
  Tous passent `T16` (`RPO=0`, `21/21`) et `T17` (`NO_DIRTY_READ`, `87-102 ms`).
- **`T18` Séquences & `L7` WAL :** Le streaming garde `66|true` (`next_id=67`, sync gèle sur `wait_event=SyncRep`).
  `pg18-logical` et `pg18-birep` laissent les séquences distantes à `1|false` -> **`SQLSTATE 23505`** (résolu en [Ch. 15 PG 19.0](15_clustering_postgresql_19_et_benchmarks.md)).

---

## 3. Benchmarks face-à-face : PostgreSQL 18.6 vs PostgreSQL 17.11

Les 87 mesures PG 18.6 tournent séquentiellement à `PG_SCALE=2` dans le harnais `bench_client` identique (`results/benchmark_pg18.csv` vs `benchmark_summary.csv`, `benchmark_extended_workloads.csv`, `benchmark_wan_sweep.csv`, `benchmark_concurrency_sweep.csv`).

![Comparaison Log10 PostgreSQL 18.6 vs PostgreSQL 17.11](../../assets/charts/chart_10_pg18_vs_pg17_log.png)

### 3.1 Suites `pgbench` et `H_append_only` (TPS : PG 18.6 / PG 17.11)

| Paire | `A_single_rw` | `B1_disjoint` | `B2_overlap` (Dérive) | `C_ro` (16c) | `D_hot_conflict` (Dérive) | `H_append_only` (Ratio) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **`standalone`** | 766,25 / 788,23 | 858,63 / 877,26 | **844,49** / 770,22 (0) | **49 599,55** / 40 865,51 | **2 526,00** / 2 500,76 (0) | **3 495,86** / 3 344,79 (**1,05x**) |
| **`async-streaming`** | **600,34** / 542,93 | **638,70** / 546,05 | **559,02** / 546,39 (0) | **46 875,78** / 38 179,27 | **2 219,53** / 2 122,43 (0) | **2 577,13** / 2 273,61 (**1,13x**) |
| **`sync-streaming`** | **508,40** / 482,52 | 485,15 / 515,60 | 483,81 / 489,56 (0) | **46 561,24** / 34 744,97 | 1 176,21 / 1 274,59 (0) | **1 499,93** / 1 207,38 (**1,24x**) |
| **`logical`** | **749,63** / 687,72 | **904,08** / 520,57 | **725,16** / 546,61 (0) | **46 929,45** / 35 414,57 | **2 747,94** / 2 339,61 (0) | **3 635,17** / 2 971,58 (**+22,3 %**) |
| **`birep`** | **841,13** / 695,30 | **984,19** / 903,34 | **1 244,22** / 1 004,79 (+25 929 / +44 992) | **46 349,54** / 36 037,71 | **2 002,11** / 1 942,68 (-94 889 / -107 336) | 1 988,61 / 2 257,24 (0,88x) |

### 3.2 `sysbench` (`E`, `E2`, `E3`, `E4`) et `T11` Bulk 10k (PG 18.6 / PG 17.11)

| Paire | `E_oltp_rw` TPS | `E2_oltp_ro` TPS | `E3_oltp_wo` TPS | `E4_point_select` QPS | `T11` Bulk 10k (`lignes/s`) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **`standalone`** | 1 047,13 / 1 064,38 | **2 007,44** / 1 515,02 (+32,5 %) | 1 890,07 / 2 167,33 | **131 618,05** / 119 469,95 | 76 240 / 86 468 (-11,8 %) |
| **`async-streaming`** | **943,75** / 849,55 (+11,1 %) | **1 997,26** / 1 722,65 (+15,9 %) | **1 547,64** / 1 232,97 (+25,5 %) | **132 902,93** / 117 421,55 | 80 729 / 81 101 (-0,5 %) |
| **`sync-streaming`** | **704,41** / 663,82 (+6,1 %) | **2 000,64** / 1 543,31 (+29,6 %) | **1 163,78** / 926,85 (+25,6 %) | **136 051,28** / 105 757,24 | 74 175 / 76 666 (-3,2 %) |
| **`logical`** | 853,18 / 858,97 (-0,7 %) | **1 974,80** / 1 694,81 (+16,5 %) | 1 632,25 / 1 859,22 (-12,2 %) | **137 984,61** / 107 316,38 | **85 858** / 83 460 (+2,9 %) |
| **`birep`** | **1 076,80** / 882,73 (+22,0 %) | **1 981,37** / 1 235,16 (+60,4 %) | **2 009,80** / 1 872,31 (+7,3 %) | **135 820,26** / 91 698,16 | **80 019** / 61 788 (+29,5 %) |

### 3.3 Balayages WAN (`10 / 25 / 50 ms`) et Concurrence (`c = 1, 4, 8, 16, 32`)

| Paire | WAN `10/25/50ms` PG 18 | WAN `10/25/50ms` PG 17 | Conc `c=1/4/8/16/32` PG 18 | Conc `c=1/4/8/16/32` PG 17 |
| :--- | :---: | :---: | :---: | :---: |
| **`standalone`** | N/A | N/A | **416,0 / 811,8 / 918,4 / 781,5 / 823,4** | 407,8 / 788,1 / 756,0 / 739,8 / 782,8 |
| **`async-streaming`** | **681,6 / 556,8 / 664,4** | 541,2 / 567,8 / 462,8 | **373,6 / 563,5 / 629,4 / 666,0 / 526,1** | 335,9 / 560,9 / 525,3 / 622,6 / 539,3 |
| **`sync-streaming`** | **132,0 / 51,7 / 29,2** | 122,2 / 60,1 / 17,7 | **259,0 / 487,8 / 463,8 / 387,3 / 402,0** | 215,6 / 291,5 / 410,5 / 401,1 / 295,5 |
| **`logical`** | **783,2 / 735,0 / 837,9** | 796,5 / 756,0 / 773,3 | **393,5 / 697,5 / 804,7 / 776,8 / 806,3** | 334,6 / 542,3 / 706,8 / 691,7 / 776,6 |
| **`birep`** | **756,3 / 814,6 / 779,0** | 710,6 / 765,9 / 717,1 | 370,9 / 668,3 / 742,4 / 691,4 / 785,4 | 391,1 / 795,3 / 694,8 / 788,8 / 809,3 |

### Synthèse des performances

1. **Gains étendus de PG 18.6 :** `substream=p`, `uuidv7()` et le groupement I/O accélèrent `C` (`+21,4 %` à `+34,0 %`), `E2` (`+15,9 %` à `+60,4 %`) et `E4` (`131,6k–138,0k QPS`).
  En écriture, `pg18-logical` progresse en `B1` (`+73,7 %`) et `H` (`+22,3 %`, `3 635,17 TPS`), tandis que `pg18-birep` mène en `A` (`841,13`), `B2` (`1 244,22`) et `T11` (`+29,5 %`).
2. **Coût honnête sur micro-écritures :** `data_checksums=on` + IPC `worker` réduisent légèrement certains pics purs (`pg18-birep` `H` `-11,9 %`, `pg18-logical` `E3` `-12,2 %`, `pg18-standalone` `E3` `-12,8 %`), en phase avec la sonde A/B (`290,75` vs `323,98 TPS`).
3. **Lois physiques inchangées :** `pg18-sync-streaming` chute de `-94,3 %` à `50 ms` WAN (`29,23 TPS`, `p95 = 727,62 ms`).
  `pg18-birep` diverge encore sur chevauchement (`B2` `+25 929`, `D` `-94 889`).

---

## 4. Guide d'upgrade et d'architecture en production (PG 16 -> 17 -> 18)

### 4.1 Liste de contrôle (`PG 16/17 -> PG 18.6`)

1. **Stockage conteneur :** Monter `/var/lib/postgresql` et résoudre `$PGDATA` (`/var/lib/postgresql/18/docker`) dans `pg_basebackup` et Patroni.
2. **Checksums et AIO :** Activer les checksums avant `pg_upgrade` (`pg_checksums --enable`).
  Garder `io_method=worker` en mixte ou scans.
  Tester `sync` en micro-OLTP RAM et ouvrir `io_uring` dans seccomp avant bascule.
3. **Séquences manuelles sur PG 18 :** Avant [PG 19.0 (`Ch. 15`)](15_clustering_postgresql_19_et_benchmarks.md), exécuter le script `setval()` (Ch. 10, §5.2) sur chaque bascule logique pour éviter `SQLSTATE 23505`.

### 4.2 Frontière honnête : PG 18 natif vs extensions et SQL distribué

| Besoin cible | PG 18 natif suffisant ? | Architecture recommandée |
| :--- | :---: | :--- |
| HA mono-primaire (`RPO=0` métro, parité PG) | **Oui** | **Streaming PG 18 + Patroni** (`pg18-sync` +5,4 % `A`, `46,5k` `C` QPS) |
| Upgrade majeur sans coupure / flux filtrés | **Oui (avec `setval`)** | **Logique PG 18** (`substream=p`, `pubgencols=s`, +73,7 % `B1`, +22,3 % `H`) |
| Actif-actif append-only / clés disjointes | **Oui (`uuidv7()`)** | **Birep PG 18 (`origin=none`) + `uuidv7()` + `confl_*`** (1 988,61 TPS `H`, 0 clash PK) |
| Compteurs chevauchants, LWW, Auto-DDL, 3+ nœuds | **Non** | **pgEdge Spock 5 (`delta_apply` CRDT)** ou **EDB PGD** (PG 18 dérive -94 889 en D) |
| ACID `RPO=0` global, `UNIQUE` global, FK inter-nœuds | **Non** | **YugabyteDB** ou **CockroachDB** (`pg18-birep` reste exposé au piège séquences `23505`) |

---

**Navigation :** [Index](../../README.fr.md) · [Ch. 09 — Méthodologie & Graphiques Log10](09_methodologie_benchmarks_et_graphiques.md) · [Ch. 10 — Streaming vs Logique vs Multi-Maîtres](10_comparatif_streaming_logique_multimaster.md) · [Ch. 11 — Popularité et Vitalité](11_popularite_et_vitalite_ecosysteme.md) · [Ch. 15 — Clustering PG 19.0](15_clustering_postgresql_19_et_benchmarks.md) · [English version](../en/12_postgresql_18_clustering_and_benchmarks.md)
