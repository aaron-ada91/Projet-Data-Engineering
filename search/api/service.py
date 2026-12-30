"""Appels à Elasticsearch derrière /search et /suggest. L'API (A6) n'a plus qu'à appeler ces deux fonctions."""

from dataclasses import replace

from elasticsearch import Elasticsearch

from api.query_builder import (
    SearchParams,
    apply_correction,
    build_correction,
    build_search,
    build_suggest,
    format_response,
    format_suggestions,
)


def search_offers(es: Elasticsearch, index: str, params: SearchParams) -> dict:
    """Corrige les fautes de frappe, puis cherche.

    Si q a été corrigé, la réponse contient en plus corrected_q : l'utilisateur doit savoir que l'on n'a pas
    cherché exactement ce qu'il a tapé.
    """
    took_ms, corrected_q = 0, params.q
    correction = build_correction(params.q)
    if correction:
        result = es.search(index=index, **correction)
        took_ms = result["took"]
        corrected_q = apply_correction(params.q, result)

    searched = replace(params, q=corrected_q)
    response = format_response(es.search(index=index, **build_search(searched)), searched)
    response["took_ms"] += took_ms
    if corrected_q != params.q:
        response["corrected_q"] = corrected_q
    return response


def suggest_titles(es: Elasticsearch, index: str, q: str) -> dict:
    return format_suggestions(es.search(index=index, **build_suggest(q)))
