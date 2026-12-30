# 9 — Bucardo 5 (Multi-Maîtres Asynchrone par Triggers)

**Série :** Architectures PostgreSQL Multi-Maîtres & Active-Active  
**Auteur :** Jean-Marie Renouard (`jmrenouard`) — [LightPath](https://www.lightpath.fr)  
**Licence :** MIT License

---

| Attribut | Valeur |
| :--- | :--- |
| **ID Catalogue** | `#9` (`Bucardo 5 (#9)` dans `results/functional_limits_matrix.csv`) |
| **ID Topologie Benchmark** | `bucardo` (`results/*.csv`) |
| **Famille / Niveau** | `T4` / `Niveau 4` — Multi-maîtres asynchrone par triggers |
| **Versions** | `PostgreSQL 18.7` (`multi-db-bucardo-pg18:latest`, `postgres:18` + `postgresql-plperl-18`), `Bucardo 5.6.0` (**incompatible PG 19**) |
| **Profil CAP / PACELC** | `AP / PA-EL` — réplication multi-maîtres asynchrone par triggers |
| **Licence / Déploiement** | BSD / PG License / 4 conteneurs (`3` + `haproxy_bucardo`, `docker-compose-bucardo.yml`) |
| **TDE / Chiffrement au repos** | Absent cœur PG ; `bucardo.delta_*` en clair sans LUKS OS sur données/contrôle + TLS ([Ch. 14](../14_chiffrement_transparent_tde.md)) |

---

## 1. Description de la technologie et rôle

**Bucardo 5** est un démon Perl asynchrone externe (`Bucardo 5.6.0`) qui orchestre la réplication multi-maîtres sous PostgreSQL sans plugin C WAL.
Bucardo installe des triggers `PL/pgSQL` `bucardo_delta*` qui consignent les clés primaires modifiées dans `bucardo.delta_*`.

Sur signal `LISTEN/NOTIFY` ou timer, `bucardo_daemon` (MCP/CTL/KID) extrait les deltas depuis un `dbgroup` (`db1:source db2:source`).
Il arbitre les conflits avec `bucardo_latest` et fusionne les lignes.
Dans le PoC, `bucardo_node1` héberge à la fois les données et la base de métadonnées `bucardo` (`plperlu`), créant un couplage structurel sur le nœud 1.

---

## 2. Architecture et flux de données

Dans `env/multi-db-docker-env/docker-compose-bucardo.yml`, `bucardo_daemon` se connecte sur `bucardo_net` à `bucardo_node1` (`15461`) et `bucardo_node2` (`15462`), configurés avec des séquences à pas `INCREMENT BY 2` :

```mermaid
flowchart TB
    C["Clients Actif-Actif"] -->|"TCP 127.0.0.1:15461->5432"| N1["bucardo_node1 (PG 18.7 + plperlu)<br/>Base données + base métadonnées bucardo<br/>bucardo.delta_* | Seq +2 START 1"]
    C -->|"TCP 127.0.0.1:15462->5432"| N2["bucardo_node2 (PG 18.7)<br/>Base données seule<br/>bucardo.delta_* | Seq +2 START 2"]
    N1 <-->|"LISTEN/NOTIFY + polling<br/>Extraction et fusion des deltas PK (bucardo_latest)"| D["bucardo_daemon (Bucardo 5.6.0)<br/>Perl MCP / CTL / KID | grp_mm / sync_mm"]
    N2 <-->|"LISTEN/NOTIFY + polling<br/>Extraction et fusion des deltas PK (bucardo_latest)"| D
```

Les tables sans clé primaire sont refusées d'emblée par `bucardo add sync` (`validate_sync`), imposant une PK sur chaque table répliquée.

---

## 3. Principes de fonctionnement et modes d'implémentation

1. **Capture par trigger et boucle démon :** Les écritures locales déclenchent `bucardo_delta*` (`5/5` en `F1`), insérant les PK modifiées dans `bucardo.delta_public_*`.
  `bucardo_daemon` réagit à `NOTIFY` (`Autokick = Yes`) ou au polling (`T15` `p50=544.63 ms`, `p95=1267.87 ms`, max `1286.92 ms`).
2. **Modèle de latence de commit :**

$$
L_{\text{N4-bucardo}} \approx L_{\text{disque}} + L_{\text{trigger}} \quad (\text{écriture trigger locale ; polling et fusion asynchrones})
$$

3. **`dbgroup` multi-sources, `plperlu` & blocage PG 19 :** Bucardo 5 unifie les rôles `dbgroup` (`source:source` vs `source:target`) avec `postgresql-plperl-18` (`plperlu`).
  Il reste **bloqué sur `postgres:18`** (`18.7`) car `bucardo install` échoue sur `postgres:19` à `bucardo.schema:41` (`unrecognized configuration parameter "escape_string_warning"`).

| Mode / Gestionnaire | Portée | Mécanique et stratégie de clés | Impact conflit / bascule | Compromis |
| :--- | :--- | :--- | :--- | :--- |
| **`source:source` (`grp_mm`, `bucardo_latest`)** *(PoC)* | `db1:source db2:source` | `sync_mm` compare horodatages/lignes ; séquences `+2` | Pairs inscriptibles (`L1`) ; pertes (`B2`, `D`, `L3`) | Bon débit local ; forte dérive à chaud |
| **`source:target` (`pushdelta`)** *(Arch. — Hors PoC)* | `db1:source db2:target` | Poussée asynchrone unidirectionnelle par triggers | Zéro conflit multi-écrivain | Pas d'écriture active sur la cible |
| **`bucardo_source` / `bucardo_target`** *(Arch. — Hors PoC)* | `conflict_strategy` | Vainqueur déterministe par priorité fixe de nœud | Écrasement prévisible sans dérive d'horloge | Perd les écritures concurrentes du pair |
| **`bucardo_abort` / `skip` / `random` / Perl** *(Arch.)* | `conflict_strategy` | Stoppe le sync, ignore la ligne, tire au sort ou exécute un hook Perl | `abort` protège l'intégrité ; Perl permet fusion métier | Latence et code Perl additionnels |
| **Séquences à pas (`+2`)** *(PoC)* vs **Sans PK** *(Rejeté)* | DDL (`START 1` / `2`) | PK paires/impaires (`setup_bucardo.sh`) ; `validate_sync` bloque sans PK (`L2`) | Évite `23505` sur inserts ; rejet immédiat sans PK | Pas fixe ; PK obligatoire |

---

## 4. Forces et faiblesses

| Forces | Faiblesses et pièges opérationnels |
| :--- | :--- |
| **Écritures locales rapides (disjoint & `sysbench`) :** `816.62 TPS` (`B1`), `874.65 TPS` (`E`), `1993.18 TPS` (`E3`), `39647.01 TPS` (`C`) et `0` dérive sur `B1`/`E`/`H`. | **Dérive massive à chaud (`D`/`B2`/`L3`) :** `D_hot_conflict` perd `-366798` (`49,0 %` de `747939`) ; `B2` dérive `-308387` ; `L3` perd `+100` (`970.00`). |
| **Portabilité triggers (jusqu'à PG 18) :** Opère en `PL/pgSQL` + `plperlu` sans slots WAL (`wal_level` indifférent), bloqué sur `postgres:19` (`bucardo.schema:41` `escape_string_warning`). | **Lag de polling (`T15`) & échec course FK (`T13`) :** `p50=544.63 ms` / `p95=1267.87 ms` (300x–500x plus lent que WAL) cause `0/10` (`23503x10`) en `T13`. |
| **Résilience WAN et débit bulk :** `514.83 TPS` à `25 ms` WAN (`684.11` à `50 ms`), `50404 rows/s` (`T11`, `94.6 ms`) et rattrapage panne `5/5` (`L7`). | **SPOF métadonnées (`T16`) & arrêt sync (`L4`) :** Base `bucardo` sur `node1` (`SIGKILL` finit `20/21`) ; `L4` `23505` bloque `sync_mm` (`Bad`, `Error=7`). |
| **Garde-fou PK strict (`L2`) :** `validate_sync` refuse les tables sans PK au lieu d'ignorer silencieusement `UPDATE`/`DELETE` comme Spock. | **Zéro Auto-DDL (`L5`), amplification I/O & bruit `E` :** `ALTER TABLE` non propagé ; tables delta chargent `VACUUM` ; `62` (`E`)/`228` (`E3`) = bruit Lua. |

---

## 5. Résultats empiriques, limites fonctionnelles et spec PoC

Tests V1/V2 à `pg_scale = 2` (`retries_40001 = 0`).
En V5 (`PG_SCALE=20`, Ch. 13) : `623.82` (`A`), `1162.01` (`D`, dérive `-345485`), `926.32` (`E`), `764.29` (`F_25ms`), `692.37` (`G_c32`).
Seules `Avg`, `Stddev` (`0` pour `sysbench`) et `p95` sont mesurées (la latence `p99` n'est pas mesurée).

### Tableau A — Charges principales et étendues (`benchmark_summary.csv`, `benchmark_extended_workloads.csv`)

| Suite | Cl / Dur | TPS | QPS | Avg / Stddev / p95 (ms) | Validées (Échecs) | Dérive | Statut |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `A_single_rw` | 8 / 20s | 642.69 | N/A | 12.429 / 12.51 / 30.853 | 12850 (0) | 0 | `PASS_CONVERGED` |
| `B1_disjoint_rw` | 8 / 20s | 816.62 | N/A | 9.781 / 6.435 / 19.126 | 16325 (0) | 0 | `PASS_CONVERGED` |
| `B2_overlap_rw` | 8 / 20s | 991.07 | N/A | 8.057 / 7.286 / 14.943 | 19812 (0) | -308387 | `EXPECTED_LIMITATION_LOST_UPDATE` |
| `C_multinode_ro` | 16 / 20s | 39647.01 | N/A | 0.383 / 0.12 / 0.605 | 792122 (0) | 0 | `PASS` |
| `D_hot_conflict` | 8 / 15s | 982.18 | N/A | 8.135 / 8.113 / 17.521 | 14728 (0) | -366798 | `EXPECTED_LIMITATION_LOST_UPDATE` |
| `E_sysbench_oltp_rw` | 8 / 20s | 874.65 | 17548.76 | 9.14 / 0 / 11.45 | 17501 (62) | 0 | `PASS` |
| `E2_sysbench_oltp_ro` | 8 / 12s | 1442.37 | 23077.89 | 5.54 / 0 / 6.43 | 17324 (0) | 0 | `PASS` |
| `E3_sysbench_oltp_wo` | 8 / 12s | 1993.18 | 12034.87 | 4.01 / 0 / 5.28 | 23936 (228) | 0 | `PASS` |
| `E4_sysbench_point_select` | 16 / 12s | 104773.04 | 104773.04 | 0.15 / 0 / 0.36 | 1258459 (0) | 0 | `PASS` |
| `H_append_only_insert` | 8 / 12s | 1037.3 | N/A | 7.703 / 9.929 / 16.985 | 12434 (0) | 0 | `PASS_CONVERGED` |
| `F_wan_netem_25ms` | 8 / 15s | 514.83 | N/A | 15.522 / 20.87 / 43.33 | 7715 (0) | 0 | `PASS_NETEM_25MS` |

*(Détails dérive : `B2` `exp=565115`, `n1/n2=256728`. `D` `exp=747939`, `n1/n2=381141`.)*

### Tableau B — Balayages concurrence & WAN (`benchmark_concurrency_sweep.csv`, `benchmark_wan_sweep.csv`)

| Suite | Param | TPS | Avg / Stddev / p95 (ms) | Validées | Statut |
| :--- | :---: | :---: | :---: | :---: | :--- |
| `G_conc_c1` (8s) | 1 cl | 360.17 | 2.769 / 0.716 / 4.278 | 2879 | `PASS` |
| `G_conc_c4` (8s) | 4 cl | 642.9 | 6.202 / 5.156 / 11.057 | 5133 | `PASS` |
| `G_conc_c8` (8s) | 8 cl | 603.27 | 13.236 / 14.676 / 32.491 | 4824 | `PASS` |
| `G_conc_c16` (8s) | 16 cl | 496.24 | 32.158 / 45.557 / 94.988 | 3963 | `PASS` |
| `G_conc_c32` (8s) | 32 cl | 599.07 | 53.192 / 53.37 / 165.552 | 4758 | `PASS` |
| `F_wan_netem_10ms` (12s) | 10 ms | 656.63 | 12.165 / 10.747 / 29.34 | 7873 | `PASS_NETEM_10MS` |
| `F_wan_netem_25ms` (15s) | 25 ms | 514.83 | 15.522 / 20.87 / 43.33 | 7715 | `PASS_NETEM_25MS` |
| `F_wan_netem_50ms` (12s) | 50 ms | 684.11 | 11.675 / 10.706 / 27.719 | 8202 | `PASS_NETEM_50MS` |

### Tableau C — Limites fonctionnelles (`F1`, `L1–L8`) et sondes étendues (`T11–T18`)

| Sonde | Résultat empirique observé |
| :--- | :--- |
| `F1` Santé | `PASS: sync_mm Good/Active; plperlu=1; delta_triggers=5/5` |
| `L1` PK `SERIAL` | `EXPECTED_LIMITATION: bucardo_latest overwrite (Conflicts=1 winner=from_n2)` |
| `L2` Sans PK | `EXPECTED_LIMITATION: validate_sync rejected keyless table; PK unlocked sync` |
| `L3` *Lost Update* | `EXPECTED_LIMITATION: +100/-30 converged to 970.00 (lost +100)` |
| `L4` Conflit `UNIQUE` | `EXPECTED_LIMITATION: stalled sync_mm (Current state=Bad DB db2 state=23505 Error=7)` |
| `L5` DDL & `SAVEPOINT` | `EXPECTED_LIMITATION: ALTER TABLE ADD COLUMN not propagated; TRUNCATE propagated` |
| `L6` Fonctions PG | `EXPECTED_LIMITATION: advisory_lock & LISTEN/NOTIFY node-local; TEMP session-local` |
| `L7` Panne nœud | `PASS: 8 delta rows queued in bucardo.delta_public_accounts; caught up 5/5` |
| `L8` Quorum | `N/A: AP async continues without quorum` |
| `T11` Bulk 10k | `PASS: 50404 rows/s (198ms); peer_catchup=94.6ms` |
| `T12` Upd vs Del | `EXPECTED_LIMITATION: bucardo_latest race n1=DELETED n2=DELETED` |
| `T13` Course FK | `EXPECTED_LIMITATION: 0/10 ok; failures=23503x10 (polling lag outraces child insert)` |
| `T14` MD5 riche | `PASS: 2/2 identical md5=00493e3a (BYTEA=65536B JSONB/NULL/TS/UTF8)` |
| `T15` Lag visibilité | `p50=544.63ms p95=1267.87ms max=1286.92ms (n=30)` |
| `T16` SIGKILL RPO | `PASS: peer_surv=20/20 RPO=0 peer_write_OK; post_restart=20/21 (node1 metadata SPOF)` |
| `T17` Tx longue | `PASS: NO_DIRTY_READ; side_tx_unblocked(105ms); post_commit_vis=98ms (ok=True)` |
| `T18` Seq (50) | `EXPECTED_LIMITATION: std seq 1\|false -> SQLSTATE 23505 (use stepped +2)` |
| **SQLSTATEs** | `L1–L8: 23505` \| `T11–T18: 23503;23505` |

### Tableau D — Spécification Docker PoC (`env/multi-db-docker-env/`)

| Paramètre | Configuration / Observation PoC |
| :--- | :--- |
| **Compose & Scripts** | `docker-compose-bucardo.yml` + `scripts/bucardo/Dockerfile` + `scripts/bucardo/Dockerfile.pg` + `scripts/bucardo/setup_bucardo.sh` + `tests/test_bucardo.sh` |
| **Nœuds DB** | `bucardo_node1` (`127.0.0.1:15461:5432`, données + base `bucardo`), `bucardo_node2` (`15462:5432`), `multi-db-bucardo-pg18:latest` (`postgres:18` `18.7` + `postgresql-plperl-18`) |
| **Démon & HAProxy** | `multi-db-bucardo-daemon:latest` (`debian:trixie-slim`, `Bucardo 5.6.0`), `haproxy_bucardo` (`15460:5432`, `conf/haproxy/bucardo.cfg`, `:15469:8404`), `/var/run/bucardo/` |
| **Setup & Sync clés** | `dbgroup grp_mm db1:source db2:source`, `sync_mm` (`bucardo_latest`, `Autokick=Yes`), `INCREMENT BY 2`, bloqué hors `postgres:19` (`bucardo.schema:41` `escape_string_warning`). |

## 6. Popularité GitHub, présence Git et vitalité de maintenance (`results/project_popularity.csv`)

Télémétrie GitHub en direct (`2026-12-24T19:44:06Z`, `archived = false` sauf `N/A`) :

| Projet | Présence / Rôle Git | Dépôt (`Compte / Dépôts`) | Stars / Forks / Watch | Commits (`Tot / 12m`) | Contrib / Issues | Lang / SPDX | Tag / Dernier Push |
| :--- | :--- | :--- | :---: | :---: | :---: | :--- | :--- |
| **Bucardo 5 (#9)** | `Yes` -- `Primary` | [`bucardo/bucardo`](https://github.com/bucardo/bucardo) (`Org / 15`) | 807 / 110 / 33 | 2535 / 0 | 30 / 53 | Perl / `NOASSERTION` | `5.6.0` / `2025-05-31T18:51:42Z` |

- **Niveau de maintenance :** **Niveau D (EOL / Dormant)** -- `bucardo/bucardo` affiche `0` commit/12m (`2 535` total, `30` contributeurs, `807` stars, `53` issues).
- **Fraîcheur / Actualité :** **Obsolète / Dormant** -- Dernier push `2025-05-31T18:51:42Z`, `0` commits/12m, dernière version `5.6.0`.
- **Maintenabilité opérationnelle :** **Ne pas déployer** -- Démon Perl à triggers (`5.6.0`) dormant avec SPOF métadonnées sur `node1`, courses FK `T13` et forte latence.

---

**Navigation :** [Index](../../../README.fr.md) · [Ch. 03b — Distribué, triggers et cloud](../03b_catalogue_distribue_triggers_cloud.md) · [Ch. 10 — Streaming vs Logique vs Multi-Maîtres](../10_comparatif_streaming_logique_multimaster.md) · [English version](../../en/solutions/bucardo.md)
