# 7 — Citus (Distributed Sharded PostgreSQL Extension — Coordinator + Workers + 2PC)

**Series:** PostgreSQL Multi-Master & Active-Active Architectures  
**Author:** Jean-Marie Renouard (`jmrenouard`) — [LightPath](https://www.lightpath.fr)  
**License:** MIT License

---

| Attribute | Value |
| :--- | :--- |
| **Catalog ID** | `#7` (`Citus 15.0.0 Distributed PostgreSQL 19` / `V1`: `14.2.0 PG 17`) |
| **Benchmark Topology ID** | `citus` (`results/*.csv`) |
| **Family / Tier** | `T5` — Sharded MPP / Distributed 2PC (`Niveau 5`) |
| **Versions** | `PostgreSQL 19.0` (`citusdata/citus:15.0.0-pg19`), `Citus 15.0.0`, `HAProxy` (`haproxy:lts-alpine`) |
| **CAP / PACELC Profile** | `CP / PC-EC` (`CP (Coord SPOF / 2PC)` — single coordinator + 2PC; MX optional) |
| **License / Deployment** | AGPLv3 / GPL-2.0 (HAProxy) / 4 containers (`docker-compose-citus.yml`) |
| **TDE / Encryption at Rest** | None in OSS (`pg_tde` opt.); OS/LUKS or Azure CMK + 2PC TLS + `pgBackRest` AES ([Ch. 14](../14_transparent_data_encryption_tde.md)) |

---

## 1. Technology Description & What It Does

**Citus** is a PostgreSQL C extension (AGPLv3) turning instances into a sharded **Coordinator + Workers** cluster (`citus_add_node`).
It intercepts planner/executor hooks to route queries to shards with `max_prepared_transactions > 0` (`15.0.0-pg19` for `V2`/`T11–T18`/`V5`, `14.2.0-pg17` for `V1 L1–L8`).

Tables span three classes: **Hash-Distributed** (`create_distributed_table`), **Reference** (`create_reference_table`, 2PC-replicated), and **Coordinator-Local**.
Unlike `#5 YugabyteDB` or `#6 CockroachDB`, Citus keeps 100% PG 19 shard semantics without default inter-worker Raft.

---

## 2. Architecture & Data Flow

In `docker-compose-citus.yml`, `haproxy_citus` (`127.0.0.1:15495->5432`) proxies to `citus_coord` (`127.0.0.1:15490->5432`, `groupid=0`, `shouldhaveshards=f`), routing 1PC/2PC queries to `citus_worker1` (`groupid=1`) and `citus_worker2` (`groupid=2`) over `citus_net` (`citus.shard_count=32`, TLS `verify-ca`):

```mermaid
flowchart TB
    C["Application Clients (Single Entry)"] -->|"TCP 127.0.0.1:15495->5432"| HAP["haproxy_citus (lts-alpine)<br/>pgsql-check | Stats :15499->8404"]
    HAP -->|"TCP 15490->5432"| COORD["citus_coord (PG 19.0 + Citus 15.0.0)<br/>groupid=0 | shouldhaveshards=f | Local Tables"]
    COORD -->|"1PC Shard / 2PC PREPARE + Ref Sync<br/>libpq via .pgpass + TLS"| W1["citus_worker1 (PG 19.0 + Citus 15.0.0)<br/>127.0.0.1:15491->5432 | groupid=1 | Shards + Ref"]
    COORD -->|"1PC Shard / 2PC PREPARE + Ref Sync<br/>libpq via .pgpass + TLS"| W2["citus_worker2 (PG 19.0 + Citus 15.0.0)<br/>127.0.0.1:15492->5432 | groupid=2 | Shards + Ref"]
```

In the PoC, **Citus MX** (`start_metadata_sync_to_node`) stays disabled, so `B1`–`D` and `H` run through `citus_coord` only.
Then `tc netem` adds WAN egress delay onto `citus_worker1` and `citus_worker2`.

---

## 3. Operating Principles & Implementation Modes

1. **1PC vs. 2PC Routing:** Queries filtered on the distribution key (`D_hot_conflict` colocated on `aid`, `H_append_only_insert`) push down in 1PC.
  Multi-key TPC-B (`A`, `B1`, `B2`, `F`) spans `accounts(aid)`, `tellers(tid)`, and `branches(bid)`, forcing **2PC (`PREPARE TRANSACTION` / `COMMIT PREPARED`)**.
2. **Commit Latency Model:**

$$
L_{\text{T5-citus-1PC}} \approx L_{\text{disk}} + \text{RTT}_{\text{coord-worker}}, \qquad L_{\text{T5-citus-2PC}} \approx L_{\text{disk}} + 3 \cdot \text{RTT}_{\text{coord-worker}}
$$

3. **Schema Rules (`0A000`), Colocation & MX:** `PRIMARY KEY`/`UNIQUE` on distributed tables must include the shard key (`0A000` otherwise, `L2`/`L4`).
  Colocated tables support distributed FKs (`T13`: `10/10`).
  Optional **Citus MX** syncs metadata to workers.

| Mode / Table Type | Scope | Mechanics & Key Strategy | Conflict / Failover Impact | Trade-Off |
| :--- | :--- | :--- | :--- | :--- |
| **Hash-Distributed (1PC)** *(PoC `D`/`H`)* | `create_distributed_table(..., col)` | Single-shard pushdown (`citus.shard_count=32`), colocated FKs (`T13`) | Native PG row locks, `0` drift, zero 2PC lock overhead | Requires shard key in `WHERE`, `PK`, and `UNIQUE` |
| **Hash-Distributed (2PC)** *(PoC `A`/`B1`/`B2`)* | Multi-shard DML | Coordinator runs `PREPARE TRANSACTION` / `COMMIT PREPARED` across workers | Atomic `0` drift (`PASS_CONVERGED`); `RR` raises `40001` (`L3`) | `-62.9%` LAN TPC-B (`292.14` vs `788.23` standalone) & `-93.6%` WAN |
| **Reference Tables** *(PoC `L7`)* | `create_reference_table(...)` | Full table replicated synchronously to all workers using 2PC | Survives worker outage for reads (`L7`: `worker2` down, ref OK) | Writes stall if any worker is unreachable |
| **Coordinator-Local Tables** *(PoC)* | Unsharded tables on `citus_coord` | Stored solely on coordinator (`groupid=0`, `shouldhaveshards=f`) | Coordinator sequence (`L1` `1.62 ms`, `T18` `next_id=51`) | Cannot shard horizontally; coordinator SPOF |
| **Citus MX Multi-Coord** *(Arch. — Not in PoC)* | `start_metadata_sync_to_node` | Syncs shard metadata so workers act as SQL entry points (`shouldhaveshards=t`) | Removes single-coordinator SQL routing bottleneck | Still requires external HA per node; metadata sync overhead |
| **Worker/Coord Patroni HA** *(Arch. — Not in PoC)* | Per-node streaming standby | Pairs coordinator and each worker with Patroni + `etcd` | Eliminates `08006` shard outage (`T16`) & coord SPOF (`L8`, `RTO 10–30 s`) | Doubles/triples container footprint |

---

## 4. Strengths & Weaknesses

| Strengths | Weaknesses & Operational Traps |
| :--- | :--- |
| **Fast Colocated & Append Scaling:** Reaches `1,381.76 TPS` (`D`, `0` drift), `2,160.83 TPS` (`H`), `15,924.95 TPS` (`C`), `15,495.87 TPS` (`E4`), and `22,654 rows/s` bulk (`T11`). | **Cross-Shard 2PC & Concurrency Ceiling:** Multi-key TPC-B drops `-62.9%` vs standalone (`292.14` vs `788.23 TPS`); `G_conc` plateaus at `316.45` (`c=8`) -> `313.46 TPS` (`c=32`, `p95=298.299 ms`). |
| **100% Core PG 19 Isolation & `0` Drift:** `0` `40001` retries in `V1/V2` `A`–`H` (`V5` `E`/`E3`: `2`/`18`), `L3` `READ COMMITTED` serializes (`1100`), `L5` propagates `ALTER TABLE` + `SAVEPOINT`, `T13` FK `10/10`. | **Severe 2PC WAN Collapse (`Suite F`):** Drops `-93.6%` at `25 ms` WAN (`18.84 TPS`, `p95=863.507 ms`) and to `10.28 TPS` at `50 ms` (`p95=1,527.651 ms`). |
| **Rich PG Compatibility & Single Sequence:** `pg_trgm`, `uuid-ossp`, `TEMP TABLE`, `LISTEN/NOTIFY` & `pg_try_advisory_lock(42)` on coord pass (`L6`), `L1` `1.62 ms`, `T18` `next_id=51`. | **Strict `0A000` Schema Traps (`L2`/`L4`/`L6`):** Post-distribution `ADD PRIMARY KEY`/`serial` and non-dist `UNIQUE` fail `0A000`, `vector` returns `ERR(0A000)` in stock `citus:14.2.0-pg17` (`V1 L6`). |
| **Deterministic 2PC & Reference Reads (`L7`):** Guarantees `0` balance drift (`A`/`B1`/`B2`/`D`) and keeps reference + `worker1` reads online when `worker2` stops (`L7`). | **No Built-In Worker/Coord HA (`L8`/`T16`):** Coordinator outage halts queries (`L8`); `SIGKILL` `worker2` raises `08006` (`T16`, `21/21` post-restart); `E`/`E3` `6`/`66` vs `112`/`192` noise. |

---

## 5. Empirical Benchmark Results, Functional Limits & PoC Spec

`V1/V2` ran at `pg_scale = 2` (`retries_40001 = 0`).
Tuned `V5` (`PG_SCALE=20`, Ch. 13, `benchmark_optimized.csv`) reaches `449.05` `A`, `1,059.54` `G_c32`, `2,327.88` `H`, `29.17` `F_25ms`, `69.67` `E` (`rt=2`), and `532.88` `E3` (`rt=18`).
Only `Avg`, `Stddev` (`0` `sysbench`), and `p95` are measured (`p99` not recorded).

### Table A — Core & Extended Workloads (`benchmark_summary.csv`, `benchmark_extended_workloads.csv`)

| Suite | Cl / Dur | TPS | QPS | Avg / Stddev / p95 (ms) | Committed (Fail) | Drift | Status |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `A_single_rw` | 8 / 20s | 292.14 | N/A | 27.345 / 26.087 / 62.475 | 5847 (0) | 0 | `PASS_CONVERGED` |
| `B1_disjoint_rw` | 8 / 20s | 279.05 | N/A | 28.628 / 25.621 / 52.893 | 5602 (0) | 0 | `PASS_CONVERGED` |
| `B2_overlap_rw` | 8 / 20s | 285.81 | N/A | 27.959 / 30.461 / 66.962 | 5719 (0) | 0 | `PASS_CONVERGED` |
| `C_multinode_ro` | 16 / 20s | 15924.95 | N/A | 0.978 / 0.275 / 1.473 | 317959 (0) | 0 | `PASS` |
| `D_hot_conflict` | 8 / 15s | 1381.76 | N/A | 5.775 / 5.761 / 8.784 | 20719 (0) | 0 | `PASS_CONVERGED` |
| `E_sysbench_oltp_rw` | 8 / 20s | 72.58 | 1456.92 | 110.05 / 0 / 132.49 | 1460 (6) | 0 | `PASS` |
| `E2_sysbench_oltp_ro` | 8 / 12s | 65.89 | 1054.29 | 120.97 / 0 / 150.29 | 798 (0) | 0 | `PASS` |
| `E3_sysbench_oltp_wo` | 8 / 12s | 612.37 | 3696.08 | 13.05 / 0 / 18.95 | 7358 (66) | 0 | `PASS` |
| `E4_sysbench_point_select` | 16 / 12s | 15495.87 | 15495.87 | 1.03 / 0 / 1.58 | 186389 (0) | 0 | `PASS` |
| `H_append_only_insert` | 8 / 12s | 2160.83 | N/A | 3.682 / 3.29 / 5.534 | 26028 (0) | 0 | `PASS_CONVERGED` |
| `F_wan_netem_25ms` | 8 / 15s | 18.84 | N/A | 420.524 / 214.947 / 863.507 | 288 (0) | 0 | `PASS_NETEM_25MS` |

### Table B — Concurrency & WAN Latency Sweeps (`benchmark_concurrency_sweep.csv`, `benchmark_wan_sweep.csv`)

| Sweep Suite | Param | TPS | Avg / Stddev / p95 (ms) | Committed | Status |
| :--- | :---: | :---: | :---: | :---: | :--- |
| `G_conc_c1` (8s) | 1 cl | 134.52 | 7.425 / 3.651 / 11.708 | 1079 | `PASS` |
| `G_conc_c4` (8s) | 4 cl | 302.1 | 13.211 / 6.098 / 21.954 | 2420 | `PASS` |
| `G_conc_c8` (8s) | 8 cl | 316.45 | 25.22 / 16.85 / 60.227 | 2533 | `PASS` |
| `G_conc_c16` (8s) | 16 cl | 247.01 | 64.447 / 77.764 / 186.278 | 1981 | `PASS` |
| `G_conc_c32` (8s) | 32 cl | 313.46 | 101.229 / 104.365 / 298.299 | 2522 | `PASS` |
| `F_wan_netem_10ms` (12s) | 10 ms | 43.93 | 180.805 / 96.104 / 382.264 | 533 | `PASS_NETEM_10MS` |
| `F_wan_netem_25ms` (15s) | 25 ms | 18.84 | 420.524 / 214.947 / 863.507 | 288 | `PASS_NETEM_25MS` |
| `F_wan_netem_50ms` (12s) | 50 ms | 10.28 | 760.148 / 344.968 / 1527.651 | 130 | `PASS_NETEM_50MS` |

### Table C — Functional Limits (`F1`, `L1–L8`) & Extended Probes (`T11–T18`)

| Probe | Observed Empirical Result |
| :--- | :--- |
| `F1` Health | `PASS: Citus=15.0.0 (PG 19.0) active_workers=2` *(V1 `L1–L8` ran on `14.2.0-pg17`)* |
| `L1` Serial PK | `PASS: single coordinator sequence (avg 1.62ms)` |
| `L2` Keyless Table | `EXPECTED_LIMITATION: 0A000 ADD PRIMARY KEY/serial blocked post-distribution; upfront PK(aid hid) works` |
| `L3` Lost Update | `PASS: RC_bal=1100; RR raises SQLSTATE 40001 on concurrent update` |
| `L4` Unique Conf. | `EXPECTED_LIMITATION: 0A000 UNIQUE without dist key unsupported; composite (dist_key email) OK` |
| `L5` DDL & Savept | `PASS: ALTER TABLE propagated to worker shards; tx DDL and SAVEPOINT OK` |
| `L6` PG Features | `PASS: adv_lock LISTEN/NOTIFY TEMP pg_trgm uuid-ossp OK; vector=ERR(0A000)` *(advisory lock probed on coord only)* |
| `L7` Node Outage | `PARTIAL: ref reads & worker1 OK; worker2 shards error until restart` |
| `L8` Quorum Loss | `EXPECTED_LIMITATION: single coordinator outage halts distributed queries` |
| `T11` Bulk 10k | `PASS: 22654 rows/s (441ms); catchup=0ms (single-view)` |
| `T12` Upd vs Del | `PASS: consensus (upd=OK del=OK) nodes=DELETED` |
| `T13` FK Race | `PASS: 10/10 immediate cross-node child inserts consistent (0 FK errors)` |
| `T14` Rich MD5 | `PASS: 1/1 identical md5=00493e3a (BYTEA=65536B JSONB/NULL/TS/UTF8)` |
| `T15` Vis. Lag | `p50=1.21ms p95=10.87ms max=16.06ms (n=30)` |
| `T16` SIGKILL RPO | `EXPECTED_LIMITATION: worker2 SIGKILL failed query (rc=1 08006); recovered 21/21` |
| `T17` Long Open TX | `PASS: NO_DIRTY_READ; side_tx_unblocked(106ms); post_commit_vis=108ms (ok=True)` |
| `T18` Seq Sync (50) | `PASS: single sequence safe (next_id=51)` |
| **Verified SQLSTATEs** | `L1–L8: 0A000;40001` \| `T11–T18: 08006` |

### Table D — PoC Docker & HAProxy Specification (`env/multi-db-docker-env/`)

| Parameter | PoC Setting / Observation |
| :--- | :--- |
| **Compose & Scripts** | `docker-compose-citus.yml` + `scripts/citus/setup_citus.sh` + `conf/haproxy/citus.cfg` + `tests/test_citus.sh` |
| **Nodes & HAProxy** | `citus_coord` (`:15490:5432`), `citus_worker1..2` (`:15491..15492:5432`), `haproxy_citus` (`:15495:5432`, stats `:15499:8404`) |
| **Image & Resources** | `citusdata/citus:15.0.0-pg19` (`PG 19.0`, `mem_limit: 2048m`), `haproxy:lts-alpine` (`64m`), `citus_net`, TLS `verify-ca` |
| **Key GUCs & Setup** | `shared_preload_libraries=citus`, `shared_buffers=512MB`, `max_connections=200`, `citus.shard_count=32`, `citus_set_coordinator_host`, `citus_add_node`, `PK(aid, hid)` on `pgbench_history`. |

## 6. GitHub Popularity, Git Presence & Maintenance Vitality (`results/project_popularity.csv`)

Live GitHub telemetry (`2026-12-24T19:44:06Z`, `archived = false` unless `N/A`):

| Project | Git Presence / Role | Repo (`Account / Repos`) | Stars / Forks / Watch | Commits (`Tot / 12m`) | Contrib / Issues | Lang / SPDX | Release / Last Push |
| :--- | :--- | :--- | :---: | :---: | :---: | :--- | :--- |
| **Citus (#7)** | `Yes` -- `Primary` | [`citusdata/citus`](https://github.com/citusdata/citus) (`Org / 67`) | 12900 / 816 / 211 | 7418 / 217 | 154 / 507 | C / `AGPL-3.0` | `v15.0.0` / `2026-12-23T17:35:45Z` |

- **Maintenance Level:** **Tier A (Active OSS)** -- `citusdata/citus` logs `217` commits/12m (`7,418` total, `154` contributors, `12,900` stars, `507` open issues).
- **Currency / Freshness:** **Current -- Active** -- Last push `2026-12-23T17:35:45Z`, `217` commits/12m, latest release `v15.0.0`.
- **Operational Manageability:** **Moderate** -- Standard PG C extension (`AGPL-3.0`).
  It requires distribution-key schema discipline (`0A000`) and external HA (`08006`).

---

**Navigation:** [Index](../../../README.md) · [Ch. 03b — Distributed, Triggers & Cloud](../03b_solutions_distributed_triggers_cloud.md) · [Ch. 10 — Streaming vs Logical vs Multi-Master](../10_streaming_vs_logical_vs_multimaster.md) · [Version française](../../fr/solutions/citus.md)
