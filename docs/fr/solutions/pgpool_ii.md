# 11 — PgPool-II (Proxy de pooling, répartition de charge et diffusion SQL — Référence Architecturale)

**Série :** Architectures PostgreSQL Multi-Maîtres & Active-Active  
**Auteur :** Jean-Marie Renouard (`jmrenouard`) — [LightPath](https://www.lightpath.fr)  
**Licence :** MIT License

---

| Attribut | Valeur |
| :--- | :--- |
| **ID Catalogue** | `#11` (`PgPool-II` dans `Ch. 01`, `Ch. 03b`, `Ch. 04`, `Ch. 07`) |
| **Statut Benchmark** | **Non benchmarké en direct (Référence Architecturale)** ; PoC Streaming dans `env/multi-db-docker-env/docker-compose-pgpool.yml` |
| **Famille / Niveau** | `Famille 6` — Middleware & Proxy SQL (`T1/T2` Streaming LB vs Diffusion SQL / SI) |
| **Versions** | `PgPool-II 4.7.4` (`multi-db-pgpool:latest`, Debian Trixie PGDG), `PostgreSQL 19.0` (`postgres:19`), `HAProxy LTS` (`haproxy:lts`) |
| **Profil CAP / PACELC** | Streaming : mono-primaire WAL \| Mode SI : `CP / PC-EC` \| Diffusion native : pseudo-synchrone fragile |
| **Licence / Déploiement** | Open Source BSD / MIT / Couche proxy (`3+` nœuds Watchdog en prod) + backends PostgreSQL |
| **TDE / Chiffrement au repos** | **N/A (Proxy seul)** : `pool_passwd` AES + TLS deux sauts ; exige TDE/LUKS backend ([Ch. 14](../14_chiffrement_transparent_tde.md)) |

---

## 1. Description de la technologie et rôle

**PgPool-II** est un proxy middleware écrit en C compatible avec le protocole filaire PostgreSQL (`libpq`), intercalé entre les applications et les serveurs PostgreSQL.
Il assure le pooling (`num_init_children * max_pool`), le routage R/W, les sondes santé et la bascule.
Il gère aussi `pcp_recovery_node` et le quorum **Watchdog** multi-proxys.

Point critique : PgPool-II couvre des modes de réplication incompatibles qu'il ne faut jamais confondre.
En production moderne (**mode Streaming Replication**, utilisé dans le PoC Docker compagnon), PgPool-II pilote un **primaire unique** et des standbys en lecture seule (`pas multi-maîtres`).
Seuls ses modes historiques **Native Replication** (diffusion d'instructions SQL) et **Snapshot Isolation (SI)** tentent l'écriture multi-nœuds côté proxy.

---

## 2. Architecture et flux de données

Dans `docker-compose-pgpool.yml`, `haproxy_pgpool` (`10.8.0.100`) expose `:5100`/`:5101`/`:8406` vers `pgpool` (`10.8.0.20:9999`).
Celui-ci répartit les requêtes sur `pg_node1..3` en mode `streaming_replication` :

```mermaid
flowchart TB
    C["Clients Applicatifs (libpq / JDBC)"] -->|"RW :5100 / RO :5101 (HAProxy)"| HAP["haproxy_pgpool (haproxy:lts)<br/>10.8.0.100 | Stats :8406->8404"]
    HAP -->|"Tout SQL -> :9999"| PGPOOL["pgpool (multi-db-pgpool:latest, 4.7.4)<br/>10.8.0.20:9999 | SSL | Pool 32x4"]
    PGPOOL -.->|"Prod HA : Quorum Watchdog (3+ proxys)"| WD["Proxys PgPool-II Standby<br/>Heartbeat + Quorum VIP"]
    PGPOOL -->|"Ecritures + Split Lecture"| N1["pg_node1 Primaire (postgres:19)<br/>10.8.0.11:5432 (Hote :5611)"]
    PGPOOL -->|"Equilibrage SELECT RO"| N2["pg_node2 Standby (postgres:19)<br/>10.8.0.12:5432 (Hote :5612)"]
    PGPOOL -->|"Equilibrage SELECT RO"| N3["pg_node3 Standby (postgres:19)<br/>10.8.0.13:5432 (Hote :5613)"]
    N1 -->|"Streaming WAL (repli_user)"| N2
    N1 -->|"Streaming WAL (repli_user)"| N3
```

---

## 3. Principes de fonctionnement et modes d'implémentation

1. **Pooling et routage par parseur SQL :** PgPool-II pré-forke `num_init_children` (`32` dans le PoC) processus, chacun conservant jusqu'à `max_pool` (`4`) connexions backend par couple utilisateur/base (`connection_cache = on`).
  En `streaming_replication` avec `load_balance_mode = on`, le parseur envoie écritures, DDL et `BEGIN` au primaire.
  Il répartit les `SELECT` sous le seuil de retard `sr_check_period` (`5 s`).
2. **Modèle de latence Streaming vs Diffusion :**

$$
L_{\text{PgPool-Stream-RW}} \approx L_{\text{disque}} + L_{\text{proxy}}, \qquad L_{\text{PgPool-Diffusion/SI}} \approx L_{\text{disque}} + \text{RTT}_{\text{max-backend}} + L_{\text{verrou/SI}}
$$

3. **Quorum Watchdog et reprise :** En production, `>= 3` nœuds PgPool-II avec `use_watchdog = on` évitent le SPOF proxy.
  Ensuite `pcp_recovery_node` lance `pg_basebackup` pour reconstruire un standby.

| Mode (`backend_clustering_mode`) | Topologie d'écriture | Mécanique et stratégie | Conflit / Non-déterminisme / RPO | Compromis |
| :--- | :--- | :--- | :--- | :--- |
| **`streaming_replication`** *(PoC par défaut)* | Primaire unique + Standbys RO | Split SQL R/W + `sr_check_period=5s` + `health_check_period=10s` | Zéro conflit multi-écrivains ; `RPO` selon WAL async/sync | **Pas multi-maîtres** ; mode le plus sûr |
| **`replication`** *(Diffusion SQL native)* | Diffusion multi-nœuds par proxy | Rejoue chaque SQL d'écriture sur tous les backends + `insert_lock` | **Casse en silence** sur `NOW()`, `RANDOM()`, triggers, `nextval()` | Risque majeur de divergence silencieuse |
| **`snapshot_isolation`** *(Mode SI)* | Multi-nœuds coordonné par proxy | Ordre de commit et visibilité inter-nœuds centralisés | Évite le *read skew* ; reste sensible aux divergences SQL | Forte sérialisation proxy et coût `2*RTT` |
| **`logical_replication`** / **`raw`** | Souscription logique / Bascule brute | Pooling/LB sur réplication logique ou bascule sans LB | Aucune reprise en ligne logique ; `raw` sans LB | Préférer `pgoutput` natif + `PgBouncer` |
| **Watchdog (`use_watchdog=on`)** *(HA Prod)* | `>= 3` nœuds PgPool-II | Heartbeat distribué, consensus quorum, bascule VIP | Supprime le SPOF proxy et le split-brain de promotion | Empreinte de 3 proxys à exploiter |

---

## 4. Forces et faiblesses

| Forces | Faiblesses et pièges opérationnels |
| :--- | :--- |
| **Pooling + routage R/W unifié :** Combine cache `num_init_children * max_pool`, répartition de `SELECT` et bascule sans modifier les pilotes clients (mode `Streaming`). | **Divergence SQL non déterministe (`replication`) :** `NOW()`, `CURRENT_TIMESTAMP`, `RANDOM()`, `gen_random_uuid()`, triggers et `nextval()` concurrents désynchronisent les nœuds (`Ch. 07` anti-pattern 5). |
| **Compatibilité PostgreSQL 19 à 100 % :** Opère en externe sur `pgwire` (port `9999`), préservant tables heap, extensions C et PITR `pgBackRest` en `streaming_replication`. | **Nœud dégénéré et blocages proxy :** En `replication` / `snapshot_isolation`, un écart met un backend hors service et `insert_lock` sérialise les insertions à séquences. |
| **Watchdog et reprise en ligne (`pcp`) :** Le quorum multi-proxys évite les promotions concurrentes et `pcp_recovery_node` automatise la reconstruction (`RTO ~ 5–15 s`). | **Coût par processus vs `PgBouncer` :** L'analyse SQL par session consomme plus de RAM/CPU qu'un pool transactionnel `PgBouncer` derrière `HAProxy` (`#15b`). |
| **Suite fonctionnelle PoC validée :** `tests/test_pgpool.sh` valide `25` assertions `PASS` sur `18` groupes (`24` dans `suites-de-tests.md`, `multi-db-pgpool:latest` `4.7.4`, `postgres:19`, SSL, `haproxy:lts` `5100`/`5101`/`8406`). | **SPOF proxy sans Watchdog :** Un unique conteneur `pgpool` (comme dans le compose de labo) reste un point unique de défaillance sans 3 nœuds Watchdog. |

---

## 5. Exclusion architecturale, spécification PoC et base de référence

**Pourquoi `#11 PgPool-II` reste hors benchmark direct (Référence Architecturale) :** Les stacks `PG_STACKS` isolent les moteurs natifs (`#15b`, `#1`–`#9`) sans coût proxy dans `results/*.csv`.
Le PoC (`docker-compose-pgpool.yml`, `scripts/pgpool/{Dockerfile,entrypoint.sh}`, `conf/pgpool/pg_primary.conf`, `conf/haproxy-pgpool.cfg`) valide `streaming_replication` (`multi-db-pgpool:latest`, `PgPool-II 4.7.4` Debian Trixie PGDG + `postgresql-client-19`, backends `postgres:19` `19.0` sur `5611..5613`, `haproxy:lts` `5100`/`5101`/`8406`, `num_init_children=32`, `max_pool=4`, `connection_cache=on`, `load_balance_mode=on`, `sr_check_period=5`, `health_check_period=10`, `health_check_max_retries=3`, `failover_on_backend_error=off`).
Aucun chiffre synthétique de TPS ou latence n'est inventé pour `#11` (et la latence au 99e percentile n'est pas enregistrée dans `results/`).

Les profils Streaming vs écriture multi-nœuds de PgPool-II s'ancrent directement sur les références mesurées de `results/benchmark_summary.csv` :

| Capacité / Référence | `#11 PgPool-II` *(Réf. Arch. / PoC Streaming)* | `#15b pg17-async-streaming` *(PoC)* | `#15b pg17-sync-streaming` *(PoC)* | `#1 pg-birep` *(PoC Multi-Écrivains)* |
| :--- | :--- | :--- | :--- | :--- |
| **Autorité d'écriture** | Streaming : `1` Primaire \| Diffusion : `N` nœuds | `1` Primaire (standby RO `25006`) | `1` Primaire (standby RO `25006`) | `N` Écrivains actifs (`origin=none`) |
| **Risque conflit / dérive** | Streaming : `0` \| Diffusion : **Forte dérive SQL** | `0` (mono-primaire) | `0` (mono-primaire) | Arrêt `23505`, dérive `-107 336` (`D`) |
| **Pooling & Split R/W** | Parseur SQL natif (pool `32 x 4`, `:9999`) | Externe (`HAProxy` + `Patroni` `:5000/:5001`) | Externe (`HAProxy` + `Patroni`) | `HAProxy` round-robin (`:5000`) |
| **Ancre réf. (`A_single_rw`)** | Non benchmarké (`25/25` contrôles d'exécution ; `24` documentés) | `542.93 TPS` (`p95=37.536 ms`) | `482.52 TPS` (`p95=42.646 ms`) | `695.30 TPS` (`0` dérive sur `A`) |
| **Ancre réf. (`F_wan_netem_25ms`)** | Non benchmarké (diffusion sync sensible WAN) | `567.81 TPS` (`+4,6 %` vs LAN) | `60.05 TPS` (`-87,6 %`, `p95=330.722 ms`) | `617.50 TPS` (`-11,2 %` vs LAN) |

## 6. Popularité GitHub, présence Git et vitalité de maintenance (`results/project_popularity.csv`)

Télémétrie GitHub en direct (`2026-12-24T19:44:06Z`, `archived = false` sauf `N/A`) :

| Projet | Présence / Rôle Git | Dépôt (`Compte / Dépôts`) | Stars / Forks / Watch | Commits (`Tot / 12m`) | Contrib / Issues | Lang / SPDX | Tag / Dernier Push |
| :--- | :--- | :--- | :---: | :---: | :---: | :--- | :--- |
| **PgPool-II (#11)** | `Yes (Mirror)` -- `Mirror (canonical: git.postgresql.org)` | [`pgpool/pgpool2`](https://github.com/pgpool/pgpool2) (`Org / 8`) | 449 / 104 / 23 | 4653 / 146 | 35 / 102 | C / `NOASSERTION` | `V4_8_0` / `2026-12-22T10:00:15Z` |

- **Niveau de maintenance :** **Niveau B (Niche)** -- Le miroir `pgpool/pgpool2` enregistre `146` commits/12m (`4 653` total, `35` committeurs miroir selon `APP-007`, `449` stars, `102` issues).
- **Fraîcheur / Actualité :** **À jour -- Régulier** -- Dernier push `2026-12-22T10:00:15Z`, `146` commits/12m, dernière version `V4_8_0`.
- **Maintenabilité opérationnelle :** **Modéré** -- Proxy C régulier (licence Pgpool, SPDX `NOASSERTION`).
  Utiliser le mode streaming avec Watchdog et proscrire la diffusion SQL.

---

**Navigation :** [Index](../../../README.fr.md) · [Ch. 03b — Distribué, triggers et cloud](../03b_catalogue_distribue_triggers_cloud.md) · [Ch. 10 — Streaming vs Logique vs Multi-Maîtres](../10_comparatif_streaming_logique_multimaster.md) · [English version](../../en/solutions/pgpool_ii.md)
