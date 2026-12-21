import os
import json
from pathlib import Path
from functools import lru_cache
from pymongo import MongoClient, ASCENDING, DESCENDING
from datetime import datetime, timezone
from copy import deepcopy

from .deduplication import find_duplicate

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

    def find_existing_offer(self, offer):
        """Find an existing offer by ID or source identity."""

        matches = {}

        existing = self.offers.find_one(
            {"offer_id": offer["offer_id"]},
            {"_id": 0},
        )

        if existing is not None:
            matches[existing["offer_id"]] = existing

        for source in offer["sources"]:

            existing = self.offers.find_one(
                {
                    "sources": {
                        "$elemMatch": {
                            "source": source["source"],
                            "source_id": source["source_id"],
                        }
                    }
                },
                {"_id": 0},
            )

            if existing is not None:
                matches[existing["offer_id"]] = existing

        if len(matches) > 1:
            raise ValueError("Conflicting offer identities")

        return next(iter(matches.values()), None)

    def find_cross_source_duplicate(self, offer):
        """Find an unambiguous duplicate from another platform."""

        if not offer["company"] or not offer["city"]:
            return None

        candidates = self.offers.find(
            {
                "company": {"$ne": None},
                "city": {"$ne": None},
                "contract_type": offer["contract_type"],
            },
            {"_id": 0},
        )

        return find_duplicate(offer, candidates)

    def store_offer(self, offer):

        validator = load_contract_validator("offer.schema.json")
        validator.validate(offer)

        existing = self.find_existing_offer(offer)

        if existing is None:
            existing = self.find_cross_source_duplicate(offer)

        if existing is None:

            document = deepcopy(offer)
            document["updated_at"] = datetime.now(
                timezone.utc
            ).isoformat()

            self.offers.insert_one(document)

            return "inserted"

        identity = {"offer_id": existing["offer_id"]}

        incoming = deepcopy(offer)

        existing_sources = {
            (source["source"], source["source_id"]): source
            for source in existing["sources"]
        }

        incoming_sources = {
            (source["source"], source["source_id"]): source
            for source in incoming["sources"]
        }

        new_sources = set(incoming_sources) - set(existing_sources)

        is_recent = (
            datetime.fromisoformat(incoming["last_seen_at"])
            >= datetime.fromisoformat(existing["last_seen_at"])
        )

        primary = existing["sources"][0]
        primary_key = (primary["source"], primary["source_id"])

        # Update the main content only from the primary source.
        if primary_key in incoming_sources and is_recent:
            document = incoming
        else:
            document = deepcopy(existing)

        # Preserve the canonical identity and first collection date.
        document["offer_id"] = existing["offer_id"]
        document["first_seen_at"] = existing["first_seen_at"]

        # Preserve all known sources and their first collection dates.
        sources = deepcopy(existing_sources)

        for key, source in incoming_sources.items():

            if key in sources:
                if not is_recent:
                    continue

                source["first_seen_at"] = sources[key]["first_seen_at"]

            sources[key] = source

        document["sources"] = list(sources.values())

        if is_recent:
            document["last_seen_at"] = incoming["last_seen_at"]

        document["updated_at"] = existing["updated_at"]

        if document == existing:
            return "unchanged"

        document["updated_at"] = datetime.now(
            timezone.utc
        ).isoformat()

        validator.validate(document)

        self.offers.update_one(
            identity,
            {"$set": document},
        )

        return "merged" if new_sources else "updated"


@lru_cache(maxsize=None)
def load_contract_validator(filename):

    root = Path(__file__).resolve().parents[2]

    with open(root / "contracts" / filename, encoding="utf-8") as file:
        schema = json.load(file)

    return Draft202012Validator(
        schema,
        format_checker=Draft202012Validator.FORMAT_CHECKER,
    )
