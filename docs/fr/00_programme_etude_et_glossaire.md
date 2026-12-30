# 00 — Programme d'étude et glossaire technique

**Série :** Architectures PostgreSQL Multi-Maîtres et Actif-Actif  
**Auteur :** Jean-Marie Renouard (`jmrenouard`) — [LightPath](https://www.lightpath.fr)  
**Licence :** Licence MIT  
**Liens :** [English Version](../en/00_study_syllabus_and_glossary.md) | [Index](../../README.fr.md) | [Portail documentaire](../index.md) | [Ch. 01 — Synthèse](01_synthese_et_taxonomie.md)

---

## Partie 1 — Programme d'étude

### 1. Public cible et prérequis

Ce programme guide les architectes données, DBA PostgreSQL, SRE et ingénieurs plateforme évaluant les topologies actif-actif.
Il relie la mécanique interne mono-écrivain aux sondes Docker et au réglage de production.

Prérequis : maîtrise SQL/ACID/`pg_stat_*`, pratique Linux et Docker Compose, notions de latence `RTT` et hôte Docker `16 Go` RAM.

---

### 2. Parcours en quatre modules (`Ch. 01–16`, `Fiches #1–#19`)

| Module | Chapitres | Fiches techniques | Axe pédagogique |
| :--- | :--- | :--- | :--- |
| **M1. Fondements** | [Ch. 01](01_synthese_et_taxonomie.md), [Ch. 02](02_fondements_theoriques_cap_pacelc_conflits.md), [Ch. 10](10_comparatif_streaming_logique_multimaster.md) | [#15a](solutions/pg17_standalone.md), [#15b](solutions/pg17_physical_streaming_patroni.md), [#16](solutions/pg17_logical_unidirectional.md) | Invariants WAL/XID, CAP/PACELC, calcul des conflits, spectre 5 niveaux |
| **M2. Catalogue** | [Ch. 03a](03a_catalogue_natif_et_extensions.md), [Ch. 03b](03b_catalogue_distribue_triggers_cloud.md), [Ch. 04](04_etude_comparative_fonctionnalites.md), [Ch. 11](11_popularite_et_vitalite_ecosysteme.md), [Ch. 14](14_chiffrement_transparent_tde.md) | [#1](solutions/pg17_bidirectional_logical.md)–[#14](solutions/legacy_triggers.md), [#18](solutions/yt_cluster_lite.md) | 7 familles, 40 critères, vitalité GitHub, chiffrement `KEK`/`DEK` |
| **M3. Labos** | [Ch. 05](05_architectures_poc_et_protocole_de_test.md), [Ch. 06](06_resultats_tests_et_benchmarks.md), [Ch. 08](08_limites_et_modes_de_defaillance.md), [Ch. 09](09_methodologie_benchmarks_et_graphiques.md), [Ch. 13](13_optimisation_production_et_benchmarks_realistes.md) | PoCs directs (`#1`, `#2`, `#5`–`#7`, `#9`, `#11`, `#15`–`#19`) | `L1`–`L8`, `T11`–`T18`, Suites `A`–`H`, `tc netem`, réglage `PG_SCALE=20` |
| **M4. PG 18/19** | [Ch. 07](07_guide_de_choix_et_architecture_cible.md), [Ch. 12](12_clustering_postgresql_18_et_benchmarks.md), [Ch. 15](15_clustering_postgresql_19_et_benchmarks.md), [Ch. 16](16_replication_logique_bidirectionnelle_native.md) | [#17](solutions/pg18_native_clustering.md), [#19](solutions/pg19_native_clustering.md) | Décision, PG 18 AIO/`uuidv7()`, PG 19 séquences/`REPACK`/`WAIT`, PITR |

- **M1–M2** : WAL/XID, CAP/PACELC, extensions ([#2](solutions/pgedge_spock.md)–[#4](solutions/edb_pgd.md), [#7](solutions/citus.md), [#18](solutions/yt_cluster_lite.md)), Raft ([#5](solutions/yugabytedb.md), [#6](solutions/cockroachdb.md), [#8](solutions/opentenbase_pgxl.md)), triggers/proxys ([#9](solutions/bucardo.md)–[#11](solutions/pgpool_ii.md), [#14](solutions/legacy_triggers.md)), cloud ([#12](solutions/aws_aurora_limitless.md), [#13](solutions/gcp_spanner_alloydb.md)) et `TDE`.
- **M3–M4** : sondes Docker (`F1`–`F10`, `L1`–`L8`, `T11`–`T18`), [tableau de bord](../../dashboard/index.html) (`PG_SCALE=2` vs `20`), PG 18/19 et PITR.

---

### 3. Séquence de travaux pratiques Docker

Exécutez les topologies une par une pour éviter toute saturation mémoire.

```bash
make init-env && make stacks && cp .env.example .env && make build-bench-image
for s in pg17-baseline pg-birep pgedge citus yugabyte cockroach yt-cluster \
         pg18-streaming pg18-logical pg18-birep pg19-streaming pg19-logical pg19-birep; do
  make "up-$s" && make "setup-$s" && make "test-$s" && make "down-$s"
done
make test-pg-extended
make bench-all && make bench-pg18 && make bench-pg19 && make bench-yt-cluster && make bench-optimized
```

---

### 4. Objectifs mesurables d'apprentissage

Six compétences mesurables en fin de parcours :
1. **Classer** toute topologie sur `CAP`/`PACELC` et calculer `RPO`, `RTO` et plancher WAN.
2. **Reproduire** `23505`, `55000`, `40001`, `23503`, `25006` et `57014` via `L1`–`L8`.
3. **Supprimer la dérive** en comparant `LWW` à `spock.delta_apply` (`CRDT`) et ré-essais `40001`.
4. **Quantifier les gains** entre PG 17, PG 18 (`AIO`, `uuidv7()`) et PG 19 (`FOR ALL SEQUENCES`, `REPACK`, `WAIT`).
5. **Dimensionner** une cible de production (`PG_SCALE=20`, `TDE`, `PITR`) selon `results/*.csv`.
6. **Synchroniser les objets spéciaux** en réplication bidirectionnelle PG 17–19 avec [Ch. 16](16_replication_logique_bidirectionnelle_native.md), [Tut 03](01-tutoriels/03-replication-bidirectionnelle-native-pg17-19.md), [Guide 03](02-guides-pratiques/03-synchroniser-objets-speciaux-bidirectionnel.md) et [Réf 01](03-reference/01-catalogue-objets-speciaux-bidirectionnels.md).

---

## Partie 2 — Glossaire technique complet

### A. Théorie distribuée, consensus et cohérence

- **`CAP` :** Sous partition (`P`), le système choisit **Cohérence linéarisable (`C`)** ou **Disponibilité (`A`)**.
- **`CA` :** Référence mono-nœud (`pg17-standalone`) assurant l'ACID local sans partition réseau.
- **`AP` :** Mode multi-maîtres gardant les nœuds isolés accessibles en écriture contre une cohérence différée.
- **`CP` :** Mode rejetant les écritures minoritaires sous partition pour empêcher le split-brain (`RPO = 0`).
- **`PACELC` :** Extension ajoutant en régime normal (`E`) l'arbitrage entre **Latence (`L`)** et **Cohérence (`C`)**.
- **`PA/EL` :** Disponible en partition et faible latence normale (`#1`–`#3`, `#9`, `#10`).
- **`PC/EC` :** Cohérent en partition et régime normal (`#5`, `#6`, `#13`, `#15b`).
- **`Raft` / `Paxos` :** Consensus à quorum répliquant les journaux sur `RF=3` votants avant commit (`#4`–`#6`, `#13`).
- **`HLC` (Horloge Logique Hybride) :** Horloge mêlant temps `NTP` (`max_clock_skew`) et compteurs logiques (`#5`, `#6`).
- **`Vector Clock` :** Vecteur de compteurs par nœud traçant l'ordre causal sans horloges physiques synchronisées.
- **`Linearizability` :** Toute lecture observe la dernière écriture validée en temps réel.
- **`Serializability` (`SQLSTATE 40001`) :** Isolation équivalente à un ordre séquentiel (défaut CockroachDB).
- **`Snapshot Isolation` (`SI`) :** Isolation `MVCC` sur instantané figé.
  Bloque lectures sales/non répétables, pas *Write Skew*.
- **`Read Committed` (`RC`) :** Isolation par défaut lisant les données validées avant chaque instruction.
- **`Quorum` (`RF=3`) :** Majorité ($\lfloor N/2 \rfloor + 1$, `2` sur `3`) requise par Raft/Paxos avant commit.
- **`RPO` :** Fenêtre maximale de perte sur panne (`0` sous quorum synchrone, `> 0` en asynchrone).
- **`RTO` :** Temps total entre détection de panne, élection, reprise et routage rétabli.

$$
\text{RPO}_{\text{sync}} = 0, \qquad \text{RPO}_{\text{async}} \ge \Delta t_{\text{repl\_lag}} + \frac{Q_{\text{apply}}}{\mu_{\text{apply}}}, \qquad \text{RTO} = T_{\text{detect}} + T_{\text{election}} + T_{\text{recover}}
$$

- **`Split-Brain` :** Partition où deux groupes isolés acceptent tous deux des écritures comme primaires actifs.
- **`Fencing` :** Mécanisme révoquant l'accès écriture d'un primaire isolé (bail `etcd` ou `STONITH`) contre le split-brain.
- **`2PC` / `XA` :** Validation en deux phases (`PREPARE TRANSACTION` / `COMMIT PREPARED`, `max_prepared_transactions`) coordonnant les shards (`#7`, `#18`).

---

### B. Mécanique des conflits, extensions et convergence

- **`LWW` (Last-Write-Wins) :** Garde le `commit_timestamp` le plus récent.
  Sensible aux dérives NTP et pertes.
- **`CRDT` / `Delta-Apply` (`delta_apply`) :** Type sans conflit transmettant des deltas ($\Delta = v_{\text{new}} - v_{\text{old}}$) pour faire converger les compteurs (`spock.delta_apply`).
- **`Lost Update` :** Anomalie où deux écritures `balance = balance + delta` concurrentes s'écrasent sous `LWW`.
- **`Tombstone` :** Marqueur de suppression empêchant un `UPDATE` tardif de ressusciter une ligne effacée.
- **`Write Skew` :** Anomalie `SI` où deux transactions lisent des clés communes et modifient des lignes disjointes.
- **`Dérive de solde` (`balance_drift`, `Balance Drift`) :** Écart entre somme théorique ($\sum \text{balance}_0 + \sum \Delta$) et soldes stockés.
- **`pglogical` :** Extension (`#3`) offrant jeux sélectifs, politiques de conflits et `replicate_ddl_command`.
- **`Spock` (`pgEdge`) :** Extension multi-maîtres (`#2`) ajoutant `LWW`, `CRDT` `delta_apply`, IDs `snowflake` et auto-DDL.
- **`BDR` (`EDB PGD`) :** Bi-Directional Replication (`#4`), maillage commercial mêlant CRDTs asynchrones et Raft (`CAMO`/Eager).

---

### C. Noyau PostgreSQL, stockage et chiffrement

- **`WAL` (Write-Ahead Log) :** Journal séquentiel (`pg_wal`) persistant les changements avant écriture dans le tas.
- **`LSN` (Log Sequence Number) :** Décalage monotone 64 bits (`pg_lsn`) repérant une position dans le WAL.
- **`XID` (Transaction ID) :** Identifiant 32 bits (`XidGenLock`) contrôlant la visibilité `MVCC` (`xmin`/`xmax`).
- **`MVCC` (Contrôle multiversion) :** Modèle gardant plusieurs versions des tuples afin que les lecteurs ne bloquent pas les écrivains.
- **`AIO` (`io_method=worker` / `io_uring`) :** E/S asynchrones PG 18+ (`io_workers`) accélérant les scans froids (`io_uring` sous seccomp).
- **`data_checksums` :** Somme de contrôle 16 bits par page vérifiant l'intégrité à la lecture (`on` par défaut dès PG 18).
- **`TDE` (`KEK` / `DEK`, `pg_tde`) :** Chiffrement protégeant les clés de données (`DEK`) sous une clé maître `KMS` (`KEK`, `pg_tde` 2.1).

---

### D. Réplication, nouveautés PG 18/19 et métrologie

- **`Physical Streaming Replication` :** Envoi octet par octet des blocs WAL de 8 Kio (`walreceiver`) vers des secondaires en lecture seule (`25006`).
- **`SyncRep` :** Mode synchrone (`synchronous_standby_names`, `synchronous_commit`) attendant le WAL secondaire (`wait_event=SyncRep`).
- **`Replication Slot` :** Curseur persistant retenant le WAL sur le primaire (à borner par `max_slot_wal_keep_size`).
- **`Logical Replication` (`pgoutput`, `origin=none`, `substream=p`) :** Décodage logique par lignes.
  `origin=none` évite les boucles et `substream=p` parallélise l'application.
- **`uuidv7()` :** Générateur natif RFC 9562 (PG 18+) supprimant collisions `23505` et dispersion B-tree.
- **`FOR ALL SEQUENCES` / `REFRESH SEQUENCES` (PG 19) :** Syntaxe PG 19 synchronisant les séquences nativement (lève `42601` sous PG 18).
- **`REPACK (CONCURRENTLY)` (PG 19) :** Commande native PG 19 compactant tables et index en ligne sans `pg_repack`.
- **`WAIT` pour `LSN` (PG 19) :** Commande `WAIT FOR LSN` mettant en pause un secondaire jusqu'au `LSN` cible.
- **`PG_SCALE` :** Facteur d'échelle `pgbench` (`100 000` comptes/unité : `2` = `200k` lignes, `20` = `2M` lignes).
- **`tc netem` :** Règle Linux injectant une latence WAN (`10`/`25`/`50 ms`) lors des tests Suite `F`.
- **`TPS` / `QPS` / `p95` :** Transactions/s, requêtes/s et borne de latence au 95e centile.

---

### E. Référentiel des codes `SQLSTATE` de l'étude

| `SQLSTATE` | Signification | Déclencheur observé |
| :---: | :--- | :--- |
| **`08006`** | Échec de connexion | Arrêt brutal (`SIGKILL`) de `worker2` Citus (`T16`) |
| **`0A000`** | Fonctionnalité non supportée | Index `UNIQUE`/`vector` Citus, `LISTEN` Yugabyte, `SAVEPOINT` YT |
| **`23503`** | Violation de clé étrangère | Course asynchrone `T13` (`bucardo` `0/10`, `pg18-birep` réussit `10/10`) |
| **`23505`** | Violation d'unicité | `SERIAL` non coordonné, `UNIQUE(email)` ou piège séquence |
| **`25006`** | Transaction en lecture seule | Écriture, `DELETE` ou `TEMP TABLE` sur secondaire physique |
| **`40001`** | Échec de sérialisation | Conflit CockroachDB, YugabyteDB, Citus ou YT exigeant ré-essai |
| **`42501`** | Privilège insuffisant | Permission `spock_output` manquante ou `ALTER ROLE ALL` sur `root` |
| **`42601`** | Erreur de syntaxe | `LISTEN` CockroachDB, `FOR ALL SEQUENCES` / `REFRESH SEQUENCES` PG 18 |
| **`42P02`** | Paramètre inconnu | Paramètre invalide CockroachDB `sql.defaults.default_transaction_isolation` |
| **`54000`** | Limite d'encodage | Image `pgedge` en `SQL_ASCII` rejetant `chr(20013)` (`T14`) |
| **`55000`** | Prérequis d'objet manquant | `UPDATE`/`DELETE` logique sans clé primaire ni `RI FULL` |
| **`55409`** | Conflit d'écriture YT | Leader `ytserv` rejetant une écriture concurrente au `checkin` |
| **`57014`** | Requête annulée / délai | Expiration CockroachDB sous perte de quorum Raft `2/3` (`L8`) |
| **`57P03`** | Connexion impossible | Blocage `YT-E1852` sous perte de quorum `2/3` ou bascule |
| **`XCEXF`** | Table temporaire désactivée | `CREATE TEMP TABLE` CockroachDB avec option `off` |
| **`XX000`** | Erreur interne | Défaillance interne non gérée du moteur ou extension |
