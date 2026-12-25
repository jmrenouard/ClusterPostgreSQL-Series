# 15b — PostgreSQL 17 Physical Streaming Replication & Patroni HA

**Series:** PostgreSQL Multi-Master & Active-Active Architectures  
**Author:** Jean-Marie Renouard (`jmrenouard`) — [LightPath](https://www.lightpath.fr)  
**License:** MIT License

---

| Attribute | Value |
| :--- | :--- |
| **Catalog ID** | `#15b` (`#15 Baseline` in `results/functional_limits_matrix.csv`) |
| **Benchmark Topologies** | `pg17-async-streaming`, `pg17-sync-streaming` (`results/*.csv`); HA: `docker-compose-patroni.yml` |
| **Family / Tier** | `T1` (`pg17-async-streaming`, `Niveau 1`) & `T2` (`pg17-sync-streaming`, `Niveau 2`) |
| **Versions** | `PostgreSQL 17.11` (`postgres:17`), `Patroni + etcd v3 + HAProxy` (`patroni-rhel8-*`) |
| **CAP / PACELC** | Async: `AP / PA-EL (async standby)` \| Sync: `CP / PC-EC (sync standby)` (`RPO = 0`) |
| **License / Stack** | PostgreSQL License / MIT (Patroni) / Apache-2.0 (etcd) / GPL-2.0 (HAProxy) |
| **TDE / Encryption at Rest** | None in core (`pg_tde`/PGEE); shared KEK on WAL + LUKS/TLS ([Ch. 14](../14_transparent_data_encryption_tde.md)) |

---

## 1. Description & Role

**Physical Streaming Replication** ships 8 KiB WAL (`walsender` -> `walreceiver`), replaying heap, indexes, sequences, and DDL (`hot_standby = on`).

Runs **Async (`T1`)** or **Sync (`T2`)**, with **Patroni + etcd + HAProxy** (`docker-compose-patroni.yml`) for Raft HA (`RTO ~ 10–30 s`) and routing.

---

## 2. Architecture & Data Flow

The PoC separates raw streaming (`15434/15435`, `15432/15433`) from 7-container Patroni HA (`patroni_net`, mTLS `etcd`, REST `:8008`):

```mermaid
flowchart TB
    C["Clients"] -->|"RW :5000 / RO :5001"| HAP["haproxy-patroni<br/>RW :5000 | RO :5001 | Stats :7000"]
    HAP -->|"GET /primary :8008 SSL"| N1["node1 Primary RW :5432"]
    HAP -->|"GET /replica :8008 SSL"| N2["node2 Standby RO :5432 (25006)"]
    HAP -.->|"backup"| N3["node3 Standby RO :5432"]
    N1 -->|"8 KiB WAL (Async T1 / Sync T2)"| N2
    N1 -->|"8 KiB WAL"| N3
    N1 <-->|"Lease HTTPS :2379"| ETCD["etcd1..3 Raft DCS (mTLS :2379/:2380)"]
    N2 <--> ETCD
    N3 <--> ETCD
```

Standbys reject writes (`SQLSTATE 25006`), preventing multi-writer conflicts.

---

## 3. Operating Principles & Modes

1. **Slot & `pg_basebackup`:** `pg_basebackup -Fp -Xs -P -R -S slot_stream_standby` retains WAL on outages (`3088B` in `L7`).
2. **Commit Latency Model:**

$$
L_{\text{T1-async}} \approx L_{\text{disk}}, \qquad L_{\text{T2-sync}} \approx L_{\text{disk}} + \text{RTT}_{\text{standby}}
$$

3. **Patroni Lease:** `node1..3` run `patroni /etc/patroni.yml` (`supervisord`), renewing `etcd` lease (`ttl=30`, `loop_wait=10`, `retry_timeout=10`) with fencing.

| Mode / Parameter | Scope | Commit Path | RPO / Stall Behavior | Trade-Off |
| :--- | :--- | :--- | :--- | :--- |
| **`pg17-async-streaming`** (`T1`, PoC) | `synchronous_standby_names=''` | Local WAL flush; ships async | `RPO > 0`; zero primary stall | `542.93 TPS` (`A`); immune to `25ms` WAN (`567.81`) |
| **`pg17-sync-streaming`** (`T2`, PoC) | `synchronous_commit=on` | Primary + standby disk flush | **`RPO = 0`**; sole standby loss **stalls primary** | `482.52 TPS` (`-38.8%` vs standalone); `60.05 TPS` (`25ms`) |
| **`remote_write`** | Session / global *(Arch.)* | Standby OS `write()` (no `fsync`) | Survives PG crash; `RPO > 0` on power loss | Lower latency than `on` |
| **`remote_apply`** | Session / global *(Arch.)* | Standby replays WAL before `COMMIT` | **`RPO = 0`** + strict RO read-after-write | Highest sync latency |
| **`off` / `local`** | Session *(Arch.)* | `off`: async local; `local`: local flush only | Relaxes remote sync per tx | Non-critical write fast-path |
| **`FIRST 1` vs `ANY k`** | `synchronous_standby_names` | Priority vs `k`-of-`N` quorum | Prevents 1-standby stall when `N >= 2` | Needs >=2 standbys for HA |
| **Patroni + etcd + HAProxy** | HA Control Plane | Raft lease, `/primary` & `/replica` (`3s/fall 3/rise 2`) | Auto failover (`RTO ~ 10–30 s`) | Replaces manual `pg_promote()` |

---

## 4. Strengths & Weaknesses

| Strengths | Weaknesses & Operational Traps |
| :--- | :--- |
| **100% PG Parity:** Keyless DML (`L2`), DDL/`SAVEPOINT` (`L5`), seqs (`T18`: `66\|true`, `next_id=67`), `pg_largeobject`, exts (`L6`). | **Sync WAN & Stall (`T2`):** `25ms` WAN -> `60.05 TPS` (`-87.6%` vs LAN), `50ms` -> `17.69`; sole sync loss stalls (`L7`/`L8`). |
| **Zero Drift (`0`):** No `A`–`D` conflicts; zero `40001`; `RPO = 0` on `SIGKILL` (`T16`: `20/20`). | **Single-Writer:** Standby writes fail (`25006`, `T12`, `T13`); write scale needs sharding (`#7`) or MM. |
| **High Read Scale:** `38179.27` (async) / `34744.97 TPS` (sync) on `C`; `117421.55` / `105757.24 TPS` on `E4`. | **Binary Lockstep:** Requires identical major PG version, CPU arch, and `glibc` (cannot cross PG 15 -> 17). |
| **Fenced HA (Patroni):** `etcd` Raft election + HAProxy drop without app logic. | **Slot WAL Bloat (`L7`):** Offline slots keep WAL (`3088B` in test) without `max_slot_wal_keep_size`. |

---

## 5. Empirical Benchmark Results, Functional Limits & PoC Spec

Ran at `pg_scale = 2` (`retries_40001 = 0`, `balance_drift = 0`). Only `Avg`, `Stddev` (`0` for `sysbench`), and `p95` exist (p99 latency is unmeasured).

### Table A — Workloads (`benchmark_summary.csv`, `benchmark_extended_workloads.csv`)

| Suite (Cl/Dur) | Async TPS | Async Avg/Std/p95 (ms) | Async Comm(Fail) | Sync TPS | Sync Avg/Std/p95 (ms) | Sync Comm(Fail) | Status (Both) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `A_single_rw` (8/20s) | 542.93 | 14.719 / 18.755 / 37.536 | 10853 (0) | 482.52 | 16.559 / 14.427 / 42.646 | 9650 (0) | `PASS_SINGLE_PRIMARY` |
| `B1_disjoint_rw` (8/20s) | 546.05 | 14.621 / 17.232 / 27.852 | 10950 (0) | 515.6 | 15.494 / 11.132 / 29.992 | 10308 (0) | `PASS_SINGLE_PRIMARY` |
| `B2_overlap_rw` (8/20s) | 546.39 | 14.623 / 18.217 / 35.791 | 10926 (0) | 489.56 | 16.32 / 15.714 / 41.752 | 9791 (0) | `PASS_SINGLE_PRIMARY` |
| `C_multinode_ro` (16/20s) | 38179.27 | 0.398 / 0.169 / 0.663 | 762502 (0) | 34744.97 | 0.436 / 0.153 / 0.705 | 694048 (0) | `PASS` |
| `D_hot_conflict` (8/15s) | 2122.43 | 3.749 / 3.932 / 5.813 | 31786 (0) | 1274.59 | 6.263 / 3.676 / 9.656 | 19103 (0) | `PASS_SINGLE_PRIMARY` |
| `E_sysbench_rw` (8/20s) | 849.55 | 9.41 / 0 / 11.87 | 17014 (77) | 663.82 | 12.04 / 0 / 17.63 | 13287 (81) | `PASS` (QPS `17060.14`/`13349.30`) |
| `E2_sysbench_ro` (8/12s) | 1722.65 | 4.64 / 0 / 5.28 | 20685 (0) | 1543.31 | 5.18/0/6.55 | 18533(0) | `PASS` (QPS `27562.45`/`24693.02`) |
| `E3_sysbench_wo` (8/12s) | 1232.97 | 6.48 / 0 / 12.75 | 14804 (163) | 926.85 | 8.62/0/16.12 | 11196(116) | `PASS` (QPS `7452.14`/`5599.5`) |
| `E4_point_sel` (16/12s) | 117421.55 | 0.14 / 0 / 0.31 | 1410375 (0) | 105757.24 | 0.15/0/0.35 | 1270555(0) | `PASS` (`QPS = TPS`) |
| `H_append_only` (8/12s) | 2273.61 | 3.493 / 4.88 / 4.563 | 27236 (0) | 1207.38 | 6.612/7.695/12.917 | 14461(0) | `PASS_SINGLE_PRIMARY` |
| `F_wan_netem_25ms` (8/15s) | 567.81 | 14.069 / 16.434 / 35.27 | 8510 (0) | 60.05 | 132.38 / 93.374 / 330.722 | 910 (0) | `PASS_NETEM_25MS` |

### Table B — Concurrency & WAN Sweeps (`benchmark_concurrency_sweep.csv`, `benchmark_wan_sweep.csv`)

| Suite | Param | Async TPS | Async Avg/Std/p95 (ms) | Async Comm | Sync TPS | Sync Avg/Std/p95 (ms) | Sync Comm | Status (Both) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `G_conc_c1` (8s) | 1 cl | 335.88 | 2.968 / 2.163 / 4.08 | 2684 | 215.59 | 4.631/3.967/6.408 | 1722 | `PASS` |
| `G_conc_c4` (8s) | 4 cl | 560.92 | 7.114 / 10.447 / 11.505 | 4481 | 291.54 | 13.695/14.114/40.13 | 2328 | `PASS` |
| `G_conc_c8` (8s) | 8 cl | 525.32 | 15.204 / 15.372 / 38.671 | 4195 | 410.45 | 19.458/18.055/50.839 | 3281 | `PASS` |
| `G_conc_c16` (8s) | 16 cl | 622.56 | 25.637 / 28.548 / 73.661 | 4971 | 401.06 | 39.771/42.757/118.609 | 3205 | `PASS` |
| `G_conc_c32` (8s) | 32 cl | 539.28 | 58.608 / 70.977 / 196.517 | 4443 | 295.52 | 107.549/128.905/362.116 | 2369 | `PASS` |
| `F_wan_netem_10ms` (12s) | 10 ms | 541.19 | 14.761 / 16.926 / 37.204 | 6487 | 122.18 | 65.286 / 50.246 / 160.508 | 1470 | `PASS_NETEM_10MS` |
| `F_wan_netem_25ms` (15s) | 25 ms | 567.81 | 14.069 / 16.434 / 35.27 | 8510 | 60.05 | 132.38 / 93.374 / 330.722 | 910 | `PASS_NETEM_25MS` |
| `F_wan_netem_50ms` (12s) | 50 ms | 462.79 | 17.265 / 23.968 / 49.879 | 5549 | 17.69 | 443.824 / 438.157 / 1466.805 | 220 | `PASS_NETEM_50MS` |

### Table C — Limits (`F1`, `L1–L8`) & Probes (`T11–T18`)

| Probe | Async (`pg17-async-streaming`) | Sync (`pg17-sync-streaming`) |
| :--- | :--- | :--- |
| `F1` Health | `PASS`: `wal_level=replica sync_state=async slot_active=t rec=f/t` | `PASS`: `sync_state=sync synchronous_commit=on` |
| `L1` Serial PK | `PASS`: WAL preserves seq across `pg_promote` (`pri_lv=50 stb_lv=66 next_id=67`; 0 `23505`) | `N/A`: single primary sequence |
| `L2` Keyless | `PASS`: physical WAL replicates keyless `UPDATE`/`DELETE` atomically | `PASS`: physical WAL replicates all heap changes |
| `L3` Lost Upd | `PASS`: primary row locks (0 drift); standby rejects writes (`25006`) | `PASS`: row locks on primary (0 drift) |
| `L4` Unique | `PASS`: `23505` enforced on primary; standby RO (`25006`) | `PASS`: `23505` enforced on primary |
| `L5` DDL/Svp | `PASS`: replicates `ALTER TABLE ADD COLUMN` & `SAVEPOINT` atomically | `PASS`: replicates DDL & `SAVEPOINT` |
| `L6` PG Feat | `EXPECTED_LIMITATION`: `adv_lock`/`LISTEN` local; standby rejects `TEMP` (`25006`) | `PASS`: `adv_lock`/`LISTEN` local; standby RO |
| `L7` Outage | `PASS`: primary writable; slot `active=false`, WAL `3088B`; catchup `10/10` | `EXPECTED_LIMITATION`: primary commits block if sync standby offline (`RPO=0`) |
| `L8` Quorum | `N/A`: `AP` async continues (`RPO > 0` risk on primary crash) | `EXPECTED_LIMITATION`: `1/2` sync standby loss stalls writes unless relaxed |
| `T11` Bulk10k | `PASS`: `81101 rows/s` (`123ms`); `peer_catchup=94.6ms` | `PASS`: `76666 rows/s` (`130ms`); `peer_catchup=94.5ms` |
| `T12` Upd/Del | `PASS`: standby `DELETE` rejected (`25006`); primary serialized (`DELETED`) | `PASS`: standby `DELETE` rejected (`25006`); primary serialized (`DELETED`) |
| `T13` FK Race | `EXPECTED_LIMITATION`: `0/10` ok; `failures=25006x10` | `EXPECTED_LIMITATION`: `0/10` ok; `failures=25006x10` |
| `T14` MD5 | `PASS`: `2/2` `md5=00493e3a` (`BYTEA=65536B` JSONB/NULL/TS/UTF8) | `PASS`: `2/2` `md5=00493e3a` (`BYTEA=65536B` JSONB/NULL/TS/UTF8) |
| `T15` Vis Lag | `p50=3.77ms p95=4.46ms max=8.01ms (n=30)` | `p50=0.98ms p95=1.43ms max=1.64ms (n=30)` |
| `T16` SIGKILL | `PASS`: `peer_surv=20/20 RPO=0 RO_standby`; `post_restart=21/21` | `PASS`: `peer_surv=20/20 RPO=0 RO_standby`; `post_restart=21/21` |
| `T17` Long TX | `PASS`: `NO_DIRTY_READ`; `side_tx(102ms)`; `post_commit_vis=94ms (ok=True)` | `PASS`: `NO_DIRTY_READ`; `side_tx(94ms)`; `post_commit_vis=93ms (ok=True)` |
| `T18` Seq (50) | `PASS`: WAL synced seq (`last_value=66\|true`; safe on `pg_promote`) | `PASS`: WAL synced seq (`last_value=66\|true`; safe on `pg_promote`) |
| **SQLSTATEs** | `L1–L8: 25006` \| `T11–T18: 25006` | `L1–L8: 23505;25006` \| `T11–T18: 25006` |

### Table D — PoC Docker Stacks (`env/multi-db-docker-env/`)

| Stack | Compose & Setup | Containers, Ports & Images | Key GUCs / Config Notes |
| :--- | :--- | :--- | :--- |
| **Streaming** | `docker-compose-pg-streaming.yml` + `scripts/pg_streaming/setup_pg_streaming.sh` | `pg_stream_primary` (`15434:5432`), `pg_stream_standby` (`15435:5432`), `postgres:17` | `wal_level=replica`, `wal_keep_size=64MB`, slot `slot_stream_standby`, `hot_standby=on` |
| **Sync Pair** | `docker-compose-pg17-baseline.yml` + `scripts/bench_pg_v2_runner.sh` (`ALTER SYSTEM`; parent-repo `scripts/setup_pg17_baseline.sh`) | `pg17_sync_primary` (`15432:5432`), `pg17_sync_standby` (`15433:5432`), `postgres:17` | `synchronous_standby_names='pg17_sync_standby'`, `synchronous_commit='on'` |
| **Patroni HA** | `docker-compose-patroni.yml` + `conf/haproxy-patroni.cfg` | `etcd1..3` (`2379:2379`), `node1..3` (`5432`/`8008`), `haproxy-patroni` (`5000/5001/7000`), `patroni-rhel8-*` | mTLS `etcd`, `hostssl`/`verify-ca`; `/etc/patroni.yml` (`ttl=30/loop_wait=10/retry_timeout=10`). PgBouncer `:6432` absent in compose. |

## 6. GitHub Popularity, Git Presence & Maintenance Vitality (`results/project_popularity.csv`)

Live GitHub telemetry (`2026-11-20T17:26:02Z`, `archived = false` unless `N/A`):

| Project | Git Presence / Role | Repo (`Account / Repos`) | Stars / Forks / Watch | Commits (`Tot / 12m`) | Contrib / Issues | Lang / SPDX | Release / Last Push |
| :--- | :--- | :--- | :---: | :---: | :---: | :--- | :--- |
| **PostgreSQL Core** | `Yes (Mirror)` -- Mirror (canonical: git.postgresql.org) | [`postgres/postgres`](https://github.com/postgres/postgres) (`Org / 6`) | 22894 / 6123 / 589 | 66091 / 3446 | 58 / 0 | C / `NOASSERTION` | `REL_19_0` / `2026-11-20T16:52:40Z` |
| **Patroni HA** | `Yes` -- Primary | [`patroni/patroni`](https://github.com/patroni/patroni) (`Org / 1`) | 8847 / 1049 / 124 | 2713 / 142 | 246 / 68 | Python / `MIT` | `v4.1.5` / `2026-11-20T17:03:56Z` |

- **Maintenance Level:** **Tier S (Core)** -- `postgres/postgres` (`3446` commits/12m) & `patroni/patroni` (**Tier A (Active OSS)**, `142` commits/12m, `246` contributors).
- **Currency / Freshness:** **Current -- Daily Active** -- Last push `2026-11-20T16:52:40Z` / `2026-11-20T17:03:56Z`, `3446` / `142` commits/12m, latest release `REL_19_0` / `v4.1.5`.
- **Operational Manageability:** **Low Risk** -- Multi-vendor core and MIT HA plane, requiring teams to manage `max_slot_wal_keep_size` and `etcd` quorum.

---

**Navigation:** [Index](../../../README.md) · [Ch. 03a — Native & Extensions](../03a_solutions_native_and_extensions.md) · [Ch. 10 — Streaming vs Logical vs Multi-Master](../10_streaming_vs_logical_vs_multimaster.md) · [Version française](../../fr/solutions/pg17_physical_streaming_patroni.md)
