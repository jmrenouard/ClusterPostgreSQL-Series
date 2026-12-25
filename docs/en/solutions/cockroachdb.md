# 6 — CockroachDB (Distributed SQL: Go PG-Wire + Pebble Multi-Raft Serializable)

**Series:** PostgreSQL Multi-Master & Active-Active Architectures  
**Author:** Jean-Marie Renouard (`jmrenouard`) — [LightPath](https://www.lightpath.fr)  
**License:** MIT License

---

| Attribute | Value |
| :--- | :--- |
| **Catalog ID** | `#6` (`CockroachDB v26.4 Pebble Raft (RF=3)` / `V1`: `v24.3.0`) |
| **Benchmark Topology ID** | `cockroach` (`cockroach-rc` for `READ COMMITTED` in V5 `results/*.csv`) |
| **Family / Tier** | `T5` — Distributed Consensus SQL (`Niveau 5`) |
| **Versions** | `CockroachDB v26.4.3` (`latest-v26.4`, PG-wire `18.0.0` / `V1`: `v24.3.0`), `HAProxy` (`lts-alpine`) |
| **CAP / PACELC Profile** | `CP / PC-EC` (`3 (RF=3 SQL)` — Multi-Raft per `64 MiB` Range `RF=3`, HLC bounded) |
| **License / Deployment** | BSL 1.1 / Enterprise / 4 containers (`docker-compose-cockroach.yml`) |
| **TDE / Encryption at Rest** | **Enterprise / Cloud only**: Store Keys + KMS (`KMIP`/cloud) over Pebble/Raft ([Ch. 14](../14_transparent_data_encryption_tde.md)) |

---

## 1. Technology Description & What It Does

**CockroachDB** is a Go SQL engine (`pgwire` `18.0.0`) over **Pebble** LSM and **Multi-Raft** `64 MiB` Ranges (`RF = 3`). `V2`/`T11–T18`/`V5` ran on `v26.4.3` (`V1 L1–L8` on `v24.3.0`), using `_sql_seed` (`generate_series` + `ANALYZE`) because `v26.4.3` rejects `pgbench` `COPY FREEZE`.

Unlike `#5 YugabyteDB` (PG 15 C fork), CockroachDB defaults to **`SERIALIZABLE`** MVCC, lacks C extensions, and needs `40001` retries.

---

## 2. Architecture & Data Flow

In `docker-compose-cockroach.yml`, `haproxy_cockroach` (`:15480:26257`, `httpchk :8080/health?ready=1`, stats `:15489:8404`) fronts three TLS `RF=3` nodes (`crdb_node1..3`, `--cache=1GiB`, `--max-sql-memory=1GiB`, `3072m`):

```mermaid
flowchart TB
    C["Active-Active Clients"] -->|"pgwire 127.0.0.1:15480->26257"| HAP["haproxy_cockroach (lts-alpine)<br/>httpchk :8080/health | Stats :15489->8404"]
    HAP -->|"TLS :15481->26257 | UI :18081"| N1["crdb_node1 (v26.4.3 | Pebble)<br/>Go SQL + Leaseholder | RF=3"]
    HAP -->|"TLS :15482->26257"| N2["crdb_node2 (v26.4.3 | Pebble)<br/>Go SQL + Leaseholder | RF=3"]
    HAP -->|"TLS :15483->26257"| N3["crdb_node3 (v26.4.3 | Pebble)<br/>Go SQL + Leaseholder | RF=3"]
    N1 <-->|"Multi-Raft 64 MiB Ranges + HLC + Parallel 2PC"| N2
    N2 <-->|"Multi-Raft 64 MiB Ranges + HLC + Parallel 2PC"| N3
    N1 <-->|"Multi-Raft 64 MiB Ranges + HLC + Parallel 2PC"| N3
```

Multi-writer runs (`B1`–`D`, `H`) route through HAProxy across `crdb_node1..3` (`conv_chk` verifies all 3 nodes, `tc netem` delays `node2`/`node3`).

---

## 3. Operating Principles & Implementation Modes

1. **Multi-Raft Ranges, Leaseholders & Parallel Commits:** Contiguous `64 MiB` ranges replicate with Raft (`RF = 3`) and HLC timestamps. Writes stage provisional MVCC intents in parallel with Raft quorum replication, saving one RTT compared to sequential 2PC.
2. **Commit Latency Model:**

$$
L_{\text{T5-crdb-1range}} \approx L_{\text{disk-leaseholder}} + \text{RTT}_{\text{Raft-quorum}}, \qquad L_{\text{T5-crdb-2PC}} \approx L_{\text{disk}} + 2 \cdot \text{RTT}_{\text{Raft-quorum}} + T_{\text{intent-wait}}
$$

3. **`SERIALIZABLE` Retries vs. `READ COMMITTED` & `unique_rowid()`:** Optimistic `SERIALIZABLE` raises `40001` (`WriteTooOldError`) on conflicting updates (`167`/`240`/`148` retries in `A`/`B1`/`B2`. `1715` aborted tx in retry-less `E_sysbench_oltp_rw`). Default `SERIAL` maps to unordered `unique_rowid()` (`17.72 ms` `L1`, `L2` hidden `rowid`).

| Mode / Feature | Scope | Mechanics & Key Strategy | Conflict / Failover Impact | Trade-Off |
| :--- | :--- | :--- | :--- | :--- |
| **`SERIALIZABLE` + `40001` Retry** *(PoC Default)* | Global MVCC + intents | Optimistic concurrency (`T17` `2.3 s` intent wait); client retries `40001` | `167`/`240`/`148` retries (`A`/`B1`/`B2`); `1715` failed in retry-less `E` | Zero anomalies; collapses if client omits retry |
| **`READ COMMITTED` (`cockroach-rc` V5)** | `sql.txn.read_committed_isolation.enabled` + role `bench` | Pessimistic locks via `ALTER ROLE bench` (off in V1/V2, on in V5) | Eliminates `40001` retries (`834->0` in `E`, `153.76 TPS`) | Relaxes serializability to read committed |
| **Follower Reads** *(Arch. — Not in PoC)* | `AS OF SYSTEM TIME follower_read_timestamp()` | Serves historical reads from closest non-leaseholder Raft replica | Offloads cross-region read RTT to local DC | Bounded staleness (~`4.8 s` behind current HLC) |
| **Multi-Region Survival & Localities** *(Arch.)* | `SURVIVE ZONE \| REGION`, `REGIONAL BY ROW`, `GLOBAL` | Pins range leaseholders/voters or replicates read-mostly `GLOBAL` tables | Automates geo-placement and regional failover | Higher write RTT for `SURVIVE REGION` quorum |
| **`unique_rowid()` vs. `SEQUENCE CACHE 1`** *(PoC `L1`/`T18`)* | `INT8 DEFAULT unique_rowid()` (`17.72 ms`) | 64-bit timestamp+node ID avoids hot index tail (`L2` hidden `rowid`) | Zero `23505`; `SEQUENCE CACHE 1` takes `46.07 ms` (`T18` `next=51`) | `unique_rowid()` is non-monotonic; `CACHE 1` slow |

---

## 4. Strengths & Weaknesses

| Strengths | Weaknesses & Operational Traps |
| :--- | :--- |
| **Strict `SERIALIZABLE` & `0` Drift:** Guarantees full serializability (`0` drift across `A`/`B1`/`B2`/`D`/`H`) and `371.27 TPS` in `D_hot_conflict` (`0` retries). | **Mandatory `40001` Retries & `E` Aborts:** `pgbench` needed `167`/`240`/`148` retries (`A`/`B1`/`B2`) and `0..300` (`G`, peaking `c=16` `165.03` -> `127.66 TPS` `c=32`); `E` failed `1715` (`2067` committed / `3,782` attempted). |
| **`RPO = 0` Multi-Raft & Read Speed:** Survives `1/3` stop (`L7` `bal=500`) and `SIGKILL` (`T16` `20/20` RPO=0, `21/21` post-restart), `9,187.31 TPS` (`C`), `9,731.32 TPS` (`E4`), `30,511 rows/s` (`T11`, `536.1 ms`). | **Zero PG C Extensions & `XCEXF`/`42601` (`L6`):** No `pgBackRest` or C extensions (`pg_trgm`/`uuid-ossp`/`vector` are Go emulations); `TEMP TABLE` fails `XCEXF` unless experimental flag set; `LISTEN` fails `42601`. |
| **Graceful WAN Curve vs. YugabyteDB:** Parallel commits retain `21.24 TPS` (`25 ms`) and `7.36 TPS` (`50 ms`), beating YugabyteDB (`6.85` / `3.36 TPS`) on WAN despite slower LAN. | **Slow Single-Row Latency & `CACHE 1` Cost:** LAN `A` hits `145.25 TPS` (`54.91 ms` avg); `SEQUENCE CACHE 1` takes `46.07 ms` (`L1`), while `unique_rowid()` is unordered. |
| **Auto Keyless `rowid` & `T18` Safety:** `L2` injects hidden `rowid`; `L4` enforces global `23505`; `L5` DDL + `SAVEPOINT` and `T13` FK `10/10` pass; `T18` yields `next_id=51`. | **Majority Quorum Halt (`L8`) & BSL Licensing:** Losing `2/3` nodes halts SQL (`57014` timeout); `cockroach.log` emits BSL enterprise throttling `NOTICE` past grace window. |

---

## 5. Empirical Benchmark Results, Functional Limits & PoC Spec

`V1/V2` ran at `pg_scale = 2` (`V5` `v26.4.3` `PG_SCALE=20` reaches `352.47` `A`, `104.67` `F_25ms`, `459.2` `G_c32`, `1,407.46` `H`, and `cockroach-rc` `153.76` `E` `rt=0`). Only `Avg`, `Stddev` (`0` for `sysbench`), and `p95` are measured (99th-percentile latency is not recorded in `results/`).

### Table A — Core & Extended Workloads (`benchmark_summary.csv`, `benchmark_extended_workloads.csv`)

| Suite | Cl / Dur | TPS | QPS | Avg / Stddev / p95 (ms) | Committed (Fail) | Drift | Status |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `A_single_rw` | 8 / 20s | 145.25 | N/A | 54.91 / 93.997 / 203.447 | 2908 (0) | 0 | `PASS_CONVERGED` |
| `B1_disjoint_rw` | 8 / 20s | 143.35 | N/A | 55.724 / 109.833 / 186.446 | 2869 (0) | 0 | `PASS_CONVERGED` |
| `B2_overlap_rw` | 8 / 20s | 139.5 | N/A | 56.814 / 98.625 / 206.04 | 2807 (0) | 0 | `PASS_CONVERGED` |
| `C_multinode_ro` | 16 / 20s | 9187.31 | N/A | 1.715 / 1.138 / 3.557 | 183571 (0) | 0 | `PASS` |
| `D_hot_conflict` | 8 / 15s | 371.27 | N/A | 21.499 / 11.499 / 44.712 | 5574 (0) | 0 | `PASS_CONVERGED` |
| `E_sysbench_oltp_rw` | 8 / 20s | 102.99 | 3677.03 | 77.53 / 0 / 204.11 | 2067 (1715) | 0 | `PASS` |
| `E2_sysbench_oltp_ro` | 8 / 12s | 649.56 | 10393.01 | 12.3 / 0 / 21.11 | 7808 (0) | 0 | `PASS` |
| `E3_sysbench_oltp_wo` | 8 / 12s | 343.83 | 2063.66 | 23.19 / 0 / 48.34 | 4144 (2) | 0 | `PASS` |
| `E4_sysbench_point_select` | 16 / 12s | 9731.32 | 9731.32 | 1.64 / 0 / 2.35 | 116829 (0) | 0 | `PASS` |
| `H_append_only_insert` | 8 / 12s | 654.63 | N/A | 12.197 / 14.186 / 17.079 | 7855 (0) | 0 | `PASS_CONVERGED` |
| `F_wan_netem_25ms` | 8 / 15s | 21.24 | N/A | 372.832 / 731.929 / 2078.042 | 325 (0) | 0 | `PASS_NETEM_25MS` |

*(Recorded `retries_40001`: `A=167`, `B1=240`, `B2=148`, `F_wan_netem_25ms=25`, `0` elsewhere. `E` logged `1715` failed tx without client retry.)*

### Table B — Concurrency & WAN Latency Sweeps (`benchmark_concurrency_sweep.csv`, `benchmark_wan_sweep.csv`)

| Sweep Suite | Param | TPS | Avg / Stddev / p95 (ms) | Committed | Status |
| :--- | :---: | :---: | :---: | :---: | :--- |
| `G_conc_c1` (8s) | 1 cl | 75.12 | 13.297 / 8.437 / 20.368 | 601 | `PASS` |
| `G_conc_c4` (8s) | 4 cl | 150.01 | 26.629 / 13.708 / 47.54 | 1201 | `PASS` |
| `G_conc_c8` (8s) | 8 cl | 129.76 | 61.375 / 97.039 / 228.718 | 1045 | `PASS` |
| `G_conc_c16` (8s) | 16 cl | 165.03 | 92.384 / 243.493 / 420.608 | 1330 | `PASS` |
| `G_conc_c32` (8s) | 32 cl | 127.66 | 227.592 / 518.237 / 1202.582 | 1043 | `PASS` |
| `F_wan_netem_10ms` (12s) | 10 ms | 40.76 | 192.537 / 360.817 / 570.44 | 507 | `PASS_NETEM_10MS` |
| `F_wan_netem_25ms` (15s) | 25 ms | 21.24 | 372.832 / 731.929 / 2078.042 | 325 | `PASS_NETEM_25MS` |
| `F_wan_netem_50ms` (12s) | 50 ms | 7.36 | 1021.872 / 1873.0 / 4647.314 | 98 | `PASS_NETEM_50MS` |

*(Recorded `retries_40001`: `G_conc_c1..c32 = 0/5/65/163/300` and `F_wan_netem_10ms/25ms/50ms = 28/25/11`.)*

### Table C — Functional Limits (`F1`, `L1–L8`) & Extended Probes (`T11–T18`)

| Probe | Observed Empirical Result |
| :--- | :--- |
| `F1` Health | `PASS: CockroachDB v26.4.3 live=3 rf3=True ui=200` *(V1 `L1–L8` on `v24.3.0`)* |
| `L1` Serial PK | `PASS: unique_rowid 17.72ms; seq cache=1 46.07ms` |
| `L2` Keyless Table | `PASS: auto-injected hidden rowid PK; upfront unique_rowid() PK works` |
| `L3` Lost Update | `PASS with retry: Serializable raw hit 9x 40001 (WriteTooOldError); retry bal=1100 (27 retries)` |
| `L4` Unique Conf. | `PASS: global SQLSTATE 23505 enforced across nodes` |
| `L5` DDL & Savept | `PASS: ALTER TABLE ADD COLUMN visible on node3; tx DDL and SAVEPOINT OK` |
| `L6` PG Features | `PARTIAL: temp_default=ERR(XCEXF); temp_exp_on adv_lock pg_trgm uuid-ossp vector=OK; LISTEN=ERR(42601)` *(advisory lock probed on node1 only)* |
| `L7` Node Outage | `PASS: 1/3 node down survives (RPO=0 bal=500)` |
| `L8` Quorum Loss | `EXPECTED_LIMITATION: 2/3 down lost Raft quorum -> HALTED (57014 timeout); recovers` |
| `T11` Bulk 10k | `PASS: 30511 rows/s (328ms); peer_catchup=536.1ms` |
| `T12` Upd vs Del | `PASS: consensus (upd=OK del=OK) nodes=DELETED/DELETED/DELETED` |
| `T13` FK Race | `PASS: 10/10 immediate cross-node child inserts consistent (0 FK errors)` |
| `T14` Rich MD5 | `PASS: 3/3 identical md5=00493e3a (BYTEA=65536B JSONB/NULL/TS/UTF8)` |
| `T15` Vis. Lag | `p50=2.38ms p95=7.30ms max=18.77ms (n=30)` |
| `T16` SIGKILL RPO | `PASS: peer_surv=20/20 RPO=0 peer_write_OK; post_restart=21/21` |
| `T17` Long Open TX | `PASS: NO_DIRTY_READ(serializable_intent_wait=2.3s); side_tx_unblocked(107ms); post_commit_vis=88ms (ok=True)` |
| `T18` Seq Sync (50) | `PASS: global sequence safe on node2 (next_id=51; zero 23505)` |
| **Verified SQLSTATEs** | `L1–L8: 40001;23505;XCEXF;42601;57014` \| `T11–T18: NONE` |

### Table D — PoC Docker & HAProxy Specification (`env/multi-db-docker-env/`)

| Parameter | PoC Setting / Observation |
| :--- | :--- |
| **Compose & Scripts** | `docker-compose-cockroach.yml` + `scripts/cockroach/setup_cockroach.sh` + `conf/haproxy/cockroach.cfg` + `tests/test_cockroach.sh` |
| **Nodes & HAProxy** | `crdb_node1..3` (`:15481..15483:26257`, UI `18081:8080`), `haproxy_cockroach` (`:15480:26257` `httpchk :8080`, stats `:15489:8404`) |
| **Image & Resources** | `cockroachdb/cockroach:latest-v26.4` (`v26.4.3`, `3072m`), `--cache=1GiB --max-sql-memory=1GiB`, `haproxy:lts-alpine`, `crdb_net` |
| **Key Flags & Setup** | `--certs-dir=/cockroach/certs --join=crdb_node1..3:26257`, `cockroach init`, `_sql_seed` (`COPY FREEZE` fix), `bench` RC role (`V5`). |

> **V5 Tuning (`v26.4.3` / `cockroach-rc`):** `v26.4.3` + HAProxy `:15480` + role `bench` RC (Ch. 13, `RCA-036`).

## 6. GitHub Popularity, Git Presence & Maintenance Vitality (`results/project_popularity.csv`)

Live GitHub telemetry (`2026-12-24T19:44:06Z`, `archived = false` unless `N/A`):

| Project | Git Presence / Role | Repo (`Account / Repos`) | Stars / Forks / Watch | Commits (`Tot / 12m`) | Contrib / Issues | Lang / SPDX | Release / Last Push |
| :--- | :--- | :--- | :---: | :---: | :---: | :--- | :--- |
| **CockroachDB (#6)** | `Yes` -- `Primary` | [`cockroachdb/cockroach`](https://github.com/cockroachdb/cockroach) (`Org / 229`) | 32747 / 4204 / 712 | 119001 / 6437 | 1124 / 7697 | Go / `NOASSERTION` | `v25.4.24` / `2026-12-17T19:10:53Z` |

- **Maintenance Level:** **Tier A (Active OSS)** -- `cockroachdb/cockroach` logs `6,437` commits/12m (`119,001` total, `1,124` contributors, `32,747` stars, `7,697` open issues).
- **Currency / Freshness:** **Current -- High Velocity** -- Last push `2026-12-17T19:10:53Z`, `6,437` commits/12m, latest release `v25.4.24`.
- **Operational Manageability:** **Moderate** -- High Go engineering velocity (`BSL 1.1`, `NOASSERTION` SPDX) requires `40001` retry logic and lacks PG C extensions.

---

**Navigation:** [Index](../../../README.md) · [Ch. 03b — Distributed, Triggers & Cloud](../03b_solutions_distributed_triggers_cloud.md) · [Ch. 10 — Streaming vs Logical vs Multi-Master](../10_streaming_vs_logical_vs_multimaster.md) · [Version française](../../fr/solutions/cockroachdb.md)
