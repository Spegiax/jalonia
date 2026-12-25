> Traduction française de [PRODUCT.md](../PRODUCT.md). En cas de divergence, la version anglaise fait foi.

# Jalonia - PRODUCT

À quoi sert Jalonia, pour qui, et ce que Jalonia ne fait pas. C'est un document de principes : il décrit la cible à long terme. Ce qui se construit maintenant est fixé par la phase en cours (tracechain V1 seulement, D58) et par les specs de `docs/specs/`.

**Sources.** `Dnn` et `Pnn` renvoient à `docs/technical-decisions.md`. « Vision » désigne le document de vision du projet, conservé hors du dépôt ; ses sections sont citées « vision §N ». Ce qu'aucune source ne tranche est marqué **TO VALIDATE**.

## Le problème

Une organisation qui déploie un agent d'IA fait face à quatre menaces (vision §6) :

| Menace | Brique qui y répond |
| --- | --- |
| Données personnelles envoyées au fournisseur d'IA | pseudonymizer, puis egress-guard |
| Une IA manipulée qui agit sur les systèmes | tool-guard (avec tool-kit pour les limites dures) |
| Accès permanents volés | token-broker |
| Impossible de prouver ce qui s'est passé | tracechain |

L'agent lui-même est considéré comme non fiable : il ne voit jamais de vraie valeur personnelle, et ses deux seules sorties réseau, vers le modèle et vers les outils, passent chacune par une brique de contrôle (vision §3).

## Pour qui

Les organisations qui utilisent un système d'IA dans leur propre activité, que l'AI Act appelle « déployeurs » (vision §9). Jalonia est générique : il n'est construit pour aucune organisation précise et ne tourne que sur des données fictives (D74, vision §1).

## Ce que fait Jalonia

Jalonia est un seul système cohérent fait de briques qui s'emboîtent, pas une collection de démos (D02). Cinq briques défensives indépendantes et deux bibliothèques communes (vision §1, D25, D27, D42, D47) :

| Nom | Nature | Rôle |
| --- | --- | --- |
| tracechain | brique | Journal de traçabilité vérifiable : enregistre ce que fait l'agent, étape par étape, jamais le contenu (D04) |
| pseudonymizer | brique | Remplace les données personnelles par des jetons avant que l'agent ne voie le texte, et les restaure au retour (D11) |
| egress-guard | brique | Contrôle tout ce qui part vers le modèle d'IA ; seconde ligne derrière pseudonymizer (D27) |
| tool-guard | brique | Contrôle chaque appel d'outil : autorisé pour ce rôle, paramètres valides, session non marquée (D29, D30) |
| token-broker | brique | Émet des clés courtes à usage unique, une par action, après sa propre vérification d'identité et, pour une action sensible, une validation humaine (D39) |
| tool-kit | bibliothèque | Construit des outils protégés : le cœur protecteur, des adaptateurs génériques et un fichier de configuration par système (D42) |
| entry-kit | bibliothèque | Construit les entrées utilisateur (une page web en v1, un bot plus tard) : authentifie l'utilisateur, ouvre la trace (D47) |

## Combiner les briques selon le niveau de risque

Chaque organisation prend la combinaison qui correspond à son risque (D28). Une brique qui répond à une menace que l'organisation n'a pas n'est pas nécessaire. Une seule brique en exige vraiment une autre : token-broker n'a pas de sens sans tool-guard (vision §6).

La règle pour tool-guard : pas d'action sur un système, pas de tool-guard ; une seule action (envoyer un mail, déposer un fichier), et il le faut (vision §6).

Exemples fictifs (vision §6) :

| Organisation (fictive) | Usage de l'IA | tracechain | pseudonymizer | egress-guard | tool-guard | token-broker |
| --- | --- | --- | --- | --- | --- | --- |
| Cabinet comptable, 12 personnes | Rédaction seule, sans action sur les systèmes | Oui | Oui | Oui | - | - |
| Distributeur BtoB, 90 personnes | Agent sur l'ERP et la messagerie | Oui | Oui | Oui | Oui | Oui |
| Banque régionale | Back-office, dossiers, virements | Oui, haute disponibilité | Oui | Oui | Oui | Oui, avec mTLS |
| Clinique | Secrétariat médical, planning | Oui, mode dégradé pour l'urgent | Oui | Oui | Oui | Oui |
| E-commerce à fort volume | Service client, remboursements | Oui, plusieurs chaînes | Oui | Oui | Oui | Oui |
| Éditeur de logiciels | Agents qui codent et déploient | Oui | - | Optionnel | Oui | Oui |

La haute disponibilité, les chaînes multiples et le mTLS sont hors de tracechain V1 (vision §4, §16).

## Un système sans API reste en lecture seule ou est écarté

Jalonia n'agit sur un système métier qu'à travers une API. Un système sans API est soit branché en lecture seule, soit écarté : pas d'automatisation d'écran fragile (D33). Dès que l'IA écrit ou supprime, l'outil doit être construit avec tool-kit ; un serveur d'outils fourni par l'éditeur du logiciel est acceptable en lecture seule, derrière tool-guard (D38).

## Indépendant du fournisseur d'IA

Aucune brique ne dépend d'un fournisseur d'IA précis (D26). Claude, OpenAI ou un modèle local doivent pouvoir s'y brancher (vision §1). egress-guard parle l'API Anthropic et les API compatibles OpenAI ; les outils passent par MCP (vision §3).

## Conformité à l'AI Act dès la conception

Jalonia est construit au niveau de l'article 12 de l'AI Act (tenue des journaux) dès le départ : une obligation pour les usages à haut risque, une bonne pratique pour les autres (D37). Il suit aussi la protection des données dès la conception du RGPD : aucune donnée personnelle dans le journal, même sous forme de hash (D73).

Jalonia ne rend pas à lui seul une organisation conforme : il couvre la partie technique de ses obligations et la rend prouvable. La gouvernance, les contrats, la formation et les analyses d'impact restent à la charge de l'organisation (vision §9). La partie tracechain est détaillée dans `docs/compliance.md`.

**TO VALIDATE** : les dates d'application de l'AI Act et le détail des obligations par article figurent dans la vision (§9) mais doivent être vérifiés sur le droit en vigueur avant d'être écrits dans le dépôt. Ils sont volontairement absents de ce document.

## Ce que Jalonia ne fait pas

- Il n'est lié à aucun fournisseur d'IA (D26).
- Ce n'est pas de la recherche sur les modèles eux-mêmes (vision §1).
- Il ne couvre pas les applications web d'IA utilisées directement dans un navigateur (chatgpt.com, claude.ai) : leur trafic n'est pas une API publique. Un guide de gouvernance est une option après la v1.0 (vision §3, P05).
- Il n'intercepte pas le trafic des salariés (P05, vision §23).
- Il ne rend pas une organisation conforme à lui seul (vision §9).
- Il ne promet pas qu'une injection de prompt est toujours détectée : la défense repose sur ce que l'agent a le droit de faire, pas sur la détection (vision §4).
- Il n'utilise aucune donnée réelle, à aucune étape (D74).

**TO VALIDATE** : P05 (canal v1 et périmètre des usages) est encore ouvert ; les deux lignes ci-dessus qui le citent viennent de la vision, pas d'une décision.

## État

Seule tracechain V1 est en construction (D58). Les autres briques n'ont ni spec ni code. Les idées hors de la phase en cours vont dans `docs/deferred.md`.
