> Traduction française de [DESIGN.md](../DESIGN.md). En cas de divergence, la version anglaise fait foi.

# Jalonia - DESIGN

Principes d'architecture, ordre de construction, conventions de nommage et de langue, et ce qui est repoussé. C'est un document de principes : il décrit la cible à long terme. La phase en cours est tracechain V1 seulement (D58) ; son contrat (`docs/specs/tracechain/contract-v1.md`) prime sur ce document pour la V1 (D61).

**Sources.** `Dnn` et `Pnn` renvoient à `docs/technical-decisions.md`. « Vision §N » désigne le document de vision du projet, conservé hors du dépôt. Ce qu'aucune source ne tranche est marqué **TO VALIDATE**.

## Principes d'architecture

### Des briques indépendantes

- Un seul dépôt ; chaque brique est un paquet dans `packages/<brique>/`, installable seul, dans l'espace de noms `jalonia` (`from jalonia import tracechain`) et publié sous le nom `jalonia-<brique>` (D68, D90).
- Chaque brique fonctionne seule, au besoin en mode dégradé, pour que chaque organisation prenne la combinaison adaptée à son risque (D28). Seul token-broker exige une autre brique : tool-guard (vision §6).
- Aucune brique ne croit une autre sur parole : l'identité est vérifiée par token-broker, la validation humaine est recueillie par token-broker, les autorisations sont vérifiées par l'outil (vision §3).
- Refus par défaut : ce qui n'est pas explicitement permis est interdit (vision §3).
- Chaque brique signe ses propres balises ; tracechain les transmet et ne peut en inventer aucune (D63, repoussée en V2).

Dépendances entre briques (vision §6, D43) :

| Brique | Ne peut pas fonctionner sans | Fonctionne sans, en mode dégradé | Totalement indépendante de |
| --- | --- | --- | --- |
| tracechain | Rien (seulement PostgreSQL) | - | Toutes les autres briques |
| pseudonymizer | Rien | tracechain : pas de preuve du masquage, pas d'encadré des refus | tool-guard, token-broker, egress-guard |
| egress-guard | Rien (il partage les détecteurs de pseudonymizer sous forme de bibliothèque, pas le service) | tracechain : blocage sans preuve | pseudonymizer (service), tool-guard, token-broker |
| tool-guard | Une source d'identité (SSO ou émetteur local) | tracechain : plus de vérification synchrone ni de rapprochement ; token-broker : outils avec accès fixes | pseudonymizer, egress-guard |
| token-broker | tool-guard, la source d'identité | tracechain : plus de vérification synchrone | pseudonymizer, egress-guard |
| tool-kit | Rien | token-broker : plus de vérification des jetons ; tracechain : plus de vérification synchrone | - |
| entry-kit | Une source d'identité | pseudonymizer : à proscrire sans lui dès qu'il y a des données personnelles ; tracechain : pas de `request.received` | - |

Les deux chaînes de dépendance : token-broker, puis tool-guard, puis la source d'identité ; et une action sensible exige tracechain, tool-guard et token-broker ensemble, pour qu'un attaquant doive compromettre deux briques indépendantes (vision §6).

### Le parcours d'une demande

1. L'utilisateur écrit dans un canal construit avec entry-kit, qui prouve son identité par un jeton signé. Un `trace_id` est créé.
2. pseudonymizer remplace les données personnelles par des jetons ; la correspondance reste dans sa mémoire, jamais sur disque.
3. L'agent travaille sur le texte masqué.
4. Chaque appel au modèle passe par egress-guard, qui bloque l'envoi s'il détecte encore une donnée personnelle.
5. Chaque appel d'outil passe par tool-guard : outil autorisé pour ce rôle, paramètres valides, session non marquée.
6. token-broker vérifie lui-même l'identité, recueille la validation humaine si l'action l'exige, puis émet une clé de 5 minutes pour cette seule action.
7. L'outil, construit avec tool-kit, vérifie la clé, applique ses limites dures et, pour une action sensible, vérifie auprès de tracechain que tool-guard et token-broker l'ont autorisée.
8. La réponse revient par pseudonymizer, qui restaure les valeurs et ajoute un encadré construit depuis le journal (pas par l'agent) qui liste les actions refusées et la référence de trace.

Source : vision §3. Les étapes 6 à 8 dépendent de décisions repoussées en V2 (D35, D63).

### Une politique configurable par fichier

- La politique d'une organisation est un fichier YAML versionné ; la version de politique appliquée est inscrite dans chaque balise (D32).
- Ce que fixe la politique : les trois catégories d'actions et leurs règles (D29), le mode de marquage de session `block` ou `warn` (D30), le délai d'une action destructrice différée et qui est sollicité pour la valider (D34, D39), les autorités d'horodatage et leur fréquence (D36).
- La politique YAML elle-même se construit avec tool-guard (D72 : point 0.8 reporté à tool-guard). tracechain V1 n'a ni fichier de politique ni champ `policy_version` (contrat V1, périmètre exclu).

### Le moins d'outils possible à installer et à maintenir

- PostgreSQL est le seul service tiers obligatoire ; Jaeger et Caddy sont optionnels ; Ollama ne sert qu'aux stress tests (D23, D62).
- Le moins de dépendances possible, aucune dépendance GPL ni AGPL (D64) ; la LGPL est acceptée pour une bibliothèque utilisée sans modification (D86) ; les licences autorisées sont listées dans D93.
- Outils stables uniquement, aucune fonction en preview ou expérimentale (D91).

### Des standards plutôt que des formats maison

- **Presidio** détecte et remplace les données personnelles dans pseudonymizer, utilisé localement comme bibliothèque (D11).
- **OpenTelemetry** structure les traces (D12). D12 reste active, mais OpenTelemetry n'est pas dans le contrat de tracechain V1 ; le format 1 garde seulement `trace_id` et `span_id` au format W3C Trace Context, compatible avec OpenTelemetry pour plus tard (contrat V1, B1).
- JSON canonique RFC 8785 et SHA-256 pour la chaîne de hash (contrat V1, B2) ; RFC 3161 pour l'horodatage (D36, V2).

**TO VALIDATE** : la vision cite aussi MCP pour les outils, JWT pour les clés, et Pydantic, FastAPI, PyJWT, cryptography, Faker comme bibliothèques (vision §7). Aucune n'a encore de décision ; chacune demandera l'accord de Victor comme dépendance (CLAUDE.md).

## Ordre de construction

tracechain, pseudonymizer, egress-guard (il réutilise les détecteurs de pseudonymizer), MCP et tool-kit, tool-guard, token-broker (D31). tracechain vient en premier parce qu'elle ne dépend de rien et observe tout le reste ; token-broker n'a de sens qu'avec tool-guard.

tracechain V1 (D58) est la phase en cours. La place de chaque V2 dans la feuille de route se décide à la reprise de Jalonia (D70).

## Conventions de nommage et de langue

- Les noms des briques sont en anglais partout, documentation française comprise : tracechain, pseudonymizer, egress-guard, tool-guard, token-broker, tool-kit, entry-kit (D25, D27, D42, D47).
- Nom du projet : Jalonia (D52) ; paquets publiés sous le nom `jalonia-<brique>` (D68).
- Langage : Python (D15).
- Code, identifiants, commentaires, README, specs et `docs/` : en anglais. Traduction française dans `docs/fr/`, même nom de fichier (D16, CLAUDE.md). Exception : `docs/technical-decisions.md` reste en français (D99).
- Messages de commit en anglais, Conventional Commits, sur une ligne (D83).
- Aucun tiret cadratin, nulle part (D44).

## Repoussé en V2

« V2 » signifie après tracechain V1 (D70).

| Repoussé | Décision |
| --- | --- |
| Double validation (« quatre yeux ») : le champ est prévu dans la configuration, pas implémenté en v1 ; une seule personne valide | D40 |
| Signature des balises par chaque brique | D63 |
| Horodatage RFC 3161, certificat et statut de l'autorité conservés avec chaque reçu | D36, D41 |
| Vérification synchrone par tracechain avant les actions sensibles, mode de panne par catégorie | D35 |
| Réplication vers un stockage en écriture seule hors de la machine | D50 |
| Rétention par plages de `seq` scellées | D89 |
| TLS mutuel entre briques | Vision §4 (aucune décision : **TO VALIDATE**) |

Les autres idées repoussées sont listées dans `docs/deferred.md`.
