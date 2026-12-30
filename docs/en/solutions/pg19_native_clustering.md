# #19 - PostgreSQL 19.0 Native Clustering (Sequences, REPACK, WAIT & AIO)

**Series:** PostgreSQL Multi-Master & Active-Active Architectures  
**Author:** Jean-Marie Renouard (`jmrenouard`) - [LightPath](https://www.lightpath.fr)  
**License:** MIT License  
**Language:** [Version française](../../fr/solutions/pg19_native_clustering.md)

---

| Attribute | Value |
| :--- | :--- |
| **Catalog ID** | `#19` (`PostgreSQL 19.0 Native Clustering` across all 5 native tiers) |
| **Benchmark Topologies** | `pg19-standalone`, `pg19-async-streaming`, `pg19-sync-streaming`, `pg19-logical`, `pg19-birep` (`results/benchmark_pg19.csv`, 87 rows) |
| **Engine Version** | `PostgreSQL 19.0 (Debian 19.0-2.pgdg13+1)` (`postgres:19`) |
| **CAP / PACELC Profile** | `Single-Node (CA)` \| `AP / PA-EL` (async, logical, birep) \| `CP / PC-EC` (sync streaming, `RPO = 0`) |
| **Storage, AIO & Locks** | `PGDATA=/var/lib/postgresql/19/docker`, `io_method=worker` (`io_min=2`, `io_max=4`), `data_checksums=on`, `max_locks_per_transaction=128` |
| **PG 19 Logical & Ops** | Dynamic `wal_level` (`effective_wal_level`), `FOR ALL SEQUENCES` / `REFRESH SEQUENCES`, `REPACK (CONCURRENTLY)`, `WAIT FOR LSN`, `uuidv7()` |
| **License / Docker Stacks** | PostgreSQL License / `docker-compose-pg19-streaming.yml`, `docker-compose-pg19-logical.yml`, `docker-compose-pg19-birep.yml` |
| **TDE / Encryption at Rest** | None in core PG 19.0; OS LUKS or external KMS pairs with TLS 1.3 ([Ch. 14](../14_transparent_data_encryption_tde.md)) |

---

## 1. Overview & Operating Principles (PG 17 vs PG 18 vs PG 19.0)

**PostgreSQL 19.0** closes operational gaps in core replication and maintenance while keeping single-writer heap physics unchanged.
Operators promote `effective_wal_level` from `replica` to `logical` online, reclaim bloat with `REPACK (CONCURRENTLY)`, and enforce standby read-your-writes with `WAIT FOR LSN`.
It also adds `FOR ALL SEQUENCES` publications, manual `ALTER SUBSCRIPTION ... REFRESH SEQUENCES`, adaptive AIO (`io_min_workers=2`, `io_max_workers=4`), and `max_locks_per_transaction=128`.

We quantify generational speedup $S_{19/18}$ and `PG_SCALE=20` tuning gain $G_{\text{opt}}$ as:

$$
S_{19/18} = \frac{\text{TPS}_{\text{PG19}}}{\text{TPS}_{\text{PG18}}}, \qquad G_{\text{opt}} = \frac{\text{TPS}_{\text{opt}}(\text{scale}=20)}{\text{TPS}_{\text{base}}(\text{scale}=2)}
$$

- **Sequence Sync Reality (`T18` vs `L1`):** `FOR ALL SEQUENCES` + `REFRESH SEQUENCES` synchronized subscriber sequences to `75|true` (`next_id=76`, `PASS`).
  Because `REFRESH SEQUENCES` is snapshot-only, concurrent active-active `SERIAL` inserts (`L1`) still hit `SQLSTATE 23505`, so `uuidv7()` (`50/50` convergence) remains mandatory.
- **No Auto LWW/CRDT or DDL:** Core `pg19-birep` (`origin=none`) still diverges on shared counters (`B2` `27,870`, `D` `-95,197`) and omits `ALTER TABLE` propagation.

| Capability / Default | PostgreSQL 17 | PostgreSQL 18 | PostgreSQL 19 (`19.0`) |
| :--- | :--- | :--- | :--- |
| **Dynamic `wal_level` & Locks** | Restart required, `max_locks=64` | Restart required, `max_locks=64` | **Online `effective_wal_level`**, `max_locks_per_transaction=128` |
| **AIO & Compaction** | `sync` I/O, external `pg_repack` | `io_method=worker` (`3`), `pg_repack` | **`io_min=2` / `io_max=4`**, native **`REPACK (CONCURRENTLY)`** |
| **Standby Read Sync** | Polling `pg_last_wal_replay_lsn()` | Polling `pg_last_wal_replay_lsn()` | Native **`WAIT FOR LSN`** (`WAIT_FOR_LSN=PASS`) |
| **Logical Sequence Sync (`T18`)** | Absent (`23505` trap) | `SQLSTATE 42601` | **`FOR ALL SEQUENCES` + `REFRESH SEQUENCES`** (snapshot) |
| **Active-Active PK & Conflicts** | Stepped / 6 `confl_*` | `uuidv7()` / 7 `confl_*` | **`uuidv7()` (`50/50`)** / `confl_*` telemetry |

---

## 2. Architecture & Data Flow

```mermaid
flowchart LR
    C["Application Clients"] -->|"SQL RW / RO"| P19["PostgreSQL 19.0 Primary<br/>Dynamic wal_level | REPACK<br/>io_min=2 io_max=4 | checksums=on"]
    P19 -->|"8 KiB WAL (Async / Sync RPO=0)<br/>Physical Slot + WAIT FOR LSN"| STB["PG 19.0 Hot Standby (RO)<br/>Rejects Writes: SQLSTATE 25006<br/>Seq Synced: 66|true"]
    P19 -->|"pgoutput + FOR ALL SEQUENCES<br/>REFRESH SEQUENCES (75|true)"| SUB["PG 19.0 Logical Subscriber<br/>Writable Local Tables<br/>confl_* Stats"]
    P19 <-->|"Bidirectional Mesh (origin=none)<br/>uuidv7() + HAProxy RR"| PEER["PG 19.0 Active-Active Peer<br/>50/50 uuidv7() (ok=True)<br/>Shared-Row Drift (B2/D)"]
```

---

## 3. Implementation Modes & Topologies

| Mode | CAP / PACELC | Commit / RPO / Conflicts | PG 19.0 Docker Stack |
| :--- | :--- | :--- | :--- |
| **`pg19-standalone`** | `Single-Node (CA)` | Local WAL `fsync`, `RPO = 0` (`T16` `20/20`); `REPACK (CONCURRENTLY)` + dynamic `wal_level` | `docker-compose-pg19-streaming.yml` |
| **`pg19-async-streaming`** | `AP / PA-EL` | Async physical standby, `WAIT FOR LSN` OK, `RPO > 0` risk; standby RO (`25006`) | `docker-compose-pg19-streaming.yml` |
| **`pg19-sync-streaming`** | `CP / PC-EC` | Sync WAL (`RPO = 0`), `WAIT FOR LSN` OK; sole standby loss stalls `SyncRep` | `docker-compose-pg19-streaming.yml` |
| **`pg19-logical`** | `AP / PA-EL` | `pgoutput` + `FOR ALL SEQUENCES` / `REFRESH SEQUENCES`; `T12` diverges (`upd_n1`/`DELETED`) | `docker-compose-pg19-logical.yml` |
| **`pg19-birep`** | `AP / PA-EL` | Active-active `origin=none` + `uuidv7()` (`0` PK clash); `SERIAL` hits `23505`, shared keys drift | `docker-compose-pg19-birep.yml` |

---

## 4. Empirical Benchmarks & Verified Limits (`results/benchmark_pg19.csv` & `results/functional_limits_pg19.csv`)

All 87 `PG_SCALE=2` rows (`results/benchmark_pg19.csv`) and 87 `PG_SCALE=20` rows (`results/benchmark_optimized.csv`) ran sequentially under TLS.
Only `Avg`, `Stddev` (`0` for `sysbench`), and `p95` are recorded (`p99` latency is not measured).
See [`chart_14`](../../../assets/charts/chart_14_pg19_vs_pg18_vs_pg17_log.png) and [Ch. 15](../15_postgresql_19_clustering_and_benchmarks.md).

| Topology | `A_single_rw` TPS (`Scale=20`) | `C_multinode_ro` TPS | `E_sysbench_oltp_rw` TPS (`Scale=20`) | `E3_wo` TPS | `H_append_only_insert` TPS (`Scale=20`) | `F_wan_netem_25ms` TPS (`Scale=20`) | `T11` Bulk (`rows/s`) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`pg19-standalone`** | 807.12 (`1,797.43`) | 49,675.45 | 1,029.77 (`997.93`) | 2,064.72 | 3,143.38 (`3,741.93`) | N/A | 83,008 (`120ms`) |
| **`pg19-async-streaming`** | 654.64 (`1,471.32`) | 46,363.25 | 975.45 (`854.21`) | 1,489.11 | 2,223.59 (`2,648.89`) | 581.27 (`1,423.95`) | 66,982 (`149ms`) |
| **`pg19-sync-streaming`** | 522.88 (`905.56`) | 35,460.86 | 677.83 (`679.20`) | 1,133.04 | 1,695.89 (`1,575.84`) | 37.12 (`199.90`) | 64,184 (`156ms`) |
| **`pg19-logical`** | 776.64 (`1,607.88`) | 38,221.03 | 936.42 (`953.10`) | 1,940.99 | 2,774.20 (`3,412.19`) | 713.81 (`1,646.73`) | 75,100 (`133ms`) |
| **`pg19-birep`** | 752.48 (`1,699.28`) | 40,140.76 | 899.40 (`917.60`) | 1,716.48 | 2,335.14 (`1,945.96`) | 783.78 (`1,907.18`) | 70,158 (`143ms`) |

| Verified Probe / Limit | Empirical PG 19.0 Result (`results/functional_limits_pg19.csv`) |
| :--- | :--- |
| **Dynamic `wal_level`, `REPACK` & `WAIT`** | `effective_wal_level=replica->logical`, `REPACK (CONCURRENTLY)=PASS`, `WAIT_FOR_LSN=PASS`, `io_min_workers=2`, `io_max_workers=4` |
| **Sequences & `uuidv7()` (`L1` / `T18`)** | `FOR ALL SEQUENCES` + manual `REFRESH SEQUENCES` synced `75|true` (`next_id=76`); concurrent `SERIAL` (`L1`) hit `23505`; `uuidv7()` `50/50` OK |
| **Shared-Key Drift & `confl_*` (`B2`/`D`/`L3`)** | `pg19-birep` drifted `27,870` (`B2`), `-95,197` (`D` `PG_SCALE=2`), `-103,725` (`D` `PG_SCALE=20`); `confl_update_origin_differs=1`, `update_missing=1`, `delete_missing=1` |
| **Keyless (`L2`), DDL (`L5`) & Lag (`T15`)** | Keyless logical DML raises `55000`; no `ALTER TABLE` propagation (`TRUNCATE` OK); `T15` `p50/p95`: `0.82/1.44 ms` (`logical`), `0.85/1.40 ms` (`birep`); `5/5` `RPO=0` (`T16`) |
| **Verified SQLSTATEs** | `23505` (PK/`UNIQUE`/concurrent `SERIAL`), `25006` (RO standby), `55000` (keyless logical DML) |

---

## 5. Strengths & Weaknesses

| Strengths | Weaknesses & Operational Traps |
| :--- | :--- |
| **Online `wal_level`, `REPACK` & `WAIT FOR LSN`:** Eliminates restarts for logical slots, removes `pg_repack` dependency, and enables exact standby read waits. | **Snapshot-Only `REFRESH SEQUENCES`:** Manual `ALTER SUBSCRIPTION ... REFRESH SEQUENCES` fixes `T18` cutovers, yet live `SERIAL` writers still hit `23505`. |
| **Native `FOR ALL SEQUENCES` & Sub-ms Lag (`T15`):** Syncs subscriber sequences natively (`75|true`) and sustains `0.82–0.85 ms` logical `p50` lag (`T15`). | **No Auto Conflict Resolution or DDL:** `pg19-birep` still drifts on shared keys (`27,870` `B2`, `-95,197` `D`) without Spock/PGD/CRDTs. |
| **Adaptive AIO & `PG_SCALE=20` Gains:** `io_min=2`/`io_max=4` and `max_locks=128` boost `sysbench` (`+2.0%` to `+12.2%` vs PG 18) and `pg19-standalone` `H` (`3,741.93 TPS`). | **Unchanged Sync WAN Physics:** `pg19-sync-streaming` drops to `37.12 TPS` at `25 ms` WAN and stalls writes if its sole sync standby fails. |

---

## 6. GitHub Popularity, Git Presence & Maintenance Vitality (`results/project_popularity.csv`)

Live GitHub telemetry (`2026-12-24T19:44:06Z`, `archived = false` unless `N/A`):

| Project | Git Presence / Role | Repo (`Account / Repos`) | Stars / Forks / Watch | Commits (`Tot / 12m`) | Contrib / Issues | Lang / SPDX | Release / Last Push |
| :--- | :--- | :--- | :---: | :---: | :---: | :--- | :--- |
| **PostgreSQL Core (`#1/#15/#16/#19`)** | `Yes (Mirror)` -- `Mirror (canonical: git.postgresql.org)` | [`postgres/postgres`](https://github.com/postgres/postgres) (`Org / 6`) | 23329 / 6121 / 635 | 66389 / 3442 | 58* / 0 | C / `NOASSERTION` | `REL_19_0` / `2026-12-24T16:16:28Z` |
| **Patroni HA (`#15b` companion)** | `Yes` -- `Primary` | [`patroni/patroni`](https://github.com/patroni/patroni) (`Org / 2`) | 8910 / 1063 / 121 | 2751 / 173 | 250 / 60 | Python / `MIT` | `v5.0.0` / `2026-12-24T19:32:20Z` |

- **Maintenance Level:** **Tier S (Core)** + **Tier A (Active OSS)** -- `postgres/postgres` (`3442`/12m, `58*` mirror committers per `APP-007`) and `patroni/patroni` (`173`/12m, `250` contributors, `60` issues).
- **Currency / Freshness:** **Current -- Daily Active** -- Last push `2026-12-24T16:16:28Z` / `2026-12-24T19:32:20Z`, `3442` / `173` commits/12m, latest releases `REL_19_0` / `v5.0.0`.
- **Operational Manageability:** **Low Risk** -- Multi-vendor core and MIT HA (`v5.0.0` supports PG 19).
  Preserve `uuidv7()` and explicit `REFRESH SEQUENCES` runbooks.

---

**Navigation:** [Index](../../../README.md) | [Ch. 03a - Native & Extensions](../03a_solutions_native_and_extensions.md) | [Ch. 11 - Ecosystem Popularity](../11_ecosystem_popularity_and_vitality.md) | [Ch. 15 - PG 19 Clustering & Benchmarks](../15_postgresql_19_clustering_and_benchmarks.md) | [PG 18.6 Native](pg18_native_clustering.md) | [Version française](../../fr/solutions/pg19_native_clustering.md)
