# 11 — PgPool-II (Connection Pooling, Load Balancing & Statement-Broadcast Proxy — Architectural Reference)

**Series:** PostgreSQL Multi-Master & Active-Active Architectures  
**Author:** Jean-Marie Renouard (`jmrenouard`) — [LightPath](https://www.lightpath.fr)  
**License:** MIT License

---

| Attribute | Value |
| :--- | :--- |
| **Catalog ID** | `#11` (`PgPool-II` in `Ch. 01`, `Ch. 03b`, `Ch. 04`, `Ch. 07`) |
| **Benchmark Status** | **Not live-benchmarked (Architectural Reference)**; Streaming PoC in `env/multi-db-docker-env/docker-compose-pgpool.yml` |
| **Family / Tier** | `Family 6` — Statement Middleware & Proxy (`T1/T2` Streaming LB vs Statement Broadcast / SI) |
| **Versions** | `PgPool-II 4.7.4` (`multi-db-pgpool:latest`, Debian Trixie PGDG), `PostgreSQL 19.0` (`postgres:19`), `HAProxy LTS` (`haproxy:lts`) |
| **CAP / PACELC Profile** | Streaming: single-primary WAL \| SI Mode: `CP / PC-EC` \| Native Broadcast: fragile pseudo-sync |
| **License / Deployment** | BSD / MIT-style Open Source / Proxy tier (`3+` Watchdog nodes in prod) + PostgreSQL backends |
| **TDE / Encryption at Rest** | **N/A (Proxy only)**: AES `pool_passwd` + two-hop TLS; backends require TDE/LUKS ([Ch. 14](../14_transparent_data_encryption_tde.md)) |

---

## 1. Technology Description & What It Does

**PgPool-II** is a C-based PostgreSQL wire-protocol middleware proxy (`libpq` compatible) positioned between application clients and backend PostgreSQL servers.
It adds pooling (`num_init_children * max_pool`), SQL read/write routing, health checks, and failover hooks.
It also supports online node recovery (`pcp_recovery_node`) and optional **Watchdog** quorum.

Crucially, PgPool-II spans fundamentally incompatible replication modes that must never be conflated.
In modern production deployments (**Streaming Replication Mode**, matching the companion Docker PoC), PgPool-II fronts a **single writable primary** plus read-only WAL standbys (`not multi-master`).
Only its legacy **Native Replication Mode** (SQL statement broadcast) and **Snapshot Isolation (SI) Mode** attempt multi-node active writes at the proxy layer.

---

## 2. Architecture & Data Flow

In `env/multi-db-docker-env/docker-compose-pgpool.yml`, `haproxy_pgpool` (`10.8.0.100`) exposes RW (`:5100`), RO (`:5101`), and stats (`:8406`) to `pgpool` (`10.8.0.20:9999`), which routes SQL across `pg_node1..3` (`10.8.0.11..13:5432`) in `streaming_replication` mode (while production HA adds a 3-node Watchdog peer ring):

```mermaid
flowchart TB
    C["Application Clients (libpq / JDBC)"] -->|"RW :5100 / RO :5101 (HAProxy)"| HAP["haproxy_pgpool (haproxy:lts)<br/>10.8.0.100 | Stats :8406->8404"]
    HAP -->|"All SQL -> :9999"| PGPOOL["pgpool (multi-db-pgpool:latest, 4.7.4)<br/>10.8.0.20:9999 | SSL | Pool 32x4"]
    PGPOOL -.->|"Prod HA: Watchdog Quorum (3+ proxies)"| WD["PgPool-II Standby Proxies<br/>Heartbeat + VIP Quorum"]
    PGPOOL -->|"Writes + Read Split"| N1["pg_node1 Primary (postgres:19)<br/>10.8.0.11:5432 (Host :5611)"]
    PGPOOL -->|"Read-Only SELECT LB"| N2["pg_node2 Standby (postgres:19)<br/>10.8.0.12:5432 (Host :5612)"]
    PGPOOL -->|"Read-Only SELECT LB"| N3["pg_node3 Standby (postgres:19)<br/>10.8.0.13:5432 (Host :5613)"]
    N1 -->|"WAL Streaming (repli_user)"| N2
    N1 -->|"WAL Streaming (repli_user)"| N3
```

---

## 3. Operating Principles & Implementation Modes

1. **Connection Pooling & SQL Parser Routing:** PgPool-II pre-forks `num_init_children` (`32` in PoC) worker processes, each caching up to `max_pool` (`4`) backend user/database tuples (`connection_cache = on`).
  In `streaming_replication` with `load_balance_mode = on`, its parser sends writes, DDL, and `BEGIN` blocks to the primary.
  It balances read-only `SELECT`s within `sr_check_period` (`5 s`) lag limits.
2. **Statement-Broadcast vs. Streaming Latency Model:**

$$
L_{\text{PgPool-Stream-RW}} \approx L_{\text{disk}} + L_{\text{proxy}}, \qquad L_{\text{PgPool-Broadcast/SI}} \approx L_{\text{disk}} + \text{RTT}_{\text{max-backend}} + L_{\text{lock/SI}}
$$

3. **Watchdog Quorum & Recovery:** Production needs `>= 3` PgPool-II nodes with `use_watchdog = on` to eliminate single-proxy SPOF.
  Then `pcp_recovery_node` runs `pg_basebackup` to rebuild failed standbys.

| Mode (`backend_clustering_mode`) | Write Topology | Mechanics & Key Strategy | Conflict / Non-Determinism / RPO | Trade-Off |
| :--- | :--- | :--- | :--- | :--- |
| **`streaming_replication`** *(PoC Default)* | Single Primary + RO Standbys | SQL R/W split + `sr_check_period=5s` + `health_check_period=10s` | Zero multi-writer conflicts; `RPO` follows PG async/sync WAL | **Not multi-master**; safest production mode |
| **`replication`** *(Native Statement Broadcast)* | Proxy Multi-Node Broadcast | Replays every write SQL to all backends + `insert_lock` | **Breaks silently** on `NOW()`, `RANDOM()`, triggers, `nextval()` | Severe silent data divergence risk |
| **`snapshot_isolation`** *(SI Mode)* | Proxy-Coordinated Multi-Node | Centralized commit order & cross-node snapshot visibility | Prevents read skew across nodes; still vulnerable to SQL drift | High proxy serialization & `2*RTT` cost |
| **`logical_replication`** / **`raw`** | Logical Sub / Raw Failover | Pooling/LB atop PG logical repl. or uncoordinated failover | No PgPool online recovery for logical; `raw` has no LB | Prefer native `pgoutput` + `PgBouncer` |
| **Watchdog (`use_watchdog=on`)** *(Prod HA)* | `>= 3` PgPool-II Nodes | Distributed heartbeat, quorum consensus, virtual IP failover | Eliminates single-proxy SPOF & split-brain promotion | Adds 3-proxy operational footprint |

---

## 4. Strengths & Weaknesses

| Strengths | Weaknesses & Operational Traps |
| :--- | :--- |
| **Unified Proxy Pooling + R/W Splitting:** Combines `num_init_children * max_pool` connection caching, query-level `SELECT` load balancing, and failover without changing app drivers (`Streaming` mode). | **Non-Deterministic SQL Divergence (`replication` mode):** `NOW()`, `CURRENT_TIMESTAMP`, `RANDOM()`, `gen_random_uuid()`, triggers, and concurrent `nextval()` produce divergent state across nodes (`Ch. 07` anti-pattern #5). |
| **Zero-Extension PostgreSQL 19 Compatibility:** Operates externally over `pgwire` (`port 9999`), preserving `100%` of PostgreSQL heap tables, extensions, and `pgBackRest` PITR in `streaming_replication` mode. | **Proxy Degenerate-Node & Lock Stalls:** Under `replication` / `snapshot_isolation`, backend mismatch degenerates a node offline and `insert_lock` serializes sequence-backed inserts through the proxy. |
| **Built-In Watchdog & Online Recovery (`pcp`):** Multi-proxy Watchdog quorum prevents split-brain failover and `pcp_recovery_node` automates standby rebuilds (`RTO ~ 5–15 s`). | **Process-Per-Connection Overhead vs. `PgBouncer`:** `PgPool-II` parses SQL per session with heavier memory/CPU footprint than transaction-mode `PgBouncer` behind `HAProxy` (`#15b`). |
| **Verified Streaming PoC Suite:** `tests/test_pgpool.sh` passes `25` runtime `PASS` assertions across `18` functional groups (`24` in `test-suites-reference.md`, `multi-db-pgpool:latest` `4.7.4`, `postgres:19`, SSL, `haproxy:lts` `5100`/`5101`/`8406`). | **Single-Proxy SPOF Without Watchdog:** Running one `pgpool` container (as in the lab compose) creates a single network bottleneck unless scaled to 3 Watchdog proxies. |

---

## 5. Architectural Exclusion, PoC Spec & Reference Baseline

**Why `#11 PgPool-II` Was Not Live-Benchmarked (Architecture-Only Reference):** The `Makefile` `PG_STACKS` benchmarks isolate core engines (`#15b`, `#1`–`#9`) without mixing proxy cost into `results/*.csv`.
The companion PoC (`docker-compose-pgpool.yml`, `scripts/pgpool/{Dockerfile,entrypoint.sh}`, `conf/pgpool/pg_primary.conf`, `conf/haproxy-pgpool.cfg`) validates functional `streaming_replication` (`multi-db-pgpool:latest` with `PgPool-II 4.7.4` PGDG + `postgresql-client-19`, backends `postgres:19` `19.0` on `5611..5613`, `haproxy:lts` `5100`/`5101`/`8406`, `num_init_children=32`, `max_pool=4`, `connection_cache=on`, `load_balance_mode=on`, `sr_check_period=5`, `health_check_period=10`, `health_check_max_retries=3`, `failover_on_backend_error=off`).
Zero synthetic TPS or latency values are invented for `#11` (and 99th-percentile latency is not recorded in `results/`).

Instead, PgPool-II's streaming vs. multi-node write behavior anchors directly onto the live-benchmarked baselines in `results/benchmark_summary.csv`:

| Capability / Baseline | `#11 PgPool-II` *(Arch. Ref. / Streaming PoC)* | `#15b pg17-async-streaming` *(PoC)* | `#15b pg17-sync-streaming` *(PoC)* | `#1 pg-birep` *(PoC Multi-Writer)* |
| :--- | :--- | :--- | :--- | :--- |
| **Write Authority** | Streaming: `1` Primary \| Broadcast: `N` nodes | `1` Primary (`RO` standby `25006`) | `1` Primary (`RO` standby `25006`) | `N` Active Writers (`origin=none`) |
| **Conflict / Divergence Risk** | Streaming: `0` \| Broadcast: **High SQL drift** | `0` (single-primary) | `0` (single-primary) | `23505` halt, `-107,336` drift (`D`) |
| **Pooling & R/W Split** | Native SQL parser (`32 x 4` pool, `:9999`) | External (`HAProxy` + `Patroni` `:5000/:5001`) | External (`HAProxy` + `Patroni`) | `HAProxy` round-robin (`:5000`) |
| **Reference Anchor (`A_single_rw`)** | Not benchmarked (`25/25` runtime checks; `24` documented) | `542.93 TPS` (`p95=37.536 ms`) | `482.52 TPS` (`p95=42.646 ms`) | `695.30 TPS` (`0` drift on `A`) |
| **Reference Anchor (`F_wan_netem_25ms`)** | Not benchmarked (sync bcast degrades on WAN) | `567.81 TPS` (`+4.6%` vs LAN) | `60.05 TPS` (`-87.6%`, `p95=330.722 ms`) | `617.50 TPS` (`-11.2%` vs LAN) |

## 6. GitHub Popularity, Git Presence & Maintenance Vitality (`results/project_popularity.csv`)

Live GitHub telemetry (`2026-12-24T19:44:06Z`, `archived = false` unless `N/A`):

| Project | Git Presence / Role | Repo (`Account / Repos`) | Stars / Forks / Watch | Commits (`Tot / 12m`) | Contrib / Issues | Lang / SPDX | Release / Last Push |
| :--- | :--- | :--- | :---: | :---: | :---: | :--- | :--- |
| **PgPool-II (#11)** | `Yes (Mirror)` -- `Mirror (canonical: git.postgresql.org)` | [`pgpool/pgpool2`](https://github.com/pgpool/pgpool2) (`Org / 8`) | 449 / 104 / 23 | 4653 / 146 | 35 / 102 | C / `NOASSERTION` | `V4_8_0` / `2026-12-22T10:00:15Z` |

- **Maintenance Level:** **Tier B (Niche)** -- The `pgpool/pgpool2` mirror logs `146` commits/12m (`4,653` total, `35` mirror committers per `APP-007`, `449` stars, `102` open issues).
- **Currency / Freshness:** **Current -- Steady** -- Last push `2026-12-22T10:00:15Z`, `146` commits/12m, latest release `V4_8_0`.
- **Operational Manageability:** **Moderate** -- Steady C proxy (`Pgpool-II` license, `NOASSERTION` SPDX).
  Use streaming mode with Watchdog quorum and avoid statement broadcast.

---

**Navigation:** [Index](../../../README.md) · [Ch. 03b — Distributed, Triggers & Cloud](../03b_solutions_distributed_triggers_cloud.md) · [Ch. 10 — Streaming vs Logical vs Multi-Master](../10_streaming_vs_logical_vs_multimaster.md) · [Version française](../../fr/solutions/pgpool_ii.md)
