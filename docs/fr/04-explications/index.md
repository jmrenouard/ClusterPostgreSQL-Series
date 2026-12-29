# Explications (Français)

Analyses sur le consensus distribué, les conflits et PostgreSQL 18.6 et 19.0.

- [01 Synthèse & Taxonomie](../01_synthese_et_taxonomie.md) — Taxonomie des 23 topologies.
- [02 CAP, PACELC & Conflits](../02_fondements_theoriques_cap_pacelc_conflits.md) — CAP/PACELC, Raft/Paxos, conflits.
- [03a Natif & Extensions](../03a_catalogue_natif_et_extensions.md) — PG 17/18/19 logique, Spock, pglogical, PGD.
- [03b Distribué & Cloud](../03b_catalogue_distribue_triggers_cloud.md) — YugabyteDB, CockroachDB, Citus, YT, Cloud.
- [10 Streaming vs Multi-Maîtres](../10_comparatif_streaming_logique_multimaster.md) — Latence, DDL, bascule, coûts.
- [12 Clustering PG 18.6](../12_clustering_postgresql_18_et_benchmarks.md) — AIO `io_method`, NUMA, slots logiques.
- [15 Clustering PG 19.0](../15_clustering_postgresql_19_et_benchmarks.md) — `FOR ALL SEQUENCES`, `REPACK`, `WAIT FOR LSN`, AIO.
- [16 Réplication Bidirectionnelle](../16_replication_logique_bidirectionnelle_native.md) — `origin = none`, PG 17–19.
