"""Création de l'index et de son alias.

L'API et l'indexeur ne parlent jamais à un index directement, mais à l'alias « offers ».
L'index réel s'appelle offers_AAAAMMJJHHMMSS : la reconstruction (rebuild.py) en remplit un nouveau à côté,
puis bascule l'alias d'un coup, sans coupure.
"""

import re
import time
from datetime import datetime, timezone

from elasticsearch import Elasticsearch

from indexer.mapping import index_body


def create_dated_index(es: Elasticsearch, alias: str) -> str:
    """Crée un index vide offers_AAAAMMJJHHMMSS avec le mapping et renvoie son nom."""
    while True:
        name = f"{alias}_{datetime.now(timezone.utc):%Y%m%d%H%M%S}"
        if not es.indices.exists(index=name):
            es.indices.create(index=name, **index_body())
            return name
        time.sleep(0.1)  # deux créations dans la même seconde : on attend la suivante


def current_index(es: Elasticsearch, alias: str) -> str | None:
    """Renvoie l'index désigné par l'alias, ou None si l'alias n'existe pas."""
    if es.indices.exists_alias(name=alias):
        return next(iter(es.indices.get_alias(name=alias)))
    if es.indices.exists(index=alias):
        raise RuntimeError(f"« {alias} » est un index et non un alias : le supprimer, puis relancer")
    return None


def ensure_alias(es: Elasticsearch, alias: str) -> tuple[str, bool]:
    """Renvoie (index désigné par l'alias, True s'il vient d'être créé, donc vide)."""
    name = current_index(es, alias)
    if name:
        return name, False
    name = create_dated_index(es, alias)
    es.indices.put_alias(index=name, name=alias)
    return name, True


def dated_indices(es: Elasticsearch, alias: str) -> list[str]:
    """Tous les index offers_AAAAMMJJHHMMSS, y compris ceux qu'aucun alias ne désigne."""
    found = es.indices.get(index=f"{alias}_*", allow_no_indices=True)
    return [name for name in found if re.fullmatch(re.escape(alias) + r"_\d{14}", name)]


def switch_alias(es: Elasticsearch, alias: str, new_index: str) -> None:
    """Fait passer l'alias sur new_index en une seule opération : aucune recherche ne tombe dans le vide."""
    actions = [{"add": {"index": new_index, "alias": alias}}]
    old_index = current_index(es, alias)
    if old_index:
        actions.insert(0, {"remove": {"index": old_index, "alias": alias}})
    es.indices.update_aliases(actions=actions)
