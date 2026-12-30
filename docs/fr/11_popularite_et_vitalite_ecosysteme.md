# 11 — Popularité, Présence Git et Vitalité de l'Écosystème

**Série :** Architectures PostgreSQL Multi-Maîtres & Active-Active  
**Auteur :** Jean-Marie Renouard (`jmrenouard`) — [LightPath](https://www.lightpath.fr)  
**Licence :** MIT License  
**Langue :** [English version](../en/11_ecosystem_popularity_and_vitality.md)

---

## 1. Protocole de télémétrie GitHub (`2026-12-24T19:44:06Z`)

De nombreux choix d'architecture échouent en confondant notoriété passée ou étoiles GitHub cumulées avec la cadence réelle d'ingénierie.
Le **`2026-12-24T19:44:06Z`**, [`scripts/collect_popularity.py`](../../scripts/collect_popularity.py) a interrogé les API REST et GraphQL GitHub sur **22 entrées du catalogue** (**19 dépôts publics** et **3 moteurs propriétaires/managés**) dans [`results/project_popularity.csv`](../../results/project_popularity.csv) :

- **Pagination exacte (`total_commits`, `commits_12m`, `contributors`) :** Interroge `per_page=1` sur la `default_branch` (`since=2025-12-24T19:44:06Z` sur 12 mois) et lit `Link: rel="last"` sans cloner les dépôts.
- **Vrais watchers et redirections :** Collecte `subscribers_count` (vrais observateurs, pas `watchers_count` qui duplique les étoiles), résout `JumpMind/symmetric-ds` -> `jumpmindinc/symmetric-ds` et cible `GoogleCloudPlatform/pgadapter`.
- **Tags chronologiques :** Lit `/releases/latest` avec repli GraphQL `TAG_COMMIT_DATE DESC` pour les dépôts à tags (`postgres/postgres`, `pgEdge/spock`, `cockroachdb/cockroach`, `pgpool/pgpool2`).

Pour opposer portée cumulée ($S$ étoiles) et élan actif ($C_{12\text{m}}$ commits sur 12 mois parmi $C_{\text{total}}$), nous suivons le **Momentum 12 mois ($M_{12\text{m}}$)**, la **Vélocité par étoile ($R_{\text{vel/star}}$)** et l'**Amplitude ($D_{\text{décades}}$)** :

$$
M_{12\text{m}} = \frac{C_{12\text{m}}}{C_{\text{total}}} \times 100\%, \qquad R_{\text{vel/star}} = \frac{C_{12\text{m}}}{\max(S, 1)}, \qquad D_{\text{décades}} = \log_{10}\!\left(\frac{v_{\max}}{v_{\min}^{+}}\right)
$$

Les 19 dépôts couvrent **trois ordres de grandeur** : étoiles de `15` (`DBinvent/yt-cluster-lite`) à `32 747` (`cockroachdb/cockroach`, $2\,183\times$, $D = 3,34$).
Les commits totaux vont de `60` à `119 001` ($1\,983\times$, $D = 3,30$), et les commits 12m positifs de `8` à `6 437` ($805\times$, $D = 2,91$).
Les contributeurs s'étendent de `2` à `1 243` ($622\times$, $D = 2,79$).
Comme au [Chapitre 09](09_methodologie_benchmarks_et_graphiques.md), l'échelle `log10` est indispensable.

---

## 2. Matrice complète de télémétrie (`22` lignes)

| Solution (`#`) | Présence Git (`Oui/Non`) | Compte Git (`Org/User`, Dépôts) | Dépôt | Étoiles / Forks | Commits (`Tot`/`12m`) | Contrib | Lang / SPDX | Tag (`Push`) |
| :--- | :--- | :--- | :--- | :---: | :---: | :---: | :--- | :--- |
| **PostgreSQL Core (`#1/#15–#17/#19`)** | Oui (Miroir*) | `postgres` (Org, 6) | `postgres/postgres` | 23 329 / 6 121 | 66 389 / **3 442** | 58* | C / NOASSERTION | `REL_19_0` (2026-12-24) |
| **Patroni HA (`#15b`)** | Oui | `patroni` (Org, 2) | `patroni/patroni` | 8 910 / 1 063 | 2 751 / 173 | 250 | Py / MIT | `v5.0.0` (2026-12-24) |
| **pgEdge Spock (`#2`)** | Oui | `pgEdge` (Org, 52) | `pgEdge/spock` | 777 / 62 | 1 722 / **699** | 32 | C / NOASSERTION | `v5.0.15` (2026-12-24) |
| **pgEdge Snowflake (`#2b`)** | Oui | `pgEdge` (Org, 52) | `pgEdge/snowflake` | 102 / 14 | 239 / 45 | 20 | PLpgSQL / PG | `v2.6.1` (2026-12-24) |
| **pgEdge LOLOR (`#2c`)** | Oui | `pgEdge` (Org, 52) | `pgEdge/lolor` | 52 / 8 | 202 / 115 | 16 | C / PG | `v2.0.0-rc.2` (2026-12-24) |
| **pglogical 2 (`#3`)** | Oui | `2ndQuadrant` (Org, 46) | `2ndQuadrant/pglogical` | 1 244 / 182 | 876 / **15** | 52 | C / NOASSERTION | `REL2_4_8` (2026-07-28) |
| **YugabyteDB (`#5`)** | Oui | `yugabyte` (Org, 317) | `yugabyte/yugabyte-db` | 10 709 / 1 426 | 42 939 / **6 191** | **1 243** | C / NOASSERTION | `v2026.1.3.3` (2026-12-24) |
| **CockroachDB (`#6`)** | Oui | `cockroachdb` (Org, 229) | `cockroachdb/cockroach` | **32 747** / 4 204 | **119 001** / **6 437** | 1 124 | Go / NOASSERTION | `v25.4.24` (2026-12-17) |
| **Citus (`#7`)** | Oui | `citusdata` (Org, 67) | `citusdata/citus` | 12 900 / 816 | 7 418 / 217 | 154 | C / AGPL-3.0 | `v15.0.0` (2026-12-23) |
| **OpenTenBase (`#8`)** | Oui | `OpenTenBase` (Org, 14) | `OpenTenBase/OpenTenBase` | 1 304 / 749 | 817 / **14** | 64 | C / NOASSERTION | `v5.0` (2026-11-09) |
| **Bucardo 5 (`#9`)** | Oui | `bucardo` (Org, 15) | `bucardo/bucardo` | 807 / 110 | 2 535 / **0** | 30 | Perl / NOASSERTION | `5.6.0` (2025-05-31) |
| **SymmetricDS (`#10`)** | Oui | `jumpmindinc` (Org, 8) | `jumpmindinc/symmetric-ds` | 882 / 241 | 14 957 / **441** | 97 | Java / N/A | `3.18.5` (2026-12-24) |
| **PgPool-II (`#11`)** | Oui (Miroir*) | `pgpool` (Org, 8) | `pgpool/pgpool2` | 449 / 104 | 4 653 / 146 | 35* | C / NOASSERTION | `V4_8_0` (2026-12-22) |
| **Slony-I (`#14a`)** | Oui | `ssinger` (User, 36) | `ssinger/slony1-engine` | 42 / 19 | 2 569 / **0** | 23 | C / NOASSERTION | `REL_2_2_11` (2024-03-11) |
| **PGQ Queue (`#14b`)** | Oui | `pgq` (Org, 13) | `pgq/pgq` | 426 / 24 | 93 / 12 | 7 | PLpgSQL / ISC | `v3.5.3` (2026-12-14) |
| **Londiste (`#14c`)** | Oui | `pgq` (Org, 13) | `pgq/londiste` | 26 / 8 | 195 / 8 | 5 | Py / ISC | `v3.12` (2026-07-22) |
| **RubyRep (`#14d`)** | Oui | `rubyrep` (User, 2) | `rubyrep/rubyrep` | 179 / 74 | 556 / **0** | **2** | Ruby / MIT | `v2.0.0` (2023-07-10) |
| **Spanner PGAdapter (`#13a`)** | Partiel (Proxy) | `GoogleCloudPlatform` (Org, 1 562) | `GoogleCloudPlatform/pgadapter` | 95 / 37 | 4 179 / **1 036** | 22 | Java / Apache-2.0 | `v0.57.3` (2026-12-24) |
| **YT Cluster Lite (Cœur MIT) (`#18`)** | Oui (Cœur MIT, `ytserv` double lic.) | `DBinvent` (Org, 10) | `DBinvent/yt-cluster-lite` | 15 / 0 | 60 / **60** | **2** | Shell / MIT | `v1.21.17` (2026-12-24) |
| **EDB PGD / BDR (`#4`)** | Non (Propriétaire) | N/A (Propriétaire) | N/A | N/A | N/A | N/A | N/A / Proprietary | N/A |
| **AWS Aurora Limitless (`#12`)** | Non (Cloud managé) | N/A (Propriétaire) | N/A | N/A | N/A | N/A | N/A / Proprietary | N/A |
| **GCP Spanner & AlloyDB (`#13`)** | Partiel (Proxy seul) | N/A (Moteur fermé) | N/A | N/A | N/A | N/A | N/A / Proprietary | N/A |

**Vitalité du cœur PostgreSQL 18.6 et 19.0 (`#17`, `#19`) :** Les solutions [PostgreSQL 18.6](solutions/pg18_native_clustering.md) ([Ch. 12](12_clustering_postgresql_18_et_benchmarks.md)) et [PostgreSQL 19.0](solutions/pg19_native_clustering.md) ([Ch. 15](15_clustering_postgresql_19_et_benchmarks.md)) héritent directement du niveau **S** de `postgres/postgres` : **`66 389`** commits totaux, **`3 442`** commits/12m, **`23 329`** étoiles, **`6 121`** forks, `Organization` `postgres` (`6` dépôts publics), miroir officiel de `git.postgresql.org`.

*\*Notes : `postgres/postgres` (58) et `pgpool/pgpool2` (35) sont des miroirs officiels en lecture seule de `git.postgresql.org`.
Les contributeurs reflètent les committeurs, non tous les auteurs.
`NOASSERTION` signale des licences doubles ou personnalisées (PostgreSQL sur Core/Spock/pglogical, BSL/CSL CockroachDB, Apache-2.0 + Polyform YugabyteDB, BSD PgPool/Bucardo/Slony).
`cockroachdb` porte `v25.4.24` (LTS) près de `v26.4.3`.
`pgEdge/spock` maintient `v5.0.15` sur PG 17–19.*

---

## 3. Graphiques logarithmiques et Explorateur interactif

Filtrez les 22 entrées (19 dépôts publics + 3 fermés), basculez `log10` / linéaire et croisez vitalité Git et débits empiriques dans l'[**Explorateur interactif hors-ligne (`dashboard/index.html`)**](../../dashboard/index.html).

### Graphique 08 — Portée communautaire : Étoiles et Forks (`log10`)
![Étoiles et Forks Log10 sur l'écosystème PostgreSQL](../../assets/charts/chart_08_popularity_stars_forks_log.png)
*Compare la notoriété cumulée (`15` à `32 747` étoiles et `0` à `6 121` forks) sur 19 dépôts face aux moteurs fermés/managés.*

### Graphique 09 — Vitalité d'ingénierie : Commits, Vélocité 12m et Contributeurs (`log10`)
![Commits totaux, vélocité 12 mois et contributeurs Log10](../../assets/charts/chart_09_popularity_commits_activity_log.png)
*Expose l'écart entre étoiles héritées et activité réelle : `pgEdge/spock` (`699`/12m) et `pgadapter` (`1 036`/12m) dépassent les outils anciens figés.*

---

## 4. Popularité vs Vitalité d'ingénierie : cinq constats clés

```mermaid
flowchart LR
    M["Télémétrie GitHub (19 Dépôts + 3 Fermés)"] --> Q1["Moteurs Hyper-Véloces<br/>Cockroach 6 437/an | Yugabyte 6 191/an | PG Core 3 442/an"]
    M --> Q2["Spécialistes Dynamiques<br/>PGAdapter 1 036/an | Suite pgEdge 859/an | SymmetricDS 441/an"]
    M --> Q3["Infra Mature et Stable<br/>Citus 217/an | Patroni 173/an | PgPool-II 146/an"]
    M --> Q4["Maintenance / Inertie<br/>pglogical 15/an | OpenTenBase 14/an | PGQ+Londiste 20/an"]
    M --> Q5["Inactifs / EOL et Fermés<br/>Bucardo/Slony/RubyRep 0/an | EDB PGD / Aurora / Spanner"]
```

1. **Biais des miroirs GitHub (`postgres/postgres`, `pgpool/pgpool2`) :** `postgres/postgres` affiche `0` issue GitHub et `58` contributeurs — un artefact trompeur.
  Comme `pgpool/pgpool2` (`4 653` commits, `146`/12m, `V4_8_0`), `postgres/postgres` (`66 389` commits, `3 442`/12m, `6 121` forks, `REL_19_0`) est un **miroir officiel de `git.postgresql.org`** alimenté par listes de diffusion et Commitfest.
2. **Ingénierie Raft vs licences (`CockroachDB`, `YugabyteDB`) :** `cockroachdb/cockroach` mène en étoiles (`32 747`), commits (`119 001`) et cadence 12m (`6 437` = `17,6`/j).
  `yugabyte/yugabyte-db` domine en contributeurs (`1 243`), dépôts org (`317`) et momentum ($M_{12\text{m}} = 14,4\%$, `6 191`/12m).
  Tous deux portent `7 697-10 476` issues et des licences `NOASSERTION` à auditer.
3. **Piège de l'inertie des étoiles (`pgEdge/spock` vs `pglogical` et `Bucardo`) :** `2ndQuadrant/pglogical` (`1 244` étoiles) et `bucardo/bucardo` (`807` étoiles) devancent `pgEdge/spock` (`777` étoiles).
  Pourtant, **`pgEdge/spock` a livré `699` commits/12m** ($M_{12\text{m}} = 40,6\%$, $R_{\text{vel/star}} = 0,90$).
  Il devance `pglogical` de **`46,6x`** (`15`/12m, `191` issues), tandis que `bucardo` affiche **`0` commit** depuis le `2025-05-31`.
  Avec `snowflake` (`45`/12m) et `lolor` (`115`/12m, $M_{12\text{m}} = 56,9\%$), pgEdge cumule **`859` commits/12m**.
4. **Maturité ciblée et moteurs discrets (`Patroni`, `Citus`, `SymmetricDS`, `PGAdapter`) :** `patroni/patroni` (`8 910` étoiles, `250` contributeurs, `2` dépôts, `MIT`) maintient la référence HA avec `173` commits/12m (`v5.0.0`).
  `citusdata/citus` (`12 900` étoiles, `AGPL-3.0`) suit PG 17–19 (`217`/12m, `v15.0.0`).
  `jumpmindinc/symmetric-ds` (`882` étoiles, `14 957` commits, `441`/12m) reste industriel et discret, tandis que `GoogleCloudPlatform/pgadapter` atteint **`1 036` commits/12m** pour `95` étoiles ($R_{\text{vel/star}} = 10,91$) devant un moteur propriétaire.
5. **Stagnation à fort ratio de forks et EOL (`OpenTenBase`, `PGQ`, `Slony-I`, `RubyRep`) :** `OpenTenBase` montre un ratio forks/étoiles de `0,57` (`749/1 304`) pour `14` commits `master`/12m (`428` issues).
  `pgq`/`londiste` subsistent en survie (`12`/`8`/12m, `5-7` contributeurs).
  `ssinger/slony1-engine` (`User`, `0`/12m) et `rubyrep/rubyrep` (`User`, `2` contributeurs, `0`/12m) sont EOL.

---

## 5. Bus-Factor et niveaux de pérennité en production

| Niveau | Projets (`#`) | Vélocité 12m | Bus-Factor & Gouvernance | Verdict Production |
| :---: | :--- | :---: | :--- | :--- |
| **S — Cœur** | `PostgreSQL Core` (`#1/#15–#17/#19`), `Patroni` (`#15b`) | 173-3 442 | Communauté multi-éditeurs (licences PostgreSQL / MIT) | **Risque minimal.** Socle par défaut pour 80 %+ des OLTP. |
| **A — OSS Actif** | `CockroachDB` (`#6`), `YugabyteDB` (`#5`), `Citus` (`#7`), `pgEdge` (`#2`) | 217-6 437 | Équipes financées (32-1 243 contribs), surveiller BSL/AGPL | **Viable.** Auditer licence, roadmap et coût WAN. |
| **B — Niche** | `SymmetricDS` (`#10`), `PgPool-II` (`#11`) | 146-441 | Mainteneurs dédiés (35-97 contribs) | **Usage ciblé.** Sync hétérogène (`#10`) ou pooling (`#11`). |
| **C — Fragile / Jeune** | `pglogical 2` (`#3`), `OpenTenBase` (`#8`), `PGQ`/`Londiste` (`#14b/c`), `YT Cluster Lite` (`#18`) | 8-60 | Noyau réduit (2-64 contribs), `#18` bus-factor `1` + `ytserv` fermé | **Éviter en cœur neuf.** Migrer l'ancien, suivre `#18`. |
| **D — EOL** | `Bucardo 5` (`#9`), `Slony-I` (`#14a`), `RubyRep` (`#14d`) | **0** | Zéro commit 12m, dépôts `User` (`#14a/d`), bus-factor 1-2 | **Ne pas déployer.** Décommissionner les parcs existants. |
| **Fermé / Cloud** | `EDB PGD` (`#4`), `Aurora Limitless` (`#12`), `Spanner`/`AlloyDB` (`#13`) | Opaque (1 036 proxy) | Zéro télémétrie Git moteur, SLA éditeur et verrouillage | **Audit contractuel.** Évaluer réversibilité, `PGAdapter`, TCO. |

**Nuance vitalité YT Cluster Lite (`#18`) :** [YT Cluster Lite](solutions/yt_cluster_lite.md) (`DBinvent/yt-cluster-lite`, `15` étoiles, `0` fork, `60` commits totaux/`60` sur 12m, `v1.21.17`) est un dépôt MIT Shell âgé de 41 jours (`2026-11-13` au `2026-12-24`).
Il compte `2` contributeurs (`1` humain + `dependabot`, **bus-factor = 1**), tandis que `ytserv` reste fermé sous licence PolyForm Noncommercial/Commerciale.

---

**Navigation :** [Index](../../README.fr.md) · [Ch. 10 — Streaming vs Logique vs Multi-Maîtres](10_comparatif_streaming_logique_multimaster.md) · [Ch. 12 — Benchmarks PG 18.6](12_clustering_postgresql_18_et_benchmarks.md) · [Ch. 15 — Benchmarks PG 19.0](15_clustering_postgresql_19_et_benchmarks.md) · [English version](../en/11_ecosystem_popularity_and_vitality.md)
