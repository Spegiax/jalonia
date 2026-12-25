> Traduction française de [README.md](../../README.md). En cas de divergence, la version anglaise fait foi.

# Jalonia

**tracechain V1** est une bibliothèque Python qui enregistre les actions d'un agent d'IA dans un journal PostgreSQL en ajout seul et chaîné par hachage, et une commande, `tracechain verify`, qui vérifie l'intégrité de ce journal. Chaque entrée enregistre une action (quelle étape, quel outil, quel statut), jamais un prompt, une réponse ou une valeur personnelle.

**Ce que la V1 prouve.** Une ligne modifiée dans la base de données est détectée par `tracechain verify` : un champ changé, une entrée supprimée ou insérée au milieu, ou deux entrées permutées lui font renvoyer le code de sortie 1 et désigner l'entrée (voir le [modèle de menaces](threat-model.md) pour les tests qui prouvent chaque cas).

**Ce que la V1 ne détecte pas.** Sans signature ni ancrage externe, la V1 ne détecte pas :

- la suppression des dernières entrées ;
- la réécriture de toutes les entrées à partir d'un `seq` donné jusqu'à la fin en recalculant chaque hash, par exemple la réécriture complète de la chaîne par un administrateur de base de données, ou la modification de la seule dernière entrée avec son hash recalculé ;
- une table supprimée puis recréée par le script de schéma, ce qui donne un journal vide, valide.

**Votre point de référence.** Quand le journal est valide, `verify` affiche le `seq` et le `entry_hash` de la dernière entrée. Notez-les à la main, hors de la base de données : plus tard, l'entrée qui porte ce `seq` doit toujours avoir ce hash. C'est la seule défense que la V1 offre contre les cas ci-dessus, et pour les entrées jusqu'au `seq` noté seulement.

Projet personnel. Tous droits réservés. Travail en cours, pas prêt pour la production.

## Le dépôt

Jalonia est un projet personnel de sécurité pour le déploiement de l'IA : cinq briques indépendantes (tracechain, pseudonymizer, egress-guard, tool-guard, token-broker) et deux bibliothèques (tool-kit, entry-kit), publiées sous le préfixe `jalonia-`. Chaque brique est un paquet sous `packages/<brick>/`, installable seul, dans l'espace de noms `jalonia` (`from jalonia import tracechain`). Seule tracechain V1 existe aujourd'hui, dans `packages/tracechain/`.

Installée seule (`pip install jalonia-tracechain`), tracechain dépend de `psycopg` sans extra d'implémentation, comme psycopg le recommande pour une bibliothèque : l'import a alors besoin de la bibliothèque cliente libpq du système (par exemple `libpq5` sous Debian), ou installez `psycopg[binary]` à côté. Le dépôt n'en a pas besoin : `uv sync` installe `psycopg[binary]` avec les outils de développement.

## Démarrage rapide : l'exemple du faux agent

Nécessite Docker, [uv](https://docs.astral.sh/uv/) et un shell, depuis la racine du dépôt.

1. Démarrez un PostgreSQL jetable. Copiez `deploy/.env.example` vers `deploy/.env` et définissez-y votre propre `POSTGRES_PASSWORD` (ne committez jamais `deploy/.env`), puis :

   ```sh
   docker compose -f deploy/docker-compose.yml up -d postgres
   uv sync
   ```

2. Donnez à l'exemple la chaîne de connexion du superutilisateur de ce cluster jetable, dans `TRACECHAIN_EXAMPLE_DSN`. Les rôles valent pour tout le cluster : l'exemple crée et modifie des rôles dans tout le cluster PostgreSQL, pas seulement dans la base, donc ne le pointez jamais vers un cluster qui compte. Gardez le mot de passe hors de la chaîne et hors de l'historique de votre shell : placez-le dans `~/.pgpass` (mode `0600`), sur une ligne `127.0.0.1:5432:tracechain_test:postgres:<password>`, puis :

   ```sh
   export TRACECHAIN_EXAMPLE_DSN="host=127.0.0.1 port=5432 dbname=tracechain_test user=postgres"
   ```

   Les scripts refusent de s'exécuter (code de sortie 2, rien n'est modifié) quand la variable est absente ou vide, quand la connexion échoue, quand la session n'est pas celle d'un superutilisateur, ou quand la base ne s'appelle pas `tracechain_test`. `tamper.py` falsifie une ligne : ne le pointez jamais vers une base qui compte. Les scripts transmettent les réglages TLS de la connexion du superutilisateur (`sslmode`, `channel_binding`, qu'ils viennent de la chaîne, des variables `PG*` ou d'un service) à l'exécution de `verify`.

3. Lancez le faux agent. Il applique le script de schéma, crée deux rôles de connexion de démonstration avec des mots de passe aléatoires conservés uniquement en mémoire et valables une heure (`VALID UNTIL`), écrit une trace de 5 étapes (l'étape 4, `tool.executed`, échoue avec un `error_code`), puis lance `tracechain verify` :

   ```sh
   uv run python examples/fake_agent.py
   ```

   Sortie attendue (le hash diffère à chaque exécution). Les lignes `seq=` sont affichées par le script ; la dernière ligne est la sortie de `tracechain verify`, transmise telle quelle (un objet JSON, voir [`tracechain verify`](#tracechain-verify)) :

   ```text
   seq=1 action=request.received status=ok
   seq=2 action=tool.requested status=ok
   seq=3 action=tool.allowed status=ok
   seq=4 action=tool.executed status=error
   seq=5 action=response.sent status=ok
   {"result":"ok","entries":5,"last_seq":5,"last_entry_hash":"sha256:<64 hexadecimal digits>"}
   ```

   Relancé, il ajoute une deuxième trace (`seq` 6 à 10) : le journal est en ajout seul, rien n'est réinitialisé.

4. Falsifiez le journal. En tant que superutilisateur, `tamper.py` désactive les déclencheurs de protection, passe la dernière entrée `tool.executed` en échec à `status = 'ok'` sans `error_code` (l'échec est masqué, la ligne reste valide au regard des règles des champs), réactive les déclencheurs, puis lance `verify` :

   ```sh
   uv run python examples/tamper.py
   ```

   Sortie attendue, après une exécution de `fake_agent.py` :

   ```text
   tampered seq=4: status error -> ok
   {"result":"anomaly","type":"HASH_MISMATCH","seq":4,"expected":"sha256:<recomputed hash>","found":"sha256:<stored hash>"}
   ```

Codes de sortie des deux scripts : le code de sortie de `tracechain verify` (0 valide, 1 anomalie), ou 2 pour une erreur du script ou de `verify`. Une erreur du script lui-même est une ligne sur stderr, `ERROR <step>: <reason>` ; une erreur de `verify` est son objet JSON d'erreur, transmis tel quel. Pour repartir d'une base vide : `docker compose -f deploy/docker-compose.yml down`, puis `up -d postgres` (aucun volume nommé, voir `deploy/docker-compose.yml`).

## Utiliser tracechain dans un projet

### 1. Créer le stockage

Exécutez le script de schéma une fois par base de données, en tant que superutilisateur, en vous arrêtant à la première erreur :

```sh
psql "service=<your service>" -v ON_ERROR_STOP=1 -f packages/tracechain/src/jalonia/tracechain/sql/schema_v1.sql
```

Sans `-v ON_ERROR_STOP=1`, psql continue après une erreur et sort quand même avec le code 0 : un échec signalé comme un succès. Le même texte est renvoyé par `tracechain.schema_sql()`. Le script s'exécute dans une seule transaction et peut être rejoué (un rejeu restaure les déclencheurs et les privilèges). Il crée la table `tracechain.tracechain_entries` et trois rôles sans connexion et sans mot de passe : `tracechain_owner` (propriétaire des objets), `tracechain_writer` (INSERT et SELECT), `tracechain_reader` (SELECT). Des déclencheurs refusent UPDATE, DELETE et TRUNCATE à tous les rôles, superutilisateur compris. Il refuse de s'exécuter (SQLSTATE `TC002`, rien n'est modifié) quand il n'est pas lancé par un superutilisateur ou quand l'état existant n'est pas celui attendu.

### 2. Créer les rôles de connexion, à part

Le script ne contient aucun mot de passe. Créez un rôle de connexion pour l'application qui écrit et un pour `verify`, chacun membre d'un seul rôle, par exemple dans psql :

```sql
CREATE ROLE app_writer LOGIN;
GRANT tracechain_writer TO app_writer;
CREATE ROLE app_verifier LOGIN;
GRANT tracechain_reader TO app_verifier;
\password app_writer
\password app_verifier
```

`\password` n'envoie qu'un vérificateur chiffré : le mot de passe n'apparaît donc jamais dans une instruction ni dans le journal du serveur. N'accordez jamais `tracechain_owner` à un rôle de connexion, ne faites jamais du rôle de connexion du vérificateur un membre de `tracechain_writer` ou d'un rôle qui a plus que SELECT sur la table : `verify` le signale ou le refuse.

### 3. Ajouter des entrées

```python
import os
import secrets

from jalonia import tracechain

journal = tracechain.Journal(os.environ["APP_TRACECHAIN_DSN"])  # the writer login
entry = journal.append(
    trace_id=secrets.token_hex(16),
    span_id=secrets.token_hex(8),
    parent_span_id=None,
    actor="agent:support",
    action="tool.executed",
    status="error",
    error_code="TOOL_TIMEOUT",
    duration_ms=1200,
    attrs={"tool": "crm.lookup", "step": 4},
)
print(entry.seq, entry.entry_hash)
```

`Journal(conninfo, *, connect_timeout_s=10, lock_timeout_ms=10_000)` prend une chaîne de connexion libpq ou une URI. Chaque `append` ouvre une nouvelle connexion, prend un verrou consultatif exclusif, lit la dernière entrée, insère la nouvelle et valide, en une seule transaction : plusieurs processus peuvent ainsi écrire en même temps sans trou ni bifurcation. Un journal par base de données (clé de verrou fixe). La bibliothèque calcule `format_version`, `seq`, `ts`, `prev_hash` et `entry_hash`, et renvoie l'`Entry` telle qu'elle a été écrite.

Règles des champs (format 1). Les types sont exacts : `True` est refusé là où un entier est attendu, et inversement.

| Champ | Règle |
| --- | --- |
| `trace_id` | 32 caractères hexadécimaux minuscules, pas tous à zéro |
| `span_id` | 16 caractères hexadécimaux minuscules, pas tous à zéro |
| `parent_span_id` | Comme `span_id`, ou `None` pour la première étape d'une trace |
| `actor` | `type:identifier`, par exemple `agent:support` ou `user:U-0042` : type `[a-z][a-z0-9_-]{0,31}`, identifiant `[A-Za-z0-9._-]{1,64}`. Un pseudonyme, jamais un nom |
| `action` | L'une des 21 actions de `tracechain.ACTIONS` (par exemple `request.received`, `tool.requested`, `tool.allowed`, `tool.executed`, `response.sent`) |
| `status` | `ok`, `error` ou `denied` |
| `error_code` | `[A-Z0-9_]{1,64}` ; obligatoire quand `status` vaut `error` ou `denied`, refusé quand il vaut `ok` |
| `duration_ms` | Entier de 0 à 2^53 - 1, ou `None` |
| `attrs` | Clés `tool`, `step`, `count`, `reason_code` uniquement ; valeurs : un entier compris dans +-(2^53 - 1), un booléen, ou un texte `[a-z0-9._-]{1,64}`. `None` signifie aucun attribut |

Erreurs. Rien n'est filtré ni corrigé en silence.

| Exception | Quand | Écrit |
| --- | --- | --- |
| `EntryValidationError` (une `ValueError`), attributs `field` et `rule` | Un champ enfreint une règle ; levée avant l'ouverture de toute connexion | Rien |
| `JournalError`, attributs `step` (`connect`, `configure`, `lock`, `read_last`, `build`, `insert`, `commit`) et `detail` | La base de données est indisponible, l'attente du verrou dépasse `lock_timeout_ms`, la dernière ligne est mal formée, la ligne n'est pas écrite | Rien |
| `AppendOutcomeUnknownError` (une `JournalError`, étape `commit`) | Le `COMMIT` a échoué | Inconnu : l'entrée a pu être écrite ou non. Il n'y a pas de nouvelle tentative automatique ; une nouvelle tentative peut enregistrer l'action deux fois (la chaîne reste valide) |
| `TypeError`, `ValueError` | `Journal` construit avec un conninfo qui n'est pas une `str`, ou un délai qui n'est pas un `int` de 1 à 2 147 483 647 | Rien |

Aucun message d'exception ne contient jamais la chaîne de connexion, le texte du pilote ou la valeur d'un champ. Les cadres de la trace d'appel, eux, contiennent cette valeur : une valeur refusée reste dans les variables locales des cadres (le cadre de l'appelant la contient déjà). Un outil qui capture les variables locales la recopie dans son rapport : un SDK de suivi d'erreurs avec la capture des variables locales activée, `capture_locals=True` du module `traceback`, `pytest -l`. Désactivez cette capture autour de `append`.

## `tracechain verify`

```sh
export TRACECHAIN_DSN="service=<your verifier service>"
uv run tracechain verify
```

- La chaîne de connexion est lue uniquement dans la variable d'environnement `TRACECHAIN_DSN` ; il n'y a pas d'option `--dsn`, car un argument de ligne de commande est visible par tous les utilisateurs de la machine. Placez le mot de passe dans `~/.pgpass` ou utilisez `service=` (`pg_service.conf`), jamais dans la chaîne elle-même.
- Utilisez le rôle de connexion du vérificateur, membre de `tracechain_reader` uniquement. Une session de superutilisateur, ou un rôle de connexion qui détient ou peut atteindre un privilège autre que SELECT sur la table, est refusé (code de sortie 2).
- Contre un attaquant actif sur le réseau, `verify` ne vaut que ce que vaut la connexion : utilisez `sslmode=verify-full` et `channel_binding=require` (dans le service ou dans la chaîne).
- `verify` contrôle d'abord les protections dans le catalogue PostgreSQL (déclencheurs présents avec leur définition exacte et toujours actifs, privilèges des rôles d'écriture et de lecture, fonction du déclencheur, propriétaires, sécurité au niveau des lignes, règles, autres déclencheurs, appartenances aux rôles), puis lit chaque entrée dans l'ordre de `seq` et vérifie, pour chacune : `format_version` connu, `seq` = précédent + 1, `prev_hash` = `entry_hash` précédent, `entry_hash` recalculé = celui qui est stocké. Il s'arrête à la première anomalie.

Sortie (D109) : une ligne, un objet JSON, puis le code de sortie. Les résultats `ok` et `anomaly` vont sur stdout, `error` sur stderr ; les codes de sortie sont 0, 1 et 2 comme ci-dessous. Les clés viennent toujours dans l'ordre indiqué ; les entiers sont des nombres JSON, une valeur absente vaut `null`, tout le reste est du texte. La ligne est écrite par `json.dumps` avec `ensure_ascii=True` : tout caractère hors de l'ASCII imprimable (caractères de contrôle, non-ASCII) est écrit sous forme d'échappement comme `\u001b`, et `"` et `\` sont échappés : la ligne est en ASCII imprimable et une valeur ne peut jamais être lue comme une autre clé.

| Résultat | Flux | Ligne | Code de sortie |
| --- | --- | --- | --- |
| Journal valide | stdout | `{"result":"ok","entries":<n>,"last_seq":<seq>,"last_entry_hash":"<hash>"}` | 0 |
| Journal vide | stdout | `{"result":"ok","entries":0,"last_seq":null,"last_entry_hash":null}` | 0 |
| Anomalie | stdout | `{"result":"anomaly","type":"<type>","seq":<seq or null>,"expected":"<e>","found":"<f>"}` | 1 |
| Erreur d'exécution | stderr | `{"result":"error","step":"<step>","reason":"<reason>"}` | 2 |

Types d'anomalie : `PROTECTION_MISSING`, `UNKNOWN_FORMAT`, `SEQ_GAP`, `BROKEN_LINK`, `HASH_MISMATCH`. Seuls des entiers, des hashs et des descriptions fixes sont affichés, jamais la valeur d'un champ. Une anomalie `PROTECTION_MISSING` a un `seq` à `null` ; ses `expected` et `found` sont du texte en JSON, une description de la protection qui peut contenir des espaces et des virgules, par exemple avec le déclencheur de mise à jour désactivé (une seule ligne) :

```text
{"result":"anomaly","type":"PROTECTION_MISSING","seq":null,"expected":"trigger tracechain_entries_no_update: tgtype 18, columns 0, WHEN no, internal no, arguments 0, function tracechain.tracechain_refuse_change(), mode A","found":"tgtype 18, columns 0, WHEN no, internal no, arguments 0, function tracechain.tracechain_refuse_change(), mode D"}
```

Lisez-la avec n'importe quel analyseur JSON (en Python, `json.loads`). Étapes d'erreur : `arguments`, `environment`, `connect`, `configure`, `protections`, `role_check`, `read_chain`, `result`, `unexpected`. Le code de sortie 0 signifie un journal valide et rien d'autre : une erreur d'usage, une variable absente, une sortie impossible à écrire ou toute erreur imprévue donne le code 2. Il n'y a pas de `--help`.

Le contrôle des protections vaut au moment où `verify` s'exécute : une protection désactivée puis rétablie entre-temps ne laisse aucune trace (les valeurs modifiées cassent tout de même la chaîne). Lancez `verify` régulièrement et conservez sa sortie. Voir le [modèle de menaces](threat-model.md) pour tout ce que la V1 détecte et ne détecte pas.

## Versions testées

Python 3.14 et PostgreSQL 18 (`postgres:18.7-trixie`), en CI sous Linux ; les tests qui ont besoin d'une base de données ne s'exécutent que sous Linux, les autres sous Linux et macOS. Les décisions autorisent Python 3.12 et PostgreSQL 16 ou ultérieur, mais la CI n'exécute ni l'un ni l'autre, et les paquets exigent actuellement Python 3.14.

## Développement

| Objet | Commande |
| --- | --- |
| Lint | `uv run ruff check .` |
| Contrôle du formatage | `uv run ruff format --check .` |
| Contrôle des types | `uv run mypy --strict -p jalonia.tracechain` (la CI lance aussi `uv run mypy --strict scripts` et `uv run mypy --strict examples`) |
| Tests (rapides) | `uv run pytest -m "not slow"` |
| Tests (lents : concurrence, arrêts forcés, redémarrages, 100 000 entrées) | `uv run pytest -m slow` |
| Audit des dépendances | pip-audit installé avec `--require-hashes` depuis `.github/requirements/pip-audit.txt`, exécuté sur les exigences exportées de `uv.lock` (voir le job `audit` de `.github/workflows/ci.yml`) |
| Contrôle des licences | `uv run python scripts/check_licences.py` |
| Base de données de test | `docker compose -f deploy/docker-compose.yml up -d postgres` ; les tests lisent `TRACECHAIN_TEST_DSN` (voir `deploy/.env.example`) |

Les tests de base de données suppriment le schéma `tracechain` et tous les rôles `tracechain_*` du cluster : `TRACECHAIN_TEST_DSN` doit désigner une base jetable nommée `tracechain_test`.

## Documents

- [Modèle de menaces](threat-model.md) : ce que chaque attaquant peut faire, ce que `verify` détecte et ce qu'il ne détecte pas.
- [Conformité](compliance.md) : ce que tracechain V1 apporte au regard du règlement européen sur l'IA et du RGPD, et ce qui reste à la charge de l'organisation.
- [Documentation en français](.).
- [Contrat de tracechain V1](../specs/tracechain/contract-v1.md), [décisions techniques](../technical-decisions.md) (en français), [idées reportées](../deferred.md).
