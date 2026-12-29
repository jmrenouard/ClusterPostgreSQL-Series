# Tutorial 03: Native Bidirectional Logical Replication (PG 17, 18, and 19)

Configure active-active native logical replication (`origin = none`) across PostgreSQL 17, 18, and 19 using bare-metal SQL or Docker PoC stacks.

```mermaid
flowchart LR
    A["1. Configure TLS & GUC"] --> B["2. Create Symmetric Schema"]
    B --> C["3. Create Publications"]
    C --> D["4. Subscribe (origin=none)"]
    D --> E["5. Verify & Test HAProxy"]
    E --> F["6. Clean Up Stack"]
```

## Prerequisites

- **Bare-metal track**: Two hosts (`pg-node1` and `pg-node2`) running PostgreSQL `17`, `18`, or `19` with port `5432` reachable.
- **TLS certificates**: A shared CA and per-node server keypair at `/var/lib/postgresql/ssl/{ca-cert.pem,server.crt,server.key}` with `0600` permissions on `server.key`.
- **Docker PoC track**: Docker Engine, Compose v2, `git`, GNU `make`, and free localhost ports ([Compose Stacks Guide](../../../stacks/README.md)).

## Step 1: Network, TLS (`verify-ca`), and Version Parameters

Configure `postgresql.conf` on both `pg-node1` and `pg-node2` for logical decoding, commit timestamps, and TLS transport.

| Version | WAL Mode | Asynchronous I/O Parameters | Docker PoC Stack |
| :--- | :--- | :--- | :--- |
| **PostgreSQL 17** | `wal_level = logical` | Synchronous buffered I/O (`effective_io_concurrency = 16`) | `pg-birep` (`15440`–`15442`) |
| **PostgreSQL 18** | `wal_level = logical` | `io_method = worker`, `io_workers = 4` | `pg18-birep` (`15540`–`15542`) |
| **PostgreSQL 19** | `wal_level = logical` (or dynamic `effective_wal_level`) | `io_method = worker`, `io_min_workers = 2`, `io_max_workers = 4` | `pg19-birep` (`15640`–`15642`) |

Add the shared replication and TLS directives to `postgresql.conf` on both nodes:

```ini
# Shared settings for PG 17, 18, and 19
listen_addresses = '*'
wal_level = logical
track_commit_timestamp = on
max_wal_senders = 10
max_replication_slots = 10
max_worker_processes = 16
max_logical_replication_workers = 8
max_parallel_apply_workers_per_subscription = 4
wal_keep_size = 256MB
ssl = on
ssl_ca_file = '/var/lib/postgresql/ssl/ca-cert.pem'
ssl_cert_file = '/var/lib/postgresql/ssl/server.crt'
ssl_key_file = '/var/lib/postgresql/ssl/server.key'

# Uncomment for PG 18 only
# io_method = worker
# io_workers = 4

# Uncomment for PG 19 only
# io_method = worker
# io_min_workers = 2
# io_max_workers = 4
```

On PG 19, `wal_level = replica` activates logical decoding automatically (`effective_wal_level = 'logical'`) when you create the first logical slot.

Allow encrypted replication and database connections from both peers in `pg_hba.conf`:

```text
# TYPE  DATABASE        USER            ADDRESS                 METHOD
hostssl labdb           postgres        pg-node1                scram-sha-256
hostssl labdb           postgres        pg-node2                scram-sha-256
```

Restart PostgreSQL on bare-metal hosts, or launch a Docker PoC stack from the repository root:

```bash
make init-env
cp .env.example .env
export DB_ROOT_PASSWORD="${PG_LAB_PASSWORD:-pg_poc_ephemeral}"
make up-pg-birep      # PG 17 (or use make up-pg18-birep / make up-pg19-birep)
```

Verify the active parameters on Node 1:

```sql
-- Check WAL level, commit timestamps, and TLS state on Node 1
SHOW wal_level;
SHOW track_commit_timestamp;
SHOW ssl;
```

**Expected Output:** `wal_level` returns `logical`, `track_commit_timestamp` returns `on`, and `ssl` returns `on`.

## Step 2: Create a Symmetric Conflict-Free Schema

Uncoordinated `SERIAL` or `IDENTITY` columns generate identical primary keys on both nodes and trigger `SQLSTATE 23505` collisions.

Create Option A (`accounts`) on all versions because Step 5 verification queries target `accounts`. Option B (`orders_u7`) is an optional PostgreSQL 18 and 19 addition.

### Option A: Stepped Sequences (PG 17, 18, and 19)

Run this DDL on **Node 1** (`START WITH 1` produces odd values `1, 3, 5`):

```sql
-- Execute on Node 1: odd-numbered primary key sequence
CREATE SEQUENCE IF NOT EXISTS accounts_id_seq INCREMENT BY 2 START WITH 1;
CREATE TABLE IF NOT EXISTS accounts (
    id BIGINT PRIMARY KEY DEFAULT nextval('accounts_id_seq'),
    owner TEXT NOT NULL,
    email TEXT UNIQUE,
    balance NUMERIC(14,2) NOT NULL DEFAULT 0,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER SEQUENCE accounts_id_seq OWNED BY accounts.id;
```

Run this DDL on **Node 2** (`START WITH 2` produces even values `2, 4, 6`):

```sql
-- Execute on Node 2: even-numbered primary key sequence
CREATE SEQUENCE IF NOT EXISTS accounts_id_seq INCREMENT BY 2 START WITH 2;
CREATE TABLE IF NOT EXISTS accounts (
    id BIGINT PRIMARY KEY DEFAULT nextval('accounts_id_seq'),
    owner TEXT NOT NULL,
    email TEXT UNIQUE,
    balance NUMERIC(14,2) NOT NULL DEFAULT 0,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER SEQUENCE accounts_id_seq OWNED BY accounts.id;
```

### Option B: Native `uuidv7()` Keys (Optional, PG 18 and PG 19)

Run identical DDL on **both Node 1 and Node 2** when using PostgreSQL 18 or 19:

```sql
-- Execute on both Node 1 and Node 2 (PG 18 and PG 19 only)
CREATE TABLE IF NOT EXISTS orders_u7 (
    id UUID PRIMARY KEY DEFAULT uuidv7(),
    source_node TEXT NOT NULL,
    payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
```

For the Docker PoC workflow, run one setup command to provision the stepped `accounts` schema and replication links automatically:

```bash
make setup-pg-birep   # Or use make setup-pg18-birep / make setup-pg19-birep
```

**Expected Output:** `\d accounts` matches on both nodes, and `make setup-pg-birep` prints `[OK] Subscription ... streaming` for both directions.

## Step 3: Create Symmetric Publications

Create a publication on **both Node 1 and Node 2** when running the bare-metal SQL track:

```sql
-- Execute on both Node 1 and Node 2 (PG 17, 18, and 19)
CREATE PUBLICATION pub_birep FOR ALL TABLES;
```

On PG 18 and PG 19, `publish_generated_columns` defaults to `none`. Add `WITH (publish_generated_columns = stored)` only when replicating stored generated columns to regular target columns.

On PG 19, `CREATE PUBLICATION ... FOR ALL SEQUENCES` supports unidirectional snapshot cutovers, not active-active stepped sequences. Syncing sequence state bidirectionally overwrites `last_value` and breaks odd/even parity.

**Expected Output:** `SELECT pubname, puballtables FROM pg_publication` lists `pub_birep` with `puballtables = t` on both nodes.

## Step 4: Create Bidirectional Subscriptions (`origin = none`)

Create mutual subscriptions with `origin = none` to prevent infinite replication loops. Use `copy_data = true` on empty or single-seeded peers, and `copy_data = false` when both nodes hold identical pre-loaded rows.

Run on **Node 1** (replace `${PG_LAB_PASSWORD:-pg_poc_ephemeral}` with your exported password):

```sql
-- Execute on Node 1: subscribe to Node 2 over TLS verify-ca
CREATE SUBSCRIPTION sub_from_node2
    CONNECTION 'host=pg-node2 port=5432 dbname=labdb user=postgres password=${PG_LAB_PASSWORD:-pg_poc_ephemeral} sslmode=verify-ca sslrootcert=/var/lib/postgresql/ssl/ca-cert.pem'
    PUBLICATION pub_birep
    WITH (origin = none, copy_data = true);
```

Run on **Node 2**:

```sql
-- Execute on Node 2: subscribe to Node 1 over TLS verify-ca
CREATE SUBSCRIPTION sub_from_node1
    CONNECTION 'host=pg-node1 port=5432 dbname=labdb user=postgres password=${PG_LAB_PASSWORD:-pg_poc_ephemeral} sslmode=verify-ca sslrootcert=/var/lib/postgresql/ssl/ca-cert.pem'
    PUBLICATION pub_birep
    WITH (origin = none, copy_data = true);
```

**Expected Output:** `SELECT subname, subenabled, suborigin FROM pg_subscription` shows `subenabled = t` and `suborigin = none` on both nodes.

## Step 5: Verify Convergence, Bidirectional Writes, and HAProxy Routing

Inspect replication senders, apply workers, table sync states, and TLS connections on **both nodes**:

```sql
-- Run on Node 1 and Node 2 to verify streaming state
SELECT application_name, state, sent_lsn, replay_lsn FROM pg_stat_replication;
SELECT subname, pid, received_lsn, latest_end_lsn FROM pg_stat_subscription;
SELECT srrelid::regclass AS table_name, srsubstate FROM pg_subscription_rel;
SELECT count(*) AS tls_senders
FROM pg_stat_ssl s
JOIN pg_stat_replication r ON s.pid = r.pid
WHERE s.ssl;
```

Test concurrent writes from both peers:

```sql
-- Run on Node 1
INSERT INTO accounts (owner, email, balance) VALUES ('alice_n1', 'alice@lab', 500.00);

-- Run on Node 2
INSERT INTO accounts (owner, email, balance) VALUES ('bob_n2', 'bob@lab', 750.00);
```

Check convergence on **both nodes**:

```sql
-- Verify odd/even IDs and converged rows on both nodes
SELECT id, owner, balance FROM accounts ORDER BY id;
```

In the Docker PoC lab, run the functional suite and check HAProxy active-active round-robin routing:

```bash
make test-pg-birep    # Or use make test-pg18-birep / make test-pg19-birep
for i in 1 2 3 4; do
  PGPASSWORD="${DB_ROOT_PASSWORD:-rootpass}" psql -h 127.0.0.1 -p 15440 -U postgres -d labdb -tAc "SELECT inet_server_addr();"
done
```

For PG 18 and PG 19, replace port `15440` with `15540` (`pg18-birep`) or `15640` (`pg19-birep`). HAProxy stats dashboards listen on ports `15449`, `15549`, and `15649`.

**Expected Output:** Every `pg_subscription_rel` row shows `srsubstate = 'r'`, and `accounts` holds both `alice_n1` and `bob_n2` on both nodes. HAProxy alternates across two backend IPs, and `make test-pg-birep` exits with `0`.

## Step 6: Clean Up

On bare-metal nodes, drop the subscriptions, publications, and test tables on both peers:

```sql
-- Execute on Node 1 (drop sub_from_node1 on Node 2)
DROP SUBSCRIPTION IF EXISTS sub_from_node2;
DROP PUBLICATION IF EXISTS pub_birep;
DROP TABLE IF EXISTS accounts, orders_u7;
```

In the Docker PoC lab, stop the active stack and remove its volumes:

```bash
make down-pg-birep    # Or use make down-pg18-birep / make down-pg19-birep
```

**Expected Output:** All `birep` containers and named volumes are removed cleanly.

Continue to [How-To Guide 01: Run Topology Benchmarks](../02-how-to-guides/01-run-topology-benchmarks.md), [PG 18 Study](../12_postgresql_18_clustering_and_benchmarks.md), or [PG 19 Study](../15_postgresql_19_clustering_and_benchmarks.md).
