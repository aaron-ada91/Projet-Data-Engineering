"""Reconstruction complète de l'index Elasticsearch depuis MongoDB, sans aucune requête vers le site source.

    python -m indexer.rebuild

Utile quand l'index a été supprimé, ou quand le mapping, l'analyzer ou les synonymes ont changé.

1. Créer un nouvel index offers_AAAAMMJJHHMMSS, à côté de l'ancien qui continue de répondre.
2. Y charger toutes les offres de MongoDB.
3. Vérifier que le nombre de documents est exact.
4. Basculer l'alias offers en une opération, puis supprimer les anciens index.

Au moindre problème avant l'étape 4, le nouvel index est supprimé et l'ancien reste en service.
Ne pas lancer deux reconstructions en même temps : la première finie supprimerait l'index de l'autre.
"""

import logging
import os
import sys

from elasticsearch import helpers
from pymongo import DESCENDING

from indexer.es_index import create_dated_index, dated_indices, switch_alias
from indexer.sync import Indexer, build_from_env, log_refused, parse_time, to_es_document

log = logging.getLogger("rebuild")


class RebuildError(Exception):
    """Reconstruction abandonnée ; l'ancien index, s'il existe, est toujours en service."""


def load_all(indexer: Indexer, index: str) -> int:
    """Charge toutes les offres dans index ; renvoie le nombre d'offres lues dans MongoDB."""
    read = 0

    def actions():
        nonlocal read
        for doc in indexer.offers.find():
            read += 1
            yield {"_index": index, "_id": doc["offer_id"], "_source": to_es_document(doc)}

    _, errors = helpers.bulk(indexer.es, actions(), raise_on_error=False)
    if errors:
        log_refused(errors)
        raise RebuildError(f"{len(errors)} offre(s) refusée(s) par Elasticsearch")
    return read


def rebuild(indexer: Indexer) -> dict:
    """Reconstruit l'index ; renvoie le nouvel index, le nombre d'offres et les index supprimés."""
    es, alias = indexer.es, indexer.alias

    # Repère pris AVANT le chargement : une offre modifiée pendant la reconstruction a un updated_at plus
    # récent, donc la prochaine synchronisation la relira.
    newest = indexer.offers.find_one(sort=[("updated_at", DESCENDING)])
    if newest is None:
        raise RebuildError("aucune offre dans MongoDB, l'index n'est pas remplacé par un index vide")

    new_index = create_dated_index(es, alias)
    try:
        expected = load_all(indexer, new_index)
        es.indices.refresh(index=new_index)
        count = es.count(index=new_index)["count"]
        if count != expected:
            raise RebuildError(f"{count} documents indexés pour {expected} offres lues")
        switch_alias(es, alias, new_index)
    except BaseException:
        es.indices.delete(index=new_index, ignore_unavailable=True)
        raise

    indexer.write_progress(parse_time(newest["updated_at"]), has_news=True)

    # L'ancien index, plus ceux laissés par une reconstruction interrompue brutalement.
    removed = [name for name in dated_indices(es, alias) if name != new_index]
    for name in removed:
        es.indices.delete(index=name, ignore_unavailable=True)

    log.info("%d offre(s) dans %s ; index supprimé(s) : %s", count, new_index, ", ".join(removed) or "aucun")
    return {"index": new_index, "count": count, "removed": removed}


def main() -> int:
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s %(message)s"
    )
    logging.getLogger("elastic_transport").setLevel(logging.WARNING)
    try:
        rebuild(build_from_env())
    except Exception as error:
        log.error("Reconstruction abandonnée : %s", error)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
