# 16 - Native Bidirectional Logical Replication Architecture (PG 17, 18, 19)

**Series:** PostgreSQL Multi-Master & Active-Active Architectures  
**Author:** Jean-Marie Renouard (`jmrenouard`) - [LightPath](https://www.lightpath.fr)  
**Copyright:** Copyright (c) 2026 Jean-Marie Renouard  
**License:** MIT License  
**Links:** [Ch. 08 - Limits & Failure Modes](08_limits_and_failure_modes.md) | [Ch. 15 - PG 19 Clustering](15_postgresql_19_clustering_and_benchmarks.md) | [Tutorial 03](01-tutorials/03-native-bidirectional-replication-pg17-19.md) | [Reference 01](03-reference/01-bidirectional-special-objects-catalog.md) | [How-To 03](02-how-to-guides/03-sync-bidirectional-special-objects.md)

---

## 1. Core Architecture & Internal Mechanics

Native bidirectional logical replication connects two or more writable PostgreSQL primaries using core `pgoutput` publications and subscriptions. Every node publishes its local writes and subscribes to peer streams with `WITH (origin = none)`. Without third-party extensions, this `AP / PA-EL` mesh delivers local-disk commit latency across WAN links. Because PostgreSQL core provides no automatic conflict resolution, the architecture targets strictly disjoint keyspaces or append-only `uuidv7()` workloads.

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

- **Logical WAL Decoding (`pgoutput`):** Setting `wal_level = logical` adds row-level identity metadata to WAL records. In PG 19, `effective_wal_level` promotes online from `replica` to `logical` when a logical slot appears, avoiding a restart.
- **Replication Origins (`pg_replication_origin`):** Local client transactions execute with `replorigin_session_origin = NULL`. Apply workers create a named origin per subscription (`pg_<suboid>`) and tag every applied tuple with that remote origin.
- **Loop Filtering (`origin = none`):** The `pgoutput` plugin checks each decoded WAL record's origin ID. When `origin = none` is active on a subscription, the publisher drops any change carrying a non-null origin, stopping `N1 -> N2 -> N1` infinite loops.
- **Apply Worker Execution Context:** The logical apply worker runs with `session_replication_role = 'replica'` and retains the remote `replorigin_session_origin` inside the transaction. Standard `ENABLE TRIGGER` triggers skip remote apply, whereas `ENABLE ALWAYS` and `ENABLE REPLICA` triggers fire with the remote origin attached.

### 1.2 Essential GUCs & Bootstrap Modes

Production bidirectional nodes require `track_commit_timestamp = on` for conflict diagnostics and explicit worker sizing (`max_logical_replication_workers`, `max_replication_slots`, `max_wal_senders`). Set `max_slot_wal_keep_size` to cap WAL retention when a peer stays offline.

```sql
-- Verify bidirectional node readiness and active replication origins
SELECT current_setting('wal_level') AS wal_level,
       current_setting('track_commit_timestamp') AS commit_ts;
SELECT subname, subenabled, suborigin
FROM pg_subscription
ORDER BY subname;
```

Two bootstrap strategies govern initial subscription creation:

- **Empty Schema (`copy_data = true`):** Run DDL identically on both empty nodes first, then create both subscriptions with `origin = none, copy_data = true`. Initial table synchronization snapshots zero rows cleanly and transitions `pg_subscription_rel.srsubstate` to `r` (`ready`).
- **Pre-Populated Phased Bootstrap (`copy_data = false`):** Dump and restore one baseline snapshot into the second node, or align via physical `pg_basebackup` plus a logical slot LSN. Then enable subscriptions with `copy_data = false` to avoid double-copy `SQLSTATE 23505` collisions.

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
