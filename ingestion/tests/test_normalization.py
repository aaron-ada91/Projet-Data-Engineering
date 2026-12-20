from ingestion.internships.normalization import clean_text
import json
from pathlib import Path

def test_clean_extra_spaces():
    assert clean_text("  Stage   Data Analyst  ") == "Stage Data Analyst"


def test_clean_newlines():
    assert clean_text("Python\nSQL\tPower BI") == "Python SQL Power BI"


def test_clean_empty_values():
    assert clean_text("   ") is None
    assert clean_text(None) is None


def test_clean_unicode():
    assert clean_text("Cafe\u0301") == "Café"


def test_clean_invisible_characters():
    assert clean_text("\ufeffData\u200b Analyst") == "Data Analyst"


from datetime import date
from ingestion.internships.normalization import normalize_date


def test_normalize_french_date():
    assert normalize_date("12/01/2027") == "2027-01-12"


def test_normalize_iso_date():
    assert normalize_date("2027-01-12") == "2027-01-12"


def test_normalize_dash_date():
    assert normalize_date("12-01-2027") == "2027-01-12"


def test_normalize_relative_date():
    assert normalize_date(
        "il y a 3 jours",
        reference_date=date(2026, 12, 20),
    ) == "2026-12-17"


def test_normalize_invalid_date():
    assert normalize_date("31/02/2027") is None


def test_normalize_missing_date():
    assert normalize_date(None) is None


def test_relative_date_without_reference():
    assert normalize_date("il y a 3 jours") is None


from ingestion.internships.normalization import normalize_city


def test_normalize_paris():
    assert normalize_city("PARIS 5e arrondissement, Paris, FRANCE") == "Paris"


def test_normalize_lyon():
    assert normalize_city("LYON 3e arrondissement") == "Lyon"


def test_normalize_postal_code():
    assert normalize_city("75005 PARIS") == "Paris"


def test_normalize_city_spaces():
    assert normalize_city("  BORDEAUX  ") == "Bordeaux"


def test_normalize_missing_city():
    assert normalize_city(None) is None


from ingestion.internships.normalization import normalize_duration


def test_duration_months():
    assert normalize_duration("6 mois") == 6


def test_duration_english():
    assert normalize_duration("3 months") == 3


def test_duration_year():
    assert normalize_duration("1 an") == 12


def test_duration_range():
    assert normalize_duration("4 à 6 mois") is None


def test_duration_out_of_bounds():
    assert normalize_duration("36 mois") is None
    assert normalize_duration("0 mois") is None


def test_duration_missing():
    assert normalize_duration(None) is None
    assert normalize_duration("À définir") is None


from ingestion.internships.normalization import normalize_salary


def test_salary_monthly():
    assert normalize_salary("650 € / mois") == 650.0


def test_salary_french_decimal():
    assert normalize_salary("1 200,50 euros par mois") == 1200.5


def test_salary_english():
    assert normalize_salary("800 EUR/month") == 800.0


def test_salary_range():
    assert normalize_salary("600 à 800 € / mois") is None


def test_salary_hourly():
    assert normalize_salary("4,50 € / heure") is None


def test_salary_missing():
    assert normalize_salary(None) is None
    assert normalize_salary("Selon convention") is None


from ingestion.internships.normalization import extract_skills


def test_extract_basic_skills():
    assert extract_skills("Python, SQL et Power BI") == [
        "power bi", "python", "sql"
    ]


def test_extract_skill_aliases():
    assert extract_skills("Sklearn, apprentissage automatique") == [
        "machine learning", "scikit-learn"
    ]


def test_extract_duplicate_skills():
    assert extract_skills("Python, python, PYTHON") == ["python"]


def test_extract_false_positives():
    assert extract_skills("JavaScript, NoSQL et R&D") == ["nosql"]


def test_extract_overlapping_skills():
    assert extract_skills("Base de données No SQL") == ["nosql"]


def test_extract_special_characters():
    assert extract_skills("C++ et C#") == ["c#", "c++"]


def test_extract_r_language():
    assert extract_skills("Analyse statistique avec R") == ["r"]


def test_extract_missing_skills():
    assert extract_skills(None) == []
    assert extract_skills("Stage administratif") == []


from ingestion.internships.normalization import (
    normalize_remote,
    normalize_contract_type,
)


def test_remote_none():
    assert normalize_remote("Présentiel") == "none"


def test_remote_partial():
    assert normalize_remote("Hybride") == "partial"


def test_remote_full():
    assert normalize_remote("Full remote") == "full"


def test_remote_unknown():
    assert normalize_remote(None) == "unknown"
    assert normalize_remote("Télétravail possible") == "unknown"


def test_contract_internship():
    assert normalize_contract_type("Stage") == "stage"
    assert normalize_contract_type("Internship") == "stage"


def test_contract_apprenticeship():
    assert normalize_contract_type("Apprentissage") == "alternance"


def test_contract_other():
    assert normalize_contract_type("CDI") == "other"
    assert normalize_contract_type(None) == "other"


import hashlib
import pytest

from ingestion.internships.normalization import (
    generate_offer_id,
    generate_business_fingerprint,
)


def test_offer_id_k2_compatibility():

    expected = hashlib.sha256(
        b"mock:MOCK-0001"
    ).hexdigest()

    assert generate_offer_id("mock", "MOCK-0001") == expected


def test_offer_id_deterministic():

    first = generate_offer_id("pass", "S-2026-123456")
    second = generate_offer_id("pass", "S-2026-123456")

    assert first == second
    assert len(first) == 64


def test_offer_id_different_sources():

    assert generate_offer_id("pass", "123") != \
        generate_offer_id("inria", "123")


def test_offer_id_missing():

    with pytest.raises(ValueError):
        generate_offer_id("pass", None)


def test_business_fingerprint_normalized():

    first = generate_business_fingerprint(
        "Stage Data Analyst",
        "Société Alpha",
        "PARIS 5e arrondissement",
    )

    second = generate_business_fingerprint(
        "STAGE DATA ANALYST",
        "Societe Alpha",
        "Paris",
    )

    assert first == second
    assert len(first) == 64


def test_business_fingerprint_different_offers():

    assert generate_business_fingerprint(
        "Data Analyst", "Alpha", "Paris"
    ) != generate_business_fingerprint(
        "Data Engineer", "Alpha", "Paris"
    )


def test_business_fingerprint_missing():

    assert generate_business_fingerprint(
        "Data Analyst", None, "Paris"
    ) is None


from copy import deepcopy
from jsonschema import Draft202012Validator
from scrapy.http import HtmlResponse
from ingestion.internships.normalization import normalize_offer
from ingestion.internships.spiders.pass_spider import PassSpider


ROOT = Path(__file__).resolve().parents[2]

with open(ROOT / "contracts/offer.schema.json", encoding="utf-8") as f:
    OFFER_SCHEMA = json.load(f)

with open(ROOT / "contracts/fixtures/raw_offers.json", encoding="utf-8") as f:
    RAW_FIXTURES = json.load(f)

OFFER_VALIDATOR = Draft202012Validator(
    OFFER_SCHEMA,
    format_checker=Draft202012Validator.FORMAT_CHECKER,
)


def test_normalize_all_k2_fixtures():

    for raw in RAW_FIXTURES:

        result = normalize_offer(raw)

        if raw["parse_status"] == "rejected":
            assert result is None
        else:
            assert result is not None
            OFFER_VALIDATOR.validate(result)
            assert len(result) == 17


def test_normalized_offer_identifier():

    result = normalize_offer(RAW_FIXTURES[0])

    assert result["offer_id"] == generate_offer_id(
        "mock", "MOCK-0001"
    )


def test_normalized_offer_missing_values():

    result = normalize_offer(RAW_FIXTURES[0])

    assert result["company"] is None
    assert result["salary_monthly_eur"] is None
    assert result["remote"] == "unknown"


def test_normalize_short_description():

    raw = deepcopy(RAW_FIXTURES[0])
    raw["extracted"]["description"] = "Description trop courte"

    assert normalize_offer(raw) is None


def test_normalize_invalid_timestamp():

    raw = deepcopy(RAW_FIXTURES[0])
    raw["fetched_at"] = "invalid-date"

    assert normalize_offer(raw) is None


def test_pass_spider_to_normalized_offer():

    spider = PassSpider()

    html = """
        <h1>Stage Data Engineer</h1>
        <div>
            <p class="field__label">Numéro d'offre</p>
            <p class="field__item">S-2026-123456</p>
        </div>
        <div>
            <p class="field__label">Description du poste</p>
            <div class="field__item">
                Développement de pipelines de données avec Python,
                SQL, MongoDB et Docker pour une administration.
            </div>
        </div>
        <div>
            <p class="field__label">Entité</p>
            <p class="field__item">Ministère fictif</p>
        </div>
        <div>
            <p class="field__label">Localisation du poste</p>
            <p class="field__item">PARIS 5e arrondissement</p>
        </div>
    """

    response = HtmlResponse(
        url=f"{spider.base_url}/offre/test",
        body=html.encode("utf-8"),
        encoding="utf-8",
    )

    raw = spider.parse_offer(response)
    result = normalize_offer(raw)

    OFFER_VALIDATOR.validate(result)

    assert result["title"] == "Stage Data Engineer"
    assert result["company"] == "Ministère fictif"
    assert result["city"] == "Paris"
    assert result["contract_type"] == "stage"
    assert result["skills"] == [
        "docker", "mongodb", "python", "sql"
    ]
