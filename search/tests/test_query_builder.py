"""Tâche A4 : recherche plein texte, filtres, compteurs, tri et pagination.

Critère du plan : filtres combinables ; compteurs égaux à un calcul manuel.
"""

import copy
import json
from collections import Counter

import pytest

from api.query_builder import FACETS, SearchParams, build_search, format_response
from conftest import FIXTURES_DIR


@pytest.fixture
def search(es, loaded_index):
    def run(**kwargs):
        params = SearchParams(**kwargs)
        return format_response(es.search(index=loaded_index, **build_search(params)), params)

    return run


def expected_offers(offers, city=(), contract_type=(), remote=(), skills=(), duration_min=None, duration_max=None):
    """Le calcul manuel : les mêmes règles, écrites en Python sans Elasticsearch."""

    def keep(o):
        months = o["duration_months"]
        return (
            (not city or o["city"] in city)
            and (not contract_type or o["contract_type"] in contract_type)
            and (not remote or o["remote"] in remote)
            and all(skill in o["skills"] for skill in skills)
            and (duration_min is None or (months is not None and months >= duration_min))
            and (duration_max is None or (months is not None and months <= duration_max))
        )

    return [o for o in offers if keep(o)]


def manual_facets(offers):
    counts = {name: Counter(o[name] for o in offers) for name in ("city", "remote", "contract_type")}
    counts["skills"] = Counter(skill for o in offers for skill in o["skills"])
    return counts


# --- Filtres et compteurs ---------------------------------------------------------------------

@pytest.mark.parametrize(
    "criteria",
    [
        {},
        {"city": ["Paris"]},
        {"city": ["Paris"], "contract_type": ["stage"]},
        {"city": ["Paris", "Lyon"]},
        {"contract_type": ["alternance", "other"]},
        {"remote": ["full"], "contract_type": ["stage"]},
        {"skills": ["python", "docker"]},
        {"duration_min": 5},
        {"duration_min": 4, "duration_max": 5},
        {"city": ["Lyon", "Nantes"], "remote": ["partial", "full"], "skills": ["python"], "duration_max": 6},
        {"city": ["Atlantide"]},
    ],
    ids=str,
)
def test_filters_and_counts_match_a_manual_calculation(search, valid_offers, criteria):
    expected = expected_offers(valid_offers, **criteria)
    result = search(size=50, **criteria)

    assert result["total"] == len(expected)
    assert {h["offer_id"] for h in result["hits"]} == {o["offer_id"] for o in expected}
    for name, counts in manual_facets(expected).items():
        assert {f["value"]: f["count"] for f in result["facets"][name]} == counts


def test_counts_follow_the_text_query(search):
    result = search(q="statisticien", size=50)
    assert 0 < result["total"] < 40
    for name, counts in manual_facets(result["hits"]).items():
        assert {f["value"]: f["count"] for f in result["facets"][name]} == counts


def test_filters_do_not_change_the_score(search):
    everywhere = {h["offer_id"]: h["score"] for h in search(q="data engineer", size=50)["hits"]}
    in_paris = search(q="data engineer", city=["Paris"], size=50)["hits"]
    assert in_paris
    assert all(h["score"] == pytest.approx(everywhere[h["offer_id"]]) for h in in_paris)


def test_response_matches_the_contract_example(search):
    """Même recherche que contracts/fixtures/search_response.json : filtre « stage », 5 offres par page."""
    example = json.loads((FIXTURES_DIR / "search_response.json").read_text(encoding="utf-8"))
    result = search(contract_type=["stage"], size=5)

    assert set(result) == set(example)
    assert set(result["hits"][0]) == set(example["hits"][0])
    assert result["total"] == example["total"]
    assert set(result["facets"]) == set(example["facets"]) == set(FACETS)
    for name in FACETS:
        as_dict = lambda facet: {f["value"]: f["count"] for f in facet}
        assert as_dict(result["facets"][name]) == as_dict(example["facets"][name])


# --- Plein texte --------------------------------------------------------------------------------

@pytest.mark.parametrize(
    "q, title",
    [
        ("data engineer", "Data Engineer"),
        ("ingénieur données", "Data Engineer"),
        ("INGENIEURS DONNEES", "Data Engineer"),
        ("analyste data", "Data Analyst"),
        ("statisticiens", "Statisticien"),
        ("ml engineer", "Machine Learning Engineer"),
        ("AI engineer", "AI Engineer"),
        ("ai engineer", "AI Engineer"),
        ("IA engineer", "AI Engineer"),
    ],
)
def test_first_results_have_the_expected_title(search, q, title):
    hits = search(q=q, size=3)["hits"]
    assert len(hits) == 3
    assert all(title in h["title"] for h in hits)


def test_demo_query_mixes_title_skill_and_city(search):
    """« stage data python Paris » : la ville et la compétence sont dans d'autres champs que le titre."""
    first = search(q="stage data python Paris", size=1)["hits"][0]
    assert first["city"] == "Paris" and "python" in first["skills"] and "Data" in first["title"]


def test_short_query_requires_every_word(search, valid_offers):
    result = search(q="stage data Paris", size=50)
    assert 0 < result["total"] < 40
    assert {h["city"] for h in result["hits"]} == {"Paris"}


def test_title_match_ranks_above_description_match(es, offers_index, valid_offers):
    in_title, in_description = copy.deepcopy(valid_offers[1]), copy.deepcopy(valid_offers[2])
    in_title["title"] = "Stage Kafka"
    in_description["description"] += " Vous utiliserez Kafka, encore Kafka et toujours Kafka."
    for offer in (in_title, in_description):
        es.index(index=offers_index, id=offer["offer_id"], document=offer, refresh=True)
    hits = es.search(index=offers_index, **build_search(SearchParams(q="kafka")))["hits"]["hits"]
    assert [h["_id"] for h in hits] == [in_title["offer_id"], in_description["offer_id"]]


def test_cpp_is_found_from_the_search_bar(es, offers_index, valid_offers):
    cpp, csharp = copy.deepcopy(valid_offers[1]), copy.deepcopy(valid_offers[2])
    cpp["skills"], csharp["skills"] = ["c++"], ["c#"]
    for offer in (cpp, csharp):
        es.index(index=offers_index, id=offer["offer_id"], document=offer, refresh=True)
    for q, offer in (("C++", cpp), ("stage c#", csharp)):
        hits = es.search(index=offers_index, **build_search(SearchParams(q=q)))["hits"]["hits"]
        assert [h["_id"] for h in hits] == [offer["offer_id"]]


def test_blank_query_returns_everything_newest_first(search):
    result = search(q="   ", size=50)
    dates = [h["published_at"] for h in result["hits"]]
    assert result["total"] == 40
    assert dates == sorted(dates, reverse=True)


def test_unknown_word_finds_nothing(search):
    result = search(q="plomberie")
    assert result["total"] == 0 and result["hits"] == [] and result["facets"]["city"] == []


def test_internal_field_is_not_returned(search):
    assert "all_text" not in search(size=1)["hits"][0]


# --- Tri et pagination ----------------------------------------------------------------------------

def test_sort_by_date(search):
    dates = [h["published_at"] for h in search(q="stage", sort="date", size=50)["hits"]]
    assert dates == sorted(dates, reverse=True)


def test_offer_without_date_comes_last(es, offers_index, valid_offers):
    undated, dated = copy.deepcopy(valid_offers[1]), copy.deepcopy(valid_offers[2])
    undated["published_at"] = None
    for offer in (undated, dated):
        es.index(index=offers_index, id=offer["offer_id"], document=offer, refresh=True)
    hits = es.search(index=offers_index, **build_search(SearchParams(sort="date")))["hits"]["hits"]
    assert [h["_id"] for h in hits] == [dated["offer_id"], undated["offer_id"]]


@pytest.mark.parametrize("sort", ["relevance", "date"])
def test_pages_neither_repeat_nor_miss_an_offer(search, sort):
    seen = [h["offer_id"] for page in range(1, 7) for h in search(sort=sort, page=page, size=7)["hits"]]
    assert len(seen) == len(set(seen)) == 40
    assert search(sort=sort, page=7, size=7)["hits"] == []


@pytest.mark.parametrize(
    "wrong",
    [
        {"size": 0},
        {"size": 51},
        {"page": 0},
        {"sort": "prix"},
        {"page": 201, "size": 50},
        {"duration_min": 6, "duration_max": 4},
    ],
    ids=str,
)
def test_invalid_parameters_are_refused(wrong):
    with pytest.raises(ValueError):
        SearchParams(**wrong)
