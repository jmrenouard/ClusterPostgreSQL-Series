# 14 — Legacy Trigger & Queue Replication: Slony-I, Londiste/PGQ & RubyRep (Architectural Reference — EOL)

**Series:** PostgreSQL Multi-Master & Active-Active Architectures  
**Author:** Jean-Marie Renouard (`jmrenouard`) — [LightPath](https://www.lightpath.fr)  
**License:** MIT License

---

| Attribute | Value |
| :--- | :--- |
| **Catalog ID** | `#14` (`RubyRep / Slony-I / Londiste` in `Ch. 01`, `Ch. 03b`, `Ch. 04`) |
| **Benchmark Status** | **Not live-benchmarked (Architectural Reference — Historical / EOL)** |
| **Family / Tier** | `T4 / Historical` — Trigger & Queue-Based Async Replication (`Niveau 4 / Historique`) |
| **Versions** | `Slony-I 2.2.x` (C/PLpgSQL); `Skytools 3 / Londiste + PGQ` (Python/C, EOL); `RubyRep 1.2.x` (JRuby, abandoned) |
| **CAP / PACELC Profile** | `PA/EL` — asynchronous trigger/queue capture (`Slony`/`Londiste` single-origin; `RubyRep` fragile bi-dir) |
| **License / Deployment** | Open Source (BSD / ISC / MIT) / In-DB row triggers + shadow queue tables + external `slon`/`londiste`/`rubyrep` daemon |
| **TDE / Encryption at Rest** | None in core PG; `_slony`/`pgq` queues plain on disk (`LUKS` + migrate off EOL; [Ch. 14](../14_transparent_data_encryption_tde.md)) |

---

## 1. Technology Description & What It Does

Before PG 9.0 physical streaming and PG 9.4/10 `pgoutput` decoding, selective replication used **in-database triggers**.
Triggers logged row changes into staging tables polled by external daemons:
- **Slony-I:** C/PLpgSQL trigger engine (`_slony.logTrigger`) with one `slon` daemon per node.
  It supports **cascading single-origin** trees (not multi-master) and upgrades with `EXECUTE SCRIPT` DDL locks.
- **Londiste (Skytools) + PGQ:** Queue system capturing changes with `pgq.logutriga` triggers into rotating **PGQ** tables.
  A **`pgq.ticker`** daemon cuts snapshot **batches** applied by Python `londiste` workers.
- **RubyRep:** Ruby/JRuby bidirectional diff and trigger sync (`rr_pending_changes` plus full checksums).
  Abandoned around 2012, it is unsafe for concurrent OLTP.

---

## 2. Architecture & Data Flow

All three legacy engines capture DML inside user transactions with SQL/C triggers instead of reading WAL.
This doubles write I/O before external daemons replay batches:

```mermaid
flowchart TB
    subgraph SLONY["Slony-I (Single-Origin Cascading Tree)"]
        SM["Origin Primary"] -->|"C _slony.logTrigger -> sl_log_1/2"| SD["slon C Daemons<br/>(EXECUTE SCRIPT DDL Lock)"]
        SD -->|"Async Replay"| SS1["Cascading Replica 1"]
        SD -->|"Cascade"| SS2["Cascading Replica 2"]
    end
    subgraph LOND["Londiste / Skytools + PGQ (Queue Batches)"]
        LM["Source Node"] -->|"pgq.logutriga -> pgq.event_*"| TICK["pgq.ticker Daemon<br/>Batch Tick Cut + Vacuum"]
        TICK -->|"Discrete Batches"| LC["Python londiste Worker"]
        LC -->|"Async Apply"| LS["Subscriber Node"]
    end
    subgraph RUBY["RubyRep (Bidirectional Diff + Triggers — Abandoned)"]
        RA["Node A (rr_pending_changes)"] <-->|"JRuby Polling + Checksum Diff"| RB["Node B (rr_pending_changes)"]
    end
```

Unlike `pgoutput` logical decoding (which reads WAL out-of-band after commit), trigger capture executes **inside** the foreground write transaction, doubling heap/index/WAL pressure and queue `VACUUM` overhead.

---

## 3. Operating Principles & Implementation Modes

1. **Synchronous Trigger Capture vs. Asynchronous Batch Replay:** Every `INSERT`/`UPDATE`/`DELETE` writes both the target table and a queue/log table (`sl_log_1`, `pgq.event_*`, or `rr_pending_changes`), followed by daemon tick polling:

$$
\text{Write}_{\text{trigger}} \approx W_{\text{heap}} + W_{\text{queue}} + 2 \cdot W_{\text{WAL}} + V_{\text{vacuum-queue}}, \qquad L_{\text{batch}} \ge \Delta t_{\text{tick}} + \frac{Q_{\text{batch}}}{\mu_{\text{worker}}}
$$

2. **Schema & PK Discipline:** Every replicated table needs a `PRIMARY KEY`, and DDL never auto-propagates.
  `Slony-I` runs blocking `EXECUTE SCRIPT` with `slonik`, while `Londiste` and `RubyRep` need manual DDL.

| Tool / Mode | Scope & Mechanism | Commit & Sync Path | Conflict / Failover | Trade-Off |
| :--- | :--- | :--- | :--- | :--- |
| **Slony-I** *(Cascading Single-Origin)* | `_slony` schema + `logTrigger` + `slon` | Foreground trigger -> async `slon` replay | Single writer per set (zero write conflicts) | High admin complexity; superseded by streaming/`pg17-logical` |
| **Slony-I `EXECUTE SCRIPT`** | Coordinated schema change using `slonik` | Acquires cluster-wide locks per set | Prevents DDL tuple mismatch | Causes brief cluster-wide write stalls |
| **Londiste + PGQ** *(Queue Batching)* | `pgq.logutriga` + `pgq.ticker` + Python | Trigger -> PGQ event table -> tick batch | Single-origin per table (star/fan-out OK) | Clean batch rotation in its era; Python/PGQ EOL debt |
| **RubyRep** *(Bidirectional Diff)* | `rr_pending_changes` + table checksums | Trigger + JRuby polling & diff sync | LWW / custom Ruby hooks (clock/lock risk) | Abandoned ~2012; severe CPU and scan lock overhead |

---

## 4. Strengths & Weaknesses

| Strengths | Weaknesses & Operational Traps |
| :--- | :--- |
| **Historical Zero-Downtime Upgrades:** Slony-I and Londiste enabled live `PG 8.x -> 9.x -> 10` migrations years before native logical decoding existed. | **Severe Trigger Write Amplification & Bloat:** Every write generates extra queue rows, index updates, double WAL, and chronic `VACUUM` / XID wraparound risk on `sl_log` / `pgq`. |
| **Selective Table & Cascading Fan-Out:** Londiste/PGQ and Slony-I replicated chosen table subsets across heterogeneous OS/PG versions (`PA/EL`). | **No Multi-Master in Slony-I / Abandoned RubyRep:** Slony-I is strictly single-origin per replication set, while RubyRep is unmaintained and unsafe under concurrent OLTP. |
| **Reusable Event Queue (`PGQ`):** Skytools decoupled event capture (`pgq.logutriga`) from consumers, allowing multiple independent workers per queue. | **High Batch Lag & Zero Auto-DDL:** Tick-based polling yields hundreds of milliseconds of lag (mirroring `#9 Bucardo`), and raw `ALTER TABLE` breaks replication without manual wrappers. |
| **Simple Table Diffs (`RubyRep`):** Built-in row checksums helped reconcile small drifted tables during legacy migrations. | **Superseded by Core PG 17 & Modern Tools:** Native `pgoutput`, `#2 pgEdge Spock 5`, and `#10 SymmetricDS` replace every legacy trigger role cleanly. |

---

## 5. Architectural Exclusion, Mode Comparison & Reference Baseline

**Why `#14 Legacy Trigger Systems` Were Not Live-Benchmarked:** Slony-I, Londiste/PGQ, and RubyRep are historical/EOL pre-PG-9.4 architectures rather than viable PostgreSQL 17 production stacks (`env/multi-db-docker-env/` excludes EOL daemons).
Zero synthetic TPS or latency figures are invented here.

**Catalog Disambiguation:** Catalog `#14` is strictly reserved for these legacy trigger systems (Slony-I, Londiste/PGQ, RubyRep), whereas native PostgreSQL 17 uni-directional logical replication (`pg17-logical`) is cataloged separately (`pg17-logical`, `T3`).

Instead, these legacy trigger architectures map cleanly onto the live-benchmarked trigger and logical baselines in `results/benchmark_summary.csv`, `results/functional_limits_matrix.csv`, and `results/extended_functional_matrix.csv` (99th-percentile latency is not recorded in `results/`):

| Capability / Baseline | **Legacy Triggers** *(Arch. Ref., EOL)* | `#9 Bucardo 5` *(PoC Trigger Baseline)* | `pg17-logical` *(PoC `T3` Replacement)* | `#1 pg-birep` *(PoC `T4` Native)* | `#15a pg17-standalone` *(Control)* |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Capture Mechanism** | In-DB SQL/C triggers + queue tables | PL/Perl triggers (`bucardo_delta`) | WAL `pgoutput` decoding (no triggers) | WAL `pgoutput` (`origin=none`) | Single primary (`CA`) |
| **Multi-Master Support** | No (`Slony`/`Londiste`), fragile (`RubyRep`) | Yes (`bucardo_latest` `-366,798` drift) | No (Uni-directional `Pub -> Sub`) | Yes (halts `23505`, `-107,336` drift) | Single writer (`0` drift) |
| **Keyless / FK / DDL** | PK req / FK race / Manual DDL | PK req / **`23503` `0/10`** / Manual DDL | `55000` keyless / `10/10` FK / Manual | `55000` keyless / `10/10` FK / Manual | Full native PG 17 |
| **Reference Anchor (`A` / `T15` Lag)** | Not benchmarked (EOL reference) | `642.69 TPS` (`A`) / `544.63 ms` `p50` | `687.72 TPS` (`A`) / `0.91 ms` `p50` | `695.30 TPS` (`A`) / `0.81 ms` `p50` | `788.23 TPS` (`A`, `24.454 ms` `p95`) |
| **Migration Target Today** | Replace with `T1–T4` / `#10 SymmetricDS` | Low-vol Perl hooks only | **Native `PG 17` upgrades & subsets** | Disjoint active-active (`T4`) | Default `80%+` OLTP (`#15`) |

## 6. GitHub Popularity, Git Presence & Maintenance Vitality (`results/project_popularity.csv`)

Live GitHub telemetry (`2026-12-24T19:44:06Z`, `archived = false` unless `N/A`):

| Project | Git Presence / Role | Repo (`Account / Repos`) | Stars / Forks / Watch | Commits (`Tot / 12m`) | Contrib / Issues | Lang / SPDX | Release / Last Push |
| :--- | :--- | :--- | :---: | :---: | :---: | :--- | :--- |
| **Slony-I (#14a)** | `Yes` -- `Primary (Maintainer Repo)` | [`ssinger/slony1-engine`](https://github.com/ssinger/slony1-engine) (`User / 36`) | 42 / 19 / 4 | 2569 / 0 | 23 / 6 | C / `NOASSERTION` | `REL_2_2_11` / `2024-03-11T01:27:53Z` |
| **PGQ Queue (#14b)** | `Yes` -- `Primary` | [`pgq/pgq`](https://github.com/pgq/pgq) (`Org / 13`) | 426 / 24 / 15 | 93 / 12 | 7 / 0 | PLpgSQL / `ISC` | `v3.5.3` / `2026-12-14T14:17:17Z` |
| **Londiste (#14c)** | `Yes` -- `Primary` | [`pgq/londiste`](https://github.com/pgq/londiste) (`Org / 13`) | 26 / 8 / 5 | 195 / 8 | 5 / 2 | Python / `ISC` | `v3.12` / `2026-07-22T11:29:04Z` |
| **RubyRep (#14d)** | `Yes` -- `Primary (Dormant)` | [`rubyrep/rubyrep`](https://github.com/rubyrep/rubyrep) (`User / 2`) | 179 / 74 / 6 | 556 / 0 | 2 / 58 | Ruby / `MIT` | `v2.0.0` / `2023-07-10T16:53:19Z` |

- **Maintenance Level:** **Tier D (EOL / Dormant)** -- `slony1-engine` (`0`/12m) and `rubyrep` (`0`/12m, `58` issues) are unmaintained.
  `pgq/pgq` records `12` commits/12m and `pgq/londiste` `8` commits/12m.
- **Currency / Freshness:** **Dormant / Minimal Maintenance** -- Last push `2024-03-11T01:27:53Z` (`Slony-I`), `2023-07-10T16:53:19Z` (`RubyRep`), `2026-12-14T14:17:17Z` / `2026-07-22T11:29:04Z` (`PGQ`/`Londiste`), latest releases `REL_2_2_11`, `v3.5.3`, `v3.12`, `v2.0.0`.
- **Operational Manageability:** **Do Not Deploy** -- Trigger bloat, FK fragility, and absent PG 17+ support block production use.
  Migrate to native `pgoutput`, `#2 pgEdge Spock 5`, or `#10 SymmetricDS`.

---

**Navigation:** [Index](../../../README.md) · [Ch. 03b — Distributed, Triggers & Cloud](../03b_solutions_distributed_triggers_cloud.md) · [Ch. 10 — Streaming vs Logical vs Multi-Master](../10_streaming_vs_logical_vs_multimaster.md) · [Version française](../../fr/solutions/legacy_triggers.md)
