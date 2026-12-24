# Jalonia - technical-decisions.md

Journal des décisions techniques de Jalonia, en ajout seul : une décision remplacée garde sa ligne, avec son statut. Exception : tant qu'une décision n'est pas commitée dans le dépôt, elle se modifie sur place ; une fois commitée, on passe par « remplacée par ». Ce fichier est destiné au dépôt public (docs/technical-decisions.md) et remplace les ADR.

Les identifiants sont communs avec un journal privé tenu hors du dépôt : un numéro absent ici y figure.

Statuts : « active » = acté dans la vision long terme. « repoussée en V2 » = après la V1 de tracechain (D70). Le périmètre de travail actuel est fixé par D58.

## Décisions

| ID | Date | Brique | Décision | Raison | Statut |
| --- | --- | --- | --- | --- | --- |
| D02 | 2026-11-02 | Jalonia | Un seul système cohérent fait de briques qui s'emboîtent, plutôt qu'une collection de démos | Plus lisible et plus valorisable qu'une quinzaine de dépôts | active |
| D03 | 2026-11-02 | Jalonia | Cœur à 4 briques issues du post de Suraj Sharma : #12 journal, #4 masquage, #2 contrôleur d'outils, #7 clés temporaires | Projets défensifs réalistes pour ton profil | remplacée par D27 |
| D04 | 2026-11-02 | tracechain | Tracer ce que fait l'agent (une balise par étape pour remonter la piste), jamais le contenu des prompts | Savoir où ça a planté ou divergé sans stocker de données | active |
| D05 | 2026-11-02 | Jalonia | Projets orientés attaque (#1, #8, volets attaque de #3 et #5) gardés de côté pour une phase de stress tests | Tester que les garde-fous tiennent | active |
| D09 | 2026-11-02 | Juridique | Dépôt GitHub public, sans licence (tous droits réservés) | Le plus restrictif si une copie existe ; publier impose de la rigueur | active |
| D11 | 2026-11-02 | pseudonymizer | Presidio pour détecter et remplacer les données personnelles | Local, extensible, évite de coder la détection | active |
| D12 | 2026-11-02 | tracechain | OpenTelemetry pour structurer les traces | Standard reconnu plutôt qu'un format maison | active |
| D15 | 2026-11-04 | Jalonia | Langage : Python | Presidio, OpenTelemetry, MCP et outils d'attaque y sont natifs | active |
| D16 | 2026-11-04 | Jalonia | Code et README en anglais, documentation aussi en français | Lisible par tous, confortable pour toi | active |
| D18 | 2026-11-04 | Jalonia | Ordre de construction : journal, masquage, apprentissage de MCP, contrôleur, clés | Le journal observe tout le reste ; les clés n'ont de sens qu'avec le contrôleur | remplacée par D31 |
| D19 | 2026-11-04 | Workflow | Phase -1 : implémenter le workflow Claude Code (dépôt modèle réutilisable) avant tout, comme prérequis | Le workflow n'existait pas encore | remplacée par D66 |
| D20 | 2026-11-04 | Workflow | 4 agents : architecte, plan-reviewer (ajout de ta part), implémenteur, code-reviewer ; au début, mode où tu relis toi-même le plan en plus du plan-reviewer | Vérifier le plan contre la spec avant de coder | remplacée par D78 |
| D21 | 2026-11-04 | Workflow | Permissions Claude Code en interdiction par défaut ; premier jet autorisé / à demander / interdit validé tel quel | Ne rien laisser passer par défaut | active |
| D22 | 2026-11-04 | Jalonia | Reverse proxy (Caddy) en option | Les services se parlent sur le réseau Docker interne | active |
| D23 | 2026-11-04 | Jalonia | Limiter le nombre d'outils à installer et maintenir | Une stack à 13 outils ne sert à rien | active |
| D24 | 2026-11-04 | tracechain, pseudonymizer | Renommer « ledger » en tracechain et « pii-shield » en pseudonymiseur ; tool-guard et token-broker conservés | Noms plus justes, pas de fausse promesse | remplacée par D25 (graphie) |
| D25 | 2026-11-04 | Jalonia | Noms des briques en anglais partout, y compris dans la doc française : tracechain, pseudonymizer, tool-guard, token-broker | Les noms ne changeront pas | active |
| D26 | 2026-11-04 | Jalonia | Les briques restent indépendantes du fournisseur : l'agent peut être autre qu'un agent Anthropic | Pas de dépendance à Claude ni à l'Agent SDK | active |
| D27 | 2026-11-04 | egress-guard | 5e brique egress-guard, dédiée aux appels vers le modèle, séparée de tool-guard | Éviter que tool-guard concentre tout et devienne un point de défaillance unique | active |
| D28 | 2026-11-04 | Jalonia | Les 5 briques sont proposées en combinaisons selon le risque de chaque entreprise ; tu construis les 5 pour démontrer la chaîne complète | Une entreprise sans une menace n'a pas besoin de la brique | active |
| D29 | 2026-11-04 | tool-guard | Actions classées en 3 catégories : lecture automatique ; écriture réversible et limitée automatique avec quotas ; irréversible, en masse ou vers l'extérieur avec validation humaine. Configurable par entreprise dans un fichier | Éviter la fatigue de validation tout en gardant un rempart | active |
| D30 | 2026-11-04 | tool-guard | Marquage de session : après une détection de manipulation, plus aucun envoi externe ni action sensible (mode block par défaut, warn possible selon l'entreprise) | Ne jamais répondre au client après une détection | active |
| D31 | 2026-11-04 | Jalonia | Ordre de construction : tracechain, pseudonymizer, egress-guard (juste après, il réutilise les détecteurs), MCP et tool-kit, tool-guard, token-broker | egress-guard dépend des détecteurs de pseudonymizer | active |
| D32 | 2026-11-04 | tool-guard | Politique en fichier YAML versionné ; la version de politique appliquée est inscrite dans chaque balise | Savoir quelle règle a autorisé ou refusé une action | active |
| D33 | 2026-11-04 | tool-kit | Un système sans API reste en lecture seule ou est écarté | Pas d'automatisation d'écran fragile | active |
| D34 | 2026-11-04 | tool-kit | Actions destructrices mises en attente avec photo de l'état avant ; délai configurable ; demande envoyée à l'utilisateur pour validation si c'est lui qui peut gérer | ERP sans corbeille (suppression franche) | active |
| D35 | 2026-11-04 | tracechain | Vérification synchrone par tracechain pour les actions sensibles, avec mode de panne réglable par catégorie (arrêt ou mise en attente locale) | Obliger l'attaquant à compromettre deux briques ; ce n'est pas un mur mais on empile les barrières | repoussée en V2 (D58) |
| D36 | 2026-11-04 | tracechain | Horodatage RFC 3161 par des tiers : deux autorités gratuites (fréquent) et une autorité qualifiée eIDAS (rare) ; modifiable par configuration | Preuve valable contre un administrateur compromis, toi compris | repoussée en V2 (D58) |
| D37 | 2026-11-04 | Jalonia | Construire conforme au règlement (AI Act, niveau article 12) dès maintenant | Obligation pour les uns, bonne pratique pour les autres | active |
| D38 | 2026-11-04 | tool-kit | Serveur MCP construit avec tool-kit obligatoire dès que l'IA écrit ou supprime ; serveur MCP de l'éditeur acceptable en lecture seule, derrière tool-guard | Les protections vivent dans le serveur MCP | active |
| D39 | 2026-11-04 | token-broker | Une action non validée dans le délai est annulée, jamais exécutée ; le validateur est configurable par action (demandeur ou rôle désigné) | Pas d'exécution par défaut | active |
| D40 | 2026-11-04 | token-broker | Double validation (« quatre yeux ») : champ prévu dans la configuration, pas implémentée en v1 | Trop de complexité et de temps par rapport au bénéfice pour la v1 | repoussée en V2 |
| D41 | 2026-11-04 | tracechain | Enregistrer le certificat et le statut de l'autorité à chaque horodatage ; budget de l'horodatage qualifié conservé dans la doc | Prouver des années après ce qui était vrai le jour même | repoussée en V2 (D58) |
| D42 | 2026-11-04 | tool-kit | Bibliothèque universelle (cœur protecteur + adaptateurs génériques + configuration par système), nommée tool-kit plutôt que mcp-kit | Nom plus général, dans la lignée des autres | active |
| D43 | 2026-11-04 | Doc | Tableaux complets des dépendances entre briques et de la conformité dans la documentation | Demande explicite | active |
| D44 | 2026-11-04 | Doc | Aucun tiret cadratin, uniquement des tirets normaux | Instruction générale | active |
| D47 | 2026-11-05 | entry-kit | Composant d'entrée utilisateur (canal) nommé entry-kit | Symétrie avec tool-kit | active |
| D50 | 2026-11-05 | tracechain | Réplication vers un stockage non effaçable hors de la machine (écriture seule) contre la suppression totale du journal ; à creuser | Chaîne et horodatage détectent une altération mais n'empêchent pas une destruction | repoussée en V2 |
| D52 | 2026-11-05 | Jalonia | Nom de projet Jalonia (jalon + IA) | Libre sur PyPI, GitHub, en marque ; raconte le projet | active |
| D58 | 2026-12-21 | tracechain | Contrat de V1 de tracechain (6 semaines). Inclus : bibliothèque Python, journal en ajout seul chaîné par hash dans PostgreSQL, commande de vérification, exemple avec un faux agent, tests des cas limites (entrée modifiée, supprimée, insérée). Exclu : signatures par brique, horodatage RFC 3161, vérification synchrone, intégration aux autres briques. Fin : une ligne altérée en base est détectée par la vérification | Cadre anti-perfectionnisme, V1 démontrable et datable vite | active |
| D61 | 2026-12-22 | tracechain | tracechain.md sert de vision de la brique, pas de contenu de V1 ; spec.md prime | Éviter l'élargissement de périmètre | active |
| D62 | 2026-12-22 | Jalonia | PostgreSQL seul service tiers obligatoire ; Jaeger et Caddy optionnels ; Ollama seulement pour les stress tests | Limiter les outils (P02) | active |
| D63 | 2026-12-22 | tracechain | Chaque brique signe ses propres balises ; tracechain transmet sans pouvoir inventer | P04 | repoussée en V2 (D58) |
| D64 | 2026-12-22 | Jalonia | Aucune dépendance GPL, et le moins de dépendances possible | Option de vente (P06) | active |
| D66 | 2026-12-22 | Workflow | tracechain V1 construite avec les sous-agents existants, pas avec le dépôt modèle de la Phase -1 | Phase -1 trop coûteuse en temps (P10) | active |
| D68 | 2026-12-22 | Jalonia | Paquets publiés sous le préfixe jalonia- (jalonia-tracechain...) | Éviter les collisions de noms sur PyPI (P14) | active |
| D70 | 2026-12-22 | Jalonia | Il existe une V2 par brique et une V2 de Jalonia. Dans ce fichier, « repoussée en V2 » signifie après la V1 de tracechain ; la place exacte dans la feuille de route se décide à la reprise de Jalonia | Lever l'ambiguïté entre V1 de tracechain et v1.0 de Jalonia | active |
| D72 | 2026-12-22 | Jalonia | Phase 0 réduite pour tracechain V1 : dépôt (0.2), squelette uv complet (0.3), PostgreSQL et .env.example (0.4), modèle de menaces et conformité pour la partie tracechain, le reste copié de la vision (0.6, 0.7), ADR ou équivalent pour stack, aucun contenu, données fictives. Reportés : données Faker (0.5, à pseudonymizer), politique YAML (0.8, à tool-guard), recalibrage global (0.10) ; 0.1 en attente (P08) | Concevoir pour la totalité, construire pas à pas | active |
| D73 | 2026-12-22 | tracechain | Aucune donnée personnelle dans le journal, y compris sous forme de hash : content_hash exclu de la V1 | Un hash de valeur courte (IBAN, email) se retrouve par essais : RGPD | active |
| D74 | 2026-12-22 | Jalonia | Données 100 % fictives uniquement, générées (reprise de D07 sans les éléments personnels) | Aucune donnée réelle, aucun risque RGPD | active |
| D76 | 2026-12-22 | Workflow | Chaque PR indique le temps de Claude Code, mesuré automatiquement (horodatage début et fin), en plus du temps passé par Victor, mesuré à sa façon | Mesurer le vrai coût d'un lot | active |
| D77 | 2026-12-22 | tracechain | La limite de la V1 est écrite dans le README et le modèle de menaces : sans ancrage externe, la suppression des dernières entrées et la réécriture complète de la chaîne ne sont pas détectées | Ne pas promettre plus que ce que la V1 prouve | active |
| D78 | 2026-12-22 | Workflow | Workflow à 7 sous-agents autour de l'architecte (session principale) : plan-reviewer ; trois niveaux d'implémentation selon le risque (impl-simple sur Haiku, impl-standard sur Sonnet, impl-critique sur Opus) ; trois relectures indépendantes avant la PR (code-reviewer, conformity-reviewer, security-reviewer). Fichiers à adapter à Jalonia avant usage | Sous-agents existants qui ont fait leurs preuves (D66) ; le niveau de modèle suit le risque | remplacée par D79 |
| D80 | 2026-12-22 | tracechain | Python 3.12 ou plus, PostgreSQL 16 ou plus ; versions exactes vérifiées et figées au démarrage de la V1 | Spec tracechain V1, Q2 | active |
| D81 | 2026-12-22 | tracechain | La liste fermée des 21 actions de la vision fait partie du format 1 dès la V1 | Ne pas changer le format plus tard (spec, Q5) | active |
| D82 | 2026-12-22 | Jalonia | Tests : les cas extrêmes et de falsification sont exigés en plus des cas nominaux, pour toutes les briques | Un journal de preuve ne vaut que par ce qu'il détecte dans les pires cas | active |
| D79 | 2026-12-22 | Workflow | 6 sous-agents génériques, indépendants de tout projet : conformity-reviewer fusionné dans code-reviewer ; tout ce qui est propre au projet (commandes, chemins, langues, règles, niveaux, déclenchement du security-reviewer) vit dans le CLAUDE.md du dépôt ; aucun contenu du projet d'origine | Sans les règles métier d'origine, la relecture de conformité recoupait le code-reviewer ; un rapport de moins à lire | active |
| D83 | 2026-12-22 | Jalonia | Messages de commit en anglais (Conventional Commits) | Cohérent avec D16 et un dépôt public | active |
| D84 | 2026-12-22 | Jalonia | Vérification de types avec mypy en mode strict, en dépendance de développement, sur le paquet tracechain | Ruff ne vérifie pas les types ; une valeur nulle mal gérée dans verify peut faire sortir 0 au lieu de 2 | active |
| D85 | 2026-12-22 | tracechain | La V1 est une bibliothèque Python, pas un service ; pas de soft delete : une entrée ne s'efface jamais, une correction sera une nouvelle entrée (V2) | Un service n'a d'intérêt qu'avec plusieurs briques et des signatures ; un drapeau modifiable casse la chaîne ou échappe au hash | active |
| D86 | 2026-12-22 | tracechain | Pilote PostgreSQL psycopg 3 ; une dépendance LGPL est acceptée si elle est utilisée sans modification | Référence du marché, aucune dépendance Python à partir de 3.13 ; la LGPL n'empêche pas une licence fermée dans ce cas | active |
| D87 | 2026-12-22 | tracechain | attrs : clés tool, step, count, reason_code ; valeurs texte limitées au format identifiant (a-z, 0-9, . _ -, 64 caractères au plus) | Empêcher qu'un texte libre fasse entrer un nom dans le journal (D73) | active |
| D88 | 2026-12-22 | tracechain | verify contrôle aussi les protections : triggers présents et actifs, droits des rôles écrivain et lecteur | Désactiver un trigger est le premier geste d'une falsification ; une requête suffit | active |
| D89 | 2026-12-22 | tracechain | Rétention : aucun champ de segment dans le format 1. En V2, un segment est une plage explicite de seq (premier et dernier), scellée par une entrée de fermeture qui porte ses bornes et le hash de sa dernière entrée ; la purge se fait par plages entières, à préciser dans la spec V2 | Purger après la durée légale sans casser la vérifiabilité, sans rien coder en V1 | active |
| D90 | 2026-12-22 | Jalonia | Un seul dépôt pour Jalonia ; chaque brique dans packages/<brique>/, installable seule ; espace de noms jalonia sans __init__.py (PEP 420), disposition src : packages/tracechain/src/jalonia/tracechain/, importé par from jalonia import tracechain | Briques regroupées et lisibles ; cohérent avec le nom publié jalonia-<brique> (D68), aucun conflit de nom, chaque brique installable seule (D28) | active |
| D91 | 2026-12-23 | Jalonia | Outils stables uniquement : aucune fonction en preview ou expérimentale (audit par pip-audit à version figée plutôt que uv audit) | Stable et durable | active |
| D92 | 2026-12-23 | tracechain | CI : tests qui utilisent PostgreSQL sur Linux seulement, le reste sur Linux et macOS ; vérification des licences par un script sans dépendance, refus par défaut | Pas de Docker sur les runners macOS ; aucune dépendance ajoutée (D64) | active |
| D93 | 2026-12-23 | Jalonia | Licences autorisées : MIT, BSD-2-Clause, BSD-3-Clause, Apache-2.0, ISC, PSF-2.0, MPL-2.0, LGPL-2.1 et LGPL-3.0 (only et or-later). Refus par défaut : un OR qui contient GPL ou AGPL échoue, une expression de licence inconnue échoue, un texte libre de licence non reconnu échoue, une exception ne lève jamais un GPL ou AGPL | Aucune GPL (D64), rien de silencieux | active |
| D94 | 2026-12-23 | Jalonia | Outil de construction des paquets : uv_build | Vient de uv, déjà utilisé, aucun outil de plus | active |

## Points ouverts

| ID | Sujet | Ce qui a été proposé | Où ça en est |
| --- | --- | --- | --- |
| P01 | Conception des clés | Clés de session du pseudonymizer tirées au hasard et éphémères, sans clé maître ni coffre séparé ; correspondance en mémoire seulement ; deux à trois clés durables (signature token-broker, ancrage tracechain, émetteur d'identité du homelab), fichiers hors dépôt sur disque chiffré | Tu as écrit « je ne valide pas encore la conception des clés » (04/11). 22/12 : à détailler plus tard |
| P02 | Liste d'outils réduite | PostgreSQL seul service tiers obligatoire ; Jaeger et Caddy optionnels ; Ollama seulement pour les stress tests ; Valkey et OpenBao retirés | Validé le 22/12 (D62) |
| P03 | Parades du modèle de menaces | Identité prouvée à l'entrée et vérifiée par token-broker ; validation humaine recueillie par token-broker ; rapprochement automatique tool.executed / tool.allowed / token.issued ; limites dures dans les outils ; durcissement Docker ; mTLS en v2 | Intégrées au document de vision, jamais validées une par une. 22/12 : à détailler plus tard |
| P04 | Signature des balises par brique | Chaque brique signe ses propres balises ; tracechain transmet sans pouvoir inventer | Validé le 22/12 (D63), exclu de la V1 |
| P05 | Canal v1 et périmètre des usages | Page web de chat en v1 ; bot Teams, adaptateur Microsoft 365 Copilot et guide de gouvernance des assistants du marché en options après la v1.0 ; interception du trafic écartée | Tes réponses au questionnaire ne figurent pas dans l'historique. 22/12 : questionnaire introuvable, à re-décider à la reprise de Jalonia (hors V1) |
| P11 | tracechain dans tes autres projets | Ton idée : réutiliser tracechain pour la traçabilité de tes autres projets. Objection de Claude : des logs structurés suffisent pour déboguer, la valeur de tracechain est la preuve | 22/12 : objection acceptée, idée mise dans la liste V2 (current-phase.md) pour tester l'installation seule de tracechain |
| P14 | Préfixe des paquets | Publier les briques sous un préfixe (jalonia-tracechain, jalonia-tool-kit...) pour éviter les collisions sur PyPI | Validé le 22/12 (D68) |

Les points ouverts tranchés gardent leur ligne : elle renvoie vers la décision qui les a tranchés.
