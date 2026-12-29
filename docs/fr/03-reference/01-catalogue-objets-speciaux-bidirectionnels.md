# 01 — Catalogue de référence des objets spéciaux en réplication logique bidirectionnelle (PG 17, 18, 19)

**Série :** Architectures PostgreSQL Multi-Maître & Actif-Actif  
**Auteur :** Jean-Marie Renouard (`jmrenouard`) — [LightPath](https://www.lightpath.fr)  
**Licence :** MIT License  
**Langue :** [English version](../../en/03-reference/01-bidirectional-special-objects-catalog.md)

---

Cette référence spécifie le comportement de la réplication logique bidirectionnelle native (`pgoutput`, `origin = none`) sous **PostgreSQL 17.11**, **18.6** et **19.0** pour dix catégories d'objets spéciaux. Chaque comportement, code `SQLSTATE` et ligne de journal provient d'exécutions Docker réelles (`PASS=148`, `FAIL=0`) sur `pg-birep`, `pg18-birep` et `pg19-birep`.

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
- Sous PostgreSQL 19.0, `CREATE PUBLICATION ... FOR ALL SEQUENCES` et `ALTER SUBSCRIPTION ... REFRESH SEQUENCES` copient l'état des séquences uniquement lors de l'instantané ou du rafraîchissement. Les appels ultérieurs à `nextval()` ou `setval()` ne diffusent pas en continu.
- **Risque de parité bidirectionnelle (PG 19) :** En actif-actif bidirectionnel, `REFRESH SEQUENCES` écrase le `last_value` du pair et détruit la parité (`START WITH 1` vs `2`), recréant des collisions `23505`. Limiter `FOR ALL SEQUENCES` aux migrations unidirectionnelles ou aux bascules bleu/vert.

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
