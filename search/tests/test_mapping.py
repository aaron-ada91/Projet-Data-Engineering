"""Tâche A1 : mapping explicite et analyzer français.

Critères du plan : un champ inconnu est refusé ; singulier et pluriel se retrouvent.
"""

import copy

import pytest
from elasticsearch import BadRequestError, helpers

from indexer.mapping import index_body, load_synonyms


def tokens(es, index, text, analyzer="french_text"):
    result = es.indices.analyze(index=index, analyzer=analyzer, text=text)
    return [t["token"] for t in result["tokens"]]


# --- Mapping strict -------------------------------------------------------------------------------

def test_mapping_is_strict():
    mappings = index_body()["mappings"]
    assert mappings["dynamic"] == "strict"
    assert mappings["properties"]["sources"]["dynamic"] == "strict"


def test_unknown_field_is_refused(es, offers_index, valid_offers):
    offer = copy.deepcopy(valid_offers[0])
    offer["champ_inconnu"] = "valeur"
    with pytest.raises(BadRequestError) as error:
        es.index(index=offers_index, id=offer["offer_id"], document=offer)
    assert "strict_dynamic_mapping_exception" in str(error.value)


def test_unknown_field_in_sources_is_refused(es, offers_index, valid_offers):
    offer = copy.deepcopy(valid_offers[0])
    offer["sources"][0]["champ_inconnu"] = "valeur"
    with pytest.raises(BadRequestError):
        es.index(index=offers_index, id=offer["offer_id"], document=offer)


def test_every_contract_field_is_mapped(valid_offers):
    """Le mapping couvre exactement les champs du contrat : ni oubli, ni champ en trop."""
    properties = index_body()["mappings"]["properties"]
    # all_text est interne à l'index : rempli par copy_to, il n'existe ni dans MongoDB ni dans les réponses.
    assert set(properties) - {"all_text"} == set(valid_offers[0])
    assert set(properties["sources"]["properties"]) == set(valid_offers[0]["sources"][0])


def test_all_valid_fixtures_are_accepted(es, offers_index, valid_offers):
    actions = ({"_index": offers_index, "_id": o["offer_id"], "_source": o} for o in valid_offers)
    indexed, errors = helpers.bulk(es, actions, refresh=True, raise_on_error=False)
    assert errors == []
    assert es.count(index=offers_index)["count"] == len(valid_offers)


# --- Analyzer français ------------------------------------------------------------------------

@pytest.mark.parametrize(
    "a, b",
    [
        ("ingénieur", "ingénieurs"),
        ("analyste", "analystes"),
        ("donnée", "données"),
        ("données", "donnees"),            # accents retirés
        ("l'ingénieur", "ingénieur"),      # élision
        ("Développeur", "développeur"),    # minuscules
    ],
)
def test_variants_give_the_same_tokens(es, offers_index, a, b):
    assert tokens(es, offers_index, a) == tokens(es, offers_index, b)


def test_stop_words_are_removed(es, offers_index):
    assert tokens(es, offers_index, "le stage de la data") == tokens(es, offers_index, "stage data")


def test_synonyms_apply_at_search_time_only(es, offers_index):
    assert "artificiel" not in tokens(es, offers_index, "IA", analyzer="french_text")
    assert "artificiel" in tokens(es, offers_index, "IA", analyzer="french_search")


def test_synonyms_ignore_accents(es, offers_index):
    with_accent = tokens(es, offers_index, "ingénieur données", analyzer="french_search")
    without_accent = tokens(es, offers_index, "ingenieur donnees", analyzer="french_search")
    assert with_accent == without_accent
    engineer = tokens(es, offers_index, "engineer")[0]
    assert engineer in with_accent  # « data engineer » ajouté par le synonyme


@pytest.mark.parametrize("text", ["AI", "ai", "Ai", "IA"])
def test_ai_is_understood_as_ia(es, offers_index, text):
    assert tokens(es, offers_index, text) == ["ia"]


def test_verb_avoir_is_still_a_stop_word(es, offers_index):
    assert tokens(es, offers_index, "j'ai") == []
    assert tokens(es, offers_index, "maison") == tokens(es, offers_index, "maisons")  # « ai » dans un mot : intact


@pytest.mark.parametrize("text, expected", [("C++", "cplusplus"), ("c++,", "cplusplus"), ("C#", "csharp")])
def test_cpp_and_csharp_survive_in_text(es, offers_index, text, expected):
    [token] = tokens(es, offers_index, text)
    assert [token] == tokens(es, offers_index, expected)
    assert [token] != tokens(es, offers_index, "c")


def test_synonym_file_is_parsed():
    rules = load_synonyms()
    assert rules, "synonyms.txt ne doit pas être vide"
    assert not any(rule.startswith("#") for rule in rules)


# --- Champs keyword --------------------------------------------------------------------------

def test_skills_keep_cpp_and_csharp(es, offers_index, valid_offers):
    offer = copy.deepcopy(valid_offers[0])
    offer["skills"] = ["c#", "c++", "python"]
    es.index(index=offers_index, id=offer["offer_id"], document=offer, refresh=True)
    for skill in ("c++", "c#"):
        hits = es.search(index=offers_index, query={"term": {"skills": skill}})["hits"]["total"]["value"]
        assert hits == 1


def test_city_facet_counts_whole_values(es, offers_index, valid_offers):
    """Une ville en keyword est comptée entière : « Le Havre » n'est pas découpé en deux mots."""
    offer = copy.deepcopy(valid_offers[0])
    offer["city"] = "Le Havre"
    es.index(index=offers_index, id=offer["offer_id"], document=offer, refresh=True)
    result = es.search(index=offers_index, size=0, aggs={"villes": {"terms": {"field": "city"}}})
    buckets = {b["key"] for b in result["aggregations"]["villes"]["buckets"]}
    assert buckets == {"Le Havre"}


def test_title_suggest_matches_prefix(es, offers_index, valid_offers):
    helpers.bulk(
        es,
        ({"_index": offers_index, "_id": o["offer_id"], "_source": o} for o in valid_offers),
        refresh=True,
    )
    result = es.search(
        index=offers_index,
        query={
            "multi_match": {
                "query": "stage data eng",
                "type": "bool_prefix",
                "fields": ["title.suggest", "title.suggest._2gram", "title.suggest._3gram"],
            }
        },
    )
    assert result["hits"]["hits"][0]["_source"]["title"] == "Stage Data Engineer (H/F)"
