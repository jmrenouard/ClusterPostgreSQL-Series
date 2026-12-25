# 15b — PostgreSQL 17 Streaming Physique & Patroni HA

**Série :** Architectures PostgreSQL Multi-Maîtres & Active-Active  
**Auteur :** Jean-Marie Renouard (`jmrenouard`) — [LightPath](https://www.lightpath.fr)  
**Licence :** MIT License

---

| Attribut | Valeur |
| :--- | :--- |
| **ID Catalogue** | `#15b` (`#15 Baseline` dans `results/functional_limits_matrix.csv`) |
| **Topologies Benchmark** | `pg17-async-streaming`, `pg17-sync-streaming` (`results/*.csv`) ; HA : `docker-compose-patroni.yml` |
| **Famille / Niveau** | `T1` (`pg17-async-streaming`, `Niveau 1`) & `T2` (`pg17-sync-streaming`, `Niveau 2`) |
| **Versions** | `PostgreSQL 17.11` (`postgres:17`), `Patroni + etcd v3 + HAProxy` (`patroni-rhel8-*`) |
| **CAP / PACELC** | Async : `AP / PA-EL (standby asynchrone)` \| Sync : `CP / PC-EC (standby synchrone)` (`RPO = 0`) |
| **Licence / Stack** | PostgreSQL License / MIT (Patroni) / Apache-2.0 (etcd) / GPL-2.0 (HAProxy) |
| **TDE / Chiffrement au repos** | Absent cœur (`pg_tde`/PGEE) ; KEK partagée WAL + LUKS/TLS ([Ch. 14](../14_chiffrement_transparent_tde.md)) |

---

## 1. Description et rôle

La **réplication physique streaming** expédie le WAL 8 Kio (`walsender` -> `walreceiver`), rejouant heap, index, séqs et DDL (`hot_standby = on`).

Modes **async (`N1`/`T1`)** / **sync (`N2`/`T2`)** avec **Patroni + etcd + HAProxy** (`docker-compose-patroni.yml`) : Raft HA (`RTO ~ 10–30 s`), routage `/primary`/`/replica`.

---

## 2. Architecture et flux de données

Le PoC sépare le streaming brut (`15434/15435`, `15432/15433`) de Patroni HA 7 conteneurs (`patroni_net`, `etcd` mTLS, REST `:8008`) :

```mermaid
flowchart TB
    C["Clients"] -->|"RW :5000 / RO :5001"| HAP["haproxy-patroni<br/>RW :5000 | RO :5001 | Stats :7000"]
    HAP -->|"GET /primary :8008 SSL"| N1["node1 Primaire RW :5432"]
    HAP -->|"GET /replica :8008 SSL"| N2["node2 Standby RO :5432 (25006)"]
    HAP -.->|"secours"| N3["node3 Standby RO :5432"]
    N1 -->|"WAL 8 Kio (Async T1 / Sync T2)"| N2
    N1 -->|"WAL 8 Kio"| N3
    N1 <-->|"Bail HTTPS :2379"| ETCD["etcd1..3 DCS Raft (mTLS :2379/:2380)"]
    N2 <--> ETCD
    N3 <--> ETCD
```

Les standbys rejettent les écritures (`SQLSTATE 25006`) : zéro conflit.

---

## 3. Principes de fonctionnement et modes

1. **Slot & `pg_basebackup` :** `pg_basebackup -Fp -Xs -P -R -S slot_stream_standby` retient le WAL si coupure (`3088B` en `L7`).
2. **Modèle de latence de commit :**

$$
L_{\text{N1-async}} \approx L_{\text{disque}}, \qquad L_{\text{N2-sync}} \approx L_{\text{disque}} + \text{RTT}_{\text{standby}}
$$

3. **Bail Patroni :** `node1..3` lancent `patroni /etc/patroni.yml` (`supervisord`), renouvelant le bail `etcd` (`ttl=30`, `loop_wait=10`, `retry_timeout=10`) avec fencing.

| Mode / Paramètre | Portée | Chemin de commit | RPO / Blocage | Compromis |
| :--- | :--- | :--- | :--- | :--- |
| **`pg17-async-streaming`** (`N1`, PoC) | `synchronous_standby_names=''` | Flush local ; async | `RPO > 0` ; sans gel | `542.93 TPS` (`A`) ; WAN `25ms` `567.81` |
| **`pg17-sync-streaming`** (`N2`, PoC) | `synchronous_commit=on` | Flush primaire + standby | **`RPO = 0`** ; perte **gèle** | `482.52 TPS` (`-38,8 %` vs standalone) ; `60.05 TPS` WAN `25ms` |
| **`remote_write`** | Session/global *(Arch.)* | `write()` OS (sans `fsync`) | Survit crash PG ; `RPO > 0` | Latence < `on` |
| **`remote_apply`** | Session/global *(Arch.)* | Rejeu standby pré-`COMMIT` | **`RPO = 0`** + RO strict | Latence sync max |
| **`off` / `local`** | Session *(Arch.)* | `off` : async ; `local` : flush local | Relâche synchro/tx | Fast-path non critique |
| **`FIRST 1` / `ANY k`** | `synchronous_standby_names` | Priorité vs quorum `k`/`N` | Évite gel si `N >= 2` | Exige >=2 standbys |
| **Patroni + etcd + HAProxy** | Contrôle HA | Raft, `/primary` & `/replica` (`3s/fall 3/rise 2`) | Bascule auto (`RTO ~ 10–30 s`) | Remplace `pg_promote()` |

---

## 4. Forces et faiblesses

| Forces | Faiblesses et pièges opérationnels |
| :--- | :--- |
| **Parité PG 100 % :** DML sans PK (`L2`), DDL/`SAVEPOINT` (`L5`), séqs (`T18` : `66\|true`, `next_id=67`), `pg_largeobject`, exts (`L6`). | **WAN & gel (`N2`) :** `25ms` WAN -> `60.05 TPS` (`-87,6 %` vs LAN), `50ms` -> `17.69` ; perte sync gèle le primaire (`L7`/`L8`). |
| **Zéro dérive (`0`) :** Zéro conflit (`A`–`D`), zéro `40001`, `RPO = 0` sur `SIGKILL` (`T16` : `20/20`). | **Mono-maître :** Rejet `25006` sur standby (`T12`, `T13`) ; écriture scalée = sharding (`#7`) ou MM. |
| **Lecture scalée :** `38179.27` (async) / `34744.97 TPS` (sync) en `C` ; `117421.55` / `105757.24 TPS` en `E4`. | **Couplage binaire :** Même majeur PG, CPU et `glibc` requis (pas d'upgrade PG 15 -> 17). |
| **HA clôturée (Patroni) :** Raft `etcd` + coupure HAProxy sans logique app. | **Inflation WAL (`L7`) :** Slot offline garde WAL (`3088B` en test) sans `max_slot_wal_keep_size`. |

---

## 5. Résultats empiriques, limites fonctionnelles et spec PoC

Tests à `pg_scale = 2` (`retries_40001 = 0`, `balance_drift = 0`). Seules `Avg`, `Stddev` (`0` pour `sysbench`) et `p95` sont mesurées (la latence p99 n'est pas mesurée).

### Tableau A — Charges (`benchmark_summary.csv`, `benchmark_extended_workloads.csv`)

| Suite (Cl/Dur) | Async TPS | Async Avg/Std/p95 (ms) | Async Comm(Fail) | Sync TPS | Sync Avg/Std/p95 (ms) | Sync Comm(Fail) | Statut (Les deux) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `A_single_rw` (8/20s) | 542.93 | 14.719 / 18.755 / 37.536 | 10853 (0) | 482.52 | 16.559 / 14.427 / 42.646 | 9650 (0) | `PASS_SINGLE_PRIMARY` |
| `B1_disjoint_rw` (8/20s) | 546.05 | 14.621 / 17.232 / 27.852 | 10950 (0) | 515.6 | 15.494 / 11.132 / 29.992 | 10308 (0) | `PASS_SINGLE_PRIMARY` |
| `B2_overlap_rw` (8/20s) | 546.39 | 14.623 / 18.217 / 35.791 | 10926 (0) | 489.56 | 16.32 / 15.714 / 41.752 | 9791 (0) | `PASS_SINGLE_PRIMARY` |
| `C_multinode_ro` (16/20s) | 38179.27 | 0.398 / 0.169 / 0.663 | 762502 (0) | 34744.97 | 0.436 / 0.153 / 0.705 | 694048 (0) | `PASS` |
| `D_hot_conflict` (8/15s) | 2122.43 | 3.749 / 3.932 / 5.813 | 31786 (0) | 1274.59 | 6.263 / 3.676 / 9.656 | 19103 (0) | `PASS_SINGLE_PRIMARY` |
| `E_sysbench_rw` (8/20s) | 849.55 | 9.41 / 0 / 11.87 | 17014 (77) | 663.82 | 12.04 / 0 / 17.63 | 13287 (81) | `PASS` (QPS `17060.14`/`13349.30`) |
| `E2_sysbench_ro` (8/12s) | 1722.65 | 4.64 / 0 / 5.28 | 20685 (0) | 1543.31 | 5.18/0/6.55 | 18533(0) | `PASS` (QPS `27562.45`/`24693.02`) |
| `E3_sysbench_wo` (8/12s) | 1232.97 | 6.48 / 0 / 12.75 | 14804 (163) | 926.85 | 8.62/0/16.12 | 11196(116) | `PASS` (QPS `7452.14`/`5599.5`) |
| `E4_point_sel` (16/12s) | 117421.55 | 0.14 / 0 / 0.31 | 1410375 (0) | 105757.24 | 0.15/0/0.35 | 1270555(0) | `PASS` (`QPS = TPS`) |
| `H_append_only` (8/12s) | 2273.61 | 3.493 / 4.88 / 4.563 | 27236 (0) | 1207.38 | 6.612/7.695/12.917 | 14461(0) | `PASS_SINGLE_PRIMARY` |
| `F_wan_netem_25ms` (8/15s) | 567.81 | 14.069 / 16.434 / 35.27 | 8510 (0) | 60.05 | 132.38 / 93.374 / 330.722 | 910 (0) | `PASS_NETEM_25MS` |

### Tableau B — Balayages concurrence & WAN (`benchmark_concurrency_sweep.csv`, `benchmark_wan_sweep.csv`)

| Suite | Param | Async TPS | Async Avg/Std/p95 (ms) | Async Comm | Sync TPS | Sync Avg/Std/p95 (ms) | Sync Comm | Statut (Les deux) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `G_conc_c1` (8s) | 1 cl | 335.88 | 2.968 / 2.163 / 4.08 | 2684 | 215.59 | 4.631/3.967/6.408 | 1722 | `PASS` |
| `G_conc_c4` (8s) | 4 cl | 560.92 | 7.114 / 10.447 / 11.505 | 4481 | 291.54 | 13.695/14.114/40.13 | 2328 | `PASS` |
| `G_conc_c8` (8s) | 8 cl | 525.32 | 15.204 / 15.372 / 38.671 | 4195 | 410.45 | 19.458/18.055/50.839 | 3281 | `PASS` |
| `G_conc_c16` (8s) | 16 cl | 622.56 | 25.637 / 28.548 / 73.661 | 4971 | 401.06 | 39.771/42.757/118.609 | 3205 | `PASS` |
| `G_conc_c32` (8s) | 32 cl | 539.28 | 58.608 / 70.977 / 196.517 | 4443 | 295.52 | 107.549/128.905/362.116 | 2369 | `PASS` |
| `F_wan_netem_10ms` (12s) | 10 ms | 541.19 | 14.761 / 16.926 / 37.204 | 6487 | 122.18 | 65.286 / 50.246 / 160.508 | 1470 | `PASS_NETEM_10MS` |
| `F_wan_netem_25ms` (15s) | 25 ms | 567.81 | 14.069 / 16.434 / 35.27 | 8510 | 60.05 | 132.38 / 93.374 / 330.722 | 910 | `PASS_NETEM_25MS` |
| `F_wan_netem_50ms` (12s) | 50 ms | 462.79 | 17.265 / 23.968 / 49.879 | 5549 | 17.69 | 443.824 / 438.157 / 1466.805 | 220 | `PASS_NETEM_50MS` |

### Tableau C — Limites (`F1`, `L1–L8`) & sondes (`T11–T18`)

| Sonde | Async (`pg17-async-streaming`) | Sync (`pg17-sync-streaming`) |
| :--- | :--- | :--- |
| `F1` Santé | `PASS` : `wal_level=replica sync_state=async slot_active=t rec=f/t` | `PASS` : `sync_state=sync synchronous_commit=on` |
| `L1` PK `SERIAL` | `PASS` : WAL préserve seq sur `pg_promote` (`pri_lv=50 stb_lv=66 next_id=67`; 0 `23505`) | `N/A` : séquence primaire unique |
| `L2` Sans PK | `PASS` : WAL physique réplique `UPDATE`/`DELETE` sans PK | `PASS` : WAL réplique tout changement heap |
| `L3` *Lost Upd.* | `PASS` : verrous primaire (0 dérive) ; standby rejette (`25006`) | `PASS` : verrous sur primaire (0 dérive) |
| `L4` `UNIQUE` | `PASS` : `23505` sur primaire ; standby RO (`25006`) | `PASS` : `23505` sur primaire |
| `L5` DDL/Svp | `PASS` : réplique `ALTER TABLE ADD COLUMN` & `SAVEPOINT` | `PASS` : réplique DDL & `SAVEPOINT` |
| `L6` Fonct. PG | `EXPECTED_LIMITATION` : `adv_lock`/`LISTEN` locaux ; `TEMP` rejeté (`25006`) | `PASS` : `adv_lock`/`LISTEN` locaux ; standby RO |
| `L7` Panne | `PASS` : primaire ok ; slot `active=false`, WAL `3088B` ; rattrapage `10/10` | `EXPECTED_LIMITATION` : commits bloqués si standby sync hors ligne (`RPO=0`) |
| `L8` Quorum | `N/A` : `AP` async continue (risque `RPO > 0` si panne primaire) | `EXPECTED_LIMITATION` : perte `1/2` standby sync gèle écritures sauf assouplissement (`unless relaxed`) |
| `T11` Bulk10k | `PASS` : `81101 rows/s` (`123ms`) ; `peer_catchup=94.6ms` | `PASS` : `76666 rows/s` (`130ms`) ; `peer_catchup=94.5ms` |
| `T12` Upd/Del | `PASS` : `DELETE` standby rejeté (`25006`) ; primaire sérialisé (`DELETED`) | `PASS` : `DELETE` standby rejeté (`25006`) ; primaire sérialisé (`DELETED`) |
| `T13` FK Race | `EXPECTED_LIMITATION` : `0/10` ok ; `failures=25006x10` | `EXPECTED_LIMITATION` : `0/10` ok ; `failures=25006x10` |
| `T14` MD5 | `PASS` : `2/2` `md5=00493e3a` (`BYTEA=65536B` JSONB/NULL/TS/UTF8) | `PASS` : `2/2` `md5=00493e3a` (`BYTEA=65536B` JSONB/NULL/TS/UTF8) |
| `T15` Lag vis. | `p50=3.77ms p95=4.46ms max=8.01ms (n=30)` | `p50=0.98ms p95=1.43ms max=1.64ms (n=30)` |
| `T16` SIGKILL | `PASS` : `peer_surv=20/20 RPO=0 RO_standby` ; `post_restart=21/21` | `PASS` : `peer_surv=20/20 RPO=0 RO_standby` ; `post_restart=21/21` |
| `T17` Tx longue | `PASS` : `NO_DIRTY_READ` ; `side_tx(102ms)` ; `post_commit_vis=94ms (ok=True)` | `PASS` : `NO_DIRTY_READ` ; `side_tx(94ms)` ; `post_commit_vis=93ms (ok=True)` |
| `T18` Seq (50) | `PASS` : seq sync WAL (`last_value=66\|true` ; sûre sur `pg_promote`) | `PASS` : seq sync WAL (`last_value=66\|true` ; sûre sur `pg_promote`) |
| **SQLSTATEs** | `L1–L8: 25006` \| `T11–T18: 25006` | `L1–L8: 23505;25006` \| `T11–T18: 25006` |

### Tableau D — Stacks Docker PoC (`env/multi-db-docker-env/`)

| Stack | Compose & Setup | Conteneurs, Ports & Images | GUCs / Notes clés |
| :--- | :--- | :--- | :--- |
| **Streaming** | `docker-compose-pg-streaming.yml` + `scripts/pg_streaming/setup_pg_streaming.sh` | `pg_stream_primary` (`15434:5432`), `pg_stream_standby` (`15435:5432`), `postgres:17` | `wal_level=replica`, `wal_keep_size=64MB`, slot `slot_stream_standby`, `hot_standby=on` |
| **Paire Sync** | `docker-compose-pg17-baseline.yml` + `scripts/bench_pg_v2_runner.sh` (`ALTER SYSTEM`; `scripts/setup_pg17_baseline.sh`) | `pg17_sync_primary` (`15432:5432`), `pg17_sync_standby` (`15433:5432`), `postgres:17` | `synchronous_standby_names='pg17_sync_standby'`, `synchronous_commit='on'` |
| **Patroni HA** | `docker-compose-patroni.yml` + `conf/haproxy-patroni.cfg` | `etcd1..3` (`2379:2379`), `node1..3` (`5432`/`8008`), `haproxy-patroni` (`5000/5001/7000`), `patroni-rhel8-*` | mTLS `etcd`, `hostssl`/`verify-ca` ; `/etc/patroni.yml` (`ttl=30/loop_wait=10/retry_timeout=10`). PgBouncer `:6432` absent du compose. |

## 6. Popularité GitHub, présence Git et vitalité de maintenance (`results/project_popularity.csv`)

Télémétrie GitHub en direct (`2026-12-24T19:44:06Z`, `archived = false` sauf `N/A`) :

| Projet | Présence / Rôle Git | Dépôt (`Compte / Dépôts`) | Stars / Forks / Watch | Commits (`Tot / 12m`) | Contrib / Issues | Lang / SPDX | Tag / Dernier Push |
| :--- | :--- | :--- | :---: | :---: | :---: | :--- | :--- |
| **PostgreSQL Core** | `Yes (Mirror)` -- Miroir (`git.postgresql.org`) | [`postgres/postgres`](https://github.com/postgres/postgres) (`Org / 6`) | 23329 / 6121 / 635 | 66389 / 3442 | 58 / 0 | C / `NOASSERTION` | `REL_19_0` / `2026-12-24T16:16:28Z` |
| **Patroni HA** | `Yes` -- Primaire | [`patroni/patroni`](https://github.com/patroni/patroni) (`Org / 2`) | 8910 / 1063 / 121 | 2751 / 173 | 250 / 60 | Python / `MIT` | `v5.0.0` / `2026-12-24T19:32:20Z` |

- **Niveau de maintenance :** **Niveau S (Cœur)** -- `postgres/postgres` (`3442` commits/12m) & `patroni/patroni` (**Niveau A (OSS Actif)**, `173` commits/12m, `250` contributeurs).
- **Fraîcheur / Actualité :** **Actuel -- Actif au quotidien** -- Dernier push `2026-12-24T16:16:28Z` / `2026-12-24T19:32:20Z`, `3442` / `173` commits/12m, dernière version `REL_19_0` / `v5.0.0`.
- **Maintenabilité opérationnelle :** **Risque faible** -- Cœur multi-éditeurs et HA MIT, imposant le suivi de `max_slot_wal_keep_size` et du quorum `etcd`.

---

**Navigation :** [Index](../../../README.fr.md) · [Ch. 03a — Solutions natives et extensions](../03a_catalogue_natif_et_extensions.md) · [Ch. 10 — Streaming vs Logique vs Multi-Maîtres](../10_comparatif_streaming_logique_multimaster.md) · [English version](../../en/solutions/pg17_physical_streaming_patroni.md)
