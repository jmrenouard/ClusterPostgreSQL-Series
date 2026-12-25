# 15a — PostgreSQL 17 Standalone (Single-Writer Control Baseline)

**Series:** PostgreSQL Multi-Master & Active-Active Architectures  
**Author:** Jean-Marie Renouard (`jmrenouard`) — [LightPath](https://www.lightpath.fr)  
**License:** MIT License

---

| Attribute | Value |
| :--- | :--- |
| **Catalog ID** | `#15a` (`#15 Baseline` in `results/functional_limits_matrix.csv`) |
| **Benchmark Topology ID** | `pg17-standalone` (`results/*.csv`) |
| **Family / Tier** | `T0` — Single-Writer Control Baseline (`Niveau 0`) |
| **Version** | `PostgreSQL 17.11` (`postgres:17`, Debian `17.11-1.pgdg13+2`) |
| **CAP / PACELC Profile** | `Single-Node (CA)` — local ACID, zero partition tolerance |
| **License / Deployment** | PostgreSQL License / Single container (`docker-compose-pg17-baseline.yml`) |
| **TDE / Encryption at Rest** | None in core PG 17 (`pg_tde` opt.); OS/LUKS + AES `pgBackRest` ([Ch. 14](../14_transparent_data_encryption_tde.md)) |

---

## 1. Technology Description & What It Does

**PostgreSQL 17 Standalone** (`pg17-standalone`) is a single-instance relational server with no physical standbys, logical subscribers, coordinators, or quorum consensus. In this study, it acts as the **zero-replication control baseline** for all multi-node benchmarks.

By removing network round-trips, WAL shipping, logical decoding, and distributed lock coordination, `pg17-standalone` isolates the **hardware and engine ceiling**: local WAL `fsync` latency ($L_{\text{disk}}$) and MVCC row-lock throughput. Suite A replication overhead percentages (e.g., `-38.8%` for sync streaming on LAN at `482.52 TPS`, or `-92.4%` for sync `25 ms` WAN at `60.05 TPS` vs standalone `788.23 TPS` — i.e., `-87.6%` relative to sync LAN `482.52 TPS`) are measured from this baseline.

---

## 2. Architecture & Data Flow

In `env/multi-db-docker-env/docker-compose-pg17-baseline.yml`, workloads connect directly to `127.0.0.1:15431` mapped to container `pg17_standalone:5432` on `pg17_baseline_net`:

```mermaid
flowchart LR
    C["Clients: pgbench / sysbench<br/>1 to 32 threads"] -->|"TCP 127.0.0.1:15431 -> 5432"| PG["pg17_standalone<br/>PostgreSQL 17.11<br/>shared_buffers = 128MB"]
    PG -->|"Heap & Index R/W<br/>MVCC Row Locks"| SB["Shared Buffers & Sequences"]
    PG -->|"WAL Flush<br/>synchronous_commit = on"| WAL["WAL Writer<br/>wal_sync_method = fdatasync"]
    SB --> VOL[("pg17_standalone_data<br/>/var/lib/postgresql/data")]
    WAL --> VOL
    HC["Healthcheck: pg_isready 3s"] -.-> PG
```

A single authoritative memory image yields immediate linearizability (`catchup = 0 ms`), with total unavailability if the node stops.

---

## 3. Operating Principles & Implementation Modes

PostgreSQL 17 enforces local ACID with **Write-Ahead Logging (WAL)** and **MVCC**:

1. **Sequential WAL Commit:** Redo records are appended to WAL buffers and flushed (`fdatasync`) before `COMMIT` returns.
2. **Row-Level Serialization:** Concurrent updates on hot keys (`D_hot_conflict`, `B2_overlap_rw`) serialize through local tuple locks (`xmax`) with zero write divergence or `40001` retries.
3. **Commit Latency Model:**

$$
L_{\text{T0-standalone}} \approx L_{\text{disk}} + L_{\text{CPU/MVCC}}
$$

Durability depends on `synchronous_commit` and `wal_sync_method` (Linux PG 17 defaults: `synchronous_commit = on`, `wal_sync_method = fdatasync`, neither overridden in the PoC compose file):

| Mode / Parameter | Scope | Commit Durability Path | Data Loss (`RPO`) | Latency / Throughput Trade-Off |
| :--- | :--- | :--- | :--- | :--- |
| **`synchronous_commit = on`** *(PoC)* | Session / global | Flushes WAL using `wal_sync_method` before `COMMIT` | **`RPO = 0`** (`20/20` on `SIGKILL`, `T16`) | Baseline (`788.23 TPS` Suite A; `p95 = 24.454 ms`) |
| **`synchronous_commit = local`** | Session / global | Identical to `on` when no standby exists | **`RPO = 0`** | Same as `on` on standalone |
| **`synchronous_commit = off`** | Session / global *(Arch.)* | Returns from WAL buffer; `walwriter` flushes every `wal_writer_delay` (`200 ms`) | **`RPO > 0`** (~`600 ms` max; zero corruption) | Higher fsync-bound TPS; drops flush stall |
| **`wal_sync_method`** (`fdatasync`, `open_datasync`, `fsync`) | Server | Selects Linux WAL flush syscall (`fdatasync` skips inode metadata) | **`RPO = 0`** with `on` | `fdatasync` / `open_datasync` faster than `fsync` |
| **`fsync = off`** *(Unsafe)* | Server | Disables all `fsync()` calls | **Corruption risk** on power loss | Forbidden in production; not benchmarked |

---

## 4. Strengths & Weaknesses

| Strengths | Weaknesses & Operational Traps |
| :--- | :--- |
| **Peak Single-Node Baseline:** `40,865.51 TPS` (`C_multinode_ro`), `119,469.95 TPS` (`E4`), `86,468 rows/s` bulk (`T11`). | **Single Point of Failure (`SPOF`):** Host/container outage stops all reads and writes (`L7`/`L8`). |
| **100% PostgreSQL Parity:** Keyless DML (`L2`), transactional DDL/`SAVEPOINT` (`L5`), `LISTEN/NOTIFY`, advisory locks, `TEMP TABLE`, extensions (`L6`). | **No Horizontal Read/Write Scale:** All clients contend on one node's CPU, RAM, and IOPS. |
| **Zero Drift (`0`):** Row locks prevent Lost Updates (`B2`, `D`), dirty reads (`T17`), and FK races (`T13`: `10/10`). | **No HA or Cross-Region DR:** Enforces local `23505` (`L4`), but maintenance/upgrades require downtime. |
| **Zero Replication Overhead:** No slot WAL bloat, no sequence drift (`T18` `next_id = 51`), clean crash recovery (`T16`). | **Vertical Ceiling:** Requires `#15b` (streaming) or `#16` (logical) for HA or zero-downtime upgrades. |

---

## 5. Empirical Benchmark Results, Functional Limits & PoC Spec

All tests ran at `pg_scale = 2` (`retries_40001 = 0`). Only `Avg`, `Stddev` (`0` for `sysbench`), and `p95` latencies are measured (p99 latency is unmeasured). `F_wan_netem_*` is `N/A` (no remote peer).

### Table A — Core & Extended Workloads (`results/benchmark_summary.csv`, `benchmark_extended_workloads.csv`)

| Suite | Cl / Dur | TPS | QPS | Avg / Stddev / p95 (ms) | Committed (Fail) | Drift | Status |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `A_single_rw` | 8 / 20s | 788.23 | N/A | 10.13 / 9.724 / 24.454 | 15802 (0) | 0 | `PASS_SINGLE_PRIMARY` |
| `B1_disjoint_rw` | 8 / 20s | 877.26 | N/A | 9.101 / 5.981 / 17.369 | 17536 (0) | 0 | `PASS_SINGLE_PRIMARY` |
| `B2_overlap_rw` | 8 / 20s | 770.22 | N/A | 10.371 / 10.785 / 25.802 | 15398 (0) | 0 | `PASS_SINGLE_PRIMARY` |
| `C_multinode_ro` | 16 / 20s | 40865.51 | N/A | 0.356 / 0.09 / 0.51 | 815784 (0) | 0 | `PASS` |
| `D_hot_conflict` | 8 / 15s | 2500.76 | N/A | 3.18 / 3.181 / 4.647 | 37473 (0) | 0 | `PASS_SINGLE_PRIMARY` |
| `E_sysbench_oltp_rw` | 8 / 20s | 1064.38 | 21380.22 | 7.51 / 0 / 8.9 | 21299 (103) | 0 | `PASS` |
| `E2_sysbench_oltp_ro` | 8 / 12s | 1515.02 | 24240.35 | 5.28 / 0 / 6.32 | 18192 (0) | 0 | `PASS` |
| `E3_sysbench_oltp_wo` | 8 / 12s | 2167.33 | 13092.92 | 3.69 / 0 / 5.37 | 26021 (267) | 0 | `PASS` |
| `E4_sysbench_point_select` | 16 / 12s | 119469.95 | 119469.95 | 0.13 / 0 / 0.3 | 1434918 (0) | 0 | `PASS` |
| `H_append_only_insert` | 8 / 12s | 3344.79 | N/A | 2.378 / 2.309 / 2.768 | 40090 (0) | 0 | `PASS_SINGLE_PRIMARY` |

*(Sysbench `tx_failed` = `103` in `E`, `267` in `E3` are `ignored errors`. Zero `SQLSTATE` aborts occurred in `pgbench`.)*

### Table B — Concurrency Sweep (`results/benchmark_concurrency_sweep.csv`, `8s` RW)

| Suite | Clients | TPS | Avg / Stddev / p95 (ms) | Committed | Status |
| :--- | :---: | :---: | :---: | :---: | :--- |
| `G_conc_c1` | 1 | 407.76 | 2.447 / 0.755 / 3.692 | 3259 | `PASS` |
| `G_conc_c4` | 4 | 788.13 | 5.057 / 3.415 / 9.031 | 6294 | `PASS` |
| `G_conc_c8` | 8 | 755.97 | 10.56 / 11.941 / 25.856 | 6043 | `PASS` |
| `G_conc_c16` | 16 | 739.8 | 21.564 / 30.005 / 61.553 | 5913 | `PASS` |
| `G_conc_c32` | 32 | 782.79 | 40.744 / 43.685 / 129.705 | 6231 | `PASS` |

### Table C — Functional Limits (`F1`, `L1–L8`) & Extended Probes (`T11–T18`)

| Probe | Observed Empirical Result |
| :--- | :--- |
| `F1` Health | `PASS: PG 17.11 single writer ready` |
| `L1` Serial PK | `N/A: single sequence` |
| `L2` Keyless Table | `PASS: native UPDATE/DELETE works without PK` |
| `L3` Lost Update | `PASS: serialized via row locks (0 drift)` |
| `L4` Unique Conflict | `PASS: local 23505 unique constraint` |
| `L5` DDL / Savepoint | `PASS: transactional DDL and SAVEPOINT atomic` |
| `L6` PG Features | `PASS: advisory_lock LISTEN/NOTIFY TEMP TABLE extensions OK` |
| `L7` Node Outage | `N/A: single node full outage on stop` |
| `L8` Quorum Loss | `N/A: no replication quorum` |
| `T11` Bulk 10k | `PASS: 86468 rows/s (116ms); catchup=0ms (single-view)` |
| `T12` Upd vs Del | `PASS: primary row-lock serialized (final=DELETED)` |
| `T13` FK Race | `PASS: 10/10 immediate cross-node child inserts consistent (0 FK errors)` |
| `T14` Rich MD5 | `PASS: 1/1 identical md5=00493e3a (BYTEA=65536B JSONB/NULL/TS/UTF8)` |
| `T15` Visibility Lag | `p50=0.71ms p95=1.02ms max=1.21ms (n=30)` |
| `T16` SIGKILL RPO | `PASS: WAL crash recovery 20/20 (RPO=0); restart+write OK (21/21)` |
| `T17` Long Open TX | `PASS: NO_DIRTY_READ; side_tx_unblocked(92ms); post_commit_vis=96ms (ok=True)` |
| `T18` Seq Sync (50) | `PASS: single sequence safe (next_id=51)` |
| **Verified SQLSTATEs** | `L1–L8: 23505` \| `T11–T18: NONE` |

### Table D — PoC Docker Specification (`env/multi-db-docker-env/`)

| Parameter | PoC Setting / Observation |
| :--- | :--- |
| **Compose & Service** | `docker-compose-pg17-baseline.yml` -> service `pg17_standalone` |
| **Image & Version** | `postgres:17` (`PostgreSQL 17.11 (Debian 17.11-1.pgdg13+2)`) |
| **Port & Network** | `127.0.0.1:15431:5432`, bridge network `pg17_baseline_net` |
| **Volume & Health** | `pg17_standalone_data:/var/lib/postgresql/data`; `pg_isready` (`3s` / `15` retries) |
| **GUCs & Setup** | Flags: `shared_buffers=128MB`, `max_connections=100`, `log_error_verbosity=verbose`; defaults: `synchronous_commit=on`, `wal_sync_method=fdatasync`. No setup script for `pg17_standalone` (sync pair uses submodule `scripts/bench_pg_v2_runner.sh` / `scripts/bench_pg_multimaster.sh` `ALTER SYSTEM`, or parent-repo `scripts/setup_pg17_baseline.sh`). |

## 6. GitHub Popularity, Git Presence & Maintenance Vitality (`results/project_popularity.csv`)

Live GitHub telemetry (`2026-11-20T17:26:02Z`, `archived = false` unless `N/A`):

| Project | Git Presence / Role | Repo (`Account / Repos`) | Stars / Forks / Watch | Commits (`Tot / 12m`) | Contrib / Issues | Lang / SPDX | Release / Last Push |
| :--- | :--- | :--- | :---: | :---: | :---: | :--- | :--- |
| **PostgreSQL Core** | `Yes (Mirror)` -- Mirror (canonical: git.postgresql.org) | [`postgres/postgres`](https://github.com/postgres/postgres) (`Org / 6`) | 22894 / 6123 / 589 | 66091 / 3446 | 58 / 0 | C / `NOASSERTION` | `REL_19_0` / `2026-11-20T16:52:40Z` |

- **Maintenance Level:** **Tier S (Core)** -- `postgres/postgres` (`3446` commits/12m, `22894` stars, `6123` forks, `58` mirror committers).
- **Currency / Freshness:** **Current -- Daily Active** -- Last push `2026-11-20T16:52:40Z`, `3446` commits/12m, latest release `REL_19_0`.
- **Operational Manageability:** **Low Risk** -- Multi-vendor core governance, where single-node `SPOF` remains an architectural boundary.

---

**Navigation:** [Index](../../../README.md) · [Ch. 03a — Native & Extensions](../03a_solutions_native_and_extensions.md) · [Ch. 10 — Streaming vs Logical vs Multi-Master](../10_streaming_vs_logical_vs_multimaster.md) · [Version française](../../fr/solutions/pg17_standalone.md)
