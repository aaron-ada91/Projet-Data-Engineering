# Moteur de recherche d'offres de stage

Projet de Data Engineering E4 DSIA 2026-2027 (ESIEE Paris), par Célya Bakala-Yame et Aaron.

Le système collecte des offres de stage sur le web, les conserve dans MongoDB, les indexe dans Elasticsearch
et les rend cherchables depuis une page web. Le sujet officiel est dans [docs/SUJET.md](docs/SUJET.md).

> Projet en construction : pour l'instant, seuls MongoDB, Redis et Elasticsearch démarrent.
> Le scraper, l'indexeur, l'API et l'interface arrivent au fil des tâches.

## Lancer le projet

Prérequis : Docker Desktop, avec au moins 4 Go de mémoire alloués à Docker.

```bash
docker compose up
```

Aucun fichier `.env` n'est nécessaire : chaque variable a une valeur par défaut dans `docker-compose.yml`.
Pour en changer une, copier `.env.example` en `.env` et modifier la valeur.

| Service | Rôle | Adresse locale |
| --- | --- | --- |
| mongo | Donnée de référence : pages brutes, offres nettoyées, bilans de collecte | `localhost:27017` |
| redis | URLs déjà vues, suivi de l'indexation, cache des recherches | `localhost:6379` |
| elasticsearch | Index de recherche, reconstructible depuis MongoDB | `http://localhost:9200` |

Pour tout arrêter : `docker compose down`. Pour repartir de zéro (données effacées) : `docker compose down -v`.

## Organisation du dépôt

```
contracts/    format commun d'une offre, schémas et jeux de données fictifs (commun)
ingestion/    collecte Scrapy, nettoyage, MongoDB, URLs vues (Célya)
search/       mapping Elasticsearch, indexeur, API FastAPI (Aaron)
front/        interface web servie par nginx (Aaron)
tools/        outils de développement (Aaron)
docs/         sujet, architecture, décisions, documentation de chaque partie
```

## Travailler à deux

- `main` reste toujours démarrable : on n'y pousse jamais directement, tout passe par une pull request.
- Une branche courte par tâche : `celya/c2-spider`, `aaron/a1-mapping`.
- Commits : `feat(ingestion): …`, `fix(search): …`, `test: …`, `docs: …`, `chore: …`.
- Fusion par « Squash and merge », uniquement si la CI est verte.
- La CI lance trois jobs (contrats, collecte, recherche), sans jamais accéder aux sites réels.
