# Tutoriel 03 : Réplication logique bidirectionnelle native (PG 17, 18 et 19)

Configurez une réplication logique bidirectionnelle native (`origin = none`) sur PostgreSQL 17, 18 et 19 en SQL nu ou via Docker PoC.

```mermaid
flowchart LR
    A["1. Configurer TLS & GUC"] --> B["2. Créer le schéma symétrique"]
    B --> C["3. Créer les publications"]
    C --> D["4. Souscrire (origin=none)"]
    D --> E["5. Vérifier & tester HAProxy"]
    E --> F["6. Nettoyer la pile"]
```

## Prérequis

- **Parcours système nu** : Deux hôtes (`pg-node1` et `pg-node2`) sous PostgreSQL `17`, `18` ou `19` avec le port `5432` accessible.
- **Certificats TLS** : Une CA partagée et une paire serveur dans `/var/lib/postgresql/ssl/{ca-cert.pem,server.crt,server.key}` avec droits `0600` sur `server.key`.
- **Parcours PoC Docker** : Docker Engine, Compose v2, `git`, GNU `make` et ports locaux libres ([Guide des piles](../../../stacks/README.md)).

## Étape 1 : Réseau, TLS (`verify-ca`) et paramètres par version

Configurez `postgresql.conf` sur `pg-node1` et `pg-node2` pour le décodage logique, les horodatages de commit et le transport TLS.

| Version | Mode WAL | Paramètres I/O asynchrone | Pile PoC Docker |
| :--- | :--- | :--- | :--- |
| **PostgreSQL 17** | `wal_level = logical` | I/O synchrone bufferisé (`effective_io_concurrency = 16`) | `pg-birep` (`15440`–`15442`) |
| **PostgreSQL 18** | `wal_level = logical` | `io_method = worker`, `io_workers = 4` | `pg18-birep` (`15540`–`15542`) |
| **PostgreSQL 19** | `wal_level = logical` (ou `effective_wal_level` dynamique) | `io_method = worker`, `io_min_workers = 2`, `io_max_workers = 4` | `pg19-birep` (`15640`–`15642`) |

Ajoutez les directives partagées dans `postgresql.conf` sur les deux nœuds :

```ini
# Shared settings for PG 17, 18, and 19
listen_addresses = '*'
wal_level = logical
track_commit_timestamp = on
max_wal_senders = 10
max_replication_slots = 10
max_worker_processes = 16
max_logical_replication_workers = 8
max_parallel_apply_workers_per_subscription = 4
wal_keep_size = 256MB
ssl = on
ssl_ca_file = '/var/lib/postgresql/ssl/ca-cert.pem'
ssl_cert_file = '/var/lib/postgresql/ssl/server.crt'
ssl_key_file = '/var/lib/postgresql/ssl/server.key'

# Uncomment for PG 18 only
# io_method = worker
# io_workers = 4

# Uncomment for PG 19 only
# io_method = worker
# io_min_workers = 2
# io_max_workers = 4
```

Sur PG 19, `wal_level = replica` bascule automatiquement vers `effective_wal_level = 'logical'` dès la création d'un slot logique.

Autorisez les connexions chiffrées entre pairs dans `pg_hba.conf` :

```text
# TYPE  DATABASE        USER            ADDRESS                 METHOD
hostssl labdb           postgres        pg-node1                scram-sha-256
hostssl labdb           postgres        pg-node2                scram-sha-256
```

Redémarrez PostgreSQL sur hôtes nus, ou démarrez une pile Docker depuis la racine du dépôt :

```bash
make init-env
cp .env.example .env
export DB_ROOT_PASSWORD="${PG_LAB_PASSWORD:-pg_poc_ephemeral}"
make up-pg-birep      # PG 17 (or use make up-pg18-birep / make up-pg19-birep)
```

Vérifiez les paramètres actifs sur le nœud 1 :

```sql
-- Check WAL level, commit timestamps, and TLS state on Node 1
SHOW wal_level;
SHOW track_commit_timestamp;
SHOW ssl;
```

**Résultat attendu :** `wal_level` renvoie `logical`, `track_commit_timestamp` renvoie `on` et `ssl` renvoie `on`.

## Étape 2 : Créer un schéma symétrique sans collision

Les colonnes `SERIAL` ou `IDENTITY` non coordonnées génèrent des clés identiques sur les deux nœuds et provoquent une erreur `SQLSTATE 23505`.

Créez l'Option A (`accounts`) sur toutes les versions, car les requêtes de vérification de l'étape 5 ciblent `accounts`. L'Option B (`orders_u7`) est un ajout optionnel sous PostgreSQL 18 et 19.

### Option A : Séquences décalées (PG 17, 18 et 19)

Exécutez ce DDL sur le **Nœud 1** (`START WITH 1` génère les valeurs impaires `1, 3, 5`) :

```sql
-- Execute on Node 1: odd-numbered primary key sequence
CREATE SEQUENCE IF NOT EXISTS accounts_id_seq INCREMENT BY 2 START WITH 1;
CREATE TABLE IF NOT EXISTS accounts (
    id BIGINT PRIMARY KEY DEFAULT nextval('accounts_id_seq'),
    owner TEXT NOT NULL,
    email TEXT UNIQUE,
    balance NUMERIC(14,2) NOT NULL DEFAULT 0,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER SEQUENCE accounts_id_seq OWNED BY accounts.id;
```

Exécutez ce DDL sur le **Nœud 2** (`START WITH 2` génère les valeurs paires `2, 4, 6`) :

```sql
-- Execute on Node 2: even-numbered primary key sequence
CREATE SEQUENCE IF NOT EXISTS accounts_id_seq INCREMENT BY 2 START WITH 2;
CREATE TABLE IF NOT EXISTS accounts (
    id BIGINT PRIMARY KEY DEFAULT nextval('accounts_id_seq'),
    owner TEXT NOT NULL,
    email TEXT UNIQUE,
    balance NUMERIC(14,2) NOT NULL DEFAULT 0,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER SEQUENCE accounts_id_seq OWNED BY accounts.id;
```

### Option B : Clés natives `uuidv7()` (optionnel, PG 18 et PG 19)

Exécutez le même DDL sur **les deux nœuds** sous PostgreSQL 18 ou 19 :

```sql
-- Execute on both Node 1 and Node 2 (PG 18 and PG 19 only)
CREATE TABLE IF NOT EXISTS orders_u7 (
    id UUID PRIMARY KEY DEFAULT uuidv7(),
    source_node TEXT NOT NULL,
    payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
```

En mode PoC Docker, une commande unique déploie le schéma `accounts` et les liens bidirectionnels :

```bash
make setup-pg-birep   # Or use make setup-pg18-birep / make setup-pg19-birep
```

**Résultat attendu :** `\d accounts` est identique sur les deux nœuds, et `make setup-pg-birep` affiche `[OK] Subscription ... streaming` dans les deux sens.

## Étape 3 : Créer les publications symétriques

Créez la publication sur **le Nœud 1 et le Nœud 2** en SQL nu :

```sql
-- Execute on both Node 1 and Node 2 (PG 17, 18, and 19)
CREATE PUBLICATION pub_birep FOR ALL TABLES;
```

Sous PG 18 et PG 19, `publish_generated_columns` vaut `none` par défaut. Ajoutez `WITH (publish_generated_columns = stored)` uniquement pour répliquer des colonnes générées `STORED` vers des colonnes cibles ordinaires.

Sous PG 19, `CREATE PUBLICATION ... FOR ALL SEQUENCES` sert aux bascules unidirectionnelles, pas aux séquences décalées actif-actif. Synchroniser les séquences en bidirectionnel écrase `last_value` et casse la parité pair/impair.

**Résultat attendu :** `SELECT pubname, puballtables FROM pg_publication` affiche `pub_birep` avec `puballtables = t` sur les deux nœuds.

## Étape 4 : Créer les souscriptions bidirectionnelles (`origin = none`)

Créez les souscriptions mutuelles avec `origin = none` pour bloquer les boucles de réplication. Utilisez `copy_data = true` si le pair cible est vide, et `copy_data = false` si les deux nœuds contiennent déjà des données identiques.

Exécutez sur le **Nœud 1** (remplacez `${PG_LAB_PASSWORD:-pg_poc_ephemeral}` par le mot de passe exporté) :

```sql
-- Execute on Node 1: subscribe to Node 2 over TLS verify-ca
CREATE SUBSCRIPTION sub_from_node2
    CONNECTION 'host=pg-node2 port=5432 dbname=labdb user=postgres password=${PG_LAB_PASSWORD:-pg_poc_ephemeral} sslmode=verify-ca sslrootcert=/var/lib/postgresql/ssl/ca-cert.pem'
    PUBLICATION pub_birep
    WITH (origin = none, copy_data = true);
```

Exécutez sur le **Nœud 2** :

```sql
-- Execute on Node 2: subscribe to Node 1 over TLS verify-ca
CREATE SUBSCRIPTION sub_from_node1
    CONNECTION 'host=pg-node1 port=5432 dbname=labdb user=postgres password=${PG_LAB_PASSWORD:-pg_poc_ephemeral} sslmode=verify-ca sslrootcert=/var/lib/postgresql/ssl/ca-cert.pem'
    PUBLICATION pub_birep
    WITH (origin = none, copy_data = true);
```

**Résultat attendu :** `SELECT subname, subenabled, suborigin FROM pg_subscription` affiche `subenabled = t` et `suborigin = none` sur les deux nœuds.

## Étape 5 : Vérifier la convergence, les écritures croisées et HAProxy

Contrôlez les émetteurs WAL, les workers d'application, l'état des tables et le TLS sur **les deux nœuds** :

```sql
-- Run on Node 1 and Node 2 to verify streaming state
SELECT application_name, state, sent_lsn, replay_lsn FROM pg_stat_replication;
SELECT subname, pid, received_lsn, latest_end_lsn FROM pg_stat_subscription;
SELECT srrelid::regclass AS table_name, srsubstate FROM pg_subscription_rel;
SELECT count(*) AS tls_senders
FROM pg_stat_ssl s
JOIN pg_stat_replication r ON s.pid = r.pid
WHERE s.ssl;
```

Testez les écritures concurrentes sur les deux pairs :

```sql
-- Run on Node 1
INSERT INTO accounts (owner, email, balance) VALUES ('alice_n1', 'alice@lab', 500.00);

-- Run on Node 2
INSERT INTO accounts (owner, email, balance) VALUES ('bob_n2', 'bob@lab', 750.00);
```

Contrôlez la convergence sur **les deux nœuds** :

```sql
-- Verify odd/even IDs and converged rows on both nodes
SELECT id, owner, balance FROM accounts ORDER BY id;
```

Dans le laboratoire PoC Docker, lancez la suite fonctionnelle et testez la répartition round-robin HAProxy :

```bash
make test-pg-birep    # Or use make test-pg18-birep / make test-pg19-birep
for i in 1 2 3 4; do
  PGPASSWORD="${DB_ROOT_PASSWORD:-rootpass}" psql -h 127.0.0.1 -p 15440 -U postgres -d labdb -tAc "SELECT inet_server_addr();"
done
```

Pour PG 18 et PG 19, remplacez le port `15440` par `15540` (`pg18-birep`) ou `15640` (`pg19-birep`). Les statistiques HAProxy écoutent sur les ports `15449`, `15549` et `15649`.

**Résultat attendu :** Chaque ligne de `pg_subscription_rel` indique `srsubstate = 'r'`, et `accounts` contient `alice_n1` et `bob_n2` sur les deux nœuds. HAProxy alterne entre deux IP, et `make test-pg-birep` termine avec `0`.

## Étape 6 : Nettoyer l'environnement

Sur hôtes nus, supprimez les souscriptions, publications et tables de test sur les deux pairs :

```sql
-- Execute on Node 1 (drop sub_from_node1 on Node 2)
DROP SUBSCRIPTION IF EXISTS sub_from_node2;
DROP PUBLICATION IF EXISTS pub_birep;
DROP TABLE IF EXISTS accounts, orders_u7;
```

Dans le laboratoire PoC Docker, arrêtez la pile active et supprimez ses volumes :

```bash
make down-pg-birep    # Or use make down-pg18-birep / make down-pg19-birep
```

**Résultat attendu :** Tous les conteneurs `birep` et leurs volumes nommés sont supprimés proprement.

Consultez le [Guide 01 : Exécuter les benchmarks](../02-guides-pratiques/01-executer-benchmarks-topologies.md), l'[Étude PG 18](../12_clustering_postgresql_18_et_benchmarks.md) ou l'[Étude PG 19](../15_clustering_postgresql_19_et_benchmarks.md).
