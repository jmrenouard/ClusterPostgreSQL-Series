# 07 — Decision Framework and Production Architecture Guide

**Series:** PostgreSQL Multi-Master & Active-Active Architectures  
**Author:** Jean-Marie Renouard (`jmrenouard`) — [LightPath](https://www.lightpath.fr)  
**License:** MIT License  
**Language:** [Version française](../fr/07_guide_de_choix_et_architecture_cible.md)

---

## 1. Architectural Selection Decision Tree

Most "multi-master" initiatives stem from three conflated goals: **high availability (`RTO < 30 s`)**, **low-latency global reads**, or **true simultaneous multi-region writes**.
Isolate the one non-negotiable requirement before picking a topology.
See [Chapter 05](05_poc_architectures_and_test_protocol.md), [Chapter 06](06_empirical_test_and_benchmark_results.md), and [Chapter 13](13_production_tuning_and_realistic_benchmarks.md) for test protocols and metrics:

```mermaid
flowchart TD
    Start["Start: PostgreSQL Scaling or Multi-Region Goal"] --> Q1{"Need Multi-Region or Multi-Node Active WRITES?"}
    Q1 -- "No (HA + Read Scale Only)" --> A1["#15 Patroni + etcd + Read Replicas (or AlloyDB)"]
    Q1 -- "Yes" --> Q2{"Can Single Key/Row Be Written Simultaneously Across Regions?"}

    Q2 -- "No: Strict Serializability & RPO=0 Required" --> Q3{"Need High PG Extension / PL/pgSQL Parity?"}
    Q3 -- "Yes (Self-Hosted)" --> A2["#5 YugabyteDB (YSQL) or #4 EDB PGD (CAMO/Eager, Commercial)"]
    Q3 -- "Wire-Level Suffices / Cloud" --> A3["#6 CockroachDB (Self/Cloud) or #13 Spanner PG (GCP)"]

    Q2 -- "Yes: Horizontal Sharding by Tenant/Key Works" --> Q4{"Managed AWS vs Self-Hosted PG?"}
    Q4 -- "Self-Hosted PG 17-19" --> A4["#7 Citus (Hash-Distributed + 2PC Reference Tables)"]
    Q4 -- "AWS Managed" --> A5["#12 AWS Aurora Limitless Database"]

    Q2 -- "Yes: Local Write Latency (PA/EL) Beats Strong Sync" --> Q5{"Homogeneous PostgreSQL?"}
    Q5 -- "Yes (Need LWW / CRDT / Auto-DDL)" --> A6["#2 pgEdge / Spock v5 (OSS) or #4 EDB PGD Async (Commercial)"]
    Q5 -- "Yes (Strict Partitioned Keyspaces Only)" --> A7["#1 PG 17-19 Native Bidirectional (origin=none)"]
    Q5 -- "Heterogeneous / Offline Edge" --> A8["#10 SymmetricDS (avoid #9/#14 for heavy OLTP)"]
```

---

## 2. Workload-to-Architecture Mapping Matrix

| Canonical Workload Pattern | Recommended Pick | Runner-Up | Architectural Rationale |
| :--- | :--- | :--- | :--- |
| **Single-Region Mission-Critical OLTP** | **#15 Patroni + etcd** | #4 EDB PGD (Write-Lead) | Zero conflict risk, 100% PG extension parity, deterministic `RPO=0` sync HA |
| **Multi-Tenant SaaS Exceeding 1 Node Writes** | **#7 Citus** | #5 YugabyteDB / #12 Limitless | `tenant_id` sharding routes 95%+ queries to 1 worker without WAN 2PC tax |
| **Global Financial Ledger (Zero Lost Updates)** | **#6 CockroachDB** or **#13 Spanner PG** | #5 YugabyteDB (`SERIALIZABLE`) | Strict `SERIALIZABLE` / External Consistency eliminates async LWW anomalies |
| **Geo-Distributed Edge / User-Local Active-Active** | **#2 pgEdge / Spock v5** | #4 EDB PGD (Async + CRDT) | Sub-millisecond local commits (`PA/EL`) + `snowflake` + `delta_apply` CRDTs |
| **Regional Partitioned Tables (EU writes EU, US writes US)** | **#1 PG 17-19 Native (`origin=none`)** | #2 pgEdge / Spock v5 | Zero third-party extension risk when key ownership never overlaps across regions |
| **Regulated Enterprise Multi-Region PG with SLA** | **#4 EDB PGD (BDR)** | #5 YugabyteDB Enterprise | Raft DDL locks, CAMO, Write-Lead proxy, and commercial vendor support |
| **Disconnected Retail POS / Heterogeneous DB Sync** | **#10 SymmetricDS** | #9 Bucardo 5 (PG-only low vol) | Tolerates multi-hour offline stores and MySQL/Oracle/SQLite heterogeneous peers |
| **Read-Heavy Global Analytics + Local Writes** | **#15 Patroni + Cross-Region Replicas** | #13 AlloyDB / #7 Citus | Logical or physical read replicas scale reads infinitely without multi-writer risk |
| **Regulated TDE & Key Custody Compliance (PCI/HIPAA)** | **#4 EDB PGD** or **#15 Patroni + `pg_tde`** | #5 YugabyteDB / #12 Aurora / #13 Spanner | Native WAL and heap encryption plus external KMS (`KMIP`, `OpenBao`, Cloud KMS); see [Ch. 14](14_transparent_data_encryption_tde.md) |

---

## 3. Six Critical Multi-Master Anti-Patterns

Avoiding catastrophic production incidents requires recognizing the six recurring failure patterns observed across PostgreSQL multi-master deployments:

1. **The 2-Node Split-Brain / Quorum Trap:** Deploying a 2-node consensus cluster (or 2-node Patroni without a 3rd witness/etcd voter) makes quorum impossible when one link drops: either both halves fence themselves (`0%` availability) or both promote (`100%` split-brain corruption).
  Always deploy **odd voter counts (`3` or `5`)** or a dedicated lightweight witness node.
2. **Uncoordinated `SERIAL` / `IDENTITY` Sequences:** Leaving standard `1, 2, 3...` sequences active on two bidirectional nodes guarantees `SQLSTATE 23505` collisions within milliseconds of concurrent traffic.
  Enforce **stepped offsets** (`INCREMENT BY N`), **Snowflake 64-bit IDs**, or **UUIDv7** from day one.
3. **Keyless Tables in Logical Replication:** Legacy logs without a `PRIMARY KEY` fail updates and deletes under `pgoutput` (`SQLSTATE 55000`).
  Bucardo rejects keyless tables outright.
  Enforce surrogate primary keys on every table in CI schema linting.
4. **Hot-Row Contention Under Distributed Consensus:** Putting a global counter or single `pgbench_branches` row behind cross-region Raft (`#5 YugabyteDB`, `#6 CockroachDB`, `#4 EDB Eager`) serializes the cluster.
  Each transaction pays `2 * RTT` and triggers `SQLSTATE 40001` retry storms.
  Shard counters (`bucket_id`) or offload increments to CRDTs.
5. **PgPool-II Statement Broadcast on Non-Deterministic SQL:** Using PgPool-II Replication Mode (`#11`) with triggers, `RANDOM()`, `gen_random_uuid()`, or mixed `NOW()` calls silently corrupts state across backends.
  Restrict PgPool-II strictly to **Streaming Replication (Single-Primary)** read/write splitting.
6. **Clock-Drift Blindness Under LWW (`PA/EL`):** Running LWW (`#2 pgEdge`, `#3 pglogical`, `#9 Bucardo`) requires strict `chrony`/NTP monitoring.
  Without it, a drifted node wins future conflicts (`clock + skew > real_time`) and drops healthy peer updates.

---

## 4. Production Sizing, Quorum & Observability Guardrails

| Operational Layer | Mandatory Production Standard | Rationale |
| :--- | :--- | :--- |
| **Quorum Topology** | 3 or 5 Raft voters across 3 AZs/regions (or 2 Data + 1 Witness) | Prevents minority split-brain while surviving single-AZ failure (`RPO=0`) |
| **WAL Slot Disk Guard** | Set `max_slot_wal_keep_size` explicitly (`pg_replication_slots`) | Prevents one offline subscriber from filling `pg_wal` and crashing the surviving primary |
| **Clock Hygiene** | `chrony` with redundant NTP/PTP sources; alert if drift `> 10 ms` | Protects LWW causality bounds and prevents HLC `max_clock_skew` node eviction |
| **Application Retry Loop** | Exponential backoff + jitter for `SQLSTATE 40001` & `40P01` | Required by CockroachDB, YugabyteDB (`RR`/`SSI`), and multi-shard Citus deadlocks |
| **Secrets & Transport** | TLS 1.3 mutual auth (`sslmode=verify-full`) + external KMS / secrets manager | Eliminates plaintext credential files and secures cross-DC WAL/Raft links |
| **Storage TDE & KMS** | External KMS (`KMIP`, `OpenBao`, or Cloud KMS) + WAL encryption + encrypted backups | Prevents plaintext heap or WAL exposure and validates DR recovery paths ([Ch. 14](14_transparent_data_encryption_tde.md)) |
| **Observability Metrics** | Track `pg_stat_replication`, `pg_stat_subscription_stats`, conflict counters, `40001` rate | Detects silent apply stalls (`23505`) or rising contention before SLA breach |

---

## 5. Cluster-Wide Backup, PITR & Zero-Downtime Migration

### 5.1 Why Independent Node Backups Fail Cluster PITR

Asynchronous `pgBackRest` snapshots taken independently on `Node A` and `Node B` at `12:00:00` fail transactional consistency.
Commits on `Node A` at `11:59:59.900` remain absent from `Node B`.
Writes from `Node B` appear only on `Node B`.

- **Raft / Paxos Distributed Engines (`#5 YugabyteDB`, `#6 CockroachDB`, `#13 Spanner`):** Use built-in distributed snapshots coordinated with HLC/TrueTime timestamps so every shard reflects one global instant.
- **Logical Multi-Master (`#1`, `#2`, `#4`):** For disaster recovery, restore **one authoritative node** to PITR and verify integrity.
  Re-seed peers with a logical snapshot (`copy_data = true` or `Barman` / `PGD`) instead of mixing PITR timelines.

### 5.2 Incremental Zero-Downtime Migration Path

Organizations migrating from a single primary must follow a staged progression instead of jumping into active-active meshes:

1. **Stage 1 — Harden Single-Primary HA (`#15`):** Deploy Patroni, etcd, and HAProxy, and enforce primary keys on 100% of tables.
  Migrate `SERIAL` keys to UUIDv7 or stepped/Snowflake sequences.
2. **Stage 2 — Partition & Validate Logical Decoding (`#1`):** Enable `wal_level = logical` and `track_commit_timestamp = on`.
  Replicate read-only reporting replicas to measure real WAN lag and WAL volume.
3. **Stage 3 — Targeted Active-Active Rollout (`#2` / `#4` / `#5` / `#7`):**
   - If tenant-isolated OLTP scaling is the bottleneck -> shard onto **#7 Citus**.
   - If zero-RPO cross-AZ/region active writes are mandatory -> adopt **#5 YugabyteDB**, **#6 CockroachDB**, or **#4 EDB PGD** with automated `40001` retry middleware.
   - If sub-millisecond regional writes on standard PG 17-19 are mandatory, cut over cleanly to **#2 pgEdge / Spock v5**.
     Enable `delta_apply` CRDTs on counters with strict `chrony` alerting.

---

## 6. PostgreSQL 16 -> 17 -> 18.6 -> 19.0 Production Target Selection

When greenfield or upgrading teams evaluate **[#17 PG 18.6 Native](solutions/pg18_native_clustering.md)** ([Ch. 12](12_postgresql_18_clustering_and_benchmarks.md)) and **[#19 PG 19.0 Native](solutions/pg19_native_clustering.md)** ([Ch. 15](15_postgresql_19_clustering_and_benchmarks.md)), apply these boundaries:

| Production Target | Recommended Stack | Why / Verified Empirical Boundary |
| :--- | :--- | :--- |
| **80%+ OLTP HA (`RPO=0` metro, 100% PG parity)** | **#15 Patroni `5.0.0` + etcd on PG 19.0 / 18.6** | Zero write conflicts. `pg19-sync-streaming` reaches `522.88 TPS` (`A`, `+8.4%` vs PG 17), `WAIT FOR LSN`, and online `REPACK (CONCURRENTLY)`. |
| **Zero-downtime major upgrades & filtered feeds** | **#19 PG 19.0 Logical (`pg19-logical`)** | Dynamic `wal_level` avoids primary restarts. `FOR ALL SEQUENCES` / `REFRESH SEQUENCES` syncs `75\|true`, and `T15` lag drops to `0.82 ms` p50 (`3,855.53 TPS` `G_c32` V5 vs `697.64` baseline). |
| **Disjoint / append-only active-active (`PA/EL`)** | **#17/#19 PG 18.6/19.0 Birep + `uuidv7()`** | Native RFC 9562 `uuidv7()` eliminates active-active PK collisions (`50/50` converged, `0` `23505`, `2,335.14 TPS` `H` on PG 19) with 7 `confl_*` stats. |
| **Overlapping counters, LWW, Auto-DDL, 3+ mesh** | **#2 pgEdge Spock `5.0.15` (`delta_apply`)** or **#4 EDB PGD** | Native PG 18.6/19.0 lacks auto-LWW, CRDT, and DDL replication (`pg19-birep` drifted `+27,870` in `B2` and `-95,197` in `D`). |
| **Global `RPO=0` ACID, global `UNIQUE`, cross-node FK** | **#5 YugabyteDB `2026.1.3.3`** or **#6 CockroachDB `v26.4.3`** | Native PG 19.0 logical apply halts on `23505` and omits `ALTER TABLE` DDL. Use Raft consensus with `40001` retry loops (`Bucardo` fails on PG 19 `escape_string_warning`). |
| **Low-TPS reversible zero-drift PG 18.7 extension** | **[#18 YT Cluster `1.21.23`](solutions/yt_cluster_lite.md)** *(lab / niche)* | Fits unmodified PG 18.7 needing zero-drift active-active (`55409`/`40001`), high local reads (`39.1K`/`125.3K`), and `DROP EXTENSION` reversibility (`T_REVERT`). **Not** for high-TPS OLTP: `24.65`-`25.67 TPS` 2PC ceiling (`2.02` @ `25ms` WAN, `86 rows/s` bulk), `SAVEPOINT` `0A000`, `cursor-stability`-only self-run Jepsen, closed `ytserv`, and `bus factor = 1`. |

**Upgrade Guardrails (`PG 16/17 -> 18.6/19.0`):** Mount volumes at `/var/lib/postgresql` (`PGDATA=/var/lib/postgresql/19/docker`), enable `pg_checksums`, and test `io_method=worker` (`io_min_workers=2`, `io_max_workers=4`).

---

## 7. Interactive PACELC Architecture Selector & GitHub Pages Explorer

Apply the decision tree directly against empirical data in the **PACELC Selector** tab of [`dashboard/index.html`](../../dashboard/index.html) (or on [GitHub Pages](https://jmrenouard.github.io/ClusterPostgreSQL-Series/) once workflow `#506` is active):

- **4 Empirical Inputs:** `RPO` (`0` vs `>0`), `WAN RTT` (`0`/`10`/`25`/`50 ms`), `Write Conflicts` (`Single`, `UUIDv7`, `CRDT`, `High`), and `TCO` (`Low`/`Med`/`High`), synced with `Baseline (S=2)` / `V5 Tuned (S=20)`.
- **Transparent Evidence:** Ranks all 22 base topologies (`24` profiles, `0-100`), and flags LWW drift (`-107K` to `-367K`) as `INCOMPATIBLE` under high contention.
  Surfaces `SQLSTATE` caveats (`23505`, `40001`, `0A000`, `55409`), copyable `make` / `./mdb` commands, and sheet links.
- **Static Bundle Check:** Run `make dashboard && make pages-build && make pages-check` to build and verify `_site/`.
