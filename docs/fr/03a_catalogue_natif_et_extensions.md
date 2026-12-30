# Catalogue des solutions : natif PostgreSQL, extensions et baselines

> **Auteur** : Jean-Marie Renouard (`jmrenouard`) - [LightPath](https://www.lightpath.fr) | **Licence** : MIT | **Langue** : [English version](../en/03a_solutions_native_and_extensions.md)

Ce chapitre analyse les solutions directement ancrées dans le noyau ou l'API C d'extension PostgreSQL (`#1` à `#4`, `#16` logique unidirectionnelle) ainsi que les références de contrôle mono-primaire (`#15a` et `#15b`).

## Fiches d'architecture détaillées (périmètre `03a`)

| ID | Solution / Topologie | Fiche FR dédiée | Périmètre |
| :---: | :--- | :--- | :--- |
| **#1** | PG 17 Logique bidirectionnelle native (`pg-birep`) | [#1 — PG 17 Logique bidirectionnelle](solutions/pg17_bidirectional_logical.md) | Benchmarké (`N4`) |
| **#2** | pgEdge Platform / Spock v5 (`pgedge`, `pgedge-delta-apply`) | [#2 — pgEdge / Spock v5](solutions/pgedge_spock.md) | Benchmarké (`N4`, CRDT) |
| **#3** | pglogical 2 | [#3 — pglogical 2](solutions/pglogical2.md) | Référence architecturale |
| **#4** | EDB Postgres Distributed (PGD / BDR) | [#4 — EDB PGD](solutions/edb_pgd.md) | Référence architecturale |
| **#15a** | PG 17 Standalone (`pg17-standalone`) | [#15a — PG 17 Standalone](solutions/pg17_standalone.md) | Benchmarké (`N0` contrôle) |
| **#15b** | PG 17 Streaming physique & Patroni HA (`pg17-async/sync-streaming`) | [#15b — PG 17 Streaming & Patroni](solutions/pg17_physical_streaming_patroni.md) | Benchmarké (`N1`/`N2`) |
| **#16** | PG 17 Logique unidirectionnelle native (`pg17-logical`) | [#16 — PG 17 Logique unidirectionnelle](solutions/pg17_logical_unidirectional.md) | Benchmarké (`N3`) |
| **#17** | PG 18.6 Clustering Natif (`pg18-standalone/streaming/logical/birep`) | [#17 — Clustering Natif PG 18.6](solutions/pg18_native_clustering.md) | Benchmarké (5 niveaux, 87 lignes) |
| **#18** | YT Cluster & YT Cluster Lite (`yt-cluster`, `yt-cluster-async`) | [#18 — YT Cluster & YT Cluster Lite](solutions/yt_cluster_lite.md) | Benchmarké (3 nœuds 1.21.23, 36 lignes) |
| **#19** | PG 19.0 Clustering Natif (`pg19-standalone/streaming/logical/birep`) | [#19 — Clustering Natif PG 19.0](solutions/pg19_native_clustering.md) | Benchmarké (5 niveaux, 87 lignes) |

---

## #1 PostgreSQL 16/17/18 Réplication logique bidirectionnelle native

**Fiche dédiée :** [#1 — PG 17 Réplication logique bidirectionnelle native (`pg-birep`)](solutions/pg17_bidirectional_logical.md)
**Approfondissement :** [Ch. 16](16_replication_logique_bidirectionnelle_native.md) · [Tutoriel 03](01-tutoriels/03-replication-bidirectionnelle-native-pg17-19.md) · [Guide 03](02-guides-pratiques/03-synchroniser-objets-speciaux-bidirectionnel.md) · [Réf 01](03-reference/01-catalogue-objets-speciaux-bidirectionnels.md)

### Architecture et mécanismes internes
Depuis PostgreSQL 16, le cœur natif permet de créer une réplication logique bidirectionnelle sans boucle infinie grâce au paramètre de souscription `origin = none`.
Lorsqu'un éditeur décode son WAL (`wal_level = logical` avec `pgoutput`), chaque transaction reçue d'un pair porte un identifiant d'origine dans `pg_replication_origin`.
En configurant `CREATE SUBSCRIPTION ... WITH (origin = none)`, l'*apply worker* du destinataire n'émet vers ses propres abonnés que les transactions générées localement (`origin IS NULL`).
L'activation de `track_commit_timestamp = on` permet de tracer l'horodatage de validation des tuples.

### Conflits, DDL et séquences
- **Conflits** : PostgreSQL 17 ne propose pas de résolution automatique des conflits Write-Write ou Insert-Insert.
  Dès qu'une insertion distante viole une clé primaire ou un index `UNIQUE`, le worker lève `SQLSTATE 23505` (`duplicate key value`) et **interrompt la souscription** (`apply_error_count` incrémenté dans `pg_stat_subscription_stats`).
  L'administrateur doit supprimer la ligne conflictuelle ou sauter le LSN fautif avec `ALTER SUBSCRIPTION ... SKIP (lsn = '...')`.
- **Tables sans clé primaire** : Avec `REPLICA IDENTITY DEFAULT`, un `INSERT` est répliqué, mais tout `UPDATE` ou `DELETE` est bloqué côté éditeur avec `SQLSTATE 55000`.
  Une clé primaire (ou `REPLICA IDENTITY FULL`, très coûteux en WAL) est obligatoire.
- **DDL et séquences** : Aucun DDL (`CREATE TABLE`, `ALTER TABLE`) n'est propagé automatiquement, hormis `TRUNCATE` si inclus dans la publication.
  Les séquences `SERIAL`/`IDENTITY` ne se répliquent pas en multi-maîtres sous PG 17.
  Utilisez des séquences à pas décalés (`INCREMENT BY N START WITH k`) ou des UUID.

### Bilan (#1)
- **Avantages** : 100 % open-source, aucune extension tierce, compatibilité native complète avec PostgreSQL 17, surcharge nulle en écriture locale.
- **Limites** : Aucune tolérance automatique aux conflits (blocage complet du flux sur `23505`), aucune propagation DDL, zéro gestion native du *Lost Update* sur `balance = balance + delta`.

---

## #2 pgEdge Platform / Spock v5 (Open-Source)

**Fiche dédiée :** [#2 — pgEdge Platform / Spock v5 (`pgedge`, `pgedge-delta-apply`)](solutions/pgedge_spock.md)

### Architecture et mécanismes internes
**pgEdge** assemble un écosystème open-source (licence PostgreSQL) conçu pour le multi-maîtres géo-distribué sur PG 16/17 autour de trois extensions C :
1. **`spock`** : moteur de réplication logique multi-nœuds (successeur open-source de `pglogical`).
2. **`snowflake`** : générateur d'identifiants 64 bits sans coordination globale combinant horodatage, compteur séquentiel et `snowflake.node` (1 à 1023).
3. **`lolor`** : réplication des *Large Objects* (`pg_largeobject`) dans une table dédiée contournant l'absence de décodage logique natif des LOB.

### Conflits, DDL et Delta-Apply CRDT
- **Résolution LWW** : `spock.conflict_resolution = 'last_update_wins'` compare le `commit_timestamp` local et distant.
  Le perdant est consigné dans `spock.exception_log` (`transdiscard`, `discard`, `sub_disable`) sans figer le flux.
- **Delta-Apply CRDT** : Sur colonnes numériques delta, Spock capture les images *avant* et *après* dans le WAL.
  Il rejoue l'écart $\Delta = v_{\text{new}} - v_{\text{old}}$ sur le pair.
  Deux écritures concurrentes `+100` et `-30` sur un solde initial de `1000` convergent ainsi exactement vers `1070`, éliminant le *Lost Update* classique du LWW.
- **Auto-DDL** : Avec `spock.enable_ddl_replication = on`, les commandes DDL sont capturées par déclencheur d'événement et propagées automatiquement aux pairs du *repset*.

### Bilan (#2)
- **Avantages** : Pile purement open-source, Delta-Apply natif pour les compteurs, séquences Snowflake intégrées, Auto-DDL fonctionnel et gestion non bloquante des exceptions.
- **Limites** : Modèle **PA/EL** asynchrone : les écritures simultanées sur colonnes non-CRDT restent exposées à la dérive d'horloge NTP ($\Delta t_{\text{skew}}$) et aux inversions de FK sur maillage à $\ge 3$ nœuds.

---

## #3 pglogical 2 (Open-Source)

**Fiche dédiée :** [#3 — pglogical 2 (Référence architecturale)](solutions/pglogical2.md)

### Architecture et mécanismes internes
Développé historiquement par 2ndQuadrant, **pglogical 2** a préfiguré la réplication logique intégrée à PostgreSQL 10.
L'extension s'appuie sur des *replication sets* (`default`, `default_insert_only`, `ddl_sql`) et un protocole binaire personnalisé transitant par `wal_level = logical` et des *output plugins* C dédiés.

### Conflits, DDL et séquences
- **Conflits** : Le paramètre `pglogical.conflict_resolution` offre cinq modes (`error`, `apply_remote`, `keep_local`, `last_update_wins`, `first_update_wins`), s'appuyant sur `track_commit_timestamp = on`.
  Aucun mécanisme *Delta-Apply* CRDT n'existe nativement : les opérations `balance = balance + delta` concurrentes subissent le *Lost Update* en mode LWW.
- **DDL et séquences** : La propagation DDL n'est pas transparente.
  Elle exige d'encapsuler les ordres dans `pglogical.replicate_ddl_command('...')`.
  Les séquences peuvent être synchronisées périodiquement mais restent exposées aux collisions sans décalage par pas.

### Bilan (#3)
- **Avantages** : Historique éprouvé, filtrage fin par lignes/colonnes et compatibilité sur d'anciennes versions PostgreSQL (migrations majeures sans interruption).
- **Limites** : Maintien ralenti face aux versions PG 17+, absence de CRDT/Delta-Apply, propagation DDL manuelle.
  Pour de nouveaux déploiements, Spock (`#2`) ou PGD (`#4`) lui succèdent directement.

---

## #4 EDB Postgres Distributed / PGD v5-v6 (Commercial / Propriétaire)

**Fiche dédiée :** [#4 — EDB Postgres Distributed / BDR (Référence architecturale)](solutions/edb_pgd.md)

> [!NOTE]
> **Statut commercial** : EDB Postgres Distributed (PGD, anciennement **BDR** - *Bi-Directional Replication*) est une solution **propriétaire et commerciale** soumise à licence EnterpriseDB.

### Architecture et mécanismes internes
PGD étend le noyau PostgreSQL (ou *EDB Postgres Extended*) par une couche de consensus **Raft** embarquée entre nœuds, orchestrée par *PGD Proxy* (routage *Always-On* vers un *Write Leader* élu par région ou globalement).
L'architecture permet d'associer au sein d'une même grappe des liaisons asynchrones inter-régions et des sous-groupes synchrones intra-région.

### Conflits, modes de commit et DDL
- **Modèles configurables** :
  - *Asynchrone optimiste* avec types **CRDT** intégrés (`bdr.crdt_gcounter`, `bdr.crdt_pncounter`, `bdr.crdt_delta_counter`, `bdr.crdt_delta_sum`) et résolution LWW auditée dans `bdr.conflict_history`.
  - **Write-Lead** : toutes les écritures d'une table ou d'un groupe convergent vers un leader Raft élu, éliminant les conflits Write-Write tout en assurant une reprise automatisée.
  - **Eager All-Node** : validation synchrone globale garantissant l'absence totale de conflit au prix de la latence RTT multi-nœuds.
  - **CAMO (*Commit At Most Once*)** : protège les transactions contre le double envoi client lors d'une coupure en cours de commit.
- **DDL et séquences** : Propagation DDL automatique coordonnée par verrous distribués Raft (nécessitant l'atteinte du quorum pour valider un `ALTER TABLE`), et `bdr.global_sequences` (`snowflakeid` recommandé, `galloc` par lots alloués par Raft et `timeshard` hérité).

### Bilan (#4)
- **Avantages** : Plateforme multi-maîtres PostgreSQL la plus complète du marché sur le plan fonctionnel (Raft + CRDT + CAMO + Auto-DDL + proxy intégré).
- **Limites** : Coût de licence entreprise élevé par vCPU, verrouillage fournisseur sur l'outillage propriétaire et sensibilité du verrouillage DDL global si un nœud du quorum est déconnecté.

---

## #15 Baselines de contrôle : PG 17 Standalone & Patroni HA Mono-Primaire

**Fiches dédiées :** [#15a — PG 17 Standalone](solutions/pg17_standalone.md) · [#15b — PG 17 Streaming physique & Patroni HA](solutions/pg17_physical_streaming_patroni.md)

### Architecture de référence
Pour juger objectivement l'apport ou le coût d'une architecture multi-maîtres, deux références mono-écrivains servent d'étalon :
1. **PostgreSQL 17 Standalone** : nœud unique local, mesure le plafond brut matériel sans aucune latence réseau de réplication.
2. **Patroni + etcd + HAProxy (HA Mono-Primaire)** : grappe de 3 nœuds PostgreSQL en `streaming replication`, arbitrée par un quorum **etcd** à 3 nœuds.
  Un routeur **HAProxy** interroge les endpoints REST Patroni (`/primary`, `/replica`).

### Cohérence et limites du mono-primaire
Dans une grappe Patroni avec `synchronous_commit = on` (ou `remote_apply`), un seul nœud traite l'ensemble des écritures.
Les invariants PostgreSQL (`SERIAL`, index `UNIQUE`, clés étrangères, `pg_advisory_lock`, `LISTEN/NOTIFY`, triggers, tables sans PK, `SAVEPOINT`, extensions `PostGIS`/`pgvector`) fonctionnent **à 100 % sans aucune restriction ni conflit Write-Write**.
En revanche :
- La perte du primaire impose un temps de bascule ($\text{RTO} \approx 10\text{--}30\text{ s}$) le temps d'expirer le bail TTL `etcd`, promouvoir un standby et basculer les connexions HAProxy.
- Toutes les écritures géo-distribuées doivent traverser le WAN jusqu'à l'unique région primaire, pénalisant la latence des utilisateurs distants.

### Bilan (#15)
- **Avantages** : Simplicité opérationnelle, zéro anomalie de convergence, `RPO = 0` en mode synchrone intra-région, compatibilité totale avec l'écosystème PostgreSQL.
- **Limites** : Plafond de montée en charge vertical sur un unique écrivain et latence d'écriture intercontinentale incompressible vers le nœud primaire.

---

## #16 PostgreSQL 17 Réplication logique native unidirectionnelle (Pub/Sub)

**Fiche dédiée :** [#16 — PG 17 Réplication logique native unidirectionnelle (`pg17-logical`)](solutions/pg17_logical_unidirectional.md)

### Architecture et limites (`N3`)
Intégrée au noyau (`wal_level = logical`, `pgoutput`), la réplication `PUBLICATION` / `SUBSCRIPTION` diffuse les lignes (`INSERT`/`UPDATE`/`DELETE`).
Elle copie depuis un éditeur vers des abonnés ouverts en écriture (`PA/EL`, `N3`) :
- **Filtrage et montées de version sans coupure** : gère sous-ensembles, filtres `WHERE` et colonnes.
  Fonctionne aussi entre versions majeures (`PG 15 -> 17 -> 18`), à l'inverse du streaming par blocs.
- **Absence de DDL automatique et tables sans PK** : le DDL ne se propage pas automatiquement.
  Les `UPDATE` et `DELETE` sans PK échouent côté éditeur (`SQLSTATE 55000`) sans `REPLICA IDENTITY FULL`.
- **Piège des séquences (`SQLSTATE 23505`)** : l'état des séquences (`nextval()`) n'est pas répliqué nativement (`last_value` reste à `1|false` sur l'abonné en `T18`), provoquant une collision `23505` lors d'une bascule en écriture sans `setval()` ou clés UUID/Snowflake.

---

## #17 PostgreSQL 18.6 Clustering Natif (AIO, uuidv7, Streaming & Logique)

**Fiche dédiée :** [#17 — Clustering Natif PostgreSQL 18.6](solutions/pg18_native_clustering.md) · **Benchmarks empiriques :** [Ch. 12 — Clustering PG 18.6](12_clustering_postgresql_18_et_benchmarks.md)

### Évolution PG 16 -> PG 17 -> PG 18.6 et apports vérifiés
Évalué sur `PostgreSQL 18.6 (Debian 18.6-1.pgdg13+2)` sur cinq niveaux natifs (`pg18-standalone`, `pg18-async-streaming`, `pg18-sync-streaming`, `pg18-logical`, `pg18-birep`, `87` lignes dans `results/benchmark_pg18.csv`).
PG 18.6 améliore PG 16 (`origin=none`, I/O `sync`, `checksums=off`) et PG 17 (`pg_createsubscriber`, `sync_replication_slots`, 6 compteurs `confl_*`) :
- **AIO et intégrité par défaut :** Active `data_checksums=on` à `initdb` et `io_method=worker` (`io_workers=3`, `-18,5 %` sur scan froid `829,4 ms` vs `1 018,3 ms` `sync`).
  `io_uring` échoue en `EPERM` sous seccomp Docker, et `PGDATA` passe à `/var/lib/postgresql/18/docker` (`VOLUME /var/lib/postgresql`).
- **Clés actif-actif `uuidv7()` natives :** Les UUID RFC 9562 chronologiques convergent à `50/50` insertions concurrentes sur `pg18-birep` (`0` `23505`, `0` inversion B-tree) et portent `H_append_only_insert` à **`1 988,61 TPS`** (`pg18-logical` **`3 635,17 TPS`**).
- **7 compteurs `confl_*` et apply parallèle :** Étend `pg_stat_subscription_stats` à 7 compteurs (`+confl_multiple_unique_conflicts`), active `substream=p` par défaut et ajoute `publish_generated_columns=stored` (`s`).
  En benchmark, `pg18-logical` atteint `853,18 TPS` (`E_sysbench_oltp_rw`) et `3 635,17 TPS` (`H_append_only_insert`).

### Limites natives persistantes (PG 18.6)
- **Synchro séquences reportée (`SQLSTATE 42601`) :** `FOR ALL SEQUENCES` et `REFRESH SEQUENCES` échouent en `42601` sous PG 18.6 (résolu en PG 19).
  Les séquences abonnées restent à `1|false` en `T18` (`23505` sans `setval()` ou `uuidv7()`).
- **Sans Auto-DDL, LWW ni CRDT :** `ALTER TABLE` reste local (`TRUNCATE` seul) et `UPDATE`/`DELETE` sans PK lève `55000`.
  Sur `pg18-birep`, les écritures concurrentes divergent (`B2` `+25 929`, `D` `-94 889`), tandis que `pg18-birep` passe `T13` à `10/10` FK inter-nœuds.

---

## #18 YT Cluster & YT Cluster Lite (Cœur MIT + ytserv)

**Fiche dédiée :** [#18 — YT Cluster & YT Cluster Lite](solutions/yt_cluster_lite.md)

### Architecture, dualité de licence et nuance Jepsen auto-exécuté
- **Cœur MIT vs `ytserv` fermé :** `DBinvent/yt-cluster-lite` (MIT, `bus factor = 1`) publie `yt-core-proto`, `ytpgc` et le nœud feuille `yt-lite`.
  Le coordinateur **`ytserv`/`ytctl`** (`dbinvent/yt:1.21.23`, PG 18.7) est fermé sous double licence PolyForm Noncommercial / Commerciale.
- **Triggers + XA 2PC + checkin Leader :** Fonctionne sur PostgreSQL standard (`max_prepared_transactions >= 100`) avec les triggers de ligne `yt_synchronize()` et `XACT_EVENT_PRE_COMMIT` XA 2PC (`PREPARE TRANSACTION` / `COMMIT PREPARED`).
  Tous les nœuds acceptent les écritures, mais un Leader élu arbitre l'ordre global et les conflits (`40001`/`55409`).
  Par défaut `cluster_commit=half` impose un 2PC majoritaire synchrone (`RPO=0`, dérive `0`), tandis que les lectures sur les pairs hors quorum restent à cohérence à terme (`NO_SC`).
- **Nuance Jepsen Elle :** DBinvent a auto-exécuté Jepsen 0.3.14 + Elle (hors Jepsen LLC) en vérifiant uniquement **`cursor-stability`** (écritures fortes, lectures à cohérence à terme — pas de sérialisabilité stricte), corrigeant 51 anomalies (`49/49` tests validés après correctifs).

### Réversibilité (`T_REVERT`) et réalité des benchmarks (`dbinvent/yt:1.21.23`, `PG_SCALE = 2`)
- **Réversibilité et dérive zéro :** `DROP EXTENSION yt_cluster CASCADE` sur `yt3` laisse `ext=0`, `triggers=0` et `5/5` lignes intactes avec reprise en PG natif (`6/6`).
  `L3` (`+100/-30`) bloque le *Lost Update* avec `55409` (dérive `0`), `L4` rejette les doublons `UNIQUE` (`40001`) et `T13` passe `10/10` FK inter-nœuds.
- **Plafond 2PC vs lectures locales :** En `cc=half`, `yt-cluster` atteint **`24,65 TPS`** (`A`), `32,36` (`B2`), `50,69` (`D`), `58,07` (`H`), `2,02` (`F_wan25`) et `86 lignes/s` (`T11`).
  Sans patch, `sysbench` (`E`/`E3`) lève `0A000` (`SAVEPOINT` XA, `23,98–27,89 TPS` en V5 avec hook Lua `55409`).
  Les lectures atteignent `39 071,39 TPS` (`C`) et `107 903,42 TPS` (`E4`).
  En parallèle, `cc=nodes>=0` donne `25,67` (`A`), `39,19` (`B2`), `50,90` (`D`), `125 262,95` (`E4`) et `5,08` (`F_wan25`, dérive `0`).
  `ALTER TABLE` reste local (`1/0/0`), perte `2/3` bloque (`57P03`), `advisory_lock`/`LISTEN` sont locaux et `.s.YT.5432.pid` risque `YT-E1104`.

---

## #19 PostgreSQL 19.0 Clustering Natif (`wal_level` dynamique, `REPACK`, `WAIT FOR LSN`)

**Fiche dédiée :** [#19 — Clustering Natif PostgreSQL 19.0](solutions/pg19_native_clustering.md) · **Benchmarks empiriques :** [Ch. 15 — Clustering PG 19.0](15_clustering_postgresql_19_et_benchmarks.md)

- **Apports opérationnels :** Évalué sur `PostgreSQL 19.0` (`87` lignes baseline `results/benchmark_pg19.csv` et `87` lignes `PG_SCALE=20` dans `results/benchmark_optimized.csv`).
  PG 19.0 apporte `effective_wal_level` dynamique (`replica -> logical` sans redémarrage), `REPACK (CONCURRENTLY)`, `WAIT FOR LSN`, AIO adaptatif (`io_min_workers=2`, `io_max_workers=4`) et **`FOR ALL SEQUENCES` / `REFRESH SEQUENCES`** (`75|true` en `T18`).
- **Limites persistantes :** `REFRESH SEQUENCES` reste par instantané et laisse les écrivains `SERIAL` concurrents lever `23505` (`L1`, `uuidv7()` `50/50` OK).
  `pg19-birep` dérive encore sur clés partagées (`B2` `+27 870`, `D` `-95 197` en `PG_SCALE=2` / `-103 725` en `PG_SCALE=20`) et `ALTER TABLE` reste local (`TRUNCATE` seul).
