"""Tâche A5 : tolérance aux fautes de frappe, suggestions et surlignage.

Critère du plan : « ingenieur dta » trouve « ingénieur data ».
"""

import copy

import pytest

from api.query_builder import MAX_SUGGESTIONS, SearchParams
from api.service import search_offers, suggest_titles


@pytest.fixture
def search(es, loaded_index):
    return lambda **kwargs: search_offers(es, loaded_index, SearchParams(**kwargs))


@pytest.fixture
def index_offers(es, offers_index, valid_offers):
    """Indexe des variantes de l'offre n°1, neutre, pour des cas absents des offres fictives."""

    def run(*variants):
        neutral = dict(title="Offre", description="Une mission longue et variée au sein de nos équipes.", company=None,
                       city=None, skills=[])
        for i, variant in enumerate(variants):
            offer = {**copy.deepcopy(valid_offers[1]), **neutral, **variant, "offer_id": f"{i:064x}"}
            es.index(index=offers_index, id=offer["offer_id"], document=offer, refresh=True)
        return offers_index

    return run


# --- Fautes de frappe ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "typed, corrected, title",
    [
        ("ingenieur dta", "ingenieur data", "Data Engineer"),  # critère du plan, avec les offres fictives
        ("pyhton", "python", None),
        ("statisticein", "statisticien", "Statisticien"),
        ("lerning", "learning", "Machine Learning"),
        ("Stage, pyhton (Pariss)", "Stage, python (paris)", None),  # la ponctuation est conservée
    ],
)
def test_typo_gives_the_results_of_the_right_spelling(search, typed, corrected, title):
    result, expected = search(q=typed), search(q=corrected)
    assert result["corrected_q"] == corrected
    assert result["total"] == expected["total"] > 0
    assert result["hits"] == expected["hits"] and result["facets"] == expected["facets"]
    if title:
        assert title in result["hits"][0]["title"]


@pytest.mark.parametrize("typed, right", [("data enginer", "data engineer"), ("machin learning", "machine learning")])
def test_typo_with_the_same_root_needs_no_correction(search, typed, right):
    """La racinisation suffit déjà : « enginer » et « engineer » donnent le même jeton."""
    result = search(q=typed)
    assert "corrected_q" not in result
    assert result["hits"] == search(q=right)["hits"] != []


def test_plan_criterion_on_a_french_title(es, index_offers):
    index = index_offers({"title": "Stage ingénieur data"}, {"title": "Stage comptabilité"})
    result = search_offers(es, index, SearchParams(q="ingenieur dta"))
    assert [h["title"] for h in result["hits"]] == ["Stage ingénieur data"]


@pytest.mark.parametrize(
    "q",
    ["data engineer", "ingénieurs données", "analyste", "stagiaire", "ml", "AI", "C++", "stage avec python", "plomberie",
     "2027", ""],
)
def test_correct_or_unknown_words_are_left_alone(search, q):
    assert "corrected_q" not in search(q=q)


def test_existing_word_is_never_widened(es, index_offers):
    """Avec fuzziness AUTO sur tous les mots, « Paris » trouvait aussi « parc » et « part »."""
    index = index_offers({"title": "À Paris", "city": "Paris"}, {"description": "Une équipe à part entière, près du parc."})
    result = search_offers(es, index, SearchParams(q="Paris"))
    assert [h["title"] for h in result["hits"]] == ["À Paris"]


def test_correction_keeps_the_filters(search):
    result = search(q="pyhton", city=["Paris"], size=50)
    assert result["total"] > 0 and {h["city"] for h in result["hits"]} == {"Paris"}


# --- Surlignage --------------------------------------------------------------------------------

def test_highlight_marks_title_and_description(search):
    highlight = search(q="data engineer", size=1)["hits"][0]["highlight"]
    assert highlight["title"] == ["Stage <mark>Data</mark> <mark>Engineer</mark> (H&#x2F;F)"]  # « / » protégé
    assert "<mark>Data</mark>" in highlight["description"][0]


def test_highlight_follows_the_analyzer(es, index_offers):
    """Pluriel, accents, C++ : on surligne le mot de l'offre, pas celui de la requête."""
    index = index_offers({"title": "Ingénieurs C++"})
    highlight = search_offers(es, index, SearchParams(q="ingenieur c++"))["hits"][0]["highlight"]
    assert highlight["title"] == ["<mark>Ingénieurs</mark> <mark>C++</mark>"]


def test_highlight_works_on_the_corrected_word(search):
    assert "<mark>python</mark>" in search(q="pyhton", size=1)["hits"][0]["highlight"]["description"][0]


def test_highlight_ignores_filters_and_empty_queries(search):
    assert search(size=1)["hits"][0]["highlight"] == {}
    marked = str(search(q="engineer", skills=["python"], size=1)["hits"][0]["highlight"])
    assert "<mark>" in marked and "<mark>python" not in marked


def test_html_in_an_offer_is_neutralised(es, index_offers):
    index = index_offers({"title": "Kafka <script>alert(1)</script>"})
    [title] = search_offers(es, index, SearchParams(q="kafka"))["hits"][0]["highlight"]["title"]
    assert "<script>" not in title and title.startswith("<mark>Kafka</mark> &lt;script&gt;")


# --- Suggestions --------------------------------------------------------------------------------

@pytest.mark.parametrize("q", ["da", "data eng", "stage data e", "ENGINEER da"])
def test_suggestions_contain_every_typed_word(es, loaded_index, q):
    suggestions = suggest_titles(es, loaded_index, q)["suggestions"]
    assert "Stage Data Engineer" in suggestions
    for title in suggestions:
        words = title.lower().split()
        assert all(any(word.startswith(typed) for word in words) for typed in q.lower().split())


def test_suggestions_are_unique_and_limited(es, index_offers):
    titles = [f"Stage métier{i} (H/F)" for i in range(12)] + ["Stage Data (H/F)", "Stage Data H/F", "Stage data [F/H]"]
    index = index_offers(*({"title": t} for t in titles))
    assert len(suggest_titles(es, index, "stage")["suggestions"]) == MAX_SUGGESTIONS
    assert len(suggest_titles(es, index, "data")["suggestions"]) == 1
    assert len(suggest_titles(es, index, "metier1")["suggestions"]) == 3  # sans accent : métier1, 10 et 11


def test_no_suggestion_for_unknown_text(es, loaded_index):
    assert suggest_titles(es, loaded_index, "plomb") == {"suggestions": []}


@pytest.mark.parametrize("q", ["", "d", " d "])
def test_suggest_needs_two_characters(es, loaded_index, q):
    with pytest.raises(ValueError):
        suggest_titles(es, loaded_index, q)
