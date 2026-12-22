"""Réglages communs des tests de la recherche.

Les tests parlent à un vrai Elasticsearch (ES_URL, par défaut http://localhost:9200) :
en local, `docker compose up elasticsearch` suffit ; en CI, un conteneur est lancé par le workflow.
Sans Elasticsearch, les tests sont ignorés en local, mais échouent en CI (REQUIRE_ES=1).
"""

import json
import os
import time
import uuid
from pathlib import Path

import pytest
from elasticsearch import Elasticsearch

from indexer.mapping import index_body

REPO_ROOT = Path(__file__).resolve().parent.parent
FIXTURES_DIR = REPO_ROOT / "contracts" / "fixtures"


def _connect(url: str, wait_seconds: int) -> Elasticsearch | None:
    es = Elasticsearch(url, request_timeout=10)
    deadline = time.monotonic() + wait_seconds
    while True:
        try:
            es.cluster.health(wait_for_status="yellow", timeout="5s")
            return es
        except Exception:
            if time.monotonic() > deadline:
                return None
            time.sleep(2)


@pytest.fixture(scope="session")
def es() -> Elasticsearch:
    url = os.environ.get("ES_URL", "http://localhost:9200")
    required = os.environ.get("REQUIRE_ES") == "1"
    client = _connect(url, wait_seconds=90 if required else 3)
    if client is None:
        if required:
            pytest.fail(f"Elasticsearch injoignable sur {url}")
        pytest.skip(f"Elasticsearch injoignable sur {url} : lancer `docker compose up elasticsearch`")
    return client


@pytest.fixture
def offers_index(es: Elasticsearch):
    """Crée un index jetable avec le vrai mapping, puis le supprime après le test."""
    name = f"test_offers_{uuid.uuid4().hex[:8]}"
    es.indices.create(index=name, **index_body())
    yield name
    es.indices.delete(index=name, ignore_unavailable=True)


@pytest.fixture(scope="session")
def valid_offers() -> list[dict]:
    return json.loads((FIXTURES_DIR / "offers_valid.json").read_text(encoding="utf-8"))
