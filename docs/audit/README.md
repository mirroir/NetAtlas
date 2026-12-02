# NetAtlas — Qualité et intégrité des migrations PostgreSQL

## 1. Présentation

NetAtlas applique une démarche d'amélioration continue
orientée vers la qualité, la sécurité, l'intégrité des données
et la maîtrise des évolutions applicatives.

La gestion des migrations PostgreSQL s'inscrit dans
cette démarche.

## 2. Principes techniques

- Versionnement des migrations SQL.
- Contrôle des empreintes SHA-256.
- Séparation des environnements.
- Préservation de l'historique des migrations.
- Validation des évolutions par des tests automatisés.
- Contrôle des permissions PostgreSQL.
- Traçabilité des opérations de déploiement.
- Prévention des régressions applicatives.

## 3. Référence historique

Audit réalisé le 24 novembre 2026.

Commit applicatif de référence : 2795a36.

| Indicateur | Résultat historique |
|---|---:|
| Migrations PostgreSQL examinées | 22 |
| Empreintes SHA-256 conformes | 22 |
| Tests automatisés réussis | 937 |
| Couverture Python mesurée | 100 % |
| Instructions Python mesurées | 1326 |
| Instructions non couvertes | 0 |

Ces résultats correspondent au périmètre audité
et à la configuration de test utilisée.

Ils ne constituent pas une certification exhaustive
de sécurité.

## 4. Contrôle d'intégrité

Le fichier migrations_sha256.txt contient les empreintes
historiques des migrations SQL 001 à 022.

Le fichier migrations_evolutives_sha256.txt contient les
empreintes des migrations évolutives à partir de la migration 023.

Depuis la racine du projet :

```bash
sha256sum --check --strict docs/audit/migrations_sha256.txt
sha256sum --check --strict docs/audit/migrations_evolutives_sha256.txt
```

Les migrations historiques doivent conserver leur intégrité.

Toute divergence doit faire l'objet d'une investigation.

Le manifeste ne constitue pas une signature cryptographique
indépendante du dépôt Git.

## 5. Validation applicative

Depuis la racine du projet :

```bash
bash scripts/check_netatlas.sh
```

Cette procédure permet de vérifier la qualité du code,
les tests applicatifs et la couverture mesurée.

## 6. Gestion des évolutions

Les évolutions structurelles de PostgreSQL doivent être
réalisées par de nouvelles migrations versionnées.

Les migrations historiques ne doivent pas être modifiées
pour masquer une divergence ou une correction ultérieure.

La démarche de gestion des migrations privilégie
la reproductibilité, la validation préalable,
la traçabilité et la maîtrise des changements.

## 7. Confidentialité

Les informations opérationnelles sensibles, les procédures
d'administration détaillées et les observations internes
de sécurité ne sont pas publiées dans ce répertoire public.

## 8. Amélioration continue

NetAtlas poursuit une démarche progressive de consolidation
de son architecture, de ses contrôles automatisés et de
ses mécanismes de sécurité.

La qualité constitue une exigence permanente du projet.

## 9. Jalon de validation du 1er décembre 2026

La migration évolutive 023 renforce l'intégrité du registre
des migrations PostgreSQL.

Elle a été validée dans un environnement isolé,
sans déploiement en production.

| Indicateur | Résultat |
|---|---:|
| Migrations historiques préservées | 22 |
| Migrations évolutives validées en laboratoire | 1 |
| Empreintes SHA-256 conformes | 23/23 |
| Tests comportementaux PostgreSQL | 96/96 |
| Contrôles complémentaires d'intégrité | 17/17 |
| Scénarios d'atomicité | 4/4 |
| Scénarios de concurrence | 2/2 |
| Tests automatisés Python | 1481 |
| Instructions Python mesurées | 1724 |
| Instructions non couvertes | 0 |
| Couverture Python mesurée | 100 % |
| Tests du gestionnaire de migrations | 613 |
| Branches conditionnelles du gestionnaire | 274 |
| Branches partielles | 0 |
| Couverture ciblée instructions et branches | 100 % |
| Qualité du code Ruff | Conforme |

La démarche de validation confirme notamment la cohérence
des références de migration, l'unicité des numéros,
l'atomicité transactionnelle et la gestion des accès concurrents.

Les résultats concernent le périmètre effectivement testé.

Ils ne constituent ni une certification exhaustive de sécurité,
ni une autorisation de déploiement en production.

## 10. Jalon de qualification de la migration 024

La migration évolutive 024 renforce la validation stricte
des empreintes SHA-256 du registre PostgreSQL.

Elle corrige la normalisation implicite associée au type
CHAR(64), sans modification des migrations historiques.

| Indicateur | Résultat |
|---|---:|
| Migrations historiques préservées | 22 |
| Migrations évolutives qualifiées en laboratoire | 2 |
| Empreintes SHA-256 conformes | 24/24 |
| Scénarios comportementaux PostgreSQL | 15/15 |
| Scénarios de sécurité PostgreSQL | 6/6 |
| Qualification automatisée locale | 21/21 |
| Exécutions finales complètes réussies | 2/2 |
| Tests du gestionnaire de migrations | 613/613 |
| Couverture ciblée instructions et branches | 100 % |
| Qualité Bash et ShellCheck | Conforme |
| Validation statique du workflow CI | 12/12 |
| Bases temporaires résiduelles | 0 |

La qualification automatisée couvre notamment la validation
des empreintes, la conservation des données, l'atomicité
transactionnelle et les permissions du registre.

Son intégration au pipeline GitHub Actions est réalisée.
La première exécution effective reste à confirmer.

La validation globale des tests applicatifs confirme :

| Indicateur | Résultat |
|---|---:|
| Tests automatisés Python | 1481/1481 |
| Durée d'exécution | 46,64 secondes |
| Instructions Python mesurées | 1724 |
| Instructions non couvertes | 0 |
| Couverture globale Python | 100 % |
| Qualité Ruff | Conforme |
| Intégrité post-tests des migrations | 24/24 |

Les résultats concernent exclusivement le périmètre testé.

Aucun déploiement TEST ou PROD n'est autorisé par ce jalon.

La baseline officielle reste non inscrite.
