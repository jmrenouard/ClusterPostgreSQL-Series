# Guide : Synchroniser les objets spéciaux en réplication bidirectionnelle

Exécutez cette procédure pour synchroniser les objets spéciaux entre pairs bidirectionnels sous PostgreSQL 17, 18 et 19.

## Prérequis

- Exportez `DB_ROOT_PASSWORD="${PG_LAB_PASSWORD:-pg_poc_ephemeral}"` et démarrez une pile bidirectionnelle avec `make up-pg-birep` et `make setup-pg-birep`.
- Connectez-vous en superutilisateur avec `${DB_ROOT_PASSWORD:-rootpass}` sur `Node 1` et `Node 2`.
- Vérifiez que les deux souscriptions affichent `pid IS NOT NULL` dans `pg_stat_subscription`.

> [!WARNING]
> Arrêtez les écritures concurrentes sur les tables touchées avant de corriger les conflits.
> Des écritures non coordonnées provoquent des collisions `23505` et une divergence silencieuse.

## Procédure

### 1. Séquences (PG 17, 18 et 19)

1. Sur une séquence vide, configurez la parité avec `RESTART WITH`.
  Sur une séquence non vide, modifiez `INCREMENT BY 2` et alignez `setval()` au-dessus de `max(id)` :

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

2. Utilisez la copie brute de `last_value` uniquement pour les séquences passives (`increment_by = 1`).
  Pour les séquences décalées (`increment_by = 2`), maintenez la parité :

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

3. Sur PostgreSQL 19, utilisez `FOR ALL SEQUENCES` et `REFRESH SEQUENCES` uniquement pour une bascule unidirectionnelle :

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
> N'exécutez jamais `FOR ALL SEQUENCES` ou `REFRESH SEQUENCES` en mode bidirectionnel actif.
> La copie d'instantané écrase `last_value` et détruit la parité paire-impaire.

### 2. Clés primaires et `REPLICA IDENTITY`

1. Si une table n'a pas de clé primaire, ajoutez un index unique sur chaque nœud :

```sql
-- Add a deterministic unique index and bind REPLICA IDENTITY on both nodes
CREATE UNIQUE INDEX idx_items_code_u ON public.items (code);
ALTER TABLE public.items REPLICA IDENTITY USING INDEX idx_items_code_u;
```

2. Si aucune clé unique n'existe, activez `REPLICA IDENTITY FULL` sur chaque pair pour empêcher l'erreur `55000` :

```sql
-- Execute on both Node 1 and Node 2 for keyless tables
ALTER TABLE public.audit_events REPLICA IDENTITY FULL;
```

3. Lorsqu'une erreur `23505` ou `55000` bloque l'application, relevez les statistiques et sautez le LSN fautif :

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

1. Qualifiez chaque table avec son schéma dans les fonctions trigger pour protéger les workers d'application.
2. Ajoutez les gardes `session_replication_role` et `pg_trigger_depth()` lorsque le trigger utilise `ENABLE ALWAYS` :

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

3. Définissez explicitement le mode d'exécution du trigger sur les deux nœuds :

```sql
-- Standard mode fires only on origin; ALWAYS fires also during replica apply
ALTER TABLE public.orders ENABLE TRIGGER trg_orders_audit;
ALTER TABLE public.orders ENABLE REPLICA TRIGGER trg_orders_replica;
ALTER TABLE public.orders ENABLE ALWAYS TRIGGER trg_orders_always;
```

### 4. Objets volumineux (Large Objects)

1. Migrez les OID `lo` vers des colonnes `BYTEA` parce que `pgoutput` ignore `pg_largeobject` :

```sql
-- Execute on both nodes to add a replicated BYTEA column
ALTER TABLE public.documents ADD COLUMN payload BYTEA;

-- Migrate existing Large Object payloads on the authoritative node
UPDATE public.documents
SET payload = lo_get(blob_oid)
WHERE blob_oid IS NOT NULL AND payload IS NULL;
```

2. Si un client exige des OID, exportez et importez chaque objet manuellement entre pairs :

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

### 5. Changements DDL et schéma

1. Sur PostgreSQL 19, vérifiez `effective_wal_level` en ligne avant d'attacher un slot logique :

```sql
-- Verify online logical WAL activation on PostgreSQL 19
SHOW wal_level;
SHOW effective_wal_level;
```

2. Appliquez un DDL compatible (`ADD COLUMN`) d'abord sur chaque abonné, puis sur le publieur :

```sql
-- Step A: Execute on subscriber first, then on publisher
ALTER TABLE public.orders ADD COLUMN notes TEXT DEFAULT 'v1';

-- Step B: Refresh publication metadata without recopying existing rows
ALTER SUBSCRIPTION sub_from_node2 REFRESH PUBLICATION WITH (copy_data = false);
ALTER SUBSCRIPTION sub_from_node1 REFRESH PUBLICATION WITH (copy_data = false);
```

### 6. `TRUNCATE` et parité d'identité

1. Ajoutez toutes les tables liées par clé étrangère à la publication avant `TRUNCATE ... CASCADE` :

```sql
-- Verify all referenced child tables belong to the publication
SELECT pubname, schemaname, tablename
FROM pg_publication_tables
WHERE schemaname = 'public'
ORDER BY tablename;
```

2. Après `TRUNCATE ... RESTART IDENTITY`, restaurez le `START WITH` et la parité sur chaque nœud :

```sql
-- Execute on Node 1 (odd parity) and Node 2 (even parity) after RESTART IDENTITY
-- Node 1:
ALTER SEQUENCE public.orders_id_seq START WITH 1;
SELECT setval('public.orders_id_seq', 1, false);

-- Node 2:
ALTER SEQUENCE public.orders_id_seq START WITH 2;
SELECT setval('public.orders_id_seq', 2, false);
```

### 7. Tables partitionnées

1. Activez `publish_via_partition_root` sur les deux publications pour répliquer les mouvements inter-partitions :

```sql
-- Execute on both Node 1 and Node 2 (use pub_birep on PG 17, pub_pg18_birep on PG 18, pub_pg19_birep on PG 19)
ALTER PUBLICATION pub_birep SET (publish_via_partition_root = true);
```

2. Exécutez `ATTACH PARTITION` et `DETACH PARTITION` sur chaque nœud, puis rafraîchissez les souscriptions :

```sql
-- Run identical partition DDL on Node 1 and Node 2
CREATE TABLE public.events_2026_05 (LIKE public.events INCLUDING ALL);
ALTER TABLE public.events ATTACH PARTITION public.events_2026_05
  FOR VALUES FROM ('2026-05-01') TO ('2026-06-01');

-- Refresh subscriptions on Node 1 and Node 2 without copying data
ALTER SUBSCRIPTION sub_from_node2 REFRESH PUBLICATION WITH (copy_data = false);
ALTER SUBSCRIPTION sub_from_node1 REFRESH PUBLICATION WITH (copy_data = false);
```

### 8. Colonnes générées (PG 17, 18 et 19)

1. Sur PostgreSQL 18 et 19, publiez les colonnes `STORED` vers des colonnes cibles ordinaires :

```sql
-- Publisher (use pub_pg18_birep on PG 18 or pub_pg19_birep on PG 19; PG 17 uses pub_birep)
ALTER PUBLICATION pub_pg18_birep SET (publish_generated_columns = stored);

-- Subscriber: convert a generated column to a regular column to fix SQLSTATE 55000
ALTER TABLE public.invoices ALTER COLUMN total DROP EXPRESSION;
ALTER SUBSCRIPTION sub_from_node2 DISABLE;
ALTER SUBSCRIPTION sub_from_node2 ENABLE;
```

> [!NOTE]
> PostgreSQL 17 ignore les colonnes `STORED` à la publication.
> PostgreSQL 18 et 19 ne publient jamais les colonnes `VIRTUAL`.

### 9. Vues et vues matérialisées

1. Exécutez `CREATE OR REPLACE VIEW` sur chaque pair parce que le DDL ne réplique pas.
2. Créez un index unique par vue matérialisée et échelonnez `REFRESH MATERIALIZED VIEW CONCURRENTLY` :

```sql
-- Execute per node after base table replication converges
CREATE UNIQUE INDEX IF NOT EXISTS idx_mv_summary_pk ON public.mv_summary (group_key);
REFRESH MATERIALIZED VIEW CONCURRENTLY public.mv_summary;
```

### 10. Rôles et extensions

1. Synchronisez les rôles globaux avec `pg_dumpall --globals-only` avant `OWNER TO` ou `GRANT` :

```bash
# Export global roles from Node 1 and apply on Node 2
PGPASSWORD="${DB_ROOT_PASSWORD:-rootpass}" pg_dumpall -h 127.0.0.1 -p 15441 -U postgres --globals-only > /tmp/globals.sql
PGPASSWORD="${DB_ROOT_PASSWORD:-rootpass}" psql -h 127.0.0.1 -p 15442 -U postgres -f /tmp/globals.sql
```

2. Installez les extensions requises sur les deux nœuds avant de créer les tables dépendantes :

```sql
-- Execute on both Node 1 and Node 2 before creating GIN trigram indexes
CREATE EXTENSION IF NOT EXISTS pg_trgm;
```

## Validation

1. Vérifiez que chaque worker d'application tourne sans état de synchronisation en attente :

```sql
-- Run on both Node 1 and Node 2
SELECT subname, pid, received_lsn, latest_end_lsn
FROM pg_stat_subscription;

SELECT srrelid::regclass, srsubstate
FROM pg_subscription_rel
WHERE srsubstate <> 'r';
```

2. Exécutez la suite des objets spéciaux et les tests unitaires documentaires :

```bash
make test-pg-birep-special-objects
make test
```

## Retour arrière

1. Supprimez les objets de bascule temporaires pour rétablir la réplication initiale :

```sql
-- Drop temporary cutover objects if created
DROP SUBSCRIPTION IF EXISTS sub_seq_cutover;
DROP PUBLICATION IF EXISTS pub_seq_cutover;
```

2. Réinitialisez la pile bidirectionnelle si des objets de test persistent :

```bash
make down-pg-birep
make down-pg18-birep
make down-pg19-birep
```

## Référence et explications

- Consultez les matrices SQLSTATE dans [Index Référence](../03-reference/index.md).
- Lisez l'analyse des conflits dans [Index Explications](../04-explications/index.md).
