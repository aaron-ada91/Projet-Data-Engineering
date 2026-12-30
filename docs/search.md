# Recherche : index, API et interface

Partie d'Aaron. Cette fiche explique les choix de la recherche et comment la lancer.
Elle est complétée au fil des tâches (A1 à A10).

## Lancer et tester

```bash
docker compose up -d mongo redis elasticsearch
pip install -r search/requirements.txt

python tools/seed_mongo.py                   # charge les 40 offres fictives dans MongoDB
cd search && python -m indexer.sync --once   # les indexe dans Elasticsearch (sans --once : toutes les 60 s)

cd search && python -m indexer.rebuild       # reconstruit tout l'index depuis MongoDB

pytest search -q                             # depuis la racine du dépôt
```

Les tests utilisent de vrais services, mais des noms jetables (index `test_…`, base MongoDB `test_search_…`,
base Redis n°15), supprimés après chaque test : ils ne touchent jamais aux vraies données.
Sans ces services, ils sont ignorés en local, mais échouent en CI.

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
| `title` | `text`, analyzer français | Recherche plein texte. Le titre est renforcé (×3) dans la requête |
| `all_text` | `text`, analyzer français | Champ interne rempli par `copy_to` : titre, description, employeur, ville, contrat et compétences réunis, pour chercher partout à la fois (voir A4). Absent de MongoDB et des réponses |
| `title.suggest` | `search_as_you_type` | Autocomplétion : Elasticsearch crée des sous-champs de préfixes et de paires de mots |
| `title.raw` | `keyword` | Titre entier, pour ne proposer chaque suggestion qu'une fois |
| `all_text.words` | `text` sans racinisation | Les mots tels qu'ils sont écrits, pour proposer une correction : « python », pas une racine |
| `description` | `text`, analyzer français | Recherche plein texte sur le contenu de l'offre |
| `company` | `text` (sans racinisation) + `company.raw` en `keyword` | Chercher « nova » trouve « Nova Data » ; `raw` sert à compter par employeur |
| `city`, `remote`, `contract_type` | `keyword` | Valeurs exactes pour filtrer et compter. En `text`, « Le Havre » serait découpé en « le » et « havre », et les agrégations seraient refusées par défaut |
| `skills` | `keyword` | Comme ci-dessus : « power bi » est compté entier, « c++ » et « c# » restent intacts |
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

0. deux remplacements avant le découpage : « c++ » devient `cplusplus` et « c# » devient `csharp` (le découpage
   effacerait les symboles) ; « AI » devient « ia », sauf après une apostrophe (« j'ai » reste le verbe avoir) ;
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
| C++, c# | `cplusplus`, `csharp` (racinisés de la même façon dans la requête) |
| AI, ai, IA | `ia` |
| j'ai | aucun jeton |

### Synonymes, à la recherche seulement

`french_search`, utilisé pour la requête, est le même analyzer suivi des synonymes de `synonyms.txt`
(« ia » ⇔ « intelligence artificielle », « ml » ⇔ « machine learning »…).

- **À la recherche seulement :** l'index reste fidèle au texte de l'offre, et changer un synonyme ne demande
  pas de modifier les documents, seulement de reconstruire l'index (A3).
- **En dernier dans la chaîne :** les règles passent par le même traitement que la requête, donc
  « ingenieur donnees » sans accents déclenche aussi la règle « ingénieur données ».
- **Pièges rencontrés :** un mot vide dans une règle la rend invalide : « scientifique de données » contient « de »
  et a été retiré. « ai » est aussi un mot vide (le verbe avoir) : une recherche « AI » ne trouvait rien. L'analyzer
  le transforme maintenant en « ia », ce qui déclenche aussi la règle « ia » ⇔ « intelligence artificielle ».

### Limites connues du mapping

- **Le féminin n'est pas rapproché :** « ingénieure » donne `ingenieur` et « ingénieur » donne `ingenieu`. Une
  recherche « ingénieure » ne trouve pas les offres « ingénieur ». Correction possible : un `stemmer_override`
  pour les métiers courants, ou un synonyme.
- **Textes en anglais :** une partie des offres (et 10 des 40 offres fictives) est en anglais, et l'analyzer
  français les racinise mal. Correction possible : détecter la langue et ajouter un champ `description_en`.

## Indexation depuis MongoDB (A2)

Fichiers : `tools/seed_mongo.py` (offres fictives), `search/indexer/sync.py` (indexeur),
`search/indexer/es_index.py` (création de l'index et de l'alias).

### Chargement des offres fictives

`tools/seed_mongo.py` remplace le scraper pendant le développement : il valide chaque offre de
`contracts/fixtures/offers_valid.json` contre `contracts/offer.schema.json`, puis l'écrit dans `offers`.

- **Tout ou rien :** une seule offre invalide arrête le script avant toute écriture. Une base à moitié chargée
  serait plus difficile à comprendre qu'un refus clair.
- **Sans doublon :** écriture par `offer_id` (upsert). Relancer le script remplace les offres au lieu de les recopier.
- **Mêmes index que la collecte**, avec les mêmes noms (`unique_offer_id`, `offer_updated_at`) : MongoDB refuserait
  de créer deux fois le même index sous deux noms différents.

### Trajet d'une offre de MongoDB à Elasticsearch

À chaque passage (toutes les `SYNC_INTERVAL_SECONDS`, 60 s par défaut) :

1. **L'alias `offers` existe-t-il ?** Sinon, création de l'index `offers_AAAAMMJJHHMMSS` avec le mapping, et de
   l'alias qui le désigne. L'API cherche toujours dans `offers`, jamais dans l'index daté : la reconstruction
   peut remplir un nouvel index à côté, puis basculer l'alias sans coupure. Un index neuf est vide : dans ce cas,
   `index:last_sync` est ignoré et toutes les offres sont rechargées.
2. **Où en était-on ?** Lecture de `index:last_sync` dans Redis : le plus grand `updated_at` déjà indexé.
3. **Lecture des nouveautés :** les offres dont `updated_at` est au moins égal à `index:last_sync` moins 5 s.
   Grâce à l'index `offer_updated_at`, MongoDB ne parcourt pas toute la collection.
4. **Écriture en bloc** (`bulk`) avec `_id = offer_id`.
5. **Progression :** `index:last_sync` reçoit le plus grand `updated_at` lu, et `cache:version` augmente si au moins
   une offre est vraiment nouvelle ou modifiée.

### Choix à justifier

| Choix | Pourquoi |
| --- | --- |
| `_id = offer_id` dans Elasticsearch | Indexer deux fois la même offre la **remplace** au lieu de la dupliquer. Tout le reste en découle : relire trop n'est jamais grave |
| `updated_at` comme repère | La collecte ne change `updated_at` que si le contenu change, fusion de sources comprise (promesse du contrat) : c'est le signal « à réindexer » |
| Marge de 5 s | Deux offres écrites dans la même seconde, ou une écriture en cours pendant la lecture, ne sont pas oubliées. Relire quelques offres déjà indexées est sans effet grâce à `_id` |
| `index:last_sync` = plus grand `updated_at` lu, pas l'heure de l'indexeur | On se repère sur les données elles-mêmes : une horloge décalée entre deux conteneurs ne fait rien rater |
| `cache:version` n'augmente que s'il y a du neuf | La marge relit toujours quelques offres : sans ce test, le cache serait invalidé à chaque passage pour rien |
| Comparaison de textes ISO | Les dates du contrat sont du texte ISO en UTC : l'ordre alphabétique est l'ordre chronologique. Le seuil s'arrête à la seconde, donc « …Z » et « ….123+00:00 » sont tous deux trouvés. Une date BSON est aussi acceptée, au cas où |
| Offre refusée par Elasticsearch | Elle est journalisée avec son erreur, les autres sont indexées, et `index:last_sync` n'avance pas : l'offre est retentée au passage suivant et l'erreur reste visible tant qu'elle n'est pas corrigée |

### Ce qui se passe quand un service s'arrête

| Service arrêté | Effet |
| --- | --- |
| Redis | Avertissement dans les journaux, puis synchronisation **complète** à chaque passage. Plus lent, mais aucun doublon grâce à `_id`. Le client Redis n'attend pas : pas de réessais |
| Clé `index:last_sync` effacée | Même chose : tout est relu une fois, puis le suivi reprend |
| MongoDB ou Elasticsearch | Erreur journalisée, nouvel essai au passage suivant. Aucune offre perdue : MongoDB reste la référence |

### Limites connues de l'indexation

- **Une offre supprimée de MongoDB reste cherchable** jusqu'à la prochaine reconstruction (A3) : la synchronisation
  ne voit que les offres présentes. Correction possible : marquer les offres supprimées au lieu de les effacer.
- **Une offre toujours refusée bloque la progression :** tant qu'elle n'est pas corrigée, chaque passage relit tout
  depuis le dernier `index:last_sync`. C'est voulu (l'erreur ne passe pas inaperçue), mais ça coûte des relectures.
- **Avec les 40 offres fictives**, toutes ont le même `updated_at` : chaque passage les relit toutes (marge de 5 s),
  sans rien changer ni invalider le cache. Avec la vraie collecte, les dates sont étalées.

## Reconstruction de l'index depuis MongoDB (A3)

Fichier : `search/indexer/rebuild.py`. Une seule commande, sans aucune requête vers le site source :

```bash
cd search && python -m indexer.rebuild
```

On s'en sert quand l'index a été supprimé, ou quand le mapping, l'analyzer ou les synonymes ont changé : le type
d'un champ déjà créé ne se modifie pas, il faut réindexer.

**À ne pas oublier après un changement de `mapping.json` :** l'indexeur continue de remplir l'index existant avec
l'ancien mapping. Une recherche sur un champ que cet index ne connaît pas renvoie 0 résultat, **sans erreur**
(constaté pendant A4 avec `all_text`).

### Les étapes

1. **Repère :** noter le plus grand `updated_at` de MongoDB, avant de commencer.
2. **Nouvel index** `offers_AAAAMMJJHHMMSS`, à côté de l'ancien qui continue de répondre aux recherches.
3. **Chargement** de toutes les offres de MongoDB.
4. **Vérification :** autant de documents dans l'index que d'offres lues, et aucune offre refusée.
5. **Bascule de l'alias** `offers` : retrait de l'ancien index et ajout du nouveau dans une seule opération.
6. **Suivi :** `index:last_sync` reçoit le repère de l'étape 1 et `cache:version` augmente.
7. **Nettoyage :** suppression de l'ancien index et de ceux laissés par une reconstruction interrompue.

### Choix à justifier

| Choix | Pourquoi |
| --- | --- |
| Un alias plutôt qu'un index supprimé puis recréé | Sans alias, la recherche répondrait une erreur ou des résultats partiels pendant tout le chargement. Testé : des recherches en continu pendant trois reconstructions trouvent toujours 40 offres |
| Vérifier **avant** de basculer | Au moindre problème, le nouvel index est supprimé et l'ancien reste en service : une reconstruction ratée ne casse jamais la recherche |
| Refuser si MongoDB est vide | Une mauvaise base ou un volume effacé viderait sinon la recherche sans prévenir |
| Repère pris **avant** le chargement | Une offre modifiée pendant la reconstruction a un `updated_at` plus récent : la synchronisation suivante la relit |
| `cache:version` augmente toujours | Le classement a pu changer (nouveaux synonymes, nouveau mapping) même si les offres sont identiques |

### Reconstruction et synchronisation en même temps

- **L'index est supprimé alors que `index:last_sync` existe encore :** la synchronisation recharge tout au lieu de
  repartir du repère. Sans cette règle, l'index recréé ne contenait que les dernières offres, sans aucune erreur
  (défaut trouvé et corrigé pendant A3, avec un test).
- **L'alias bascule pendant une synchronisation :** elle a peut-être écrit dans l'ancien index, donc elle n'avance pas
  `index:last_sync` ; le passage suivant relit ces offres.
- **L'index disparaît pendant une écriture :** l'option `require_alias` fait échouer l'écriture. Sans elle,
  Elasticsearch créerait lui-même un index `offers` avec un mapping deviné.

### Limites connues de la reconstruction

- **Une seule à la fois :** deux reconstructions simultanées se supprimeraient leurs index. Correction possible :
  un verrou dans Redis.
- **Place disque :** les deux index coexistent pendant le chargement. Sans effet pour quelques centaines d'offres.
- **Tout est relu :** le temps augmente avec le nombre d'offres. Pour un million d'offres, il faudrait charger en
  parallèle.

## Recherche, filtres et compteurs (A4)

Fichier : `search/api/query_builder.py`. Il transforme les paramètres de `/search` en requête Elasticsearch, puis le
résultat au format de `contracts/fixtures/search_response.json`. Il ne fait aucun appel réseau : c'est `search/api/service.py` qui appelle Elasticsearch.

### Une requête en trois morceaux

| Morceau | Rôle | Effet sur le score |
| --- | --- | --- |
| `must` sur `all_text` | Décide quelles offres sortent | Oui |
| `should` sur `title`, ×3 | Fait remonter les offres dont le titre correspond | Oui |
| `filter` : ville, contrat, télétravail, compétences, durée | Garde ou écarte, oui ou non | **Aucun**, et Elasticsearch peut le mettre en cache |

Le score est calculé par BM25 : un mot compte plus s'il est rare dans l'index, s'il revient souvent dans l'offre et si
le champ est court.

### Choix à justifier

| Choix | Pourquoi |
| --- | --- |
| Champ `all_text` | Dans « stage data python Paris », « Paris » est dans la ville, « python » dans les compétences et « data » dans le titre. En cherchant champ par champ, on ne peut pas exiger que tous les mots soient présents dans l'offre |
| `minimum_should_match: 3<75%` | Jusqu'à 3 mots, tous sont exigés ; au-delà, 75 % suffisent. Si un seul mot suffisait, « stage data Paris » renverrait les 40 offres sur 40 (mesuré). Si tous étaient toujours exigés, une requête longue ne trouverait souvent rien |
| Titre ×3 | Une offre titrée « Data Engineer » est plus pertinente qu'une offre qui cite ces mots. Valeur de départ, à régler sur les vraies offres (I3) |
| Villes, contrats, télétravail : **OU** ; compétences : **ET** | Une offre n'a qu'une ville : Paris ET Lyon ne donnerait rien. Elle a plusieurs compétences : cocher python et docker, c'est vouloir les deux |
| Compteurs sur les résultats filtrés | C'est le comportement de l'exemple du contrat : avec le filtre « stage », il ne reste que `stage: 36` |
| Tri : score, puis date, puis `offer_id` | `offer_id` départage les ex aequo. Sans lui, une offre pourrait apparaître sur deux pages, ou sur aucune |
| Sans texte : les plus récentes d'abord | Toutes les offres ont alors le même score, donc c'est la date qui classe |
| 50 offres par page au plus, 10 000 au total | 50 est fixé par le contrat, 10 000 est la limite d'Elasticsearch pour ce type de pagination |

### Comment les compteurs sont vérifiés

Les tests recalculent chaque compteur en Python, sans Elasticsearch, pour 11 combinaisons de filtres, et comparent.
Ils comparent aussi le total et les compteurs avec l'exemple écrit par Célya dans le contrat.
Les compteurs sont exacts parce que l'index n'a qu'un shard : avec plusieurs, l'agrégation `terms` peut être approchée.

### Limites connues de la recherche

- **Cocher « Paris » fait disparaître les autres villes des compteurs.** Pour en ajouter une, il faut décocher.
  Correction possible : calculer chaque compteur sans son propre filtre (`post_filter`), en changeant l'exemple du contrat.
- **Une offre sans durée connue disparaît dès qu'on filtre par durée.** On préfère ne pas promettre une durée inconnue.
- **« télétravail » tapé dans la barre** ne cherche que ce mot dans le texte : l'information fiable est le filtre.
- **Une requête faite seulement de mots vides** (« de la ») ne trouve rien.

## Fautes de frappe, suggestions et surlignage (A5)

Fichiers : `search/api/query_builder.py` (requêtes) et `search/api/service.py` (appels : `search_offers` et
`suggest_titles`, que l'API utilisera en A6).

### Tolérance aux fautes de frappe

Avant de chercher, une petite requête pose deux questions pour chaque mot de 3 lettres ou plus :

1. **Ce mot trouve-t-il des offres à lui seul ?** Si oui, on n'y touche pas.
2. **Sinon, quel mot de l'index lui ressemble ?** (`term suggester` d'Elasticsearch.) Une faute est admise dès
   3 lettres, deux dès 6 lettres ; deux lettres inversées comptent pour une faute. La première lettre doit être juste.

La recherche normale part ensuite avec le texte corrigé : « ingenieur dta » devient « ingenieur data ».

**Pourquoi pas `fuzziness: AUTO`, la méthode habituelle ?** Elle élargit **tous** les mots, même justes. Mesuré avant
de choisir, sur trois offres de test :

| Requête | `fuzziness: AUTO` | Correction des mots inconnus |
| --- | --- | --- |
| Paris | Trouve aussi une offre de Lyon, **en premier**, à cause de « parc » et « part » | Seulement l'offre de Paris |
| ingenieur dta | Rien : la règle de synonymes « ingénieur data » ne reconnaît pas « dta » | Les offres Data Engineer |
| pyhton | Trouve « python » | Trouve « python » |

Les compteurs restent justes eux aussi, puisqu'aucune offre sans rapport n'entre dans les résultats.

Quand un mot a été corrigé, la réponse contient un champ de plus, `corrected_q`, pour que l'interface puisse afficher
« Résultats pour… ». Ce champ facultatif n'est pas dans l'exemple du contrat ; il est absent s'il n'y a pas de correction.

### Surlignage

Les mots trouvés sont entourés de `<mark>` dans le titre et dans deux extraits de la description.

- **Il suit l'analyzer :** « ingenieur » surligne « Ingénieurs », « IA » surligne « AI ».
- **Sécurité :** le texte des offres vient du web. `encoder: html` neutralise ses balises (`<script>` devient
  `&lt;script&gt;`) : seuls nos `<mark>` sont actifs. C'est aussi pourquoi « H/F » arrive sous la forme `H&#x2F;F`,
  que le navigateur affiche normalement.
- **Le texte seul est surligné**, pas les filtres cochés.

### Suggestions

`title.suggest` est de type `search_as_you_type` : Elasticsearch prépare les débuts de mots à l'indexation, donc la
réponse est rapide à chaque lettre tapée. Tous les mots tapés doivent être dans le titre, le dernier peut être
incomplet : « data eng » propose « Stage Data Engineer ». Il faut 2 caractères au moins, et 8 suggestions sortent au
plus. Les titres identiques, avec ou sans « (H/F) », ne sont proposés qu'une fois.

### Limites connues d'A5

- **Un mot juste mais absent de l'index peut être « corrigé » à tort :** « scala » deviendrait « scale » si seul ce mot
  était présent. `corrected_q` sert à le montrer à l'utilisateur.
- **Une faute déjà présente dans une offre** n'est pas corrigée : pour l'index, ce mot existe.
- **La première lettre doit être juste :** « oython » ne trouve pas « python ». L'autoriser ajouterait beaucoup de
  corrections absurdes.
- **Une correction s'affiche sans accents**, comme les mots sont indexés.
- **Les suggestions ne corrigent pas les fautes** et ne viennent que des titres.
