import os
import json
from pathlib import Path
from functools import lru_cache
from pymongo import MongoClient, ASCENDING, DESCENDING
from datetime import datetime, timezone
from copy import deepcopy

from jsonschema import Draft202012Validator

class MongoRepository:

    def __init__(self, uri=None, database=None):

        self.uri = uri or os.getenv(
            "MONGO_URI", "mongodb://127.0.0.1:27017"
        )

        self.database_name = database or os.getenv(
            "MONGO_DB", "internship_search"
        )

        self.client = MongoClient(
            self.uri,
            serverSelectionTimeoutMS=5000,
        )

        self.db = self.client[self.database_name]

        self.raw_offers = self.db["raw_offers"]
        self.offers = self.db["offers"]
        self.crawl_runs = self.db["crawl_runs"]

    def ping(self):
        return self.client.admin.command("ping")

    def ensure_indexes(self):

        self.offers.create_index(
            [("offer_id", ASCENDING)],
            unique=True,
            name="unique_offer_id",
        )

        self.offers.create_index(
            [
                ("sources.source", ASCENDING),
                ("sources.source_id", ASCENDING),
            ],
            unique=True,
            name="unique_source_identity",
        )

        self.offers.create_index(
            [("updated_at", ASCENDING)],
            name="offer_updated_at",
        )

        self.raw_offers.create_index(
            [
                ("source", ASCENDING),
                ("url", ASCENDING),
                ("fetched_at", DESCENDING),
            ],
            unique=True,
            name="unique_raw_snapshot",
        )

        self.crawl_runs.create_index(
            [("run_id", ASCENDING)],
            unique=True,
            name="unique_crawl_run",
        )

    def close(self):
        self.client.close()

    def store_raw_offer(self, raw):

        validator = load_contract_validator("raw_offer.schema.json")
        validator.validate(raw)

        identity = {
            "source": raw["source"],
            "url": raw["url"],
            "fetched_at": raw["fetched_at"],
        }

        result = self.raw_offers.update_one(
            identity,
            {"$setOnInsert": raw},
            upsert=True,
        )

        return result.upserted_id is not None

    def store_offer(self, offer):

        validator = load_contract_validator("offer.schema.json")
        validator.validate(offer)

        identity = {"offer_id": offer["offer_id"]}

        document = deepcopy(offer)

        document["updated_at"] = datetime.now(
            timezone.utc
        ).isoformat()

        # Insertion uniquement si l'offre est nouvelle
        result = self.offers.update_one(
            identity,
            {"$setOnInsert": document},
            upsert=True,
        )

        if result.upserted_id is not None:
            return "inserted"

        existing = self.offers.find_one(
            identity,
            {"_id": 0},
        )

        # Ne pas écraser une offre récente avec une ancienne collecte
        if datetime.fromisoformat(offer["last_seen_at"]) < \
           datetime.fromisoformat(existing["last_seen_at"]):
            return "unchanged"

        # Préserver la date de première collecte
        document["first_seen_at"] = existing["first_seen_at"]

        # Préserver les métadonnées des sources déjà connues
        sources = {
            (source["source"], source["source_id"]): source
            for source in existing["sources"]
        }

        for source in document["sources"]:

            key = (source["source"], source["source_id"])

            if key in sources:
                source["first_seen_at"] = sources[key]["first_seen_at"]

            sources[key] = source

        document["sources"] = list(sources.values())

        # Ne modifier updated_at que si le document a changé
        document["updated_at"] = existing["updated_at"]

        if document == existing:
            return "unchanged"

        document["updated_at"] = datetime.now(
            timezone.utc
        ).isoformat()

        self.offers.update_one(
            identity,
            {"$set": document},
        )

        return "updated"

@lru_cache(maxsize=None)
def load_contract_validator(filename):

    root = Path(__file__).resolve().parents[2]

    with open(root / "contracts" / filename, encoding="utf-8") as file:
        schema = json.load(file)

    return Draft202012Validator(
        schema,
        format_checker=Draft202012Validator.FORMAT_CHECKER,
    )
