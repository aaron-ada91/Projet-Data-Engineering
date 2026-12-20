import json
import os

from copy import deepcopy
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import Mock
from uuid import uuid4

import pytest

from pymongo.errors import DuplicateKeyError
from scrapy.exceptions import DropItem

from ingestion.internships.storage import MongoRepository
from ingestion.internships.normalization import normalize_offer
from ingestion.internships.pipelines import InternshipsPipeline


ROOT = Path(__file__).resolve().parents[2]

with open(ROOT / "contracts/fixtures/raw_offers.json", encoding="utf-8") as f:
    RAW_FIXTURES = json.load(f)


@pytest.fixture
def raw_offer():
    return deepcopy(RAW_FIXTURES[0])


@pytest.fixture
def rejected_offer():
    return deepcopy(next(
        raw for raw in RAW_FIXTURES
        if raw["parse_status"] == "rejected"
    ))


# Tests unitaires : aucun accès à MongoDB

def test_pipeline_stores_valid_offer(raw_offer):

    repository = Mock(spec=MongoRepository)
    repository.store_raw_offer.return_value = True
    repository.store_offer.return_value = "inserted"

    pipeline = InternshipsPipeline(repository=repository)
    pipeline.process_item(raw_offer)

    repository.store_raw_offer.assert_called_once_with(raw_offer)
    repository.store_offer.assert_called_once()

    normalized = repository.store_offer.call_args.args[0]

    assert normalized["schema_version"] == 1
    assert len(normalized) == 17


def test_pipeline_rejects_invalid_offer(rejected_offer):

    repository = Mock(spec=MongoRepository)

    pipeline = InternshipsPipeline(repository=repository)

    with pytest.raises(DropItem):
        pipeline.process_item(rejected_offer)

    repository.store_raw_offer.assert_called_once()
    repository.store_offer.assert_not_called()


def test_pipeline_connection_lifecycle():

    repository = Mock(spec=MongoRepository)

    pipeline = InternshipsPipeline(repository=repository)

    pipeline.open_spider()
    pipeline.close_spider()

    repository.ping.assert_called_once()
    repository.ensure_indexes.assert_called_once()
    repository.close.assert_called_once()


# Tests d'intégration : véritable base MongoDB locale

@pytest.fixture
def mongo_repository():

    uri = os.getenv("MONGO_TEST_URI")

    if not uri:
        pytest.skip("MONGO_TEST_URI not configured")

    database = f"internship_test_{uuid4().hex}"

    repository = MongoRepository(
        uri=uri,
        database=database,
    )

    try:
        repository.ping()
        repository.ensure_indexes()
        yield repository

    finally:
        repository.client.drop_database(database)
        repository.close()


def test_raw_offer_idempotency(mongo_repository, raw_offer):

    assert mongo_repository.store_raw_offer(raw_offer) is True
    assert mongo_repository.store_raw_offer(raw_offer) is False

    assert mongo_repository.raw_offers.count_documents({}) == 1


def test_normalized_offer_upsert(mongo_repository, raw_offer):

    offer = normalize_offer(raw_offer)

    assert mongo_repository.store_offer(offer) == "inserted"
    assert mongo_repository.store_offer(offer) == "unchanged"

    offer["title"] = "Stage Data Analyst Junior"

    assert mongo_repository.store_offer(offer) == "updated"

    saved = mongo_repository.offers.find_one(
        {"offer_id": offer["offer_id"]}
    )

    assert saved["title"] == "Stage Data Analyst Junior"
    assert saved["first_seen_at"] == offer["first_seen_at"]
    assert mongo_repository.offers.count_documents({}) == 1


def test_old_offer_does_not_overwrite_new(
    mongo_repository, raw_offer
):

    offer = normalize_offer(raw_offer)

    mongo_repository.store_offer(offer)

    older = deepcopy(offer)
    older["title"] = "Ancienne version"

    previous_date = datetime.fromisoformat(
        offer["last_seen_at"]
    ) - timedelta(days=1)

    older["last_seen_at"] = previous_date.isoformat()

    assert mongo_repository.store_offer(older) == "unchanged"

    saved = mongo_repository.offers.find_one(
        {"offer_id": offer["offer_id"]}
    )

    assert saved["title"] == offer["title"]


def test_unique_source_identity(mongo_repository, raw_offer):

    offer = normalize_offer(raw_offer)

    mongo_repository.store_offer(offer)

    duplicate = deepcopy(offer)
    duplicate["offer_id"] = "f" * 64

    with pytest.raises(DuplicateKeyError):
        mongo_repository.offers.insert_one(duplicate)


def test_full_pipeline(
    mongo_repository, raw_offer, rejected_offer
):

    pipeline = InternshipsPipeline(
        repository=mongo_repository
    )

    pipeline.process_item(raw_offer)
    pipeline.process_item(raw_offer)

    with pytest.raises(DropItem):
        pipeline.process_item(rejected_offer)

    assert mongo_repository.raw_offers.count_documents({}) == 2
    assert mongo_repository.offers.count_documents({}) == 1
