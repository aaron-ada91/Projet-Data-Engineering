"""Indexeur : recopie dans Elasticsearch les offres de MongoDB nouvelles ou modifiées.

    python -m indexer.sync          # boucle, une synchronisation toutes les SYNC_INTERVAL_SECONDS
    python -m indexer.sync --once   # une seule synchronisation

Principe :
- MongoDB est la référence ; Elasticsearch n'en est qu'une copie cherchable.
- Redis garde index:last_sync, le plus grand updated_at déjà indexé. On ne relit que les offres
  dont updated_at est au moins égal à cette valeur moins 5 s de marge.
- Chaque offre est écrite avec _id = offer_id : relire une offre la remplace, sans doublon.
  C'est ce qui rend la marge de 5 s et la perte de Redis sans danger.
- Après une indexation qui apporte du neuf, cache:version augmente : les recherches en cache
  calculées avant ne sont plus lues (A7).
"""

import argparse
import logging
import os
import time
from datetime import datetime, timedelta, timezone

import redis
from redis.backoff import NoBackoff
from redis.retry import Retry
from elasticsearch import Elasticsearch, helpers
from pymongo import ASCENDING, MongoClient

from indexer.es_index import current_index, ensure_alias

log = logging.getLogger("indexer")

LAST_SYNC_KEY = "index:last_sync"
CACHE_VERSION_KEY = "cache:version"
SAFETY_MARGIN = timedelta(seconds=5)


def redis_client(url: str) -> redis.Redis:
    """Client Redis qui abandonne vite : sans Redis, l'indexeur continue, il ne doit pas attendre."""
    return redis.Redis.from_url(url, socket_connect_timeout=2, socket_timeout=2, retry=Retry(NoBackoff(), 0))


def parse_time(value) -> datetime:
    """Accepte une date ISO (texte, avec Z ou +00:00) ou un datetime BSON ; renvoie un datetime UTC."""
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    return datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(timezone.utc)


def to_es_document(doc: dict) -> dict:
    """Retire l'_id MongoDB et convertit les dates BSON éventuelles en texte ISO."""
    out = {}
    for key, value in doc.items():
        if key == "_id":
            continue
        if isinstance(value, datetime):
            value = parse_time(value).isoformat().replace("+00:00", "Z")
        elif key == "sources":
            value = [to_es_document(s) for s in value]
        out[key] = value
    return out


def changed_since(threshold: datetime) -> dict:
    """Filtre MongoDB : updated_at >= threshold, qu'il soit stocké en texte ISO ou en date BSON.

    Les dates du contrat sont du texte ISO en UTC : comparer les textes revient à comparer les dates.
    Le seuil s'arrête à la seconde, donc toute valeur de cette seconde ou après est retenue.
    """
    as_text = threshold.strftime("%Y-%m-%dT%H:%M:%S")
    return {"$or": [{"updated_at": {"$gte": as_text}}, {"updated_at": {"$gte": threshold}}]}


def log_refused(errors: list[dict]) -> None:
    for error in errors:
        item = error.get("index", {})
        log.error("Offre %s refusée par Elasticsearch : %s", item.get("_id"), item.get("error"))


class Indexer:
    def __init__(self, offers, es: Elasticsearch, cache: redis.Redis | None, alias: str):
        self.offers = offers
        self.es = es
        self.cache = cache
        self.alias = alias

    # --- Redis, toujours optionnel -------------------------------------------------------------

    def _read_last_sync(self) -> datetime | None:
        if self.cache is None:
            return None
        try:
            value = self.cache.get(LAST_SYNC_KEY)
        except redis.RedisError as error:
            log.warning("Redis indisponible (%s) : synchronisation complète", error)
            return None
        return parse_time(value.decode()) if value else None

    def write_progress(self, last_sync: datetime, has_news: bool) -> None:
        if self.cache is None:
            return
        try:
            self.cache.set(LAST_SYNC_KEY, last_sync.isoformat().replace("+00:00", "Z"))
            if has_news:
                self.cache.incr(CACHE_VERSION_KEY)
        except redis.RedisError as error:
            log.warning("Redis indisponible (%s) : progression non enregistrée", error)

    # --- Synchronisation -----------------------------------------------------------------------

    def sync_once(self) -> dict:
        """Une passe ; renvoie indexed (écrites), new (plus récentes que last_sync), errors."""
        index, just_created = ensure_alias(self.es, self.alias)
        # Un index neuf est vide : index:last_sync décrit l'ancien, on l'ignore et on recharge tout.
        last_sync = None if just_created else self._read_last_sync()
        query = {} if last_sync is None else changed_since(last_sync - SAFETY_MARGIN)

        documents = list(self.offers.find(query).sort("updated_at", ASCENDING))
        if not documents:
            log.debug("Rien à indexer")
            return {"indexed": 0, "new": 0, "errors": 0}

        actions = (
            {"_index": self.alias, "_id": d["offer_id"], "_source": to_es_document(d)} for d in documents
        )
        # require_alias : si l'index vient d'être supprimé, l'écriture est refusée. Sinon Elasticsearch créerait
        # tout seul un index « offers » avec un mapping deviné.
        indexed, errors = helpers.bulk(
            self.es, actions, raise_on_error=False, refresh="wait_for", require_alias=True
        )
        log_refused(errors)

        newest = max(parse_time(d["updated_at"]) for d in documents)
        new = sum(1 for d in documents if last_sync is None or parse_time(d["updated_at"]) > last_sync)

        if errors:
            # On n'avance pas : les offres refusées seront retentées au prochain passage, et l'erreur
            # reste visible dans les journaux tant qu'elle n'est pas corrigée.
            log.error("%d offre(s) refusée(s) : index:last_sync n'avance pas", len(errors))
        elif current_index(self.es, self.alias) != index:
            # Une reconstruction a basculé l'alias pendant ce passage : ces offres sont peut-être dans
            # l'ancien index. On garde le repère posé par la reconstruction, le prochain passage les relira.
            log.info("Index remplacé pendant la synchronisation : index:last_sync n'avance pas")
        else:
            self.write_progress(newest, has_news=new > 0)

        log.info("%d offre(s) indexée(s), dont %d nouvelle(s) ou modifiée(s)", indexed, new)
        return {"indexed": indexed, "new": new, "errors": len(errors)}


def build_from_env() -> Indexer:
    mongo = MongoClient(os.environ.get("MONGO_URI", "mongodb://localhost:27017"), serverSelectionTimeoutMS=5000)
    offers = mongo[os.environ.get("MONGO_DB", "internship_search")]["offers"]
    es = Elasticsearch(os.environ.get("ES_URL", "http://localhost:9200"), request_timeout=30)
    cache = redis_client(os.environ.get("REDIS_URL", "redis://localhost:6379/0"))
    return Indexer(offers, es, cache, os.environ.get("ES_INDEX_ALIAS", "offers"))


def main() -> None:
    parser = argparse.ArgumentParser(description="Synchronise MongoDB vers Elasticsearch")
    parser.add_argument("--once", action="store_true", help="une seule synchronisation, puis s'arrête")
    args = parser.parse_args()
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s %(message)s"
    )
    # Le client Elasticsearch journalise chaque requête HTTP : on ne garde que ses avertissements.
    logging.getLogger("elastic_transport").setLevel(logging.WARNING)

    indexer = build_from_env()
    interval = int(os.environ.get("SYNC_INTERVAL_SECONDS", "60"))
    while True:
        try:
            indexer.sync_once()
        except Exception:
            # MongoDB ou Elasticsearch injoignable : on journalise et on réessaie au prochain tour.
            log.exception("Synchronisation impossible, nouvel essai dans %d s", interval)
        if args.once:
            return
        time.sleep(interval)


if __name__ == "__main__":
    main()
