> Traduction française de [threat-model.md](../threat-model.md). En cas de divergence, la version anglaise fait foi.

# Modèle de menaces

Jalonia part du principe que toute brique peut être compromise : aucune brique n'en croit une autre sur parole. Ce document contient une section par brique, ajoutée avec cette brique. Seule tracechain V1 existe aujourd'hui ; le modèle à long terme des cinq briques figure dans la vision du projet et n'est pas repris ici.

## tracechain V1

Références : contrat `docs/specs/tracechain/contract-v1.md` (B5 à B9, cas de test TC-01 à TC-33), décisions dans `docs/technical-decisions.md` (Dnn). Chaque « détecté » ci-dessous nomme le cas de test qui le prouve, ou indique qu'aucun test dédié n'existe ; les tests s'exécutent contre un vrai PostgreSQL.

### Ce que la V1 prouve, et sa limite (B9)

La V1 prouve une chose : une ligne modifiée dans la base de données est détectée par `tracechain verify` (TC-13 à TC-16, TC-24, TC-25).

Sans signature ni ancrage externe, la V1 ne détecte pas :

- la suppression des dernières entrées (TC-20 le documente et doit rester au vert) ;
- la réécriture complète de la chaîne par quelqu'un qui recalcule chaque hash, par exemple un administrateur de base de données. Il en va de même pour la réécriture de toutes les entrées à partir d'un `seq` donné jusqu'à la fin, et pour une table supprimée puis recréée par le script de schéma, ce qui donne un journal vide, valide.

Le `entry_hash` affiché par `verify` permet à un utilisateur de noter à la main un point de référence hors de la base de données (voir Recommandations). La V1 n'a aucune autre défense contre ces cas (D77).

### Actifs

| Actif | Protégé par |
| --- | --- |
| Intégrité des entrées stockées : aucune entrée modifiée, retirée ou insérée avant la dernière sans que cela soit détecté, sauf si chaque hash suivant est recalculé (B9) | Chaîne de hashs (B2), déclencheurs d'ajout seul et rôles (B6), `verify` (B7) |
| Ordre et continuité de la chaîne : aucun trou, aucune bifurcation en cas d'écritures concurrentes | Verrou consultatif à chaque ajout, clé primaire sur `seq`, `entry_hash` unique (B5, B6 ; TC-08, TC-28, TC-29, TC-31) |
| Absence de contenu et de valeurs personnelles dans le journal | Format 1 : listes fermées, liste d'autorisation pour `attrs`, texte limité à des identifiants, forme de `actor` (B1, B3, B4, D73, D87 ; TC-03 à TC-06, TC-26). De bout en bout : après qu'un agent fictif a tenu un prompt contenant un nom, un email, un IBAN et une phrase libre, aucune colonne stockée ni aucune sortie de `verify` ne contient ce prompt, un fragment de plus de 3 caractères ou leur SHA-256, SHA-1 ou MD5, entier ou tronqué à 16 caractères hexadécimaux, ni l'hexadécimal ou le base64 de la valeur en clair (D111, D112, TC-34). L'agent ne transmet jamais le prompt à la bibliothèque : TC-34 détecte les copies accidentelles, pas un appelant qui écrit une donnée personnelle dans un champ (B4), ni un encodage volontaire (autre algorithme de hash, hash avec sel, valeur inversée ou découpée) ; voir `docs/deferred.md` |
| Secrets : chaînes de connexion et mots de passe | Jamais dans une erreur, une ligne de journal technique ou une sortie (règle 7) ; `TRACECHAIN_DSN` lue dans l'environnement uniquement (D106) |

Ce que la V1 ne protège pas : la confidentialité du journal (tout rôle qui peut le lire voit les actions, les horodatages et les pseudonymes `actor`), sa disponibilité, et la complétude de ce qui est enregistré.

### Rôles et frontières de confiance

| Rôle | Peut | Confiance accordée |
| --- | --- | --- |
| Rôle de connexion d'écriture (membre de `tracechain_writer`) | INSERT et SELECT sur la table ; UPDATE, DELETE et TRUNCATE refusés (TC-09) | Aucune : il peut écrire de fausses entrées (ci-dessous) |
| Rôle de connexion de lecture (membre de `tracechain_reader`), utilisé par `verify` | SELECT seulement ; INSERT refusé (TC-10) | Aucune : `verify` refuse une session qui a plus que SELECT (code de sortie 2) |
| `tracechain_owner` (sans connexion) | Propriétaire du schéma, de la table et de la fonction du déclencheur ; refusé par les déclencheurs comme tout le monde (TC-09) mais peut les désactiver | Doit rester sans connexion et sans membre ; `verify` signale le contraire (TC-33) |
| Superutilisateur, administrateur de base de données | Tout, y compris désactiver les déclencheurs, réécrire la chaîne, présenter une autre table | Pas de confiance : c'est la limite B9 |
| Réseau entre l'application ou `verify` et PostgreSQL | Lire et modifier le trafic s'il n'est pas protégé | Pas de confiance : utilisez TLS (ci-dessous) |
| Hôte qui exécute `verify` | Exécute le code de `verify` et détient `TRACECHAIN_DSN` | De confiance : un hôte compromis peut faire afficher n'importe quoi à `verify` |
| Serveur PostgreSQL | Répond à toutes les requêtes de `verify` | De confiance : `verify` y lit le catalogue et les lignes |

Frontières de confiance : de l'appelant de `Journal.append` (un agent ou une application, éventuellement compromis) à la bibliothèque ; de la bibliothèque à la base de données ; de la base de données à `verify` ; de `verify` à la personne qui lit sa sortie.

### Attaquants

#### A1. Rédacteur compromis (l'agent, l'application, ou quiconque dispose du rôle de connexion d'écriture)

| Peut faire | Détecté par `verify` | Non détecté |
| --- | --- | --- |
| Envoyer des champs invalides par `Journal.append` | Inutile : refusés avant toute connexion, rien n'est écrit (TC-03 à TC-06, TC-11, TC-26) | - |
| UPDATE, DELETE ou TRUNCATE sur une ligne | Inutile : refusés par les déclencheurs et les privilèges (TC-09) | - |
| Ajouter des entrées bien formées mais fausses, par `Journal` ou par un INSERT direct avec des hashs qu'il calcule lui-même | - | Non détecté : les entrées ne sont pas authentifiées, il n'y a pas de signature en V1 (D58, D63). Tout membre du rôle d'écriture peut enregistrer une action qui n'a jamais eu lieu, ou sous un autre `actor` |
| Faire un INSERT direct, sans la bibliothèque : une action hors liste, un texte libre dans `attrs`, n'importe quelle valeur, avec une chaîne cohérente | - | Non détecté : `verify` contrôle les quatre points de B7 seulement, pas les règles des champs du format 1 (B1, B3, B4) sur chaque ligne (revue s04 V6, D110 ; dans `docs/deferred.md`) |
| Insérer une ligne dont le `seq`, le `prev_hash` ou le `entry_hash` ne prolonge pas la chaîne | Par le contrôle de chaîne de B7, en `SEQ_GAP`, `BROKEN_LINK` ou `HASH_MISMATCH` (les règles de TC-13 à TC-16 ; aucun test dédié pour une ligne insérée par le rédacteur). Une ligne à `seq` 2^53 - 1 ou avec un `entry_hash` mal formé fait aussi échouer tous les ajouts suivants à l'étape `build` : un déni de service bruyant | - |
| Cesser d'écrire, ou ne pas enregistrer certaines actions | - | Non détecté : il n'y a pas de mode de défaillance (arrêt ou mise en file locale) en V1 (D35). Le journal ne prouve rien sur les actions qui n'ont jamais été ajoutées |
| Prendre le verrou consultatif et le garder | - | Non détecté : les ajouts attendent, puis échouent avec une `JournalError` à l'étape `lock`. C'est un déni de service, pas une falsification. Tout rôle qui peut se connecter à la base peut prendre le même verrou (clé fixe, un journal par base, D105) |

Deux rédacteurs simultanés ne créent jamais de trou ni de bifurcation (TC-08, TC-31) ; un rédacteur tué au milieu d'un ajout n'écrit rien (TC-28).

#### A2. Administrateur de base de données : superutilisateur, propriétaire, ou quiconque peut agir en leur nom

| Peut faire | Détecté par `verify` | Non détecté |
| --- | --- | --- |
| Désactiver, supprimer ou affaiblir un déclencheur (mode `D`, `O` ou `R`, autre définition, autre fonction), accorder UPDATE, DELETE, TRUNCATE ou davantage au rôle d'écriture ou INSERT au rôle de lecture, remplacer la fonction du déclencheur, activer la sécurité au niveau des lignes, ajouter une règle ou un autre déclencheur, attacher une table parente ou enfant, donner à `tracechain_owner` une connexion ou un membre | `PROTECTION_MISSING`, code de sortie 1, même si la chaîne est intacte (TC-33), **si le changement est toujours en place quand `verify` s'exécute** | Le contrôle des protections ne vaut qu'au moment où `verify` s'exécute : « désactiver, falsifier, réactiver » ne laisse aucune trace dans les protections. Les valeurs modifiées sont tout de même détectées par la chaîne (lignes suivantes) |
| Modifier une ligne (déclencheurs contournés), n'importe quelle colonne, première ou dernière entrée comprise | Détecté et désigné (TC-13, TC-24) : `HASH_MISMATCH` à ce `seq` pour un champ de données ou `entry_hash` ; `UNKNOWN_FORMAT` à ce `seq` quand `format_version` est modifié, `SEQ_GAP` au `seq` suivant quand `seq` est modifié, `BROKEN_LINK` à ce `seq` quand `prev_hash` est modifié | - |
| Modifier une ligne et recalculer son propre hash | `BROKEN_LINK` au `seq` suivant (TC-14) | Non détecté s'il s'agit de la dernière entrée : c'est une réécriture de la fin (B9) |
| Supprimer une entrée au milieu, ou la première | `SEQ_GAP` au `seq` suivant (TC-15, TC-25) | - |
| Insérer une entrée au milieu, en décalant le `seq` suivant | `BROKEN_LINK` à la première entrée dont le lien ne correspond plus (TC-16) | - |
| Permuter le contenu de deux entrées, ou dupliquer une entrée à la fin | Détecté (TC-25) | - |
| Écrire un `format_version` inconnu | `UNKNOWN_FORMAT` (TC-17) | - |
| Supprimer les dernières entrées | - | Non détecté (TC-20, B9) |
| Réécrire toute la chaîne, ou toutes les entrées à partir d'un `seq` donné, en recalculant chaque hash | - | Non détecté (B9) |
| Supprimer la table et relancer le script de schéma | - | Non détecté : un journal vide est valide (TC-18, B9) |
| Réécrire des lignes avec `ALTER TABLE ... ALTER COLUMN ... TYPE ... USING`, qui ne déclenche pas le déclencheur UPDATE | Une valeur modifiée casse la chaîne (comme ci-dessus ; aucun test dédié pour ce chemin) | La réécriture elle-même ne laisse aucune trace dans les protections |
| Présenter une autre table à `verify`, par exemple en renommant des schémas pendant son exécution | - | Non détecté : un superutilisateur peut faire lire à `verify` n'importe quelle chaîne (classe B9, revue de sécurité s04) |
| Accorder à `PUBLIC` un privilège qui n'ajoute rien au rôle d'écriture ni au rôle de lecture, comme `GRANT SELECT ... TO PUBLIC` | - | Non signalé : tous les rôles de la base peuvent alors lire le journal (confidentialité, pas intégrité). Un privilège accordé à `PUBLIC` que le rôle d'écriture ou de lecture n'avait pas, comme TRUNCATE, est signalé comme une protection manquante |
| Modifier ce que le contrôle des protections ne couvre pas : la structure de la table (colonnes, types, clés), les privilèges de rôles autres que les trois, les déclencheurs d'événement, les appartenances de comptes de connexion autres que la session de `verify` | - | Non vérifié par `verify` en V1 (D108, `docs/deferred.md`) |

Les déclencheurs refusent UPDATE, DELETE et TRUNCATE à tous les rôles, superutilisateur et propriétaire compris (TC-09 pour le rédacteur et le propriétaire, `test_superuser_is_refused_by_the_triggers` pour un superutilisateur) : un administrateur doit les contourner délibérément. D102 dit qu'un superutilisateur ne peut les contourner qu'en les désactivant ou en les supprimant, « ce que verify détecte » : cela ne vaut que si le contournement est toujours en place au moment où `verify` s'exécute, et une réécriture de table (`ALTER COLUMN TYPE ... USING`) les contourne aussi. Dans tous les cas, une valeur modifiée est détectée par la chaîne de hashs, sauf si chaque hash suivant est recalculé (B9). Une nouvelle formulation de D102 est proposée à Victor dans `docs/specs/tracechain/s05-example-and-docs/review.md` (V9).

#### A3. Attaquant actif sur le réseau

| Peut faire | Détecté par `verify` | Non détecté |
| --- | --- | --- |
| Sans TLS, répondre aux requêtes de `verify` à la place du serveur | - | Non détecté : `verify` fait confiance au serveur (revue s04 V5) et peut afficher un résultat ok (`{"result":"ok",...}`, code de sortie 0) pour un journal qu'il n'a jamais lu. Utilisez `sslmode=verify-full` et `channel_binding=require` : en V1 ce réglage TLS est documenté, pas imposé par `verify` (D110) |
| Sans TLS, lire les ajouts, ou les modifier en transit | Un changement qui casse la chaîne est détecté au `verify` suivant (les règles de TC-13 à TC-16 ; aucun test dédié pour une modification en transit) | Non détecté : un ajout modifié avec des hashs cohérents est une fausse entrée, comme en A1 |
| Cesser de répondre au milieu d'un ajout | - | L'ajout peut rester bloqué : `Journal` ne règle que `connect_timeout` et `lock_timeout`, sans keepalive TCP ni `tcp_user_timeout` par défaut. L'appelant peut régler `keepalives` et `tcp_user_timeout` dans le conninfo. `verify` règle lui-même les keepalives, `tcp_user_timeout` et un `statement_timeout` |

L'exemple (`examples/`) transmet les réglages TLS de la connexion du superutilisateur (`sslmode`, `channel_binding`, qu'ils viennent de la chaîne, des variables `PG*` ou d'un service) à son exécution de `verify`, qui utilise donc les mêmes réglages TLS que la connexion du superutilisateur.

#### A4. Quelqu'un sur l'hôte de l'application ou de `verify`

- Une chaîne de connexion avec un mot de passe, dans `TRACECHAIN_DSN` ou dans le conninfo de `Journal`, est lisible par quiconque peut lire l'environnement du processus. Gardez le mot de passe dans `~/.pgpass` (mode `0600`) ou utilisez `service=` ; jamais sur la ligne de commande (D106).
- La bibliothèque et `verify` ne mettent jamais la chaîne de connexion, le texte du pilote ou la valeur d'un champ dans un message d'erreur ou une ligne de sortie. Les cadres de la trace d'appel, eux, contiennent cette valeur : une valeur refusée par `append` reste dans les variables locales des cadres (le cadre de l'appelant la contient déjà). Un outil qui capture les variables locales la recopie dans son rapport : un SDK de suivi d'erreurs avec la capture des variables locales activée, `capture_locals=True` du module `traceback`, `pytest -l`. Désactivez cette capture autour de `append`. Le logger `DEBUG` de psycopg journalise l'hôte, le port et le texte d'erreur de libpq : laissez-le désactivé.
- Qui contrôle l'hôte qui exécute `verify` contrôle son résultat.
- `ts` vient de l'horloge de l'hôte qui ajoute l'entrée : il est informatif et n'est jamais utilisé pour l'ordre (TC-30). Une horloge fausse donne des heures fausses, pas une chaîne cassée.

#### A5. Un appelant qui met des données personnelles dans une entrée

- Le format 1 refuse le texte libre : la liste d'autorisation de `attrs`, les valeurs limitées à des identifiants, les listes fermées d'actions et de statuts, la forme `type:identifier` de `actor` (TC-04 à TC-06, TC-26). Rien n'est filtré en silence : un champ invalide est refusé.
- La bibliothèque ne peut pas savoir qu'un identifiant est une donnée personnelle (B4) : un appelant peut toujours écrire dans `actor` ou `attrs` un identifiant qui ressemble à un nom, ou un IBAN compact dans `error_code` (`actor` et `error_code` acceptent les majuscules) ; TC-34 écrit exprès de telles valeurs pour montrer que sa recherche les trouve. La protection repose sur la liste d'autorisation, les formes imposées et la présente documentation.
- Un pseudonyme `actor` comme `user:U-0042` reste une donnée personnelle pour l'organisation qui peut réidentifier la personne (voir [conformité](compliance.md)).
- La sortie de `verify` n'affiche que des entiers, des hashs et des descriptions fixes, jamais la valeur d'un champ, et échappe les noms du catalogue en ASCII imprimable (s04 R12).

### Autres limites de la V1

- `AppendOutcomeUnknownError` : quand le `COMMIT` échoue, personne ne sait si l'entrée a été écrite. Il n'y a pas de nouvelle tentative automatique ; une nouvelle tentative de l'appelant peut enregistrer l'action deux fois. La chaîne reste valide (D104 ; la recherche de l'entrée par son hash est dans `docs/deferred.md`).
- Un journal par base de données : la clé du verrou consultatif est fixe (D105).
- Ni rétention ni purge en V1 : les entrées ne sont jamais supprimées (D85, D89).
- `verify` s'arrête à la première anomalie ; ce qui la suit n'est pas contrôlé lors de cette exécution.
- Le contrôle des protections ne signale que la première protection manquante, dans un ordre fixe.

### Recommandations à la personne qui déploie

Aucune de ces recommandations ne demande de nouveau code.

1. **Gardez un point de référence hors de la base de données.** Après chaque `verify`, notez `last_seq` et `last_entry_hash` avec la date, à un endroit que l'administrateur de la base ne peut pas modifier. Plus tard, avec le rôle de connexion de lecture, vérifiez que `SELECT entry_hash FROM tracechain.tracechain_entries WHERE seq = <noted seq>` donne le hash noté, et que `verify` sort toujours avec le code 0 et un `last_seq` au moins aussi grand. Comme chaque hash couvre le précédent, cela montre que les entrées jusqu'au `seq` noté n'ont été ni modifiées ni supprimées. Cela ne montre rien sur les entrées qui le suivent.
2. **Lancez `verify` avec un rôle de connexion de lecture dédié**, membre de `tracechain_reader` uniquement, via TLS avec `sslmode=verify-full` et `channel_binding=require`, depuis un hôte de confiance. Utilisez les mêmes réglages TLS dans le conninfo de `Journal` : sans eux, un ajout peut être lu ou modifié en transit (A3). Lancez-le régulièrement et conservez sa sortie : le contrôle des protections ne voit que ce qui est en place au moment où il s'exécute.
3. **Séparez l'administrateur de base de données des personnes et des agents dont les actions sont journalisées.** La limite B9 signifie qu'un administrateur peut réécrire le journal sans être détecté.
4. **Limitez qui peut se connecter à la base de données** : tout rôle qui se connecte peut prendre le verrou consultatif, et tout privilège accordé à `PUBLIC` permet à tous les rôles de lire le journal.
5. **Ne donnez jamais à `tracechain_owner` une connexion ou un membre**, et créez les rôles de connexion à part, chacun membre d'un seul rôle tracechain (D103).
6. **Réglez `keepalives` et `tcp_user_timeout`** dans le conninfo de `Journal` si un ajout ne doit jamais rester bloqué sur un serveur muet.
7. **Traitez explicitement `AppendOutcomeUnknownError`** : décidez, pour votre usage, ce qui est le moindre mal entre un éventuel doublon et une éventuelle entrée manquante.
