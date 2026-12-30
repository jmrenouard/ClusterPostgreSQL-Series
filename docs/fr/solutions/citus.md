# 7 — Citus (Extension PostgreSQL de sharding distribué — Coordinateur + Workers + 2PC)

**Série :** Architectures PostgreSQL Multi-Maîtres & Active-Active  
**Auteur :** Jean-Marie Renouard (`jmrenouard`) — [LightPath](https://www.lightpath.fr)  
**Licence :** MIT License

---

| Attribut | Valeur |
| :--- | :--- |
| **ID Catalogue** | `#7` (`Citus 15.0.0 Distributed PostgreSQL 19` / `V1` : `14.2.0 PG 17`) |
| **Topologie Benchmark** | `citus` (`results/*.csv`) |
| **Famille / Niveau** | `T5` / `Niveau 5` — Sharding MPP / 2PC distribué |
| **Versions** | `PostgreSQL 19.0` (`citusdata/citus:15.0.0-pg19`), `Citus 15.0.0`, `HAProxy` (`haproxy:lts-alpine`) |
| **Profil CAP / PACELC** | `CP / PC-EC` (`CP (Coord SPOF / 2PC)` — coordinateur unique + 2PC ; MX optionnel) |
| **Licence / Déploiement** | AGPLv3 / GPL-2.0 (HAProxy) / 4 conteneurs (`docker-compose-citus.yml`) |
| **TDE / Chiffrement au repos** | Absent OSS (`pg_tde` opt.) ; LUKS OS ou Azure CMK + TLS 2PC + `pgBackRest` AES ([Ch. 14](../14_chiffrement_transparent_tde.md)) |

---

## 1. Description de la technologie et rôle

**Citus** est une extension C PostgreSQL (AGPLv3) créant un cluster **Coordinateur + Workers** (`citus_add_node`).
Elle intercepte les *hooks* SQL pour router vers des shards natifs avec `max_prepared_transactions > 0` (`15.0.0-pg19` en `V2`/`T11–T18`/`V5`, `14.2.0-pg17` en `V1 L1–L8`).

Trois classes existent : **distribuées par hachage** (`create_distributed_table`), **référence** (`create_reference_table`, répliquées en 2PC) et **locales** au coordinateur.
Contrairement à `#5 YugabyteDB` ou `#6 CockroachDB`, Citus garde 100 % de PG 19 par shard, sans Raft natif.

---

## 2. Architecture et flux de données

Dans `docker-compose-citus.yml`, `haproxy_citus` (`127.0.0.1:15495->5432`) pointe vers `citus_coord` (`127.0.0.1:15490->5432`, `groupid=0`, `shouldhaveshards=f`), qui route vers `citus_worker1` (`groupid=1`) et `citus_worker2` (`groupid=2`) sur `citus_net` (`citus.shard_count=32`, TLS `verify-ca`) :

```mermaid
flowchart TB
    C["Clients Applicatifs (Entrée unique)"] -->|"TCP 127.0.0.1:15495->5432"| HAP["haproxy_citus (lts-alpine)<br/>pgsql-check | Stats :15499->8404"]
    HAP -->|"TCP 15490->5432"| COORD["citus_coord (PG 19.0 + Citus 15.0.0)<br/>groupid=0 | shouldhaveshards=f | Tables locales"]
    COORD -->|"1PC Shard / 2PC PREPARE + Réf.<br/>libpq + TLS"| W1["citus_worker1 (PG 19.0 + Citus 15.0.0)<br/>127.0.0.1:15491->5432 | groupid=1 | Shards + Réf."]
    COORD -->|"1PC Shard / 2PC PREPARE + Réf.<br/>libpq + TLS"| W2["citus_worker2 (PG 19.0 + Citus 15.0.0)<br/>127.0.0.1:15492->5432 | groupid=2 | Shards + Réf."]
```

Dans le PoC, **Citus MX** (`start_metadata_sync_to_node`) reste désactivé (`B1`–`D` et `H` passent par `citus_coord` seul).
Ensuite, `tc netem` injecte le délai WAN vers `citus_worker1` et `citus_worker2`.

---

## 3. Principes de fonctionnement et modes d'implémentation

1. **Routage 1PC vs 2PC :** Les requêtes ciblant la clé de distribution (`D_hot_conflict` sur `aid`, `H_append_only_insert`) passent en 1PC.
  Le TPC-B (`A`, `B1`, `B2`, `F`) touche `accounts(aid)`, `tellers(tid)` et `branches(bid)`, déclenchant **2PC (`PREPARE TRANSACTION` / `COMMIT PREPARED`)**.
2. **Modèle de latence de commit :**

$$
L_{\text{N5-citus-1PC}} \approx L_{\text{disque}} + \text{RTT}_{\text{coord-worker}}, \qquad L_{\text{N5-citus-2PC}} \approx L_{\text{disque}} + 3 \cdot \text{RTT}_{\text{coord-worker}}
$$

3. **Schéma (`0A000`), colocalisation et MX :** `PRIMARY KEY`/`UNIQUE` distribuées exigent la clé de sharding (`0A000` sinon, `L2`/`L4`).
  Les tables colocalisées gèrent les FK distribuées (`T13` : `10/10`).
  **Citus MX** synchronise aussi les métadonnées aux workers.

| Mode / Type de table | Portée | Mécanique et stratégie de clés | Impact conflit / bascule | Compromis |
| :--- | :--- | :--- | :--- | :--- |
| **Distribuée par hachage (1PC)** *(PoC `D`/`H`)* | `create_distributed_table(..., col)` | Routage mono-shard (`citus.shard_count=32`), FK colocalisées (`T13`) | Verrous PG natifs, dérive `0`, sans surcoût 2PC | Exige la clé de sharding en `WHERE`, `PK` et `UNIQUE` |
| **Distribuée par hachage (2PC)** *(PoC `A`/`B1`/`B2`)* | DML multi-shards | Le coordinateur exécute `PREPARE` / `COMMIT PREPARED` sur les workers | Dérive `0` (`PASS_CONVERGED`) ; `RR` lève `40001` (`L3`) | `-62,9 %` TPC-B LAN (`292.14` vs `788.23` seul) et `-93,6 %` WAN |
| **Tables de référence** *(PoC `L7`)* | `create_reference_table(...)` | Copie complète maintenue synchrone par 2PC sur tous les workers | Lecture résiliente (`L7` : `worker2` arrêté, réf. OK) | Bloque les écritures si un worker est injoignable |
| **Tables locales coordinateur** *(PoC)* | Tables non shardées sur `citus_coord` | Stockage local au coordinateur (`groupid=0`, `shouldhaveshards=f`) | Séquence unique (`L1` `1.62 ms`, `T18` `next_id=51`) | Non distribué ; coordinateur SPOF |
| **Citus MX Multi-Coord** *(Arch. — Hors PoC)* | `start_metadata_sync_to_node` | Synchronise les métadonnées pour entrer en SQL sur chaque worker | Supprime le goulot d'entrée du coordinateur unique | Exige toujours une HA externe ; coût sync métadonnées |
| **HA Patroni Worker/Coord** *(Arch. — Hors PoC)* | Standby streaming par nœud | Couple coordinateur et workers avec Patroni + `etcd` | Évite coupure `08006` (`T16`) et SPOF (`L8`, `RTO 10–30 s`) | Double ou triple l'empreinte de conteneurs |

---

## 4. Forces et faiblesses

| Forces | Faiblesses et pièges opérationnels |
| :--- | :--- |
| **Débit colocalisé et ajout élevé :** `1381.76 TPS` (`D`, dérive `0`), `2160.83 TPS` (`H`), `15924.95 TPS` (`C`), `15495.87 TPS` (`E4`) et `22654 rows/s` en bulk (`T11`). | **Surcoût 2PC & plafond concurrence :** Le TPC-B multi-clés chute de `-62,9 %` (`292.14` vs `788.23 TPS`) ; `G_conc` sature à `316.45` (`c=8`) -> `313.46 TPS` (`c=32`, `p95=298.299 ms`). |
| **Sémantique cœur PG 19 & dérive `0` :** `0` reprise `40001` en `V1/V2` `A`–`H` (`V5` `E`/`E3` : `2`/`18`), `L3` `READ COMMITTED` sérialise (`1100`), `L5` propage `ALTER TABLE` + `SAVEPOINT`, `T13` FK `10/10`. | **Effondrement 2PC sur WAN (`Suite F`) :** Chute de `-93,6 %` à `25 ms` WAN (`18.84 TPS`, `p95=863.507 ms`) et `10.28 TPS` à `50 ms` (`p95=1527.651 ms`). |
| **Riche compatibilité PG & séquence unique :** `pg_trgm`, `uuid-ossp`, `TEMP TABLE`, `LISTEN/NOTIFY` et `pg_try_advisory_lock(42)` sur coord passent (`L6`), `L1` `1.62 ms`, `T18` `next_id=51`. | **Pièges de schéma `0A000` (`L2`/`L4`/`L6`) :** `ADD PRIMARY KEY`/`serial` post-sharding et `UNIQUE` sans clé bloqués (`0A000`), `vector` renvoie `ERR(0A000)` dans `citus:14.2.0-pg17` (`V1 L6`). |
| **2PC déterministe & lectures réf. (`L7`) :** Garantit `0` dérive (`A`/`B1`/`B2`/`D`) et maintient tables de référence + `worker1` lisibles si `worker2` tombe (`L7`). | **Zéro HA native (`L8`/`T16`) :** Arrêt du coordinateur bloque tout (`L8`) ; `SIGKILL` `worker2` lève `08006` (`T16`, `21/21` au redémarrage) ; `E`/`E3` `6`/`66` erreurs vs `112`/`192` seul. |

---

## 5. Résultats empiriques, limites fonctionnelles et spec PoC

Tests `V1/V2` à `pg_scale = 2` (`retries_40001 = 0`).
En `V5` optimisé (`PG_SCALE=20`, Ch. 13, `benchmark_optimized.csv`) : `449.05` `A`, `1 059.54` `G_c32`, `2 327.88` `H`, `29.17` `F_25ms`, `69.67` `E` (`rt=2`) et `532.88` `E3` (`rt=18`).
Seules `Avg`, `Stddev` (`0` `sysbench`) et `p95` sont mesurées (`p99` absent).

### Tableau A — Charges principales et étendues (`benchmark_summary.csv`, `benchmark_extended_workloads.csv`)

| Suite | Cl / Dur | TPS | QPS | Avg / Stddev / p95 (ms) | Validées (Échecs) | Dérive | Statut |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `A_single_rw` | 8 / 20s | 292.14 | N/A | 27.345 / 26.087 / 62.475 | 5847 (0) | 0 | `PASS_CONVERGED` |
| `B1_disjoint_rw` | 8 / 20s | 279.05 | N/A | 28.628 / 25.621 / 52.893 | 5602 (0) | 0 | `PASS_CONVERGED` |
| `B2_overlap_rw` | 8 / 20s | 285.81 | N/A | 27.959 / 30.461 / 66.962 | 5719 (0) | 0 | `PASS_CONVERGED` |
| `C_multinode_ro` | 16 / 20s | 15924.95 | N/A | 0.978 / 0.275 / 1.473 | 317959 (0) | 0 | `PASS` |
| `D_hot_conflict` | 8 / 15s | 1381.76 | N/A | 5.775 / 5.761 / 8.784 | 20719 (0) | 0 | `PASS_CONVERGED` |
| `E_sysbench_oltp_rw` | 8 / 20s | 72.58 | 1456.92 | 110.05 / 0 / 132.49 | 1460 (6) | 0 | `PASS` |
| `E2_sysbench_oltp_ro` | 8 / 12s | 65.89 | 1054.29 | 120.97 / 0 / 150.29 | 798 (0) | 0 | `PASS` |
| `E3_sysbench_oltp_wo` | 8 / 12s | 612.37 | 3696.08 | 13.05 / 0 / 18.95 | 7358 (66) | 0 | `PASS` |
| `E4_sysbench_point_select` | 16 / 12s | 15495.87 | 15495.87 | 1.03 / 0 / 1.58 | 186389 (0) | 0 | `PASS` |
| `H_append_only_insert` | 8 / 12s | 2160.83 | N/A | 3.682 / 3.29 / 5.534 | 26028 (0) | 0 | `PASS_CONVERGED` |
| `F_wan_netem_25ms` | 8 / 15s | 18.84 | N/A | 420.524 / 214.947 / 863.507 | 288 (0) | 0 | `PASS_NETEM_25MS` |

### Tableau B — Balayages concurrence & WAN (`benchmark_concurrency_sweep.csv`, `benchmark_wan_sweep.csv`)

| Suite | Param | TPS | Avg / Stddev / p95 (ms) | Validées | Statut |
| :--- | :---: | :---: | :---: | :---: | :--- |
| `G_conc_c1` (8s) | 1 cl | 134.52 | 7.425 / 3.651 / 11.708 | 1079 | `PASS` |
| `G_conc_c4` (8s) | 4 cl | 302.1 | 13.211 / 6.098 / 21.954 | 2420 | `PASS` |
| `G_conc_c8` (8s) | 8 cl | 316.45 | 25.22 / 16.85 / 60.227 | 2533 | `PASS` |
| `G_conc_c16` (8s) | 16 cl | 247.01 | 64.447 / 77.764 / 186.278 | 1981 | `PASS` |
| `G_conc_c32` (8s) | 32 cl | 313.46 | 101.229 / 104.365 / 298.299 | 2522 | `PASS` |
| `F_wan_netem_10ms` (12s) | 10 ms | 43.93 | 180.805 / 96.104 / 382.264 | 533 | `PASS_NETEM_10MS` |
| `F_wan_netem_25ms` (15s) | 25 ms | 18.84 | 420.524 / 214.947 / 863.507 | 288 | `PASS_NETEM_25MS` |
| `F_wan_netem_50ms` (12s) | 50 ms | 10.28 | 760.148 / 344.968 / 1527.651 | 130 | `PASS_NETEM_50MS` |

### Tableau C — Limites fonctionnelles (`F1`, `L1–L8`) et sondes étendues (`T11–T18`)

| Sonde | Résultat empirique observé |
| :--- | :--- |
| `F1` Santé | `PASS: Citus=15.0.0 (PG 19.0) active_workers=2` *(V1 `L1–L8` sous `14.2.0-pg17`)* |
| `L1` PK `SERIAL` | `PASS: single coordinator sequence (avg 1.62ms)` |
| `L2` Sans PK | `EXPECTED_LIMITATION: 0A000 ADD PRIMARY KEY/serial blocked post-distribution; upfront PK(aid hid) works` |
| `L3` *Lost Update* | `PASS: RC_bal=1100; RR raises SQLSTATE 40001 on concurrent update` |
| `L4` Conflit `UNIQUE` | `EXPECTED_LIMITATION: 0A000 UNIQUE without dist key unsupported; composite (dist_key email) OK` |
| `L5` DDL & `SAVEPOINT` | `PASS: ALTER TABLE propagated to worker shards; tx DDL and SAVEPOINT OK` |
| `L6` Fonctions PG | `PASS: adv_lock LISTEN/NOTIFY TEMP pg_trgm uuid-ossp OK; vector=ERR(0A000)` *(verrou consultatif testé sur coord seul)* |
| `L7` Panne nœud | `PARTIAL: ref reads & worker1 OK; worker2 shards error until restart` |
| `L8` Quorum | `EXPECTED_LIMITATION: single coordinator outage halts distributed queries` |
| `T11` Bulk 10k | `PASS: 22654 rows/s (441ms); catchup=0ms (single-view)` |
| `T12` Upd vs Del | `PASS: consensus (upd=OK del=OK) nodes=DELETED` |
| `T13` Course FK | `PASS: 10/10 immediate cross-node child inserts consistent (0 FK errors)` |
| `T14` MD5 riche | `PASS: 1/1 identical md5=00493e3a (BYTEA=65536B JSONB/NULL/TS/UTF8)` |
| `T15` Lag visibilité | `p50=1.21ms p95=10.87ms max=16.06ms (n=30)` |
| `T16` SIGKILL RPO | `EXPECTED_LIMITATION: worker2 SIGKILL failed query (rc=1 08006); recovered 21/21` |
| `T17` Tx longue | `PASS: NO_DIRTY_READ; side_tx_unblocked(106ms); post_commit_vis=108ms (ok=True)` |
| `T18` Seq (50) | `PASS: single sequence safe (next_id=51)` |
| **SQLSTATEs** | `L1–L8: 0A000;40001` \| `T11–T18: 08006` |

### Tableau D — Spécification Docker & HAProxy PoC (`env/multi-db-docker-env/`)

| Paramètre | Configuration / Observation PoC |
| :--- | :--- |
| **Compose & Scripts** | `docker-compose-citus.yml` + `scripts/citus/setup_citus.sh` + `conf/haproxy/citus.cfg` + `tests/test_citus.sh` |
| **Nœuds & HAProxy** | `citus_coord` (`:15490:5432`), `citus_worker1..2` (`:15491..15492:5432`), `haproxy_citus` (`:15495:5432`, stats `:15499:8404`) |
| **Image & Ressources** | `citusdata/citus:15.0.0-pg19` (`PG 19.0`, `mem_limit: 2048m`), `haproxy:lts-alpine` (`64m`), `citus_net`, TLS `verify-ca` |
| **GUCs & Setup** | `shared_preload_libraries=citus`, `shared_buffers=512MB`, `max_connections=200`, `citus.shard_count=32`, `citus_set_coordinator_host`, `citus_add_node`, `PK(aid, hid)` sur `pgbench_history`. |

## 6. Popularité GitHub, présence Git et vitalité de maintenance (`results/project_popularity.csv`)

Télémétrie GitHub en direct (`2026-12-24T19:44:06Z`, `archived = false` sauf `N/A`) :

| Projet | Présence / Rôle Git | Dépôt (`Compte / Dépôts`) | Stars / Forks / Watch | Commits (`Tot / 12m`) | Contrib / Issues | Lang / SPDX | Tag / Dernier Push |
| :--- | :--- | :--- | :---: | :---: | :---: | :--- | :--- |
| **Citus (#7)** | `Yes` -- `Primary` | [`citusdata/citus`](https://github.com/citusdata/citus) (`Org / 67`) | 12900 / 816 / 211 | 7418 / 217 | 154 / 507 | C / `AGPL-3.0` | `v15.0.0` / `2026-12-23T17:35:45Z` |

- **Niveau de maintenance :** **Niveau A (OSS Actif)** -- `citusdata/citus` totalise `217` commits/12m (`7 418` total, `154` contributeurs, `12 900` stars, `507` issues).
- **Fraîcheur / Actualité :** **À jour -- Actif** -- Dernier push `2026-12-23T17:35:45Z`, `217` commits/12m, dernière version `v15.0.0`.
- **Maintenabilité opérationnelle :** **Modéré** -- Extension C PG (`AGPL-3.0`).
  Elle impose la clé de distribution (`0A000`) et une HA externe (`08006`).

---

**Navigation :** [Index](../../../README.fr.md) · [Ch. 03b — Distribué, triggers et cloud](../03b_catalogue_distribue_triggers_cloud.md) · [Ch. 10 — Streaming vs Logique vs Multi-Maîtres](../10_comparatif_streaming_logique_multimaster.md) · [English version](../../en/solutions/citus.md)
