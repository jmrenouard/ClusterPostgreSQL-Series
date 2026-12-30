# #19 - PostgreSQL 19.0 Clustering Natif (Séquences, REPACK, WAIT & AIO)

**Série :** Architectures PostgreSQL Multi-Maîtres & Active-Active  
**Auteur :** Jean-Marie Renouard (`jmrenouard`) — [LightPath](https://www.lightpath.fr)  
**Licence :** MIT License  
**Langue :** [English version](../../en/solutions/pg19_native_clustering.md)

---

| Attribut | Valeur |
| :--- | :--- |
| **ID Catalogue** | `#19` (`PostgreSQL 19.0 Native Clustering` sur les 5 niveaux natifs) |
| **Topologies Benchmark** | `pg19-standalone`, `pg19-async-streaming`, `pg19-sync-streaming`, `pg19-logical`, `pg19-birep` (`results/benchmark_pg19.csv`, 87 lignes) |
| **Version Moteur** | `PostgreSQL 19.0 (Debian 19.0-2.pgdg13+1)` (`postgres:19`) |
| **Profil CAP / PACELC** | `Single-Node (CA)` \| `AP / PA-EL` (async, logique, birep) \| `CP / PC-EC` (streaming synchrone, `RPO = 0`) |
| **Stockage, AIO & Verrous** | `PGDATA=/var/lib/postgresql/19/docker`, `io_method=worker` (`io_min=2`, `io_max=4`), `data_checksums=on`, `max_locks_per_transaction=128` |
| **Logique & Ops PG 19** | `wal_level` dynamique (`effective_wal_level`), `FOR ALL SEQUENCES` / `REFRESH SEQUENCES`, `REPACK (CONCURRENTLY)`, `WAIT FOR LSN`, `uuidv7()` |
| **Licence / Stacks Docker** | PostgreSQL License / `docker-compose-pg19-streaming.yml`, `docker-compose-pg19-logical.yml`, `docker-compose-pg19-birep.yml` |
| **TDE / Chiffrement au repos** | Absent cœur PG 19.0 ; LUKS OS ou KMS externe avec TLS 1.3 ([Ch. 14](../14_chiffrement_transparent_tde.md)) |

---

## 1. Présentation et principes de fonctionnement (PG 17 vs PG 18 vs PG 19.0)

**PostgreSQL 19.0** lève des verrous opérationnels de réplication et maintenance sans modifier la physique mono-écrivain.
L'opérateur promeut `effective_wal_level` de `replica` à `logical` sans redémarrage, compacte les tables avec `REPACK (CONCURRENTLY)` et garantit les lectures sur secondaire avec `WAIT FOR LSN`.
Il ajoute `FOR ALL SEQUENCES`, `ALTER SUBSCRIPTION ... REFRESH SEQUENCES`, l'AIO adaptative (`io_min_workers=2`, `io_max_workers=4`) et `max_locks_per_transaction=128`.

Nous quantifions le ratio générationnel $S_{19/18}$ et le gain optimisé $G_{\text{opt}}$ à `PG_SCALE=20` selon :

$$
S_{19/18} = \frac{\text{TPS}_{\text{PG19}}}{\text{TPS}_{\text{PG18}}}, \qquad G_{\text{opt}} = \frac{\text{TPS}_{\text{opt}}(\text{scale}=20)}{\text{TPS}_{\text{base}}(\text{scale}=2)}
$$

- **Sync séquences (`T18` vs `L1`) :** `FOR ALL SEQUENCES` + `REFRESH SEQUENCES` synchronise l'abonné à `75|true` (`next_id=76`, `PASS`).
  Comme `REFRESH SEQUENCES` capture un instantané, les `SERIAL` concurrents (`L1`) déclenchent encore `SQLSTATE 23505`, rendant `uuidv7()` (`50/50`) indispensable.
- **Zéro LWW/CRDT ni DDL :** `pg19-birep` (`origin=none`) diverge encore sur compteurs partagés (`B2` `27,870`, `D` `-95,197`) et ignore `ALTER TABLE`.

| Capacité / Défaut | PostgreSQL 17 | PostgreSQL 18 | PostgreSQL 19 (`19.0`) |
| :--- | :--- | :--- | :--- |
| **`wal_level` dynamique & Verrous** | Redémarrage requis, `max_locks=64` | Redémarrage requis, `max_locks=64` | **`effective_wal_level` en ligne**, `max_locks_per_transaction=128` |
| **AIO & Compactage** | I/O `sync`, `pg_repack` externe | `io_method=worker` (`3`), `pg_repack` | **`io_min=2` / `io_max=4`**, **`REPACK (CONCURRENTLY)`** natif |
| **Attente lecture standby** | Boucle `pg_last_wal_replay_lsn()` | Boucle `pg_last_wal_replay_lsn()` | **`WAIT FOR LSN`** natif (`WAIT_FOR_LSN=PASS`) |
| **Sync Séquences (`T18`)** | Absent (piège `23505`) | `SQLSTATE 42601` | **`FOR ALL SEQUENCES` + `REFRESH SEQUENCES`** (instantané) |
| **PK Actif-Actif & Conflits** | Pas / 6 `confl_*` | `uuidv7()` / 7 `confl_*` | **`uuidv7()` (`50/50`)** / télémétrie `confl_*` |

---

## 2. Architecture et flux de données

```mermaid
flowchart LR
    C["Clients Applicatifs"] -->|"SQL RW / RO"| P19["Primaire PostgreSQL 19.0<br/>wal_level dynamique | REPACK<br/>io_min=2 io_max=4 | checksums=on"]
    P19 -->|"WAL 8 Kio (Async / Sync RPO=0)<br/>Slot Physique + WAIT FOR LSN"| STB["Standby Chaud PG 19.0 (RO)<br/>Rejet écritures : SQLSTATE 25006<br/>Seq synchronisées : 66|true"]
    P19 -->|"pgoutput + FOR ALL SEQUENCES<br/>REFRESH SEQUENCES (75|true)"| SUB["Abonné Logique PG 19.0<br/>Tables locales inscriptibles<br/>Statistiques confl_*"]
    P19 <-->|"Maillage Bidirectionnel (origin=none)<br/>uuidv7() + HAProxy RR"| PEER["Pair Actif-Actif PG 19.0<br/>50/50 uuidv7() (ok=True)<br/>Dérive clés partagées (B2/D)"]
```

---

## 3. Modes d'implémentation et topologies

| Mode | CAP / PACELC | Commit / RPO / Conflits | Stack Docker PG 19.0 |
| :--- | :--- | :--- | :--- |
| **`pg19-standalone`** | `Single-Node (CA)` | `fsync` WAL local, `RPO = 0` (`T16` `20/20`) ; `REPACK (CONCURRENTLY)` + `wal_level` dynamique | `docker-compose-pg19-streaming.yml` |
| **`pg19-async-streaming`** | `AP / PA-EL` | Standby physique async, `WAIT FOR LSN` OK, risque `RPO > 0` ; standby RO (`25006`) | `docker-compose-pg19-streaming.yml` |
| **`pg19-sync-streaming`** | `CP / PC-EC` | WAL synchrone (`RPO = 0`), `WAIT FOR LSN` OK ; perte standby bloque `SyncRep` | `docker-compose-pg19-streaming.yml` |
| **`pg19-logical`** | `AP / PA-EL` | `pgoutput` + `FOR ALL SEQUENCES` / `REFRESH SEQUENCES` ; `T12` diverge (`upd_n1`/`DELETED`) | `docker-compose-pg19-logical.yml` |
| **`pg19-birep`** | `AP / PA-EL` | Actif-actif `origin=none` + `uuidv7()` (`0` clash PK) ; `SERIAL` lève `23505`, clés partagées dérivent | `docker-compose-pg19-birep.yml` |

---

## 4. Résultats empiriques et limites vérifiées (`results/benchmark_pg19.csv` & `results/functional_limits_pg19.csv`)

Les 87 lignes `PG_SCALE=2` (`results/benchmark_pg19.csv`) et 87 lignes `PG_SCALE=20` (`results/benchmark_optimized.csv`) ont tourné séquentiellement sous TLS.
Seules `Avg`, `Stddev` (`0` pour `sysbench`) et `p95` sont enregistrées (la latence `p99` n'est pas mesurée).
Voir [`chart_14`](../../../assets/charts/chart_14_pg19_vs_pg18_vs_pg17_log.png) et [Ch. 15](../15_clustering_postgresql_19_et_benchmarks.md).

| Topologie | `A_single_rw` TPS (`Scale=20`) | `C_multinode_ro` TPS | `E_sysbench_oltp_rw` TPS (`Scale=20`) | `E3_wo` TPS | `H_append_only_insert` TPS (`Scale=20`) | `F_wan_netem_25ms` TPS (`Scale=20`) | `T11` Bulk (`rows/s`) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`pg19-standalone`** | 807.12 (`1,797.43`) | 49,675.45 | 1,029.77 (`997.93`) | 2,064.72 | 3,143.38 (`3,741.93`) | N/A | 83,008 (`120ms`) |
| **`pg19-async-streaming`** | 654.64 (`1,471.32`) | 46,363.25 | 975.45 (`854.21`) | 1,489.11 | 2,223.59 (`2,648.89`) | 581.27 (`1,423.95`) | 66,982 (`149ms`) |
| **`pg19-sync-streaming`** | 522.88 (`905.56`) | 35,460.86 | 677.83 (`679.20`) | 1,133.04 | 1,695.89 (`1,575.84`) | 37.12 (`199.90`) | 64,184 (`156ms`) |
| **`pg19-logical`** | 776.64 (`1,607.88`) | 38,221.03 | 936.42 (`953.10`) | 1,940.99 | 2,774.20 (`3,412.19`) | 713.81 (`1,646.73`) | 75,100 (`133ms`) |
| **`pg19-birep`** | 752.48 (`1,699.28`) | 40,140.76 | 899.40 (`917.60`) | 1,716.48 | 2,335.14 (`1,945.96`) | 783.78 (`1,907.18`) | 70,158 (`143ms`) |

| Sonde / Limite vérifiée | Résultat empirique PG 19.0 (`results/functional_limits_pg19.csv`) |
| :--- | :--- |
| **`wal_level` dynamique, `REPACK` & `WAIT`** | `effective_wal_level=replica->logical`, `REPACK (CONCURRENTLY)=PASS`, `WAIT_FOR_LSN=PASS`, `io_min_workers=2`, `io_max_workers=4` |
| **Séquences & `uuidv7()` (`L1` / `T18`)** | `FOR ALL SEQUENCES` + `REFRESH SEQUENCES` manuel synchronise `75|true` (`next_id=76`) ; `SERIAL` (`L1`) lève `23505` ; `uuidv7()` `50/50` OK |
| **Dérive & `confl_*` (`B2`/`D`/`L3`)** | `pg19-birep` dérive `27,870` (`B2`), `-95,197` (`D` `PG_SCALE=2`), `-103,725` (`D` `PG_SCALE=20`) ; `confl_update_origin_differs=1`, `update_missing=1`, `delete_missing=1` |
| **Sans PK (`L2`), DDL (`L5`) & Lag (`T15`)** | DML logique sans PK lève `55000` ; zéro `ALTER TABLE` (`TRUNCATE` OK) ; `T15` `p50/p95` : `0.82/1.44 ms` (`logical`), `0.85/1.40 ms` (`birep`) ; `5/5` `RPO=0` (`T16`) |
| **SQLSTATEs vérifiés** | `23505` (PK/`UNIQUE`/`SERIAL` concurrent), `25006` (standby RO), `55000` (DML logique sans PK) |

---

## 5. Forces et faiblesses

| Forces | Faiblesses et pièges opérationnels |
| :--- | :--- |
| **`wal_level` en ligne, `REPACK` & `WAIT FOR LSN` :** Supprime le redémarrage pour slots logiques, remplace `pg_repack` et synchronise les lectures standby. | **`REFRESH SEQUENCES` par instantané :** `ALTER SUBSCRIPTION ... REFRESH SEQUENCES` résout `T18` au basculement, mais `SERIAL` concurrent lève encore `23505`. |
| **`FOR ALL SEQUENCES` natif & lag sous-ms (`T15`) :** Synchronise les séquences (`75|true`) et maintient le lag `p50` logique à `0,82–0,85 ms` (`T15`). | **Zéro résolution automatique ni DDL :** `pg19-birep` dérive encore sur clés partagées (`27,870` `B2`, `-95,197` `D`) sans Spock/PGD/CRDT. |
| **AIO adaptative & gains `PG_SCALE=20` :** `io_min=2`/`io_max=4` et `max_locks=128` accélèrent `sysbench` (`+2,0 %` à `+12,2 %` vs PG 18) et `pg19-standalone` `H` (`3,741.93 TPS`). | **Physique WAN synchrone inchangée :** `pg19-sync-streaming` chute à `37.12 TPS` sous `25 ms` WAN et gèle les écritures si son standby unique tombe. |

---

## 6. Popularité GitHub, présence Git et vitalité de maintenance (`results/project_popularity.csv`)

Télémétrie GitHub en direct (`2026-12-24T19:44:06Z`, `archived = false` sauf `N/A`) :

| Projet | Présence / Rôle Git | Dépôt (`Compte / Dépôts`) | Stars / Forks / Watch | Commits (`Tot / 12m`) | Contrib / Issues | Lang / SPDX | Tag / Dernier Push |
| :--- | :--- | :--- | :---: | :---: | :---: | :--- | :--- |
| **PostgreSQL Core (`#1/#15/#16/#19`)** | `Yes (Mirror)` -- `Mirror (canonical: git.postgresql.org)` | [`postgres/postgres`](https://github.com/postgres/postgres) (`Org / 6`) | 23329 / 6121 / 635 | 66389 / 3442 | 58* / 0 | C / `NOASSERTION` | `REL_19_0` / `2026-12-24T16:16:28Z` |
| **Patroni HA (`#15b` compagnon)** | `Yes` -- `Primary` | [`patroni/patroni`](https://github.com/patroni/patroni) (`Org / 2`) | 8910 / 1063 / 121 | 2751 / 173 | 250 / 60 | Python / `MIT` | `v5.0.0` / `2026-12-24T19:32:20Z` |

- **Niveau de maintenance :** **Niveau S (Cœur)** + **Niveau A (OSS Actif)** -- `postgres/postgres` (`3442`/12m, `58*` committeurs miroir selon `APP-007`) et `patroni/patroni` (`173`/12m, `250` contributeurs, `60` issues).
- **Fraîcheur / Actualité :** **À jour -- Actif au quotidien** -- Dernier push `2026-12-24T16:16:28Z` / `2026-12-24T19:32:20Z`, `3442` / `173` commits/12m, dernières versions `REL_19_0` / `v5.0.0`.
- **Maintenabilité opérationnelle :** **Risque faible** -- Cœur multi-éditeurs et HA MIT (`v5.0.0` compatible PG 19).
  Conserver `uuidv7()` et les runbooks `REFRESH SEQUENCES`.

---

**Navigation :** [Index](../../../README.fr.md) · [Ch. 03a — Catalogue natif et extensions](../03a_catalogue_natif_et_extensions.md) · [Ch. 11 — Popularité et vitalité](../11_popularite_et_vitalite_ecosysteme.md) · [Ch. 15 — Clustering PG 19 et benchmarks](../15_clustering_postgresql_19_et_benchmarks.md) | [PG 18.6 Natif](pg18_native_clustering.md) | [English version](../../en/solutions/pg19_native_clustering.md)
