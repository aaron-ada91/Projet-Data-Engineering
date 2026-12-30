"""Réglages communs des tests de la recherche.

Les tests parlent à de vrais services : Elasticsearch (ES_URL), MongoDB (MONGO_URI) et Redis (REDIS_URL),
par défaut sur localhost. En local, `docker compose up -d mongo redis elasticsearch` suffit ;
en CI, le workflow lance les trois conteneurs.
Sans ces services, les tests sont ignorés en local, mais échouent en CI (REQUIRE_SERVICES=1).
Chaque test travaille dans des noms jetables (index, base, base Redis n°15) : il ne touche jamais aux vraies données.
"""

import json
import os
import time
import uuid
from pathlib import Path

import pytest
import redis
from elasticsearch import Elasticsearch, helpers
from pymongo import MongoClient

from indexer.mapping import index_body

REPO_ROOT = Path(__file__).resolve().parent.parent
FIXTURES_DIR = REPO_ROOT / "contracts" / "fixtures"
REQUIRED = os.environ.get("REQUIRE_SERVICES") == "1"
WAIT_SECONDS = 90 if REQUIRED else 3


def _wait_for(name: str, url: str, check):
    deadline = time.monotonic() + WAIT_SECONDS
    while True:
        try:
            return check()
        except Exception:
            if time.monotonic() > deadline:
                message = f"{name} injoignable sur {url}"
                if REQUIRED:
                    pytest.fail(message)
                pytest.skip(f"{message} : lancer `docker compose up -d mongo redis elasticsearch`")
            time.sleep(2)


@pytest.fixture(scope="session")
def es() -> Elasticsearch:
    url = os.environ.get("ES_URL", "http://localhost:9200")
    client = Elasticsearch(url, request_timeout=10)
    _wait_for("Elasticsearch", url, lambda: client.cluster.health(wait_for_status="yellow", timeout="5s"))
    return client


@pytest.fixture(scope="session")
def mongo_client() -> MongoClient:
    url = os.environ.get("MONGO_URI", "mongodb://localhost:27017")
    client = MongoClient(url, serverSelectionTimeoutMS=2000)
    _wait_for("MongoDB", url, lambda: client.admin.command("ping"))
    return client


@pytest.fixture
def offers_collection(mongo_client):
    """Collection offers dans une base jetable, supprimée après le test."""
    name = f"test_search_{uuid.uuid4().hex[:8]}"
    yield mongo_client[name]["offers"]
    mongo_client.drop_database(name)


@pytest.fixture
def redis_client() -> redis.Redis:
    """Base Redis n°15, vidée avant et après le test : les vraies clés (base 0) ne sont jamais touchées.

    TEST_REDIS_DB permet d'en choisir une autre pour lancer plusieurs fichiers de tests en parallèle.
    """
    url = os.environ.get("REDIS_URL", "redis://localhost:6379/0").rsplit("/", 1)[0]
    url += "/" + os.environ.get("TEST_REDIS_DB", "15")
    client = redis.Redis.from_url(url, socket_connect_timeout=2)
    _wait_for("Redis", url, client.ping)
    client.flushdb()
    yield client
    client.flushdb()


@pytest.fixture
def alias(es):
    """Nom d'alias jetable ; supprime après le test tous les index qu'il a désignés."""
    name = f"test_alias_{uuid.uuid4().hex[:8]}"
    yield name
    # Elasticsearch 8 refuse les jokers dans une suppression : on liste, puis on supprime par nom exact.
    for index in es.indices.get(index=f"{name}_*", allow_no_indices=True):
        es.indices.delete(index=index)


@pytest.fixture
def offers_index(es):
    """Crée un index jetable avec le vrai mapping, puis le supprime après le test."""
    name = f"test_offers_{uuid.uuid4().hex[:8]}"
    es.indices.create(index=name, **index_body())
    yield name
    es.indices.delete(index=name, ignore_unavailable=True)


@pytest.fixture(scope="module")
def loaded_index(es, valid_offers):
    """Index jetable contenant les 40 offres fictives, partagé par les tests qui ne font que lire."""
    name = f"test_offers_{uuid.uuid4().hex[:8]}"
    es.indices.create(index=name, **index_body())
    actions = ({"_index": name, "_id": o["offer_id"], "_source": o} for o in valid_offers)
    helpers.bulk(es, actions, refresh=True)
    yield name
    es.indices.delete(index=name, ignore_unavailable=True)


@pytest.fixture(scope="session")
def valid_offers() -> list[dict]:
    return json.loads((FIXTURES_DIR / "offers_valid.json").read_text(encoding="utf-8"))
