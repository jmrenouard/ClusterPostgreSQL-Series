# RCA Register - Errors, Dead-Ends, Approximations & Roadmap Ideas

> **Governance Rule ([`AGENTS.md`](../AGENTS.md) & [`.agents/rules/project-governance.md`](../.agents/rules/project-governance.md))**:
> Update all four sections in English on **every request, every change, and every result**.

## 1. Errors & Bugs Encountered (`RCA-XXX`)

### RCA-001 - Empty Repository Rejects Initial Pull Request Targeting `main`
- **Date / Action**: `2026-11-19` (`ACT-001`)
- **Observed Symptom**: Opening a PR from a feature branch against `main` fails on GitHub when `main` has zero commits.
- **Root Cause Analysis**: GitHub requires at least one existing commit on the base branch (`main`) before a Pull Request diff can be computed.
- **Applied Change / Fix**: Committed the minimal baseline (`LICENSE`, `.gitignore`, `.gitattributes`) on `main` prior to opening Issue `#1` and branching `feat/issue-1-governance-and-test-harness`.
- **Result & Non-Regression Test**: Branching, PR creation, and merge workflow succeed cleanly.

### RCA-002 - Transient `Permission denied` on `make clean` over WSL2 9p Mount
- **Date / Action**: `2026-11-19` (`ACT-002`)
- **Symptom**: `rm -rf tests/__pycache__` failed immediately after `python3 -m unittest`.
- **Root Cause**: Host file indexer briefly locks `.pyc` directories on WSL2 9p mounts.
- **Fix**: Exported `PYTHONDONTWRITEBYTECODE := 1` and used `shutil.rmtree(..., ignore_errors=True)` in `Makefile` `clean`.
- **Result**: `make test` + `make clean` succeed cleanly without residue.

### RCA-003 - GitHub Push Rejected for `.github/workflows/ci.yml` Without `workflow` Scope
- **Date / Action**: `2026-11-19` (`ACT-002`)
- **Symptom**: `git push` failed with `refusing to allow an OAuth App to create or update workflow .github/workflows/ci.yml without workflow scope`.
- **Root Cause**: The active `gh` OAuth token holds `gist, read:org, repo, user` scopes only and lacks the `workflow` scope required by GitHub to push workflow YAML files.
- **Fix / Mitigation**: Excluded `.github/workflows/ci.yml` from PR so `Makefile` and test harness land cleanly on `main`; documented CI workflow addition as pending maintainer `workflow` scope authorization.
- **Result**: Remaining files push and merge cleanly; local `make lint` and `make test` run identically to CI.

### RCA-004 - `pgedge` Spock Output Plugin `SQLSTATE 42501` & Localhost Binding
- **Date / Action**: `2026-11-19` (`ACT-019` / `ACT-025`)
- **Symptom**: Initial pgEdge 3-node mesh failed subscription startup with `SQLSTATE 42501` on `spock_output` while containers bound only `localhost` and failed cross-node replication auth.
- **Root Cause**: `ghcr.io/pgedge/pgedge-postgres:17-spock5-minimal` defaults to `output_plugin_libraries='pgoutput, test_decoding'`, `listen_addresses=localhost`, and `logging_collector=on`.
- **Fix**: Overrode container command flags (`-c listen_addresses=* -c logging_collector=off -c output_plugin_libraries=pgoutput,spock_output`) and added `host replication all all scram-sha-256` to `pg_hba.conf`.
- **Result**: 3-node Spock `5.0.14` mesh converged (`2/2` replicating per node, `0` drift under `spock.delta_apply`).

### RCA-005 - Stock `postgres:17` Missing `plperl` & `DBI` for Bucardo `db_getconn`
- **Date / Action**: `2026-11-19` (`ACT-019` / `ACT-026`)
- **Symptom**: `bucardo install` and multi-master sync setup failed when targeting stock `postgres:17`.
- **Root Cause**: `bucardo.schema` defines `db_getconn()` in `plperlu` using Perl `DBI`/`DBD::Pg`, which are omitted from the standard `postgres:17` image.
- **Fix**: Built `stacks/bucardo/Dockerfile.pg` (`postgres:17` + `postgresql-plperl-17`, `libdbi-perl`, `libdbd-pg-perl`) paired with `stacks/bucardo/Dockerfile` (`debian:trixie-slim` + `bucardo` `5.6.0-4`).
- **Result**: `sync_mm` (`db1:source db2:source`) initialized cleanly (`plperlu=1`, `delta_triggers=5/5`).

### RCA-006 - Keyless `pgbench_history` Triggers `55000` / Rejection / `0A000` Across Engines
- **Date / Action**: `2026-11-19` (`ACT-021` / `ACT-031`)
- **Symptom**: Standard `pgbench -i` creates `pgbench_history` without a primary key, causing `SQLSTATE 55000` on `pg-birep` updates, silent skipping (`default_insert_only`) on `pgedge`, `validate_sync` failure on `bucardo`, and `SQLSTATE 0A000` on Citus post-distribution `ADD PRIMARY KEY`.
- **Root Cause**: Logical decoding, trigger-delta queues, and distributed hash-sharding require replica identity or upfront primary/distribution keys.
- **Fix**: Standardized `pgbench_history` with an explicit upfront surrogate PK (`hid BIGSERIAL PRIMARY KEY` or `DEFAULT unique_rowid()` on CockroachDB) before workload execution and documented the `55000`/`0A000` limits in `results/functional_limits_matrix.csv`.
- **Result**: All 8 benchmarked topologies executed Suites A-F without keyless-table breakage.

### RCA-007 - Distributed Consensus `40001` Retries, `XCEXF`, and `2/3` Raft Quorum Halt
- **Date / Action**: `2026-11-19` (`ACT-028` / `ACT-029`)
- **Symptom**: Concurrent same-row updates triggered `SQLSTATE 40001` (`WriteTooOldError` on CockroachDB, `RR` conflict on YugabyteDB) and `sysbench` logged `685` ignored errors on CockroachDB (`XCEXF` on default `TEMP TABLE` and `42601` on `LISTEN`); killing 2/3 nodes halted both clusters (`57014`/timeout) while `yugabyted` initially reported `rf=0` before full 3-node join.
- **Root Cause**: Serializable/Snapshot Raft consensus aborts conflicting writes optimistically (`40001`), forbids writes without majority (`< 2/3`), and omits async session features (`LISTEN/NOTIFY` disabled `0A000` on YugabyteDB).
- **Fix**: Added RF=3 readiness wait + memory caps in `stacks/yugabytedb/`, verified `40001` application retry convergence (`bal=1100`), and recorded all raw SQLSTATEs honestly.
- **Result**: `10/10` functional/limit probes passed across `citus`, `cockroach`, and `yugabyte`.

### RCA-008 - `pgedge` `SQL_ASCII` Encoding Rejects Non-ASCII `chr()` With `SQLSTATE 54000`
- **Date / Action**: `2026-11-19` (`ACT-051` / `ACT-064`)
- **Symptom**: During the `T14` rich-data fidelity probe, `chr()` calls for multi-byte UTF-8 codepoints failed on `pgedge` with `SQLSTATE 54000` (`requested character too large for encoding`).
- **Root Cause**: `ghcr.io/pgedge/pgedge-postgres:17-spock5-minimal` initializes default databases with `SQL_ASCII` encoding rather than `UTF8`.
- **Fix / Mitigation**: Verified raw UTF-8 byte-stream preservation across all 3 Spock nodes (`md5=f798eb5a` identical on 3/3 nodes) while explicitly preserving `SQLSTATE 54000` in `results/extended_functional_matrix.csv` and Chapter 08; production deployments must enforce `initdb -E UTF8`.
- **Result**: Documented transparently across `results/extended_functional_matrix.csv`, dashboard matrix tab, and EN/FR Chapter 08.

### RCA-009 - Native Logical Replication Sequence Non-Sync Causes Post-Failover `SQLSTATE 23505`
- **Date / Action**: `2026-11-19` (`ACT-051` / `ACT-067`)
- **Symptom**: In `T18` (`sequence_sync_after_50`), promoting or writing to the peer node after 50 `SERIAL` inserts on node 1 immediately failed with `SQLSTATE 23505` (`duplicate key value violates unique constraint`) across `pg17-logical`, `pg-birep`, `pgedge` (without Snowflake), and `bucardo`.
- **Root Cause**: PostgreSQL 17 logical decoding does not replicate sequence state changes (`last_value` stayed stuck at `1|false` on subscribers/peers), whereas physical WAL streaming (`pg17-async-streaming`, `pg17-sync-streaming`) replicated exact WAL sequence state (`66|true`) and Raft engines (`yugabyte`, `cockroach`) advanced global sequences cleanly.
- **Fix / Mitigation**: Documented the mandatory operational workarounds (Snowflake/UUIDv7 keys, disjoint `INCREMENT`/`START` strides, or `setval()` failover runbook) in Chapters 08 and 10 and recorded `23505` verbatim in `results/extended_functional_matrix.csv`.
- **Result**: Verified deterministically across all 10 topologies (`T18` matrix and Chapter 10).

### RCA-010 - `pg-birep` `FOR ALL TABLES` Sysbench Schema Propagation Catch-Up
- **Date / Action**: `2026-11-19` (`ACT-052` / `ACT-071`)
- **Symptom**: Running V2 Sysbench suites (`E2`-`E4`) dynamically created `sbtest1` on `pg_birep_node1` without automatic replication to `pg_birep_node2` under `FOR ALL TABLES`.
- **Root Cause**: PostgreSQL 17 logical replication does not propagate DDL (`CREATE TABLE`), and existing subscriptions only discover newly created `FOR ALL TABLES` relations after `ALTER SUBSCRIPTION ... REFRESH PUBLICATION` once matching DDL exists on the peer.
- **Fix**: Updated the V2 benchmark harness in `env/multi-db-docker-env` (`scripts/bench_pg_v2_lib.py`) to create symmetric Sysbench DDL on both nodes and refresh subscriptions with `copy_data = false` before workload execution.
- **Result**: All V2 Sysbench suites (`E2_sysbench_oltp_ro`, `E3_sysbench_oltp_wo`, `E4_sysbench_point_select`) converged cleanly across both `pg-birep` nodes.

### RCA-011 - M1 Solution Sheet Depth Links, PoC Script Paths, Table B Status & ASCII Governance Gap
- **Date / Action**: `2026-11-20` (`ACT-087`..`ACT-091`)
- **Symptom**: Forensic audit and Iteration 2 checks on the initial 8 `docs/{en,fr}/solutions/pg17_*.md` sheets found: (1) all 8 `[Index](../../README*.md)` links resolved to missing `docs/README*.md`; (2) `docs/ACTION_LOGBOOK.md` line 55 (`ACT-079`) held 4 non-ASCII `U+2013` en-dashes undetected by `ACCENTS` regex; (3) Table D cited bare/parent-repo script paths under `env/multi-db-docker-env/` headings; (4) `pg17_physical_streaming_patroni` omitted Table B `Status (Both)` and abbreviated `L1`/`L8`, while `pg17_standalone` L24 mixed standalone (`-93.4%`) and sync LAN (`-86.1%`) denominators.
- **Root Cause**: Solution sheets live 3 levels below repo root (`docs/{en,fr}/solutions/`), `test_governance_and_security.py` checked only French accented characters rather than `ord(c) > 127`, and Table D paths mixed submodule (`scripts/pg_*/`) and parent-repo (`scripts/`) locations.
- **Fix**: Remediated all 8 M1 sheets across atomic `< 15,000` B PRs (`#174`, `#176`, `#178`, `#180`, `#182`), fixing `../../../README*.md` footers, exact submodule script paths, Table B `Status` and Table C `L1`/`L8` CSV parity, denominator/p99 wording, and 100% 7-bit ASCII governance registers.
- **Result**: `0` broken relative links across all 8 sheets, `0` missing PoC paths, `0` non-ASCII lines in `ACTION_LOGBOOK.md` and `RCA_REGISTER.md`, and `make test` (`13/13` OK) + `make lint` passing on `main`.

### RCA-012 - Unverified `#16 pg17-logical` Reference Anchor in `pglogical2` EN/FR Sheets
- **Date / Action**: `2026-11-20` (`ACT-096`, `ACT-097`, `ACT-100`)
- **Symptom**: M2 Verification Wave (`auditor_m2_1`, `reviewer_m2_1`, `reviewer_m2_2`, `challenger_m2_1`) detected unverified inflated `A_single_rw` TPS and underestimated `T15` lag figures for `#16 pg17-logical` on line 94 of `docs/{en,fr}/solutions/pglogical2.md`, conflicting with `results/benchmark_summary.csv:65` (`532.38` TPS), `results/extended_functional_matrix.csv:5` (`p50=1.68ms`), and `docs/{en,fr}/solutions/pg17_logical_unidirectional.md`.
- **Root Cause**: The comparison-table anchor for `#16 pg17-logical` was written without programmatic verification against `results/benchmark_summary.csv` and `results/extended_functional_matrix.csv`, and the erroneous values were propagated from EN (`PR #192`) into FR (`PR #194`).
- **Fix**: Replaced the erroneous `#16 pg17-logical` anchor values on line 94 of `docs/{en,fr}/solutions/pglogical2.md` with verified `532.38 TPS` (`A`) and `1.68 ms` (`T15`) under `Issue #199` alongside `forward_origins='{all}'` (`L58`) and FR prose alignment (`L24`, `L85`, `L92`). Non-regression rule: cross-check every comparison-table baseline number programmatically against `results/*.csv` before opening any documentation PR.
- **Result**: `0` unverified anchor metrics across `pglogical2` EN/FR sheets, 100% `results/*.csv` parity, 7-bit ASCII compliance (`ord(c) <= 127`) in governance registers, and `make test` (`13/13` OK) + `make lint` passing on `main`.

### RCA-013 - Sysbench `tx_committed` vs. `tx_failed` Denominator Conflation in `cockroachdb.md`
- **Date / Action**: `2026-11-20` (`ACT-110`, Issue `#219`)
- **Symptom**: M3 adversarial verification (`teamwork_challenger_m3_1`) reproduced an arithmetic misstatement on line 71 of `docs/en/solutions/cockroachdb.md` (`685 of 902`) and `docs/fr/solutions/cockroachdb.md` (equivalent `685 / 902`), which implied a `75.9%` abort rate instead of the true `43.2%` (`685 / 1,587`).
- **Root Cause**: In `scripts/bench_pg_lib.py:225-226` and `results/logs/cockroach.log:184-191`, `sysbench` `transactions` (`902`) records committed transactions (`tx_committed`) separately from `ignored errors` (`685`, captured as `tx_failed`), so total attempted transactions equal `tx_committed + tx_failed = 902 + 685 = 1,587`.
- **Fix**: Updated line 71 in both `docs/en/solutions/cockroachdb.md` (`685` failed with `902` committed / `1,587` attempted) and `docs/fr/solutions/cockroachdb.md` (matching French wording for `685` failed, `902` committed / `1 587` attempted), and audited all 8 M3 sheets (`citus`, `yugabytedb`, `cockroachdb`, `opentenbase_pgxl` EN/FR) confirming no other sheet conflates `tx_committed` with total attempted transactions.
- **Result**: Exact parity restored with `results/benchmark_summary.csv` and `results/logs/cockroach.log:184-191`, 149-line EN/FR parity preserved, 7-bit ASCII compliance (`ord(c) <= 127`) verified in governance registers, and `make test` (`13/13` OK) + `make lint` passing.

### RCA-014 - M5 Catalog ID #14/#16 Collision, 03a EDB PGD Drift, and Stale Ch. 01 Status Remediation
- **Date / Action**: `2026-11-20` (`ACT-121`..`ACT-128`, Issues `#241`, `#245`, `#247`, `#253`, `#255`)
- **Symptom**: Pre-M5 repository audit detected: (1) `#14` vs `#16` Catalog ID collision tagging `pg17-logical` as `#14` in `README.md:32`, `README.fr.md:22`, and `docs/en/06_empirical_test_and_benchmark_results.md:26` while `#14` was assigned to Legacy Trigger Systems (`Slony-I / Londiste / RubyRep`); (2) `docs/en/03a_solutions_native_and_extensions.md:91,95` omitting `#16` and referencing non-existent `lww_element` / reversed `bdr.global_sequences` order; and (3) stale `Pending` / `phase empirique suivante` markers and unlinked `02`-`10` references in `01` EN/FR.
- **Root Cause**: Chapter 10 introduced `pg17-logical` (`#16`) after early `results/functional_limits_matrix.csv` (`#14 Baseline`) and Chapter 01/03a/06 texts were authored, and `03a` pre-dated the `edb_pgd.md` sheet audit.
- **Fix**: Reassigned all `pg17-logical` documentation references to `#16` with explicit disambiguation footnotes preserving read-only `results/functional_limits_matrix.csv`, added `#16` subsections and harmonized `bdr.crdt_*` / `bdr.conflict_history` / `bdr.global_sequences` in `03a` EN/FR, updated `01` EN/FR status and links, and added 17-row Solutions Catalog tables to `README.md` / `README.fr.md` (verified `pg17_standalone.md:147` already uses `Logique`).
- **Result**: Zero broken relative links across all 59 Markdown files, zero `#14`/`#16` adjacency collisions, 100% 7-bit ASCII governance registers, and `make test` (`13/13` OK) + `make lint` passing.

### RCA-015 - Ch. 06 Suite E Denominator Contradiction, Cross-Chapter Precision Drift, and Tier 5 E2E Blind Spots
- **Date / Action**: `2026-11-20` (`ACT-133`..`ACT-136`, Issues `#265`, `#267`+)
- **Observed Symptom**: M6 Tier 5 adversarial review (`teamwork_challenger_m6_t5_1`, `teamwork_challenger_m6_t5_2`) found: (1) `docs/en/06_empirical_test_and_benchmark_results.md:82-84` reported Suite E `tx_failed` against `tx_committed` (`9 (of 3,797)`, `685 (of 902)`) instead of total attempted transactions (`committed + failed` = `3,806` and `1,587`), contradicting `results/logs/cockroach.log:184-186`, `README.md:18`, `cockroachdb.md:71`, and `06` line 88 (`43.2%` abort exposure); (2) minor cross-chapter drift (`#15a` `T1`/`N1` vs `T0`/`N0`, `snowflake.node` `1..1024` vs `1..1023`, FR `03b` OpenTenBase `PG 10/14` vs `PG 10-11`, and `pgedge_spock.md:133` omitting `BYTEA=65536B;`); and (3) E2E test blind spots (`test_solution_sheets.py` accepting `flowchart XX`, space-separated quotes, and `ma OR mb`, `test_solution_sheets_parity.py` covering only 1 of 4 benchmark CSVs without row-scoping or README 4-column catalog/headline checks, and `Makefile:75` failing on hyphenated `make test-solution-sheets`).
- **Root Cause Analysis**: Chapter 06 Suite E table copied `tx_committed` denominators before `RCA-013` fixed `cockroachdb.md`, early chapter drafts predated sheet verification, and Tiers 1-4 E2E tests targeted core summary parity within `< 14 KB` per file without an adversarial Tier 5 module.
- **Applied Change / Fix**: Aligned Suite E denominators (`3,806` / `2,574` / `1,587`) in EN/FR Chapter 06, harmonized `03a`/`03b`/`pgedge_spock.md` EN/FR details (`ACT-133`), logged `RCA-015` (`ACT-134`), hardened `test_solution_sheets.py`, `test_solution_sheets_parity.py`, and `Makefile:75` (`ACT-135`), and added `tests/test_solution_sheets_tier5.py` covering README 4-column catalogs, headline parity, all 4 benchmark CSVs row-by-row, matrix metrics, and EN/FR table parity (`ACT-136`).
- **Result & Non-Regression Test**: `0` denominator contradictions, `0` cross-chapter/sheet precision drifts, `100%` of injected Tier 5 failure probes caught with `0` false positives, and `make test && make lint` passing on `main`.

### RCA-016 - PostgreSQL 18 Official Docker Image `PGDATA` Path & `VOLUME` Layout Change
- **Date / Action**: `2026-11-20` (`ACT-138`, `ACT-141`)
- **Observed Symptom**: Existing PostgreSQL 17 Docker Compose volume mounts targeting `/var/lib/postgresql/data` fail to persist or initialize cleanly under `postgres:18` (`18.6`).
- **Root Cause Analysis**: Upstream `docker-library/postgres` changed `postgres:18` defaults to `PGDATA=/var/lib/postgresql/18/docker` with parent `VOLUME /var/lib/postgresql` to support major-version `pg_upgrade` side-by-side directories.
- **Applied Change / Fix**: Mounted named volumes at `/var/lib/postgresql` and aligned `PGDATA` expectations across the 3 new PG 18.6 Compose stacks (`pg18-streaming`, `pg18-logical`, `pg18-birep`) in `env/multi-db-docker-env` `v2.3.0` (`8ea028b7`) and documented the breaking change in Chapter 12.
- **Result & Non-Regression Test**: All 5 PostgreSQL 18.6 topologies initialize, crash-recover (`T16` `RPO=0`), and pass `make lint` across all 12 Compose stacks.

### RCA-017 - PostgreSQL 18 `io_method=io_uring` Fails With `EPERM` Under Default Docker Seccomp
- **Date / Action**: `2026-11-20` (`ACT-138`, `ACT-140`)
- **Observed Symptom**: Starting `postgres:18` with `-c io_method=io_uring` aborts immediately with `EPERM` inside standard unprivileged Docker containers.
- **Root Cause Analysis**: Docker's default seccomp profile blocks `io_uring_setup` syscalls for container security isolation, whereas PostgreSQL 18's default `io_method=worker` (`io_workers=3`) uses standard POSIX workers.
- **Applied Change / Fix**: Standardized the PG 18.6 PoC stacks on default `io_method=worker`, executed controlled A/B probes (`worker` cut cold sequential scan latency `-18.5%` from `1,018.3 ms` to `829.4 ms`, while small `fsync` RW ran `290.75` vs `323.98 TPS` with `data_checksums=on`), and recorded `io_uring=EPERM` verbatim in `results/functional_limits_pg18.csv` and Chapter 12.
- **Result & Non-Regression Test**: Deterministic AIO behavior verified across all 5 PG 18.6 topologies without requiring privileged containers.

### RCA-018 - PostgreSQL 18.6 `FOR ALL SEQUENCES` / `REFRESH SEQUENCES` Rejected (`SQLSTATE 42601`)
- **Date / Action**: `2026-11-20` (`ACT-138`, `ACT-140`)
- **Observed Symptom**: Executing `CREATE PUBLICATION ... FOR ALL SEQUENCES` or `ALTER SUBSCRIPTION ... REFRESH SEQUENCES` on PostgreSQL 18.6 fails with `SQLSTATE 42601` (`syntax error`), and `T18` subscriber sequences stay at `1|false` causing post-failover `SQLSTATE 23505`.
- **Root Cause Analysis**: Native logical sequence synchronization was deferred from PostgreSQL 18 to PostgreSQL 19, leaving `SERIAL` non-sync unchanged from PG 17 (`RCA-009`), while PostgreSQL 18 added native RFC 9562 `uuidv7()` and the 7th conflict counter `confl_multiple_unique_conflicts`.
- **Applied Change / Fix**: Recorded `SQLSTATE 42601` verbatim in `results/functional_limits_pg18.csv` and Chapter 12, and verified native `uuidv7()` active-active convergence on `pg18-birep` (`50/50` dual-node inserts, `0x 23505`, `H_append_only_insert = 2,066.70 TPS`, `3.30x` vs PG 17).
- **Result & Non-Regression Test**: Honest PG 18.6 capability boundary verified across `pg18-logical` and `pg18-birep` and asserted by `tests/test_benchmark_artifacts.py`.

### RCA-019 - Canonical GitHub Repository Redirects, True Watchers & Tag-Only Release Fallback
- **Date / Action**: `2026-11-20` (`ACT-137`, `ACT-140`)
- **Observed Symptom**: Naive GitHub REST queries misreported SymmetricDS via redirected slug `JumpMind/symmetric-ds`, omitted `GoogleCloudPlatform/pgadapter`, duplicated star counts via `watchers_count`, and returned HTTP 404 on `/releases/latest` for tag-only projects (`postgres/postgres`, `pgEdge/spock`, `cockroachdb/cockroach`, `pgpool/pgpool2`).
- **Root Cause Analysis**: GitHub's REST `watchers_count` aliases `stargazers_count` (true watchers live in `subscribers_count`), organization renames redirect canonical slugs, and mature C/Go repositories publish Git tags without GitHub Release objects.
- **Applied Change / Fix**: Implemented `scripts/collect_popularity.py` to target canonical `jumpmindinc/symmetric-ds` and `GoogleCloudPlatform/pgadapter` (marked client-proxy only), read `subscribers_count`, compute exact commit/contributor counts via `per_page=1` `Link: rel="last"` pagination without cloning, and fall back to GraphQL `TAG_COMMIT_DATE DESC`.
- **Result & Non-Regression Test**: Verified 21 catalog rows (`18` public repos + `3` proprietary/managed engines) in `results/project_popularity.csv` and `tests/test_benchmark_artifacts.py`.

### RCA-020 - WSL2 `/tmp` `tmpfs` Auto-Shutdown Wipe During Multi-PR Staging
- **Date / Action**: `2026-11-20` (`ACT-139`, `ACT-140`)
- **Observed Symptom**: Staging modified tracked files into WSL2 `/tmp/cps_v3_stage/` before `git checkout -- .` lost the staged copies when the WSL2 VM briefly idled and restarted between host commands.
- **Root Cause Analysis**: WSL2 mounts `/tmp` as volatile RAM-backed `tmpfs`, which is purged automatically whenever the WSL2 distribution shuts down on idle timeout.
- **Applied Change / Fix**: Relocated staging buffers strictly to persistent host scratch storage outside the repository, verified 100% byte-for-byte parity on all recovered Wave 3 dashboard and documentation files, and normalized LF line endings prior to every atomic commit.
- **Result & Non-Regression Test**: All 24 atomic Wave 3 PRs landed cleanly with exact verified file sizes, `node --check` passing on all 11 JS bundles, and `make test` (`20/20` OK).

### RCA-021 - YT Cluster `1.21.3` Default `cc=half` Synchronous 2PC vs Async `cc=0` Behavior
- **Date / Action**: `2026-11-20` (`ACT-143`, `ACT-146`)
- **Observed Symptom**: Default YT Cluster `1.21.3` (PostgreSQL `18.7` + `yt_cluster 1.21` / `ytserv`) write transactions exhibited quorum synchronous 2PC latency and cross-node commit coordination overhead (`A_single_rw = 20.63 TPS`, `p95 = 1,330.433 ms`, `B2_overlap_rw = 10.69 TPS`, `F_wan_netem_25ms = 2.25 TPS`, `p95 = 5,557.313 ms`), contrasting with async mode (`cc=nodes>=0`, `yt-cluster-async`, `A_single_rw = 41.45 TPS`, `B2_overlap_rw = 55.03 TPS`, `D_hot_conflict = 163.01 TPS`, `F_wan_netem_25ms = 4.78 TPS`) while read-only local queries reached `C_multinode_ro = 48,787.74 TPS` and `E4_sysbench_point_select = 165,472.75 TPS`.
- **Root Cause Analysis**: YT Cluster defaults `def_cluster_commit` to `{"at_least":0,"mode":1}` (`half` synchronous 2PC across `ytserv` nodes with `sequential_consistency=0`), enforcing zero-drift multi-master consistency (`0` drift across all suites, emitting `55409` / `40001` conflict retries) at the cost of write-path 2PC RTT amplification, whereas explicit `cc=nodes>=0` switches to asynchronous commit dispatch.
- **Applied Change / Fix**: Benchmarked and documented both modes side-by-side (`yt-cluster` sync `cc=half` and `yt-cluster-async` `cc=0`, `22` rows total) in `results/benchmark_yt_cluster.csv`, `dashboard/data_bench_yt.js`, and `docs/{en,fr}/solutions/yt_cluster_lite.md`.
- **Result & Non-Regression Test**: Both modes verified end-to-end with `0` balance drift in `results/benchmark_yt_cluster.csv` and enforced by `tests/test_benchmark_artifacts.py` and `tests/test_solution_sheets_parity.py`.

### RCA-022 - YT Cluster `SAVEPOINT` Rollback Rejection (`SQLSTATE 0A000`) & `min_cluster_size=2` Halt (`SQLSTATE 57P03`)
- **Date / Action**: `2026-11-20` (`ACT-143`, `ACT-146`)
- **Observed Symptom**: Executing `SAVEPOINT` rollback failed with `SQLSTATE 0A000` (`rows=0`), and stopping 2 of 3 cluster nodes blocked client writes with `SQLSTATE 57P03` (`yt_synchronize: Network: YT-E1852`) under `min_cluster_size=2` (while single-node SIGKILL also briefly returned `57P03` during the 8 s party failover window before recovering `20/20` with `RPO=0`).
- **Root Cause Analysis**: YT Cluster's distributed 2PC coordinator does not support subtransaction savepoint rollback across coordinated PostgreSQL nodes, and quorum safety blocks writes once active nodes drop below `min_cluster_size=2` to prevent split-brain divergence.
- **Applied Change / Fix**: Recorded `0A000`, `40001`, `55409`, and `57P03` verbatim in `results/functional_limits_yt_cluster.csv`, `results/logs/yt-cluster-benchmark.log`, and `docs/{en,fr}/solutions/yt_cluster_lite.md`, and asserted all four SQLSTATEs in `tests/test_solution_sheets_parity.py`.
- **Result & Non-Regression Test**: All four SQLSTATE boundaries are reproducibly tested and verified in `make test` (`20/20` OK).

### RCA-023 - Stale `.s.YT.5432.pid` Lock File Triggers `YT-E1104` on Unclean Container Restart
- **Date / Action**: `2026-11-20` (`ACT-143`, `ACT-147`)
- **Observed Symptom**: Restarting a SIGKILL-terminated `ytserv` container failed startup with `YT-E1104` on PID reuse due to a lingering `.s.YT.5432.pid` lock file.
- **Root Cause Analysis**: Unclean container termination skips graceful `ytserv` shutdown hooks, leaving `.s.YT.5432.pid` on the persisted socket/data path and preventing `ytserv` from binding cleanly on container restart.
- **Applied Change / Fix**: Added deterministic stale PID cleanup during container startup in `env/multi-db-docker-env` `v2.4.0` (`e130508f89bf9c9c61cad3f7aa8d9299e4bcca93`, `docker-compose-yt-cluster.yml`) and documented the `YT-E1104` risk in `results/functional_limits_yt_cluster.csv` and `docs/{en,fr}/solutions/yt_cluster_lite.md`.
- **Result & Non-Regression Test**: Verified clean crash-recovery (`T16`, `20/20`, `RPO=0`) and deterministic `make lint` validation across all 13 submodule Compose stacks.

### RCA-024 - YT Cluster Async Non-Leader WAN Bypass & `sbtest` `SQLSTATE 55000` `recon` Lock
- **Date / Action**: `2026-11-21` (`ACT-171`, `multi-db-docker-env` `v2.4.1` `#336`)
- **Observed Symptom**: Static `yt1` async WAN sweeps were non-monotonic (`92.08 -> 4.78 -> 81.06`) and `E3_sysbench_oltp_wo` hit `SQLSTATE 55000` (`recon` row blocked) after `E_sysbench_oltp_rw`.
- **Root Cause Analysis**: Leader `yt1` bypassed peer `netem`, and async concurrent `E_rw` left `recon`-quarantined diverged rows on reused `sbtest1..4` tables.
- **Applied Change / Fix**: `env/multi-db-docker-env` (`v2.4.1`, `0ec32dd`) targets non-Leader `wn`, adds cooldown/retry and isolated `prep_sb()` before `E3`; updated CSV, `#18` sheets, Ch. `06` & `09`.
- **Result & Non-Regression Test**: 36/36 YT rows pass (`drift = 0`), monotonic async WAN (`41.45 -> 8.47 -> 4.78 -> 2.90 TPS`), `E3 = 133.55 TPS` (`make test` + `make lint`).

### RCA-025 - V5 `PG_SCALE=20` Production Tuning Traps (Citus Scatter, CRDB `42P02`/`42501`, YT CLI & `55409` Exit)
- **Date / Action**: `2026-11-21` (`ACT-184`, `multi-db-docker-env` `v2.6.1` `3515629`)
- **Observed Symptom**: Initial `PG_SCALE=20` runs surfaced five failures/bottlenecks: (1) Citus `pgbench_history` colocated on `bid` triggered 32-shard scatter on `WHERE aid=:aid` (`40.56 TPS`, `197.2ms` avg); (2) PG 17 (`17.11`) failed on PG 18 `io_method`/`io_workers` GUCs and `io_uring` hit Docker `EPERM`; (3) CockroachDB `v25.4` rejected `sql.defaults.default_transaction_isolation` (`42P02`) and `ALTER ROLE ALL` ignored `root` (`42501`); (4) YT `postgres -c shared_preload_libraries=...` clobbered `conf.d/yt.conf` and `pgbench` exited `RC=2` on `55409`; (5) Yugabyte `COPY` at `PG_SCALE=20` risked OOM and `pgedge` needed peer history drain before `hs[0]` reset.
- **Root Cause Analysis**: (1) `pgbench` hot updates filter by `aid`, not `bid`; (2) `io_method` is PG 18+ only and Docker seccomp blocks `io_uring`; (3) CRDB `v25.4` requires `sql.txn.read_committed_isolation.enabled=true` plus a non-`root` `bench` role; (4) CLI `-c` overrides include files and `pgbench` only retries `40001`/`40P01`; (5) DocDB tablet splits and Spock `-old` delta replay are sensitive to bulk-load memory and residual queued deletes.
- **Applied Change / Fix**: Built modular `v2.6.1` `bench_pg_optimized_runner.sh` (`fillfactor=90`, `lz4` WAL, PG 18/YT `io_method=worker/4`, `-M prepared`, `WARMUP_S=5`, Spock `delta_apply` + drain, Citus `colocate_with=>'pgbench_accounts'`, Yugabyte `50k` chunked inserts + `RC` + `CACHE 1000` + HAProxy `:15470`, CRDB `v25.4` HAProxy `:15480` + `bench` role, YT `YT_MAX_PREPARED=300` + `ytctl` parallel tokens + Leader affinity + Lua `55409`/`40001`/`40P01` hook); documented in Ch. `13`, `06 Section 8`, `09`, `README*` with `chart_12`/`chart_13`.
- **Result & Non-Regression Test**: `318/318` sequential rows collected (`results/benchmark_optimized.csv`), `0` drift on `pgedge`, `sync`, Raft, Citus, and YT (`317/318` `tx_failed=0`, only `yt-cluster-async | D` `tx_failed=1`), monotonic WAN sweeps across all 8 WAN-enabled consensus/sync stacks, and `make test && make lint` pass.

### RCA-026 - Dashboard Sharding Imbalance, Collector 301/Timeout Traps & Chart E1/Empty Regressions
- **Date / Action**: `2026-11-22` (`ACT-193`/`ACT-194`, PRs `#530`-`#560`)
- **Observed Symptom**: Baseline dashboard sharding skewed toward early shards, `collect_popularity.py` parsed intermediate HTTP `301` redirect JSON and risked hanging without `gh` timeouts, `generate_charts*.py` failed on empty data or hardcoded `E1_` vs `E_` suite names, `charts.js` duplicated integer ticks and collided >4 sweep endpoint labels, and `app.js` left CSV cells/tooltips unescaped.
- **Root Cause Analysis**: Greedy single-threshold sharding filled shards unevenly; `gh api -i` prepends intermediate HTTP headers/bodies on moved repos; chart generators duplicated parsing helpers instead of sharing validated routines; dashboard scripts duplicated formatting/sorting without boundary escaping.
- **Applied Change / Fix**: Implemented byte-balanced 3-way `shard_rows` (`55+56+67=178` rows) + `math.isfinite` `parse_num`, `split_http_response` + `run_gh(..., timeout=30)`, shared `scripts/chart_meta.py`, shared `window.LPUtil` helpers, tick dedup & endpoint Y-spacing, XSS/CSV formula escaping, and Python/Node unit guards (`tests/test_benchmark_artifacts.py`).
- **Result & Non-Regression Test**: Regenerated `chart_08..13` + balanced shards (`178` + `318` rows), `31/31` unit tests (Windows + WSL), Node VM harness, `make pages-check`, and Chrome headless CDP E2E pass.

### RCA-027 - Stripped-Script PACELC Test Regression on Standalone `LPUtil` Consumer (`opt.js`)
- **Date / Action**: `2026-11-22` (`ACT-194`, PR `#554`)
- **Observed Symptom**: `tests/test_pacelc_selector.py` (`test_js_scoring_engine_and_ui_in_node`) failed when `opt.js` unconditionally destructured `window.LPUtil` because line 100 omits `matrix.js` when loading `index.html` scripts into Node VM.
- **Root Cause Analysis**: Defining `window.LPUtil` inside `matrix.js` introduced an implicit runtime dependency when another test evaluates `opt.js` without `matrix.js`.
- **Applied Change / Fix**: Added a `W.LPUtil || {}` defensive guard with compact local fallback helpers inside `dashboard/opt.js` (`11,976` B `< 14,000` B cap) while leaving `tests/test_pacelc_selector.py` unmodified.
- **Result & Non-Regression Test**: Both `test_pacelc_selector.py` and `test_dashboard_js_syntax_and_unit_behavior` (`31/31` OK) plus Chrome CDP UI checks pass without skipping.

### RCA-028 - Stale 11-Topology Counts, CockroachDB Version Drift & STE Structural Violations
- **Date / Action**: `2026-11-22` (`ACT-196`..`ACT-198`, Issues `#565`, `#567`, `#569`)
- **Observed Symptom**: Documentation audit found stale 11-topology and CockroachDB `v24.x`-only counts in `stacks/README.md`, >20/25-word sentences, semicolons, forbidden modals, French `eventuellement`, and multi-line HTML/chart blocks failing `ste_check.py`.
- **Root Cause Analysis**: Incremental updates across benchmark waves updated Compose stacks and CSVs without a unified STE procedural/mixed check or centralized stack/version cross-reference across `README*.md`, `stacks/README.md`, and `docs/`.
- **Applied Change / Fix**: Updated `stacks/README.md` to 13 Compose stacks / 18 active topologies (`cockroachdb/cockroach:latest-v25.4` active + `v24.3.0` V1/V2 note) and refactored `README.md`, `README.fr.md`, and `stacks/README.md` to 0 STE procedural errors.
- **Result & Non-Regression Test**: Windows `unittest` (`31/31`) and WSL `make test lint check-math check-security` pass across PRs `#566`, `#568`, and `#569`.


### RCA-029 - Cross-Document Drift, Unchecked Weak Modals & Submodule Image Tag Skew
- **Date / Action**: `2026-11-23` (`ACT-199`..`ACT-254`, Issues `#571`..`#681`)
- **Observed Symptom**: Documentation audit identified residual CockroachDB `v24.x`-only prose, missing Diataxis quadrant portal, weak modals and non-CSV `via` across `README*`, chapters `01`-`13`, and 38 solution sheets, plus stale `v2.6.2` and `haproxy:2.9-alpine` references in `README.md` vs submodule `v2.6.3` (`haproxy:lts-alpine`).
- **Root Cause Analysis**: Previously no automated test verified GFM `#anchor` targets, `Makefile` references, forbidden modals, or ASD-STE100 sentence/semicolon limits across Markdown docs, and submodule image tags changed upstream without root README sync.
- **Applied Change / Fix**: Refactored every EN/FR chapter and all 38 solution sheets to 0 STE structural errors, added `docs/index.md` Diataxis portal linked from `README*`, added stdlib `tests/test_docs_hygiene.py`, and synced `env/multi-db-docker-env` `v2.6.3` (`acfb0c2b`) + `haproxy:lts-alpine`.
- **Result & Non-Regression Test**: Windows `unittest` (`35/35`) and WSL `make test` (`35/35`), `make lint`, `make check-math`, `make check-security`, and `make pages-check` pass.

### RCA-030 - MkDocs CLI `sys.path` Slugify & SSH Workflow Push Resolution (`#683-#687`)
- **Date / Action**: `2026-11-23` (`ACT-255`..`ACT-257`)
- **Observed Symptom**: Bare `mkdocs build` failed resolving `!!python/name:scripts.mkdocs_hooks.gfm_slugify` without `PYTHONPATH=.`, and HTTPS OAuth pushes lacked `workflow` scope (`RCA-003`).
- **Root Cause Analysis**: Console-script `mkdocs` entrypoints omit CWD from `sys.path` during YAML parse, and the `gh` HTTPS token excludes `workflow` scope.
- **Applied Change / Fix**: Attached `gfm_slugify` in `on_config()` (`scripts/mkdocs_hooks.py`), switched `origin` to SSH (`git@github.com`), and added `scripts/build_mkdocs.py` plus `.github/workflows/docs-publish.yml`.
- **Result & Non-Regression Test**: `build_mkdocs.py --strict --check`, Windows `unittest`, and WSL suites pass with zero banned paths or tokens.

### RCA-031 - Dual EN/FR MkDocs Separation, Cross-Language Links & Workflow OAuth Scope (`#713-#717`)
- **Date / Action**: `2026-11-24` (`ACT-270`..`ACT-272`)
- **Observed Symptom**: Splitting `mkdocs.yml` (EN `/`) and `mkdocs.fr.yml` (FR `/fr/`) initially overlapped on `site/fr/`, broke cross-language `.md` links under `--strict`, risked breaking `/overview-fr/` smoke checks, and remained subject to HTTPS OAuth `workflow` scope limits (`RCA-003`).
- **Root Cause Analysis**: MkDocs clears target `-d` directories per build, excluded sibling-language docs do not emit local targets unless rewritten by hooks, and modifying `.github/workflows/*.yml` requires `workflow` scope (`IDEA-002`).
- **Applied Change / Fix**: Separated `mkdocs.yml` (`exclude_docs`, EN `nav`) and `mkdocs.fr.yml` (`theme.language: fr`, FR `nav`), added `_alt_url` cross-language rewriting and virtual `docs/fr/index.md` mapping in `scripts/mkdocs_hooks.py`, added Apache `.htaccess` `/overview-fr/` -> `/fr/overview-fr/` redirect plus EN/FR isolation guards in `scripts/build_mkdocs.py`, and executed strict EN+FR checks inside `tests/test_mkdocs_publishing.py` without altering `.github/workflows/*.yml`.
- **Result & Non-Regression Test**: `40/40` `unittest`, `build_mkdocs.py --strict --check`, and `audit_helpers.py` (`language_mix=0`) pass.

### RCA-032 - Relative hreflang, Missing Portal SEO Files & Bare Homepage Title (`#729`)
- **Date / Action**: `2026-12-21` (`ACT-278`)
- **Observed Symptom**: Live portal audit detected missing `robots.txt` / `llms.txt`, unversioned `BingSiteAuth.xml` in CI staging, relative `hreflang` (`/`, `/fr/`) without `x-default`, bare 24-char homepage `<title>`, and zero OpenGraph/Twitter/JSON-LD metadata.
- **Root Cause Analysis**: `mkdocs.yml` and `mkdocs.fr.yml` set relative `extra.alternate` paths without `overrides/main.html`, and `scripts/build_mkdocs.py` only emitted `.htaccess`.
- **Applied Change / Fix**: Added `robots.txt`, `llms.txt`, and `BingSiteAuth.xml` emitters and `REQUIRED_SITE_FILES` assertions in `scripts/build_mkdocs.py`, updated `extra.alternate` URLs to absolute `https://postgresql-cluster.lightpath.fr/...`, and added `overrides/main.html` for `<= 60`-char homepage titles, `hreflang="x-default"`, OG/Twitter tags, and `SoftwareSourceCode`/`TechArticle` JSON-LD.
- **Result & Non-Regression Test**: Full `unittest` suite and `scripts/build_mkdocs.py --strict --check` pass cleanly.

### RCA-033 - Root-Hardcoded hreflang Alternates on Bilingual Subpages (`#731`)
- **Date / Action**: `2026-12-21` (`ACT-279`)
- **Observed Symptom**: Bilingual subpages (`/ACTION_LOGBOOK/`, `/fr/ACTION_LOGBOOK/`) emitted `<link rel="alternate" hreflang="en|fr|x-default">` pointing to portal root instead of each page's own URL and translated counterpart.
- **Root Cause Analysis**: Static `extra.alternate` entries in `mkdocs.yml` and `mkdocs.fr.yml` apply a single root URL across all pages during separate EN/FR builds.
- **Applied Change / Fix**: Added `scripts/mkdocs_seo.py`, wired `rewrite_bilingual_hreflang()` / `verify_bilingual_hreflang()` in `scripts/build_mkdocs.py`, updated `overrides/main.html`, and added unit/strict-build assertions in `tests/test_mkdocs_publishing.py`.
- **Result & Non-Regression Test**: Full `unittest` suite (`44/44`) and `build_mkdocs.py --strict --check` pass cleanly.

### RCA-034 - PostgreSQL 19.0 Native Clustering Probes, Sequence Refresh & Bucardo GUC Removal
- **Date / Action**: `2026-12-25` (`ACT-298` / `#948`, `#949`)
- **Observed Symptom**: `pg19-birep` concurrent `SERIAL` inserts still raised `SQLSTATE 23505` even with `FOR ALL SEQUENCES` publications (`functional_limits_pg19.csv` `L1`), `pg_stat_subscription_stats` recorded non-zero apply conflicts on `pg19-logical` (`confl_update_missing=1`, `confl_delete_missing=1`) and `pg19-birep` (`confl_update_origin_differs=1`, `confl_update_missing=1`, `confl_delete_missing=1`), and `bucardo install` failed on `postgres:19` at `bucardo.schema:41` (`unrecognized configuration parameter "escape_string_warning"`).
- **Root Cause Analysis**: PG 19 `FOR ALL SEQUENCES` synchronizes sequence values only on initial snapshot or explicit `ALTER SUBSCRIPTION ... REFRESH SEQUENCES` rather than per-`nextval()` distributed coordination; PG 19 also removed the legacy `escape_string_warning` GUC referenced by Bucardo 5.6.0's schema installer. Meanwhile `REPACK (CONCURRENTLY)` (`PASS`), `WAIT FOR LSN` (`MODE 'standby_replay'`, `PASS`), dynamic `effective_wal_level` (`replica->logical`), and `io_min_workers=2` / `io_max_workers=4` (`io_method=worker`, while `io_uring` stays `EPERM` under Docker seccomp) operated cleanly across the 5 `pg19-*` topologies.
- **Applied Change / Fix**: Documented PG 19 sequence refresh semantics, `REPACK (CONCURRENTLY)`, `WAIT FOR LSN`, conflict telemetry, and `uuidv7()` active-active key generation in Chapter 15 and Solution Sheet `#19` (`pg19_native_clustering`), while keeping Bucardo 5.6.0 pinned to `postgres:18` (`multi-db-bucardo-pg18:latest` in `env/multi-db-docker-env` `v2.8.0`) and recording its PG 19 incompatibility across Chapters `03b`, `04`, `07`, `08`, `13`, `15`, and `#9 bucardo`.
- **Result & Non-Regression Test**: All `87/87` PG 19 baseline rows, `5/5` PG 19 limit matrix rows, and `405/405` `PG_SCALE=20` tuned rows pass verification alongside `unittest` math, hygiene, and parity suites.

### RCA-035 - YT Cluster 1.21.23 `0A000` `SAVEPOINT` & `55409` Retry Handling
- **Date / Action**: `2026-12-25` (`ACT-298` / `#948`, `#949`)
- **Observed Symptom**: Upgraded YT Cluster `1.21.23` (`PG 18.7`) continued rejecting write-transaction `SAVEPOINT` calls with `SQLSTATE 0A000` under `ytserv` distributed XA coordination and raised `SQLSTATE 55409` contention retries during `sysbench` and `pgbench` runs under `PG_SCALE=2` and `PG_SCALE=20`.
- **Root Cause Analysis**: `ytserv` intercepts statement routing and 2PC/XA transaction state outside PostgreSQL's single-node subtransaction rollback mechanics, blocking write `SAVEPOINT` (`0A000`) and surfacing lock/serialization conflicts as `55409`.
- **Applied Change / Fix**: Preserved `/tmp/sb_wrap.lua` (`55409`/`40001`/`40P01` ignore + `ROLLBACK`) and `YT_RETRY_PY` (`pgbench` `RC=2` retry) in `v2.8.0` runners, refreshed `results/benchmark_yt_cluster.csv` (`36` rows) and `results/benchmark_optimized.csv` (`yt-cluster*` rows), and updated Solution Sheet `#18` (`yt_cluster_lite`) and Chapter `13`.
- **Result & Non-Regression Test**: `36/36` baseline rows (`0` drift) and tuned `yt-cluster*` runs (`sysbench E` unblocked from `0` to `23.98`/`27.89 TPS`, `0` drift in `B2`/`D`) pass cleanly.

### RCA-036 - CockroachDB `v26.4.3` `FREEZE` Rejection & YugabyteDB `2026.1.3.3-b3` HAProxy TLS Health Check
- **Date / Action**: `2026-12-25` (`ACT-298` / `#948`, `#949`)
- **Observed Symptom**: `pgbench 17.11 -i -I g` emitted `COPY ... WITH (FREEZE ON)` which CockroachDB `v26.4.3` rejected during dataset initialization; in parallel, `yugabyte` (`2026.1.3.3-b3`) with `use_client_to_server_encryption=true` rejected HAProxy plaintext `option pgsql-check` (`FATAL 28000: no encryption`) and raw `check-ssl` (`UNEXPECTED_EOF_WHILE_READING`).
- **Root Cause Analysis**: CockroachDB's PostgreSQL wire parser does not accept PostgreSQL heap-freeze options on `COPY`, and HAProxy `pgsql-check` lacks YugabyteDB client TLS handshake support for probe connections.
- **Applied Change / Fix**: `env/multi-db-docker-env` (`v2.8.0`, `79489e9`) routed CockroachDB seeding in `init_ds` through batched SQL `generate_series` inserts + `ANALYZE` (`_sql_seed`) and switched `conf/haproxy/yugabyte.cfg` to HTTP health checks (`option httpchk`, `http-check connect port 9000`, `GET /api/v1/health-check`, `expect status 200`); updated Chapters `05`/`08`/`13` and Sheets `#5`/`#6`.
- **Result & Non-Regression Test**: Full `23`-topology `PG_SCALE=2` and `PG_SCALE=20` suites plus `extended_functional_matrix.csv` probes pass cleanly for both engines.

### RCA-037 - Missing README Website Links & Submodule `CHANGELOG/` Formatting (`#1061`)
- **Date / Action**: `2026-12-28` (`ACT-301` / `#1061`)
- **Symptom / Root Cause**: READMEs lacked top-level links to `postgresql-cluster.lightpath.fr` and `multi-db-docker-env.lightpath.fr`; submodule `mkdocs_hooks.py` injected raw `Changelog` lines without Markdown headings or escaping.
- **Fix / Result**: Merged `multi-db-docker-env` PR `#1240` (`776c7a3`), synced `env/multi-db-docker-env`, added badges/links across `README.md`, `README.fr.md`, and `stacks/README.md`, and added `test_readme_website_links` (`unittest` + strict MkDocs pass).

### RCA-038 - PG 17/18/19 Bidirectional Special-Object Probes (`#1063`-`#1101`)
- **Date / Action**: `2026-12-29` (`ACT-302` / `#1063`-`#1101`)
- **Observed Symptom**: Live `PASS=148 FAIL=0` runs (`pg-birep` 17.11, `pg18-birep` 18.6, `pg19-birep` 19.0) exposed: empty `search_path` and `session_replication_role = 'replica'` in apply-worker triggers; `pg_stat_subscription_stats` having `0` `confl_*` cols (PG 17) vs `7` (PG 18) vs `8` + `sync_seq_error_count` (PG 19); `publish_generated_columns = stored` raising `42601` (PG 17) vs `55000` (PG 18/19) on `GENERATED ALWAYS` targets; `22023` on matview `ADD TABLE`; `0A000` on FK `TRUNCATE`; and `42704` on missing roles/`gin_trgm_ops`.
- **Root Cause Analysis**: Apply workers isolate `search_path` and tag tuples with `pg_<suboid>`; `pgoutput` skips `pg_largeobject`, matviews, DDL, and global roles/extensions; PG 19 `REFRESH SEQUENCES` is snapshot-only.
- **Applied Change / Fix**: Bumped submodule to `4532db2` and published EN/FR Tutorial 03, How-To 03, Ref 01, and Ch. 16 (`#1064`-`#1101`).
- **Result & Non-Regression Test**: `PASS=148 FAIL=0` on all 3 stacks, STE/STF `0` errors, MkDocs `312` files, `46/46` tests OK.

### RCA-039 - Empty FR Portal `.md-sidebar--secondary` TOC Menu (`#1103`)
- **Date / Action**: `2026-12-30` (`ACT-303` / `#1103`)
- **Observed Symptom**: `/fr/index.html` rendered an empty `.md-sidebar--secondary` container with zero TOC links while `/` (EN) rendered 4+ right-hand TOC links.
- **Root Cause Analysis**: `scripts/mkdocs_hooks.py` (`on_files`) maps `docs/fr/index.md` to `/fr/index.html`; `docs/fr/index.md` contained only an H1 heading and a flat table with zero `##` section headings, so MkDocs emitted no secondary TOC items.
- **Applied Change / Fix**: Mirrored `docs/index.md` `## 1.`..`## 4.` section headings in `docs/fr/index.md` while preserving `docs/fr/` relative links, removed visible Diataxis branding on portals/READMEs, and added static + built FR secondary TOC assertions in `tests/test_mkdocs_publishing.py`.
- **Result & Non-Regression Test**: Full `unittest` suite and `build_mkdocs.py --strict --check` pass cleanly.

## 2. Technical Dead-Ends & Abandoned Leads (`IMP-XXX`)

### IMP-001 - Monolithic Bootstrap Pull Request Exceeding 15,000 Characters
- **Date / Action**: `2026-11-19` (`ACT-001`)
- **Rejected Approach**: Bundling governance rules, living registers, `Makefile`, GitHub CI, and Python test suites in a single PR (~27.5K diff chars).
- **Reason**: Exceeded the 15,000-character PR diff limit. Split cleanly into PR `#1` (governance + `.env.example` + registers) and PR `#2` (`Makefile` + CI + test suites).

### IMP-002 - Monolithic Benchmark JSON & Uncompacted 19 MB Retry Logs
- **Date / Action**: `2026-11-19` (`ACT-032` / `ACT-036`)
- **Rejected Approach**: Committing a single 28 KB `benchmark_summary.json` and raw `cockroach.log` (19 MB / 142,831 repeated `40001` retry lines).
- **Reason**: Violated the `< 15,000`-char PR diff cap and bloated repository history. Split JSON into `benchmark_summary_part1.json` + `benchmark_summary_part2.json` and summarized `cockroach.log` (`8,015` bytes) preserving exact metrics and representative retry lines.

### IMP-003 - Host-NAT Benchmark Execution & Uncapped Multi-Node Consensus Containers
- **Date / Action**: `2026-11-19` (`ACT-021`)
- **Rejected Approach**: Running `pgbench`/`sysbench` over WSL2/Windows localhost port-forwarding or running multiple multi-node clusters simultaneously without memory caps inside 16.4 GiB RAM.
- **Reason**: Host NAT skews RTT and concurrent clusters risk OOM kills. Replaced with sequential one-stack-at-a-time execution using `multi-db-pgbench-sysbench:latest` inside each stack's isolated Docker bridge network.

### IMP-004 - Duplicated Standalone `stacks/` Compose & Script Copies
- **Date / Action**: `2026-11-19` (`ACT-071`..`ACT-075`)
- **Rejected Approach**: Maintaining mirrored Docker Compose stacks and setup scripts inside `ClusterPostgreSQL-Series/stacks/<topology>/` alongside `jmrenouard/multi-db-docker-env`.
- **Reason**: Dual maintenance caused configuration drift and omitted newer V2 topologies (`pg-streaming`, `pg-logical`, `T11-T18`, `bench_pg_v2_runner.sh`). Replaced with a real Git submodule (`env/multi-db-docker-env` pinned to `v2.2.0` commit `84acc72`), delegated `Makefile` targets (`MDB_DIR`, `init-env`, `up/down/setup/test-%`, `bench-all`, 9-stack `lint`), and a single-source-of-truth `stacks/README.md`.

### IMP-005 - Using Corporate Supporter Logo in the Series Primary Hero Slot
- **Date / Action**: `2026-11-20` (`ACT-077`, Issue `#153`)
- **Rejected Approach**: Placing the LightPath corporate SVG logo alone in the top hero banner of `README.md`, `README.fr.md`, and the `.brand` slot of `dashboard/index.html`.
- **Reason**: Conflated project identity with corporate sponsorship. Generated dedicated `ClusterPostgreSQL-Series` project branding (`assets/clusterpostgresql-series-logo.png` and `assets/clusterpostgresql-series-icon.png`) for primary headers, and repositioned LightPath SVG logos explicitly as `"Supported by"` / `"Soutenu par"` support branding.

### IMP-006 - Monolithic Wave 3 Chart, Dashboard & Cross-Chapter PRs Exceeding `< 14 KB` / `< 15 KB` Caps
- **Date / Action**: `2026-11-20` (`ACT-138`..`ACT-141`)
- **Rejected Approach**: Appending Charts 08-10 into `scripts/generate_charts.py`, embedding Popularity UI into `dashboard/app.js`, or committing full `dashboard/index.html` (`21.6 KB` unified diff), `dashboard/app.js` (`17.6 KB` diff), EN+FR cross-chapters (`17.2 KB` diff), and both root READMEs (`17.7 KB` diff) in single PRs.
- **Reason**: Violated both the `< 14,000`-byte per-file test cap and the `< 15,000`-byte PR diff cap. Split into modular `scripts/generate_charts_v3.py`, `dashboard/popularity.js`, dedicated `< 13.5 KB` JS data bundles (`data_bench_pg18.js`, `data_matrix_pg18.js`, `data_popularity.js`), and 24 sequential atomic PRs all strictly `< 14,000` bytes.

### IMP-007 - Monolithic Wave 4 `generate_charts_v3.py` (`15.3 KB`) & Chapter 11 (`14.9 KB`) Diffs
- **Date / Action**: `2026-11-20` (`ACT-144`, `ACT-146`)
- **Rejected Approach**: Landing all Wave 4 `scripts/generate_charts_v3.py` edits (`15,328` B unified diff) or full Chapter 11 EN/FR rewrites (`14,746` B / `14,904` B) in single PRs, or staging new solution sheets without intermediate test synchronization.
- **Reason**: Exceeded or breached the strict `< 14,800`-byte PR diff cap and would break strict `len(SLUGS)` assertions mid-wave. Split `generate_charts_v3.py` into typography compaction (`7,301` B) + 19-repo Charts 08-09 (`8,909` B), split EN/FR Chapter 11 into matrix (`~9.9 KB`) + insights (`~5.2 KB`), and maintained `20/20` OK on every single Wave 4 PR.

### IMP-008 - Copying Partial Wave-4 Section 6 Layout or Uncompacted M1 Sheets Exceeding `14,000` B / `15,000`-Char Caps
- **Date / Action**: `2026-11-20` (`ACT-149`)
- **Rejected Approach**: Reusing the abbreviated 2-bullet Section 6 table from Wave 4 (`pg18_native_clustering.md`, `yt_cluster_lite.md` omitting `open_issues`/full `pushed_at` ISO) or appending full Section 6 onto `pg17_physical_streaming_patroni.md` (`12,955`/`13,205` B) and `pgedge_spock.md` (`12,973`/`13,158` B) without prose compaction.
- **Reason**: Omitting `open_issues`/`watchers`/`SPDX`/full `pushed_at` violates R1 verbatim telemetry coverage, and uncompacted sheets exceed the `14,000`-byte per-file test ceiling (`14.3-14.9` KB). Standardized on the full 8-column / 3-bullet Section 6 schema with surgical prose compaction preserving every CSV/probe number.

### IMP-009 - Combined `citus` + `cockroachdb` M2 PR 3 Exceeding `14,000` B / `15,000`-Char Caps
- **Date / Action**: `2026-11-20` (`ACT-155`)
- **Rejected Approach**: Appending Section 6 onto uncompacted `citus.md` (`12,848`/`12,859` B) and `fr/cockroachdb.md` (`12,684` B) or bundling all 4 `citus` + `cockroachdb` sheets in one PR (`~16.2K-18.0K` unified diff chars).
- **Reason**: Uncompacted `citus.md` approaches `14,000` B (`13,957` B FR) and the 4-sheet diff breaches the `< 15,000`-char cap. Split into PR 3a (`citus` EN+FR with 4-line non-numeric prose compaction) and PR 3b (`cockroachdb` EN+FR with 3-line FR compaction).

### IMP-010 - Combined 3-Slug M3 Batches Approaching the `15,000`-Char PR Diff Ceiling
- **Date / Action**: `2026-11-20` (`ACT-158`..`ACT-161`)
- **Rejected Approach**: Bundling all 6 sheets of M3 PR 5 (`bucardo`, `pglogical2`, `opentenbase_pgxl`) or M3 PR 6 (`symmetricds`, `pgpool_ii`, `edb_pgd`) plus governance register updates into single 3-slug PRs (`~13,952-15,100` unified diff chars).
- **Reason**: Exceeded the advisory `~13,500`-char split threshold and risked breaching the hard `< 15,000`-char PR diff cap (`AGENTS.md`). Split M3 into sequential 2+1 slug atomic PRs (PR 5a, PR 5b, PR 6a, PR 6b), keeping every PR diff well under `11,000` chars while preserving `en_shape == fr_shape`.

### IMP-011 - Bundling 4-Repo `legacy_triggers` and Both Wave-4 R1 Alignments in One M4 PR 8
- **Date / Action**: `2026-11-20` (`ACT-163`..`ACT-165`)
- **Rejected Approach**: Combining `legacy_triggers` (4-row Section 6 + `#16` scrub), `pg18_native_clustering`, and `yt_cluster_lite` EN/FR updates into a single PR 8 (`~22,000` unified diff chars) or a 2-PR split putting both Wave-4 alignments in one PR (`~13,800-14,200` chars).
- **Reason**: Breached the `< 15,000`-char PR diff cap (`AGENTS.md`) or exceeded the `~13,500`-char split threshold. Split M4 PR 8 into three sequential 1-slug atomic PRs (PR 8a, PR 8b, PR 8c), keeping each diff under `10,500` chars while preserving `en_shape == fr_shape`.

### IMP-012 - Inlining PACELC UI & Styles Inside `index.html` / `app.js`
- **Date / Action**: `2026-11-22` (`ACT-187`) | **Rejected**: Inlining PACELC controls/cards into `index.html`/`app.js` breached `< 14,000` B per-file cap; isolated into `pacelc_ui.js` and `pacelc.css`.

### IMP-013 - Bulk Reshuffling of All Audited Files, Legacy Removals & Test Suites in One PR
- **Date / Action**: `2026-11-22` (`ACT-192`..`ACT-194`) | **Rejected**: Landing the full Ponytail audit diff (`~85 KB` across 25 modified files, 14 deletions, charts, shards, and `~16.7 KB` `test_benchmark_artifacts.py` diff) in monolithic commits or overwriting `origin/main` PACELC/Pages features breached the `< 15,000`-char PR diff cap and would regress `#497`-`#508`. Split into sequential `< 14,800` B PRs (`#510`-`#562`) preserving Pages/PACELC.

### IMP-014 - Creating a Separate `dashboard/util.js` File Beyond `< 14 KB` `index.html` & Manifest Caps
- **Date / Action**: `2026-11-22` (`ACT-194`, PR `#550`) | **Rejected**: Adding a new standalone `dashboard/util.js` script tag instead of colocating `window.LPUtil` inside `dashboard/matrix.js` (`4,986` B) loaded ahead of `popularity.js`/`opt.js`/`app.js` risked pushing `dashboard/index.html` (`13,893` B) over `14,000` B and breaking offline manifest lists.

### IMP-015 - Bundling `README.md`, `README.fr.md` & `stacks/README.md` STE Refactors in One PR
- **Date / Action**: `2026-11-22` (`ACT-196`..`ACT-198`, PRs `#566`, `#568`, `#569`) | **Rejected**: Combining `README.md` (`14.4 KB` diff), `README.fr.md` (`14.3 KB` diff), and `stacks/README.md` (`3.2 KB` diff) exceeded the `< 15,000`-char PR diff limit due to `-U3` unified diff context on long catalog/synthesis lines. Split into three sequential atomic PRs.

### IMP-016 - Bundling Ch. 04/Ch. 07 TDE Edits or Both Root README Syncs in One PR (`> 14,800` B)
- **Date / Action**: `2026-11-23` (`ACT-261`..`ACT-269`, Issues `#695`..`#711`) | **Rejected**: Combining Ch. 04 Matrix F (`11.7 KB`) with Ch. 07 (`6.4 KB`) produced `16,963` B, and bundling `docs/index.md`, `mkdocs.yml`, `README.md`, `README.fr.md`, and `ACTION_LOGBOOK.md` produced `23,352` B (`15,251` B for `README*` + `ACTION_LOGBOOK.md`) due to `-U3` context around long single-line Markdown paragraphs (`IMP-015`). Split into atomic PRs (`<= 11.7 KB` each).

### IMP-017 - Bundling Bilingual PG 19 Chapter Refreshes, `00_*` + Diataxis Indexes, or All `benchmark_summary_part*.json` Shards (`> 15,000` B)
- **Date / Action**: `2026-12-25` (`#948`, `#949`) | **Rejected**: Updating EN+FR pairs of large chapters (`Ch. 09`, `Ch. 11`, `Ch. 12`, `Ch. 13`, `Ch. 15`, `Sheet #19`), bundling `docs/index.md` + Diataxis `01–04` + `00_*` (`~14.9 KB`), or updating all `dashboard/*.js` / JSON shards in a single PR exceeded `< 15,000` B. Split cleanly into 1–3 atomic, test-passing sub-PRs (`<= 13.7 KB` each) with temporary transition guards only where cross-file test assertions required lockstep rollout.

## 3. Current Approximations & Simplifying Assumptions (`APP-XXX`)

### APP-001 - Ephemeral Local Laboratory Credentials
- **Date / Action**: `2026-11-19` (`ACT-001`)
- **Assumption**: `.env.example` provides `PG_LAB_PASSWORD=pg_poc_ephemeral` for isolated local Docker Compose labs.
- **Impact & Removal Condition**: Strictly prohibited outside ephemeral containers; production deployments must inject externally managed credentials at runtime.

### APP-002 - Conditional Compose & Shell Linting Prior to PoC Modules
- **Date / Action**: `2026-11-19` (`ACT-002`)
- **Assumption**: `Makefile` `lint` and `.github/workflows/ci.yml` pass safely when zero `*.sh` or `docker-compose-*.yml` files exist during Phase 1 bootstrap.
- **Impact & Removal Condition**: Every future PoC PR adding `.sh` or `docker-compose-*.yml` files is automatically validated on addition.

### APP-003 - Single-Host WSL2 Docker & `tc netem 25ms` WAN Approximation
- **Date / Action**: `2026-11-19` (`ACT-021`)
- **Assumption**: All benchmarks share one 20-vCPU / 16.4 GiB NVMe WSL2 host (`Suite F` injects `25 ms` egress delay via `tc netem` on bridge containers).
- **Impact & Removal Condition**: Captures Raft/sync RTT amplification accurately in relative terms but omits independent physical AZ disk contention, NIC jitter, and cross-datacenter packet loss; removable via multi-host cloud VM benchmarks.

### APP-004 - Uniform `PG_SCALE = 2` Dataset With Surrogate History PK
- **Date / Action**: `2026-11-19` (`ACT-021`)
- **Assumption**: All 8 topologies run `PG_SCALE = 2` (`200,000` `pgbench_accounts` rows) with an added surrogate PK on `pgbench_history`.
- **Impact & Removal Condition**: Keeps dataset working set within container RAM limits for apples-to-apples comparisons; larger disk-bound I/O profiles require higher `PG_SCALE`.

### APP-005 - Commercial & Cloud-Managed Engines Assessed by Architecture Only
- **Date / Action**: `2026-11-19` (`ACT-006` / `ACT-007`)
- **Assumption**: EDB Postgres Distributed (PGD/BDR), AWS Aurora Limitless, and Google Cloud Spanner/AlloyDB are covered in theoretical/feature chapters without live Docker PoCs.
- **Impact & Removal Condition**: Reflects licensing and managed-cloud boundaries rather than omission; benchmark comparison tables explicitly mark non-tested commercial/cloud offerings.

### APP-006 - Single-Host V2 Concurrency (`c=1..32`) & Multi-Point `tc netem` (`10/25/50ms`) Sweeps
- **Date / Action**: `2026-11-19` (`ACT-051`..`ACT-052`)
- **Assumption**: V2 concurrency sweeps (`c=1, 4, 8, 16, 32`) and 3-point WAN sweeps (`10ms`, `25ms`, `50ms` egress `tc netem`) run sequentially on one Docker host (`20` vCPU / `16.4` GiB NVMe).
- **Impact & Removal Condition**: Accurately exposes relative scaling knees, Raft/sync RTT amplification, and async decoupling across 10 topologies, while remaining bounded by shared host I/O; removable via multi-region bare-metal/cloud clusters.

### APP-007 - Point-in-Time GitHub Popularity Snapshot & Shared-Host PG 18.6 AIO Benchmarks
- **Date / Action**: `2026-11-20` (`ACT-137`, `ACT-138`)
- **Assumption**: `results/project_popularity.csv` captures live GitHub REST/GraphQL telemetry at `2026-11-20T13:34:55Z` (mirror repos `postgres/postgres` and `pgpool/pgpool2` report trusted committer counts rather than total mailing-list authors), and PG 18.6 benchmarks (`results/benchmark_pg18.csv`) run sequentially on one local WSL2 Docker host under `io_method=worker`.
- **Impact & Removal Condition**: Enables reproducible apples-to-apples PG 18.6 vs PG 17.11 comparisons and transparent maintenance vitality tracking; refreshable anytime via `make popularity` and `make bench-pg18`.

### APP-008 - YT Cluster Licensing Split (MIT Leaf Core vs Closed `ytserv`) & Vendor Self-Run Jepsen Scope
- **Date / Action**: `2026-11-20` (`ACT-143`, `ACT-146`)
- **Assumption**: `results/project_popularity.csv` tracks the public MIT-licensed `DBinvent/yt-cluster-lite` Rust leaf repository (`15` stars, `21` commits, `2` contributors), while the benchmarked `ytserv` cluster server binary (`1.21.3`) is closed/dual-licensed; additionally, published Jepsen consistency claims come from DBinvent's own self-run test suite targeting `cursor-stability` rather than an independent third-party serializability audit.
- **Impact & Removal Condition**: Documented explicitly across `docs/{en,fr}/solutions/yt_cluster_lite.md` and Chapters `03a`/`04`/`07`/`11` so production evaluators distinguish MIT leaf telemetry from closed server licensing and verify isolation guarantees independently; removable if `ytserv` is open-sourced and independently Jepsen-audited.

### APP-009 - GitHub Mirror Issue/Tag Artifacts (`2026-11-20T17:26:02Z`) & `< 14 KB` Sheet Compaction Ceiling
- **Date / Action**: `2026-11-20` (`ACT-149`)
- **Assumption**: `results/project_popularity.csv` (`2026-11-20T17:26:02Z`, `22` rows) reports `open_issues=0`, `contributors=58` (trusted committers), and next-major tag `REL_19_0` on the `postgres/postgres` GitHub mirror (canonical issue tracking lives on `pgsql-bugs`), while `pgEdge/spock` reports `v6.0.0-beta.2` alongside stable `5.0.14` tested in the PoC; additionally, tight sheets (`pg17_physical_streaming_patroni`, `pgedge_spock`) near `13 KB` require prose compaction in Sections 1-5/Table D to fit Section 6 under the `14,000`-byte cap (`tests/test_solution_sheets.py:200`).
- **Impact & Removal Condition**: Preserves 100% verbatim CSV-to-Markdown telemetry parity and zero benchmark metric loss without loosening test density bounds; mirror caveats and `v5.0.14` PoC alignment are stated inline, and telemetry refreshes via `make popularity`.

### APP-010 - `PG_SCALE=20` Single-Host Container RAM Caps & Prepared/Warm-Up Protocol Shift
- **Date / Action**: `2026-11-21` (`ACT-184`)
- **Assumption**: V5 tuned runs (`results/benchmark_optimized.csv`, `318` rows) compare `PG_SCALE=20` + `sysbench 4x25k` + `-M prepared` + `5s` warm-up + HAProxy/RC against `PG_SCALE=2` + `4x10k` + simple protocol + `0s` warm-up baselines inside a single `15 GiB`-capped WSL2 Docker host (`2048m`/node Citus, `3072m`/node Yugabyte & CockroachDB `v25.4`), and capture `sysbench` Lua-ignored transient aborts in `retries_40001` while reporting `tx_failed=0`.
- **Impact & Removal Condition**: Ratios (`G_opt`, `R_p95`) measure combined architectural tuning + `10x`/`2.5x` dataset scaling rather than single-variable isolation, and `sysbench` retry churn remains visible via `retries_40001`; removable via multi-host NVMe/cloud runs (`IDEA-003`) at fixed scale.

### APP-011 - Compact PACELC Catalog & Live Empirical Cross-Join
- **Date / Action**: `2026-11-22` (`ACT-185`)
- **Assumption**: `dashboard/data_pacelc.js` stores compact `cols`/`rows`, `sheet_prefix` + `sheet_slug`, and bilingual caveat keys without duplicating raw `LP_BENCH_*` / `LP_MATRIX_*` data.
- **Impact & Removal Condition**: Keeps files `< 10 KB` and PR diffs `< 15 KB` while ensuring live CSV parity.

### APP-012 - Deterministic PACELC Heuristic Weights & Parent Metric Inheritance
- **Date / Action**: `2026-11-22` (`ACT-186`)
- **Assumption**: `dashboard/pacelc_engine.js` computes transparent additive scores (`0-100`) from live empirical `tps`, `balance_drift`, and `verified_sqlstates`; in `baseline` mode, `pgedge-delta-apply` uses its own `D_hot_conflict` `0` drift while inheriting `pgedge` `A`/`F_wan` throughput.
- **Impact & Removal Condition**: Every bonus/penalty is exposed verbatim in `reasons[]`; removable if standalone WAN runs are added for `pgedge-delta-apply` (already native in V5 `optimized` `pgedge`).

### APP-013 - Optional Node.js Execution Guard in `tests/test_pacelc_selector.py`
- **Date / Action**: `2026-11-22` (`ACT-188`) | **Approximation**: Python-level catalog/command/sheet parity tests always run; JS engine and UI runtime assertions run automatically when `node` is on `PATH` and cleanly `skipTest` on Python-only runners without Node.js.

### APP-014 - Static Root Redirect for GitHub Pages Bundle (`_site/index.html`)
- **Date / Action**: `2026-11-22` (`ACT-189`) | **Approximation**: `_site/index.html` uses zero-CDN HTML meta-refresh plus JS/anchor redirect to `dashboard/index.html` so `dashboard/` preserves `../assets/` relative paths identically across local `file://` opens and GitHub Pages hosting.

### APP-015 - Conditional Node.js Skip Guard in `test_dashboard_js_syntax_and_unit_behavior`
- **Date / Action**: `2026-11-22` (`ACT-194`, PR `#560`) | **Approximation**: `test_dashboard_js_syntax_and_unit_behavior` skips gracefully via `shutil.which("node")` only on Python-only runners lacking Node.js (`APP-013`), while active Windows (`v26`) and WSL (`v24`) developer/CI runtimes execute all `31/31` assertions non-skipped.

### APP-016 - Architecture-Only TDE & KMS Custody Evaluation (`Ch. 14` & Matrix F)
- **Date / Action**: `2026-11-23` (`ACT-259`..`ACT-267`, Issues `#691`..`#707`) | **Approximation**: TDE engine capabilities (`pg_tde` 2.1, `EPAS`/`PGE` `key_wrap_command`, DocDB, CockroachDB Pebble, and Cloud KMS/CMEK) are synthesized from upstream docs and source models alongside `APP-001` ephemeral lab stacks, without live `pgbench`/`sysbench` TDE-on-vs-off throughput/latency A/B runs or live `KMIP`/`OpenBao` hardware enclaves. Remove once dedicated encrypted-heap and WAL benchmark suites execute against `pg_tde` 2.1 with `KMIP`/`OpenBao`.

### APP-017 - MkDocs Cloudflare Beacon & Static Dashboard Exclusion (`#733`)
- **Date / Action**: `2026-12-21` (`ACT-280`) | **Approximation**: Cloudflare beacon (`758fa4af4a654a5cb95379c949f0d689`, `CF_BEACON_TOKEN` override) injects via `overrides/main.html` on EN/FR MkDocs pages; offline `dashboard/index.html` omits external scripts (`tests/test_benchmark_artifacts.py`).

### APP-018 - Submodule `43cf9d5` PG 19 & Upgraded Stacks Pending Live Benchmarks (`M6a`, Superseded by `APP-019`)
- **Date / Action**: `2026-12-25` (`ACT-281`, `#735`) | **Approximation**: `env/multi-db-docker-env` (`43cf9d5`) added `pg19-streaming`/`logical`/`birep` (`PG 19.0 GA`), `Spock 5.0.15`, `Citus 15.0.0-pg19`, `Bucardo` (`PG 18`), `Yugabyte 2026.1.3.3-b3`, `Cockroach v26.4.3`, and `YT 1.21.23`. Superseded once `v2.8.0` (`79489e9`) executed full benchmarks and `#775`/`#781`/`#782`/`#947`/`#948` refreshed all CSVs, charts, dashboard bundles, and bilingual docs (`APP-019`).

### APP-019 - Benchmark `v2.8.0` Empirical Refresh & Single-Host Scale Caveat (`M5`–`M9`)
- **Date / Action**: `2026-12-25` (`#775`–`#949`)
- **Assumption**: All empirical CSVs (`results/benchmark_*.csv`: `397` raw / `388` deduplicated baseline rows across `22` base topologies + `405` `PG_SCALE=20` tuned rows across `23` topologies = `802` raw rows; `31` functional limit rows across `5` limit CSVs; `22` popularity rows at `2026-12-24T19:44:06Z`; `14` Log10 PNG charts; `20` EN/FR architecture sheets) were measured sequentially on the single WSL2 Docker host under `env/multi-db-docker-env` `v2.8.0` (`79489e9`: `postgres:18` `18.6`, `postgres:19` `19.0`, `pgedge-postgres:19-spock5-minimal` `5.0.15`, `multi-db-bucardo-pg18` `5.6.0`, `citusdata/citus:15.0.0-pg19`, `yugabytedb/yugabyte:2026.1.3.3-b3`, `cockroachdb/cockroach:latest-v26.4` `v26.4.3`, `dbinvent/yt:1.21.23` `PG 18.7`, `patroni-rhel8-etcd`, `multi-db-pgpool` on `postgres:19`), with `APP-003`/`APP-010` single-host I/O and Docker seccomp `io_uring` (`EPERM`) bounds active.
- **Impact & Removal Condition**: Provides 100% consistent apples-to-apples comparisons across all 22/23 catalog topologies and 14 Log10 charts while bounding absolute throughput to one container host; removable via multi-host bare-metal/cloud benchmark execution (`IDEA-003`) and bare-metal `io_uring` runs (`IDEA-006`).

### APP-020 - Archived `v2.6.1` `benchmark-optimized.log` vs `v2.8.0` `logs_optimized/` Coverage & Sheet/Submodule Alignment (`#1045`)
- **Date / Action**: `2026-12-25` (`ACT-300`, `#1045`) | **Assumption**: `results/logs/benchmark-optimized.log` (lines `7+`) preserves the archived `v2.6.1` (`18`-topology, `318`-row) `PG_SCALE=20` stdout trace, whereas `v2.8.0` (`23` topologies, `405` rows) `PG_SCALE=20` runs live in `results/benchmark_optimized.csv` and `results/logs_optimized/{pg19-*,yt-cluster*}.log` (`results/logs/*.log` hold `PG_SCALE=2` baseline traces). Meanwhile `env/multi-db-docker-env` (`72c3d81`) updated `ACT-437`, `Changelog`, and YT `1.21.23` comments (`#1237`), and all upgraded EN/FR solution sheets, Ch. `06`/`08`/`13`, `README*`, `results/functional_limits_yt_cluster.csv` (`1.21.23`), and `dashboard/index.html` (`PG 17-19` subtitle) were synchronized.
- **Impact & Removal Condition**: Eliminates ambiguity between archived `v2.6.1` and live `v2.8.0` `PG_SCALE=20` stdout logs and aligns all sheets, chapters, `PGOPTIONS` notes, and dashboard assets with `72c3d81`; removable when unified per-topology `v2.8.0+` `logs_optimized/` archives cover all 23 tuned stacks.

### APP-021 - Ephemeral `DB_ROOT_PASSWORD` & Unidirectional `FOR ALL SEQUENCES` (`#1063`-`#1101`)
- **Date / Action**: `2026-12-29` (`ACT-302`) | **Assumption**: `docker-compose-pg*-birep.yml` defaults `POSTGRES_PASSWORD` to `${DB_ROOT_PASSWORD:-rootpass}` unless overridden from `${PG_LAB_PASSWORD:-pg_poc_ephemeral}`, and PG 19 `FOR ALL SEQUENCES` + `REFRESH SEQUENCES` applies strictly to unidirectional cutovers while active-active peers use stepped `INCREMENT BY 2` or `uuidv7()`.
- **Impact & Removal Condition**: Aligns `psql` commands with Compose defaults and avoids parity overwrite; removable if PostgreSQL adds continuous logical sequence streaming.

## 4. Unimplemented Ideas & Future Roadmap (`IDEA-XXX`)

### IDEA-001 - Automated Cross-Topology `pgbench` & `sysbench` Matrix
- **Date / Action**: `2026-11-19` (`ACT-001`)
- **Proposal**: Implemented via `scripts/bench_pg_multimaster.sh` and `make bench-all`; extend in future iterations with `PG_SCALE=50+` I/O-bound sweeps.

### IDEA-002 - GitHub Actions CI Workflow Enablement Pending `workflow` OAuth Scope
- **Date / Action**: `2026-11-19` (`ACT-003`, updated `ACT-272`)
- **Proposal**: Add `.github/workflows/ci.yml` / `docs-ci.yml` (Diataxis, STE/STF, Mermaid, and dual EN/FR MkDocs checks) and explicit `/fr/overview-fr/` live smoke check in `docs-publish.yml` once a maintainer `workflow`-scoped token is used (`RCA-003`); meanwhile `docs-publish.yml` runs `unittest` + `build_mkdocs.py --strict --check` and `.htaccess` redirects `/overview-fr/` to `/fr/overview-fr/`.

### IDEA-003 - Multi-Host Cloud Multi-Region Benchmark & PITR Soak Suite
- **Date / Action**: `2026-11-19` (`ACT-047`)
- **Proposal**: Re-run Suites A-F across 3 real cloud regions (`eu-west`, `us-east`, `ap-south`) alongside automated `pgBackRest` PITR and sustained failback soak tests to validate `APP-003` and `APP-004`.

### IDEA-004 - Retry-Aware Distributed SQL `sysbench` Driver & Delta-Apply Torture Suite
- **Date / Action**: `2026-11-19` (`ACT-047`)
- **Proposal**: Add an exponential-backoff `SQLSTATE 40001` retry wrapper for `sysbench` on CockroachDB/YugabyteDB and expand `spock.delta_apply` testing to multi-column composite counters.

### IDEA-005 - Automated GitHub Pages Publishing & PostgreSQL 18+ Native Sequence Sync Study
- **Date / Action**: `2026-11-19` (`ACT-076`), updated `2026-11-22` (`ACT-190`/`ACT-191`)
- **Proposal**: Static `_site/` Pages bundle builder/verifier (`make pages-build`, `make pages-check`, PR `#505`) and interactive PACELC Architecture Selector (`PR #497`, `#499`, `#501`, `#503`) are now merged on `main`. Enabling `.github/workflows/pages.yml` remains tracked in open Issue `#506` pending `gh auth refresh -s workflow` (`RCA-003`), alongside future PostgreSQL 19 native logical sequence synchronization benchmarks (`RCA-009`/`RCA-018`).

### IDEA-006 - PostgreSQL 19 Native Sequence Sync & Bare-Metal `io_uring` AIO Benchmark Follow-Up
- **Date / Action**: `2026-11-20` (`ACT-142`)
- **Proposal**: Re-evaluate `FOR ALL SEQUENCES` / `REFRESH SEQUENCES` (`RCA-018`) on PostgreSQL 19 once released and benchmark `io_method=io_uring` vs `worker` vs `sync` (`RCA-017`) on bare-metal Linux NVMe outside Docker's default seccomp sandbox.

### IDEA-007 - Independent Jepsen Fault-Injection & Multi-Region WAN Audit for YT Cluster 1.21+
- **Date / Action**: `2026-11-20` (`ACT-148`)
- **Proposal**: Run an independent multi-host Jepsen-style nemesis suite (network partitions, clock skew, asymmetric packet loss) against YT Cluster `1.21+` under `cc=half` and `cc=0` beyond vendor self-run `cursor-stability` tests (`APP-008`), and re-test `SAVEPOINT` (`RCA-022`) if supported in future releases.

### IDEA-008 - Automated `make popularity` Markdown Sync & Drift Guard Across All 38 Solution Sheets
- **Date / Action**: `2026-11-20` (`ACT-154`)
- **Proposal**: Add a deterministic `scripts/sync_popularity_sheets.py` helper (wired to `make popularity`) to refresh Section 6 telemetry rows across all 38 `docs/{en,fr}/solutions/*.md` sheets directly from `results/project_popularity.csv` whenever the live GitHub snapshot is regenerated.

### IDEA-009 - Empirical `pg_tde` 2.1 AIO vs Plaintext Heap/WAL Overhead Benchmark Suite
- **Date / Action**: `2026-11-23` (`ACT-267`)
- **Proposal**: Add a reproducible Docker and bare-metal benchmark suite comparing `PostgreSQL 18.6` `io_method=worker` plaintext against `pg_tde` 2.1 (`pg_tde.wal_encrypt = on`, AES-GCM/CBC) backed by containerized `KMIP` or `OpenBao` across Suites `A`, `E`, `H`, and `T11` to measure real CPU/latency overhead under `APP-016`.

### IDEA-010 - PostgreSQL 19 `pg_tde` Packaging & 40-Sheet Popularity Drift Automation
- **Date / Action**: `2026-12-25` (`#949`)
- **Proposal**: Re-test Percona `pg_tde` once PostgreSQL 19 packages stabilize (closing `#19 PG 19.0 Native` TDE parity in Matrix F and Ch. 14) and extend `IDEA-008` automation to refresh all 40 EN/FR solution sheets plus `dashboard/data_*.js` and `results/benchmark_summary_part*.json` deterministically whenever upstream telemetry or CSVs change.
