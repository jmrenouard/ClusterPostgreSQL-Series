# 10 — Physical Streaming vs Native Logical vs Multi-Master & Distributed SQL

**Series:** PostgreSQL Multi-Master & Active-Active Architectures  
**Author:** Jean-Marie Renouard (`jmrenouard`) — [LightPath](https://www.lightpath.fr)  
**License:** MIT License  
**Language:** [Version française](../fr/10_comparatif_streaming_logique_multimaster.md)

---

## 1. The Five-Tier PostgreSQL Replication Spectrum

Teams often jump straight to active-active multi-master without evaluating the two native single-writer replication tiers built into core PostgreSQL: **Physical Streaming Replication** (async or sync) and **Native Uni-Directional Logical Replication**.
Moving rightward across the five tiers trades engine simplicity for selective filtering, multi-writer agility, or global consensus.

```mermaid
flowchart LR
    T1["T1: Physical Async (pg17-async-streaming)"] -->|"Block WAL, RPO>0"| S1["Hot Standby (RO 25006)"]
    T2["T2: Physical Sync (pg17-sync-streaming)"] -->|"Sync WAL, RPO=0"| S2["Sync Standby (RTT-coupled)"]
    T3["T3: Native Logical (pg17-logical)"] -->|"pgoutput Pub/Sub"| S3["Subscriber (Cross-Ver, Seq Trap)"]
    T4["T4: Logical Multi-Master (pg-birep / Spock / Bucardo / PGD)"] <-->|"Async Mesh / CRDT"| S4["Peer Writers (PA/EL)"]
    T5["T5: Distributed SQL & Shards (Yugabyte / Cockroach / Citus)"] <-->|"Raft Quorum / 2PC"| S5["Global ACID (PC/EC, 40001)"]
```

Commit latency separates asynchronous local writes (`T1`, `T3`, `T4` async) from synchronous standby WAL acknowledgment (`T2`) and multi-round quorum consensus (`T5`):

$$
L_{\text{T1/T3/T4-async}} \approx L_{\text{disk}}, \qquad L_{\text{T2-sync}} \approx L_{\text{disk}} + \text{RTT}_{\text{standby}}, \qquad L_{\text{T5-Raft}} \approx L_{\text{disk}} + 2 \cdot \text{RTT}_{\text{quorum}} + L_{\text{coord}}
$$

---

## 2. Architectural Analysis of the Five Tiers

### Tier 1 — Physical Streaming Replication: Async (`pg17-async-streaming`)

- **Mechanism:** `walsender` ships raw 8 KiB WAL page images byte-for-byte to `walreceiver` over a physical slot (`pg_basebackup`).
  Standby replays identical heap/index blocks in continuous recovery.
- **Strengths:** Zero schema caveats apply to keyless tables, DDL, `SERIAL`/`IDENTITY` sequences, `pg_largeobject`, `TRUNCATE`, and all C extensions.
  They replicate identically at local primary speed with zero write conflicts.
- **Hard Limits:** Standby is strictly **read-only** (`SQLSTATE 25006` on writes).
  Requires identical major PG version, CPU arch, and `glibc` collation lineage.
  Crash failover risks $\text{RPO} > 0$ (unshipped WAL bytes).

### Tier 2 — Physical Streaming Replication: Sync (`pg17-sync-streaming`)

- **Mechanism:** Physical WAL streaming plus `synchronous_standby_names` and `synchronous_commit = on` (standby disk flush) or `remote_apply` (visible on standby before primary `COMMIT` returns).
- **Strengths:** Strict **`RPO = 0`**, 100% PostgreSQL parity, zero conflicts.
  Paired with **Patroni + etcd** (`#15`), it delivers fenced automated failover (`RTO ~ 10–30 s`).
- **Hard Limits:** Commit latency tracks standby RTT: locally (`results/benchmark_summary.csv`), Suite A drops **`38.8%`** (`788.23 -> 482.52 TPS`).
  At `25 ms` WAN delay (`Suite F`), throughput collapses **`-87.6%`** (`60.05 TPS`, `p95 = 330.72 ms`).
  Without a `FIRST 1 (s1, s2)` quorum standby list, losing the sole sync standby **stalls all primary writes**.

### Tier 3 — Native Uni-Directional Logical Replication (`pg17-logical`)

- **Mechanism:** `wal_level = logical` decodes WAL with `pgoutput` into row-level `INSERT`/`UPDATE`/`DELETE` streams filtered by `CREATE PUBLICATION` and applied by `CREATE SUBSCRIPTION`.
- **Strengths:** Table-level granularity, `WHERE` row filters, column lists, writable subscriber for local reporting tables, cross-OS portability, and **zero-downtime cross-major-version upgrades** (PG 15 -> 19).
- **Three Operational Traps:**
  1. **Keyless Tables (`SQLSTATE 55000`):** `UPDATE`/`DELETE` fails on publisher tables without a `PRIMARY KEY` or `REPLICA IDENTITY FULL`.
  2. **No Auto-DDL:** `ALTER TABLE ADD COLUMN` does not propagate.
     Apply DDL subscriber-first or apply workers halt.
  3. **Sequence Non-Synchronization Trap (`SQLSTATE 23505`):** Core PG 15–17 logical replication **never syncs sequence `last_value`**.
     After `50` publisher inserts (`id = 1..50`), the subscriber sequence stays at `1`.
     Promoting without manual `setval()` immediately triggers **`23505`** collisions.

### Tier 4 — Native Bidirectional (`pg-birep`) vs Multi-Master Extensions (`pgEdge`, `Bucardo`, `EDB PGD`)

- **Birep Guides:** [Ch. 16](16_native_bidirectional_logical_replication.md) · [How-To 03](02-how-to-guides/03-sync-bidirectional-special-objects.md) · [Ref 01](03-reference/01-bidirectional-special-objects-catalog.md)
- **Native Bidirectional (`#1 pg-birep`, `origin = none`):** Breaks `A -> B -> A` loops natively in PG 16–19 (`695.30 TPS` Suite A, `617.50` `25 ms` WAN).
  Without conflict resolution, PK/`UNIQUE` halts (`23505`) and increments diverge (`-107,336` in D), so restrict to disjoint keyspaces.
- **Extensions (`#2 pgEdge Spock 5`, `#9 Bucardo 5`, `#4 EDB PGD`):** Add LWW, global IDs (`snowflake`/`timeshard`), and auto-DDL (`Spock`, `PGD`).
  Only **CRDT Delta-Apply** (`spock.delta_apply`: `2,050.63 TPS`, **`0` drift** in Suite D) or **EDB PGD CAMO/Eager Raft** avoid Lost Updates (`-247,809` Spock LWW, `-366,798` Bucardo).

### Tier 5 — Distributed SQL Consensus (`YugabyteDB`, `CockroachDB`) & Sharding (`Citus`)

- **Consensus (`#5 YugabyteDB`, `#6 CockroachDB`):** Per-tablet/range Raft (`RF = 3`) guarantees global `UNIQUE`, `RPO = 0`, and 1-of-3 survival.
  Costs include `40001` retries (`1,715` failed `sysbench` tx on CockroachDB), 2-of-3 halt (`57014`), and WAN drop (`6.85` / `21.24 TPS` at `25 ms`).
- **Sharding (`#7 Citus`):** Scales tenant-keyed PG 17–19 writes (`0` drift), but blocks non-shard `UNIQUE` (`0A000`), requires Coordinator HA, and drops `-93.6%` (`18.84 TPS`) under `25 ms` WAN 2PC.

---

## 3. 25-Point Feature Matrix: Streaming vs Logical vs Multi-Master

| # | Criterion | T1: Phys Async | T2: Phys Sync | T3: Logical Uni | T4: Logical MM | T5: Dist SQL / Citus |
| :-: | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | **Repl. Unit** | 8 KiB WAL | 8 KiB WAL | Row tuples | Tuples / triggers | Raft ranges / shards |
| 2 | **Active Writers** | `1` Primary | `1` Primary | `1` Pub (+ Sub) | `N` Peers | `N` Nodes / Coord |
| 3 | **CAP / PACELC** | `PA/EL` | `PC/EC` | `PA/EL` | `PA/EL` (PGD: hyb) | `PC/EC` |
| 4 | **`RPO` (1-Loss)** | `> 0` | **`0`** | `> 0` | `> 0` (CAMO: `0`) | **`0`** (`RF>=3`) |
| 5 | **Commit Latency** | Local `fsync` | `+ 1*RTT` | Local `fsync` | Local (Eager: Raft) | `2*RTT` Raft / 2PC |
| 6 | **Standby Writes** | No (`25006`) | No (`25006`) | Yes (drift risk) | Active-Active | Active-Active |
| 7 | **Major Upgrade** | **No** | **No** | **Yes** (15->19) | Yes (`Spock`) | Rolling upgrade |
| 8 | **Cross-OS/ABI** | **No** | **No** | **Yes** | **Yes** | **Yes** |
| 9 | **Row/Col Filter** | No | No | **Yes** (`WHERE`) | Partial (`repset`) | Placement zones |
| 10 | **Auto-DDL** | **100%** WAL | **100%** WAL | **No** (manual) | No `#1/#9`; Yes `#2/#4` | **Yes** (global) |
| 11 | **Keyless DML** | **100%** Native | **100%** Native | **`55000`** (`RI`) | `55000`/drop/reject | Hidden `rowid`/`0A000` |
| 12 | **Sequence Sync** | **100%** WAL | **100%** WAL | **None (`23505`)** | Step / `snowflake` | Global / `unique_rowid` |
| 13 | **Write Conflicts** | None | None | Sub -> `23505` | Halt / LWW / CRDT | `40001` retry |
| 14 | **Lost Update Safe** | Yes | Yes | If Sub RO | `delta_apply`/Eager | **Yes** |
| 15 | **Sec. `UNIQUE`** | Yes | Yes | Pub only | `23505` halt/drop | Global (`0A000` Citus) |
| 16 | **Large Objects** | **100%** WAL | **100%** WAL | **No** | No (`lolor`: Yes) | **No** (Citus Coord) |
| 17 | **`TRUNCATE`** | **100%** WAL | **100%** WAL | Yes (pub opt) | Yes (`#1/#2/#9`) | Yes |
| 18 | **Locks/`LISTEN`** | Primary-local | Primary-local | Pub-local | Node-local | Global/`0A000`/`42601` |
| 19 | **PG Extensions** | **100%** | **100%** | **100%** | **100%** | High `YB` / No `CRDB` |
| 20 | **Slot/Log Bloat** | Physical slot | Physical slot | Logical slot | WAL / `delta` tbl | Raft GC |
| 21 | **Peer Outage** | Primary OK | **Primary stalls** | Primary OK | Peers OK | 1/3 OK; **2/3 halt** |
| 22 | **Promotion** | `pg_promote` | `pg_promote` | Manual cutover | LB reroute | Auto Raft election |
| 23 | **Post-Fail Seq** | Auto-safe | Auto-safe | **Manual `setval`** | Step / `snowflake` | Auto-safe |
| 24 | **WAN `25ms`** | Low (async) | **-87.6%** | Low (async) | Low (`+7% to -20%`) | **-85% to -96%** |
| 25 | **Ops / TCO** | **Lowest** | **Low** (Patroni) | Low-Med | Med-High | High (Raft/retries) |

---

## 4. Empirical Benchmarks & Extended Limits Alignment (`T11–T18`)

Verified cross-tier results from `results/benchmark_summary.csv`, `results/benchmark_wan_sweep.csv`, and `results/extended_functional_matrix.csv` (all 10 topologies):

| Topology | Tier | Suite A TPS | WAN `10 / 25 / 50 ms` TPS | Suite D Drift | `T15` RAW `p50 / p95` | `T18` Peer Sequence State |
| :--- | :-: | :-: | :-: | :-: | :-: | :--- |
| **`pg17-async-streaming`** | T1 | `542.93` | `541.2 / 567.8 / 462.8` | `0` | `3.77 / 4.46 ms` | Safe: WAL `66\|true` (`next=67`) |
| **`pg17-sync-streaming`** | T2 | `482.52` | `122.2 / 60.1 / 17.7` | `0` | `0.98 / 1.43 ms` | Safe: WAL `66\|true` (`next=67`) |
| **`pg17-logical`** | T3 | `687.72` | `796.5 / 756.0 / 773.3` | `0` | `0.91 / 1.36 ms` | **TRAP:** `1\|false` -> **`23505`** |
| **`pg-birep`** | T4 | `695.30` | `710.6 / 765.9 / 717.1` | `-107,336` | `0.81 / 1.08 ms` | Std seq `1\|false` -> `23505` (step `+2`) |
| **`pgedge` (Spock 5)** | T4 | `665.73` | `765.7 / 713.8 / 641.9` | `-247,809` (`0` CRDT) | `0.85 / 1.06 ms` | Std seq `1\|false` -> `23505` (`snowflake`) |
| **`bucardo`** | T4 | `642.69` | `656.6 / 514.8 / 684.1` | `-366,798` | `544.6 / 1,268 ms` | Std seq `1\|false` -> `23505` |
| **`citus`** | T5 | `292.14` | `43.9 / 18.8 / 10.3` | `0` | `1.21 / 10.87 ms` | Safe: single coord (`next=51`) |
| **`yugabyte` / `cockroach`** | T5 | `172.0 / 145.3` | `16.1/6.9/3.4` vs `40.8/21.2/7.4` | `0` / `0` | `1.8/2.1` vs `2.4/7.3 ms` | Safe: Raft (`next=101` / `51`) |

Empirical proof (`T12`, `T18`, `L7`): physical streaming retained `3,088 B` WAL offline, replicated keyless DML + DDL, blocked standby writes (`25006`), and preserved `66|true` across `pg_promote()`.
Conversely, `pg17-logical` **diverged** on `T12` (`pub=upd_n1` vs `sub=DELETED`), rejected keyless updates (`55000`), retained `27,320 B` WAL, and hit **`23505`** on failover until `setval()` restored `id=51`.

---

## 5. Failure, Promotion & Zero-Downtime Upgrade Playbooks

### 5.1 Physical Streaming Promotion (`T1` / `T2`)

1. Fence the failed primary (Patroni watchdog / STONITH) to prevent split-brain writes.
2. Promote standby (`SELECT pg_promote(wait => true);` or Patroni DCS election) and confirm `pg_is_in_recovery() = f`.
3. Zero sequence resync or DDL replay is needed.
  Switch HAProxy or PgBouncer immediately.

### 5.2 Logical Cutover & Zero-Downtime Major Upgrade (`PG 15 -> 19`)

1. **Pre-flight:** Verify PKs on 100% of tables, load `pg_dump --schema-only` on the target PG 18/19 node, and create `PUBLICATION` + `SUBSCRIPTION` (`copy_data = true`).
2. **Freeze & Drain:** Set source read-only (`SET default_transaction_read_only = on`) and wait until `replay_lsn = sent_lsn`.
3. **Mandatory Sequence Sync (Prevents `23505`):** On PG 19, run `ALTER SUBSCRIPTION ... REFRESH SEQUENCES`.
  On PG <= 18, advance every sequence manually before opening writes:

```sql
SELECT format('SELECT setval(%L, %s, true);', schemaname || '.' || sequencename, COALESCE(last_value, start_value) + 1000)
FROM pg_sequences WHERE schemaname = 'public';
```

4. **Cutover:** `DROP SUBSCRIPTION`, repoint pooler to the target node, and retain old primary read-only for fallback.

### 5.3 Migration & Selection Guidance

- **Stay on Tier 1/2 (Physical Streaming + Patroni)** for **80%+ of OLTP workloads**: zero PK/DDL/sequence traps, full extension parity, deterministic `RPO = 0` inside metro AZs.
- **Choose Tier 3 (Native Logical)** for **cross-major-version upgrades**, **OS/glibc transitions**, or **filtered data feeds**—never as an automated HA standby without scripted DDL and sequence sync.
- **Choose Tier 4 (`pgEdge Spock 5` / `EDB PGD`)** only when **multi-region local write latency (`PA/EL`)** is mandatory and counters use CRDTs (`spock.delta_apply`).
- **Choose Tier 5 (`YugabyteDB`, `CockroachDB`, `Citus`)** only when **global `RPO = 0` ACID** or **horizontal multi-terabyte write sharding** justifies WAN latency and `40001` retry engineering.

---

## 6. PostgreSQL 18.6 & 19.0 Impact Across Tiers & Ecosystem Vitality

- **Tiers 1-4 Under PG 18.6 ([Ch. 12](12_postgresql_18_clustering_and_benchmarks.md)) & PG 19.0 ([Ch. 15](15_postgresql_19_clustering_and_benchmarks.md)):** Tested live across `87` PG 18.6 rows (`pg18-logical` `H` **`3,635.17 TPS`**, `pg18-birep` `H` **`1,988.61 TPS`**) and `87` PG 19.0 rows (`pg19-birep` `H` **`2,335.14 TPS`**, `pg19-logical` `T15` `0.82 ms` p50).
  PG 18.6 adds `data_checksums=on`, `io_method=worker`, `substream=p`, 7 `confl_*` counters, and `uuidv7()`.
- **PG 19.0 Resolves Tier 3 Sequence Trap:** `FOR ALL SEQUENCES` and `REFRESH SEQUENCES` pass natively (`75|true` in `T18`), eliminating PG 18's `SQLSTATE 42601`.
  Dynamic `effective_wal_level`, online `REPACK (CONCURRENTLY)`, and standby `WAIT FOR LSN` streamline Tier 1–3 cutovers.
  Tier 4 shared writes still require Spock/PGD CRDTs, and global `RPO=0` ACID stays Tier 5.
- **Vitality & Charts:** Cross-reference ecosystem bus-factor and 12m commit velocity in [Ch. 11](11_ecosystem_popularity_and_vitality.md) and [`chart_08`](../../assets/charts/chart_08_popularity_stars_forks_log.png) / [`chart_09`](../../assets/charts/chart_09_popularity_commits_activity_log.png) / [`chart_10`](../../assets/charts/chart_10_pg18_vs_pg17_log.png) / [`chart_14`](../../assets/charts/chart_14_pg19_vs_pg18_vs_pg17_log.png).
