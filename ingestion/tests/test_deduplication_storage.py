import hashlib
import os
from uuid import uuid4

import pytest

from ingestion.internships.storage import MongoRepository


@pytest.fixture
def repository():

    uri = os.getenv("MONGO_TEST_URI")

    if not uri:
        pytest.skip("MONGO_TEST_URI not configured")

    database = f"internship_search_test_dedup_{uuid4().hex}"

    repo = MongoRepository(uri=uri, database=database)

    try:
        repo.ping()
        repo.ensure_indexes()
        yield repo
    finally:
        repo.client.drop_database(database)
        repo.close()


def make_offer(source="pass", source_id="001"):

    timestamp = "2026-12-21T10:00:00+00:00"

    return {
        "schema_version": 1,
        "offer_id": hashlib.sha256(
            f"{source}:{source_id}".encode("utf-8")
        ).hexdigest(),
        "title": "Stage Data Analyst",
        "company": "Airbus",
        "description": (
            "Analyse de données avec Python et SQL. "
            "Création de tableaux de bord et suivi des indicateurs."
        ),
        "city": "Toulouse",
        "remote": "unknown",
        "contract_type": "stage",
        "duration_months": 6,
        "start_date": "2027-04-01",
        "salary_monthly_eur": None,
        "skills": ["python", "sql"],
        "published_at": "2026-12-20",
        "sources": [
            {
                "source": source,
                "source_id": source_id,
                "url": f"https://example.org/{source}/{source_id}",
                "first_seen_at": timestamp,
            }
        ],
        "first_seen_at": timestamp,
        "last_seen_at": timestamp,
        "updated_at": timestamp,
    }


def test_cross_source_merge(repository):

    first = make_offer("pass", "001")
    second = make_offer("platform_b", "002")

    assert repository.store_offer(first) == "inserted"
    assert repository.store_offer(second) == "merged"

    assert repository.offers.count_documents({}) == 1

    saved = repository.offers.find_one(
        {"offer_id": first["offer_id"]}
    )

    assert len(saved["sources"]) == 2
    assert saved["first_seen_at"] == first["first_seen_at"]

    assert repository.store_offer(second) == "unchanged"

    assert repository.offers.count_documents({}) == 1


def test_primary_source_update(repository):

    first = make_offer("pass", "001")
    second = make_offer("platform_b", "002")

    repository.store_offer(first)
    repository.store_offer(second)

    first["title"] = "Stage Data Analyst Junior"
    first["last_seen_at"] = "2026-12-22T10:00:00+00:00"

    assert repository.store_offer(first) == "updated"

    saved = repository.offers.find_one(
        {"offer_id": first["offer_id"]}
    )

    assert saved["title"] == "Stage Data Analyst Junior"
    assert len(saved["sources"]) == 2
    assert repository.offers.count_documents({}) == 1


def test_distinct_offers_same_source(repository):

    first = make_offer("pass", "001")
    second = make_offer("pass", "002")

    assert repository.store_offer(first) == "inserted"
    assert repository.store_offer(second) == "inserted"

    assert repository.offers.count_documents({}) == 2


def test_different_missions_not_merged(repository):

    first = make_offer("pass", "001")
    second = make_offer("platform_b", "002")

    second["description"] = (
        "Développement de modèles de machine learning "
        "pour la maintenance prédictive des équipements."
    )

    assert repository.store_offer(first) == "inserted"
    assert repository.store_offer(second) == "inserted"

    assert repository.offers.count_documents({}) == 2


def test_missing_company_not_merged(repository):

    first = make_offer("pass", "001")
    second = make_offer("platform_b", "002")

    first["company"] = None
    second["company"] = None

    assert repository.store_offer(first) == "inserted"
    assert repository.store_offer(second) == "inserted"

    assert repository.offers.count_documents({}) == 2


def test_ambiguous_candidates_not_merged(repository):

    first = make_offer("pass", "001")
    second = make_offer("pass", "002")
    third = make_offer("platform_b", "003")

    assert repository.store_offer(first) == "inserted"
    assert repository.store_offer(second) == "inserted"
    assert repository.store_offer(third) == "inserted"

    assert repository.offers.count_documents({}) == 3


def test_older_source_preserved(repository):

    first = make_offer("pass", "001")
    second = make_offer("platform_b", "002")

    older = "2026-12-19T10:00:00+00:00"

    second["first_seen_at"] = older
    second["last_seen_at"] = older
    second["updated_at"] = older
    second["sources"][0]["first_seen_at"] = older

    repository.store_offer(first)

    assert repository.store_offer(second) == "merged"

    saved = repository.offers.find_one(
        {"offer_id": first["offer_id"]}
    )

    assert saved["last_seen_at"] == first["last_seen_at"]
    assert len(saved["sources"]) == 2
    assert repository.offers.count_documents({}) == 1
