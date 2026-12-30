# Documentation Française — Architecture en quatre quadrants

Ce portail cartographie les documents français selon quatre quadrants : apprendre, opérer, consulter les métriques et étudier l'architecture PostgreSQL.
Utilisez le sélecteur `English` en haut pour accéder au portail anglais (`/`).

- **Vues d'ensemble :** [README FR](../../README.fr.md) | [16 Piles Compose](../../stacks/README.md) | [Explorateur interactif](../../dashboard/index.html)

## 1. Tutoriels

| Labo | Document | Périmètre |
| :--- | :--- | :--- |
| **01 PoC Docker** | [Premier labo PoC Docker](01-tutoriels/01-premier-lab-poc-docker.md) | `make init-env`, `up-pgedge`, `test-pgedge`, nettoyage |
| **02 Labo Benchmarks** | [Labo pgbench et sysbench](01-tutoriels/02-lab-benchmarks-pgbench-sysbench.md) | Image runner, contrôle Compose, graphiques, tableau de bord |
| **03 Bidirectionnel** | [Réplication bidirectionnelle native (PG 17–19)](01-tutoriels/03-replication-bidirectionnelle-native-pg17-19.md) | `origin=none`, HAProxy |
| **Démarrage rapide** | [Commandes Makefile essentielles](../../README.fr.md#commandes-makefile-essentielles) | Installation du dépôt et [Index des tutoriels](01-tutoriels/index.md) |

## 2. Guides pratiques

| Guide | Document | Objectif |
| :--- | :--- | :--- |
| **01 Benchmarks** | [Exécuter les benchmarks des topologies](02-guides-pratiques/01-executer-benchmarks-topologies.md) | Exécuter les bancs et régénérer les artefacts |
| **02 Hygiène & limites** | [Vérifier les limites et l'hygiène](02-guides-pratiques/02-verifier-limites-et-hygiene.md) | Linter Compose, vérifier les maths, compiler EN/FR |
| **03 Objets spéciaux** | [Synchroniser les objets spéciaux](02-guides-pratiques/03-synchroniser-objets-speciaux-bidirectionnel.md) | Séquences, `RI`, LOBs, DDL |
| **Vue d'ensemble** | [Index des guides pratiques](02-guides-pratiques/index.md) | [Catalogue des solutions](../../README.fr.md) |

## 3. Référence

Consultez [l'index de référence](03-reference/index.md), le [journal d'actions](../ACTION_LOGBOOK.md) et le [registre RCA](../RCA_REGISTER.md).

- **Chapitres :** [04 Matrices](04_etude_comparative_fonctionnalites.md) | [05 Protocole PoC](05_architectures_poc_et_protocole_de_test.md) | [06 Benchmarks](06_resultats_tests_et_benchmarks.md) | [07 Guide de choix](07_guide_de_choix_et_architecture_cible.md) | [08 Limites](08_limites_et_modes_de_defaillance.md) | [09 Méthodologie](09_methodologie_benchmarks_et_graphiques.md) | [11 Vitalité](11_popularite_et_vitalite_ecosysteme.md) | [13 Optimisation](13_optimisation_production_et_benchmarks_realistes.md) | [14 TDE](14_chiffrement_transparent_tde.md)

### 20 Fiches d'architecture (`docs/fr/solutions/`)

| Famille | Fiches |
| :--- | :--- |
| **Logique & extensions** | [#1 pg-birep](solutions/pg17_bidirectional_logical.md) · [#2 pgEdge](solutions/pgedge_spock.md) · [#3 pglogical2](solutions/pglogical2.md) · [#4 EDB PGD](solutions/edb_pgd.md) |
| **SQL distribué** | [#5 YugabyteDB](solutions/yugabytedb.md) · [#6 CockroachDB](solutions/cockroachdb.md) · [#7 Citus](solutions/citus.md) · [#8 OpenTenBase](solutions/opentenbase_pgxl.md) |
| **Triggers & proxy** | [#9 Bucardo](solutions/bucardo.md) · [#10 SymmetricDS](solutions/symmetricds.md) · [#11 PgPool-II](solutions/pgpool_ii.md) · [#14 Triggers](solutions/legacy_triggers.md) |
| **Cloud & baselines** | [#12 Aurora](solutions/aws_aurora_limitless.md) · [#13 Spanner](solutions/gcp_spanner_alloydb.md) · [#15a Standalone](solutions/pg17_standalone.md) · [#15b Patroni](solutions/pg17_physical_streaming_patroni.md) |
| **PG 17/18/19 & YT Cluster** | [#16 Logique](solutions/pg17_logical_unidirectional.md) · [#17 PG 18.6](solutions/pg18_native_clustering.md) · [#18 YT Cluster](solutions/yt_cluster_lite.md) · [#19 PG 19.0](solutions/pg19_native_clustering.md) |

- **Objets :** [01 Catalogue bidirectionnel](03-reference/01-catalogue-objets-speciaux-bidirectionnels.md)

## 4. Explications

Consultez [l'index des explications](04-explications/index.md) pour la théorie des systèmes distribués et les mécanismes internes.

- **Bidirectionnel :** [16 Réplication bidirectionnelle native](16_replication_logique_bidirectionnelle_native.md)
- **Chapitres :** [01 Taxonomie](01_synthese_et_taxonomie.md) | [02 CAP & PACELC](02_fondements_theoriques_cap_pacelc_conflits.md) | [03a Extensions](03a_catalogue_natif_et_extensions.md) | [03b Distribué & Cloud](03b_catalogue_distribue_triggers_cloud.md) | [10 Comparatif](10_comparatif_streaming_logique_multimaster.md) | [12 PG 18.6](12_clustering_postgresql_18_et_benchmarks.md) | [15 PG 19.0](15_clustering_postgresql_19_et_benchmarks.md)
