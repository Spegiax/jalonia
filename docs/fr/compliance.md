> Traduction française de [compliance.md](../compliance.md). En cas de divergence, la version anglaise fait foi.

# Conformité

Ce document contient une section par brique, ajoutée avec cette brique. Seule tracechain V1 existe aujourd'hui.

**Ceci est un résumé, pas un avis juridique.** Il renvoie aux textes qu'un déployeur d'un système d'IA est susceptible d'examiner, et dit ce que tracechain V1 fait et ne fait pas à leur égard. Il appartient à l'organisation de décider, avec son propre conseil, si un texte s'applique et comment. Chaque référence ci-dessous a été vérifiée sur la version anglaise du texte officiel (EUR-Lex) le 25 décembre 2026 ; le lien mène à la version française.

## tracechain V1

Ce qu'est tracechain V1 : une bibliothèque qui ajoute une entrée par action d'un agent (quelle étape, quel outil, quel statut, quel acteur pseudonyme) à une table PostgreSQL en ajout seul et chaînée par hachage, et une commande, `tracechain verify`, qui vérifie la chaîne et les protections de la table. Ses limites figurent dans le [modèle de menaces](threat-model.md) : en particulier, sans signature ni ancrage externe, elle ne détecte ni la suppression des dernières entrées ni la réécriture complète de la chaîne par un administrateur de base de données (B9).

### Règlement européen sur l'IA

Textes : [règlement (UE) 2024/1689](https://eur-lex.europa.eu/eli/reg/2024/1689/oj/fra) (règlement sur l'intelligence artificielle), tel que modifié par le [règlement (UE) 2026/1744](https://eur-lex.europa.eu/eli/reg/2026/1744/oj/fra) (train de mesures omnibus numérique sur l'IA), publié au Journal officiel le 24 juillet 2026 et en vigueur depuis le 27 juillet 2026 (le troisième jour suivant celui de sa publication, son article 4). [Texte consolidé du 27 juillet 2026](https://eur-lex.europa.eu/legal-content/FR/TXT/HTML/?uri=CELEX:02024R1689-20260727).

Dispositions pertinentes, pour les systèmes d'IA à haut risque :

- Article 12 (Enregistrement) : les systèmes d'IA à haut risque doivent permettre, techniquement, l'enregistrement automatique des événements (journaux) tout au long de la durée de vie du système, aux fins de traçabilité énumérées à l'article 12, paragraphe 2.
- Article 19 (Journaux générés automatiquement) : les fournisseurs conservent ces journaux, dans la mesure où ils se trouvent sous leur contrôle.
- Article 26, paragraphe 6 : les déployeurs conservent les journaux générés automatiquement par le système, dans la mesure où ils se trouvent sous leur contrôle, pendant une période adaptée à la destination du système, d'au moins six mois, sauf disposition contraire du droit de l'Union ou du droit national, en particulier en matière de protection des données à caractère personnel.
- Dates (article 113, tel que modifié) : les obligations du chapitre III, sections 1 à 3 (qui contiennent les articles 12, 19 et 26), s'appliquent à partir du 2 décembre 2027 pour les systèmes classés à haut risque en vertu de l'article 6, paragraphe 2, et de l'annexe III, et à partir du 2 août 2028 pour les systèmes classés à haut risque en vertu de l'article 6, paragraphe 1, et de l'annexe I.

| Ce que tracechain V1 apporte | Ce qui reste à la charge de l'organisation |
| --- | --- |
| Un composant pour enregistrer automatiquement les événements d'un agent, une entrée par action, avec un identifiant de trace et des liens de parenté qui permettent de suivre une suite d'étapes | Décider si son système est à haut risque, si elle est fournisseur ou déployeur, et quelles obligations s'appliquent |
| Une liste fermée de 21 actions et un format d'entrée fixe, le même pour toutes les entrées | Décider quels événements doivent être journalisés aux fins de l'article 12, paragraphe 2, et appeler la bibliothèque pour chacun d'eux. tracechain enregistre ce qu'on lui donne : il ne peut pas savoir qu'un événement manque, et un rédacteur qui cesse d'écrire n'est pas détecté (D35) |
| Un stockage en ajout seul : UPDATE, DELETE et TRUNCATE refusés à tous les rôles ; `verify` détecte une ligne modifiée dans la base de données | Protéger le journal contre ses propres administrateurs de base de données : la V1 ne détecte ni la suppression des dernières entrées ni la réécriture complète de la chaîne (B9). Garder un point de référence hors de la base de données (modèle de menaces, Recommandations) |
| Aucune purge : une entrée n'est jamais supprimée (D85) | La durée de conservation (au moins six mois pour un déployeur au titre de l'article 26, paragraphe 6, et pas plus longue que nécessaire au titre du RGPD, ci-dessous), les sauvegardes, la disponibilité et l'accès des autorités compétentes. La V1 n'a aucune fonction de rétention ou de purge (D89) |
| `ts` en UTC à la milliseconde, d'après l'horloge de l'hôte qui ajoute l'entrée | Des horloges justes : `ts` est informatif et n'est pas contrôlé (l'ordre vient de `seq`) |
| - | Tout le reste du règlement : gestion des risques, documentation technique, contrôle humain, évaluation de la conformité. tracechain n'est pas une évaluation de la conformité et ne rend pas un système conforme |

### RGPD

Texte : [règlement (UE) 2016/679](https://eur-lex.europa.eu/eli/reg/2016/679/oj/fra) (règlement général sur la protection des données).

**Les pseudonymes dans `actor` sont des données à caractère personnel pour l'organisation.** Le champ `actor` contient un pseudonyme comme `user:U-0042`, jamais un nom. L'article 4, point 5), définit la pseudonymisation, et le considérant 26 dit que les données à caractère personnel pseudonymisées qui pourraient être attribuées à une personne physique par le recours à des informations supplémentaires devraient être considérées comme des informations concernant une personne physique identifiable. La Cour de justice de l'Union européenne, dans l'[affaire C-413/23 P, CEPD/CRU, 4 septembre 2025](https://eur-lex.europa.eu/legal-content/FR/TXT/?uri=CELEX:62023CJ0413), a jugé que des données pseudonymisées ne sont pas des données à caractère personnel dans tous les cas et pour toute personne, puisque la pseudonymisation peut empêcher des personnes autres que le responsable du traitement d'identifier la personne concernée (point 86). L'affaire porte sur le règlement (UE) 2018/1725, qui s'applique aux institutions de l'Union et qui, comme le rappelle l'arrêt, doit être interprété de manière homogène avec le RGPD. Pour l'organisation qui détient la clé entre le pseudonyme et la personne, le pseudonyme reste une donnée à caractère personnel. Le journal ne contient donc, par conception, aucun identifiant direct, mais il peut contenir des données à caractère personnel dans `actor`, et son traitement est un traitement de données à caractère personnel pour cette organisation.

| Disposition | Ce que tracechain V1 apporte | Ce qui reste à la charge de l'organisation |
| --- | --- | --- |
| Article 5, paragraphe 1, point c), minimisation des données | Aucun prompt, aucune réponse, aucun contenu : le format n'enregistre que des actions. `attrs` accepte quatre clés et un texte limité à des identifiants (lettres minuscules, chiffres, `.`, `_`, `-`, 64 caractères au plus) : une phrase, ou un nom contenant une espace ou une majuscule, est donc refusé. Aucun hash d'une valeur personnelle (D73). Vérifié de bout en bout par TC-34 pour un appelant qui n'écrit que des identifiants (D111) | Choisir des pseudonymes qui ne révèlent pas la personne, et ne jamais mettre une valeur personnelle dans un identifiant : la bibliothèque ne peut pas savoir qu'un identifiant est une donnée personnelle (B4) |
| Article 5, paragraphe 1, point e), limitation de la conservation | - | La V1 garde toutes les entrées indéfiniment : ni purge ni durée de conservation (D89). L'organisation fixe la durée et gère son échéance ; la purge par plages scellées est prévue pour la V2 (`docs/deferred.md`) |
| Article 5, paragraphe 1, point f), et article 32, intégrité et sécurité du traitement | La falsification du journal lui-même est détectable : une ligne modifiée dans la base de données est détectée par `verify`, dans les limites du modèle de menaces. Des rôles séparés pour l'écriture et la lecture ; aucun secret dans les erreurs ni les sorties | Le contrôle d'accès à la base de données, TLS, les sauvegardes, la disponibilité, la sécurité des hôtes et la limite B9 (modèle de menaces) |
| Article 25, protection des données dès la conception et protection des données par défaut | Refus du texte libre par le format, forme imposée de `actor`, aucun contenu enregistré, rien n'est filtré en silence : une entrée invalide est refusée | La conception de l'ensemble du système qui utilise tracechain, et la gestion des clés de pseudonymisation |
| Article 30, registre des activités de traitement | - | Inscrire le journal comme activité de traitement, avec ses finalités, ses catégories de données (pseudonymes d'utilisateurs, actions) et sa durée de conservation |
| Droits des personnes concernées | - | Répondre aux demandes portant sur les données du journal. Une entrée ne peut pas être modifiée ou supprimée isolément sans casser la chaîne (D85) : la manière de répondre à une telle demande relève de la décision de l'organisation |
