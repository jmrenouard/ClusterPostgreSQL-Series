# 2 — Plateforme pgEdge & Spock v5 (Logique Multi-Maîtres + CRDT Delta-Apply)

**Série :** Architectures PostgreSQL Multi-Maîtres & Active-Active  
**Auteur :** Jean-Marie Renouard (`jmrenouard`) — [LightPath](https://www.lightpath.fr)  
**Licence :** MIT License

---

| Attribut | Valeur |
| :--- | :--- |
| **ID Catalogue** | `#2` (`pgEdge / Spock (#2)` dans `results/functional_limits_matrix.csv`) |
| **Topologies Benchmark** | `pgedge` (LWW défaut), `pgedge-delta-apply` (CRDT sur `D_hot_conflict`) |
| **Famille / Niveau** | `T4` / `Niveau 4` — Multi-maîtres par extension logique |
| **Versions** | `PostgreSQL 19.0` (`pgedge-postgres:19-spock5-minimal`), `Spock 5.0.15`, `Snowflake 2.6.1`, `HAProxy` (`haproxy:lts-alpine`) |
| **Profil CAP / PACELC** | `AP / PA-EL` — maillage actif-actif asynchrone à 3 nœuds (LWW ou CRDT) |
| **Licence / Stack** | PostgreSQL License / GPL-2.0 (HAProxy) / 4 conteneurs (`docker-compose-pgedge.yml`) |
| **TDE / Chiffrement au repos** | Absent de `spock` ; LUKS OS + `verify-full` + dépôt AES ([Ch. 14](../14_chiffrement_transparent_tde.md)) |

---

## 1. Description de la technologie et rôle

**pgEdge / Spock** (fork `pglogical`, PG 15–19) exécute `spock` (`5.0.15`) et `snowflake` (`2.6.1`) pour PK 64 bits (`v2.8.0`, baselines V1/V2 avant PG 19).

Contrairement à `#1 pg-birep` (gèle `23505`), Spock utilise `last_update_wins` (`transdiscard`) ou `spock.delta_apply` (`lolor` `Ch. 03a` absent).

---

## 2. Architecture et flux de données

HAProxy répartit le TCP en round-robin sur `pgedge_node1..3` en maillage à 6 liens sur `pgedge_net` :

```mermaid
flowchart TB
    C["Clients Actif-Actif"] -->|"TCP 127.0.0.1:15450->5432"| HAP["haproxy_pgedge (lts-alpine)<br/>roundrobin | Stats :8404 interne"]
    HAP -->|"RW/RO"| N1["pgedge_node1 (PG 19.0 + Spock 5.0.15)<br/>127.0.0.1:15451->5432 | snowflake.node=1"]
    HAP -->|"RW/RO"| N2["pgedge_node2 (PG 19.0 + Spock 5.0.15)<br/>127.0.0.1:15452->5432 | snowflake.node=2"]
    HAP -->|"RW/RO"| N3["pgedge_node3 (PG 19.0 + Spock 5.0.15)<br/>127.0.0.1:15453->5432 | snowflake.node=3"]
    N1 <-->|"maillage spock_output"| N2
    N2 <-->|"maillage spock_output"| N3
    N1 <-->|"maillage spock_output"| N3
```

Les tirs (`B1`–`D`, `H`) ciblent `node1` et `node2` pendant que `node3` réplique en passif. En parallèle, `tc netem` retarde `node2` et `node3`.

---

## 3. Principes de fonctionnement et modes d'implémentation

1. **`spock_output` :** Six liens `spock.sub_create` (`2/2`) décodent le WAL. UBI impose `output_plugin_libraries=pgoutput,spock_output` et `scram-sha-256` (`42501`).
2. **Modèle de latence de commit :**

$$
L_{\text{N4-pgedge}} \approx L_{\text{disque}} \quad (\text{fsync WAL local ; apply et fusion } \Delta \text{ asynchrones})
$$

3. **LWW, CRDT & DDL :** Avec `track_commit_timestamp=on`, `last_update_wins` arbitre (`spock.resolutions`), `transdiscard` logue `23505` (`spock.exception_log`), et `delta_apply` fusionne $\Delta = v_{\text{new}} - v_{\text{old}}$.

| Mode / Option | Portée | Mécanique et stratégie de clés | Impact conflit / bascule | Compromis |
| :--- | :--- | :--- | :--- | :--- |
| **`last_update_wins` + `transdiscard`** *(Défaut)* | `conflict_resolution` / `exception_behaviour` | LWW par timestamp ; tx en échec dans `exception_log` | Pairs inscriptibles ; pertes (`B2`/`D`/`L3`), dérive `23505` (`L4`) | AP vs cohérence |
| **`spock.delta_apply` CRDT** *(`pgedge-delta-apply` PoC)* | Colonne (`log_old_value=true`) | Envoie $\Delta = v_{\text{new}} - v_{\text{old}}$ sur `accounts.balance` / `abalance` | **Dérive nulle (`0`)** (`D` : `1557577` exact ; `L3` : `1070.00` x3) | `+3,1 %` TPS (`1989.65 -> 2050.63`) ; numérique seul |
| **Auto-DDL** *(PoC)* | `enable_ddl_replication=on`, `include_ddl_repset=on` | Event triggers sur `ALTER TABLE` ; `TRUNCATE` transmis nativement dans le WAL (`L5`) | Réplique le DDL sans wrapper manuel | Pas de verrou Raft global si DDL simultané |
| **`snowflake.nextval`** *(PoC)* | Extension `snowflake` (`2.6.1`, `node=1..3`) | ID K-triable 64 bits (`ts + node + compteur`) | Évite les collisions PK `23505` (piège `T18`) | `snowflake.node` unique par serveur |
| **`default_insert_only`** *(Sans PK)* | `spock.tables` | Tables sans PK (`L2`) | `INSERT` répliqué ; `UPDATE`/`DELETE` **ignorés** | Ajouter une PK pour DML |
| **`lolor`** *(Hors PoC)* | `pg_largeobject` | Réplique les LOB (`Ch. 03a`) | **Non chargé** (`spock,snowflake`) | Setup requis |
| **`discard` / `sub_disable`** *(Arch.)* | `spock.exception_behaviour` | Ignore la requête ou coupe la souscription | `sub_disable` gèle l'apply (`23505`) comme `pg-birep` | Plus sûr sur contrainte `UNIQUE` |

---

## 4. Forces et faiblesses

| Forces | Faiblesses et pièges opérationnels |
| :--- | :--- |
| **CRDT à dérive nulle (`pgedge-delta-apply`) :** Supprime `-247809` (`16,4 %`) de perte sur `D_hot_conflict` (`2050.63 TPS`, dérive `0` x3) et converge `L3` (`1070.00` x3). | **Pertes LWW & `transdiscard` (`B2`/`D`/`L4`) :** LWW perd `-41154` (`B2`) et `-247809` (`D`) ; `L4` écrit `23505` dans `spock.exception_log=1` et diverge (`n1=u1` vs `n2=u2`). |
| **Maillage résilient WAN & Auto-DDL :** Stable à `10/25/50 ms` WAN (`765.71`/`713.82`/`641.94 TPS`), `T15` `p50=0.85 ms`, `T13` FK `10/10`, `L5` auto-DDL + `TRUNCATE`. | **DML sans PK (`L2`) & `SQL_ASCII` (`T14`) :** Tables sans PK en `default_insert_only` (`UPDATE`/`DELETE` non répliqués) ; `SQL_ASCII` UBI lève `54000` sur `chr(20013)`. |
| **IDs globaux & reprise panne :** `snowflake.nextval` évite `T18` `23505` ; `L7` retient `309560 B` WAL (`5/5`) ; `T16` SIGKILL garde `20/20` RPO=0 (`21/21` post-redémarrage). | **`output_plugin_libraries` & `lolor` absent :** UBI omet `spock_output` (`42501`) ; `lolor` absent du PoC ; `ignored errors` `sysbench` (`81` `E`/`217` `E3`) = bruit Lua standalone (`103` `E`/`267` `E3`). |
| **Débit lecture/insertion :** `40672.59 TPS` (`C`), `120460.48 TPS` (`E4`), `2084.29 TPS` (`H` x3) et `81118 rows/s` (`T11`, `519.3 ms` rattrapage). | **Verrous locaux & zéro quorum (`L6`/`L8`) :** `advisory_lock`/`LISTEN` locaux, `TEMP` local ; `transdiscard` masque la divergence sans suivi de `spock.exception_log`. |

---

## 5. Résultats empiriques, limites fonctionnelles et spec PoC

Tests à `pg_scale = 2` (`retries_40001 = 0`). Seules `Avg`, `Stddev` (`0` pour `sysbench`) et `p95` sont mesurées (la latence p99 n'est pas mesurée).

### Tableau A — Charges principales et étendues (`benchmark_summary.csv`, `benchmark_extended_workloads.csv`)

| Suite | Cl / Dur | TPS | QPS | Avg / Stddev / p95 (ms) | Validées (Échecs) | Dérive | Statut |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `A_single_rw` | 8 / 20s | 665.73 | N/A | 12.0 / 13.348 / 29.101 | 13310 (0) | 0 | `PASS_CONVERGED` |
| `B1_disjoint_rw` | 8 / 20s | 907.42 | N/A | 8.8 / 6.821 / 16.469 | 18131 (0) | 0 | `PASS_CONVERGED` |
| `B2_overlap_rw` | 8 / 20s | 1017.54 | N/A | 7.847 / 7.115 / 14.608 | 20332 (0) | -41154 | `EXPECTED_LIMITATION_LOST_UPDATE` |
| `C_multinode_ro` | 16 / 20s | 40672.59 | N/A | 0.372 / 0.119 / 0.585 | 812471 (0) | 0 | `PASS` |
| `D_hot_conflict` *(LWW)* | 8 / 15s | 1989.65 | N/A | 4.001 / 4.295 / 6.045 | 29808 (0) | -247809 | `EXPECTED_LIMITATION_LOST_UPDATE` |
| `D_hot_conflict` *(`pgedge-delta-apply`)* | 8 / 15s | 2050.63 | N/A | 3.882 / 3.33 / 5.711 | 30728 (0) | 0 | `PASS_CONVERGED` |
| `E_sysbench_oltp_rw` | 8 / 20s | 961.57 | 19304.29 | 8.31 / 0 / 10.09 | 19240 (81) | 0 | `PASS` |
| `E2_sysbench_oltp_ro` | 8 / 12s | 1473.77 | 23580.34 | 5.42 / 0 / 6.43 | 17697 (0) | 0 | `PASS` |
| `E3_sysbench_oltp_wo` | 8 / 12s | 1626.68 | 9832.29 | 4.91 / 0 / 6.55 | 19528 (217) | 0 | `PASS` |
| `E4_sysbench_point_select` | 16 / 12s | 120460.48 | 120460.48 | 0.13 / 0 / 0.3 | 1446677 (0) | 0 | `PASS` |
| `H_append_only_insert` | 8 / 12s | 2084.29 | N/A | 3.828 / 5.254 / 4.752 | 24980 (0) | 0 | `PASS_CONVERGED` |
| `F_wan_netem_25ms` | 8 / 15s | 713.82 | N/A | 11.191 / 10.416 / 26.803 | 10694 (0) | 0 | `PASS_NETEM_25MS` |

*(Détails dérive : `B2` `exp=1102657`, `n1/n2/n3=1061503`. `D` LWW `exp=1507909`, `n1/n2/n3=1260100`. `D` CRDT `exp=1557577`, `n1/n2/n3=1557577`.)*

### Tableau B — Balayages concurrence & WAN (`benchmark_concurrency_sweep.csv`, `benchmark_wan_sweep.csv`)

| Suite | Param | TPS | Avg / Stddev / p95 (ms) | Validées | Statut |
| :--- | :---: | :---: | :---: | :---: | :--- |
| `G_conc_c1` (8s) | 1 cl | 368.05 | 2.709 / 1.53 / 3.781 | 2942 | `PASS` |
| `G_conc_c4` (8s) | 4 cl | 762.83 | 5.227 / 2.013 / 8.874 | 6093 | `PASS` |
| `G_conc_c8` (8s) | 8 cl | 684.78 | 11.659 / 13.45 / 26.176 | 5474 | `PASS` |
| `G_conc_c16` (8s) | 16 cl | 616.44 | 25.824 / 31.314 / 80.574 | 4939 | `PASS` |
| `G_conc_c32` (8s) | 32 cl | 827.24 | 38.543 / 40.186 / 117.735 | 6585 | `PASS` |
| `F_wan_netem_10ms` (12s) | 10 ms | 765.71 | 10.432 / 9.552 / 24.917 | 9181 | `PASS_NETEM_10MS` |
| `F_wan_netem_25ms` (15s) | 25 ms | 713.82 | 11.191 / 10.416 / 26.803 | 10694 | `PASS_NETEM_25MS` |
| `F_wan_netem_50ms` (12s) | 50 ms | 641.94 | 12.444 / 15.02 / 31.453 | 7696 | `PASS_NETEM_50MS` |

### Tableau C — Limites fonctionnelles (`F1`, `L1–L8`) et sondes étendues (`T11–T18`)

| Sonde | Résultat empirique observé |
| :--- | :--- |
| `F1` Santé | `PASS: 3 nodes 2/2 replicating (PG 19.0, Spock 5.0.15), snowflake.node=1/2/3, LWW+DDL=on` |
| `L1` PK `SERIAL` | `EXPECTED_LIMITATION: LWW silent overwrite (spock.resolutions=1 winner=from_n2)` |
| `L2` Sans PK | `EXPECTED_LIMITATION: default_insert_only skips UPDATE/DELETE silently; PK fixed` |
| `L3` *Lost Update* | `EXPECTED_LIMITATION (LWW=970.00)` \| `PASS (spock.delta_apply=1070.00 on all 3 nodes)` |
| `L4` Conflit `UNIQUE` | `EXPECTED_LIMITATION: transdiscard SQLSTATE 23505 (exception_log=1) diverged n1=u1 n2=u2` |
| `L5` DDL & `SAVEPOINT` | `PASS: ALTER TABLE ADD COLUMN & TRUNCATE auto-replicated to n2/n3` |
| `L6` Fonctions PG | `EXPECTED_LIMITATION: advisory_lock & LISTEN/NOTIFY node-local; TEMP session-local` |
| `L7` Panne nœud | `PASS: slot active=false WAL retained=309560B; caught up 5/5` |
| `L8` Quorum | `N/A: AP async continues without quorum` |
| `T11` Bulk 10k | `PASS: 81118 rows/s (123ms); peer_catchup=519.3ms` |
| `T12` Upd vs Del | `EXPECTED_LIMITATION: n1/n2/n3=DELETED/DELETED/DELETED (spock.resolutions=0)` |
| `T13` Course FK | `PASS: 10/10 immediate cross-node child inserts consistent (0 FK errors)` |
| `T14` MD5 riche | `PASS: 3/3 identical md5=f798eb5a (BYTEA=65536B; SQL_ASCII chr()=54000; UTF-8 escaped)` |
| `T15` Lag visibilité | `p50=0.85ms p95=1.06ms max=2.23ms (n=30)` |
| `T16` SIGKILL RPO | `PASS: peer_surv=20/20 RPO=0 peer_write_OK; post_restart=21/21` |
| `T17` Tx longue | `PASS: NO_DIRTY_READ; side_tx_unblocked(96ms); post_commit_vis=99ms` |
| `T18` Seq (50) | `EXPECTED_LIMITATION: std seq 1\|false -> SQLSTATE 23505 (use snowflake.nextval)` |
| **SQLSTATEs** | `L1–L8: 23505` \| `T11–T18: 23505;54000` |

### Tableau D — Spécification Docker & HAProxy PoC (`env/multi-db-docker-env/`)

| Paramètre | Configuration / Observation PoC |
| :--- | :--- |
| **Compose & Scripts** | `docker-compose-pgedge.yml` + `scripts/pgedge/setup_pgedge.sh` + `scripts/pgedge/haproxy.cfg` + `tests/test_pgedge.sh` |
| **Nœuds & Image** | `pgedge_node1..3` (`127.0.0.1:15451..15453:5432`), `ghcr.io/pgedge/pgedge-postgres:19-spock5-minimal` (`PG 19.0`, Rocky UBI) |
| **HAProxy LB** | `haproxy_pgedge` (`haproxy:lts-alpine`), `127.0.0.1:15450:5432` (TCP RR `inter 2s fall 2 rise 2`), `:8404/stats` interne seul |
| **GUCs & Maillage** | `shared_preload_libraries=spock,snowflake`, `output_plugin_libraries=pgoutput,spock_output`, `track_commit_timestamp=on`, `spock.conflict_resolution=last_update_wins`, `spock.exception_behaviour=transdiscard` (défaut), `spock.enable_ddl_replication=on`, `spock.include_ddl_repset=on`, `spock.save_resolutions=on`, `snowflake.node=1..3`. |

## 6. Popularité GitHub, présence Git et vitalité de maintenance (`results/project_popularity.csv`)

Télémétrie GitHub en direct (`2026-12-24T19:44:06Z`, `archived = false` sauf `N/A`) :

| Projet | Présence / Rôle Git | Dépôt (`Compte / Dépôts`) | Stars / Forks / Watch | Commits (`Tot / 12m`) | Contrib / Issues | Lang / SPDX | Tag / Dernier Push |
| :--- | :--- | :--- | :---: | :---: | :---: | :--- | :--- |
| **pgEdge Spock (#2)** | `Yes` -- `Primary` | [`pgEdge/spock`](https://github.com/pgEdge/spock) (`Org / 52`) | 777 / 62 / 15 | 1722 / 699 | 32 / 109 | C / `NOASSERTION` | `v5.0.15` / `2026-12-24T19:43:33Z` |
| **pgEdge Snowflake (#2b)** | `Yes` -- `Primary (Companion)` | [`pgEdge/snowflake`](https://github.com/pgEdge/snowflake) (`Org / 52`) | 102 / 14 / 17 | 239 / 45 | 20 / 25 | PLpgSQL / `PostgreSQL` | `v2.6.1` / `2026-12-24T15:21:34Z` |
| **pgEdge LOLOR (#2c)** | `Yes` -- `Primary (Companion)` | [`pgEdge/lolor`](https://github.com/pgEdge/lolor) (`Org / 52`) | 52 / 8 / 7 | 202 / 115 | 16 / 10 | C / `PostgreSQL` | `v2.0.0-rc.2` / `2026-12-24T10:10:14Z` |

- **Niveau de maintenance :** **Niveau A (OSS Actif)** -- `pgEdge/spock` (`699`/12m, `32` contributeurs, `777` stars) avec `snowflake` (`45`/12m) et `lolor` (`115`/12m) actifs.
- **Fraîcheur / Actualité :** **À jour -- Vélocité élevée** -- Dernier push `2026-12-24T19:43:33Z`, `699` commits/12m, dernière version `v5.0.15`.
- **Maintenabilité opérationnelle :** **Modéré** -- Extensions C actives (`spock` + `snowflake`). Surveiller SPDX `NOASSERTION`, le tag `v5.0.15` et `exception_log`.

---

**Navigation :** [Index](../../../README.fr.md) · [Ch. 03a — Solutions natives et extensions](../03a_catalogue_natif_et_extensions.md) · [Ch. 10 — Streaming vs Logique vs Multi-Maîtres](../10_comparatif_streaming_logique_multimaster.md) · [English version](../../en/solutions/pgedge_spock.md)
