# 01 — Bidirectional Logical Replication Special-Objects Reference Catalog (PG 17, 18, 19)

**Series:** PostgreSQL Multi-Master & Active-Active Architectures  
**Author:** Jean-Marie Renouard (`jmrenouard`) — [LightPath](https://www.lightpath.fr)  
**License:** MIT License

---

This reference specifies native bidirectional logical replication (`pgoutput`, `origin = none`) behavior across **PostgreSQL 17.11**, **18.6**, and **19.0** for ten database object categories. Every behavior, `SQLSTATE`, and log line derives from live Docker runs (`PASS=148`, `FAIL=0`) against `pg-birep`, `pg18-birep`, and `pg19-birep`.

For broader multi-topology failure modes and PoC test design, see [08 Limits & Failure Modes](../08_limits_and_failure_modes.md) and [05 PoC Architectures](../05_poc_architectures_and_test_protocol.md).

---

## 1. Runnable SQL Test Suite & Execution Specification

### 1.1 Suite Layout & Orchestration

All ten probes reside in `env/multi-db-docker-env/tests/sql/pg_birep/` and execute sequentially against two-node bidirectional stacks (`N1`, `N2`) via `env/multi-db-docker-env/tests/test_pg_birep_special_objects.sh`.

| Stack | Image / Verified Build | Nodes (`N1` / `N2`) | Publication | Subscriptions |
| :--- | :--- | :--- | :--- | :--- |
| `pg-birep` | `postgres:17` (`17.11-1.pgdg13+2`) | `pg_birep_node1` / `pg_birep_node2` | `pub_birep` | `sub_from_node2` / `sub_from_node1` |
| `pg18-birep` | `postgres:18` (`18.6-1.pgdg13+2`) | `pg18_birep_node1` / `pg18_birep_node2` | `pub_pg18_birep` | `sub_from_node2` / `sub_from_node1` |
| `pg19-birep` | `postgres:19` (`19.0-2.pgdg13+1`) | `pg19_birep_node1` / `pg19_birep_node2` | `pub_pg19_birep` | `sub_from_node2` / `sub_from_node1` |

Run each stack sequentially from the repository root using `Makefile` targets:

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

Direct `psql` connections match the container `POSTGRES_PASSWORD` default (`${DB_ROOT_PASSWORD:-rootpass}`; export `DB_ROOT_PASSWORD="${PG_LAB_PASSWORD:-pg_poc_ephemeral}"` before `make up-*` to use the `.env.example` password):

```bash
# Connect to node 1 on pg-birep (ports: 15441/15442 for PG 17, 15541/15542 for PG 18, 15641/15642 for PG 19)
PGPASSWORD="${DB_ROOT_PASSWORD:-rootpass}" psql -h 127.0.0.1 -p 15441 -U postgres -d labdb
```

### 1.2 SQL Module Inventory (`01..10`)

| Module File | Category | Isolated Namespace Objects | Intentional Error Probes (`SQLSTATE`) |
| :--- | :--- | :--- | :--- |
| `01_sequences.sql` | Sequences & `UUIDv7` | `specobj_s1`, `specobj_s2`, `specobj_ss`, `specobj_st`, `specobj_su`, `specobj_ps`, `specobj_sb` | `23505`, `42601` (PG 17/18) |
| `02_pk_replica_identity.sql` | Primary Keys & `REPLICA IDENTITY` | `specobj_nk`, `specobj_ix`, `specobj_ix_u`, `specobj_no` | `55000` (`UPDATE`/`DELETE` keyless & `NOTHING`) |
| `03_triggers.sql` | Triggers & Replication Role | `specobj_ts`, `specobj_te`, `specobj_tl`, `specobj_tf()`, `specobj_ef()` | Duplicate firing (`2x` rows) |
| `04_large_objects.sql` | Large Objects vs `BYTEA` | `specobj_lo`, LO OID `99101` | Non-replicated catalog LO (`0` rows on `N2`) |
| `05_ddl_schema_changes.sql` | DDL, Schema Drift & `wal_level` | `specobj_ddl` | `55000` (missing replicated column) |
| `06_truncate.sql` | `TRUNCATE`, `CASCADE` & `RESTART IDENTITY` | `specobj_p`, `specobj_c`, `specobj_i`, `specobj_s`, `specobj_u` | `0A000` (FK target / excluded `UNLOGGED` child) |
| `07_partitioned_tables.sql` | Partitioned Tables | `specobj_p`, `specobj_p1..3`, `specobj_d`, `specobj_a`, `specobj_b`, `specobj_x` | None (verifies symmetric root mode; `42P01` hazard in §3.7) |
| `08_generated_columns.sql` | Generated Columns (`STORED`/`VIRTUAL`) | `specobj_s`, `specobj_v`, `specobj_e`, `specobj_q` | `42601` (PG 17), `55000` (PG 18/19 target `GENERATED`) |
| `09_views_materialized_views.sql` | Views & Materialized Views | `specobj_b`, `specobj_v`, `specobj_mv`, `specobj_i`, `specobj_p` | `22023` (`ADD TABLE specobj_mv`) |
| `10_roles_extensions.sql` | Cluster Roles & Extensions | `specobj_app_role`, `specobj_r`, `specobj_e`, `specobj_x`, `pg_trgm` | `42704` (missing role / `gin_trgm_ops`) |

---

## 2. Master Cross-Version Matrix (`PG 17.11` vs `PG 18.6` vs `PG 19.0`)

| # | Category | PG 17.11 (`pg-birep`) | PG 18.6 (`pg18-birep`) | PG 19.0 (`pg19-birep`) |
| :-: | :--- | :--- | :--- | :--- |
| **1** | **Sequences** | `SERIAL` collides (`23505`); `FOR ALL SEQUENCES` fails (`42601`); use stepped `INCREMENT BY 2` | `SERIAL` collides (`23505` `conflict=insert_exists`); native `uuidv7()`; `FOR ALL SEQUENCES` fails (`42601`) | `FOR ALL SEQUENCES` + `REFRESH SEQUENCES` snapshot-only sync; unidirectional cutover only (breaks stepped parity if bidirectional) |
| **2** | **PK / `REPLICA IDENTITY`** | Keyless/`NOTHING` `UPD`/`DEL` fail (`55000`); `pg_stat_subscription_stats` has `0` `confl_*` cols | Same `55000`; `pg_stat_subscription_stats` exposes `7` `confl_*` cols (`confl_multiple_unique_conflicts`) | Same `55000`; `pg_stat_subscription_stats` exposes `8` `confl_*` cols plus `sync_seq_error_count` |
| **3** | **Triggers** | Worker runs `session_replication_role = 'replica'` with remote `replorigin_session_origin`; empty `search_path` | Identical apply role, origin inheritance, and `search_path` behavior | Identical apply role, origin inheritance, and `search_path` behavior |
| **4** | **Large Objects** | `lo_from_bytea` non-replicated (`0` on peer); TOASTed `BYTEA` bit-identical (`md5`) | Identical (`lo_*` local only; `BYTEA` replicated) | Identical (`lo_*` local only; `BYTEA` replicated) |
| **5** | **DDL / Schema** | DDL local only; missing column halts apply (`55000`); `effective_wal_level` absent | Identical (`55000` halt); `effective_wal_level` absent | Identical (`55000` halt); dynamic `effective_wal_level = logical` online |
| **6** | **`TRUNCATE`** | Replicates; FK target without `CASCADE` fails (`0A000`); `RESTART IDENTITY` resets peer seq to local `START WITH` | Identical (`0A000` on FK/excluded child; `XLH_TRUNCATE_RESTART_SEQS` parity hazard) | Identical (`0A000` on FK/excluded child; `XLH_TRUNCATE_RESTART_SEQS` parity hazard) |
| **7** | **Partitioned Tables** | `publish_via_partition_root = false` default (`42P01` if asymmetric); `true` handles cross-partition `UPDATE`; `ATTACH`/`DETACH` manual | Identical leaf vs root routing and manual partition DDL | Identical leaf vs root routing and manual partition DDL |
| **8** | **Generated Columns** | `STORED` excluded; `publish_generated_columns` & `VIRTUAL` raise `42601` | `publish_generated_columns = stored` replicates `STORED` to non-generated target (`55000` if target `GENERATED`); `VIRTUAL` excluded | Identical (`publish_generated_columns = stored` supported; `VIRTUAL` excluded; `55000` on `GENERATED` target) |
| **9** | **Views & Matviews** | Excluded from `FOR ALL TABLES`; `ADD TABLE matview` raises `22023`; `REFRESH` is local | Identical (`22023` on matview; local `REFRESH CONCURRENTLY`) | Identical (`22023` on matview; local `REFRESH CONCURRENTLY`) |
| **10** | **Roles & Extensions** | Database-scoped; missing role/`gin_trgm_ops` raises `42704`; sync via `pg_dumpall --globals-only` | Identical (`42704` on missing role or extension opclass) | Identical (`42704` on missing role or extension opclass) |

---

## 3. Detailed Special-Object Specifications

### 3.1 Sequences (`01_sequences.sql`)

| Property / Mechanism | PG 17.11 | PG 18.6 | PG 19.0 |
| :--- | :--- | :--- | :--- |
| **Uncoordinated `SERIAL` / `IDENTITY`** | Collides (`23505`: duplicate key) | Collides (`23505`: `conflict=insert_exists`) | Collides (`23505`: `conflict=insert_exists`) |
| **Stepped `INCREMENT BY 2`** | Collision-free (`N1` odd, `N2` even) | Collision-free (`N1` odd, `N2` even) | Collision-free (`N1` odd, `N2` even) |
| **Native `uuidv7()` PK** | Unsupported (`gen_random_uuid()` fallback) | Supported natively (`4/4` converged) | Supported natively (`4/4` converged) |
| **`FOR ALL SEQUENCES` / `REFRESH SEQUENCES`** | Unsupported (`42601`) | Unsupported (`42601`) | Supported (snapshot-only cutover, not continuous) |
| **Manual `setval()` Export** | Supported (`setval(regclass, bigint, bool)`) | Supported | Supported |

**Constraints & Hazards:**
- Uncoordinated `SERIAL` or `GENERATED ALWAYS AS IDENTITY` sequences start at `1` on every node, halting the peer apply worker on the first concurrent write (`23505`).
- In PostgreSQL 19.0, `CREATE PUBLICATION ... FOR ALL SEQUENCES` and `ALTER SUBSCRIPTION ... REFRESH SEQUENCES` copy sequence state at snapshot/refresh time only. Subsequent `nextval()` or `setval()` calls do not stream continuously.
- **Bidirectional Parity Hazard (PG 19):** Running `REFRESH SEQUENCES` in an active-active bidirectional topology overwrites the peer `last_value` and destroys odd/even stepped offsets (`START WITH 1` vs `START WITH 2`), re-introducing `23505` collisions. Restrict `FOR ALL SEQUENCES` to unidirectional migrations or blue/green cutovers.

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

### 3.2 Primary Keys & `REPLICA IDENTITY` (`02_pk_replica_identity.sql`)

| `REPLICA IDENTITY` Mode | Keyed `UPDATE`/`DELETE` | Keyless `UPDATE`/`DELETE` | WAL Footprint & Constraints |
| :--- | :--- | :--- | :--- |
| `DEFAULT` | Replicates via `PRIMARY KEY` | Fails on publisher (`55000`) | Minimal WAL (PK columns only) |
| `USING INDEX <idx>` | Replicates via unique `NOT NULL` index | Equivalent to PK (`20` synced) | Requires non-deferrable, non-partial unique index |
| `FULL` | Replicates using entire old row | Succeeds (`0` after delete) | High WAL volume; `O(N)` scan; duplicate-row risk |
| `NOTHING` | Fails on publisher (`55000`) | Fails on publisher (`55000`) | Blocks all `UPDATE`/`DELETE` publication |

**`pg_stat_subscription_stats` Evolution:**
- **PG 17.11:** Exposes `0` `confl_*` columns, omits `sync_seq_error_count`, and tracks worker halts via `apply_error_count`.
- **PG 18.6:** `7` `confl_*` columns (`confl_insert_exists`, `confl_update_origin_differs`, `confl_update_exists`, `confl_update_missing`, `confl_delete_origin_differs`, `confl_delete_missing`, `confl_multiple_unique_conflicts`).
- **PG 19.0:** `8` `confl_*` columns plus `sync_seq_error_count` for sequence worker failures.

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
