# How-To: Synchronize Special Objects in Bidirectional Replication

Use this procedure to synchronize and repair special PostgreSQL objects across bidirectional logical peers on PostgreSQL 17, 18, and 19.

## Prerequisites

- Export `DB_ROOT_PASSWORD="${PG_LAB_PASSWORD:-pg_poc_ephemeral}"` and start a bidirectional stack via `make up-pg-birep` and `make setup-pg-birep`.
- Connect as a superuser with `${DB_ROOT_PASSWORD:-rootpass}` on both `Node 1` and `Node 2`.
- Verify that both subscriptions show `pid IS NOT NULL` in `pg_stat_subscription`.

> [!WARNING]
> Stop concurrent writes on affected tables before you repair conflicts or alter replication objects.
> Uncoordinated writes cause `23505` collisions and silent data divergence.

## Procedure

### 1. Sequences (PG 17, 18, and 19)

1. On empty sequences, set stepped parity with `RESTART WITH`.
  For populated sequences, set `INCREMENT BY 2` and align `setval()` above `max(id)`:

```sql
-- Empty sequences on Node 1 (odd) and Node 2 (even)
-- Node 1:
ALTER SEQUENCE public.app_id_seq INCREMENT BY 2 START WITH 1 RESTART WITH 1;
-- Node 2:
ALTER SEQUENCE public.app_id_seq INCREMENT BY 2 START WITH 2 RESTART WITH 2;

-- Populated sequences: set INCREMENT BY 2 and align setval() parity above max(id)
-- Node 1 (odd, START WITH 1):
ALTER SEQUENCE public.app_id_seq INCREMENT BY 2 START WITH 1;
SELECT setval('public.app_id_seq', (SELECT ((COALESCE(max(id), 0) + 1) / 2) * 2 + 1 FROM public.app), false);
-- Node 2 (even, START WITH 2):
ALTER SEQUENCE public.app_id_seq INCREMENT BY 2 START WITH 2;
SELECT setval('public.app_id_seq', (SELECT (COALESCE(max(id), 0) / 2) * 2 + 2 FROM public.app), false);
```

2. Use verbatim `last_value` sync only for passive or cutover sequences (`increment_by = 1`).
  Use odd-even parity formulas for stepped peers (`increment_by = 2`):

```sql
-- Passive or cutover sequences (increment_by = 1): verbatim last_value sync
SELECT format(
  'SELECT setval(%L, %s, %s);',
  schemaname || '.' || sequencename,
  COALESCE(last_value, start_value),
  COALESCE(last_value IS NOT NULL, false)
)
FROM pg_sequences
WHERE schemaname = 'public' AND increment_by = 1;

-- Stepped sequences (increment_by = 2): preserve odd parity on Node 1 or even parity on Node 2
SELECT format(
  'SELECT setval(%L, %s, false);',
  schemaname || '.' || sequencename,
  CASE WHEN start_value % 2 = 1
    THEN ((COALESCE(last_value, 0) + 1) / 2) * 2 + 1
    ELSE (COALESCE(last_value, 0) / 2) * 2 + 2
  END
)
FROM pg_sequences
WHERE schemaname = 'public' AND increment_by = 2;
```

3. For PostgreSQL 19 unidirectional cutover only, publish all sequences and refresh once on the target:

```sql
-- Execute on PostgreSQL 19 source node only (unidirectional cutover)
CREATE PUBLICATION pub_seq_cutover FOR ALL SEQUENCES;

-- Execute on PostgreSQL 19 target node during cutover
-- Replace <DB_ROOT_PASSWORD> with your exported DB_ROOT_PASSWORD before running
CREATE SUBSCRIPTION sub_seq_cutover
  CONNECTION 'host=pg19_birep_node1 port=5432 dbname=labdb user=postgres password=<DB_ROOT_PASSWORD> sslmode=verify-ca sslrootcert=/var/lib/postgresql/ssl/ca-cert.pem'
  PUBLICATION pub_seq_cutover
  WITH (origin = none);
ALTER SUBSCRIPTION sub_seq_cutover REFRESH SEQUENCES;
```

> [!CAUTION]
> Never run `FOR ALL SEQUENCES` or `REFRESH SEQUENCES` bidirectionally between active writers.
> Snapshot sync overwrites peer `last_value` and breaks odd-even parity.

### 2. Primary Keys and `REPLICA IDENTITY`

1. If a table lacks a primary key, add a surrogate primary key or unique index on every node:

```sql
-- Add a deterministic unique index and bind REPLICA IDENTITY on both nodes
CREATE UNIQUE INDEX idx_items_code_u ON public.items (code);
ALTER TABLE public.items REPLICA IDENTITY USING INDEX idx_items_code_u;
```

2. If no unique key is possible, set `REPLICA IDENTITY FULL` on both peers to prevent `55000` errors:

```sql
-- Execute on both Node 1 and Node 2 for keyless tables
ALTER TABLE public.audit_events REPLICA IDENTITY FULL;
```

3. When a `23505` or `55000` conflict halts apply, inspect statistics and skip the blocked LSN:

```sql
-- Inspect conflict counters (PG 17/18/19) and read remote_lsn from server logs
SELECT subname, apply_error_count, sync_error_count
FROM pg_stat_subscription_stats;

-- Execute on the halted subscriber using the exact remote_lsn from PostgreSQL logs
ALTER SUBSCRIPTION sub_from_node2 DISABLE;
ALTER SUBSCRIPTION sub_from_node2 SKIP (lsn = '0/1A2B3C4');
ALTER SUBSCRIPTION sub_from_node2 ENABLE;
```

### 3. Triggers

1. Schema-qualify every table inside trigger functions so search path changes do not break apply workers.
2. Add `session_replication_role` and `pg_trigger_depth()` guards when triggers use `ENABLE ALWAYS`:

```sql
-- Execute on both Node 1 and Node 2
CREATE OR REPLACE FUNCTION public.fn_audit_insert()
RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
  -- Fire only for local origin transactions at top trigger depth
  IF current_setting('session_replication_role') = 'origin'
     AND pg_trigger_depth() = 1 THEN
    INSERT INTO public.audit_log (row_id) VALUES (NEW.id);
  END IF;
  RETURN NEW;
END;
$$;
```

3. Set the trigger execution mode explicitly across both nodes:

```sql
-- Standard mode fires only on origin; ALWAYS fires also during replica apply
ALTER TABLE public.orders ENABLE TRIGGER trg_orders_audit;
ALTER TABLE public.orders ENABLE REPLICA TRIGGER trg_orders_replica;
ALTER TABLE public.orders ENABLE ALWAYS TRIGGER trg_orders_always;
```

### 4. Large Objects

1. Migrate `lo` OIDs to TOASTed `BYTEA` columns because `pgoutput` skips `pg_largeobject`:

```sql
-- Execute on both nodes to add a replicated BYTEA column
ALTER TABLE public.documents ADD COLUMN payload BYTEA;

-- Migrate existing Large Object payloads on the authoritative node
UPDATE public.documents
SET payload = lo_get(blob_oid)
WHERE blob_oid IS NOT NULL AND payload IS NULL;
```

2. If legacy code still uses OIDs, export and import blobs manually between peers:

```sql
-- Export on Node 1
SELECT lo_export(99101, '/tmp/blob_99101.bin');
```

```bash
# Copy the exported blob between Docker containers before lo_import
docker cp pg_birep_node1:/tmp/blob_99101.bin /tmp/blob_99101.bin
docker cp /tmp/blob_99101.bin pg_birep_node2:/tmp/blob_99101.bin
```

```sql
-- Import with the same OID on Node 2
SELECT lo_import('/tmp/blob_99101.bin', 99101);
```

### 5. DDL and Schema Changes

1. On PostgreSQL 19, check `effective_wal_level` online before you attach new logical slots:

```sql
-- Verify online logical WAL activation on PostgreSQL 19
SHOW wal_level;
SHOW effective_wal_level;
```

2. Apply compatible DDL (`ADD COLUMN`) on every subscriber first, then on the publisher:

```sql
-- Step A: Execute on subscriber first, then on publisher
ALTER TABLE public.orders ADD COLUMN notes TEXT DEFAULT 'v1';

-- Step B: Refresh publication metadata without recopying existing rows
ALTER SUBSCRIPTION sub_from_node2 REFRESH PUBLICATION WITH (copy_data = false);
ALTER SUBSCRIPTION sub_from_node1 REFRESH PUBLICATION WITH (copy_data = false);
```

### 6. `TRUNCATE` and Identity Parity

1. Include every foreign-key linked table in the publication before you run `TRUNCATE ... CASCADE`:

```sql
-- Verify all referenced child tables belong to the publication
SELECT pubname, schemaname, tablename
FROM pg_publication_tables
WHERE schemaname = 'public'
ORDER BY tablename;
```

2. After `TRUNCATE ... RESTART IDENTITY`, restore each node sequence `START WITH` value and parity:

```sql
-- Execute on Node 1 (odd parity) and Node 2 (even parity) after RESTART IDENTITY
-- Node 1:
ALTER SEQUENCE public.orders_id_seq START WITH 1;
SELECT setval('public.orders_id_seq', 1, false);

-- Node 2:
ALTER SEQUENCE public.orders_id_seq START WITH 2;
SELECT setval('public.orders_id_seq', 2, false);
```

### 7. Partitioned Tables

1. Enable `publish_via_partition_root` on both publications so cross-partition updates and custom layouts replicate:

```sql
-- Execute on both Node 1 and Node 2 (use pub_birep on PG 17, pub_pg18_birep on PG 18, pub_pg19_birep on PG 19)
ALTER PUBLICATION pub_birep SET (publish_via_partition_root = true);
```

2. Execute `ATTACH PARTITION` and `DETACH PARTITION` manually on both peers, then refresh subscriptions:

```sql
-- Run identical partition DDL on Node 1 and Node 2
CREATE TABLE public.events_2026_05 (LIKE public.events INCLUDING ALL);
ALTER TABLE public.events ATTACH PARTITION public.events_2026_05
  FOR VALUES FROM ('2026-05-01') TO ('2026-06-01');

-- Refresh subscriptions on Node 1 and Node 2 without copying data
ALTER SUBSCRIPTION sub_from_node2 REFRESH PUBLICATION WITH (copy_data = false);
ALTER SUBSCRIPTION sub_from_node1 REFRESH PUBLICATION WITH (copy_data = false);
```

### 8. Generated Columns (PG 17, 18, and 19)

1. On PostgreSQL 18 and 19, publish `STORED` generated columns only to non-generated target columns:

```sql
-- Publisher (use pub_pg18_birep on PG 18 or pub_pg19_birep on PG 19; PG 17 uses pub_birep)
ALTER PUBLICATION pub_pg18_birep SET (publish_generated_columns = stored);

-- Subscriber: convert a generated column to a regular column to fix SQLSTATE 55000
ALTER TABLE public.invoices ALTER COLUMN total DROP EXPRESSION;
ALTER SUBSCRIPTION sub_from_node2 DISABLE;
ALTER SUBSCRIPTION sub_from_node2 ENABLE;
```

> [!NOTE]
> PostgreSQL 17 ignores `STORED` generated columns during publish.
> PostgreSQL 18 and 19 never publish `VIRTUAL` generated columns.

### 9. Views and Materialized Views

1. Execute `CREATE OR REPLACE VIEW` identically on every peer because DDL does not replicate.
2. Create a unique index on each materialized view and stagger concurrent refreshes per node:

```sql
-- Execute per node after base table replication converges
CREATE UNIQUE INDEX IF NOT EXISTS idx_mv_summary_pk ON public.mv_summary (group_key);
REFRESH MATERIALIZED VIEW CONCURRENTLY public.mv_summary;
```

### 10. Roles and Extensions

1. Synchronize cluster-wide roles with `pg_dumpall --globals-only` before you run `OWNER TO` or `GRANT`:

```bash
# Export global roles from Node 1 and apply on Node 2
PGPASSWORD="${DB_ROOT_PASSWORD:-rootpass}" pg_dumpall -h 127.0.0.1 -p 15441 -U postgres --globals-only > /tmp/globals.sql
PGPASSWORD="${DB_ROOT_PASSWORD:-rootpass}" psql -h 127.0.0.1 -p 15442 -U postgres -f /tmp/globals.sql
```

2. Install required extensions on both nodes before you create dependent tables or indexes:

```sql
-- Execute on both Node 1 and Node 2 before creating GIN trigram indexes
CREATE EXTENSION IF NOT EXISTS pg_trgm;
```

## Validation

1. Confirm that both apply workers run with zero incomplete table sync states:

```sql
-- Run on both Node 1 and Node 2
SELECT subname, pid, received_lsn, latest_end_lsn
FROM pg_stat_subscription;

SELECT srrelid::regclass, srsubstate
FROM pg_subscription_rel
WHERE srsubstate <> 'r';
```

2. Execute the live special-object suite and documentation unit tests:

```bash
make test-pg-birep-special-objects
make test
```

## Rollback

1. Remove temporary `setval()` or `SKIP` test publications and restore `accounts` replication state:

```sql
-- Drop temporary cutover objects if created
DROP SUBSCRIPTION IF EXISTS sub_seq_cutover;
DROP PUBLICATION IF EXISTS pub_seq_cutover;
```

2. Reset the bidirectional lab stack cleanly when test artifacts remain:

```bash
make down-pg-birep
make down-pg18-birep
make down-pg19-birep
```

## Related Reference and Analysis

- Inspect full SQLSTATE matrices in [Reference Index](../03-reference/index.md).
- Read conflict theory and CAP analysis in [Explanation Index](../04-explanation/index.md).
