# 4 — EDB Postgres Distributed / BDR (Hybrid Raft Multi-Master — Architectural Reference)

**Series:** PostgreSQL Multi-Master & Active-Active Architectures  
**Author:** Jean-Marie Renouard (`jmrenouard`) — [LightPath](https://www.lightpath.fr)  
**License:** MIT License

---

| Attribute | Value |
| :--- | :--- |
| **Catalog ID** | `#4` (`EDB Postgres Distributed / PGD / BDR` in `Ch. 01`, `Ch. 03a`, `Ch. 04`, `Ch. 07`) |
| **Benchmark Status** | **Not live-benchmarked (`APP-005` Commercial Exclusion)** |
| **Family / Tier** | `T4 / Hybrid` — Logical Extension + Embedded Raft (`Niveau 4 / Hybride`) |
| **Versions** | `EDB PGD v5 / v6` (`bdr` extension, `pgd-proxy` superseding HARP) |
| **CAP / PACELC Profile** | `Hybrid` (`PA/EL` in Async / CRDT vs `PC/EC` in CAMO / Eager / Write-Lead Raft) |
| **License / Deployment** | Proprietary Commercial Subscription (EnterpriseDB) / min `3` nodes (`2 data + 1 witness` or `3 data`) |
| **TDE / Encryption at Rest** | **Built-in (`EPAS`/`PGE`)**: `key_wrap_command` (`KMIP`/KMS), WAL TDE + Barman ([Ch. 14](../14_transparent_data_encryption_tde.md)) |

---

## 1. Technology Description & What It Does

**EDB Postgres Distributed (PGD)** — evolved from 2ndQuadrant's Bi-Directional Replication (**BDR**) — is a commercial distributed PostgreSQL multi-master platform built on PostgreSQL / EDB Postgres Extended.
Unlike async logical extensions, PGD v5/v6 embeds a **native Raft plane** inside `bdr` across data and witness nodes.
It pairs with **`pgd-proxy`**, replacing the external HARP daemon.

PGD covers the full PACELC spectrum.
Workloads can run in fast async mesh mode with LWW or CRDT columns (`bdr.crdt_*`), or enforce Raft `RPO = 0` using **CAMO**, **Eager**, or **Write-Lead**.

---

## 2. Architecture & Data Flow

A canonical PGD v5/v6 deployment combines at least three Raft members (`2 data + 1 witness` or `3 data` nodes) behind `pgd-proxy` for Write-Lead or multi-region routing:

```mermaid
flowchart TB
    C["Application Clients"] -->|"SQL / Write-Lead or Local Mesh"| PROXY["pgd-proxy (PGD v5/v6, supersedes HARP)<br/>Always-On Raft-Aware Routing"]
    PROXY -->|"RW (Write-Lead or Mesh)"| N1["PGD Data Node 1 (bdr)<br/>Local PG Heap + CRDTs + bdr.conflict_history"]
    PROXY -->|"RW (Mesh) / CAMO Verify"| N2["PGD Data Node 2 (bdr / camo_partner)<br/>Local PG Heap + CRDTs"]
    N1 <-->|"Logical WAL + Global Sequences<br/>(snowflakeid / galloc)"| N2
    N1 <-->|"Embedded Raft Consensus<br/>(Global DDL Locks, galloc, Lead Election)"| N2
    N1 <-->|"Raft Quorum"| W["Node 3 (Data or Witness)<br/>Tie-Breaker Quorum"]
    N2 <-->|"Raft Quorum"| W
```

By embedding Raft directly inside `bdr`, PGD serializes global DDL locks (`ALTER TABLE`) and `Write-Lead` failovers (`RTO ~ 1–5 s`) without relying on external consensus stores.

---

## 3. Operating Principles & Implementation Modes

1. **Embedded Raft & `pgd-proxy`:** Raft arbitrates Lead-Master election (`Write-Lead`), global DDL locks, and `galloc` sequence block allocation across `>= 3` voters (`2 data + 1 witness` minimum).
2. **Dual Commit Latency Model:**

$$
L_{\text{PGD-Async/CRDT}} \approx L_{\text{disk}}, \qquad L_{\text{PGD-CAMO/Eager}} \approx L_{\text{disk}} + 2 \cdot \text{RTT}_{\text{Raft/Partner}}
$$

3. **Exact CRDTs, Audit & Sequences:** Numeric CRDTs (`bdr.crdt_*`) require `REPLICA IDENTITY FULL`, and `bdr.conflict_history` logs LWW outcomes (`column_modify_timestamp`).
  Global IDs use `bdr.global_sequences` (`snowflakeid`, `galloc`, or `timeshard`).

| Mode / Feature | Scope | Mechanics & Key Strategy | Conflict / Failover / RPO Impact | Trade-Off |
| :--- | :--- | :--- | :--- | :--- |
| **Async Group Replication + LWW** | `PA/EL` Default | `track_commit_timestamp` LWW + `bdr.conflict_history` audit | Local commit speed; `RPO > 0`; silent LWW lost updates | Vulnerable to concurrent hot-row drift |
| **CRDT Columns** (`bdr.crdt_*`) | Column (`REPLICA IDENTITY FULL`) | `bdr.crdt_gcounter`, `bdr.crdt_pncounter`, `bdr.crdt_delta_counter`, `bdr.crdt_delta_sum` | Commutative counter/sum convergence without global locks | Requires schema migration to CRDT types |
| **CAMO** *(Commit-At-Most-Once)* | `PC/EC` Paired (`camo_partner`) | Client queries partner node to verify in-flight TX outcome on failover | **`RPO = 0`** + idempotent client retries | Requires CAMO-aware client drivers & RTT wait |
| **Eager All-Node Replication** | `PC/EC` Global Raft | Coordinates global commit/conflict checks across cluster | Zero write conflicts; strict consistency | Pays `2 * RTT` WAN latency per commit |
| **Write-Lead + `pgd-proxy`** | Hybrid Lead Master | `pgd-proxy` routes writes to one Raft-elected Lead Master | Eliminates multi-writer conflicts (`RTO ~ 1–5 s`) | Single-region write bottleneck like `#15 Patroni` |
| **Global Sequences** (`bdr.global_sequences`) | `snowflakeid` / `galloc` / `timeshard` | `snowflakeid` (64-bit, `4,096` IDs/ms/node); `galloc` (Raft chunks); `timeshard` (legacy) | Prevents `23505` PK collisions in multi-master | `timeshard` lacks wraparound guard (deprecated) |
| **Raft Global DDL Locks** | Cluster DDL | Acquires Raft lock before propagating `ALTER TABLE` | Prevents split-brain schema drift | Blocks writes across WAN if quorum degrades |

---

## 4. Strengths & Weaknesses

| Strengths | Weaknesses & Operational Traps |
| :--- | :--- |
| **Unified `PA/EL` to `PC/EC` Spectrum:** Combines local-speed Async/CRDTs, `RPO = 0` CAMO/Eager, and single-writer Write-Lead in one PostgreSQL architecture. | **Proprietary Commercial TCO & Lock-In (`APP-005`):** Per-core/vCPU EnterpriseDB subscription and gated binary repos exclude community self-hosting. |
| **Raft-Serialized Global DDL & CRDTs:** Unlike `#2 Spock` (event-trigger DDL without global lock), Raft DDL locks serialize concurrent schema changes alongside native `bdr.crdt_*` types. | **WAN Physics on Eager / DDL Locks:** Eager commits and Raft global DDL locks suffer `2 * RTT` WAN degradation and stall if Raft quorum is lost. |
| **Built-In `pgd-proxy` & Orchestrated Backup:** Embedded Raft + `pgd-proxy` (replacing HARP) delivers `1–5 s` failover, paired with `Barman`/`pgBackRest` backup orchestration. | **Minimum 3-Node Quorum Footprint:** Requires at least `2 data + 1 witness` nodes even for 2-datacenter deployments; CAMO requires client driver integration. |
| **Full PostgreSQL Extension Ecosystem:** Preserves PostgreSQL heap storage and C extensions (`PostGIS`, `pgvector`) per full-copy node. | **Full-Dataset-Per-Node Ceiling:** Unlike `#7 Citus`, `#5 YugabyteDB`, or `#6 CockroachDB`, PGD does not horizontally shard tables beyond single-node disk capacity. |

---

## 5. Architectural Exclusion (`APP-005`), Mode Comparison & Reference Baseline

**Why EDB PGD Was Not Live-Benchmarked (`APP-005`):** Per `docs/RCA_REGISTER.md` (`APP-005`), EDB Postgres Distributed requires a commercial EnterpriseDB subscription and gated package/container registries.
Adding trial-gated proprietary binaries in `env/multi-db-docker-env/` breaks the open, MIT-reproducible `make bench-all` contract.

Instead, each PGD mode maps apples-to-apples onto live-benchmarked baselines in `results/*.csv` (no synthetic TPS or latency values are invented for EDB PGD):
- **PGD Async + CRDT** shares the `wal_level = logical` local-commit physics of **`#2 pgedge` / `pgedge-delta-apply`** (`2,050.63 TPS`, `0` drift in `D_hot_conflict`, and `pgedge` `713.82 TPS` at `25 ms` WAN).
- **PGD Eager / CAMO** enters the `PC/EC` Raft-consensus regime bounded by WAN `2 * RTT` physics (`#5 YugabyteDB`: `6.85 TPS` at `25 ms` WAN. `#6 CockroachDB`: `21.24 TPS` at `25 ms` WAN).
- **PGD Write-Lead** behaves operationally like **`#15b Patroni HA`** in single-region OLTP while preserving hot cross-region peers.

| Capability / Baseline | `#4 EDB PGD` *(Arch. Ref., `APP-005`)* | `#2 pgEdge / Spock 5` *(PoC)* | `#1 pg-birep` *(PoC)* | `#5 YugabyteDB` / `#6 CockroachDB` *(PoC)* |
| :--- | :--- | :--- | :--- | :--- |
| **Consensus / Quorum** | Embedded Raft (`>=3` nodes/witness) | None (`PA/EL` async) | None (`PA/EL` async) | Per-tablet / Per-range Raft (`RF=3`) |
| **CRDT / Conflict Fix** | `bdr.crdt_*` + `bdr.conflict_history` + Eager | `spock.delta_apply` (`0` drift `D`) | Halt (`23505`, `-107,336` drift `D`) | Native ACID Raft (`0` drift `D`) |
| **DDL Serialization** | **Raft Global DDL Lock** | Event trigger (no global lock) | Manual per node (`L5` fails) | Distributed transactional DDL |
| **Horizontal Sharding** | No (full copy per node) | No (full copy per node) | No (full copy per node) | **Yes (automatic tablet/range sharding)** |
| **Reference Empirical Anchor** | Not benchmarked (`APP-005`) | `2,050.63 TPS` CRDT (`D`), `713.82 TPS` (`25 ms`) | `695.30 TPS` (`A`), `617.50 TPS` (`25 ms`) | `6.85` / `21.24 TPS` at `25 ms` WAN (`PC/EC`) |

## 6. GitHub Popularity, Git Presence & Maintenance Vitality (`results/project_popularity.csv`)

Live GitHub telemetry (`2026-12-24T19:44:06Z`, `archived = false` unless `N/A`):

| Project | Git Presence / Role | Repo (`Account / Repos`) | Stars / Forks / Watch | Commits (`Tot / 12m`) | Contrib / Issues | Lang / SPDX | Release / Last Push |
| :--- | :--- | :--- | :---: | :---: | :---: | :--- | :--- |
| **EDB Postgres Distributed (PGD/BDR) (#4)** | `No (Proprietary)` -- `Proprietary (Closed Source)` | N/A (Proprietary) | N/A / N/A / N/A | N/A / N/A | N/A / N/A | N/A / Proprietary | N/A / N/A |

- **Maintenance Level:** **Closed / Proprietary** -- Commercial EnterpriseDB binary distribution (`APP-005`) with no public GitHub source repository (`N/A`).
- **Currency / Freshness:** **Opaque (Vendor-Managed)** -- Last push `N/A`, `N/A` commits/12m, latest release `N/A`.
- **Operational Manageability:** **Vendor Lock-In** -- Requires paid EDB subscription, private package registries, and vendor-supported lifecycle upgrades.

---

**Navigation:** [Index](../../../README.md) · [Ch. 03a — Native & Extensions](../03a_solutions_native_and_extensions.md) · [Ch. 10 — Streaming vs Logical vs Multi-Master](../10_streaming_vs_logical_vs_multimaster.md) · [Version française](../../fr/solutions/edb_pgd.md)
