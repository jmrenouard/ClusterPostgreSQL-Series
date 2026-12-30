# 9 — Bucardo 5 (Trigger-Based Asynchronous Multi-Master)

**Series:** PostgreSQL Multi-Master & Active-Active Architectures  
**Author:** Jean-Marie Renouard (`jmrenouard`) — [LightPath](https://www.lightpath.fr)  
**License:** MIT License

---

| Attribute | Value |
| :--- | :--- |
| **Catalog ID** | `#9` (`Bucardo 5 (#9)` in `results/functional_limits_matrix.csv`) |
| **Benchmark Topology ID** | `bucardo` (`results/*.csv`) |
| **Family / Tier** | `T4` — Trigger-Based Multi-Master (`Niveau 4`) |
| **Versions** | `PostgreSQL 18.7` (`multi-db-bucardo-pg18:latest`, `postgres:18` + `postgresql-plperl-18`), `Bucardo 5.6.0` (**PG 19 incompatible**) |
| **CAP / PACELC Profile** | `AP / PA-EL` — asynchronous trigger-captured multi-master |
| **License / Deployment** | BSD / PG License / 4 containers (`3` + `haproxy_bucardo`, `docker-compose-bucardo.yml`) |
| **TDE / Encryption at Rest** | None in core PG; `bucardo.delta_*` plain on disk without OS/LUKS + TLS ([Ch. 14](../14_transparent_data_encryption_tde.md)) |

---

## 1. Technology Description & What It Does

**Bucardo 5** is an external asynchronous Perl replication daemon (`Bucardo 5.6.0`) that orchestrates multi-master and primary-replica PostgreSQL synchronization without custom C WAL output plugins.
Instead of decoding WAL streams, Bucardo installs `PL/pgSQL` `bucardo_delta*` triggers that record modified primary keys into shadow `bucardo.delta_*` tables inside each participating database.

When a `LISTEN/NOTIFY` kick or timer fires, `bucardo_daemon` (MCP/CTL/KID) pulls delta keys from `dbgroup` peers (`db1:source db2:source`).
It resolves conflicts with `bucardo_latest` and merges rows asynchronously.
In the PoC, `bucardo_node1` hosts both user data and the `bucardo` metadata database (`plperlu`), creating a structural metadata coupling on node 1.

---

## 2. Architecture & Data Flow

In `env/multi-db-docker-env/docker-compose-bucardo.yml`, `bucardo_daemon` connects over `bucardo_net` to `bucardo_node1` (`15461`) and `bucardo_node2` (`15462`), each configured with `INCREMENT BY 2` stepped sequences:

```mermaid
flowchart TB
    C["Active-Active Clients"] -->|"TCP 127.0.0.1:15461->5432"| N1["bucardo_node1 (PG 18.7 + plperlu)<br/>Data DB + bucardo metadata DB<br/>bucardo.delta_* | Seq +2 START 1"]
    C -->|"TCP 127.0.0.1:15462->5432"| N2["bucardo_node2 (PG 18.7)<br/>Data DB only<br/>bucardo.delta_* | Seq +2 START 2"]
    N1 <-->|"LISTEN/NOTIFY + polling<br/>Pull & merge PK deltas (bucardo_latest)"| D["bucardo_daemon (Bucardo 5.6.0)<br/>Perl MCP / CTL / KID | grp_mm / sync_mm"]
    N2 <-->|"LISTEN/NOTIFY + polling<br/>Pull & merge PK deltas (bucardo_latest)"| D
```

Keyless tables are rejected upfront by `bucardo add sync` (`validate_sync`), enforcing primary keys on every replicated table.

---

## 3. Operating Principles & Implementation Modes

1. **Trigger Capture & Daemon Loop:** Local writes fire `bucardo_delta*` triggers (`5/5` verified in `F1`), inserting changed PKs into `bucardo.delta_public_*` tables.
  `bucardo_daemon` wakes on `NOTIFY` (`Autokick = Yes`) or polling (`T15` `p50=544.63 ms`, `p95=1,267.87 ms`, max `1,286.92 ms`).
2. **Commit Latency Model:**

$$
L_{\text{T4-bucardo}} \approx L_{\text{disk}} + L_{\text{trigger}} \quad (\text{local trigger write; daemon poll and merge are async})
$$

3. **`dbgroup` Multi-Source, `plperlu` & PG 19 Block:** Bucardo 5 replaces legacy `swap`/`pushdelta` syncs with unified `dbgroup` roles (`source:source` vs `source:target`), requiring `postgresql-plperl-18` (`plperlu`).
  It stays **pinned to `postgres:18`** (`18.7`) because `bucardo install` fails on `postgres:19` at `bucardo.schema:41` (`unrecognized configuration parameter "escape_string_warning"`).

| Mode / Handler | Scope | Mechanics & Key Strategy | Conflict / Failover Impact | Trade-Off |
| :--- | :--- | :--- | :--- | :--- |
| **`source:source` (`grp_mm`, `bucardo_latest`)** *(PoC)* | `db1:source db2:source` | `sync_mm` compares timestamp/row state; stepped seqs (`INCREMENT BY 2`) | Peers stay writable (`L1`); lost updates (`B2`, `D`, `L3`) | High local TPS; severe hot-row drift |
| **`source:target` (`pushdelta`)** *(Arch. — Not in PoC)* | `db1:source db2:target` | Uni-directional async trigger push to read/reporting target | Zero multi-writer conflicts | No active-active writes on target |
| **`bucardo_source` / `bucardo_target`** *(Arch. — Not in PoC)* | `conflict_strategy` | Deterministic priority winner (fixed source or target node wins) | Predictable overwrite without clock skew | Discards losing node's concurrent edits |
| **`bucardo_abort` / `bucardo_skip` / `bucardo_random` / Perl** *(Arch.)* | `conflict_strategy` | Halts sync, skips row, picks randomly, or runs custom Perl hook | `abort` protects data like `pg-birep`; Perl enables custom merge | Custom Perl adds latency & ops code |
| **Stepped Sequences (`+2`)** *(PoC)* vs **Keyless** *(Rejected)* | DDL (`START 1` / `2`) | Odd/even PKs (`setup_bucardo.sh`); `validate_sync` blocks keyless (`L2`) | Avoids `23505` on inserts; keyless refused at `add sync` | Fixed node stride; PK mandatory |

---

## 4. Strengths & Weaknesses

| Strengths | Weaknesses & Operational Traps |
| :--- | :--- |
| **Fast Disjoint & `sysbench` Local Writes:** `816.62 TPS` (`B1`), `874.65 TPS` (`E`), `1,993.18 TPS` (`E3`), `39,647.01 TPS` (`C`), and `0` drift on `B1`/`E`/`H`. | **Extreme Hot-Row Drift (`D`/`B2`/`L3`):** `D_hot_conflict` loses `-366,798` (`49.0%` of `747,939`); `B2` drifts `-308,387`; `L3` loses `+100` (`970.00`). |
| **Trigger Portability (Up to PG 18):** Works with `PL/pgSQL` + `plperlu` without WAL slots (`wal_level` independent), blocked on `postgres:19` (`bucardo.schema:41` `escape_string_warning` error). | **Polling Lag (`T15`) & FK Race Failure (`T13`):** `p50=544.63 ms` / `p95=1,267.87 ms` (300x–500x slower than WAL) causes `0/10` (`23503x10`) in `T13`. |
| **WAN-Resilient Commits & Bulk Speed:** Holds `514.83 TPS` at `25 ms` WAN (`684.11` at `50 ms`), `50,404 rows/s` bulk (`T11`, `94.6 ms`), and `5/5` outage catch-up (`L7`). | **Metadata SPOF (`T16`) & Sync Stall (`L4`):** `bucardo` DB lives on `node1` (`SIGKILL` ends `post_restart=20/21`); `L4` `23505` stalls `sync_mm` to `Bad (Error=7)`. |
| **Strict Pre-Sync PK Guard (`L2`):** `validate_sync` refuses keyless tables immediately instead of silently skipping `UPDATE`/`DELETE` like Spock. | **No Auto-DDL (`L5`), Write Amp & `E` Noise:** `ALTER TABLE` does not propagate; delta tables inflate `VACUUM`; `sysbench` `62` (`E`) / `228` (`E3`) = Lua collision noise. |

---

## 5. Empirical Benchmark Results, Functional Limits & PoC Spec

V1/V2 ran at `pg_scale = 2` (`retries_40001 = 0`).
V5 (`PG_SCALE=20`, Ch. 13) hits `623.82` (`A`), `1,162.01` (`D`, `-345,485` drift), `926.32` (`E`), `764.29` (`F_25ms`), `692.37` (`G_c32`).
Only `Avg`, `Stddev` (`0` for `sysbench`), and `p95` are measured (`p99` latency is unmeasured).

### Table A — Core & Extended Workloads (`benchmark_summary.csv`, `benchmark_extended_workloads.csv`)

| Suite | Cl / Dur | TPS | QPS | Avg / Stddev / p95 (ms) | Committed (Fail) | Drift | Status |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| `A_single_rw` | 8 / 20s | 642.69 | N/A | 12.429 / 12.51 / 30.853 | 12850 (0) | 0 | `PASS_CONVERGED` |
| `B1_disjoint_rw` | 8 / 20s | 816.62 | N/A | 9.781 / 6.435 / 19.126 | 16325 (0) | 0 | `PASS_CONVERGED` |
| `B2_overlap_rw` | 8 / 20s | 991.07 | N/A | 8.057 / 7.286 / 14.943 | 19812 (0) | -308387 | `EXPECTED_LIMITATION_LOST_UPDATE` |
| `C_multinode_ro` | 16 / 20s | 39647.01 | N/A | 0.383 / 0.12 / 0.605 | 792122 (0) | 0 | `PASS` |
| `D_hot_conflict` | 8 / 15s | 982.18 | N/A | 8.135 / 8.113 / 17.521 | 14728 (0) | -366798 | `EXPECTED_LIMITATION_LOST_UPDATE` |
| `E_sysbench_oltp_rw` | 8 / 20s | 874.65 | 17548.76 | 9.14 / 0 / 11.45 | 17501 (62) | 0 | `PASS` |
| `E2_sysbench_oltp_ro` | 8 / 12s | 1442.37 | 23077.89 | 5.54 / 0 / 6.43 | 17324 (0) | 0 | `PASS` |
| `E3_sysbench_oltp_wo` | 8 / 12s | 1993.18 | 12034.87 | 4.01 / 0 / 5.28 | 23936 (228) | 0 | `PASS` |
| `E4_sysbench_point_select` | 16 / 12s | 104773.04 | 104773.04 | 0.15 / 0 / 0.36 | 1258459 (0) | 0 | `PASS` |
| `H_append_only_insert` | 8 / 12s | 1037.3 | N/A | 7.703 / 9.929 / 16.985 | 12434 (0) | 0 | `PASS_CONVERGED` |
| `F_wan_netem_25ms` | 8 / 15s | 514.83 | N/A | 15.522 / 20.87 / 43.33 | 7715 (0) | 0 | `PASS_NETEM_25MS` |

*(Divergence details: `B2` `exp=565115`, `n1/n2=256728`. `D` `exp=747939`, `n1/n2=381141`.)*

### Table B — Concurrency & WAN Latency Sweeps (`benchmark_concurrency_sweep.csv`, `benchmark_wan_sweep.csv`)

| Sweep Suite | Param | TPS | Avg / Stddev / p95 (ms) | Committed | Status |
| :--- | :---: | :---: | :---: | :---: | :--- |
| `G_conc_c1` (8s) | 1 cl | 360.17 | 2.769 / 0.716 / 4.278 | 2879 | `PASS` |
| `G_conc_c4` (8s) | 4 cl | 642.9 | 6.202 / 5.156 / 11.057 | 5133 | `PASS` |
| `G_conc_c8` (8s) | 8 cl | 603.27 | 13.236 / 14.676 / 32.491 | 4824 | `PASS` |
| `G_conc_c16` (8s) | 16 cl | 496.24 | 32.158 / 45.557 / 94.988 | 3963 | `PASS` |
| `G_conc_c32` (8s) | 32 cl | 599.07 | 53.192 / 53.37 / 165.552 | 4758 | `PASS` |
| `F_wan_netem_10ms` (12s) | 10 ms | 656.63 | 12.165 / 10.747 / 29.34 | 7873 | `PASS_NETEM_10MS` |
| `F_wan_netem_25ms` (15s) | 25 ms | 514.83 | 15.522 / 20.87 / 43.33 | 7715 | `PASS_NETEM_25MS` |
| `F_wan_netem_50ms` (12s) | 50 ms | 684.11 | 11.675 / 10.706 / 27.719 | 8202 | `PASS_NETEM_50MS` |

### Table C — Functional Limits (`F1`, `L1–L8`) & Extended Probes (`T11–T18`)

| Probe | Observed Empirical Result |
| :--- | :--- |
| `F1` Health | `PASS: sync_mm Good/Active; plperlu=1; delta_triggers=5/5` |
| `L1` Serial PK | `EXPECTED_LIMITATION: bucardo_latest overwrite (Conflicts=1 winner=from_n2)` |
| `L2` Keyless Table | `EXPECTED_LIMITATION: validate_sync rejected keyless table; PK unlocked sync` |
| `L3` Lost Update | `EXPECTED_LIMITATION: +100/-30 converged to 970.00 (lost +100)` |
| `L4` Unique Conf. | `EXPECTED_LIMITATION: stalled sync_mm (Current state=Bad DB db2 state=23505 Error=7)` |
| `L5` DDL & Savept | `EXPECTED_LIMITATION: ALTER TABLE ADD COLUMN not propagated; TRUNCATE propagated` |
| `L6` PG Features | `EXPECTED_LIMITATION: advisory_lock & LISTEN/NOTIFY node-local; TEMP session-local` |
| `L7` Node Outage | `PASS: 8 delta rows queued in bucardo.delta_public_accounts; caught up 5/5` |
| `L8` Quorum Loss | `N/A: AP async continues without quorum` |
| `T11` Bulk 10k | `PASS: 50404 rows/s (198ms); peer_catchup=94.6ms` |
| `T12` Upd vs Del | `EXPECTED_LIMITATION: bucardo_latest race n1=DELETED n2=DELETED` |
| `T13` FK Race | `EXPECTED_LIMITATION: 0/10 ok; failures=23503x10 (polling lag outraces child insert)` |
| `T14` Rich MD5 | `PASS: 2/2 identical md5=00493e3a (BYTEA=65536B JSONB/NULL/TS/UTF8)` |
| `T15` Vis. Lag | `p50=544.63ms p95=1267.87ms max=1286.92ms (n=30)` |
| `T16` SIGKILL RPO | `PASS: peer_surv=20/20 RPO=0 peer_write_OK; post_restart=20/21 (node1 metadata SPOF)` |
| `T17` Long Open TX | `PASS: NO_DIRTY_READ; side_tx_unblocked(105ms); post_commit_vis=98ms (ok=True)` |
| `T18` Seq Sync (50) | `EXPECTED_LIMITATION: std seq 1\|false -> SQLSTATE 23505 (use stepped +2)` |
| **Verified SQLSTATEs** | `L1–L8: 23505` \| `T11–T18: 23503;23505` |

### Table D — PoC Docker Specification (`env/multi-db-docker-env/`)

| Parameter | PoC Setting / Observation |
| :--- | :--- |
| **Compose & Scripts** | `docker-compose-bucardo.yml` + `scripts/bucardo/Dockerfile` + `scripts/bucardo/Dockerfile.pg` + `scripts/bucardo/setup_bucardo.sh` + `tests/test_bucardo.sh` |
| **DB Nodes** | `bucardo_node1` (`127.0.0.1:15461:5432`, data + `bucardo` DB), `bucardo_node2` (`15462:5432`), `multi-db-bucardo-pg18:latest` (`postgres:18` `18.7` + `postgresql-plperl-18`) |
| **Daemon & HAProxy** | `multi-db-bucardo-daemon:latest` (`debian:trixie-slim`, `Bucardo 5.6.0`), `haproxy_bucardo` (`15460:5432`, `conf/haproxy/bucardo.cfg`, `:15469:8404`), `/var/run/bucardo/` |
| **Key Setup & Sync** | `dbgroup grp_mm db1:source db2:source`, `sync_mm` (`bucardo_latest`, `Autokick=Yes`), `INCREMENT BY 2`, pinned off `postgres:19` (`bucardo.schema:41` `escape_string_warning` error). |

## 6. GitHub Popularity, Git Presence & Maintenance Vitality (`results/project_popularity.csv`)

Live GitHub telemetry (`2026-12-24T19:44:06Z`, `archived = false` unless `N/A`):

| Project | Git Presence / Role | Repo (`Account / Repos`) | Stars / Forks / Watch | Commits (`Tot / 12m`) | Contrib / Issues | Lang / SPDX | Release / Last Push |
| :--- | :--- | :--- | :---: | :---: | :---: | :--- | :--- |
| **Bucardo 5 (#9)** | `Yes` -- `Primary` | [`bucardo/bucardo`](https://github.com/bucardo/bucardo) (`Org / 15`) | 807 / 110 / 33 | 2535 / 0 | 30 / 53 | Perl / `NOASSERTION` | `5.6.0` / `2025-05-31T18:51:42Z` |

- **Maintenance Level:** **Tier D (EOL / Dormant)** -- `bucardo/bucardo` records `0` commits/12m (`2,535` total, `30` contributors, `807` stars, `53` open issues).
- **Currency / Freshness:** **Stale / Dormant** -- Last push `2025-05-31T18:51:42Z`, `0` commits/12m, latest release `5.6.0`.
- **Operational Manageability:** **Do Not Deploy** -- Legacy trigger-based Perl daemon (`5.6.0`) is dormant with `node1` metadata SPOF, `T13` FK races, and high lag.

---

**Navigation:** [Index](../../../README.md) · [Ch. 03b — Distributed, Triggers & Cloud](../03b_solutions_distributed_triggers_cloud.md) · [Ch. 10 — Streaming vs Logical vs Multi-Master](../10_streaming_vs_logical_vs_multimaster.md) · [Version française](../../fr/solutions/bucardo.md)
