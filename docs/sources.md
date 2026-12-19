# Validation des sources de données

## 1. Objectif

Identifier une source de données pertinente pour un moteur de
recherche spécialisé dans les offres de stage en Data et
Intelligence Artificielle.

La source doit proposer au moins 100 documents pertinents,
des descriptions textuelles, une pagination et un accès
sans authentification.

## 2. Source candidate principale

- Nom : PASS — Place de l'apprentissage et des stages
- Producteur : Direction générale de l'administration et
  de la fonction publique (DGAFP)
- URL : https://www.pass.fonction-publique.gouv.fr/
- Identifiant interne proposé : `pass`
- Date de validation technique : 19/12/2026

## 3. Périmètre de collecte

- Type de contrat : stage
- Domaines :
  - Big Data et statistiques
  - Systèmes d'information, réseau et intelligence artificielle

Nombre de résultats après filtrage : 146 offres candidates.

Le nombre d'offres réellement pertinentes pour le périmètre
Data et IA reste à confirmer.

## 4. Validation technique

| Test | Résultat |
|---|---|
| Accès HTTP HEAD | HTTP 200 |
| Accès HTTP GET | HTML accessible |
| Authentification nécessaire | Non |
| Technologie du site | Drupal 11 |
| Liens vers les offres | Présents dans le HTML |
| Filtres programmatiques | Fonctionnels |
| Pagination | Fonctionnelle |
| Offres sur la première page | 12 |
| Offres sur la deuxième page | 12 |
| Liens uniques sur les deux pages | 24 |
| Description détaillée | Accessible |
| Identifiant natif | Disponible |
| Selenium nécessaire pour les liens | Non |
| Protection CDN | Imperva |

## 5. Structure des URL

Page de recherche :

https://www.pass.fonction-publique.gouv.fr/recherche-offre

Paramètres de recherche :

- `field_type_de_contrat_value[stage]=stage`
- `field_domaine_d_activite_target_id[0]=1085`
- `field_domaine_d_activite_target_id[1]=1107`
- `page=0`

La pagination commence à zéro.

Chaque fiche individuelle est accessible via un chemin
de la forme `/offre/<slug>`.

## 6. Données disponibles

Les premières observations permettent d'identifier :

- Identifiant natif de l'offre
- Titre
- Employeur
- Type de contrat
- Niveau de diplôme
- Domaine d'activité
- Localisation
- Description de l'employeur
- Description du poste
- Date de publication
- URL de l'offre

Les compétences techniques pourront être extraites
à partir des descriptions textuelles.

## 7. Dédoublonnage

PASS fournit un identifiant natif pour chaque offre.

Exemple observé : `S-2026-245660`.

La combinaison de la source et de cet identifiant
constitue une clé candidate pour identifier les offres
sans ambiguïté au sein de PASS.

Le contrat définitif de dédoublonnage sera validé
avec le binôme.

## 8. Collecte responsable

Robots.txt :

https://www.pass.fonction-publique.gouv.fr/robots.txt

Les chemins `/recherche-offre` et `/offre/` ne font
pas l'objet d'une interdiction dans le fichier consulté.

Configuration Scrapy envisagée :

- ROBOTSTXT_OBEY = True
- DOWNLOAD_DELAY = 2
- CONCURRENT_REQUESTS_PER_DOMAIN = 1
- AUTOTHROTTLE_ENABLED = True

La collecte devra respecter les restrictions du site.
En cas de blocage explicite, la collecte sera interrompue.

Les mentions légales autorisent les liens vers les annonces,
mais ne précisent pas de licence de réutilisation intégrale.

Une confirmation des conditions de collecte et de
réutilisation reste nécessaire avant la collecte massive.

Les coordonnées personnelles des recruteurs ne seront
pas publiées sur GitHub ni exposées dans l'interface.

## 9. Flux RSS

URL : https://www.pass.fonction-publique.gouv.fr/flux/offres_stages

Date du test : 19/12/2026

Nombre d'éléments RSS observés : 741.

Champs disponibles :

- title
- link
- description
- author
- guid
- pubDate
- dc:publisher
- dc:contributor
- dc:date
- dc:identifier
- dc:coverage

Le flux RSS représente une piste d'optimisation de
la collecte incrémentale.

Limites identifiées :

- Toutes les offres ne concernent pas la Data et l'IA.
- Absence de catégorie explicite dans les exemples observés.
- Descriptions contenant du HTML.
- Unicité et couverture du flux restant à vérifier.

La collecte paginée avec Scrapy reste le mécanisme
principal du projet.

## 10. Conclusion

PASS constitue une source techniquement prometteuse
pour le projet.

Les premiers tests confirment la faisabilité de la
récupération des listes paginées et des fiches individuelles
sans navigateur automatisé.

Points restant à valider :

- Au moins 100 offres réellement pertinentes.
- Conditions de collecte et de réutilisation.
- Stabilité de la source dans le temps.
- Validation définitive avec le binôme et le professeur.

Statut : validation technique préliminaire réussie.

