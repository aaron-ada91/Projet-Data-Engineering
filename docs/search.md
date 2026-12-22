# Recherche : index, API et interface

Partie d'Aaron. Cette fiche explique les choix de la recherche et comment la lancer.
Elle est complétée au fil des tâches (A1 à A10).

## Lancer et tester

```bash
docker compose up -d elasticsearch
pip install -r search/requirements.txt
pytest search -q
```

Les tests utilisent un vrai Elasticsearch et créent des index jetables (`test_offers_…`), supprimés après chaque test.
Sans Elasticsearch, ils sont ignorés en local, mais échouent en CI.

## Mapping (A1)

Fichiers : `search/indexer/mapping.json` (réglages et types), `search/indexer/synonyms.txt` (synonymes),
`search/indexer/mapping.py` (assemble les deux pour créer l'index).

### Mapping strict

`"dynamic": "strict"`, à la racine et dans `sources` : un champ absent du mapping est **refusé**
(`strict_dynamic_mapping_exception`) au lieu d'être deviné. En mode dynamique, Elasticsearch aurait typé
`city` en `text` + `keyword`, ou une date mal formée en `text`, et un type déjà créé ne se change plus sans
réindexer. Le mode strict rend toute erreur de format visible immédiatement.

### Type de chaque champ

| Champ | Type | Pourquoi |
| --- | --- | --- |
| `title` | `text`, analyzer français | Recherche plein texte. Le titre sera renforcé (×3) dans la requête |
| `title.suggest` | `search_as_you_type` | Autocomplétion : Elasticsearch crée des sous-champs de préfixes et de paires de mots |
| `description` | `text`, analyzer français | Recherche plein texte sur le contenu de l'offre |
| `company` | `text` (sans racinisation) + `company.raw` en `keyword` | Chercher « nova » trouve « Nova Data » ; `raw` sert à compter par employeur |
| `city`, `remote`, `contract_type` | `keyword` | Valeurs exactes pour filtrer et compter. En `text`, « Le Havre » serait découpé en « le » et « havre », et les agrégations seraient refusées par défaut |
| `skills` | `keyword` | Comme ci-dessus, et garde « c++ » et « c# » intacts : l'analyzer texte les efface complètement |
| `sources.source` | `keyword` | Filtrer et compter par site source |
| `sources.source_id`, `sources.url`, `sources.first_seen_at` | non indexés (`index: false`) | Affichage seulement : rien à chercher dessus, l'index reste plus léger |
| `duration_months` | `byte` | Entier de 1 à 24 : le plus petit type entier suffit. Filtre par intervalle |
| `salary_monthly_eur` | `float` | Montant avec décimales, filtre par intervalle |
| `start_date`, `published_at` | `date`, format `strict_date` | Le contrat impose `AAAA-MM-JJ` : un autre format est refusé au lieu d'être mal lu |
| `first_seen_at`, `last_seen_at`, `updated_at` | `date` | Tri par fraîcheur, suivi de l'indexation |
| `offer_id` | `keyword` | Identifiant exact, aussi utilisé comme `_id` du document |
| `schema_version` | `byte`, non indexé | Stocké pour savoir quelle version du contrat a produit l'offre, jamais cherché |

Réglages : 1 shard (quelques centaines d'offres, un shard suffit largement) et 0 réplique (un seul nœud :
une réplique ne pourrait être placée nulle part et l'index resterait en état jaune).

### Analyzer français

`french_text`, utilisé à l'indexation, applique dans l'ordre :

1. `standard` : découpage en mots ;
2. élision : « l'ingénieur » devient « ingénieur » ;
3. minuscules ;
4. mots vides français (`_french_`) : « le », « de », « vous »… ;
5. racinisation légère (`light_french`) : « ingénieurs » et « ingénieur » donnent le même jeton ;
6. retrait des accents (`asciifolding`) : « données » et « donnees » se retrouvent.

Les accents sont retirés **en dernier** : la liste des mots vides contient des mots accentués (« à », « même »…).
Les retirer avant aurait laissé passer ces mots (testé : « a » et « meme » restaient dans l'index).

Pour le montrer en direct :

```
GET offers/_analyze
{ "analyzer": "french_text", "text": "Les ingénieurs" }
```

| Texte | Jetons |
| --- | --- |
| ingénieurs, ingénieur | `ingenieu` |
| l'ingénieure | `ingenieur` |
| données, donnees | `done` |
| statistiques | `statist` |
| c++ | aucun jeton |

### Synonymes, à la recherche seulement

`french_search`, utilisé pour la requête, est le même analyzer suivi des synonymes de `synonyms.txt`
(« ia » ⇔ « intelligence artificielle », « ml » ⇔ « machine learning »…).

- **À la recherche seulement :** l'index reste fidèle au texte de l'offre, et changer un synonyme ne demande
  pas de modifier les documents, seulement de reconstruire l'index (A3).
- **En dernier dans la chaîne :** les règles passent par le même traitement que la requête, donc
  « ingenieur donnees » sans accents déclenche aussi la règle « ingénieur données ».
- **Piège rencontré :** un mot vide dans une règle la rend invalide. « ai » (anglais) est aussi le verbe avoir
  en français, et « scientifique de données » contient « de » : ces deux termes ont été retirés.

### Limites connues

- **Le féminin n'est pas rapproché :** « ingénieure » donne `ingenieur` et « ingénieur » donne `ingenieu`. Une
  recherche « ingénieure » ne trouve pas les offres « ingénieur ». Correction possible : un `stemmer_override`
  pour les métiers courants, ou un synonyme.
- **Textes en anglais :** une partie des offres (et 10 des 40 offres fictives) est en anglais, et l'analyzer
  français les racinise mal. Correction possible : détecter la langue et ajouter un champ `description_en`.
- **« c++ » ou « c# » tapés dans la barre de recherche** ne trouvent rien dans le texte : la requête devra
  aussi chercher la valeur exacte dans `skills` (A4).
