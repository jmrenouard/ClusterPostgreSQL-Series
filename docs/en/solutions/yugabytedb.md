# 5 — YugabyteDB (Distributed SQL: YSQL PG Fork + DocDB Per-Tablet Raft)

**Series:** PostgreSQL Multi-Master & Active-Active Architectures  
**Author:** Jean-Marie Renouard (`jmrenouard`) — [LightPath](https://www.lightpath.fr)  
**License:** MIT License

---

| Attribute | Value |
| :--- | :--- |
| **Catalog ID** | `#5` (`YugabyteDB 2026.1.3 DocDB Raft (#5)` in `results/functional_limits_matrix.csv`) |
| **Benchmark Topology ID** | `yugabyte` (`results/*.csv`) |
| **Family / Tier** | `T5` — Distributed Consensus SQL (`Niveau 5`) |
| **Versions** | `YugabyteDB 2026.1.3.3-b3`, YSQL `15.12-YB-2026.1.3.3-b0` (`PG 15` C fork + C++ `DocDB`) |
| **CAP / PACELC Profile** | `CP / PC-EC` (`3 (RF=3 YSQL)` — per-tablet Raft `RF=3`, HLC bounded) |
| **License / Deployment** | Apache 2.0 / 3 YB + `haproxy_yugabyte` (`docker-compose-yugabyte.yml`) |
| **TDE / Encryption at Rest** | **Built-in OSS (`DocDB`)**: Universe Key + tablet DEKs, encrypted WAL & `yb_backup` ([Ch. 14](../14_transparent_data_encryption_tde.md)) |

---

## 1. Technology Description & What It Does

**YugabyteDB** is an open-source distributed SQL engine.
It pairs a **forked PostgreSQL 15 C query layer (`YSQL`)** with **DocDB**, a C++ storage engine built on **RocksDB** and per-tablet **Raft** (`RF = 3`).
Every node runs `yb-master` and `yb-tserver` processes, allowing any node to accept active-active reads and writes while routing operations to each tablet's Raft leader.

Unlike `#6 CockroachDB` (clean-room Go SQL over `pgwire`), reusing PostgreSQL's C parser, planner, and PL/pgSQL executor preserves triggers, `TEMP TABLE`, `pg_trgm`, `uuid-ossp`, and `pgvector`.
Furthermore, YSQL defaults to **`READ COMMITTED` Wait-on-Conflict** pessimistic locking, eliminating `40001` retry storms observed under optimistic `SERIALIZABLE` engines.

---

## 2. Architecture & Data Flow

In `env/multi-db-docker-env/docker-compose-yugabyte.yml`, three `yugabyted` containers (`yb_node1..3`) span `zone1..zone3` on `yb_net` (`RF=3`, `ysql_num_shards_per_tserver=1`), fronted by `haproxy_yugabyte` (`:15470`, HTTP `:9000 /api/v1/health-check`):

```mermaid
flowchart TB
    C["Active-Active Clients"] -->|"YSQL :15470->5433"| HAP["haproxy_yugabyte<br/>HTTP :9000 /api/v1/health-check"]
    HAP --> N1["yb_node1 (zone1)<br/>YSQL 15.12-YB-2026.1.3.3-b0 | RF=3"]
    HAP --> N2["yb_node2 (zone2)<br/>YSQL 15.12-YB-2026.1.3.3-b0 | RF=3"]
    HAP --> N3["yb_node3 (zone3)<br/>YSQL 15.12-YB-2026.1.3.3-b0 | RF=3"]
    N1 <-->|"Per-Tablet Raft RF=3 + HLC + 2PC"| N2
    N2 <-->|"Per-Tablet Raft RF=3 + HLC + 2PC"| N3
    N1 <-->|"Per-Tablet Raft RF=3 + HLC + 2PC"| N3
```

Multi-writer suites (`B1`–`D`, `H`) drive `yb-node1` and `yb-node2` (`user=yugabyte`) while `yb-node3` votes in Raft quorum.
Then `conv_chk` verifies all 3 nodes and `tc netem` delays `yb_node2` and `yb_node3`.

---

## 3. Operating Principles & Implementation Modes

1. **Per-Tablet Raft & HLC Ordering:** Tables shard into tablets replicated with Raft (`RF = 3`).
  Hybrid Logical Clocks (HLC, `--max_clock_skew_usec` default `500 ms`) order distributed reads/writes without central locking, while cross-tablet mutations execute distributed 2PC intents inside `DocDB`.
2. **Commit Latency Model:**

$$
L_{\text{T5-yb-1tablet}} \approx L_{\text{disk-leader}} + \text{RTT}_{\text{Raft-quorum}}, \qquad L_{\text{T5-yb-2PC}} \approx L_{\text{disk}} + 2 \cdot \text{RTT}_{\text{Raft-quorum}} + \text{HLC}_{\text{wait}}
$$

3. **Isolation, Colocation & Sequences:** Default `READ COMMITTED` uses **Wait-on-Conflict** (`0` `40001` retries in `A`–`H`).
  `REPEATABLE READ` and `SERIALIZABLE` abort conflicts with `40001` (`L3`).
  Default sequence `CACHE 100` pre-allocates 100-ID blocks per node (`T18` `next_id=101` on `node2` vs `CACHE 1` `1.89 ms`).

| Mode / Feature | Scope | Mechanics & Key Strategy | Conflict / Failover Impact | Trade-Off |
| :--- | :--- | :--- | :--- | :--- |
| **`READ COMMITTED` Wait-on-Conflict** *(PoC Default)* | `iso=read_committed` (`F1`) | Pessimistic DocDB row lock queue waits for conflicting TX commit | **`0` `40001` retries** (`A`–`H`), `0` drift, `1` failed `E_sysbench_oltp_rw` | Higher tail wait under hot contention vs abort |
| **`REPEATABLE READ` / `SERIALIZABLE`** *(PoC `L3`)* | Explicit `BEGIN ISOLATION LEVEL` | Optimistic SI / SSI checks using HLC and provisional intents | `L3` hits `8x` raw `40001`; converges `bal=1100` after `33` retries | Requires client `40001` retry loop |
| **Hash Sharding vs. Colocation** *(PoC `1` shard/ts)* | `ysql_num_shards_per_tserver=1` | Hash distributes rows (`pgbench_history` `hid BIGSERIAL PK`); colocation groups tables | Colocated single-tablet DML avoids 2PC RPCs (`H` `3,098.21 TPS`) | Cross-tablet TX incurs 2PC intent overhead |
| **Global Sequences** *(`CACHE 100` vs `CACHE 1`)* | `CREATE SEQUENCE` (`L1`/`T18`) | YSQL defaults to `CACHE 100` (`1.98 ms`); `CACHE 1` allocates from master (`1.89 ms`) | Zero `23505` PK collisions (`T18` `node2` allocates `next_id=101`) | `CACHE 100` leaves ID gaps across nodes |
| **xCluster Async DR** *(Arch. — Not in PoC)* | Cross-cluster replication | Asynchronous CDC stream between two independent YugabyteDB universes | Converts inter-DC path to `AP / PA-EL` (survives region loss) | `RPO > 0`; loses cross-region linearizability |
| **Geo-Partitioning** *(Arch. — Not in PoC)* | Row-level tablespaces | Pins partitions/tablets and Raft leaders to specific `cloud.region.zone` | Keeps regional reads/writes low-latency within regulatory zones | Cross-region joins/writes still pay WAN RTT |

---

## 4. Strengths & Weaknesses

| Strengths | Weaknesses & Operational Traps |
| :--- | :--- |
| **Pessimistic `READ COMMITTED` (`0` Retries):** Delivers `1.2x` CockroachDB TPS in `A` (`172.04` vs `145.25`), `1` failed in `E` (`115.72 TPS`), and `0` drift across `A`/`B1`/`B2`/`D`/`H`. | **Severe WAN Consensus Collapse (`Suite F`):** Drops `-96.0%` at `25 ms` (`6.85 TPS`, `p95=2,984.066 ms`) and `3.36 TPS` at `50 ms` (`p95=4,962.905 ms`). |
| **Strong Append, Read & Catch-Up Speed:** Hits `3,098.21 TPS` (`H`), `11,582.07 TPS` (`C`), `12,080.84 TPS` (`E4`), `37,327 rows/s` (`T11`, `694.3 ms`), `T15` `p50=1.83 ms` / `p95=2.10 ms`. | **Heavy RAM Footprint & Saturation (`G_conc`):** Needs `3072m` cap (`512 MiB` master + `1536 MiB` tserver), `G_conc` peaks `c=4` (`174.11 TPS`) -> `102.56` (`c=32`, `p95=707.159 ms`). |
| **Broad YSQL Extension Parity (`L6`):** `TEMP TABLE`, `pg_trgm`, `uuid-ossp`, `vector`, `pg_try_advisory_lock(42)` (single-node probed), `L5` DDL + `SAVEPOINT`, `T13` FK `10/10`, `L2` keyless OK. | **`LISTEN/NOTIFY` Disabled & `E3`/`RR` Limits:** `LISTEN` fails `0A000`; `REPEATABLE READ` hits `8x` `40001` (`L3`, `33` retries); `E3` recorded `tx_failed=1`. |
| **Zero-RPO Raft Resilience (`L7`/`T16`):** Survives `1/3` node stop (`L7` `bal=500`) and `SIGKILL` (`T16` `20/20` RPO=0, `21/21` post-restart), plus global `23505` (`L4`). | **Majority Quorum Halt (`L8`) & `T18` Cache Gaps:** Losing `2/3` nodes halts YSQL (`connection timeout`); default `CACHE 100` skips to `next_id=101` on `node2` (`T18`). |

---

## 5. Empirical Benchmark Results, Functional Limits & PoC Spec

V1/V2 ran at `pg_scale = 2` (`retries_40001 = 0`).
V5 (`PG_SCALE=20`, Ch. 13) hits `296.80` (`A`), `3,117.98` (`H`), `566.21` (`G_c32`), `19.70` (`F_25ms`), `71.80` (`E`, `retries_40001=1`).
Only `Avg`, `Stddev` (`0` sysbench), and `p95` are measured (`p99` latency not recorded).

### Table A — Core & Extended Workloads (`benchmark_summary.csv`, `benchmark_extended_workloads.csv`)

| Suite | Cl / Dur | TPS | QPS | Avg / Stddev / p95 (ms) | Committed (Fail) | Drift | Status |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `A_single_rw` | 8 / 20s | 172.04 | N/A | 46.418 / 33.595 / 111.821 | 3438 (0) | 0 | `PASS_CONVERGED` |
| `B1_disjoint_rw` | 8 / 20s | 168.2 | N/A | 47.506 / 32.538 / 108.039 | 3359 (0) | 0 | `PASS_CONVERGED` |
| `B2_overlap_rw` | 8 / 20s | 154.98 | N/A | 51.516 / 50.8 / 160.625 | 3099 (0) | 0 | `PASS_CONVERGED` |
| `C_multinode_ro` | 16 / 20s | 11582.07 | N/A | 1.373 / 0.385 / 2.012 | 230829 (0) | 0 | `PASS` |
| `D_hot_conflict` | 8 / 15s | 741.05 | N/A | 10.775 / 5.027 / 16.924 | 11084 (0) | 0 | `PASS_CONVERGED` |
| `E_sysbench_oltp_rw` | 8 / 20s | 115.72 | 2315.19 | 68.96 / 0 / 90.78 | 2325 (1) | 0 | `PASS` |
| `E2_sysbench_oltp_ro` | 8 / 12s | 221.97 | 3551.58 | 36.01 / 0 / 45.79 | 2671 (0) | 0 | `PASS` |
| `E3_sysbench_oltp_wo` | 8 / 12s | 381.18 | 2287.28 | 20.94 / 0 / 31.37 | 4588 (1) | 0 | `PASS` |
| `E4_sysbench_point_select` | 16 / 12s | 12080.84 | 12080.84 | 1.32 / 0 / 1.86 | 145062 (0) | 0 | `PASS` |
| `H_append_only_insert` | 8 / 12s | 3098.21 | N/A | 2.569 / 0.956 / 3.203 | 36981 (0) | 0 | `PASS_CONVERGED` |
| `F_wan_netem_25ms` | 8 / 15s | 6.85 | N/A | 1131.759 / 1057.631 / 2984.066 | 110 (0) | 0 | `PASS_NETEM_25MS` |

### Table B — Concurrency & WAN Latency Sweeps (`benchmark_concurrency_sweep.csv`, `benchmark_wan_sweep.csv`)

| Sweep Suite | Param | TPS | Avg / Stddev / p95 (ms) | Committed | Status |
| :--- | :---: | :---: | :---: | :---: | :--- |
| `G_conc_c1` (8s) | 1 cl | 83.08 | 12.019 / 4.376 / 14.904 | 663 | `PASS` |
| `G_conc_c4` (8s) | 4 cl | 174.11 | 22.898 / 14.9 / 47.316 | 1394 | `PASS` |
| `G_conc_c8` (8s) | 8 cl | 126.2 | 63.069 / 60.229 / 182.931 | 1010 | `PASS` |
| `G_conc_c16` (8s) | 16 cl | 130.47 | 121.604 / 106.68 / 328.136 | 1045 | `PASS` |
| `G_conc_c32` (8s) | 32 cl | 102.56 | 306.29 / 225.238 / 707.159 | 831 | `PASS` |
| `F_wan_netem_10ms` (12s) | 10 ms | 16.05 | 487.863 / 460.993 / 1454.247 | 200 | `PASS_NETEM_10MS` |
| `F_wan_netem_25ms` (15s) | 25 ms | 6.85 | 1131.759 / 1057.631 / 2984.066 | 110 | `PASS_NETEM_25MS` |
| `F_wan_netem_50ms` (12s) | 50 ms | 3.36 | 2150.232 / 1472.219 / 4962.905 | 48 | `PASS_NETEM_50MS` |

### Table C — Functional Limits (`F1`, `L1–L8`) & Extended Probes (`T11–T18`)

| Probe | Observed Empirical Result |
| :--- | :--- |
| `F1` Health | `PASS: PG 15.12-YB-2026.1.3.0` (`v2.8.0`: `15.12-YB-2026.1.3.3-b0`) `srv=3 rf=3 iso=read_committed` |
| `L1` Serial PK | `PASS: seq cache=1 1.89ms cache=100 1.98ms` |
| `L2` Keyless Table | `PASS: keyless and upfront bigserial PK both work` |
| `L3` Lost Update | `PASS with retry: RR raw hit 8x 40001; retry converged bal=1100 (33 retries)` |
| `L4` Unique Conf. | `PASS: global SQLSTATE 23505 enforced across nodes` |
| `L5` DDL & Savept | `PASS: ALTER TABLE ADD COLUMN visible on node3; tx DDL and SAVEPOINT OK` |
| `L6` PG Features | `PASS: temp adv_lock pg_trgm uuid-ossp vector OK; LISTEN/NOTIFY=ERR(0A000 disabled)` *(advisory lock probed on node1 only)* |
| `L7` Node Outage | `PASS: 1/3 node down survives (RPO=0 bal=500)` |
| `L8` Quorum Loss | `EXPECTED_LIMITATION: 2/3 down lost Raft quorum -> HALTED (connection timeout); recovers` |
| `T11` Bulk 10k | `PASS: 37327 rows/s (268ms); peer_catchup=694.3ms` |
| `T12` Upd vs Del | `PASS: consensus (upd=OK del=OK) nodes=DELETED/DELETED/DELETED` |
| `T13` FK Race | `PASS: 10/10 immediate cross-node child inserts consistent (0 FK errors)` |
| `T14` Rich MD5 | `PASS: 3/3 identical md5=00493e3a (BYTEA=65536B JSONB/NULL/TS/UTF8)` |
| `T15` Vis. Lag | `p50=1.83ms p95=2.10ms max=36.32ms (n=30)` |
| `T16` SIGKILL RPO | `PASS: peer_surv=20/20 RPO=0 peer_write_OK; post_restart=21/21` |
| `T17` Long Open TX | `PASS: NO_DIRTY_READ; side_tx_unblocked(141ms); post_commit_vis=195ms (ok=True)` |
| `T18` Seq Sync (50) | `PASS: global sequence safe on node2 (next_id=101; zero 23505)` |
| **Verified SQLSTATEs** | `L1–L8: 40001;23505;0A000` \| `T11–T18: NONE` |

### Table D — PoC Docker Specification (`env/multi-db-docker-env/`)

| Parameter | PoC Setting / Observation |
| :--- | :--- |
| **Compose & Scripts** | `docker-compose-yugabyte.yml` + `scripts/yugabyte/setup_yugabyte.sh` + `tests/test_yugabyte.sh` |
| **Nodes & Ports** | `haproxy_yugabyte` (`15470:5433`, `:15479:8404`, HTTP `:9000/api/v1/health-check`), `yb_node1..3` (`15471..15473:5433`, UI `17001:7000`) |
| **Image & Resources** | `yugabytedb/yugabyte:2026.1.3.3-b3`, `haproxy:lts-alpine`, `mem_limit: 3072m`, master `512 MiB`, tserver `1536 MiB`, bridge `yb_net` |
| **Key Flags & Setup** | `yugabyted start --insecure --fault_tolerance=zone`, `yb_enable_read_committed_isolation=true`, `enable_wait_queues=true`, `ysql_num_shards_per_tserver=1`, `yb_servers() == 3`, `hid BIGSERIAL PK` |

## 6. GitHub Popularity, Git Presence & Maintenance Vitality (`results/project_popularity.csv`)

Live GitHub telemetry (`2026-12-24T19:44:06Z`, `archived = false` unless `N/A`):

| Project | Git Presence / Role | Repo (`Account / Repos`) | Stars / Forks / Watch | Commits (`Tot / 12m`) | Contrib / Issues | Lang / SPDX | Release / Last Push |
| :--- | :--- | :--- | :---: | :---: | :---: | :--- | :--- |
| **YugabyteDB (#5)** | `Yes` -- `Primary` | [`yugabyte/yugabyte-db`](https://github.com/yugabyte/yugabyte-db) (`Org / 317`) | 10709 / 1426 / 222 | 42939 / 6191 | 1243 / 10476 | C / `NOASSERTION` | `v2026.1.3.3` / `2026-12-24T19:35:51Z` |

- **Maintenance Level:** **Tier A (Active OSS)** -- `yugabyte/yugabyte-db` logs `6,191` commits/12m (`42,939` total, `1,243` contributors, `10,709` stars, `10,476` open issues).
- **Currency / Freshness:** **Current -- Daily Active** -- Last push `2026-12-24T19:35:51Z`, `6,191` commits/12m, latest release `v2026.1.3.3`.
- **Operational Manageability:** **Moderate** -- High engineering velocity (Apache 2.0 core, SPDX `NOASSERTION`).
  A `2 GiB`/node RAM floor and WAN sensitivity remain key ops constraints.

---

**Navigation:** [Index](../../../README.md) · [Ch. 03b — Distributed, Triggers & Cloud](../03b_solutions_distributed_triggers_cloud.md) · [Ch. 10 — Streaming vs Logical vs Multi-Master](../10_streaming_vs_logical_vs_multimaster.md) · [Version française](../../fr/solutions/yugabytedb.md)
