> Traduction française de [SECURITY.md](../SECURITY.md). En cas de divergence, la version anglaise fait foi.

# Jalonia - SECURITY

Le modèle de menaces de Jalonia dans son ensemble : actifs, attaquants, surfaces d'attaque, impact de chaque brique compromise et ce qui l'empêche de se propager, invariants, et ce qui est hors périmètre. C'est un document de principes : il décrit la cible à long terme. Ce que chaque brique implémente aujourd'hui, et le test qui prouve chaque affirmation, se trouve dans `docs/threat-model.md`, une section par brique (seulement tracechain V1 aujourd'hui).

**Sources.** `Dnn` et `Pnn` renvoient à `docs/technical-decisions.md`. « Vision §N » désigne le document de vision du projet, conservé hors du dépôt. Ce qu'aucune source ne tranche est marqué **TO VALIDATE**.

**Hypothèse de départ.** Chaque brique peut être compromise : aucune ne croit une autre sur parole. L'objectif est qu'une compromission reste visible et que son rayon d'impact soit le plus petit possible (vision §4).

**TO VALIDATE (P03).** Les parades qui découlent de ce modèle (identité prouvée à l'entrée et vérifiée par token-broker, validation humaine recueillie par token-broker, rapprochement automatique, limites dures dans les outils, durcissement Docker, mTLS en v2) figurent dans la vision mais n'ont jamais été validées une par une.

## Actifs

| Actif | Pourquoi il compte | Détenu par |
| --- | --- | --- |
| Le journal tracechain | La preuve de ce qui s'est passé ; il ne vaut rien s'il peut être modifié sans que cela se voie (D58) | tracechain, dans PostgreSQL |
| Les correspondances de jetons de pseudonymizer (jeton vers vraie valeur) | Elles retransforment le texte masqué en données personnelles | pseudonymizer, en mémoire seulement, environ 30 minutes d'inactivité (vision §5, §17) |
| Les clés : signature des jetons (token-broker), signature des balises (une par brique), ancrage du journal (tracechain), émetteur d'identité (démo homelab seulement) | Une clé volée fabrique des jetons, des balises ou des ancres | Chaque brique sa propre clé, jamais partagée (vision §4, §5) |
| Les politiques | Elles décident de ce qui est permis ; une politique modifiée élargit les accès sans bruit | Fichier YAML versionné par organisation ; la version est inscrite dans chaque balise (D32) |
| Les clés d'API du fournisseur d'IA | Accès direct au modèle, hors de tout contrôle | egress-guard, jamais l'agent (vision §18) |

**TO VALIDATE** : la demande parlait de « correspondances UUID du pseudonymizer ». La vision décrit des jetons calculés par HMAC-SHA256 avec une clé de session aléatoire (par exemple `<PERSON_7F3A>`), pas des UUID (vision §17). Ce document suit la vision jusqu'à la décision de Victor.

## Attaquants

| Attaquant | Point d'entrée le plus probable |
| --- | --- |
| Injection de prompt, directe ou indirecte (un mail, un document, un résultat d'outil) | L'agent, le cas le plus probable (vision §4) |
| Une brique compromise, ou sa clé volée | N'importe quelle brique (hypothèse de départ) |
| Un outil compromis ou malveillant, ou un serveur d'outils fourni par un éditeur | Les résultats d'outils, ses propres accès au système métier (vision §4) |
| Un administrateur de base de données, ou quiconque peut agir comme superutilisateur PostgreSQL | Le journal (vision §4 ; D77 pour la V1) |
| Un attaquant réseau actif | Le trafic entre briques et vers PostgreSQL (`docs/threat-model.md`, A3) |
| root sur la machine hôte | Tout ce qui y tourne (vision §4) |

## Surface d'attaque par brique

| Brique | Surface d'attaque |
| --- | --- |
| Agent | Son texte d'entrée, les résultats d'outils qu'il lit, les requêtes qu'il adresse à egress-guard et tool-guard (vision §3, §20) |
| entry-kit | Le canal utilisateur et sa connexion ; le `trace_id` qu'il crée (vision §3) |
| pseudonymizer | Le texte à masquer, les demandes de restauration, sa mémoire (vision §17) |
| egress-guard | Chaque requête vers le modèle ; les clés d'API du fournisseur qu'il détient ; sa sortie unique vers Internet (vision §18) |
| tool-guard | Chaque appel et chaque résultat d'outil ; le fichier de politique ; les descriptions d'outils (vision §20) |
| token-broker | Les demandes de jeton de tool-guard, le jeton d'identité de l'utilisateur, la page de validation, sa clé de signature (vision §21) |
| tool-kit (un outil) | Les jetons qu'il reçoit, ses propres accès au système métier, sa configuration (vision §19, §21) |
| tracechain | Son chemin d'écriture (rôle d'écriture), son chemin de lecture (`verify`), le catalogue et les lignes de PostgreSQL (contrat V1 ; `docs/threat-model.md`) |

## Impact d'une brique compromise et ce qui limite la propagation

C'est la préoccupation centrale : une seule brique compromise ne doit pas suffire.

| Compromis | Ce que gagne l'attaquant | Impact sur le reste | Détection | Ce qui limite la propagation |
| --- | --- | --- | --- | --- |
| Agent / IA (injection) | Il peut demander n'importe quel outil ou appel au modèle | Aucun si les autres briques tiennent | Refus en série dans le journal, `injection.suspected` | tool-guard, token-broker, egress-guard, limites des outils ; il ne voit jamais de vraie valeur |
| entry-kit | **TO VALIDATE** : absent du tableau de la vision. Il pourrait transmettre un texte non masqué ou un faux `request.received` | **TO VALIDATE** | **TO VALIDATE** | token-broker vérifie lui-même l'identité (vision §3) ; l'agent n'accepte que ce qui vient de pseudonymizer (cloisonnement réseau, vision §3) |
| pseudonymizer | Les vraies valeurs des sessions en cours ; il peut cesser de masquer | Des données réelles partiraient vers le modèle | egress-guard bloque et trace | Rien sur disque : seules les sessions actives sont exposées |
| egress-guard | Il peut laisser passer des données vers le modèle | Seulement si pseudonymizer a aussi échoué | Balises absentes ou incohérentes | pseudonymizer en première ligne |
| tool-guard | Il peut autoriser des appels interdits | Il ne peut ni mentir sur l'utilisateur ni sauter la validation | Rapprochement des balises | token-broker vérifie lui-même identité et validation |
| token-broker (ou sa clé) | Il peut fabriquer des jetons valides | Les outils les acceptent... | ...mais un outil exige un `tool.allowed` signé par tool-guard pour toute action sensible | Vérification synchrone, limites dures, rotation des clés |
| Un outil | Résultats piégés, abus de ses propres accès au système métier | Injection indirecte vers l'agent | Filtrage des résultats par tool-guard | Compte de service au strict minimum de droits |
| tracechain | Il peut cesser d'enregistrer | Actions sensibles arrêtées ou mises en attente, selon la politique | Trous dans `seq`, horodatages manquants | Il ne peut ni inventer une balise (signatures) ni réécrire le passé (horodatage externe) |
| PostgreSQL | Lire et modifier les tables | Journal altéré | `verify` et reçus d'horodatage | Aucune donnée personnelle dans la base (D73) |
| Machine hôte (root) | Tout ce qui y tourne | Tout ce qui y tourne | Hors du périmètre logiciel | Rien n'est persisté : seule l'activité en cours est exposée ; le passé reste prouvable |

Source : vision §4, sauf la ligne entry-kit. Plusieurs défenses de la dernière colonne reposent sur des décisions repoussées en V2 : signatures (D63), horodatage externe (D36), vérification synchrone et mode de panne (D35). Dans tracechain V1, les lignes tracechain et PostgreSQL ne tiennent que dans la mesure décrite par `docs/threat-model.md` : pas de signature, pas d'ancrage, et la limite D77.

Durcissement commun, sans nouvel outil (vision §4) : une brique par conteneur, sans root, système de fichiers en lecture seule, aucun privilège Linux superflu, swap et fichiers de crash désactivés pour pseudonymizer ; réseaux Docker séparés, l'agent ne voit qu'egress-guard et tool-guard, seul egress-guard sort vers Internet ; une clé par usage et par brique ; images minimales figées par empreinte ; rôles PostgreSQL distincts par brique. **TO VALIDATE** (P03).

Limites assumées (vision §4) :

- Si tool-guard **et** token-broker sont compromis ensemble, seules les limites des outils et la détection a posteriori restent. On rend l'attaque coûteuse et visible, pas impossible.
- En v1, l'authentification entre briques repose sur la séparation réseau et les signatures ; le mTLS viendra en v2.
- La détection d'injection n'est jamais fiable à 100 %.
- En Python, une valeur ne peut pas être effacée de façon fiable de la mémoire : la défense repose sur la durée de vie courte et l'isolation des processus.

## Invariants non négociables

| Invariant | Source | État dans tracechain V1 |
| --- | --- | --- |
| tracechain ne stocke aucun prompt, aucune réponse et aucune valeur personnelle, même sous forme de hash | D04, D73 | Garanti par le format 1 pour les ajouts par la bibliothèque : listes fermées, liste blanche des clés `attrs`, texte limité aux identifiants (contrat V1, B1 à B4). Un INSERT direct par le rôle d'écriture n'est pas contrôlé par `verify` (`docs/threat-model.md`, A1 ; `docs/deferred.md`) |
| Le journal est infalsifiable sans que cela se voie : aucune modification, suppression, réordonnancement ou insertion ne passe inaperçu | D58, D63, D36 | En partie : une ligne modifiée, supprimée, insérée ou permutée avant la fin est détectée (TC-13 à TC-16, TC-24, TC-25). La suppression des dernières entrées et la réécriture complète de la chaîne ne sont pas détectées sans signatures ni ancrage (D77, TC-20) |
| Vérification synchrone avant chaque action sensible : l'outil vérifie auprès de tracechain que tool-guard et token-broker l'ont autorisée | D35, vision §4 | Absente de la V1 : D35 est repoussée en V2 |
| Une action destructrice est d'abord mise en attente, avec une photo de l'état, pendant un délai configurable ; la demande de validation part vers l'utilisateur quand c'est lui qui peut gérer ; sans réponse dans le délai, l'action est annulée, jamais exécutée | D34, D39 | Absente de la V1 : relève de tool-kit et de token-broker |

**TO VALIDATE** : la demande range la « vérification synchrone » parmi les invariants non négociables, alors que D35 a le statut « repoussée en V2 ». Les deux tiennent ensemble si l'invariant vaut pour la cible et pour toute action sensible dès que tool-guard et token-broker existent. À confirmer par Victor.

## Ancrage temporel

- Cible : horodatages RFC 3161 par des tiers. Deux autorités gratuites, souvent (toutes les 10 minutes dans la vision), donnent une preuve technique indépendante ; une autorité qualifiée eIDAS, rarement (une fois par jour par défaut), donne la preuve juridique. Fréquence et autorités se règlent dans la configuration (D36, vision §16).
- À chaque horodatage, le certificat de l'autorité et son statut (qualifiée ou non) à cet instant sont conservés à côté du reçu, car les autorités changent de certificat et de propriétaire (D41).
- La fenêtre entre deux horodatages reste exposée ; c'est assumé et écrit ici (vision §16).
- État : repoussé en V2 (D36, D41). tracechain V1 n'a pas d'ancrage ; sa seule défense contre une réécriture de la fin est le point de référence qu'affiche `verify` et qu'un utilisateur note à la main (D77, contrat V1 B9).

## Hors périmètre

- Un attaquant root sur la machine hôte : seule l'activité en cours est exposée, le passé reste prouvable (vision §4).
- La confidentialité et la disponibilité du journal tracechain en V1 (`docs/threat-model.md`).
- Les applications web d'IA utilisées directement dans un navigateur ; l'interception du trafic des salariés (vision §3, P05).
- La recherche sur les modèles eux-mêmes, et les projets que la vision écarte, comme l'encadrement du décodage par grammaire ou la protection des poids d'un modèle maison (vision §1, §25).
- Les attaques contre des services tiers ou tout autre système que Jalonia lui-même : les stress tests ne visent que Jalonia, sur données fictives (vision §24, D05).

## Conception des clés

**TO VALIDATE (P01).** Victor n'a pas validé la conception des clés. Ce qui suit est la proposition de la vision (§5), notée pour pouvoir en discuter, pas une décision. Aucune brique ne doit s'appuyer dessus avant que P01 soit tranché.

- Principe : une clé volée n'expose que l'activité en cours, jamais l'historique.
- Clés éphémères : chaque session de pseudonymizer tire sa propre clé aléatoire de 32 octets, dérivée de rien, qui disparaît avec la session. La correspondance jeton vers valeur reste en mémoire avec expiration ; rien sur disque, aucun coffre, aucune clé maître. Un redémarrage en pleine session empêche de restaurer la réponse : l'utilisateur reçoit une erreur tracée et relance.
- Clés durables : signature des jetons (token-broker), signature des balises (une par brique), ancrage du journal (processus d'ancrage de tracechain), émetteur d'identité (démo homelab seulement, remplacé par le SSO dans une organisation).
- Stockage : fichiers hors du dépôt, lisibles seulement par le conteneur concerné, sur un disque chiffré ; un seul script génère et fait tourner toutes les clés.
- Rotation : chaque signature porte un `kid` ; lors d'une rotation, la nouvelle clé signe, l'ancienne clé privée est détruite, l'ancienne clé publique est conservée avec sa période de validité. Les jetons durent 5 minutes ; balises et ancres doivent rester vérifiables pendant des années, d'où un historique public de toutes les clés publiques et de leurs périodes. Une clé volée est révoquée à partir d'une date ; ce qui a été horodaté à l'extérieur avant cette date reste fiable.
