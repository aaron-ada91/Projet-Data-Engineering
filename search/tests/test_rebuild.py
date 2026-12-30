"""Tâche A3 : reconstruction de l'index par alias.

Critère du plan : index supprimé puis reconstruit, même nombre de documents et même résultat de recherche.
"""

import copy
import threading
from datetime import datetime, timezone

import pytest

import indexer.rebuild as rebuild_module
from indexer.es_index import create_dated_index, current_index, dated_indices
from indexer.rebuild import RebuildError, rebuild
from indexer.sync import CACHE_VERSION_KEY, LAST_SYNC_KEY, Indexer, redis_client as make_redis_client


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@pytest.fixture
def indexer(offers_collection, valid_offers, es, redis_client, alias):
    """40 offres dans MongoDB, déjà indexées une première fois."""
    offers_collection.insert_many(copy.deepcopy(valid_offers))
    indexer = Indexer(offers_collection, es, redis_client, alias)
    indexer.sync_once()
    return indexer


def search(es, alias):
    result = es.search(index=alias, size=40, query={"match": {"title": "ingénieur data"}}, sort=["_score", "offer_id"])
    return [(hit["_id"], hit["_score"]) for hit in result["hits"]["hits"]]


def test_deleted_index_is_rebuilt_with_the_same_results(indexer, es, alias):
    before = search(es, alias)
    assert before
    es.indices.delete(index=current_index(es, alias))

    result = rebuild(indexer)

    assert result["count"] == 40
    assert es.count(index=alias)["count"] == 40
    assert search(es, alias) == before


def test_rebuild_replaces_and_cleans_old_indices(indexer, es, alias, redis_client):
    old = current_index(es, alias)
    orphan = create_dated_index(es, alias)  # laissé par une reconstruction interrompue
    version = int(redis_client.get(CACHE_VERSION_KEY))

    result = rebuild(indexer)

    assert set(result["removed"]) == {old, orphan}
    assert dated_indices(es, alias) == [current_index(es, alias)] == [result["index"]]
    assert int(redis_client.get(CACHE_VERSION_KEY)) == version + 1


def test_search_never_fails_during_rebuild(indexer, es, alias):
    counts, failures, stop = [], [], threading.Event()

    def keep_searching():
        while not stop.is_set():
            try:
                counts.append(es.search(index=alias, size=0, track_total_hits=True)["hits"]["total"]["value"])
            except Exception as error:
                failures.append(error)

    thread = threading.Thread(target=keep_searching)
    thread.start()
    try:
        for _ in range(3):
            rebuild(indexer)
    finally:
        stop.set()
        thread.join()

    assert failures == []
    assert set(counts) == {40}, "jamais d'index vide ou à moitié rempli"


def test_offer_deleted_from_mongo_disappears(indexer, es, alias, valid_offers):
    target = valid_offers[0]["offer_id"]
    indexer.offers.delete_one({"offer_id": target})
    indexer.sync_once()
    assert es.exists(index=alias, id=target), "limite connue : la synchronisation ne voit pas les suppressions"

    assert rebuild(indexer)["count"] == 39
    assert not es.exists(index=alias, id=target)


def test_failed_rebuild_keeps_the_old_index(indexer, es, alias, valid_offers):
    old = current_index(es, alias)
    broken = copy.deepcopy(valid_offers[0])
    broken.update(offer_id="f" * 64, champ_inconnu="x")
    indexer.offers.insert_one(broken)

    with pytest.raises(RebuildError):
        rebuild(indexer)

    assert dated_indices(es, alias) == [old]
    assert es.count(index=alias)["count"] == 40


def test_wrong_count_keeps_the_old_index(indexer, es, alias, monkeypatch):
    old = current_index(es, alias)
    real_load = rebuild_module.load_all
    monkeypatch.setattr(rebuild_module, "load_all", lambda *args: real_load(*args) + 1)

    with pytest.raises(RebuildError):
        rebuild(indexer)

    assert dated_indices(es, alias) == [old]


def test_empty_mongo_does_not_empty_the_search(indexer, es, alias):
    indexer.offers.delete_many({})
    with pytest.raises(RebuildError):
        rebuild(indexer)
    assert es.count(index=alias)["count"] == 40


def test_offer_modified_during_rebuild_is_caught_by_next_sync(indexer, es, alias, valid_offers, monkeypatch):
    target = valid_offers[5]["offer_id"]
    real_load = rebuild_module.load_all

    def load_then_modify(*args):
        read = real_load(*args)
        change = {"title": "Stage modifié pendant la reconstruction", "updated_at": now_iso()}
        indexer.offers.update_one({"offer_id": target}, {"$set": change})
        return read

    monkeypatch.setattr(rebuild_module, "load_all", load_then_modify)
    rebuild(indexer)
    assert es.get(index=alias, id=target)["_source"]["title"] == valid_offers[5]["title"]

    indexer.sync_once()
    assert es.get(index=alias, id=target)["_source"]["title"] == "Stage modifié pendant la reconstruction"


def test_sync_crossing_a_rebuild_does_not_advance(indexer, redis_client, monkeypatch, valid_offers):
    """L'alias bascule pendant une synchronisation : le repère de la reconstruction est conservé."""
    before = redis_client.get(LAST_SYNC_KEY)
    indexer.offers.update_one({"offer_id": valid_offers[1]["offer_id"]}, {"$set": {"updated_at": now_iso()}})
    monkeypatch.setattr("indexer.sync.current_index", lambda *args: "offers_autre")
    indexer.sync_once()
    assert redis_client.get(LAST_SYNC_KEY) == before


def test_rebuild_works_without_redis(indexer):
    indexer.cache = make_redis_client("redis://localhost:1/0")  # aucun Redis sur ce port
    assert rebuild(indexer)["count"] == 40
