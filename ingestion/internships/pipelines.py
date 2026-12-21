import logging

from itemadapter import ItemAdapter
from redis.exceptions import RedisError
from scrapy.exceptions import DropItem

from .normalization import normalize_offer
from .storage import MongoRepository
from .redis_store import RedisSeenStore


logger = logging.getLogger(__name__)


class InternshipsPipeline:

    def __init__(
        self,
        repository=None,
        crawler=None,
        seen_store=None,
    ):

        self.repository = repository
        self.crawler = crawler
        self.seen_store = seen_store

    @classmethod
    def from_crawler(cls, crawler):

        return cls(
            crawler=crawler,
            seen_store=RedisSeenStore(),
        )

    def open_spider(self):

        if self.repository is None:
            self.repository = MongoRepository()

        self.repository.ping()
        self.repository.ensure_indexes()

    def increment_stat(self, key):

        if self.crawler is not None and self.crawler.stats is not None:
            self.crawler.stats.inc_value(key)

    def remember_offer(self, raw):

        if self.seen_store is None:
            return

        urls = [
            raw["url"],
            raw["extracted"].get("crawl_url"),
        ]

        try:

            for url in dict.fromkeys(urls):

                if url and self.seen_store.mark_seen(
                    raw["source"],
                    url,
                ):
                    self.increment_stat("ingestion/redis_marked")

        except RedisError:

            logger.warning(
                "Redis unavailable. Offer remains safely stored in MongoDB."
            )

            self.increment_stat("ingestion/redis_errors")

            self.seen_store.close()
            self.seen_store = None

    def process_item(self, item):

        raw = ItemAdapter(item).asdict()

        if self.repository.store_raw_offer(raw):
            self.increment_stat("ingestion/raw_inserted")

        offer = normalize_offer(raw)

        if offer is None:
            self.increment_stat("ingestion/rejected")
            raise DropItem("Offer rejected during normalization")

        status = self.repository.store_offer(offer)

        self.increment_stat(f"ingestion/{status}")

        # Redis intervient seulement après MongoDB
        self.remember_offer(raw)

        return item

    def close_spider(self):

        try:

            if self.repository is not None:
                self.repository.close()

        finally:

            if self.seen_store is not None:
                self.seen_store.close()
