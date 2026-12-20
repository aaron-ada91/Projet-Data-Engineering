import json
from pathlib import Path

import scrapy
from scrapy.http import HtmlResponse
from scrapy.spidermiddlewares.httperror import HttpError
from twisted.python.failure import Failure
from jsonschema import Draft202012Validator

from ingestion.internships.spiders.pass_spider import PassSpider


spider = PassSpider()

PROJECT_ROOT = Path(__file__).resolve().parents[2]

with open(PROJECT_ROOT / "contracts/raw_offer.schema.json") as file:
    schema = json.load(file)

validator = Draft202012Validator(
    schema,
    format_checker=Draft202012Validator.FORMAT_CHECKER,
)


def make_response(html, url=None):

    return HtmlResponse(
        url=url or spider.start_urls[0],
        body=html.encode("utf-8"),
        encoding="utf-8",
    )


# Test 1 : extraction et suppression des doublons
def test_extract_offer_links():

    response = make_response("""
        <a href="/offre/data-analyst">Data Analyst</a>
        <a href="/offre/data-engineer">Data Engineer</a>
        <a href="/offre/data-analyst">Doublon</a>
        <a href="/contact">Contact</a>
    """)

    links = spider.extract_offer_links(response)

    assert len(links) == 2
    assert len(set(links)) == 2


# Test 2 : pagination
def test_next_page(monkeypatch):

    monkeypatch.setenv("CRAWL_MAX_PAGES", "20")

    response = make_response(
        '<a href="?page=1">Suivant</a>'
    )

    next_page = spider.get_next_page(response)

    assert "page=1" in next_page
    assert "1085" in next_page
    assert "1107" in next_page


# Test 3 : dernière page
def test_last_page():

    response = make_response("<html>Dernière page</html>")

    assert spider.get_next_page(response) is None


# Test 4 : limite maximale de pagination
def test_max_pages(monkeypatch):

    monkeypatch.setenv("CRAWL_MAX_PAGES", "1")

    response = make_response(
        '<a href="?page=1">Suivant</a>'
    )

    assert spider.get_next_page(response) is None


# Test 5 : document brut valide
def test_valid_offer():

    response = make_response("""
        <h1>Stage Data Analyst</h1>
        <div>
            <p class="field__label">Numéro d'offre</p>
            <p class="field__item">S-2026-123456</p>
        </div>
        <div>
            <h2 class="field__label">Description du poste</h2>
            <div class="field__item">
                Analyse de données avec Python et SQL.
            </div>
        </div>
    """, f"{spider.base_url}/offre/test")

    document = spider.parse_offer(response)

    validator.validate(document)

    assert document["parse_status"] == "ok"
    assert document["source_id"] == "S-2026-123456"
    assert document["errors"] == []


# Test 6 : document incomplet
def test_missing_fields():

    response = make_response("<h1>Stage Data Analyst</h1>")

    document = spider.parse_offer(response)

    validator.validate(document)

    assert document["parse_status"] == "rejected"
    assert "missing_field:source_id" in document["errors"]
    assert "missing_field:description" in document["errors"]


# Test 7 : orchestration des requêtes
def test_parse_requests(monkeypatch):

    monkeypatch.setenv("CRAWL_MAX_PAGES", "20")

    response = make_response("""
        <a href="/offre/data-analyst">Data Analyst</a>
        <a href="/offre/data-engineer">Data Engineer</a>
        <a href="?page=1">Suivant</a>
    """)

    requests = list(spider.parse(response))

    assert len(requests) == 3
    assert requests[0].callback == spider.parse_offer
    assert requests[2].callback == spider.parse

    assert all(
        request.errback == spider.handle_error
        for request in requests
    )


# Test 8 : gestion d'une erreur HTTP 404
def test_http_error():

    request = scrapy.Request(
        url=f"{spider.base_url}/offre/test",
        callback=spider.parse_offer,
    )

    response = HtmlResponse(
        url=request.url,
        status=404,
        request=request,
    )

    failure = Failure(HttpError(response))
    failure.request = request

    document = spider.handle_error(failure)

    validator.validate(document)

    assert document["http_status"] == 404
    assert document["parse_status"] == "rejected"
    assert "http_error:404" in document["errors"]
    
# Test 9 : variations des libellés HTML
def test_label_normalization():

    response = make_response("""
        <div>
            <p class="field__label">  DOMAINE D’ACTIVITÉ : </p>
            <p class="field__item">Big data et statistiques</p>
        </div>
    """)

    result = spider.extract_field(response, "Domaine d'activité")

    assert result == "Big data et statistiques"