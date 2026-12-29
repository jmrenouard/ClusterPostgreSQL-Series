# 16 — Architecture de la Réplication Logique Bidirectionnelle Native (PG 17, 18, 19)

**Série :** Architectures PostgreSQL Multi-Maîtres & Active-Active  
**Auteur :** Jean-Marie Renouard (`jmrenouard`) — [LightPath](https://www.lightpath.fr)  
**Copyright :** Copyright (c) 2026 Jean-Marie Renouard  
**Licence :** MIT License  
**Liens :** [English version](../en/16_native_bidirectional_logical_replication.md) · [Ch. 08 — Limites & Défaillances](08_limites_et_modes_de_defaillance.md) · [Ch. 15 — Clustering PG 19](15_clustering_postgresql_19_et_benchmarks.md) · [Tutoriel 03](01-tutoriels/03-replication-bidirectionnelle-native-pg17-19.md) · [Référence 01](03-reference/01-catalogue-objets-speciaux-bidirectionnels.md) · [Guide pratique 03](02-guides-pratiques/03-synchroniser-objets-speciaux-bidirectionnel.md)

---

## 1. Architecture centrale et mécanismes internes

La réplication logique bidirectionnelle native relie deux ou plusieurs primaires PostgreSQL inscriptibles par des publications et souscriptions `pgoutput`. Chaque nœud publie ses écritures locales et souscrit aux flux pairs avec `WITH (origin = none)`. Sans extension tierce, ce maillage `AP / PA-EL` offre une latence de validation locale sur disque, même sur WAN. Comme le cœur PostgreSQL ne résout pas les conflits automatiquement, cette topologie vise des espaces de clés disjoints ou des insertions `uuidv7()`.

```mermaid
flowchart LR
    C["Clients Applicatifs"] -->|"TCP Round-Robin"| HAP["HAProxy LB"]
    HAP -->|"Commit local origin=NULL"| N1["Primaire N1<br/>pgoutput + wal_level=logical"]
    HAP -->|"Commit local origin=NULL"| N2["Primaire N2<br/>pgoutput + wal_level=logical"]
    N1 -->|"Flux origin=none<br/>Apply role=replica"| N2
    N2 -->|"Flux origin=none<br/>Apply role=replica"| N1
```

### 1.1 Décodage WAL, `pg_replication_origin` et anti-boucle

Chaque pair s'appuie sur quatre mécanismes internes du cœur PostgreSQL :

- **Décodage logique (`pgoutput`) :** Le paramètre `wal_level = logical` ajoute l'identité des lignes aux journaux WAL. En PG 19, `effective_wal_level` bascule en ligne de `replica` vers `logical` lors de la création d'un slot, sans redémarrage.
- **Origines de réplication (`pg_replication_origin`) :** Les transactions locales s'exécutent avec `replorigin_session_origin = NULL`. Le worker d'application crée une origine nommée (`pg_<suboid>`) et marque chaque tuple reçu avec cette origine distante.
- **Filtrage anti-boucle (`origin = none`) :** Le greffon `pgoutput` inspecte l'identifiant d'origine de chaque enregistrement WAL. Avec `origin = none`, le diffuseur ignore toute ligne marquée d'une origine non nulle, évitant la boucle `N1 -> N2 -> N1`.
- **Contexte du worker d'application :** Le worker applique les changements avec `session_replication_role = 'replica'` tout en conservant le `replorigin_session_origin` distant. Les triggers standards (`ENABLE TRIGGER`) sont ignorés, tandis que `ENABLE ALWAYS` et `ENABLE REPLICA` s'exécutent avec l'origine distante attachée.

### 1.2 Paramètres GUC requis et amorçage initial

Un nœud bidirectionnel requiert `track_commit_timestamp = on` pour le diagnostic et un dimensionnement explicite des workers (`max_logical_replication_workers`, `max_replication_slots`, `max_wal_senders`). Fixez `max_slot_wal_keep_size` pour borner la rétention WAL lors d'une coupure d'un pair.

```sql
-- Verify bidirectional node readiness and active replication origins
SELECT current_setting('wal_level') AS wal_level,
       current_setting('track_commit_timestamp') AS commit_ts;
SELECT subname, subenabled, suborigin
FROM pg_subscription
ORDER BY subname;
```

Deux modes d'amorçage gouvernent la création initiale des souscriptions :

- **Schéma vide (`copy_data = true`) :** Exécutez le DDL à l'identique sur les nœuds vides, puis créez les souscriptions avec `origin = none, copy_data = true`. La copie initiale synchronise zéro ligne et place `pg_subscription_rel.srsubstate` à `r` (`ready`).
- **Amorçage par phases (`copy_data = false`) :** Restaurez un instantané de référence vers le second nœud, ou alignez-le via `pg_basebackup` et un LSN de slot logique. Activez ensuite les souscriptions avec `copy_data = false` pour éviter une collision `SQLSTATE 23505` au double chargement.

### 1.3 Modèle de latence et de visibilité

Une écriture locale valide après un `fsync` WAL local ($L_{\text{disk}}$), tandis que le délai de visibilité pair ($L_{\text{vis}}$) cumule décodage, RTT réseau et écriture distante :

$$
L_{\text{commit}} \approx L_{\text{disk}}, \qquad L_{\text{vis}} \approx t_{\text{decode}} + \frac{\text{RTT}}{2} + t_{\text{apply}}
$$

En environnement LAN (`T15`), la médiane $L_{\text{vis}}$ reste comprise entre `0,79 ms` et `0,85 ms` sur PG 17, 18 et 19.

---

## 2. Comparatif par version : PostgreSQL 17 vs 18 vs 19

| Capacité / Comportement | PostgreSQL 17 (`17.11`) | PostgreSQL 18 (`18.6`) | PostgreSQL 19 (`19.0`) |
| :--- | :--- | :--- | :--- |
| **Activation `wal_level`** | Redémarrage requis (`replica -> logical`) | Redémarrage requis (`replica -> logical`) | **Promotion en ligne `effective_wal_level`** (sans redémarrage) |
| **Slots `failover` & `REPLICA IDENTITY`** | Slots `failover = true` ; `DEFAULT/INDEX/FULL/NOTHING` | Hérité (slots `failover = true`) | Hérité (slots `failover = true`) |
| **Stats conflits (`pg_stat_subscription_stats`)** | `0` `confl_*` (`apply_error_count`, `sync_error_count` seuls) | **7 compteurs `confl_*`** (`0` `sync_seq_error_count`) | **8 compteurs `confl_*` + `sync_seq_error_count`** (`9` total) |
| **Format des logs de conflit** | Contexte d'erreur standard (`duplicate key`) | **Log structuré (`conflict=insert_exists`, etc.)** | Log structuré + erreurs de sync séquences |
| **Colonnes générées** | `STORED` non publiées (`none` seul) | **`publish_generated_columns = none \| stored`** ; `VIRTUAL` exclue | Identique (`STORED` optionnelle ; `VIRTUAL` locale) |
| **Génération de clés primaires** | Pas décalé `INCREMENT BY N` / `snowflake` externe | **`uuidv7()` natif** (RFC 9562 ordonné) | `uuidv7()` natif |
| **Sync logique des séquences** | Absente (`SQLSTATE 42601` sur `FOR ALL SEQUENCES`) | Absente (`SQLSTATE 42601`) | **`FOR ALL SEQUENCES` + `REFRESH SEQUENCES`** (instantané seul) |
| **AIO & Sommes de contrôle** | `io_method = sync` seul, checksums `off` | **`io_method = worker`** (`io_workers = 3`), checksums `on` | **`io_min_workers` / `io_max_workers`** adaptatif |
