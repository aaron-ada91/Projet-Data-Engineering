import json

from copy import deepcopy
from pathlib import Path
from unittest.mock import Mock

import pytest

from redis.exceptions import RedisError
from scrapy.exceptions import DropItem
from scrapy.http import HtmlResponse

from ingestion.internships.redis_store import RedisSeenStore
from ingestion.internships.storage import MongoRepository
from ingestion.internships.pipelines import InternshipsPipeline
from ingestion.internships.spiders.pass_spider import PassSpider


ROOT = Path(__file__).resolve().parents[2]

with open(ROOT / "contracts/fixtures/raw_offers.json", encoding="utf-8") as f:
    RAW_FIXTURES = json.load(f)


@pytest.fixture
def raw_offer():
    return deepcopy(RAW_FIXTURES[0])


# Test 1 : ignorer les offres déjà traitées
def test_skip_seen_offer(monkeypatch):

    monkeypatch.setenv("CRAWL_FORCE_REFRESH", "false")

    spider = PassSpider()
    spider.seen_store = Mock(spec=RedisSeenStore)
    spider.seen_store.is_seen.return_value = True

    assert spider.should_skip_offer(
        "https://example.org/offre/test"
    ) is True


# Test 2 : forcer le rafraîchissement
def test_force_refresh(monkeypatch):

    monkeypatch.setenv("CRAWL_FORCE_REFRESH", "true")

    spider = PassSpider()
    spider.seen_store = Mock(spec=RedisSeenStore)

    assert spider.should_skip_offer(
        "https://example.org/offre/test"
    ) is False

    spider.seen_store.is_seen.assert_not_called()


# Test 3 : panne Redis pendant la vérification
def test_redis_read_failure(monkeypatch):

    monkeypatch.setenv("CRAWL_FORCE_REFRESH", "false")

    spider = PassSpider()
    spider.seen_store = Mock(spec=RedisSeenStore)
    spider.seen_store.is_seen.side_effect = RedisError("Unavailable")

    assert spider.should_skip_offer(
        "https://example.org/offre/test"
    ) is False

    assert spider.seen_store is None


# Test 4 : marquer uniquement après MongoDB
def test_mark_after_storage(raw_offer):

    events = []

    repository = Mock(spec=MongoRepository)
    store = Mock(spec=RedisSeenStore)

    def save_offer(offer):
        events.append("mongodb")
        return "inserted"

    def mark_seen(source, url):
        events.append("redis")
        return True

    repository.store_offer.side_effect = save_offer
    store.mark_seen.side_effect = mark_seen

    pipeline = InternshipsPipeline(
        repository=repository,
        seen_store=store,
    )

    pipeline.process_item(raw_offer)

    assert events == ["mongodb", "redis"]


# Test 5 : ne pas marquer une offre rejetée
def test_rejected_offer_not_marked(raw_offer):

    raw_offer["parse_status"] = "rejected"

    repository = Mock(spec=MongoRepository)
    store = Mock(spec=RedisSeenStore)

    pipeline = InternshipsPipeline(
        repository=repository,
        seen_store=store,
    )

    with pytest.raises(DropItem):
        pipeline.process_item(raw_offer)

    store.mark_seen.assert_not_called()


# Test 6 : ne pas marquer si MongoDB échoue
def test_mongo_failure_not_marked(raw_offer):

    repository = Mock(spec=MongoRepository)
    store = Mock(spec=RedisSeenStore)

    repository.store_offer.side_effect = RuntimeError(
        "MongoDB unavailable"
    )

    pipeline = InternshipsPipeline(
        repository=repository,
        seen_store=store,
    )

    with pytest.raises(RuntimeError):
        pipeline.process_item(raw_offer)

    store.mark_seen.assert_not_called()


# Test 7 : conserver l'offre si Redis échoue
def test_redis_write_failure(raw_offer):

    repository = Mock(spec=MongoRepository)
    repository.store_offer.return_value = "inserted"

    store = Mock(spec=RedisSeenStore)
    store.mark_seen.side_effect = RedisError("Unavailable")

    pipeline = InternshipsPipeline(
        repository=repository,
        seen_store=store,
    )

    result = pipeline.process_item(raw_offer)

    repository.store_offer.assert_called_once()

    assert result == raw_offer
    assert pipeline.seen_store is None


import os
from uuid import uuid4


def test_incremental_crawl(monkeypatch):

    mongo_uri = os.getenv("MONGO_TEST_URI")
    redis_url = os.getenv("REDIS_TEST_URL")

    if not mongo_uri or not redis_url:
        pytest.skip("MongoDB and Redis test services required")

    monkeypatch.setenv("CRAWL_FORCE_REFRESH", "false")

    identifier = uuid4().hex

    database = f"internship_test_{identifier}"

    repository = MongoRepository(
        uri=mongo_uri,
        database=database,
    )

    store = RedisSeenStore(url=redis_url)

    spider = PassSpider()
    spider.seen_store = store

    pipeline = InternshipsPipeline(
        repository=repository,
        seen_store=store,
    )

    urls = [
        f"{spider.base_url}/offre/test-{identifier}-{i}"
        for i in range(3)
    ]

    def listing_response(number):

        html = "".join(
            f'<a href="/offre/test-{identifier}-{i}">Stage {i}</a>'
            for i in range(number)
        )

        return HtmlResponse(
            url=spider.start_urls[0],
            body=html.encode("utf-8"),
            encoding="utf-8",
        )

    def process_requests(requests):

        for request in requests:

            index = urls.index(request.url)

            html = f"""
                <h1>Stage Data Engineer {index}</h1>
                <div>
                    <p class="field__label">Numéro d'offre</p>
                    <p class="field__item">TEST-{identifier}-{index}</p>
                </div>
                <div>
                    <p class="field__label">Description du poste</p>
                    <div class="field__item">
                        Développement de pipelines de données avec
                        Python, SQL, MongoDB et Docker.
                    </div>
                </div>
            """

            response = HtmlResponse(
                url=request.url,
                body=html.encode("utf-8"),
                encoding="utf-8",
                request=request,
            )

            raw = spider.parse_offer(response)
            pipeline.process_item(raw)

    try:

        pipeline.open_spider()
        store.ping()

        # Première collecte : deux nouvelles offres
        first_requests = list(spider.parse(listing_response(2)))

        assert len(first_requests) == 2

        process_requests(first_requests)

        assert repository.offers.count_documents({}) == 2

        # Deuxième collecte : une nouvelle offre uniquement
        second_requests = list(spider.parse(listing_response(3)))

        assert len(second_requests) == 1
        assert second_requests[0].url == urls[2]

        process_requests(second_requests)

        assert repository.offers.count_documents({}) == 3

        # Troisième collecte : aucune nouvelle offre
        third_requests = list(spider.parse(listing_response(3)))

        assert len(third_requests) == 0

        assert repository.raw_offers.count_documents({}) == 3

        print("\nCollecte 1 : 2 requêtes")
        print("Collecte 2 : 1 requête")
        print("Collecte 3 : 0 requête")

    finally:

        store.client.srem(store.get_key("pass"), *urls)
        repository.client.drop_database(database)
        pipeline.close_spider()


def test_remember_redirected_offer(raw_offer):

    original = "https://example.org/offre/original"
    final = raw_offer["url"]

    raw_offer["extracted"]["crawl_url"] = original

    store = Mock(spec=RedisSeenStore)

    pipeline = InternshipsPipeline(seen_store=store)

    pipeline.remember_offer(raw_offer)

    store.mark_seen.assert_any_call(raw_offer["source"], original)
    store.mark_seen.assert_any_call(raw_offer["source"], final)

    assert store.mark_seen.call_count == 2
