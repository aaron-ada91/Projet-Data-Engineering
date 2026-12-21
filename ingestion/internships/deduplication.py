"""Conservative cross-source internship offer deduplication."""

from .normalization import generate_business_fingerprint


def normalize_description(description):
    """Normalize whitespace and case for description comparison."""

    if not isinstance(description, str):
        return ""

    return " ".join(description.split()).casefold()


def get_source_names(offer):
    """Return the platforms associated with an offer."""

    return {
        source["source"].casefold()
        for source in offer["sources"]
    }


def are_cross_source_duplicates(first, second):
    """Check whether two offers are likely identical across platforms."""

    # Do not merge distinct identifiers from the same platform.
    if get_source_names(first) & get_source_names(second):
        return False

    first_fingerprint = generate_business_fingerprint(
        first["title"],
        first["company"],
        first["city"],
    )

    second_fingerprint = generate_business_fingerprint(
        second["title"],
        second["company"],
        second["city"],
    )

    # Missing information prevents reliable matching.
    if first_fingerprint is None or second_fingerprint is None:
        return False

    if first_fingerprint != second_fingerprint:
        return False

    # Contract types must match.
    if first["contract_type"] != second["contract_type"]:
        return False

    # Reject conflicting information when both values are known.
    for field in ("start_date", "duration_months"):

        first_value = first.get(field)
        second_value = second.get(field)

        if (
            first_value is not None
            and second_value is not None
            and first_value != second_value
        ):
            return False

    first_description = normalize_description(
        first["description"]
    )

    second_description = normalize_description(
        second["description"]
    )

    # A business fingerprint alone is not sufficient.
    return (
        len(first_description) >= 50
        and first_description == second_description
    )


def find_duplicate(offer, candidates):
    """Return a duplicate only when exactly one candidate matches."""

    matches = [
        candidate
        for candidate in candidates
        if are_cross_source_duplicates(offer, candidate)
    ]

    if len(matches) == 1:
        return matches[0]

    return None
