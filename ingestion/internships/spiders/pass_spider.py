import os

from urllib.parse import urlencode, urlparse, parse_qs
from datetime import datetime, timezone
from redis.exceptions import RedisError
from ..redis_store import RedisSeenStore

import scrapy


class PassSpider(scrapy.Spider):

    name = "pass"

    allowed_domains = [
        "pass.fonction-publique.gouv.fr"
    ]

    base_url = (
        "https://www.pass.fonction-publique.gouv.fr"
    )

    search_params = {
        "field_type_de_contrat_value[stage]": "stage",
        "field_domaine_d_activite_target_id[0]": "1085",
        "field_domaine_d_activite_target_id[1]": "1107",
        "page": 0,
    }

    start_urls = [
        f"{base_url}/recherche-offre?{urlencode(search_params)}"
    ]

    def extract_offer_links(self, response):

        links = response.css(
            'a[href^="/offre/"]::attr(href)'
        ).getall()

        # Conversion en URL absolues et suppression des doublons
        urls = list(dict.fromkeys(
            response.urljoin(link) for link in links
        ))

        return urls

    def get_next_page(self, response):

        max_pages = int(os.getenv("CRAWL_MAX_PAGES", "20"))

        current_params = parse_qs(urlparse(response.url).query)
        current_page = int(current_params.get("page", ["0"])[0])

        next_page = current_page + 1

        # Respect de la limite maximale
        if next_page >= max_pages:
            return None

        # Recherche du lien vers la page suivante
        for href in response.css("a::attr(href)").getall():

            parsed = urlparse(response.urljoin(href))
            params = parse_qs(parsed.query)

            if (
                parsed.netloc == urlparse(self.base_url).netloc
                and parsed.path == "/recherche-offre"
                and params.get("page") == [str(next_page)]
            ):
                search_params = {
                    **self.search_params,
                    "page": next_page,
                }

                return (
                    f"{self.base_url}/recherche-offre?"
                    f"{urlencode(search_params)}"
                )

        return None

    def extract_field(self, response, label):

        def normalize_label(value):
            return (
                " ".join(value.split())
                .replace("’", "'")
                .rstrip(":")
                .strip()
                .casefold()
            )

        expected_label = normalize_label(label)

        for element in response.css(".field__label"):

            actual_label = element.xpath("string(.)").get() or ""

            if normalize_label(actual_label) == expected_label:

                texts = element.xpath(
                    '../*[contains(@class, "field__item")]//text()'
                ).getall()

                value = " ".join(" ".join(texts).split())

                return value or None

        return None

    def extract_offer_data(self, response):

        title_texts = response.css("h1::text, h1 *::text").getall()
        title = " ".join(" ".join(title_texts).split())

        return {
            "title": title or None,
            "source_id": self.extract_field(response, "Numéro d'offre"),
            "description": self.extract_field(response, "Description du poste"),
            "employer_description": self.extract_field(response, "Description de l'employeur"),
            "company": self.extract_field(response, "Entité"),
            "administration": self.extract_field(response, "Administration de rattachement"),
            "department": self.extract_field(response, "Service d'affectation"),
            "location": self.extract_field(response, "Localisation du poste"),
            "address": self.extract_field(response, "Lieu d'affectation"),
            "education_level": self.extract_field(response, "Niveau de diplôme préparé"),
            "domain": self.extract_field(response, "Domaine d'activité"),
            "contract_type": self.extract_field(response, "Type de contrat"),
            "duration": self.extract_field(response, "Durée du stage"),
            "start_date": self.extract_field(response, "Date de début du stage"),
        }

    def parse_offer(self, response):

        extracted = self.extract_offer_data(response)

        if response.request is not None:

            original_url = response.request.meta.get("crawl_url")

            if original_url:
                extracted["crawl_url"] = original_url

        errors = []

        for field in ("title", "source_id", "description"):

            if not extracted.get(field):
                errors.append(f"missing_field:{field}")

        if response.status != 200:
            errors.append(f"http_error:{response.status}")

        return {
            "source": "pass",
            "source_id": extracted["source_id"],
            "url": response.url,
            "html": response.text,
            "extracted": extracted,
            "fetched_at": datetime.now(timezone.utc).isoformat(),
            "http_status": response.status,
            "parse_status": "rejected" if errors else "ok",
            "errors": errors,
        }

    def parse(self, response):

        offer_urls = self.extract_offer_links(response)

        self.logger.info(
            "Page collected: %s | Offers found: %s",
            response.url,
            len(offer_urls),
        )

        if not offer_urls:
            self.logger.warning(
                "No offers found. Possible empty page or HTML structure change."
            )
            return

        # Navigation vers chaque offre
        for url in offer_urls:

            if self.should_skip_offer(url):
                continue

            yield scrapy.Request(
                url=url,
                callback=self.parse_offer,
                errback=self.handle_error,
            )

        # Navigation vers la page suivante
        next_page = self.get_next_page(response)

        if next_page:
            yield scrapy.Request(
                url=next_page,
                callback=self.parse,
                errback=self.handle_error,
            )

    async def start(self):

        try:
            self.seen_store = RedisSeenStore()
            self.seen_store.ping()

        except RedisError:

            self.logger.warning(
                "Redis unavailable at startup. Full crawl mode enabled."
            )

            if self.seen_store is not None:
                self.seen_store.close()

            self.seen_store = None

        for url in self.start_urls:

            yield scrapy.Request(
                url=url,
                callback=self.parse,
                errback=self.handle_error,
                meta={"crawl_url": url},
            )

    def handle_error(self, failure):

        request = failure.request
        response = getattr(failure.value, "response", None)

        status = response.status if response is not None else None

        error = (
            f"http_error:{status}"
            if status is not None
            else f"network_error:{type(failure.value).__name__}"
        )

        self.logger.error(
            "Request failed: %s | %s",
            request.url,
            error,
        )

        # Une erreur de pagination ne constitue pas une offre
        if request.callback != self.parse_offer:
            return None

        return {
            "source": "pass",
            "source_id": None,
            "url": request.url,
            "html": None,
            "extracted": {},
            "fetched_at": datetime.now(timezone.utc).isoformat(),
            "http_status": status,
            "parse_status": "rejected",
            "errors": [error],
        }

    seen_store = None

    def should_skip_offer(self, url):

        force_refresh = os.getenv(
            "CRAWL_FORCE_REFRESH", "false"
        ).casefold() in {"true", "1", "yes"}

        if force_refresh or self.seen_store is None:
            return False

        try:

            if self.seen_store.is_seen("pass", url):

                crawler = getattr(self, "crawler", None)

                if crawler is not None and crawler.stats is not None:
                    crawler.stats.inc_value("ingestion/skipped_seen")

                return True

        except RedisError:

            self.logger.warning(
                "Redis unavailable. Continuing without incremental filtering."
            )

            self.seen_store.close()
            self.seen_store = None

        return False

    def closed(self, reason):

        if self.seen_store is not None:
            self.seen_store.close()

