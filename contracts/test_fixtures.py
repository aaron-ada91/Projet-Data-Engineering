import pytest

from contracts.validate_fixtures import (
    create_validator,
    validate_documents,
    validate_search_response,
)


@pytest.mark.parametrize(
    "filename,schema_filename,count,expected_valid",
    [
        ("offers_valid.json", "offer.schema.json", 40, True),
        ("offers_invalid.json", "offer.schema.json", 8, False),
        ("raw_offers.json", "raw_offer.schema.json", 10, True),
        ("crawl_runs.json", "crawl_run.schema.json", 3, True),
    ],
)
def test_documents(filename, schema_filename, count, expected_valid):
    validator = create_validator(schema_filename)

    validate_documents(
        filename,
        validator,
        count,
        expected_valid,
    )


def test_search_response():
    validator = create_validator("offer.schema.json")
    validate_search_response(validator)