# 00 — Study Syllabus and Technical Glossary

**Series:** PostgreSQL Multi-Master & Active-Active Architectures  
**Author:** Jean-Marie Renouard (`jmrenouard`) — [LightPath](https://www.lightpath.fr)  
**License:** MIT License  
**Links:** [Version française](../fr/00_programme_etude_et_glossaire.md) | [Index](../../README.md) | [Docs Portal](../index.md) | [Ch. 01 — Taxonomy](01_executive_summary_and_taxonomy.md)

---

## Part 1 — Study Syllabus

### 1. Target Audience and Prerequisites

This syllabus guides database architects, PostgreSQL DBAs, SREs, and platform engineers evaluating active-active topologies.
It links single-writer internals to Docker failure probes and production tuning.

Prerequisites: PostgreSQL SQL/ACID/`pg_stat_*` fluency, Linux/Docker Compose skills, `RTT` basics, and a `16 GiB` Linux/WSL2 Docker host.

---

### 2. Four-Module Curriculum (`Ch. 01–16`, `Solutions #1–#19`)

| Module | Chapters | Solution Sheets | Core Focus |
| :--- | :--- | :--- | :--- |
| **M1. Foundations** | [Ch. 01](01_executive_summary_and_taxonomy.md), [Ch. 02](02_theoretical_foundations_cap_pacelc_conflicts.md), [Ch. 10](10_streaming_vs_logical_vs_multimaster.md) | [#15a](solutions/pg17_standalone.md), [#15b](solutions/pg17_physical_streaming_patroni.md), [#16](solutions/pg17_logical_unidirectional.md) | WAL/XID invariants, CAP/PACELC, conflict math, 5-tier replication |
| **M2. Catalog** | [Ch. 03a](03a_solutions_native_and_extensions.md), [Ch. 03b](03b_solutions_distributed_triggers_cloud.md), [Ch. 04](04_comprehensive_feature_comparison.md), [Ch. 11](11_ecosystem_popularity_and_vitality.md), [Ch. 14](14_transparent_data_encryption_tde.md) | [#1](solutions/pg17_bidirectional_logical.md)–[#14](solutions/legacy_triggers.md), [#18](solutions/yt_cluster_lite.md) | 7 families, 40 criteria, GitHub vitality, `KEK`/`DEK` TDE |
| **M3. Labs** | [Ch. 05](05_poc_architectures_and_test_protocol.md), [Ch. 06](06_empirical_test_and_benchmark_results.md), [Ch. 08](08_limits_and_failure_modes.md), [Ch. 09](09_benchmarks_methodology_and_charts.md), [Ch. 13](13_production_tuning_and_realistic_benchmarks.md) | Live PoCs (`#1`, `#2`, `#5`–`#7`, `#9`, `#11`, `#15`–`#19`) | `L1`–`L8`, `T11`–`T18`, Suites `A`–`H`, `tc netem`, `PG_SCALE=20` |
| **M4. PG 18/19** | [Ch. 07](07_decision_framework_and_production_guide.md), [Ch. 12](12_postgresql_18_clustering_and_benchmarks.md), [Ch. 15](15_postgresql_19_clustering_and_benchmarks.md), [Ch. 16](16_native_bidirectional_logical_replication.md) | [#17](solutions/pg18_native_clustering.md), [#19](solutions/pg19_native_clustering.md) | Decision tree, PG 18 AIO/`uuidv7()`, PG 19 sequences/`REPACK`/`WAIT`, PITR |

- **M1–M2** cover single-writer invariants, CAP/PACELC formulas, extensions ([#2](solutions/pgedge_spock.md)–[#4](solutions/edb_pgd.md), [#7](solutions/citus.md), [#18](solutions/yt_cluster_lite.md)), Raft ([#5](solutions/yugabytedb.md), [#6](solutions/cockroachdb.md), [#8](solutions/opentenbase_pgxl.md)), triggers/proxies ([#9](solutions/bucardo.md)–[#11](solutions/pgpool_ii.md), [#14](solutions/legacy_triggers.md)), cloud ([#12](solutions/aws_aurora_limitless.md), [#13](solutions/gcp_spanner_alloydb.md)), and `TDE`.
- **M3–M4** run Docker probes (`F1`–`F10`, `L1`–`L8`, `T11`–`T18`), inspect the [offline dashboard](../../dashboard/index.html) (`PG_SCALE=2` vs `20`), and evaluate PG 18/19 features and PITR.

---

### 3. Hands-On Docker Lab Sequence

Run stacks sequentially on one host so memory budgets never collide.

```bash
make init-env && make stacks && cp .env.example .env && make build-bench-image
for s in pg17-baseline pg-birep pgedge citus yugabyte cockroach yt-cluster \
         pg18-streaming pg18-logical pg18-birep pg19-streaming pg19-logical pg19-birep; do
  make "up-$s" && make "setup-$s" && make "test-$s" && make "down-$s"
done
make test-pg-extended
make bench-all && make bench-pg18 && make bench-pg19 && make bench-yt-cluster && make bench-optimized
```

---

### 4. Measurable Learning Outcomes

Learners validate six skills upon finishing all modules:
1. **Classify any topology** on `CAP`/`PACELC` and compute `RPO`, `RTO`, and WAN latency floors.
2. **Reproduce** `23505`, `55000`, `40001`, `23503`, `25006`, and `57014` failures via `L1`–`L8` probes.
3. **Eliminate drift** by contrasting `LWW` against `spock.delta_apply` (`CRDT`) and `40001` retries.
4. **Quantify gains** across PG 17, PG 18 (`AIO`, `uuidv7()`), and PG 19 (`FOR ALL SEQUENCES`, `REPACK`, `WAIT`).
5. **Select and tune** a production cluster (`PG_SCALE=20`, `TDE`, `PITR`) backed by `results/*.csv`.
6. **Synchronize special objects** across PG 17–19 bidirectional nodes using [Ch. 16](16_native_bidirectional_logical_replication.md), [Tut 03](01-tutorials/03-native-bidirectional-replication-pg17-19.md), [How-To 03](02-how-to-guides/03-sync-bidirectional-special-objects.md), and [Ref 01](03-reference/01-bidirectional-special-objects-catalog.md).

---

## Part 2 — Comprehensive Technical Glossary

### A. Distributed Theory, Consensus, and Consistency

- **`CAP`:** Partitioned (`P`) store chooses linearizable **Consistency (`C`)** or **Availability (`A`)**.
- **`CA`:** Single-node baseline (`pg17-standalone`) giving local ACID while assuming zero partitions.
- **`AP`:** Multi-master mode keeping isolated nodes writable, trading consistency for availability.
- **`CP`:** Mode rejecting minority writes during partitions to stop split-brain (`RPO = 0`).
- **`PACELC`:** Extension adding normal-operation (`E`) trade-offs between **Latency (`L`)** and **Consistency (`C`)**.
- **`PA/EL`:** Partition-Available and Else-Low-Latency profile used by async logical replication (`#1`–`#3`, `#9`, `#10`).
- **`PC/EC`:** Partition-Consistent and Else-Consistent profile used by consensus (`#5`, `#6`, `#13`) and sync streaming (`#15b`).
- **`Raft` / `Paxos`:** Quorum consensus protocols replicating logs across `RF=3` voters before commit (`#4`–`#6`, `#13`).
- **`HLC` (Hybrid Logical Clock):** Clock pairing bounded `NTP` time (`max_clock_skew`) with logical counters (`#5`, `#6`).
- **`Vector Clock`:** Per-node logical counter vector tracking causal order without physical clocks.
- **`Linearizability`:** Guarantee where every read observes the latest completed write in real time.
- **`Serializability` (`SQLSTATE 40001`):** Highest SQL isolation matching a serial order.
  CockroachDB enforces it by default.
- **`Snapshot Isolation` (`SI`):** `MVCC` isolation reading a consistent snapshot.
  Blocks dirty/non-repeatable reads, not write skew.
- **`Read Committed` (`RC`):** Default PostgreSQL isolation reading rows committed before each statement starts.
- **`Quorum` (`RF=3`):** Replica majority ($\lfloor N/2 \rfloor + 1$, `2` of `3` nodes) required by Raft/Paxos before commit.
- **`RPO` (Recovery Point Objective):** Max data loss window on failure (`0` under sync quorum, `> 0` under async lag).
- **`RTO` (Recovery Time Objective):** Time from failure detection to election, recovery, and rerouted traffic.

$$
\text{RPO}_{\text{sync}} = 0, \qquad \text{RPO}_{\text{async}} \ge \Delta t_{\text{repl\_lag}} + \frac{Q_{\text{apply}}}{\mu_{\text{apply}}}, \qquad \text{RTO} = T_{\text{detect}} + T_{\text{election}} + T_{\text{recover}}
$$

- **`Split-Brain`:** Partition where two isolated node groups both accept writes as active primaries.
- **`Fencing`:** Mechanism revoking an isolated primary's write access (`etcd` lease or `STONITH`) to stop split-brain.
- **`2PC` / `XA`:** Two-Phase Commit (`PREPARE TRANSACTION` / `COMMIT PREPARED`, `max_prepared_transactions`) coordinating shards (`#7`, `#18`).

---

### B. Conflict Mechanics, Extensions, and Convergence

- **`LWW` (Last-Write-Wins):** Async rule keeping the latest `commit_timestamp`.
  Vulnerable to clock skew and lost updates.
- **`CRDT` & `Delta-Apply` (`delta_apply`):** Conflict-Free Replicated Data Type shipping deltas ($\Delta = v_{\text{new}} - v_{\text{old}}$) so counters converge (`spock.delta_apply`).
- **`Lost Update`:** Anomaly where concurrent `balance = balance + delta` writes overwrite each other under `LWW`.
- **`Tombstone`:** Retained deletion marker stopping a late `UPDATE` from resurrecting or diverging on a deleted row.
- **`Write Skew`:** Snapshot Isolation anomaly where concurrent transactions read shared keys and update disjoint rows.
- **`Balance Drift` (`balance_drift`):** Gap between expected totals ($\sum \text{balance}_0 + \sum \Delta$) and stored balances after concurrent writes.
- **`pglogical`:** Open-source extension (`#3`) providing selective replication sets, conflict handlers, and `replicate_ddl_command`.
- **`Spock` (`pgEdge`):** Open-source multi-master extension (`#2`) adding `LWW`, `CRDT` `delta_apply`, `snowflake` IDs, and auto-DDL.
- **`BDR` (`EDB PGD`):** Bi-Directional Replication (`#4`), commercial PostgreSQL mesh combining async CRDTs with Raft (`CAMO`/Eager).

---

### C. PostgreSQL Internals, Storage, and Encryption

- **`WAL` (Write-Ahead Log):** Sequential log (`pg_wal`) persisting changes before heap writes.
- **`LSN` (Log Sequence Number):** Monotonic 64-bit byte offset (`pg_lsn`) identifying a WAL position.
- **`XID` (Transaction ID):** 32-bit epoch identifier (`XidGenLock`) governing `MVCC` visibility (`xmin`/`xmax`).
- **`MVCC` (Multi-Version Concurrency Control):** Storage model keeping tuple versions so readers never block writers.
- **`AIO` (`io_method=worker` / `io_uring`):** PG 18+ Asynchronous I/O (`io_workers`) speeding cold scans (`io_uring` needs seccomp).
- **`data_checksums`:** Per-page 16-bit checksum verifying storage integrity on read (`on` by default in PG 18+).
- **`TDE` (`KEK` / `DEK`, `pg_tde`):** Transparent Data Encryption wrapping per-table/WAL Data Encryption Keys (`DEK`) under a KMS Key Encryption Key (`KEK`).

---

### D. Replication, PG 18/19 Features, and Benchmarking

- **`Physical Streaming Replication`:** Byte-for-byte 8 KiB WAL shipping (`walreceiver`) keeping hot standbys read-only (`25006`).
- **`SyncRep` (Synchronous Replication):** Mode (`synchronous_standby_names`, `synchronous_commit`) waiting for standby WAL flush or apply (`wait_event=SyncRep`).
- **`Replication Slot`:** Persistent primary cursor retaining WAL for a replica (cap via `max_slot_wal_keep_size`).
- **`Logical Replication` (`pgoutput`, `origin=none`, `substream=p`):** Row-level WAL decoding.
  `origin=none` stops loops and `substream=p` parallelizes large transactions.
- **`uuidv7()`:** Native RFC 9562 time-ordered UUID generator (PG 18+) avoiding `23505` PK clashes and B-tree scatter.
- **`FOR ALL SEQUENCES` / `REFRESH SEQUENCES` (PG 19):** PG 19 logical DDL syncing sequences natively (raises `42601` on PG 18).
- **`REPACK (CONCURRENTLY)` (PG 19):** PG 19 built-in online table/index compaction replacing external `pg_repack`.
- **`WAIT` for `LSN` (PG 19):** PG 19 `WAIT FOR LSN` pausing standby sessions until WAL replay reaches target `LSN`.
- **`PG_SCALE`:** `pgbench` scaling factor (`100,000` accounts/unit: `2` = `200k` rows, `20` = `2M` rows).
- **`tc netem`:** Linux traffic control rule injecting WAN delay (`10`/`25`/`50 ms`) in Suite `F`.
- **`TPS` / `QPS` / `p95`:** Transactions/s, queries/s, and 95th-percentile latency bound.

---

### E. Study `SQLSTATE` Reference

| `SQLSTATE` | Meaning | Observed Trigger |
| :---: | :--- | :--- |
| **`08006`** | Connection failure | Citus `worker2` `SIGKILL` during `T16` probe |
| **`0A000`** | Feature unsupported | Citus non-dist `UNIQUE`/`vector`, Yugabyte `LISTEN`, YT `SAVEPOINT` |
| **`23503`** | Foreign key violation | Async `T13` FK race (`bucardo` `0/10`, `pg18-birep` passes `10/10`) |
| **`23505`** | Unique violation | Uncoordinated `SERIAL` PK, `UNIQUE(email)`, or sequence trap |
| **`25006`** | Read-only transaction | Write, `DELETE`, or `TEMP TABLE` on physical hot standby |
| **`40001`** | Serialization failure | CockroachDB / YugabyteDB / Citus / YT write conflict retry |
| **`42501`** | Insufficient privilege | Missing `spock_output` permission or `ALTER ROLE ALL` on `root` |
| **`42601`** | Syntax / unsupported | CockroachDB `LISTEN`, PG 18 `FOR ALL SEQUENCES` / `REFRESH SEQUENCES` |
| **`42P02`** | Undefined parameter | Invalid CockroachDB `sql.defaults.default_transaction_isolation` |
| **`54000`** | Program / encoding limit | `pgedge` `SQL_ASCII` rejecting `chr(20013)` in `T14` |
| **`55000`** | Prerequisite state error | Logical `UPDATE`/`DELETE` on keyless table without `RI FULL` |
| **`55409`** | YT write conflict | YT `ytserv` Leader rejecting concurrent write at `checkin` |
| **`57014`** | Query canceled / timeout | CockroachDB timeout during `2/3` Raft quorum loss (`L8`) |
| **`57P03`** | Cannot connect now | YT `YT-E1852` blocked writes during `2/3` quorum loss or failover |
| **`XCEXF`** | Temp table disabled | CockroachDB `CREATE TEMP TABLE` with feature `off` |
| **`XX000`** | Internal error | Unhandled engine/extension internal fault or guard |
