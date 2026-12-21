from copy import deepcopy

from ingestion.internships.deduplication import (
    are_cross_source_duplicates,
    find_duplicate,
)


def make_offer(source="pass", source_id="001"):

    return {
        "title": "Stage Data Analyst",
        "company": "Airbus",
        "city": "Toulouse",
        "description": (
            "Analyse de données avec Python et SQL. "
            "Création de tableaux de bord et suivi des indicateurs."
        ),
        "contract_type": "stage",
        "start_date": "2027-04-01",
        "duration_months": 6,
        "sources": [
            {
                "source": source,
                "source_id": source_id,
            }
        ],
    }


def test_cross_source_duplicate():

    first = make_offer("pass", "001")
    second = make_offer("another_platform", "002")

    assert are_cross_source_duplicates(first, second)


def test_description_normalization():

    first = make_offer()
    second = make_offer("another_platform", "002")

    second["description"] = (
        "  " + first["description"].upper() + "  "
    )

    assert are_cross_source_duplicates(first, second)


def test_same_source_not_merged():

    first = make_offer("pass", "001")
    second = make_offer("pass", "002")

    assert not are_cross_source_duplicates(first, second)


def test_different_companies():

    first = make_offer()
    second = make_offer("another_platform", "002")

    second["company"] = "Thales"

    assert not are_cross_source_duplicates(first, second)


def test_different_descriptions():

    first = make_offer()
    second = make_offer("another_platform", "002")

    second["description"] = (
        "Développement de modèles de machine learning "
        "pour la maintenance prédictive des équipements."
    )

    assert not are_cross_source_duplicates(first, second)


def test_missing_company():

    first = make_offer()
    second = make_offer("another_platform", "002")

    second["company"] = None

    assert not are_cross_source_duplicates(first, second)


def test_conflicting_start_dates():

    first = make_offer()
    second = make_offer("another_platform", "002")

    second["start_date"] = "2027-09-01"

    assert not are_cross_source_duplicates(first, second)


def test_ambiguous_duplicates():

    offer = make_offer("pass", "001")

    candidate_one = make_offer("platform_a", "002")
    candidate_two = make_offer("platform_b", "003")

    assert find_duplicate(offer, [candidate_one]) == candidate_one

    assert find_duplicate(
        offer,
        [candidate_one, candidate_two],
    ) is None

    assert find_duplicate(offer, []) is None
