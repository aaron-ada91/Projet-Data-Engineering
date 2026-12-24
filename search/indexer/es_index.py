"""Création de l'index et de son alias.

L'API et l'indexeur ne parlent jamais à un index directement, mais à l'alias « offers ».
L'index réel s'appelle offers_AAAAMMJJHHMMSS : la reconstruction (A3) pourra en remplir un nouveau à côté,
puis basculer l'alias d'un coup, sans coupure.
"""

from datetime import datetime, timezone

from elasticsearch import Elasticsearch

from indexer.mapping import index_body


def new_index_name(alias: str) -> str:
    return f"{alias}_{datetime.now(timezone.utc):%Y%m%d%H%M%S}"


def create_index(es: Elasticsearch, name: str) -> None:
    es.indices.create(index=name, **index_body())


def ensure_alias(es: Elasticsearch, alias: str) -> str:
    """Renvoie l'index désigné par l'alias ; le crée avec le mapping s'il n'existe pas encore."""
    if es.indices.exists_alias(name=alias):
        return next(iter(es.indices.get_alias(name=alias)))
    if es.indices.exists(index=alias):
        raise RuntimeError(f"« {alias} » est un index et non un alias : le supprimer, puis relancer")
    name = new_index_name(alias)
    create_index(es, name)
    es.indices.put_alias(index=name, name=alias)
    return name
