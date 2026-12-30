# 6 — CockroachDB (SQL distribué : PG-Wire Go + Pebble Multi-Raft Serializable)

**Série :** Architectures PostgreSQL Multi-Maîtres & Active-Active  
**Auteur :** Jean-Marie Renouard (`jmrenouard`) — [LightPath](https://www.lightpath.fr)  
**Licence :** MIT License

---

| Attribut | Valeur |
| :--- | :--- |
| **ID Catalogue** | `#6` (`CockroachDB v26.4 Pebble Raft (RF=3)` / `V1` : `v24.3.0`) |
| **Topologie Benchmark** | `cockroach` (`cockroach-rc` en V5 `READ COMMITTED`) |
| **Famille / Niveau** | `T5` / `Niveau 5` — SQL distribué à consensus |
| **Versions** | `CockroachDB v26.4.3` (`latest-v26.4`, PG-wire `18.0.0` / `V1` : `v24.3.0`), `HAProxy` (`lts-alpine`) |
| **Profil CAP / PACELC** | `CP / PC-EC` (`3 (RF=3 SQL)` — Multi-Raft par *range* de `64 MiB` `RF=3`, HLC bornée) |
| **Licence / Déploiement** | BSL 1.1 / Enterprise / 4 conteneurs (`docker-compose-cockroach.yml`) |
| **TDE / Chiffrement au repos** | **Enterprise / Cloud seul** : Store Keys + KMS (`KMIP`/cloud) ([Ch. 14](../14_chiffrement_transparent_tde.md)) |

---

## 1. Description de la technologie et rôle

**CockroachDB** couche SQL Go (`pgwire` `18.0.0`) sur **Pebble** LSM et **Multi-Raft** `64 MiB` (`RF = 3`).
`V2`/`T11–T18`/`V5` tournent sur `v26.4.3` (`V1 L1–L8` sur `v24.3.0`), avec `_sql_seed` (`generate_series` + `ANALYZE`) car `v26.4.3` rejette `COPY FREEZE`.

Hors fork PG (`#5`), il impose **`SERIALIZABLE`** optimiste, zéro extension C et des reprises `40001`.

---

## 2. Architecture et flux de données

Dans `docker-compose-cockroach.yml`, `haproxy_cockroach` (`:15480:26257`, `httpchk :8080/health?ready=1`, stats `:15489:8404`) répartit sur 3 nœuds TLS `RF=3` (`crdb_node1..3`, `--cache=1GiB`, `--max-sql-memory=1GiB`, `3072m`) :

```mermaid
flowchart TB
    C["Clients Actif-Actif"] -->|"pgwire 127.0.0.1:15480->26257"| HAP["haproxy_cockroach (lts-alpine)<br/>httpchk :8080/health | Stats :15489->8404"]
    HAP -->|"TLS :15481->26257 | UI :18081"| N1["crdb_node1 (v26.4.3 | Pebble)<br/>SQL Go + Leaseholder | RF=3"]
    HAP -->|"TLS :15482->26257"| N2["crdb_node2 (v26.4.3 | Pebble)<br/>SQL Go + Leaseholder | RF=3"]
    HAP -->|"TLS :15483->26257"| N3["crdb_node3 (v26.4.3 | Pebble)<br/>SQL Go + Leaseholder | RF=3"]
    N1 <-->|"Multi-Raft 64 MiB + HLC + 2PC"| N2
    N2 <-->|"Multi-Raft 64 MiB + HLC + 2PC"| N3
    N1 <-->|"Multi-Raft 64 MiB + HLC + 2PC"| N3
```

En `V5`, `:15480` (`haproxy_cockroach`) sert `A`/`E*`/`G*`, `F*` cible `crdb_node1`, et `B1`–`D`/`H` ciblent `crdb_node1`/`node2` (`V2` sans HAProxy, `node3` en quorum, `conv_chk` vérifie les 3).

---

## 3. Principes de fonctionnement et modes d'implémentation

1. **Ranges Multi-Raft & commits parallèles :** Les ranges (`64 MiB`) répliquent par Raft (`RF = 3`) avec HLC.
  Les intentions MVCC sont posées en parallèle du quorum pour économiser un RTT.
2. **Modèle de latence de commit :**

$$
L_{\text{N5-crdb-1range}} \approx L_{\text{disque-leaseholder}} + \text{RTT}_{\text{quorum-Raft}}, \qquad L_{\text{N5-crdb-2PC}} \approx L_{\text{disque}} + 2 \cdot \text{RTT}_{\text{quorum-Raft}} + T_{\text{attente-intent}}
$$

3. **Reprises `SERIALIZABLE` vs `READ COMMITTED` & `unique_rowid()` :** Le mode `SERIALIZABLE` lève `40001` (`WriteTooOldError`) sous contention (`167`/`240`/`148` reprises en `A`/`B1`/`B2`. `1715` échecs dans `E_sysbench_oltp_rw` sans reprise).
  `SERIAL` génère par défaut `unique_rowid()` non ordonné (`17.72 ms` `L1`, `rowid` masqué `L2`).

| Mode / Fonction | Portée | Mécanique et stratégie de clés | Impact conflit / bascule | Compromis |
| :--- | :--- | :--- | :--- | :--- |
| **`SERIALIZABLE` + reprise `40001`** *(Défaut PoC)* | MVCC global + intentions | Contrôle optimiste (`T17` `2.3 s` attente) ; client réessaie `40001` | `167`/`240`/`148` reprises (`A`/`B1`/`B2`) ; `1715` échecs en `E` sans reprise | Zéro anomalie ; chute si client sans reprise |
| **`READ COMMITTED` (`cockroach-rc` V5)** | `sql.txn.read_committed_isolation.enabled` + `root` | `PGOPTIONS=-c default_transaction_isolation=read\ committed` (V5) | Zéro reprise `40001` (`834->0` en `E`, `153.76 TPS`) | Relâche la sérialisabilité vers *read committed* |
| **Follower Reads** *(Arch. — Hors PoC)* | `AS OF SYSTEM TIME follower_read_timestamp()` | Sert des lectures datées depuis le réplica Raft le plus proche | Élimine le RTT WAN vers le leaseholder | Fraîcheur bornée (~`4.8 s` derrière HLC) |
| **Survie & localités multi-régions** *(Arch.)* | `SURVIVE ZONE \| REGION`, `REGIONAL BY ROW`, `GLOBAL` | Épingle leaseholders/votants ou réplique les tables `GLOBAL` | Automatise placement géo et bascule régionale | Surcoût RTT écriture pour `SURVIVE REGION` |
| **`unique_rowid()` vs `SEQUENCE CACHE 1`** *(PoC `L1`/`T18`)* | `INT8 DEFAULT unique_rowid()` (`17.72 ms`) | ID 64 bits (timestamp+nœud) évitant la queue d'index (`L2` `rowid`) | Zéro `23505` ; `SEQUENCE CACHE 1` prend `46.07 ms` (`T18` `next=51`) | `unique_rowid()` non monotone ; `CACHE 1` lent |

---

## 4. Forces et faiblesses

| Forces | Faiblesses et pièges opérationnels |
| :--- | :--- |
| **`SERIALIZABLE` strict & dérive `0` :** Garantit l'absence d'anomalies (`0` dérive en `A`/`B1`/`B2`/`D`/`H`) et `371.27 TPS` sur `D_hot_conflict` (`0` reprise). | **Reprises `40001` & échecs `E` :** `pgbench` a subi `167`/`240`/`148` reprises (`A`/`B1`/`B2`) et `0..300` (`G`, pic `c=16` `165.03` -> `127.66 TPS` `c=32`) ; `E` échoue `1715` fois (`2067` validées / `3 782` tentées). |
| **Multi-Raft `RPO = 0` & lectures rapides :** Survit à l'arrêt `1/3` (`L7` `bal=500`) et `SIGKILL` (`T16` `20/20` RPO=0, `21/21` au redémarrage), `9187.31 TPS` (`C`), `9731.32 TPS` (`E4`), `30511 rows/s` (`T11`). | **Zéro extension C PG & `XCEXF`/`42601` (`L6`) :** Pas de `pgBackRest` ni d'extensions C (`pg_trgm`/`uuid-ossp`/`vector` émulés en Go) ; `TEMP TABLE` lève `XCEXF` sans flag ; `LISTEN` échoue `42601`. |
| **Courbe WAN plus douce que YugabyteDB :** Les commits parallèles gardent `21.24 TPS` (`25 ms`) et `7.36 TPS` (`50 ms`), devançant YugabyteDB (`6.85` / `3.36 TPS`) sur WAN. | **Latence unitaire élevée & coût `CACHE 1` :** En LAN, `A` atteint `145.25 TPS` (`54.91 ms` moy.) ; `SEQUENCE CACHE 1` coûte `46.07 ms` (`L1`) et `unique_rowid()` reste désordonné. |
| **`rowid` auto & sûreté `T18` :** `L2` injecte un `rowid` caché ; `L4` applique `23505` global ; `L5` DDL + `SAVEPOINT` et `T13` FK `10/10` passent ; `T18` donne `next_id=51`. | **Arrêt sur perte de quorum (`L8`) & BSL :** Perdre `2/3` nœuds bloque le SQL (`57014` timeout) ; `cockroach.log` journalise un `NOTICE` de bridage licence BSL après grâce. |

---

## 5. Résultats empiriques, limites fonctionnelles et spec PoC

Tests `V1/V2` à `pg_scale = 2` (`V5` `v26.4.3` `PG_SCALE=20` : `352.47` `A`, `104.67` `F_25ms`, `459.2` `G_c32`, `1 407.46` `H`, `cockroach-rc` `153.76` `E` `rt=0`).
Seules `Avg`, `Stddev` (`0` `sysbench`) et `p95` sont mesurées (`p99` non mesuré).

### Tableau A — Charges principales et étendues (`benchmark_summary.csv`, `benchmark_extended_workloads.csv`)

| Suite | Cl / Dur | TPS | QPS | Avg / Stddev / p95 (ms) | Validées (Échecs) | Dérive | Statut |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `A_single_rw` | 8 / 20s | 145.25 | N/A | 54.91 / 93.997 / 203.447 | 2908 (0) | 0 | `PASS_CONVERGED` |
| `B1_disjoint_rw` | 8 / 20s | 143.35 | N/A | 55.724 / 109.833 / 186.446 | 2869 (0) | 0 | `PASS_CONVERGED` |
| `B2_overlap_rw` | 8 / 20s | 139.5 | N/A | 56.814 / 98.625 / 206.04 | 2807 (0) | 0 | `PASS_CONVERGED` |
| `C_multinode_ro` | 16 / 20s | 9187.31 | N/A | 1.715 / 1.138 / 3.557 | 183571 (0) | 0 | `PASS` |
| `D_hot_conflict` | 8 / 15s | 371.27 | N/A | 21.499 / 11.499 / 44.712 | 5574 (0) | 0 | `PASS_CONVERGED` |
| `E_sysbench_oltp_rw` | 8 / 20s | 102.99 | 3677.03 | 77.53 / 0 / 204.11 | 2067 (1715) | 0 | `PASS` |
| `E2_sysbench_oltp_ro` | 8 / 12s | 649.56 | 10393.01 | 12.3 / 0 / 21.11 | 7808 (0) | 0 | `PASS` |
| `E3_sysbench_oltp_wo` | 8 / 12s | 343.83 | 2063.66 | 23.19 / 0 / 48.34 | 4144 (2) | 0 | `PASS` |
| `E4_sysbench_point_select` | 16 / 12s | 9731.32 | 9731.32 | 1.64 / 0 / 2.35 | 116829 (0) | 0 | `PASS` |
| `H_append_only_insert` | 8 / 12s | 654.63 | N/A | 12.197 / 14.186 / 17.079 | 7855 (0) | 0 | `PASS_CONVERGED` |
| `F_wan_netem_25ms` | 8 / 15s | 21.24 | N/A | 372.832 / 731.929 / 2078.042 | 325 (0) | 0 | `PASS_NETEM_25MS` |

*(Reprises `retries_40001` mesurées : `A=167`, `B1=240`, `B2=148`, `F_wan_netem_25ms=25`, `0` ailleurs.
`E` note `1715` échecs sans reprise client.)*

### Tableau B — Balayages concurrence & WAN (`benchmark_concurrency_sweep.csv`, `benchmark_wan_sweep.csv`)

| Suite | Param | TPS | Avg / Stddev / p95 (ms) | Validées | Statut |
| :--- | :---: | :---: | :---: | :---: | :--- |
| `G_conc_c1` (8s) | 1 cl | 75.12 | 13.297 / 8.437 / 20.368 | 601 | `PASS` |
| `G_conc_c4` (8s) | 4 cl | 150.01 | 26.629 / 13.708 / 47.54 | 1201 | `PASS` |
| `G_conc_c8` (8s) | 8 cl | 129.76 | 61.375 / 97.039 / 228.718 | 1045 | `PASS` |
| `G_conc_c16` (8s) | 16 cl | 165.03 | 92.384 / 243.493 / 420.608 | 1330 | `PASS` |
| `G_conc_c32` (8s) | 32 cl | 127.66 | 227.592 / 518.237 / 1202.582 | 1043 | `PASS` |
| `F_wan_netem_10ms` (12s) | 10 ms | 40.76 | 192.537 / 360.817 / 570.44 | 507 | `PASS_NETEM_10MS` |
| `F_wan_netem_25ms` (15s) | 25 ms | 21.24 | 372.832 / 731.929 / 2078.042 | 325 | `PASS_NETEM_25MS` |
| `F_wan_netem_50ms` (12s) | 50 ms | 7.36 | 1021.872 / 1873.0 / 4647.314 | 98 | `PASS_NETEM_50MS` |

*(Reprises `retries_40001` mesurées : `G_conc_c1..c32 = 0/5/65/163/300` et `F_wan_netem_10ms/25ms/50ms = 28/25/11`.)*

### Tableau C — Limites fonctionnelles (`F1`, `L1–L8`) et sondes étendues (`T11–T18`)

| Sonde | Résultat empirique observé |
| :--- | :--- |
| `F1` Santé | `PASS: CockroachDB v26.4.3 live=3 rf3=True ui=200` *(V1 `L1–L8` sous `v24.3.0`)* |
| `L1` PK `SERIAL` | `PASS: unique_rowid 17.72ms; seq cache=1 46.07ms` |
| `L2` Sans PK | `PASS: auto-injected hidden rowid PK; upfront unique_rowid() PK works` |
| `L3` *Lost Update* | `PASS with retry: Serializable raw hit 9x 40001 (WriteTooOldError); retry bal=1100 (27 retries)` |
| `L4` Conflit `UNIQUE` | `PASS: global SQLSTATE 23505 enforced across nodes` |
| `L5` DDL & `SAVEPOINT` | `PASS: ALTER TABLE ADD COLUMN visible on node3; tx DDL and SAVEPOINT OK` |
| `L6` Fonctions PG | `PARTIAL: temp_default=ERR(XCEXF); temp_exp_on adv_lock pg_trgm uuid-ossp vector=OK; LISTEN=ERR(42601)` *(verrou consultatif testé sur node1 seul)* |
| `L7` Panne nœud | `PASS: 1/3 node down survives (RPO=0 bal=500)` |
| `L8` Quorum | `EXPECTED_LIMITATION: 2/3 down lost Raft quorum -> HALTED (57014 timeout); recovers` |
| `T11` Bulk 10k | `PASS: 30511 rows/s (328ms); peer_catchup=536.1ms` |
| `T12` Upd vs Del | `PASS: consensus (upd=OK del=OK) nodes=DELETED/DELETED/DELETED` |
| `T13` Course FK | `PASS: 10/10 immediate cross-node child inserts consistent (0 FK errors)` |
| `T14` MD5 riche | `PASS: 3/3 identical md5=00493e3a (BYTEA=65536B JSONB/NULL/TS/UTF8)` |
| `T15` Lag visibilité | `p50=2.38ms p95=7.30ms max=18.77ms (n=30)` |
| `T16` SIGKILL RPO | `PASS: peer_surv=20/20 RPO=0 peer_write_OK; post_restart=21/21` |
| `T17` Tx longue | `PASS: NO_DIRTY_READ(serializable_intent_wait=2.3s); side_tx_unblocked(107ms); post_commit_vis=88ms (ok=True)` |
| `T18` Seq (50) | `PASS: global sequence safe on node2 (next_id=51; zero 23505)` |
| **SQLSTATEs** | `L1–L8: 40001;23505;XCEXF;42601;57014` \| `T11–T18: NONE` |

### Tableau D — Spec Docker & HAProxy (`env/multi-db-docker-env/`)

| Paramètre | Configuration / Observation PoC |
| :--- | :--- |
| **Compose & Scripts** | `docker-compose-cockroach.yml` + `scripts/cockroach/setup_cockroach.sh` + `conf/haproxy/cockroach.cfg` + `tests/test_cockroach.sh` |
| **Nœuds & HAProxy** | `crdb_node1..3` (`:15481..15483:26257`, UI `18081:8080`), `haproxy_cockroach` (`:15480:26257` `httpchk :8080`, stats `:15489:8404`) |
| **Image & Ressources** | `cockroachdb/cockroach:latest-v26.4` (`v26.4.3`, `3072m`), `--cache=1GiB --max-sql-memory=1GiB`, `haproxy:lts-alpine`, `crdb_net` |
| **Options & Setup** | `--certs-dir=/cockroach/certs --join=crdb_node1..3:26257`, `cockroach init`, `_sql_seed` (`COPY FREEZE`), `root` + `PGOPTIONS` RC (`V5`). |

> **V5 (`v26.4.3` / `cockroach-rc`) :** `v26.4.3` + HAProxy `:15480` + `root` `PGOPTIONS` (`read committed`, [Ch. 13](../13_optimisation_production_et_benchmarks_realistes.md), `RCA-036`).

## 6. Popularité GitHub, présence Git et vitalité de maintenance (`results/project_popularity.csv`)

Télémétrie GitHub en direct (`2026-12-24T19:44:06Z`, `archived = false` sauf `N/A`) :

| Projet | Présence / Rôle Git | Dépôt (`Compte / Dépôts`) | Stars / Forks / Watch | Commits (`Tot / 12m`) | Contrib / Issues | Lang / SPDX | Tag / Dernier Push |
| :--- | :--- | :--- | :---: | :---: | :---: | :--- | :--- |
| **CockroachDB (#6)** | `Yes` -- `Primary` | [`cockroachdb/cockroach`](https://github.com/cockroachdb/cockroach) (`Org / 229`) | 32747 / 4204 / 712 | 119001 / 6437 | 1124 / 7697 | Go / `NOASSERTION` | `v25.4.24` / `2026-12-17T19:10:53Z` |

- **Niveau de maintenance :** **Niveau A (OSS Actif)** -- `cockroachdb/cockroach` totalise `6 437` commits/12m (`119 001` total, `1 124` contributeurs, `32 747` stars, `7 697` issues).
- **Fraîcheur / Actualité :** **À jour -- Vélocité élevée** -- Dernier push `2026-12-17T19:10:53Z`, `6 437` commits/12m, dernière version `v25.4.24`.
- **Maintenabilité opérationnelle :** **Modéré** -- Vélocité Go (`BSL 1.1`, `NOASSERTION`), impose reprises `40001` et exclut extensions C PG.

---

**Navigation :** [Index](../../../README.fr.md) · [Ch. 03b — Distribué, triggers et cloud](../03b_catalogue_distribue_triggers_cloud.md) · [Ch. 10 — Streaming vs Logique vs Multi-Maîtres](../10_comparatif_streaming_logique_multimaster.md) · [English version](../../en/solutions/cockroachdb.md)
