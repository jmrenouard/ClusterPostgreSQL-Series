# 2 — pgEdge Platform & Spock v5 (Multi-Master Logical + CRDT Delta-Apply)

**Series:** PostgreSQL Multi-Master & Active-Active Architectures  
**Author:** Jean-Marie Renouard (`jmrenouard`) — [LightPath](https://www.lightpath.fr)  
**License:** MIT License

---

| Attribute | Value |
| :--- | :--- |
| **Catalog ID** | `#2` (`pgEdge / Spock (#2)` in `results/functional_limits_matrix.csv`) |
| **Benchmark Topology IDs** | `pgedge` (default LWW), `pgedge-delta-apply` (CRDT mode in `D_hot_conflict`) |
| **Family / Tier** | `T4` — Logical Extension Multi-Master (`Niveau 4`) |
| **Versions** | `PostgreSQL 19.0` (`pgedge-postgres:19-spock5-minimal`), `Spock 5.0.15`, `Snowflake 2.6.1`, `HAProxy` (`haproxy:lts-alpine`) |
| **CAP / PACELC Profile** | `AP / PA-EL` — asynchronous 3-node active-active mesh (LWW or CRDT Delta-Apply) |
| **License / Deployment** | PostgreSQL License / GPL-2.0 (HAProxy) / 4 containers (`docker-compose-pgedge.yml`) |
| **TDE / Encryption at Rest** | None in `spock`; OS/LUKS + `verify-full` + AES repo ([Ch. 14](../14_transparent_data_encryption_tde.md)) |

---

## 1. Technology Description & What It Does

**pgEdge / Spock** (`pglogical` fork, PG 15–19) runs `spock` (`5.0.15`) for mesh, conflicts, and auto-DDL, plus `snowflake` (`2.6.1`) for 64-bit PKs (`v2.8.0`, V1/V2 baselines predated PG 19).

Unlike `#1 pg-birep` (halts on `23505`), Spock uses `last_update_wins` (`transdiscard`) or `spock.delta_apply`. `lolor` (`Ch. 03a`) stays unloaded.

---

## 2. Architecture & Data Flow

HAProxy balances TCP round-robin across `pgedge_node1..3` in a 6-sub mesh on `pgedge_net`:

```mermaid
flowchart TB
    C["Active-Active Clients"] -->|"TCP 127.0.0.1:15450->5432"| HAP["haproxy_pgedge (lts-alpine)<br/>roundrobin | Stats :8404 internal"]
    HAP -->|"RW/RO"| N1["pgedge_node1 (PG 19.0 + Spock 5.0.15)<br/>127.0.0.1:15451->5432 | snowflake.node=1"]
    HAP -->|"RW/RO"| N2["pgedge_node2 (PG 19.0 + Spock 5.0.15)<br/>127.0.0.1:15452->5432 | snowflake.node=2"]
    HAP -->|"RW/RO"| N3["pgedge_node3 (PG 19.0 + Spock 5.0.15)<br/>127.0.0.1:15453->5432 | snowflake.node=3"]
    N1 <-->|"spock_output mesh"| N2
    N2 <-->|"spock_output mesh"| N3
    N1 <-->|"spock_output mesh"| N3
```

Runs (`B1`–`D`, `H`) target `node1` and `node2` while `node3` replicates passively. Meanwhile `tc netem` delays `node2` and `node3`.

---

## 3. Operating Principles & Implementation Modes

1. **`spock_output`:** Six `spock.sub_create` links (`2/2`) decode WAL. UBI requires `output_plugin_libraries=pgoutput,spock_output` and `scram-sha-256` (`42501` fix).
2. **Commit Latency Model:**

$$
L_{\text{T4-pgedge}} \approx L_{\text{disk}} \quad (\text{local WAL fsync; peer apply and } \Delta\text{-merge are async})
$$

3. **LWW, CRDT & DDL:** With `track_commit_timestamp=on`, `last_update_wins` arbitrates (`spock.resolutions`), `transdiscard` logs `23505` (`spock.exception_log`), and `delta_apply` merges $\Delta = v_{\text{new}} - v_{\text{old}}$.

| Mode / Option | Scope | Mechanics & Key Strategy | Conflict / Failover Impact | Trade-Off |
| :--- | :--- | :--- | :--- | :--- |
| **`last_update_wins` + `transdiscard`** *(Default)* | `conflict_resolution` / `exception_behaviour` | Commit-ts LWW; failed TX to `exception_log` | Peers writable; lost updates (`B2`/`D`/`L3`), `23505` drift (`L4`) | AP over consistency |
| **`spock.delta_apply` CRDT** *(`pgedge-delta-apply` PoC)* | Column (`log_old_value=true`) | Ships $\Delta = v_{\text{new}} - v_{\text{old}}$ on `accounts.balance` / `abalance` | **Zero drift (`0`)** (`D`: `1,557,577` exact; `L3`: `1070.00` x3) | `+3.1%` TPS (`1,989.65 -> 2,050.63`); numeric only |
| **Auto-DDL** *(PoC)* | `enable_ddl_replication=on`, `include_ddl_repset=on` | Event triggers capture `ALTER TABLE`; `TRUNCATE` streams natively in WAL (`L5`) | Replicates DDL without manual wrappers | No Raft global lock on concurrent DDL |
| **`snowflake.nextval`** *(PoC)* | Extension `snowflake` (`2.6.1`, `node=1..3`) | 64-bit K-sortable ID (`ts + node + counter`) | Avoids `23505` PK collisions (`T18` seq trap) | Unique `snowflake.node` per peer |
| **`default_insert_only`** *(PoC Keyless)* | `spock.tables` | Keyless tables route into `default_insert_only` (`L2`) | `INSERT` replicates; `UPDATE`/`DELETE` **silently skip peers** | Add PK for full DML replication |
| **`lolor`** *(Ecosystem — Not in PoC)* | `pg_largeobject` | Replicates LOBs (`Ch. 03a`) | **Not loaded** (`shared_preload_libraries=spock,snowflake`) | Needs explicit setup outside PoC |
| **`discard` / `sub_disable`** *(Arch.)* | `spock.exception_behaviour` | Drops statement or disables sub on error | `sub_disable` halts apply (`23505`) like `pg-birep` | Safer than `transdiscard` on `UNIQUE` |

---

## 4. Strengths & Weaknesses

| Strengths | Weaknesses & Operational Traps |
| :--- | :--- |
| **Zero-Drift CRDT (`pgedge-delta-apply`):** Eliminates `-247,809` (`16.4%`) lost-update drift on `D_hot_conflict` (`2,050.63 TPS`, `0` drift x3) and converges `L3` (`1070.00` x3). | **LWW Lost Updates & `transdiscard` (`B2`/`D`/`L4`):** Default LWW loses `-41,154` (`B2`) and `-247,809` (`D`); `L4` logs `23505` to `spock.exception_log=1` and leaves `n1=u1` vs `n2=u2`. |
| **WAN-Resilient Mesh & Auto-DDL:** Holds across `10/25/50 ms` WAN (`765.71`/`713.82`/`641.94 TPS`), `T15` `p50=0.85 ms`, `T13` FK `10/10`, `L5` auto-replicates `ALTER TABLE` + `TRUNCATE`. | **Keyless DML Drop (`L2`) & `SQL_ASCII` (`T14`):** Keyless tables enter `default_insert_only` (local `UPDATE`/`DELETE` never replicate); Rocky UBI `SQL_ASCII` raises `54000` on `chr(20013)`. |
| **Global IDs & Outage Survival:** `snowflake.nextval` avoids `T18` `23505`; `L7` retains `309,560 B` WAL (`5/5` catchup); `T16` SIGKILL keeps `20/20` RPO=0 (`21/21` post-restart). | **`output_plugin_libraries` & Absent `lolor`:** UBI defaults omit `spock_output` (`42501`); `lolor` is absent in PoC; `sysbench` `ignored errors` (`81` `E`/`217` `E3`) match standalone Lua noise (`103` `E`/`267` `E3`). |
| **High Read/Append Speed:** `40,672.59 TPS` (`C`), `120,460.48 TPS` (`E4`), `2,084.29 TPS` (`H` x3), and `81,118 rows/s` bulk (`T11`, `519.3 ms` catch-up). | **Local Locks & No Quorum (`L6`/`L8`):** `advisory_lock`/`LISTEN` stay node-local, `TEMP` session-local, and `transdiscard` hides divergence unless `spock.exception_log` is monitored. |

---

## 5. Empirical Benchmark Results, Functional Limits & PoC Spec

Ran at `pg_scale = 2` (`retries_40001 = 0`). Only `Avg`, `Stddev` (`0` for `sysbench`), and `p95` are measured (p99 latency is unmeasured).

### Table A — Core & Extended Workloads (`benchmark_summary.csv`, `benchmark_extended_workloads.csv`)

| Suite | Cl / Dur | TPS | QPS | Avg / Stddev / p95 (ms) | Committed (Fail) | Drift | Status |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `A_single_rw` | 8 / 20s | 665.73 | N/A | 12.0 / 13.348 / 29.101 | 13310 (0) | 0 | `PASS_CONVERGED` |
| `B1_disjoint_rw` | 8 / 20s | 907.42 | N/A | 8.8 / 6.821 / 16.469 | 18131 (0) | 0 | `PASS_CONVERGED` |
| `B2_overlap_rw` | 8 / 20s | 1017.54 | N/A | 7.847 / 7.115 / 14.608 | 20332 (0) | -41154 | `EXPECTED_LIMITATION_LOST_UPDATE` |
| `C_multinode_ro` | 16 / 20s | 40672.59 | N/A | 0.372 / 0.119 / 0.585 | 812471 (0) | 0 | `PASS` |
| `D_hot_conflict` *(LWW)* | 8 / 15s | 1989.65 | N/A | 4.001 / 4.295 / 6.045 | 29808 (0) | -247809 | `EXPECTED_LIMITATION_LOST_UPDATE` |
| `D_hot_conflict` *(`pgedge-delta-apply`)* | 8 / 15s | 2050.63 | N/A | 3.882 / 3.33 / 5.711 | 30728 (0) | 0 | `PASS_CONVERGED` |
| `E_sysbench_oltp_rw` | 8 / 20s | 961.57 | 19304.29 | 8.31 / 0 / 10.09 | 19240 (81) | 0 | `PASS` |
| `E2_sysbench_oltp_ro` | 8 / 12s | 1473.77 | 23580.34 | 5.42 / 0 / 6.43 | 17697 (0) | 0 | `PASS` |
| `E3_sysbench_oltp_wo` | 8 / 12s | 1626.68 | 9832.29 | 4.91 / 0 / 6.55 | 19528 (217) | 0 | `PASS` |
| `E4_sysbench_point_select` | 16 / 12s | 120460.48 | 120460.48 | 0.13 / 0 / 0.3 | 1446677 (0) | 0 | `PASS` |
| `H_append_only_insert` | 8 / 12s | 2084.29 | N/A | 3.828 / 5.254 / 4.752 | 24980 (0) | 0 | `PASS_CONVERGED` |
| `F_wan_netem_25ms` | 8 / 15s | 713.82 | N/A | 11.191 / 10.416 / 26.803 | 10694 (0) | 0 | `PASS_NETEM_25MS` |

*(Divergence details: `B2` `exp=1102657`, `n1/n2/n3=1061503`. `D` LWW `exp=1507909`, `n1/n2/n3=1260100`. `D` CRDT `exp=1557577`, `n1/n2/n3=1557577`.)*

### Table B — Concurrency & WAN Latency Sweeps (`benchmark_concurrency_sweep.csv`, `benchmark_wan_sweep.csv`)

| Sweep Suite | Param | TPS | Avg / Stddev / p95 (ms) | Committed | Status |
| :--- | :---: | :---: | :---: | :---: | :--- |
| `G_conc_c1` (8s) | 1 cl | 368.05 | 2.709 / 1.53 / 3.781 | 2942 | `PASS` |
| `G_conc_c4` (8s) | 4 cl | 762.83 | 5.227 / 2.013 / 8.874 | 6093 | `PASS` |
| `G_conc_c8` (8s) | 8 cl | 684.78 | 11.659 / 13.45 / 26.176 | 5474 | `PASS` |
| `G_conc_c16` (8s) | 16 cl | 616.44 | 25.824 / 31.314 / 80.574 | 4939 | `PASS` |
| `G_conc_c32` (8s) | 32 cl | 827.24 | 38.543 / 40.186 / 117.735 | 6585 | `PASS` |
| `F_wan_netem_10ms` (12s) | 10 ms | 765.71 | 10.432 / 9.552 / 24.917 | 9181 | `PASS_NETEM_10MS` |
| `F_wan_netem_25ms` (15s) | 25 ms | 713.82 | 11.191 / 10.416 / 26.803 | 10694 | `PASS_NETEM_25MS` |
| `F_wan_netem_50ms` (12s) | 50 ms | 641.94 | 12.444 / 15.02 / 31.453 | 7696 | `PASS_NETEM_50MS` |

### Table C — Functional Limits (`F1`, `L1–L8`) & Extended Probes (`T11–T18`)

| Probe | Observed Empirical Result |
| :--- | :--- |
| `F1` Health | `PASS: 3 nodes 2/2 replicating (PG 19.0, Spock 5.0.15), snowflake.node=1/2/3, LWW+DDL=on` |
| `L1` Serial PK | `EXPECTED_LIMITATION: LWW silent overwrite (spock.resolutions=1 winner=from_n2)` |
| `L2` Keyless Table | `EXPECTED_LIMITATION: default_insert_only skips UPDATE/DELETE silently; PK fixed` |
| `L3` Lost Update | `EXPECTED_LIMITATION (LWW=970.00)` \| `PASS (spock.delta_apply=1070.00 on all 3 nodes)` |
| `L4` Unique Conf. | `EXPECTED_LIMITATION: transdiscard SQLSTATE 23505 (exception_log=1) diverged n1=u1 n2=u2` |
| `L5` DDL & Savept | `PASS: ALTER TABLE ADD COLUMN & TRUNCATE auto-replicated to n2/n3` |
| `L6` PG Features | `EXPECTED_LIMITATION: advisory_lock & LISTEN/NOTIFY node-local; TEMP session-local` |
| `L7` Node Outage | `PASS: slot active=false WAL retained=309560B; caught up 5/5` |
| `L8` Quorum Loss | `N/A: AP async continues without quorum` |
| `T11` Bulk 10k | `PASS: 81118 rows/s (123ms); peer_catchup=519.3ms` |
| `T12` Upd vs Del | `EXPECTED_LIMITATION: n1/n2/n3=DELETED/DELETED/DELETED (spock.resolutions=0)` |
| `T13` FK Race | `PASS: 10/10 immediate cross-node child inserts consistent (0 FK errors)` |
| `T14` Rich MD5 | `PASS: 3/3 identical md5=f798eb5a (BYTEA=65536B; SQL_ASCII chr()=54000; UTF-8 escaped)` |
| `T15` Vis. Lag | `p50=0.85ms p95=1.06ms max=2.23ms (n=30)` |
| `T16` SIGKILL RPO | `PASS: peer_surv=20/20 RPO=0 peer_write_OK; post_restart=21/21` |
| `T17` Long Open TX | `PASS: NO_DIRTY_READ; side_tx_unblocked(96ms); post_commit_vis=99ms` |
| `T18` Seq Sync (50) | `EXPECTED_LIMITATION: std seq 1\|false -> SQLSTATE 23505 (use snowflake.nextval)` |
| **Verified SQLSTATEs** | `L1–L8: 23505` \| `T11–T18: 23505;54000` |

### Table D — PoC Docker & HAProxy Specification (`env/multi-db-docker-env/`)

| Parameter | PoC Setting / Observation |
| :--- | :--- |
| **Compose & Scripts** | `docker-compose-pgedge.yml` + `scripts/pgedge/setup_pgedge.sh` + `scripts/pgedge/haproxy.cfg` + `tests/test_pgedge.sh` |
| **Nodes & Image** | `pgedge_node1..3` (`127.0.0.1:15451..15453:5432`), `ghcr.io/pgedge/pgedge-postgres:19-spock5-minimal` (`PG 19.0`, Rocky UBI) |
| **HAProxy LB** | `haproxy_pgedge` (`haproxy:lts-alpine`), `127.0.0.1:15450:5432` (TCP RR `inter 2s fall 2 rise 2`), `:8404/stats` internal only |
| **Key GUCs & Mesh** | `shared_preload_libraries=spock,snowflake`, `output_plugin_libraries=pgoutput,spock_output`, `track_commit_timestamp=on`, `spock.conflict_resolution=last_update_wins`, `spock.exception_behaviour=transdiscard` (default), `spock.enable_ddl_replication=on`, `spock.include_ddl_repset=on`, `spock.save_resolutions=on`, `snowflake.node=1..3`. |

## 6. GitHub Popularity, Git Presence & Maintenance Vitality (`results/project_popularity.csv`)

Live GitHub telemetry (`2026-12-24T19:44:06Z`, `archived = false` unless `N/A`):

| Project | Git Presence / Role | Repo (`Account / Repos`) | Stars / Forks / Watch | Commits (`Tot / 12m`) | Contrib / Issues | Lang / SPDX | Release / Last Push |
| :--- | :--- | :--- | :---: | :---: | :---: | :--- | :--- |
| **pgEdge Spock (#2)** | `Yes` -- `Primary` | [`pgEdge/spock`](https://github.com/pgEdge/spock) (`Org / 52`) | 777 / 62 / 15 | 1722 / 699 | 32 / 109 | C / `NOASSERTION` | `v5.0.15` / `2026-12-24T19:43:33Z` |
| **pgEdge Snowflake (#2b)** | `Yes` -- `Primary (Companion)` | [`pgEdge/snowflake`](https://github.com/pgEdge/snowflake) (`Org / 52`) | 102 / 14 / 17 | 239 / 45 | 20 / 25 | PLpgSQL / `PostgreSQL` | `v2.6.1` / `2026-12-24T15:21:34Z` |
| **pgEdge LOLOR (#2c)** | `Yes` -- `Primary (Companion)` | [`pgEdge/lolor`](https://github.com/pgEdge/lolor) (`Org / 52`) | 52 / 8 / 7 | 202 / 115 | 16 / 10 | C / `PostgreSQL` | `v2.0.0-rc.2` / `2026-12-24T10:10:14Z` |

- **Maintenance Level:** **Tier A (Active OSS)** -- `pgEdge/spock` (`699`/12m, `32` contributors, `777` stars) plus active `snowflake` (`45`/12m) and `lolor` (`115`/12m).
- **Currency / Freshness:** **Current -- High Velocity** -- Last push `2026-12-24T19:43:33Z`, `699` commits/12m, latest release `v5.0.15`.
- **Operational Manageability:** **Moderate** -- Active C extensions (`spock` + `snowflake`). Monitor `NOASSERTION` SPDX on `spock`, `v5.0.15` track, and `exception_log` rows.

---

**Navigation:** [Index](../../../README.md) · [Ch. 03a — Native & Extensions](../03a_solutions_native_and_extensions.md) · [Ch. 10 — Streaming vs Logical vs Multi-Master](../10_streaming_vs_logical_vs_multimaster.md) · [Version française](../../fr/solutions/pgedge_spock.md)
