# 01 — Catalogue de référence des objets spéciaux en réplication logique bidirectionnelle (PG 17, 18, 19)

**Série :** Architectures PostgreSQL Multi-Maître & Actif-Actif  
**Auteur :** Jean-Marie Renouard (`jmrenouard`) — [LightPath](https://www.lightpath.fr)  
**Licence :** MIT License  
**Langue :** [English version](../../en/03-reference/01-bidirectional-special-objects-catalog.md)

---

Cette référence spécifie le comportement de la réplication logique bidirectionnelle native (`pgoutput`, `origin = none`) sous **PostgreSQL 17.11**, **18.6** et **19.0** pour dix catégories d'objets spéciaux.
Chaque comportement, code `SQLSTATE` et ligne de journal provient d'exécutions Docker réelles (`PASS=148`, `FAIL=0`) sur `pg-birep`, `pg18-birep` et `pg19-birep`.

Pour les modes de défaillance multi-topologies et le protocole d'essai PoC, consulter [08 Limites & Défaillances](../08_limites_et_modes_de_defaillance.md) et [05 Architectures PoC](../05_architectures_poc_et_protocole_de_test.md).

---

## 1. Suite de tests SQL exécutables & spécification d'exécution

### 1.1 Structure de la suite & orchestration

Les dix modules résident dans `env/multi-db-docker-env/tests/sql/pg_birep/` et s'exécutent séquentiellement sur les grappes bidirectionnelles à deux nœuds (`N1`, `N2`) via `env/multi-db-docker-env/tests/test_pg_birep_special_objects.sh`.

| Pile | Image / Version vérifiée | Nœuds (`N1` / `N2`) | Publication | Souscriptions |
| :--- | :--- | :--- | :--- | :--- |
| `pg-birep` | `postgres:17` (`17.11-1.pgdg13+2`) | `pg_birep_node1` / `pg_birep_node2` | `pub_birep` | `sub_from_node2` / `sub_from_node1` |
| `pg18-birep` | `postgres:18` (`18.6-1.pgdg13+2`) | `pg18_birep_node1` / `pg18_birep_node2` | `pub_pg18_birep` | `sub_from_node2` / `sub_from_node1` |
| `pg19-birep` | `postgres:19` (`19.0-2.pgdg13+1`) | `pg19_birep_node1` / `pg19_birep_node2` | `pub_pg19_birep` | `sub_from_node2` / `sub_from_node1` |

Exécuter chaque pile séquentiellement depuis la racine du dépôt via les cibles `Makefile` :

```bash
# PostgreSQL 17.11 bidirectional special-objects verification
make up-pg-birep
make setup-pg-birep
make test-pg-birep-special-objects
make test-pg-birep
make down-pg-birep

# PostgreSQL 18.6 bidirectional special-objects verification
make up-pg18-birep
make setup-pg18-birep
make test-pg-birep-special-objects
make test-pg18-birep
make down-pg18-birep

# PostgreSQL 19.0 bidirectional special-objects verification
make up-pg19-birep
make setup-pg19-birep
make test-pg-birep-special-objects
make test-pg19-birep
make down-pg19-birep
```

Les connexions `psql` directes suivent la valeur par défaut `POSTGRES_PASSWORD` des conteneurs (`${DB_ROOT_PASSWORD:-rootpass}` ; exportez `DB_ROOT_PASSWORD="${PG_LAB_PASSWORD:-pg_poc_ephemeral}"` avant `make up-*` pour aligner avec `.env.example`) :

```bash
# Connect to node 1 on pg-birep (ports: 15441/15442 for PG 17, 15541/15542 for PG 18, 15641/15642 for PG 19)
PGPASSWORD="${DB_ROOT_PASSWORD:-rootpass}" psql -h 127.0.0.1 -p 15441 -U postgres -d labdb
```

### 1.2 Inventaire des modules SQL (`01..10`)

| Fichier module | Catégorie | Objets isolés (`specobj_*`) | Sondes d'erreur intentionnelles (`SQLSTATE`) |
| :--- | :--- | :--- | :--- |
| `01_sequences.sql` | Séquences & `UUIDv7` | `specobj_s1`, `specobj_s2`, `specobj_ss`, `specobj_st`, `specobj_su`, `specobj_ps`, `specobj_sb` | `23505`, `42601` (PG 17/18) |
| `02_pk_replica_identity.sql` | Clés primaires & `REPLICA IDENTITY` | `specobj_nk`, `specobj_ix`, `specobj_ix_u`, `specobj_no` | `55000` (`UPDATE`/`DELETE` sans clé & `NOTHING`) |
| `03_triggers.sql` | Déclencheurs & rôle de réplication | `specobj_ts`, `specobj_te`, `specobj_tl`, `specobj_tf()`, `specobj_ef()` | Exécution dupliquée (`2x` lignes) |
| `04_large_objects.sql` | Large Objects vs `BYTEA` | `specobj_lo`, LO OID `99101` | LO catalogue non répliqué (`0` ligne sur `N2`) |
| `05_ddl_schema_changes.sql` | DDL, dérive schéma & `wal_level` | `specobj_ddl` | `55000` (colonne répliquée manquante) |
| `06_truncate.sql` | `TRUNCATE`, `CASCADE` & `RESTART IDENTITY` | `specobj_p`, `specobj_c`, `specobj_i`, `specobj_s`, `specobj_u` | `0A000` (cible FK / enfant `UNLOGGED` exclu) |
| `07_partitioned_tables.sql` | Tables partitionnées | `specobj_p`, `specobj_p1..3`, `specobj_d`, `specobj_a`, `specobj_b`, `specobj_x` | Aucune (vérifie le mode racine symétrique ; risque `42P01` en §3.7) |
| `08_generated_columns.sql` | Colonnes générées (`STORED`/`VIRTUAL`) | `specobj_s`, `specobj_v`, `specobj_e`, `specobj_q` | `42601` (PG 17), `55000` (cible `GENERATED` PG 18/19) |
| `09_views_materialized_views.sql` | Vues & vues matérialisées | `specobj_b`, `specobj_v`, `specobj_mv`, `specobj_i`, `specobj_p` | `22023` (`ADD TABLE specobj_mv`) |
| `10_roles_extensions.sql` | Rôles cluster & extensions | `specobj_app_role`, `specobj_r`, `specobj_e`, `specobj_x`, `pg_trgm` | `42704` (rôle / `gin_trgm_ops` manquant) |

---

## 2. Matrice comparative inter-versions (`PG 17.11` vs `PG 18.6` vs `PG 19.0`)

| # | Catégorie | PG 17.11 (`pg-birep`) | PG 18.6 (`pg18-birep`) | PG 19.0 (`pg19-birep`) |
| :-: | :--- | :--- | :--- | :--- |
| **1** | **Séquences** | Collision `SERIAL` (`23505`) ; `FOR ALL SEQUENCES` échoue (`42601`) ; pas décalé `INCREMENT BY 2` | Collision `SERIAL` (`23505` `conflict=insert_exists`) ; `uuidv7()` natif ; `FOR ALL SEQUENCES` échoue (`42601`) | `FOR ALL SEQUENCES` + `REFRESH SEQUENCES` par instantané ; bascule unidirectionnelle seule (casse la parité en bidirectionnel) |
| **2** | **PK / `REPLICA IDENTITY`** | `UPD`/`DEL` sans clé ou `NOTHING` échoue (`55000`) ; `0` colonne `confl_*` dans `pg_stat_subscription_stats` | Même `55000` ; `pg_stat_subscription_stats` expose `7` colonnes `confl_*` (`confl_multiple_unique_conflicts`) | Même `55000` ; `pg_stat_subscription_stats` expose `8` colonnes `confl_*` plus `sync_seq_error_count` |
| **3** | **Déclencheurs** | Worker en `session_replication_role = 'replica'` avec `replorigin_session_origin` distant ; `search_path` vide | Rôle apply, héritage d'origine et `search_path` identiques | Rôle apply, héritage d'origine et `search_path` identiques |
| **4** | **Large Objects** | `lo_from_bytea` non répliqué (`0` sur pair) ; `BYTEA` TOASTé identique au bit près (`md5`) | Identique (`lo_*` local seul ; `BYTEA` répliqué) | Identique (`lo_*` local seul ; `BYTEA` répliqué) |
| **5** | **DDL / Schéma** | DDL local seul ; colonne manquante gèle l'apply (`55000`) ; `effective_wal_level` absent | Identique (arrêt `55000`) ; `effective_wal_level` absent | Identique (arrêt `55000`) ; `effective_wal_level = logical` dynamique à chaud |
| **6** | **`TRUNCATE`** | Répliqué ; cible FK sans `CASCADE` échoue (`0A000`) ; `RESTART IDENTITY` réinitialise au `START WITH` local | Identique (`0A000` sur FK/enfant exclu ; risque parité `XLH_TRUNCATE_RESTART_SEQS`) | Identique (`0A000` sur FK/enfant exclu ; risque parité `XLH_TRUNCATE_RESTART_SEQS`) |
| **7** | **Tables partitionnées** | `publish_via_partition_root = false` par défaut (`42P01` si asymétrique) ; `true` gère l'`UPDATE` inter-partitions ; `ATTACH`/`DETACH` manuels | Routage feuille vs racine et DDL de partition manuels identiques | Routage feuille vs racine et DDL de partition manuels identiques |
| **8** | **Colonnes générées** | `STORED` exclu ; `publish_generated_columns` et `VIRTUAL` lèvent `42601` | `publish_generated_columns = stored` réplique `STORED` vers cible non générée (`55000` si cible `GENERATED`) ; `VIRTUAL` exclu | Identique (`publish_generated_columns = stored` supporté ; `VIRTUAL` exclu ; `55000` sur cible `GENERATED`) |
| **9** | **Vues & Matviews** | Exclus de `FOR ALL TABLES` ; `ADD TABLE matview` lève `22023` ; `REFRESH` reste local | Identique (`22023` sur matview ; `REFRESH CONCURRENTLY` local) | Identique (`22023` sur matview ; `REFRESH CONCURRENTLY` local) |
| **10** | **Rôles & Extensions** | Portée base seule ; rôle ou `gin_trgm_ops` absent lève `42704` ; synchro par `pg_dumpall --globals-only` | Identique (`42704` sur rôle ou classe d'opérateurs absente) | Identique (`42704` sur rôle ou classe d'opérateurs absente) |

---

## 3. Spécifications détaillées des dix catégories d'objets

### 3.1 Séquences (`01_sequences.sql`)

| Propriété / Mécanisme | PG 17.11 | PG 18.6 | PG 19.0 |
| :--- | :--- | :--- | :--- |
| **`SERIAL` / `IDENTITY` non coordonné** | Collision (`23505` : clé dupliquée) | Collision (`23505` : `conflict=insert_exists`) | Collision (`23505` : `conflict=insert_exists`) |
| **Pas décalé `INCREMENT BY 2`** | Sans collision (`N1` impair, `N2` pair) | Sans collision (`N1` impair, `N2` pair) | Sans collision (`N1` impair, `N2` pair) |
| **Clé `uuidv7()` native** | Non supporté (repli `gen_random_uuid()`) | Supporté nativement (`4/4` convergées) | Supporté nativement (`4/4` convergées) |
| **`FOR ALL SEQUENCES` / `REFRESH SEQUENCES`** | Non supporté (`42601`) | Non supporté (`42601`) | Supporté (instantané ponctuel, non continu) |
| **Export manuel `setval()`** | Supporté (`setval(regclass, bigint, bool)`) | Supporté | Supporté |

**Contraintes et risques :**
- Les séquences `SERIAL` ou `GENERATED ALWAYS AS IDENTITY` non coordonnées démarrent à `1` sur chaque nœud et bloquent le worker distant dès la première écriture concurrente (`23505`).
- Sous PostgreSQL 19.0, `CREATE PUBLICATION ... FOR ALL SEQUENCES` et `ALTER SUBSCRIPTION ... REFRESH SEQUENCES` copient l'état des séquences uniquement lors de l'instantané ou du rafraîchissement.
  Les appels ultérieurs à `nextval()` ou `setval()` ne diffusent pas en continu.
- **Risque de parité bidirectionnelle (PG 19) :** En actif-actif bidirectionnel, `REFRESH SEQUENCES` écrase le `last_value` du pair et détruit la parité (`START WITH 1` vs `2`), recréant des collisions `23505`.
  Limiter `FOR ALL SEQUENCES` aux migrations unidirectionnelles ou aux bascules bleu/vert.

```sql
-- Stepped bidirectional sequence pattern (run on N1 with START 1, on N2 with START 2)
CREATE SEQUENCE specobj_st INCREMENT 2 START 1;
CREATE TABLE specobj_s2 (
    id INT PRIMARY KEY DEFAULT nextval('specobj_st'),
    s TEXT
);
ALTER SEQUENCE specobj_st OWNED BY specobj_s2.id;

-- PostgreSQL 18+ time-ordered UUIDv7 active-active primary key
CREATE TABLE specobj_su (
    id UUID PRIMARY KEY DEFAULT uuidv7(),
    s TEXT
);

-- PostgreSQL 19 unidirectional snapshot sequence publication (cutover only)
CREATE PUBLICATION specobj_ps FOR ALL SEQUENCES;
-- On subscriber during cutover:
ALTER SUBSCRIPTION specobj_sb REFRESH SEQUENCES;

-- Manual setval() generation for pre-PG 19 or selective sequence synchronization
SELECT format('SELECT setval(%L,%s,%s);', 'specobj_ss', setval('specobj_ss', 75), true);
```

### 3.2 Clés primaires & `REPLICA IDENTITY` (`02_pk_replica_identity.sql`)

| Mode `REPLICA IDENTITY` | `UPDATE`/`DELETE` avec clé | `UPDATE`/`DELETE` sans clé | Empreinte WAL & contraintes |
| :--- | :--- | :--- | :--- |
| `DEFAULT` | Répliqué via `PRIMARY KEY` | Échoue sur émetteur (`55000`) | WAL minimal (colonnes de PK seules) |
| `USING INDEX <idx>` | Répliqué via index unique `NOT NULL` | Équivalent à une PK (`20` synchro) | Exige un index unique non différable et non partiel |
| `FULL` | Répliqué avec toute l'ancienne ligne | Réussit (`0` après suppression) | Fort volume WAL, balayage `O(N)`, risque de doublons |
| `NOTHING` | Échoue sur émetteur (`55000`) | Échoue sur émetteur (`55000`) | Bloque toute publication d'`UPDATE`/`DELETE` |

**Évolution de `pg_stat_subscription_stats` :**
- **PG 17.11 :** `0` colonne `confl_*`, colonne `sync_seq_error_count` absente, `apply_error_count` compte les arrêts du worker.
- **PG 18.6 :** `7` colonnes `confl_*` (`confl_insert_exists`, `confl_update_origin_differs`, `confl_update_exists`, `confl_update_missing`, `confl_delete_origin_differs`, `confl_delete_missing`, `confl_multiple_unique_conflicts`).
- **PG 19.0 :** `8` colonnes `confl_*` plus `sync_seq_error_count` pour les erreurs du worker de synchronisation des séquences.

```sql
-- Keyless table fails UPDATE/DELETE with SQLSTATE 55000 until REPLICA IDENTITY FULL or PK is set
CREATE TABLE specobj_nk (k INT, v TEXT);
ALTER TABLE specobj_nk REPLICA IDENTITY FULL;

-- Unique NOT NULL index alternative when no formal PRIMARY KEY exists
CREATE TABLE specobj_ix (c TEXT NOT NULL, v INT);
CREATE UNIQUE INDEX specobj_ix_u ON specobj_ix (c);
ALTER TABLE specobj_ix REPLICA IDENTITY USING INDEX specobj_ix_u;

-- Inspect subscription error and conflict telemetry columns across PG 17/18/19
SELECT count(*) FILTER (WHERE attname LIKE 'confl%') AS confl_cols,
       count(*) FILTER (WHERE attname = 'sync_seq_error_count') AS seq_err_col
FROM pg_attribute
WHERE attrelid = 'pg_stat_subscription_stats'::regclass;
```

### 3.3 Déclencheurs (`03_triggers.sql`)

| Mode d'activation du trigger | Nœud d'origine (`role = 'origin'`) | Worker apply (`role = 'replica'`) | Risque bidirectionnel sous `origin = none` |
| :--- | :--- | :--- | :--- |
| `ENABLE TRIGGER` (défaut) | Exécuté (`origin:origin:1`) | Ignoré | Sûr pour les effets de bord locaux répliqués par la table cible |
| `ENABLE REPLICA TRIGGER` | Ignoré | Exécuté (`replica:replica:1`) | Les écritures héritent du `replorigin_session_origin` distant et ne repartent pas (`N1 != N2`) |
| `ENABLE ALWAYS TRIGGER` | Exécuté (`always:origin:1`) | Exécuté (`always:replica:1`) | S'exécute sur chaque pair et génère des doublons (`2`) ou des erreurs `23505` |

**Mécanique d'exécution (PG 17.11, 18.6, 19.0) :**
- Le worker d'application exécute la transaction avec `session_replication_role = 'replica'` et fixe `replorigin_session_origin` à l'OID d'origine distant (jamais `NULL`).
- Le worker d'application s'exécute avec un `search_path` vide.
  Toute fonction appelée par `ENABLE REPLICA` ou `ENABLE ALWAYS` échoue sans qualification explicite de schéma (par exemple `public.specobj_tl`).
- Les boucles infinies réelles nécessitent des connexions hors bande ou 3+ nœuds configurés sans `origin = none`.
  Sur 2 nœuds avec `origin = none`, `ENABLE ALWAYS` provoque des doubles exécutions ou des erreurs `23505`, tandis que `ENABLE REPLICA` crée une divergence asymétrique.

```sql
-- Schema-qualified trigger function guarded against replica apply and nested depth
CREATE OR REPLACE FUNCTION specobj_ef()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    IF current_setting('session_replication_role') = 'origin'
       AND pg_trigger_depth() = 1 THEN
        INSERT INTO public.specobj_te (sid) VALUES (NEW.id);
    END IF;
    RETURN NEW;
END;
$$;
```

### 3.4 Large Objects (`04_large_objects.sql`)

| Type de stockage | Stockage catalogue / relation | Répliqué par `pgoutput` (PG 17–19) | Comptage & intégrité observés |
| :--- | :--- | :--- | :--- |
| Large Object (`lo_from_bytea`) | `pg_largeobject` / `pg_largeobject_metadata` | **Non** (catalogue système exclu) | `N1 = 1`, `N2 = 0` |
| `BYTEA` (TOASTé `4096 B`) | Table utilisateur + relation TOAST | **Oui** (décodé dans le flux WAL) | `N1 = 4096\|true`, `N2 = 4096\|true` (`md5` identique) |

**Contournements :**
- Convertir les Large Objects en colonnes `BYTEA` (jusqu'à `1 GiB` par valeur via TOAST) pour obtenir une synchronisation native via `pgoutput`.
- Si l'API `lo_*` reste imposée, synchroniser hors bande par `lo_export()` / `lo_import()` ou `pg_dump --blobs`, ou évaluer l'extension externe pgEdge `lolor` (absente des images standard `postgres:17`, `postgres:18` et `postgres:19`).

```sql
-- Large Objects stay local to N1 while TOASTed BYTEA replicates bit-identically
SELECT lo_from_bytea(99101, repeat('x', 4096)::bytea);
INSERT INTO specobj_lo (id, p) VALUES (1, repeat('x', 4096)::bytea);
```

### 3.5 DDL & changements de schéma (`05_ddl_schema_changes.sql`)

| Capacité / Comportement | PG 17.11 | PG 18.6 | PG 19.0 |
| :--- | :--- | :--- | :--- |
| **Réplication DDL (`CREATE`/`ALTER`/`DROP`)** | Non répliqué | Non répliqué | Non répliqué |
| **Colonne absente sur cible lors d'`INSERT`** | Arrêt apply (`55000`) | Arrêt apply (`55000`) | Arrêt apply (`55000`) |
| **Ordre d'application requis** | Souscripteur d'abord + `REFRESH` | Souscripteur d'abord + `REFRESH` | Souscripteur d'abord + `REFRESH` |
| **Activation dynamique `wal_level`** | Redémarrage requis (`n/a`) | Redémarrage requis (`n/a`) | `effective_wal_level = logical` à chaud |

**Règles :**
- Appliquer les DDL additifs (`ALTER TABLE ... ADD COLUMN` nullable ou avec `DEFAULT`) sur les nœuds souscripteurs **avant** le nœud émetteur, puis exécuter `ALTER SUBSCRIPTION ... REFRESH PUBLICATION WITH (copy_data = false)`.
- Sous PostgreSQL 19.0, la création d'un slot logique élève dynamiquement `effective_wal_level` de `replica` à `logical` sans redémarrage (`wal_level | effective_wal_level` = `logical|logical`).

```sql
-- Execute additive DDL on peer (N2) first, refresh subscription, then apply on writer (N1)
ALTER TABLE specobj_ddl ADD extra TEXT DEFAULT 'v1';
ALTER SUBSCRIPTION sub_from_node1 REFRESH PUBLICATION WITH (copy_data = false);
```

### 3.6 `TRUNCATE` (`06_truncate.sql`)

| Scénario | Comportement nœud origine | Comportement apply pair | Impact séquence (`RESTART IDENTITY`) |
| :--- | :--- | :--- | :--- |
| `TRUNCATE` sur parent FK sans `CASCADE` | Échoue (`0A000`) | Non émis | Aucun |
| `TRUNCATE ... CASCADE` (toutes tables publiées) | Réussit | Répliqué (`0` ligne) | Séquences conservées hors `RESTART IDENTITY` |
| `TRUNCATE ... RESTART IDENTITY` | Réinitialise seq `OWNED BY` au `START WITH` | Émet `XLH_TRUNCATE_RESTART_SEQS` et réinitialise au `START WITH` du pair | Casse la parité décalée si `START WITH` a dérivé (`1` vs `2`) |
| `TRUNCATE ... CASCADE` avec enfant FK `UNLOGGED` | Réussit sur `N1` | Gèle le worker `N2` (`0A000`) | Bloque la file jusqu'à suppression de l'enfant `UNLOGGED` |

```sql
-- Safe CASCADE truncate with aligned stepped sequence parity restoration
TRUNCATE specobj_p CASCADE;
-- If RESTART IDENTITY ran after START WITH drift, restore even parity on N2:
ALTER SEQUENCE specobj_s START WITH 2;
SELECT setval('specobj_s', 2, false);
```

### 3.7 Tables partitionnées (`07_partitioned_tables.sql`)

| Mode (`publish_via_partition_root`) | Granularité du flux | Partitions asymétriques | `UPDATE` inter-partitions | `ATTACH` / `DETACH PARTITION` |
| :--- | :--- | :--- | :--- | :--- |
| `false` (défaut) | Partitions feuilles (`specobj_p1`, `specobj_p2`) | Échoue (`42P01` si feuille absente) | Répliqué en `DELETE` + `INSERT` sur feuilles | DDL manuel + `REFRESH PUBLICATION` sur chaque pair |
| `true` | Table racine (`specobj_d`) | Supporté (`specobj_a`/`b` -> `specobj_x`) | Répliqué proprement en `UPDATE` racine (`0:1` -> `k=2`) | DDL manuel sur pairs, souscription racine intacte |

**Contrainte bidirectionnelle :** Activer `publish_via_partition_root = true` symétriquement sur `N1` et `N2` dès que les découpages diffèrent ou qu'un déplacement inter-partitions survient.
Si un pair reste à `false`, ses mises à jour inverses émettent les noms de feuilles locales (`public.specobj_x`) et déclenchent `42P01`.

```sql
-- Enable root-level partition publishing for asymmetric layouts and row movement
ALTER PUBLICATION pub_birep SET (publish_via_partition_root = true);
```

### 3.8 Colonnes générées (`08_generated_columns.sql`)

| Fonctionnalité / Comportement | PG 17.11 | PG 18.6 | PG 19.0 |
| :--- | :--- | :--- | :--- |
| **`STORED` (`publish_generated_columns = none`)** | Exclu (valeur locale sur cible) | Exclu (`none` par défaut) | Exclu (`none` par défaut) |
| **`publish_generated_columns = stored`** | Erreur syntaxe (`42601`) | Supporté (publie les valeurs `STORED`) | Supporté (publie les valeurs `STORED`) |
| **Colonnes `VIRTUAL`** | Erreur syntaxe (`42601`) | Supportées localement, **jamais** publiées (`-1`) | Supportées localement, **jamais** publiées (`-1`) |
| **`STORED` publié vers cible `GENERATED ALWAYS`** | Non applicable | Arrêt apply (`55000` : colonne générée incompatible) | Arrêt apply (`55000` : colonne générée incompatible) |

**Règle :** Activer `publish_generated_columns = stored` uniquement quand la colonne cible est ordinaire (`DEFAULT -1` ou colonne standard).
Conserver `publish_generated_columns = none` lorsque les deux pairs portent la même expression `GENERATED ALWAYS AS (...) STORED`.

```sql
-- PG 18/19: publish STORED generated columns to a non-generated target column
ALTER PUBLICATION pub_pg18_birep SET (publish_generated_columns = stored);

-- Remediation on target if target column was erroneously declared GENERATED ALWAYS:
ALTER TABLE specobj_e ALTER t DROP EXPRESSION;
```

### 3.9 Vues & vues matérialisées (`09_views_materialized_views.sql`)

| Type d'objet | Inclus dans `FOR ALL TABLES` | `ALTER PUBLICATION ... ADD TABLE` explicite | Comportement de rafraîchissement |
| :--- | :--- | :--- | :--- |
| `VIEW` standard | Non | Non supporté (pas une table) | Évaluée à la lecture sur les tables de base répliquées |
| `MATERIALIZED VIEW` | Non (`0` ligne dans `pg_publication_tables`) | Échoue (`22023` : ajout interdit) | Obsolète sur pair (`25:10`) jusqu'au `REFRESH` local |

**Règle :** Déployer les DDL de vues et vues matérialisées sur chaque nœud.
Planifier `REFRESH MATERIALIZED VIEW CONCURRENTLY` (avec `UNIQUE INDEX`) indépendamment sur chaque nœud.

```sql
-- Create unique index once per node to permit non-blocking local refreshes
CREATE UNIQUE INDEX specobj_i ON specobj_mv (g);
REFRESH MATERIALIZED VIEW CONCURRENTLY specobj_mv;
```

### 3.10 Rôles & extensions (`10_roles_extensions.sql`)

| Objet global / extension | Répliqué par `pgoutput` | Erreur cible manquante (`SQLSTATE`) | Procédure de remédiation |
| :--- | :--- | :--- | :--- |
| Rôles (`pg_authid`), `OWNER TO`, `GRANT` | **Non** (portée base seule) | `42704` (`role "..." does not exist`) | `pg_dumpall --globals-only` avant les DDL |
| Extensions (`pg_trgm`, `pgcrypto`, etc.) | **Non** | `42704` (`operator class "gin_trgm_ops" does not exist`) | `CREATE EXTENSION` sur tous les nœuds avant les index |

```bash
# Export cluster-wide roles and permissions from N1 and apply to N2 before schema sync
PGPASSWORD="${DB_ROOT_PASSWORD:-rootpass}" pg_dumpall -h 127.0.0.1 -p 15441 -U postgres --globals-only > globals.sql
PGPASSWORD="${DB_ROOT_PASSWORD:-rootpass}" psql -h 127.0.0.1 -p 15442 -U postgres -f globals.sql
```

---

## 4. Matrice d'exécution réelle verbatim (`PASS=148 FAIL=0`)

Toutes les vérifications ci-dessous ont été exécutées sur les piles Docker (`multi-db-docker-env` `4532db2`) le `2026-12-28` (`23:49:28Z`–`23:55:23Z`) avec zéro sonde ignorée et une parité post-nettoyage `1/1` (`accounts`).

### 4.1 Synthèse des exécutions & rapports produits

| Pile | Version moteur | Horodatage UTC | Résultat | Parité pub post-nettoyage | Rapport (`env/multi-db-docker-env/reports/`) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `pg-birep` | PostgreSQL `17.11` | `2026-12-28T23:49:28Z` | `PASS=148 FAIL=0` | `1/1` | `test_pg_birep_special_objects_pg-birep_20261229_004928.md` |
| `pg18-birep` | PostgreSQL `18.6` | `2026-12-28T23:51:35Z` | `PASS=148 FAIL=0` | `1/1` | `test_pg_birep_special_objects_pg18-birep_20261229_005135.md` |
| `pg19-birep` | PostgreSQL `19.0` | `2026-12-28T23:54:09Z` | `PASS=148 FAIL=0` | `1/1` | `test_pg_birep_special_objects_pg19-birep_20261229_005409.md` |

### 4.2 Matrice verbatim des `SQLSTATE` et télémétries observés

| Module | Sonde | PG 17.11 (`pg-birep`) | PG 18.6 (`pg18-birep`) | PG 19.0 (`pg19-birep`) |
| :--- | :--- | :--- | :--- | :--- |
| `01` | `SERIAL 23505` | `SQLSTATE=23505` \| `duplicate key value violates unique constraint "specobj_s1_pkey"` | `SQLSTATE=23505` \| `conflict detected on relation "public.specobj_s1": conflict=insert_exists` | `SQLSTATE=23505` \| `conflict detected on relation "public.specobj_s1": conflict=insert_exists` |
| `01` | `Seq+UUID sync` | `1,2,3,4\|4` | `1,2,3,4\|4` | `1,2,3,4\|4` |
| `01` | `FOR ALL SEQUENCES` | `lt19:42601` | `lt19:42601` | `pg19:true` (`snap=40`, `Snap-only -> 40`, `REFRESH -> 75`) |
| `02` | `Keyless UPD` | `SQLSTATE=55000` \| `cannot update table "specobj_nk" because it does not have a replica identity and publishes updates` | `SQLSTATE=55000` \| identique | `SQLSTATE=55000` \| identique |
| `02` | `Keyless DEL` | `SQLSTATE=55000` \| `cannot delete from table "specobj_nk" because it does not have a replica identity and publishes deletes` | `SQLSTATE=55000` \| identique | `SQLSTATE=55000` \| identique |
| `02` | `NOTHING UPD` | `SQLSTATE=55000` \| `cannot update table "specobj_no" because it does not have a replica identity and publishes updates` | `SQLSTATE=55000` \| identique | `SQLSTATE=55000` \| identique |
| `02` | `confl_* stats` | `0\|0\|1` | `7\|0\|1` | `8\|1\|1` |
| `03` | `N1 origin+eff` | `always:origin:1,origin:origin:1\|1` | `always:origin:1,origin:origin:1\|1` | `always:origin:1,origin:origin:1\|1` |
| `03` | `N2 replica+dup` | `always:replica:1,replica:replica:1\|2` | `always:replica:1,replica:replica:1\|2` | `always:replica:1,replica:replica:1\|2` |
| `03` | `N2/N1 guarded` | `1` / `1` | `1` / `1` | `1` / `1` |
| `04` | `N1` / `N2 LO+BYTEA` | `1\|4096\|true` / `0\|4096\|true` | `1\|4096\|true` / `0\|4096\|true` | `1\|4096\|true` / `0\|4096\|true` |
| `05` | `Mismatch halt` | `SQLSTATE=55000` \| `logical replication target relation "public.specobj_ddl" is missing replicated column: "extra"` | `SQLSTATE=55000` \| identique | `SQLSTATE=55000` \| identique |
| `05` | `wal_level` | `logical\|n/a` | `logical\|n/a` | `logical\|logical` |
| `06` | `e0` / `err` (`TRUNCATE`) | `SQLSTATE=0A000` \| `cannot truncate a table referenced in a foreign key constraint` | `SQLSTATE=0A000` \| identique | `SQLSTATE=0A000` \| identique |
| `06` | `r1` / `r2` / `hit` / `fix` | `1:false` / `2:false` / `1:false` / `2:false` | `1:false` / `2:false` / `1:false` / `2:false` | `1:false` / `2:false` / `1:false` / `2:false` |
| `07` | `mov` / `mvd` | `0:1` / `2:3` (zéro erreur apply ; pub racine symétrique) | `0:1` / `2:3` (zéro erreur apply) | `0:1` / `2:3` (zéro erreur apply) |
| `08` | `pg18` / `chk` / `app` | `17:42601,42601` / `4:-1:1` / `2` | `18:ok` / `4:-1:1` / `2` (`55000` `incompatible generated column: "t"`) | `18:ok` / `4:-1:1` / `2` (`55000` `incompatible generated column: "t"`) |
| `09` | `22023` / `stale` / `ref2` | `SQLSTATE=22023` \| `cannot add relation "specobj_mv" to publication` / `25:10` / `25` | `SQLSTATE=22023` \| identique / `25:10` / `25` | `SQLSTATE=22023` \| identique / `25:10` / `25` |
| `10` | `role` (`42704`) | `SQLSTATE=42704` \| `role "specobj_app_role" does not exist` | `SQLSTATE=42704` \| identique | `SQLSTATE=42704` \| identique |
| `10` | `gin` (`42704`) | `SQLSTATE=42704` \| `operator class "gin_trgm_ops" does not exist for access method "gin"` | `SQLSTATE=42704` \| identique | `SQLSTATE=42704` \| identique |

### 4.3 Extraits verbatim des journaux serveur & apply-worker

```text
-- PG 17.11 (pg_birep_node2): uncoordinated SERIAL primary key collision
2026-12-28 23:49:32.113 UTC [309] ERROR:  23505: duplicate key value violates unique constraint "specobj_s1_pkey"
2026-12-28 23:49:32.113 UTC [309] CONTEXT:  processing remote data for replication origin "pg_16399" during message type "INSERT" for replication target relation "public.specobj_s1" in transaction 759, finished at 0/16DFF48

-- PG 18.6 (pg18_birep_node2) & PG 19.0 (pg19_birep_node2): conflict-aware insert_exists
2026-12-28 23:51:38.823 UTC [322] ERROR:  23505: conflict detected on relation "public.specobj_s1": conflict=insert_exists
2026-12-28 23:54:12.591 UTC [320] ERROR:  23505: conflict detected on relation "public.specobj_s1": conflict=insert_exists

-- PG 19.0 (pg19_birep_node2): sequence synchronization retry before DROP PUBLICATION
2026-12-28 23:54:24.814 UTC [463] ERROR:  55000: logical replication sequence synchronization failed for subscription "specobj_sb"

-- PG 17.11 / 18.6 / 19.0: DDL schema mismatch halt on apply worker
2026-12-28 23:49:58.903 UTC [893] ERROR:  55000: logical replication target relation "public.specobj_ddl" is missing replicated column: "extra"
2026-12-28 23:49:58.903 UTC [893] CONTEXT:  processing remote data for replication origin "pg_16399" during message type "INSERT" in transaction 827, finished at 0/1729808

-- PG 18.6 / 19.0: incompatible GENERATED ALWAYS target column with publish_generated_columns = stored
2026-12-28 23:52:30.431 UTC [1175] ERROR:  55000: logical replication target relation "public.specobj_e" has incompatible generated column: "t"
2026-12-28 23:55:10.079 UTC [1234] ERROR:  55000: logical replication target relation "public.specobj_e" has incompatible generated column: "t"

-- PG 17.11 / 18.6 / 19.0: TRUNCATE on FK target (excluded UNLOGGED child)
2026-12-28 23:50:09.413 UTC [1109] ERROR:  0A000: cannot truncate a table referenced in a foreign key constraint

-- PG 17.11 / 18.6 / 19.0: Materialized view publication reject & missing role / extension opclass
2026-12-28 23:50:27.652 UTC [1459] ERROR:  22023: cannot add relation "specobj_mv" to publication
2026-12-28 23:50:31.336 UTC [1694] ERROR:  42704: role "specobj_app_role" does not exist
2026-12-28 23:50:31.467 UTC [1701] ERROR:  42704: operator class "gin_trgm_ops" does not exist for access method "gin"
```
