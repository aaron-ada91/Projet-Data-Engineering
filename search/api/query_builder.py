"""Construction de la requête Elasticsearch de /search et mise en forme de sa réponse.

Aucun appel réseau ici : des paramètres en entrée, un dictionnaire en sortie. L'API (A6) fait l'appel.

    es.search(index="offers", **build_search(params))  ->  format_response(resultat, params)

- Le texte (q) décide quelles offres sortent et calcule leur score.
- Les filtres répondent oui ou non, sans toucher au score.
- Les compteurs portent sur les offres trouvées, texte et filtres compris.
"""

from dataclasses import dataclass, field

SORTS = ("relevance", "date")
MAX_SIZE = 50
# Limite d'Elasticsearch (index.max_result_window) : au-delà, la pagination par page est refusée.
MAX_RESULT_WINDOW = 10_000

TITLE_BOOST = 3
# Jusqu'à 3 mots, tous sont exigés ; au-delà, 75 % suffisent (arrondi en dessous : 3 sur 4, 3 sur 5, 4 sur 6).
MINIMUM_SHOULD_MATCH = "3<75%"

# Compteurs renvoyés et nombre maximal de valeurs pour chacun.
FACETS = {"city": 50, "remote": 10, "contract_type": 10, "skills": 30}


@dataclass(frozen=True)
class SearchParams:
    q: str = ""
    city: list[str] = field(default_factory=list)
    contract_type: list[str] = field(default_factory=list)
    remote: list[str] = field(default_factory=list)
    skills: list[str] = field(default_factory=list)
    duration_min: int | None = None
    duration_max: int | None = None
    sort: str = "relevance"
    page: int = 1
    size: int = 10

    def __post_init__(self):
        if self.sort not in SORTS:
            raise ValueError(f"sort doit valoir {' ou '.join(SORTS)}")
        if self.page < 1:
            raise ValueError("page commence à 1")
        if not 1 <= self.size <= MAX_SIZE:
            raise ValueError(f"size doit être compris entre 1 et {MAX_SIZE}")
        if self.page * self.size > MAX_RESULT_WINDOW:
            raise ValueError(f"impossible d'aller au-delà de {MAX_RESULT_WINDOW} résultats")
        if None not in (self.duration_min, self.duration_max) and self.duration_min > self.duration_max:
            raise ValueError("duration_min dépasse duration_max")


def text_query(q: str) -> dict:
    """all_text choisit les offres, title fait remonter celles dont le titre correspond."""
    q = q.strip()
    if not q:
        return {"must": [{"match_all": {}}]}
    return {
        "must": [
            {
                "match": {
                    "all_text": {
                        "query": q,
                        "minimum_should_match": MINIMUM_SHOULD_MATCH,
                        # « data engineer » : les deux mots, pas forcément côte à côte.
                        "auto_generate_synonyms_phrase_query": False,
                    }
                }
            }
        ],
        "should": [{"match": {"title": {"query": q, "boost": TITLE_BOOST}}}],
    }


def filters(params: SearchParams) -> list[dict]:
    clauses = []
    # Plusieurs villes, contrats ou modes de télétravail : l'un OU l'autre (une offre n'en a qu'un).
    for name in ("city", "contract_type", "remote"):
        values = getattr(params, name)
        if values:
            clauses.append({"terms": {name: list(values)}})
    # Plusieurs compétences : toutes exigées, « python » ET « docker ».
    clauses += [{"term": {"skills": skill}} for skill in params.skills]

    duration = {}
    if params.duration_min is not None:
        duration["gte"] = params.duration_min
    if params.duration_max is not None:
        duration["lte"] = params.duration_max
    if duration:
        clauses.append({"range": {"duration_months": duration}})
    return clauses


def sort_clauses(sort: str) -> list[dict]:
    newest = {"published_at": {"order": "desc", "missing": "_last"}}
    best = {"_score": {"order": "desc"}}
    # offer_id départage les ex aequo : sans lui, une offre pourrait sortir sur deux pages, ou sur aucune.
    tie_breaker = {"offer_id": {"order": "asc"}}
    return [newest, best, tie_breaker] if sort == "date" else [best, newest, tie_breaker]


def build_search(params: SearchParams) -> dict:
    """Renvoie les arguments à passer à es.search()."""
    return {
        "query": {"bool": {**text_query(params.q), "filter": filters(params)}},
        "aggs": {name: {"terms": {"field": name, "size": size}} for name, size in FACETS.items()},
        "sort": sort_clauses(params.sort),
        "from_": (params.page - 1) * params.size,
        "size": params.size,
        "track_total_hits": True,
        "track_scores": True,
    }


def format_response(result, params: SearchParams) -> dict:
    """Met le résultat d'Elasticsearch au format de contracts/fixtures/search_response.json."""
    return {
        "total": result["hits"]["total"]["value"],
        "page": params.page,
        "size": params.size,
        "took_ms": result["took"],
        "cached": False,
        "hits": [
            {**hit["_source"], "score": hit["_score"], "highlight": hit.get("highlight", {})}
            for hit in result["hits"]["hits"]
        ],
        "facets": {
            name: [{"value": b["key"], "count": b["doc_count"]} for b in result["aggregations"][name]["buckets"]]
            for name in FACETS
        },
    }
