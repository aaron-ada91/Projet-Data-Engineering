"""Construction des requêtes Elasticsearch de /search et /suggest, et mise en forme de leurs réponses.

Aucun appel réseau ici : des paramètres en entrée, un dictionnaire en sortie. C'est service.py qui appelle
Elasticsearch, dans cet ordre : correction des fautes, recherche.

- Le texte (q) décide quelles offres sortent et calcule leur score.
- Les filtres répondent oui ou non, sans toucher au score.
- Les compteurs portent sur les offres trouvées, texte et filtres compris.
"""

import re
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

# Fautes de frappe : on ne corrige ni les mots de 1 ou 2 lettres, ni au-delà des 12 premiers mots.
MIN_CORRECTED_LENGTH = 3
MAX_CORRECTED_WORDS = 12

MIN_SUGGEST_LENGTH = 2
MAX_SUGGESTIONS = 8
GENDER_MARK = re.compile(r"\s*[(\[]?\b[HF]\s*/\s*[HF]\b[)\]]?", re.IGNORECASE)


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


def highlight(q: str) -> dict:
    """Entoure les mots trouvés de <mark> dans le titre entier et dans 2 extraits de la description."""
    return {
        # Le texte des offres vient du web : « html » neutralise ses balises, seuls nos <mark> sont actifs.
        "encoder": "html",
        "pre_tags": ["<mark>"],
        "post_tags": ["</mark>"],
        # La requête porte sur all_text, mais on surligne title et description.
        "require_field_match": False,
        # Le texte seul : une ville ou une compétence cochée dans les filtres n'est pas surlignée.
        "highlight_query": {"bool": text_query(q)},
        "fields": {
            "title": {"number_of_fragments": 0},
            "description": {"number_of_fragments": 2, "fragment_size": 160},
        },
    }


def build_search(params: SearchParams) -> dict:
    """Renvoie les arguments à passer à es.search()."""
    request = {
        "query": {"bool": {**text_query(params.q), "filter": filters(params)}},
        "aggs": {name: {"terms": {"field": name, "size": size}} for name, size in FACETS.items()},
        "sort": sort_clauses(params.sort),
        "from_": (params.page - 1) * params.size,
        "size": params.size,
        "track_total_hits": True,
        "track_scores": True,
    }
    if params.q.strip():
        request["highlight"] = highlight(params.q)
    return request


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


# --- Correction des fautes de frappe ----------------------------------------------------------------

def words_to_check(q: str) -> list[str]:
    words = [w for w in re.findall(r"\w+", q) if len(w) >= MIN_CORRECTED_LENGTH and not w.isdigit()]
    return list(dict.fromkeys(words))[:MAX_CORRECTED_WORDS]


def build_correction(q: str) -> dict | None:
    """Pour chaque mot : trouve-t-il des offres à lui seul ? Et quel mot de l'index lui ressemble ?

    Une faute (lettre oubliée, ajoutée, changée ou deux lettres inversées) est admise dès 3 lettres, deux dès
    6 lettres. La première lettre doit être juste.
    """
    words = words_to_check(q)
    if not words:
        return None
    suggest, found = {}, {}
    for i, word in enumerate(words):
        # zero_terms_query : un mot vide (« avec ») n'est pas une faute.
        found[f"w{i}"] = {"match": {"all_text": {"query": word, "zero_terms_query": "all"}}}
        for name, max_edits, min_length in (("one", 1, MIN_CORRECTED_LENGTH), ("two", 2, 6)):
            suggest[f"w{i}_{name}"] = {
                "text": word,
                "term": {
                    "field": "all_text.words",
                    "suggest_mode": "missing",
                    "max_edits": max_edits,
                    "min_word_length": min_length,
                    "prefix_length": 1,
                    "size": 1,
                },
            }
    return {"size": 0, "aggs": {"found": {"filters": {"filters": found}}}, "suggest": suggest}


def apply_correction(q: str, result) -> str:
    """Remplace dans q les mots qui ne trouvent rien par le mot le plus proche de l'index."""
    found = result["aggregations"]["found"]["buckets"]
    corrections = {}
    for i, word in enumerate(words_to_check(q)):
        if found[f"w{i}"]["doc_count"] > 0:
            continue
        for name in ("one", "two"):
            options = [option for entry in result["suggest"][f"w{i}_{name}"] for option in entry["options"]]
            if options:
                corrections[word] = options[0]["text"]
                break
    return re.sub(r"\w+", lambda match: corrections.get(match.group(), match.group()), q)


# --- Suggestions pendant la frappe ------------------------------------------------------------------

def build_suggest(q: str) -> dict:
    """Titres contenant tous les mots tapés, le dernier pouvant être incomplet."""
    q = q.strip()
    if len(q) < MIN_SUGGEST_LENGTH:
        raise ValueError(f"q doit contenir au moins {MIN_SUGGEST_LENGTH} caractères")
    return {
        "query": {
            "multi_match": {
                "query": q,
                "type": "bool_prefix",
                "operator": "and",
                "fields": ["title.suggest", "title.suggest._2gram", "title.suggest._3gram"],
            }
        },
        # Un seul résultat par titre : dix offres « Stage Data Engineer » font une seule suggestion.
        "collapse": {"field": "title.raw"},
        # Un peu plus que nécessaire : des titres deviennent identiques une fois « (H/F) » retiré.
        "size": MAX_SUGGESTIONS * 3,
        "source": ["title"],
    }


def format_suggestions(result) -> dict:
    titles = {}
    for hit in result["hits"]["hits"]:
        title = " ".join(GENDER_MARK.sub(" ", hit["_source"]["title"]).split())
        titles.setdefault(title.casefold(), title)
    return {"suggestions": list(titles.values())[:MAX_SUGGESTIONS]}
