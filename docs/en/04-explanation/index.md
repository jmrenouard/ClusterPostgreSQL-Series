# Explanation (English)

Analytical discussions of consensus theory, conflict calculus, replication models, and PostgreSQL 18.6/19.0 internals.

- [01 Executive Summary & Taxonomy](../01_executive_summary_and_taxonomy.md) — Taxonomy of 23 PostgreSQL topologies.
- [02 CAP, PACELC & Conflicts](../02_theoretical_foundations_cap_pacelc_conflicts.md) — CAP/PACELC trade-offs, Raft/Paxos, conflict probability.
- [03a Native & Extensions](../03a_solutions_native_and_extensions.md) — PG 17/18/19 logical, Spock, pglogical, EDB PGD.
- [03b Distributed & Cloud](../03b_solutions_distributed_triggers_cloud.md) — YugabyteDB, CockroachDB, Citus, YT Cluster, Cloud.
- [10 Streaming vs Multi-Master](../10_streaming_vs_logical_vs_multimaster.md) — Latency, DDL, failover, operational cost.
- [12 PG 18.6 Clustering](../12_postgresql_18_clustering_and_benchmarks.md) — AIO `io_method`, NUMA, replication updates.
- [15 PG 19.0 Clustering](../15_postgresql_19_clustering_and_benchmarks.md) — `FOR ALL SEQUENCES`, `REPACK`, `WAIT FOR LSN`, AIO.
- [16 Native Bidirectional](../16_native_bidirectional_logical_replication.md) — `origin = none`, PG 17–19.
