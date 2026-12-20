from itemadapter import ItemAdapter
from scrapy.exceptions import DropItem

from .normalization import normalize_offer
from .storage import MongoRepository


class InternshipsPipeline:

    def __init__(self, repository=None, crawler=None):

        self.repository = repository
        self.crawler = crawler

    @classmethod
    def from_crawler(cls, crawler):
        return cls(crawler=crawler)

    def open_spider(self):

        if self.repository is None:
            self.repository = MongoRepository()

        self.repository.ping()
        self.repository.ensure_indexes()

    def increment_stat(self, key):

        if self.crawler is not None and self.crawler.stats is not None:
            self.crawler.stats.inc_value(key)

    def process_item(self, item):

        raw = ItemAdapter(item).asdict()

        # 1. Conservation du document brut
        if self.repository.store_raw_offer(raw):
            self.increment_stat("ingestion/raw_inserted")

        # 2. Nettoyage et normalisation
        offer = normalize_offer(raw)

        if offer is None:
            self.increment_stat("ingestion/rejected")
            raise DropItem("Offer rejected during normalization")

        # 3. Stockage de l'offre normalisée
        status = self.repository.store_offer(offer)

        # 4. Enregistrement des statistiques
        self.increment_stat(f"ingestion/{status}")

        return item

    def close_spider(self):

        if self.repository is not None:
            self.repository.close()
