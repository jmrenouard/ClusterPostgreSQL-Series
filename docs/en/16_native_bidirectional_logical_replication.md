# 16 - Native Bidirectional Logical Replication Architecture (PG 17, 18, 19)

**Series:** PostgreSQL Multi-Master & Active-Active Architectures  
**Author:** Jean-Marie Renouard (`jmrenouard`) - [LightPath](https://www.lightpath.fr)  
**Copyright:** Copyright (c) 2026 Jean-Marie Renouard  
**License:** MIT License  
**Links:** [Version française](../fr/16_replication_logique_bidirectionnelle_native.md) | [Ch. 08 - Limits & Failure Modes](08_limits_and_failure_modes.md) | [Ch. 15 - PG 19 Clustering](15_postgresql_19_clustering_and_benchmarks.md) | [Tutorial 03](01-tutorials/03-native-bidirectional-replication-pg17-19.md) | [Reference 01](03-reference/01-bidirectional-special-objects-catalog.md) | [How-To 03](02-how-to-guides/03-sync-bidirectional-special-objects.md)

---

## 1. Core Architecture & Internal Mechanics

Native bidirectional logical replication connects two or more writable PostgreSQL primaries using core `pgoutput` publications and subscriptions.
Every node publishes its local writes and subscribes to peer streams with `WITH (origin = none)`.
Without third-party extensions, this `AP / PA-EL` mesh delivers local-disk commit latency across WAN links.
Because PostgreSQL core provides no automatic conflict resolution, the architecture targets strictly disjoint keyspaces or append-only `uuidv7()` workloads.

```mermaid
flowchart LR
    C["Application Clients"] -->|"TCP Round-Robin"| HAP["HAProxy LB"]
    HAP -->|"Local Commit origin=NULL"| N1["Primary N1<br/>pgoutput + wal_level=logical"]
    HAP -->|"Local Commit origin=NULL"| N2["Primary N2<br/>pgoutput + wal_level=logical"]
    N1 -->|"Stream origin=none<br/>Apply role=replica"| N2
    N2 -->|"Stream origin=none<br/>Apply role=replica"| N1
```

### 1.1 WAL Decoding, `pg_replication_origin` & Loop Prevention

Every peer relies on four internal mechanisms inside PostgreSQL core:

- **Logical WAL Decoding (`pgoutput`):** Setting `wal_level = logical` adds row-level identity metadata to WAL records.
  In PG 19, `effective_wal_level` promotes online from `replica` to `logical` when a logical slot appears, avoiding a restart.
- **Replication Origins (`pg_replication_origin`):** Local client transactions execute with `replorigin_session_origin = NULL`.
  Apply workers create a named origin per subscription (`pg_<suboid>`) and tag every applied tuple with that remote origin.
- **Loop Filtering (`origin = none`):** The `pgoutput` plugin checks each decoded WAL record's origin ID.
  When `origin = none` is active on a subscription, the publisher drops any change carrying a non-null origin, stopping `N1 -> N2 -> N1` infinite loops.
- **Apply Worker Execution Context:** The logical apply worker runs with `session_replication_role = 'replica'` and retains the remote `replorigin_session_origin` inside the transaction.
  Standard `ENABLE TRIGGER` triggers skip remote apply, whereas `ENABLE ALWAYS` and `ENABLE REPLICA` triggers fire with the remote origin attached.

### 1.2 Essential GUCs & Bootstrap Modes

Production bidirectional nodes require `track_commit_timestamp = on` for conflict diagnostics and explicit worker sizing (`max_logical_replication_workers`, `max_replication_slots`, `max_wal_senders`).
Set `max_slot_wal_keep_size` to cap WAL retention when a peer stays offline.

```sql
-- Verify bidirectional node readiness and active replication origins
SELECT current_setting('wal_level') AS wal_level,
       current_setting('track_commit_timestamp') AS commit_ts;
SELECT subname, subenabled, suborigin
FROM pg_subscription
ORDER BY subname;
```

Two bootstrap strategies govern initial subscription creation:

- **Empty Schema (`copy_data = true`):** Run DDL identically on both empty nodes first, then create both subscriptions with `origin = none, copy_data = true`.
  Initial table synchronization snapshots zero rows cleanly and transitions `pg_subscription_rel.srsubstate` to `r` (`ready`).
- **Pre-Populated Phased Bootstrap (`copy_data = false`):** Dump and restore one baseline snapshot into the second node, or align via physical `pg_basebackup` plus a logical slot LSN.
  Then enable subscriptions with `copy_data = false` to avoid double-copy `SQLSTATE 23505` collisions.

### 1.3 Commit Latency & Visibility Model

Local writes commit after a local WAL flush ($L_{\text{disk}}$), while peer visibility lag ($L_{\text{vis}}$) depends on asynchronous decode, network RTT, and apply flush:

$$
L_{\text{commit}} \approx L_{\text{disk}}, \qquad L_{\text{vis}} \approx t_{\text{decode}} + \frac{\text{RTT}}{2} + t_{\text{apply}}
$$

In LAN tests (`T15`), median visibility lag $L_{\text{vis}}$ stays at `0.79–0.85 ms` across PG 17, 18, and 19.

---

## 2. Version-by-Version Comparison: PostgreSQL 17 vs 18 vs 19

| Capability / Behavior | PostgreSQL 17 (`17.11`) | PostgreSQL 18 (`18.6`) | PostgreSQL 19 (`19.0`) |
| :--- | :--- | :--- | :--- |
| **`wal_level` Activation** | Restart required (`replica -> logical`) | Restart required (`replica -> logical`) | **Online `effective_wal_level` promotion** (no restart) |
| **Failover Slots & `REPLICA IDENTITY`** | `failover = true` slots; `DEFAULT/INDEX/FULL/NOTHING` | Inherited (`failover = true` slots) | Inherited (`failover = true` slots) |
| **Conflict Stats (`pg_stat_subscription_stats`)** | `0` `confl_*` (`apply_error_count`, `sync_error_count` only) | **7 `confl_*` counters** (`0` `sync_seq_error_count`) | **8 `confl_*` counters + `sync_seq_error_count`** (`9` total) |
| **Conflict Log Format** | Standard error context (`duplicate key`) | **Structured log (`conflict=insert_exists`, etc.)** | Structured conflict log + sequence sync errors |
| **Generated Columns** | `STORED` not published (`none` only) | **`publish_generated_columns = none \| stored`**; `VIRTUAL` never published | Same (`STORED` optional; `VIRTUAL` local-only) |
| **Primary Key Generation** | Stepped `INCREMENT BY N` / external `snowflake` | **Native `uuidv7()`** (RFC 9562 time-ordered) | Native `uuidv7()` |
| **Logical Sequence Sync** | Absent (`SQLSTATE 42601` on `FOR ALL SEQUENCES`) | Absent (`SQLSTATE 42601`) | **`FOR ALL SEQUENCES` + `REFRESH SEQUENCES`** (snapshot-only) |
| **AIO & Checksums** | `io_method = sync` only, checksums `off` | **`io_method = worker`** (`io_workers = 3`), checksums `on` | **`io_min_workers` / `io_max_workers`** dynamic scaling |

### 2.1 PostgreSQL 17 (`17.11`) Baseline

PostgreSQL 17 introduced `failover = true` on replication slots so physical standbys promote without losing logical slot positions.
In `pg_stat_subscription_stats`, PG 17 exposes `apply_error_count` and `sync_error_count`, with `0` `confl_*` columns.
PG 17 does not support `publish_generated_columns` or `FOR ALL SEQUENCES`, and changing `wal_level` requires a server restart.

### 2.2 PostgreSQL 18 (`18.6`) Enhancements

PostgreSQL 18 brings four critical upgrades for active-active meshes:

- **Generated Columns Control:** `CREATE PUBLICATION ... WITH (publish_generated_columns = stored)` replicates `STORED` generated values into regular target columns.
  New `VIRTUAL` generated columns remain local-only and are never published.
- **Native `uuidv7()`:** RFC 9562 time-ordered UUIDs eliminate multi-node `SERIAL` collisions (`23505`) and B-tree index fragmentation without external extensions.
- **Conflict Observability:** Worker logs emit structured `conflict=<type>` lines (`conflict=insert_exists`).
  PG 18 also introduces seven `confl_*` counters in `pg_stat_subscription_stats` (`confl_insert_exists`, `confl_update_origin_differs`, `confl_update_exists`, `confl_update_missing`, `confl_delete_origin_differs`, `confl_delete_missing`, `confl_multiple_unique_conflicts`).
- **AIO & Checksums:** `io_method = worker` (`io_workers = 3`) and `data_checksums = on` improve cold reads and silent-corruption detection, alongside `streaming = parallel` default.

### 2.3 PostgreSQL 19 (`19.0`) Capabilities & Bidirectional Warning

PostgreSQL 19 adds `CREATE PUBLICATION ... FOR ALL SEQUENCES` and `ALTER SUBSCRIPTION ... REFRESH SEQUENCES`.
In `pg_stat_subscription_stats`, PG 19 expands to eight `confl_*` counters plus `sync_seq_error_count` (`9` total).
It also enables online `effective_wal_level` transitions (`replica -> logical` without restart) and adaptive AIO (`io_min_workers`, `io_max_workers`).

> [!WARNING]
> Do NOT run `FOR ALL SEQUENCES` or `REFRESH SEQUENCES` bidirectionally between active peers.
> `REFRESH SEQUENCES` captures a point-in-time snapshot rather than streaming live `nextval()` calls.
> Running it from N1 to N2 overwrites N2's `last_value` and destroys `INCREMENT BY 2` odd/even parity (`START WITH 1` vs `2`), causing immediate `SQLSTATE 23505` collisions.
> Reserve `FOR ALL SEQUENCES` strictly for unidirectional cutover migrations.

---

## 3. Limitations, Anti-Patterns & Non-Replicated Objects

### 3.1 Core Consistency Anti-Patterns

- **Lost-Update Anomalies (LWW):** Without CRDT extensions (`spock.delta_apply`), concurrent `UPDATE` statements (`balance = balance + delta`) overwrite earlier values under asynchronous apply.
  Empirical Suite `D` drifted `-107,336` on PG 17 and `-95,197` on PG 19.
- **No Distributed Locks or Global Serializability:** `pg_advisory_lock()` and `LISTEN`/`NOTIFY` remain strictly node-local.
  Each primary commits locally without cross-node two-phase commit or global `SERIALIZABLE` snapshots.
- **No Core DDL Replication:** `CREATE TABLE`, `ALTER TABLE`, and `DROP TABLE` stay local across PG 17, 18, and 19.
  Schema drift halts apply workers until operators apply subscriber-first DDL and run `ALTER SUBSCRIPTION ... REFRESH PUBLICATION WITH (copy_data = false)`.

### 3.2 Non-Replicated & Special-Object Summary

Ten PostgreSQL object classes exhibit specific limits or traps under bidirectional `pgoutput`. Full SQLSTATE evidence and step-by-step remediation runbooks live in [Reference 01](03-reference/01-bidirectional-special-objects-catalog.md) and [How-To 03](02-how-to-guides/03-sync-bidirectional-special-objects.md).

| # | Object Category | Native Bidirectional Behavior (PG 17–19) | Required Mitigation |
| :-: | :--- | :--- | :--- |
| **1** | **Sequences** | `nextval()` never streams; PG 19 `REFRESH SEQUENCES` is snapshot-only | Use `uuidv7()` (PG 18+) or `INCREMENT BY N` parity |
| **2** | **PK / `REPLICA IDENTITY`** | Keyless `UPDATE`/`DELETE` fails with `SQLSTATE 55000` | Enforce explicit PKs or `REPLICA IDENTITY FULL` |
| **3** | **Triggers** | Worker uses `session_replication_role = 'replica'` and remote origin | Guard `ENABLE ALWAYS` triggers to avoid duplicate writes |
| **4** | **Large Objects (`LO`)** | `pg_largeobject` never decodes via `pgoutput` | Store payloads in `BYTEA` or sync via `lo_export` |
| **5** | **DDL / Schema Changes** | `ALTER`/`CREATE` stay local; tuple mismatch halts apply | Apply DDL subscriber-first, then `REFRESH PUBLICATION` |
| **6** | **`TRUNCATE`** | Replicates when `publish` includes `truncate`; `RESTART IDENTITY` resets seqs | Include FK-linked tables; preserve odd/even sequence parity |
| **7** | **Partitioned Tables** | Leaf vs root routing controlled by `publish_via_partition_root` | Set `publish_via_partition_root = true` for asymmetric schemas |
| **8** | **Generated Columns** | PG 17 skips; PG 18+ `publish_generated_columns = stored` (`VIRTUAL` skipped) | Target non-generated columns when publishing `stored` values |
| **9** | **Views & Matviews** | `VIEW` is local DDL; `MATERIALIZED VIEW` excluded from `pgoutput` | Deploy view DDL on all nodes; run `REFRESH` per node |
| **10** | **Roles & Extensions** | Cluster-wide `pg_authid` and extensions do not replicate | Sync roles with `pg_dumpall --globals-only`; install extensions locally |

### 3.3 Lab Verification Entry Points

Use the repository `Makefile` to run live bidirectional checks with ephemeral credentials (`${PG_LAB_PASSWORD:-pg_poc_ephemeral}`):

```bash
# Start PG 17 bidirectional lab, run special-object SQL probes, and clean up
make up-pg-birep
make setup-pg-birep
make test-pg-birep-special-objects
make down-pg-birep
```

---

**Navigation:** [Index](../../README.md) | [Ch. 08 - Limits & Failures](08_limits_and_failure_modes.md) | [Ch. 15 - PG 19 Clustering](15_postgresql_19_clustering_and_benchmarks.md) | [Tutorial 03](01-tutorials/03-native-bidirectional-replication-pg17-19.md) | [Reference 01](03-reference/01-bidirectional-special-objects-catalog.md) | [How-To 03](02-how-to-guides/03-sync-bidirectional-special-objects.md)
