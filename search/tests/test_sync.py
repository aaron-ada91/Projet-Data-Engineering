"""Tâche A2 : indexation depuis MongoDB et chargement des offres fictives.

Critère du plan : 40 offres fictives indexées ; une relance ne crée aucun doublon.
"""

import copy
import importlib.util
from datetime import datetime, timedelta, timezone

import pytest

from conftest import FIXTURES_DIR, REPO_ROOT
from indexer.sync import CACHE_VERSION_KEY, LAST_SYNC_KEY, Indexer, changed_since, parse_time, redis_client

# tools/seed_mongo.py est un script, pas un paquet : on le charge par son chemin.
_spec = importlib.util.spec_from_file_location("seed_mongo", REPO_ROOT / "tools" / "seed_mongo.py")
seed_mongo = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(seed_mongo)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def es_count(es, alias) -> int:
    es.indices.refresh(index=alias)
    return es.count(index=alias)["count"]


@pytest.fixture
def seeded(offers_collection, valid_offers):
    seed_mongo.seed(offers_collection, valid_offers)
    return offers_collection


@pytest.fixture
def indexer(seeded, es, redis_client, alias):
    return Indexer(seeded, es, redis_client, alias)


# --- Chargement fictif (tools/seed_mongo.py) ------------------------------------------------------

def test_seed_loads_the_40_offers_once(offers_collection, valid_offers):
    first = seed_mongo.seed(offers_collection, valid_offers)
    second = seed_mongo.seed(offers_collection, valid_offers)
    assert first == {"inserted": 40, "replaced": 0}
    assert second == {"inserted": 0, "replaced": 40}
    assert offers_collection.count_documents({}) == 40


def test_seed_validates_against_the_contract():
    assert len(seed_mongo.load_offers(seed_mongo.DEFAULT_FILE)) == 40
    with pytest.raises(ValueError):
        seed_mongo.load_offers(FIXTURES_DIR / "offers_invalid.json")


# --- Synchronisation ---------------------------------------------------------------------------

def test_first_sync_indexes_the_40_offers_behind_an_alias(indexer, es, alias):
    result = indexer.sync_once()
    assert result == {"indexed": 40, "new": 40, "errors": 0}
    assert es_count(es, alias) == 40
    # L'alias désigne un index daté, que la reconstruction pourra remplacer.
    [real_index] = es.indices.get_alias(name=alias)
    assert real_index.startswith(f"{alias}_")


def test_second_sync_creates_no_duplicate_and_keeps_the_cache(indexer, es, alias, redis_client):
    indexer.sync_once()
    version = redis_client.get(CACHE_VERSION_KEY)
    result = indexer.sync_once()
    assert result["new"] == 0
    assert es_count(es, alias) == 40
    assert redis_client.get(CACHE_VERSION_KEY) == version, "rien de neuf : le cache reste valable"


def test_modified_offer_is_reindexed(indexer, es, alias, seeded, redis_client, valid_offers):
    indexer.sync_once()
    version = int(redis_client.get(CACHE_VERSION_KEY))
    target = valid_offers[3]["offer_id"]
    seeded.update_one({"offer_id": target}, {"$set": {"title": "Stage Data Engineer Kafka", "updated_at": now_iso()}})

    result = indexer.sync_once()

    assert result["new"] == 1
    assert es.get(index=alias, id=target)["_source"]["title"] == "Stage Data Engineer Kafka"
    assert es_count(es, alias) == 40
    assert int(redis_client.get(CACHE_VERSION_KEY)) == version + 1


def test_lost_last_sync_reindexes_everything_without_duplicate(indexer, es, alias, redis_client):
    indexer.sync_once()
    redis_client.delete(LAST_SYNC_KEY)
    assert indexer.sync_once()["indexed"] == 40
    assert es_count(es, alias) == 40


def test_deleted_index_is_refilled_completely(indexer, es, alias, seeded, valid_offers):
    """Index supprimé mais index:last_sync toujours dans Redis : il ne faut pas repartir de last_sync."""
    seeded.update_one({"offer_id": valid_offers[0]["offer_id"]}, {"$set": {"updated_at": now_iso()}})
    indexer.sync_once()
    [real_index] = es.indices.get_alias(name=alias)
    es.indices.delete(index=real_index)

    indexer.sync_once()

    assert es_count(es, alias) == 40


def test_sync_works_without_redis(seeded, es, alias):
    dead_redis = redis_client("redis://localhost:1/0")  # aucun Redis sur ce port
    indexer = Indexer(seeded, es, dead_redis, alias)
    assert indexer.sync_once()["indexed"] == 40
    assert indexer.sync_once()["indexed"] == 40  # sans mémoire : tout est relu, mais sans doublon
    assert es_count(es, alias) == 40


def test_refused_offer_is_reported_and_retried(indexer, es, alias, seeded, redis_client, valid_offers):
    indexer.sync_once()
    last_sync = redis_client.get(LAST_SYNC_KEY)
    broken = copy.deepcopy(valid_offers[0])
    broken["offer_id"] = "f" * 64
    broken["champ_inconnu"] = "x"
    broken["updated_at"] = now_iso()
    seeded.insert_one(broken)

    result = indexer.sync_once()

    assert result["errors"] == 1
    assert es_count(es, alias) == 40
    assert redis_client.get(LAST_SYNC_KEY) == last_sync, "la progression n'avance pas tant qu'il y a une erreur"


# --- Comparaison des dates ---------------------------------------------------------------------

def test_threshold_matches_both_iso_spellings(offers_collection):
    offers_collection.insert_many(
        [
            {"offer_id": "avant", "updated_at": "2026-12-19T09:59:59Z"},
            {"offer_id": "z", "updated_at": "2026-12-19T10:00:00Z"},
            {"offer_id": "offset", "updated_at": "2026-12-19T10:00:00.123456+00:00"},
            {"offer_id": "bson", "updated_at": datetime(2026, 12, 19, 10, 0, 1, tzinfo=timezone.utc)},
        ]
    )
    threshold = parse_time("2026-12-19T10:00:00Z")
    found = {d["offer_id"] for d in offers_collection.find(changed_since(threshold))}
    assert found == {"z", "offset", "bson"}


def test_parse_time_normalises_to_utc():
    expected = datetime(2026, 12, 19, 10, 0, tzinfo=timezone.utc)
    assert parse_time("2026-12-19T10:00:00Z") == expected
    assert parse_time("2026-12-19T11:00:00+01:00") == expected
    assert parse_time(datetime(2026, 12, 19, 10, 0)) == expected
    assert expected - timedelta(seconds=5) < parse_time("2026-12-19T10:00:00Z")
