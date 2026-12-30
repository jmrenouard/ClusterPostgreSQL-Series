# 11 — Ecosystem Popularity, Git Presence & Engineering Vitality

**Series:** PostgreSQL Multi-Master & Active-Active Architectures  
**Author:** Jean-Marie Renouard (`jmrenouard`) — [LightPath](https://www.lightpath.fr)  
**License:** MIT License  
**Language:** [Version française](../fr/11_popularite_et_vitalite_ecosysteme.md)

---

## 1. Live Telemetry Methodology (`2026-12-24T19:44:06Z`)

Architecture choices fail when teams mistake legacy brand awareness or cumulative GitHub stars for active engineering cadence.
On **`2026-12-24T19:44:06Z`**, [`scripts/collect_popularity.py`](../../scripts/collect_popularity.py) queried live GitHub REST and GraphQL APIs across **22 catalog rows** (**19 public GitHub repos** plus **3 proprietary/managed engines**) into [`results/project_popularity.csv`](../../results/project_popularity.csv):

- **Exact Pagination (`total_commits`, `commits_12m`, `contributors`):** Calls `per_page=1` on each repo's `default_branch` (`since=2025-12-24T19:44:06Z` for 12m commits) and parses HTTP `Link: rel="last"` without cloning repositories.
- **True Watchers & Canonical Targets:** Uses `subscribers_count` (true watchers, avoiding `watchers_count` which duplicates stars), follows canonical redirects (`JumpMind/symmetric-ds` -> `jumpmindinc/symmetric-ds`), and queries `GoogleCloudPlatform/pgadapter` directly for the Spanner proxy.
- **Chronological Tags:** Reads `/releases/latest` with GraphQL `TAG_COMMIT_DATE DESC` fallback so tag-only repos (`postgres/postgres`, `pgEdge/spock`, `cockroachdb/cockroach`, `pgpool/pgpool2`) report current releases.

To contrast cumulative reach ($S$ stars) with active cadence ($C_{12\text{m}}$ commits in 12 months out of $C_{\text{total}}$), we track **12-Month Momentum ($M_{12\text{m}}$)**, **Velocity per Star ($R_{\text{vel/star}}$)**, and **Log-Decade Span ($D_{\text{decades}}$)**:

$$
M_{12\text{m}} = \frac{C_{12\text{m}}}{C_{\text{total}}} \times 100\%, \qquad R_{\text{vel/star}} = \frac{C_{12\text{m}}}{\max(S, 1)}, \qquad D_{\text{decades}} = \log_{10}\!\left(\frac{v_{\max}}{v_{\min}^{+}}\right)
$$

Live telemetry spans **three orders of magnitude**.
Stars run from `15` (`DBinvent/yt-cluster-lite`) to `32,747` (`cockroachdb/cockroach`, $2{,}183\times$, $D = 3.34$).
Total Commits run from `60` to `119,001` ($1{,}983\times$, $D = 3.30$).
Positive 12m Commits span `8` to `6,437` ($805\times$, $D = 2.91$), and Contributors span `2` to `1,243` ($622\times$, $D = 2.79$).
Per [Chapter 09](09_benchmarks_methodology_and_charts.md), `log10` axes are mandatory.

---

## 2. Complete Ecosystem Telemetry Matrix (`22` Rows)

| Solution (`#`) | Git Present (`Yes/No`) | Git Account (`Org/User`, Repos) | Repository | Stars / Forks | Commits (`Tot`/`12m`) | Contrib | Lang / SPDX | Tag (`Push`) |
| :--- | :--- | :--- | :--- | :---: | :---: | :---: | :--- | :--- |
| **PostgreSQL Core (`#1/#15–#17/#19`)** | Yes (Mirror*) | `postgres` (Org, 6) | `postgres/postgres` | 23,329 / 6,121 | 66,389 / **3,442** | 58* | C / NOASSERTION | `REL_19_0` (2026-12-24) |
| **Patroni HA (`#15b`)** | Yes | `patroni` (Org, 2) | `patroni/patroni` | 8,910 / 1,063 | 2,751 / 173 | 250 | Py / MIT | `v5.0.0` (2026-12-24) |
| **pgEdge Spock (`#2`)** | Yes | `pgEdge` (Org, 52) | `pgEdge/spock` | 777 / 62 | 1,722 / **699** | 32 | C / NOASSERTION | `v5.0.15` (2026-12-24) |
| **pgEdge Snowflake (`#2b`)** | Yes | `pgEdge` (Org, 52) | `pgEdge/snowflake` | 102 / 14 | 239 / 45 | 20 | PLpgSQL / PG | `v2.6.1` (2026-12-24) |
| **pgEdge LOLOR (`#2c`)** | Yes | `pgEdge` (Org, 52) | `pgEdge/lolor` | 52 / 8 | 202 / 115 | 16 | C / PG | `v2.0.0-rc.2` (2026-12-24) |
| **pglogical 2 (`#3`)** | Yes | `2ndQuadrant` (Org, 46) | `2ndQuadrant/pglogical` | 1,244 / 182 | 876 / **15** | 52 | C / NOASSERTION | `REL2_4_8` (2026-07-28) |
| **YugabyteDB (`#5`)** | Yes | `yugabyte` (Org, 317) | `yugabyte/yugabyte-db` | 10,709 / 1,426 | 42,939 / **6,191** | **1,243** | C / NOASSERTION | `v2026.1.3.3` (2026-12-24) |
| **CockroachDB (`#6`)** | Yes | `cockroachdb` (Org, 229) | `cockroachdb/cockroach` | **32,747** / 4,204 | **119,001** / **6,437** | 1,124 | Go / NOASSERTION | `v25.4.24` (2026-12-17) |
| **Citus (`#7`)** | Yes | `citusdata` (Org, 67) | `citusdata/citus` | 12,900 / 816 | 7,418 / 217 | 154 | C / AGPL-3.0 | `v15.0.0` (2026-12-23) |
| **OpenTenBase (`#8`)** | Yes | `OpenTenBase` (Org, 14) | `OpenTenBase/OpenTenBase` | 1,304 / 749 | 817 / **14** | 64 | C / NOASSERTION | `v5.0` (2026-11-09) |
| **Bucardo 5 (`#9`)** | Yes | `bucardo` (Org, 15) | `bucardo/bucardo` | 807 / 110 | 2,535 / **0** | 30 | Perl / NOASSERTION | `5.6.0` (2025-05-31) |
| **SymmetricDS (`#10`)** | Yes | `jumpmindinc` (Org, 8) | `jumpmindinc/symmetric-ds` | 882 / 241 | 14,957 / **441** | 97 | Java / N/A | `3.18.5` (2026-12-24) |
| **PgPool-II (`#11`)** | Yes (Mirror*) | `pgpool` (Org, 8) | `pgpool/pgpool2` | 449 / 104 | 4,653 / 146 | 35* | C / NOASSERTION | `V4_8_0` (2026-12-22) |
| **Slony-I (`#14a`)** | Yes | `ssinger` (User, 36) | `ssinger/slony1-engine` | 42 / 19 | 2,569 / **0** | 23 | C / NOASSERTION | `REL_2_2_11` (2024-03-11) |
| **PGQ Queue (`#14b`)** | Yes | `pgq` (Org, 13) | `pgq/pgq` | 426 / 24 | 93 / 12 | 7 | PLpgSQL / ISC | `v3.5.3` (2026-12-14) |
| **Londiste (`#14c`)** | Yes | `pgq` (Org, 13) | `pgq/londiste` | 26 / 8 | 195 / 8 | 5 | Py / ISC | `v3.12` (2026-07-22) |
| **RubyRep (`#14d`)** | Yes | `rubyrep` (User, 2) | `rubyrep/rubyrep` | 179 / 74 | 556 / **0** | **2** | Ruby / MIT | `v2.0.0` (2023-07-10) |
| **Spanner PGAdapter (`#13a`)** | Partial (Proxy) | `GoogleCloudPlatform` (Org, 1,562) | `GoogleCloudPlatform/pgadapter` | 95 / 37 | 4,179 / **1,036** | 22 | Java / Apache-2.0 | `v0.57.3` (2026-12-24) |
| **YT Cluster Lite (MIT Core) (`#18`)** | Yes (MIT Core, `ytserv` dual-lic.) | `DBinvent` (Org, 10) | `DBinvent/yt-cluster-lite` | 15 / 0 | 60 / **60** | **2** | Shell / MIT | `v1.21.17` (2026-12-24) |
| **EDB PGD / BDR (`#4`)** | No (Proprietary) | N/A (Proprietary) | N/A | N/A | N/A | N/A | N/A / Proprietary | N/A |
| **AWS Aurora Limitless (`#12`)** | No (Managed Cloud) | N/A (Proprietary) | N/A | N/A | N/A | N/A | N/A / Proprietary | N/A |
| **GCP Spanner & AlloyDB (`#13`)** | Partial (Proxy only) | N/A (Engine closed) | N/A | N/A | N/A | N/A | N/A / Proprietary | N/A |

**PostgreSQL 18.6 & 19.0 Core Vitality (`#17`, `#19`):** [PostgreSQL 18.6](solutions/pg18_native_clustering.md) ([Ch. 12](12_postgresql_18_clustering_and_benchmarks.md)) and [PostgreSQL 19.0](solutions/pg19_native_clustering.md) ([Ch. 15](15_postgresql_19_clustering_and_benchmarks.md)) inherit the `postgres/postgres` Tier **S** vitality profile directly: **`66,389`** total commits, **`3,442`** commits/12m, **`23,329`** stars, **`6,121`** forks, `postgres` `Organization` (`6` public repos), official mirror of `git.postgresql.org`.

*\*Notes: `postgres/postgres` (58) and `pgpool/pgpool2` (35) are official read-only mirrors of `git.postgresql.org`.
Contributor counts reflect trusted committers pushing mailing-list patches, not total authors.
`NOASSERTION` marks custom or dual licenses (PostgreSQL License on Core/Spock/pglogical, BSL/CSL on CockroachDB, Apache-2.0 + Polyform on YugabyteDB, BSD-like on PgPool/Bucardo/Slony).
`cockroachdb` tags `v25.4.24` (LTS backport) beside `v26.4.3`.
`pgEdge/spock` runs `v5.0.15` across PG 17–19.*

---

## 3. Logarithmic Charts & Interactive Explorer

Filter all 22 entries (19 public GitHub repos + 3 closed), toggle `log10` vs. linear axes, and cross-reference ecosystem vitality with empirical TPS/latency in the offline [**Interactive Benchmark Explorer (`dashboard/index.html`)**](../../dashboard/index.html).

### Chart 08 — Community Reach: Stars & Forks (`log10`)
![Log10 Stars and Forks Across PostgreSQL Solutions](../../assets/charts/chart_08_popularity_stars_forks_log.png)
*Contrasts cumulative reach (`15` to `32,747` stars, `0` to `6,121` forks) across 19 GitHub repos beside proprietary/managed engines.*

### Chart 09 — Engineering Vitality: Commits, 12m Velocity & Contributors (`log10`)
![Log10 Total Commits, 12m Velocity and Contributors](../../assets/charts/chart_09_popularity_commits_activity_log.png)
*Reveals the split between star inertia and active code investment: `pgEdge/spock` (`699`/12m) and `pgadapter` (`1,036`/12m) leap past dormant legacy tools.*

---

## 4. Popularity vs. Engineering Vitality: Five Structural Findings

```mermaid
flowchart LR
    M["Live GitHub Telemetry (19 Repos + 3 Closed)"] --> Q1["Hyper-Velocity Engines<br/>Cockroach 6,437/yr | Yugabyte 6,191/yr | PG Core 3,442/yr"]
    M --> Q2["High-Momentum Specialists<br/>PGAdapter 1,036/yr | pgEdge Suite 859/yr | SymmetricDS 441/yr"]
    M --> Q3["Mature Steady Infra<br/>Citus 217/yr | Patroni 173/yr | PgPool-II 146/yr"]
    M --> Q4["Maintenance / Star Inertia<br/>pglogical 15/yr | OpenTenBase 14/yr | PGQ+Londiste 20/yr"]
    M --> Q5["Dormant / EOL & Closed<br/>Bucardo/Slony/RubyRep 0/yr | EDB PGD / Aurora / Spanner"]
```

1. **GitHub Mirror Distortion (`postgres/postgres`, `pgpool/pgpool2`):** `postgres/postgres` shows `0` GitHub issues and only `58` GitHub contributors, which falsely implies a tiny team if read literally.
  Both `postgres/postgres` (`66,389` commits, `3,442`/12m, `6,121` forks, `REL_19_0`) and `pgpool/pgpool2` (`4,653` commits, `146`/12m, `V4_8_0`) are **official mirrors of `git.postgresql.org`** fed by mailing lists and Commitfest.
2. **Hyperscale Consensus vs. License Risk (`CockroachDB`, `YugabyteDB`):** `cockroachdb/cockroach` leads stars (`32,747`), total commits (`119,001`), and 12m velocity (`6,437` = `17.6`/day), while `yugabyte/yugabyte-db` leads contributors (`1,243`), org breadth (`317` repos), and momentum ($M_{12\text{m}} = 14.4\%$, `6,191`/12m).
  Both carry `7,697-10,476` open issues and non-standard licenses (`NOASSERTION`) requiring legal audit.
3. **The Star-Inertia Trap (`pgEdge/spock` vs. `pglogical` & `Bucardo`):** `2ndQuadrant/pglogical` (`1,244` stars) and `bucardo/bucardo` (`807` stars) outrank `pgEdge/spock` (`777` stars).
  Yet **`pgEdge/spock` shipped `699` commits/12m** ($M_{12\text{m}} = 40.6\%$, $R_{\text{vel/star}} = 0.90$).
  That velocity runs **`46.6x` faster than `pglogical`** (`15`/12m, `191` issues), while `bucardo` posted **`0` commits** since `2025-05-31`.
  With `snowflake` (`45`/12m) and `lolor` (`115`/12m, $M_{12\text{m}} = 56.9\%$), pgEdge totals **`859` commits/12m**.
4. **Mature Stability vs. Silent Workhorses (`Patroni`, `Citus`, `SymmetricDS`, `PGAdapter`):** `patroni/patroni` (`8,910` stars, `250` contributors, `2` repos, `MIT`) proves mature HA needs only `173` focused commits/12m (`v5.0.0`).
  `citusdata/citus` (`12,900` stars, `AGPL-3.0`) sustains PG 17–19 cadence (`217`/12m, `v15.0.0`).
  `jumpmindinc/symmetric-ds` (`882` stars, `14,957` commits, `441`/12m) runs quietly at industrial scale, while `GoogleCloudPlatform/pgadapter` logs **`1,036` commits/12m** on `95` stars ($R_{\text{vel/star}} = 10.91$) to maintain wire compatibility for a proprietary engine.
5. **High-Fork Stagnation & Personal-Account EOL (`OpenTenBase`, `PGQ`, `Slony-I`, `RubyRep`):** `OpenTenBase` shows a `0.57` fork-to-star ratio (`749/1,304`) yet only `14` `master` commits/12m (`428` issues).
  `pgq`/`londiste` stay on minimal life-support (`12`/`8`/12m, `5-7` contributors), while `ssinger/slony1-engine` (`User`, `0`/12m) and `rubyrep/rubyrep` (`User`, `2` contributors, `0`/12m) are strictly EOL.

---

## 5. Bus-Factor & Production Sustainability Tiers

| Tier | Projects (`#`) | 12m Velocity | Bus Factor & Governance | Production Verdict |
| :---: | :--- | :---: | :--- | :--- |
| **S — Core** | `PostgreSQL Core` (`#1/#15–#17/#19`), `Patroni` (`#15b`) | 173-3,442 | Multi-vendor community (PostgreSQL / MIT licenses) | **Lowest risk.** Default for 80%+ of OLTP clusters. |
| **A — Active OSS** | `CockroachDB` (`#6`), `YugabyteDB` (`#5`), `Citus` (`#7`), `pgEdge` (`#2`) | 217-6,437 | Funded teams (32-1,243 contribs), watch BSL/AGPL | **Production-viable.** Audit license and WAN limits. |
| **B — Niche** | `SymmetricDS` (`#10`), `PgPool-II` (`#11`) | 146-441 | Dedicated maintainers (35-97 contribs) | **Targeted use.** Heterogeneous sync (`#10`) or pooling (`#11`). |
| **C — Fragile / Young** | `pglogical 2` (`#3`), `OpenTenBase` (`#8`), `PGQ`/`Londiste` (`#14b/c`), `YT Cluster Lite` (`#18`) | 8-60 | Small core (2-64 contribs), `#18` bus-factor `1` + closed `ytserv` | **Avoid greenfield core.** Migrate legacy, track `#18` maturity. |
| **D — EOL** | `Bucardo 5` (`#9`), `Slony-I` (`#14a`), `RubyRep` (`#14d`) | **0** | Zero 12m commits, `User` repos (`#14a/d`), bus factor 1-2 | **Do not deploy.** Decommission legacy estates. |
| **Closed / Cloud** | `EDB PGD` (`#4`), `Aurora Limitless` (`#12`), `Spanner`/`AlloyDB` (`#13`) | Opaque (1,036 proxy) | Zero engine Git telemetry, commercial SLA & lock-in | **Contract audit.** Assess exit cost, `PGAdapter`, TCO. |

**YT Cluster Lite (`#18`) Vitality Nuance:** [YT Cluster Lite](solutions/yt_cluster_lite.md) (`DBinvent/yt-cluster-lite`, `15` stars, `0` forks, `60` total/`60` 12m commits, `v1.21.17`) is a 41-day-old MIT shell wrapper repo (`2026-11-13` to `2026-12-24`).
It has `2` contributors (`1` human + `dependabot`, **bus factor = 1**), and its full `ytserv` coordinator stays closed under PolyForm Noncommercial/Commercial licensing.

---

**Navigation:** [Index](../../README.md) · [Ch. 10 — Streaming vs Logical vs Multi-Master](10_streaming_vs_logical_vs_multimaster.md) · [Ch. 12 - PG 18.6 Benchmarks](12_postgresql_18_clustering_and_benchmarks.md) · [Ch. 15 - PG 19.0 Benchmarks](15_postgresql_19_clustering_and_benchmarks.md) · [Version française](../fr/11_popularite_et_vitalite_ecosysteme.md)
