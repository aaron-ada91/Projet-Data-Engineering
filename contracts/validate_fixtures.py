import json
from pathlib import Path
from jsonschema import Draft202012Validator

BASE_DIR = Path(__file__).resolve().parent
FIXTURES_DIR = BASE_DIR / "fixtures"


def load_json(path):
    with path.open(encoding="utf-8") as file:
        return json.load(file)


def create_validator(schema_filename):
    schema = load_json(BASE_DIR / schema_filename)

    Draft202012Validator.check_schema(schema)

    return Draft202012Validator(
        schema,
        format_checker=Draft202012Validator.FORMAT_CHECKER
    )


def validate_documents(filename, validator, expected_count,
                       expected_valid=True):

    documents = load_json(FIXTURES_DIR / filename)

    assert len(documents) == expected_count, (
        f"{filename}: nombre de documents incorrect"
    )

    for i, document in enumerate(documents, start=1):
        errors = list(validator.iter_errors(document))
        is_valid = not errors

        assert is_valid == expected_valid, (
            f"{filename}, document {i}: résultat inattendu. "
            f"Erreurs : {[error.message for error in errors]}"
        )

    print(f"[OK] {filename}: {len(documents)} tests réussis")


def validate_search_response(offer_validator):
    response = load_json(FIXTURES_DIR / "search_response.json")
    offers = load_json(FIXTURES_DIR / "offers_valid.json")

    matching_offers = [
        offer for offer in offers
        if offer["contract_type"] == "stage"
    ]

    assert response["total"] == len(matching_offers)
    assert response["page"] == 1
    assert len(response["hits"]) == response["size"] == 5

    for hit, expected_offer in zip(
        response["hits"], matching_offers
    ):
        offer = {
            key: value
            for key, value in hit.items()
            if key not in ["score", "highlight"]
        }

        offer_validator.validate(offer)
        assert offer == expected_offer

    print("[OK] search_response.json: réponse API cohérente")


if __name__ == "__main__":
    offer_validator = create_validator("offer.schema.json")
    raw_validator = create_validator("raw_offer.schema.json")
    crawl_validator = create_validator("crawl_run.schema.json")

    validate_documents(
        "offers_valid.json", offer_validator, 40
    )

    validate_documents(
        "offers_invalid.json", offer_validator, 8,
        expected_valid=False
    )

    validate_documents(
        "raw_offers.json", raw_validator, 10
    )

    validate_documents(
        "crawl_runs.json", crawl_validator, 3
    )

    validate_search_response(offer_validator)

    print("\nTous les tests de conformité ont réussi !")