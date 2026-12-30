# 01 — Bidirectional Logical Replication Special-Objects Reference Catalog (PG 17, 18, 19)

**Series:** PostgreSQL Multi-Master & Active-Active Architectures  
**Author:** Jean-Marie Renouard (`jmrenouard`) — [LightPath](https://www.lightpath.fr)  
**License:** MIT License  
**Language:** [Version française](../../fr/03-reference/01-catalogue-objets-speciaux-bidirectionnels.md)

---

This reference specifies native bidirectional logical replication (`pgoutput`, `origin = none`) behavior across **PostgreSQL 17.11**, **18.6**, and **19.0** for ten database object categories.
Every behavior, `SQLSTATE`, and log line derives from live Docker runs (`PASS=148`, `FAIL=0`) against `pg-birep`, `pg18-birep`, and `pg19-birep`.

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
- In PostgreSQL 19.0, `CREATE PUBLICATION ... FOR ALL SEQUENCES` and `ALTER SUBSCRIPTION ... REFRESH SEQUENCES` copy sequence state at snapshot/refresh time only.
  Subsequent `nextval()` or `setval()` calls do not stream continuously.
- **Bidirectional Parity Hazard (PG 19):** Running `REFRESH SEQUENCES` in an active-active bidirectional topology overwrites the peer `last_value` and destroys odd/even stepped offsets (`START WITH 1` vs `START WITH 2`), re-introducing `23505` collisions.
  Restrict `FOR ALL SEQUENCES` to unidirectional migrations or blue/green cutovers.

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

### 3.3 Triggers (`03_triggers.sql`)

| Trigger Firing Mode | Origin Node (`role = 'origin'`) | Apply Worker (`role = 'replica'`) | Bidirectional Risk Under `origin = none` |
| :--- | :--- | :--- | :--- |
| `ENABLE TRIGGER` (default) | Fires (`origin:origin:1`) | Skipped | Safe for origin-only side effects that replicate via target table |
| `ENABLE REPLICA TRIGGER` | Skipped | Fires (`replica:replica:1`) | Writes inherit remote `replorigin_session_origin`; do not propagate back (`N1 != N2`) |
| `ENABLE ALWAYS TRIGGER` | Fires (`always:origin:1`) | Fires (`always:replica:1`) | Executes on every peer; causes duplicate rows (`2`) or `23505` collisions |

**Execution Mechanics (PG 17.11, 18.6, 19.0):**
- Apply workers set `session_replication_role = 'replica'` and assign `replorigin_session_origin` to the upstream node's replication origin OID (never `NULL`).
- Apply workers execute with an empty `search_path`.
  Trigger functions firing under `ENABLE REPLICA` or `ENABLE ALWAYS` fail if relation names are not schema-qualified (e.g., `public.specobj_tl`).
- True infinite trigger loops require out-of-band client connections or 3+ nodes configured without `origin = none`.
  On 2 nodes with `origin = none`, `ENABLE ALWAYS` causes duplicate execution or `23505` errors, while `ENABLE REPLICA` causes asymmetric divergence.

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

| Storage Type | System / Relation Storage | Replicated by `pgoutput` (PG 17–19) | Observed Peer Count & Integrity |
| :--- | :--- | :--- | :--- |
| Large Object (`lo_from_bytea`) | `pg_largeobject` / `pg_largeobject_metadata` | **No** (system catalog excluded) | `N1 = 1`, `N2 = 0` |
| `BYTEA` (TOASTed `4096 B`) | User table + TOAST relation | **Yes** (decoded in WAL stream) | `N1 = 4096\|true`, `N2 = 4096\|true` (`md5` match) |

**Workarounds:**
- Convert Large Objects to inline or TOASTed `BYTEA` columns (up to `1 GiB` per value) for native `pgoutput` synchronization.
- When `lo_*` APIs are mandatory, synchronize out-of-band using `lo_export()` / `lo_import()` or `pg_dump --blobs`, or evaluate the external pgEdge `lolor` extension (absent from stock `postgres:17`, `postgres:18`, and `postgres:19` images).

```sql
-- Large Objects stay local to N1 while TOASTed BYTEA replicates bit-identically
SELECT lo_from_bytea(99101, repeat('x', 4096)::bytea);
INSERT INTO specobj_lo (id, p) VALUES (1, repeat('x', 4096)::bytea);
```

### 3.5 DDL & Schema Changes (`05_ddl_schema_changes.sql`)

| Capability / Behavior | PG 17.11 | PG 18.6 | PG 19.0 |
| :--- | :--- | :--- | :--- |
| **DDL Replication (`CREATE`/`ALTER`/`DROP`)** | Not replicated | Not replicated | Not replicated |
| **Missing Target Column on `INSERT`** | Apply halts (`55000`) | Apply halts (`55000`) | Apply halts (`55000`) |
| **Required Execution Order** | Subscriber-first + `REFRESH` | Subscriber-first + `REFRESH` | Subscriber-first + `REFRESH` |
| **Dynamic `wal_level` Activation** | Requires restart (`n/a`) | Requires restart (`n/a`) | Online `effective_wal_level = logical` |

**Rules:**
- Apply additive DDL (`ALTER TABLE ... ADD COLUMN` nullable or with `DEFAULT`) on subscriber/peer nodes **before** publishing nodes, then run `ALTER SUBSCRIPTION ... REFRESH PUBLICATION WITH (copy_data = false)`.
- In PostgreSQL 19.0, creating a logical slot dynamically elevates `effective_wal_level` from `replica` to `logical` without restarting the server (`wal_level | effective_wal_level` = `logical|logical`).

```sql
-- Execute additive DDL on peer (N2) first, refresh subscription, then apply on writer (N1)
ALTER TABLE specobj_ddl ADD extra TEXT DEFAULT 'v1';
ALTER SUBSCRIPTION sub_from_node1 REFRESH PUBLICATION WITH (copy_data = false);
```

### 3.6 `TRUNCATE` (`06_truncate.sql`)

| Scenario | Origin Node Behavior | Peer Apply Behavior | Sequence Impact (`RESTART IDENTITY`) |
| :--- | :--- | :--- | :--- |
| `TRUNCATE` on FK parent without `CASCADE` | Fails (`0A000`) | Not emitted | None |
| `TRUNCATE ... CASCADE` (all tables published) | Succeeds | Replicates (`0` rows) | Preserves sequences unless `RESTART IDENTITY` |
| `TRUNCATE ... RESTART IDENTITY` | Resets `OWNED BY` seq to `START WITH` | Emits `XLH_TRUNCATE_RESTART_SEQS`; resets peer seq to peer `START WITH` | Breaks stepped parity if peer `START WITH` drifted (`1` vs `2`) |
| `TRUNCATE ... CASCADE` with `UNLOGGED` FK child | Succeeds on `N1` | Halts `N2` apply worker (`0A000`) | Blocks queue until `UNLOGGED` child dropped |

```sql
-- Safe CASCADE truncate with aligned stepped sequence parity restoration
TRUNCATE specobj_p CASCADE;
-- If RESTART IDENTITY ran after START WITH drift, restore even parity on N2:
ALTER SEQUENCE specobj_s START WITH 2;
SELECT setval('specobj_s', 2, false);
```

### 3.7 Partitioned Tables (`07_partitioned_tables.sql`)

| Mode (`publish_via_partition_root`) | Routing Granularity | Asymmetric Partitions | Cross-Partition `UPDATE` | `ATTACH` / `DETACH PARTITION` |
| :--- | :--- | :--- | :--- | :--- |
| `false` (default) | Leaf partitions (`specobj_p1`, `specobj_p2`) | Fails (`42P01` if peer leaf missing) | Replicated as leaf `DELETE` + `INSERT` | Manual DDL + `REFRESH PUBLICATION` on every peer |
| `true` | Partitioned root (`specobj_d`) | Supported (`specobj_a`/`b` -> `specobj_x`) | Replicated cleanly as root `UPDATE` (`0:1` -> `k=2`) | Manual DDL on peers; root subscription stays intact |

**Bidirectional Constraint:** Set `publish_via_partition_root = true` symmetrically on both nodes (`N1` and `N2`) whenever partition layouts differ or cross-partition row movement occurs.
If one peer keeps `publish_via_partition_root = false`, reverse updates emit leaf relation names (`public.specobj_x`), raising `42P01`.

```sql
-- Enable root-level partition publishing for asymmetric layouts and row movement
ALTER PUBLICATION pub_birep SET (publish_via_partition_root = true);
```

### 3.8 Generated Columns (`08_generated_columns.sql`)

| Feature / Behavior | PG 17.11 | PG 18.6 | PG 19.0 |
| :--- | :--- | :--- | :--- |
| **`STORED` Cols (`publish_generated_columns = none`)** | Excluded (target uses local default/gen) | Excluded (default `none`) | Excluded (default `none`) |
| **`publish_generated_columns = stored`** | Syntax error (`42601`) | Supported (publishes `STORED` values) | Supported (publishes `STORED` values) |
| **`VIRTUAL` Generated Columns** | Syntax error (`42601`) | Supported locally; **never** published (`-1`) | Supported locally; **never** published (`-1`) |
| **`STORED` Published to `GENERATED ALWAYS` Target** | Not applicable | Apply halts (`55000`: incompatible generated column) | Apply halts (`55000`: incompatible generated column) |

**Rule:** Use `publish_generated_columns = stored` only when the target column is a regular writable column (`DEFAULT -1` or plain column).
Keep `publish_generated_columns = none` when both bidirectional peers define identical `GENERATED ALWAYS AS (...) STORED` expressions.

```sql
-- PG 18/19: publish STORED generated columns to a non-generated target column
ALTER PUBLICATION pub_pg18_birep SET (publish_generated_columns = stored);

-- Remediation on target if target column was erroneously declared GENERATED ALWAYS:
ALTER TABLE specobj_e ALTER t DROP EXPRESSION;
```

### 3.9 Views & Materialized Views (`09_views_materialized_views.sql`)

| Object Kind | Included in `FOR ALL TABLES` | Explicit `ALTER PUBLICATION ... ADD TABLE` | Data Refresh Behavior |
| :--- | :--- | :--- | :--- |
| Standard `VIEW` | No | Unsupported (not a table) | Evaluates live against replicated base tables |
| `MATERIALIZED VIEW` | No (`0` rows in `pg_publication_tables`) | Fails (`22023`: cannot add relation) | Stale on peer (`25:10`) until local `REFRESH` |

**Rule:** Replicate view and materialized view DDL manually to every node.
Schedule `REFRESH MATERIALIZED VIEW CONCURRENTLY` (requiring a `UNIQUE INDEX`) independently on each node.

```sql
-- Create unique index once per node to permit non-blocking local refreshes
CREATE UNIQUE INDEX specobj_i ON specobj_mv (g);
REFRESH MATERIALIZED VIEW CONCURRENTLY specobj_mv;
```

### 3.10 Roles & Extensions (`10_roles_extensions.sql`)

| Global / Extension Object | Replicated by `pgoutput` | Missing-Target Error (`SQLSTATE`) | Remediation Procedure |
| :--- | :--- | :--- | :--- |
| Cluster Roles (`pg_authid`), `OWNER TO`, `GRANT` | **No** (database-scoped) | `42704` (`role "..." does not exist`) | `pg_dumpall --globals-only` before table DDL |
| Extensions (`pg_trgm`, `pgcrypto`, etc.) | **No** | `42704` (`operator class "gin_trgm_ops" does not exist`) | `CREATE EXTENSION` on all nodes before indexes |

```bash
# Export cluster-wide roles and permissions from N1 and apply to N2 before schema sync
PGPASSWORD="${DB_ROOT_PASSWORD:-rootpass}" pg_dumpall -h 127.0.0.1 -p 15441 -U postgres --globals-only > globals.sql
PGPASSWORD="${DB_ROOT_PASSWORD:-rootpass}" psql -h 127.0.0.1 -p 15442 -U postgres -f globals.sql
```

---

## 4. Verbatim Observed Live Execution Matrix (`PASS=148 FAIL=0`)

All checks below executed against Docker stacks (`multi-db-docker-env` `4532db2`) on `2026-12-28` (`23:49:28Z`–`23:55:23Z`) with zero skipped probes and `1/1` post-cleanup publication parity (`accounts`).

### 4.1 Run Summary & Report Artifacts

| Stack | Engine Version | UTC Timestamp | Result | Post-Cleanup Pub Parity | Report Artifact (`env/multi-db-docker-env/reports/`) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `pg-birep` | PostgreSQL `17.11` | `2026-12-28T23:49:28Z` | `PASS=148 FAIL=0` | `1/1` | `test_pg_birep_special_objects_pg-birep_20261229_004928.md` |
| `pg18-birep` | PostgreSQL `18.6` | `2026-12-28T23:51:35Z` | `PASS=148 FAIL=0` | `1/1` | `test_pg_birep_special_objects_pg18-birep_20261229_005135.md` |
| `pg19-birep` | PostgreSQL `19.0` | `2026-12-28T23:54:09Z` | `PASS=148 FAIL=0` | `1/1` | `test_pg_birep_special_objects_pg19-birep_20261229_005409.md` |

### 4.2 Verbatim Observed `SQLSTATE` & Telemetry Matrix

| Module | Probe | PG 17.11 (`pg-birep`) | PG 18.6 (`pg18-birep`) | PG 19.0 (`pg19-birep`) |
| :--- | :--- | :--- | :--- | :--- |
| `01` | `SERIAL 23505` | `SQLSTATE=23505` \| `duplicate key value violates unique constraint "specobj_s1_pkey"` | `SQLSTATE=23505` \| `conflict detected on relation "public.specobj_s1": conflict=insert_exists` | `SQLSTATE=23505` \| `conflict detected on relation "public.specobj_s1": conflict=insert_exists` |
| `01` | `Seq+UUID sync` | `1,2,3,4\|4` | `1,2,3,4\|4` | `1,2,3,4\|4` |
| `01` | `FOR ALL SEQUENCES` | `lt19:42601` | `lt19:42601` | `pg19:true` (`snap=40`, `Snap-only -> 40`, `REFRESH -> 75`) |
| `02` | `Keyless UPD` | `SQLSTATE=55000` \| `cannot update table "specobj_nk" because it does not have a replica identity and publishes updates` | `SQLSTATE=55000` \| identical | `SQLSTATE=55000` \| identical |
| `02` | `Keyless DEL` | `SQLSTATE=55000` \| `cannot delete from table "specobj_nk" because it does not have a replica identity and publishes deletes` | `SQLSTATE=55000` \| identical | `SQLSTATE=55000` \| identical |
| `02` | `NOTHING UPD` | `SQLSTATE=55000` \| `cannot update table "specobj_no" because it does not have a replica identity and publishes updates` | `SQLSTATE=55000` \| identical | `SQLSTATE=55000` \| identical |
| `02` | `confl_* stats` | `0\|0\|1` | `7\|0\|1` | `8\|1\|1` |
| `03` | `N1 origin+eff` | `always:origin:1,origin:origin:1\|1` | `always:origin:1,origin:origin:1\|1` | `always:origin:1,origin:origin:1\|1` |
| `03` | `N2 replica+dup` | `always:replica:1,replica:replica:1\|2` | `always:replica:1,replica:replica:1\|2` | `always:replica:1,replica:replica:1\|2` |
| `03` | `N2/N1 guarded` | `1` / `1` | `1` / `1` | `1` / `1` |
| `04` | `N1` / `N2 LO+BYTEA` | `1\|4096\|true` / `0\|4096\|true` | `1\|4096\|true` / `0\|4096\|true` | `1\|4096\|true` / `0\|4096\|true` |
| `05` | `Mismatch halt` | `SQLSTATE=55000` \| `logical replication target relation "public.specobj_ddl" is missing replicated column: "extra"` | `SQLSTATE=55000` \| identical | `SQLSTATE=55000` \| identical |
| `05` | `wal_level` | `logical\|n/a` | `logical\|n/a` | `logical\|logical` |
| `06` | `e0` / `err` (`TRUNCATE`) | `SQLSTATE=0A000` \| `cannot truncate a table referenced in a foreign key constraint` | `SQLSTATE=0A000` \| identical | `SQLSTATE=0A000` \| identical |
| `06` | `r1` / `r2` / `hit` / `fix` | `1:false` / `2:false` / `1:false` / `2:false` | `1:false` / `2:false` / `1:false` / `2:false` | `1:false` / `2:false` / `1:false` / `2:false` |
| `07` | `mov` / `mvd` | `0:1` / `2:3` (zero apply errors; symmetric root pub) | `0:1` / `2:3` (zero apply errors) | `0:1` / `2:3` (zero apply errors) |
| `08` | `pg18` / `chk` / `app` | `17:42601,42601` / `4:-1:1` / `2` | `18:ok` / `4:-1:1` / `2` (`55000` `incompatible generated column: "t"`) | `18:ok` / `4:-1:1` / `2` (`55000` `incompatible generated column: "t"`) |
| `09` | `22023` / `stale` / `ref2` | `SQLSTATE=22023` \| `cannot add relation "specobj_mv" to publication` / `25:10` / `25` | `SQLSTATE=22023` \| identical / `25:10` / `25` | `SQLSTATE=22023` \| identical / `25:10` / `25` |
| `10` | `role` (`42704`) | `SQLSTATE=42704` \| `role "specobj_app_role" does not exist` | `SQLSTATE=42704` \| identical | `SQLSTATE=42704` \| identical |
| `10` | `gin` (`42704`) | `SQLSTATE=42704` \| `operator class "gin_trgm_ops" does not exist for access method "gin"` | `SQLSTATE=42704` \| identical | `SQLSTATE=42704` \| identical |

### 4.3 Verbatim Server & Apply-Worker Log Excerpts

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
