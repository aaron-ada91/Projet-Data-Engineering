import hashlib
import json
from pathlib import Path

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
FIXTURES_DIR.mkdir(exist_ok=True)

ROLES = [
    ("Data Analyst", ["python", "sql", "power bi"]),
    ("Data Scientist", ["python", "pandas", "scikit-learn"]),
    ("Data Engineer", ["python", "sql", "spark"]),
    ("Machine Learning Engineer", ["python", "pytorch", "docker"]),
    ("AI Engineer", ["python", "llm", "rag"]),
    ("MLOps Engineer", ["docker", "kubernetes", "mlflow"]),
    ("BI Analyst", ["sql", "excel", "power bi"]),
    ("Statisticien", ["r", "python", "statistics"])
]

CITIES = ["Paris", "Lyon", "Nantes", "Toulouse", "Bordeaux"]

COMPANIES = [
    "Nova Data",
    "Atlas Intelligence",
    "Horizon Analytics",
    "Synapse Technologies",
    "Quantum Insights"
]

TIMESTAMP = "2026-12-19T10:00:00Z"


def generate_offers():
    offers = []

    for i in range(40):
        role, skills = ROLES[i % len(ROLES)]
        city = CITIES[i % len(CITIES)]
        company = COMPANIES[(i // 5) % len(COMPANIES)]

        source_id = f"MOCK-{i + 1:04d}"

        offer_id = hashlib.sha256(
            f"mock:{source_id}".encode("utf-8")
        ).hexdigest()

        contract_type = "stage"

        if i >= 38:
            contract_type = "other"
        elif i >= 36:
            contract_type = "alternance"

        prefix = {
            "stage": "Stage",
            "alternance": "Alternance",
            "other": "Emploi"
        }[contract_type]

        if i % 4 == 0:
            description = (
                f"Join {company} as a {role} in {city}. "
                f"You will contribute to data projects using "
                f"{', '.join(skills)} and collaborate with "
                "engineering teams to deliver reliable solutions."
            )
        else:
            description = (
                f"Rejoignez {company} à {city} pour une mission "
                f"de {role}. Vous participerez à des projets Data "
                f"et IA en utilisant {', '.join(skills)}. "
                "Vous contribuerez également à la qualité des données."
            )

        offer = {
            "schema_version": 1,
            "offer_id": offer_id,
            "title": f"{prefix} {role} (H/F)",
            "company": company if i % 13 != 0 else None,
            "description": description,
            "city": city,
            "remote": ["none", "partial", "full", "unknown"][i % 4],
            "contract_type": contract_type,
            "duration_months": None if i % 7 == 0 else [4, 5, 6][i % 3],
            "start_date": None if i % 6 == 0 else "2027-03-01",
            "salary_monthly_eur": None if i % 5 == 0 else 700 + i * 25,
            "skills": sorted(skills),
            "published_at": f"2026-12-{i % 19 + 1:02d}",
            "sources": [
                {
                    "source": "mock",
                    "source_id": source_id,
                    "url": f"https://example.org/offres/{source_id}",
                    "first_seen_at": TIMESTAMP
                }
            ],
            "first_seen_at": TIMESTAMP,
            "last_seen_at": TIMESTAMP,
            "updated_at": TIMESTAMP
        }

        offers.append(offer)

    return offers


def generate_invalid_offers(offers):
    from copy import deepcopy

    invalid = [deepcopy(offers[i]) for i in range(8)]

    # 1. Titre vide
    invalid[0]["title"] = ""

    # 2. Description trop courte
    invalid[1]["description"] = "Stage Data"

    # 3. Date dans un format incorrect
    invalid[2]["published_at"] = "19/12/2026"

    # 4. Champ obligatoire absent
    del invalid[3]["city"]

    # 5. Rémunération de type incorrect
    invalid[4]["salary_monthly_eur"] = "1000 euros"

    # 6. Valeur de télétravail non autorisée
    invalid[5]["remote"] = "sometimes"

    # 7. Compétences dupliquées
    invalid[6]["skills"] = ["python", "python"]

    # 8. Champ non prévu dans le contrat
    invalid[7]["unexpected_field"] = True

    return invalid


def save_fixture(filename, data):
    output_path = FIXTURES_DIR / filename

    with output_path.open("w", encoding="utf-8") as file:
        json.dump(data, file, ensure_ascii=False, indent=2)

    print(f"{len(data)} documents générés : {filename}")

def generate_raw_offers(offers):
    from html import escape

    raw_offers = []

    for i, offer in enumerate(offers[:8]):
        source = offer["sources"][0]

        date_formats = [
            "15/12/2026",
            "15 décembre 2026",
            "2026-12-15"
        ]

        raw = {
            "source": "mock",
            "source_id": source["source_id"],
            "url": source["url"],
            "html": (
                f'<h1>{escape(offer["title"])}</h1>'
                f'<div class="description">'
                f'{escape(offer["description"])}</div>'
            ),
            "extracted": {
                "title": f'  {offer["title"]}  ',
                "company": offer["company"],
                "description": offer["description"],
                "location": f'  {offer["city"]}  ',
                "published_at": date_formats[i % 3],
                "skills": offer["skills"]
            },
            "fetched_at": TIMESTAMP,
            "http_status": 200,
            "parse_status": "ok",
            "errors": []
        }

        raw_offers.append(raw)

    # Page introuvable
    raw_offers.append({
        "source": "mock",
        "source_id": None,
        "url": "https://example.org/offres/not-found",
        "html": None,
        "extracted": {},
        "fetched_at": TIMESTAMP,
        "http_status": 404,
        "parse_status": "rejected",
        "errors": ["HTTP 404: page not found"]
    })

    # Structure HTML modifiée
    raw_offers.append({
        "source": "mock",
        "source_id": "MOCK-BROKEN",
        "url": "https://example.org/offres/broken",
        "html": "<html><body><div>Unknown structure</div></body></html>",
        "extracted": {},
        "fetched_at": TIMESTAMP,
        "http_status": 200,
        "parse_status": "rejected",
        "errors": ["Missing title", "Missing description"]
    })

    return raw_offers

def generate_crawl_runs():
    return [
        {
            "run_id": "MOCK-RUN-001",
            "source": "mock",
            "started_at": "2026-12-19T10:00:00Z",
            "finished_at": "2026-12-19T10:10:00Z",
            "status": "ok",
            "pages_listed": 4,
            "details_fetched": 40,
            "inserted": 40,
            "merged": 0,
            "rejected": 0,
            "http_errors": {},
            "fill_rates": {
                "title": 1.0,
                "description": 1.0,
                "company": 0.9,
                "city": 1.0
            }
        },
        {
            "run_id": "MOCK-RUN-002",
            "source": "mock",
            "started_at": "2026-12-20T10:00:00Z",
            "finished_at": "2026-12-20T10:05:00Z",
            "status": "degraded",
            "pages_listed": 2,
            "details_fetched": 10,
            "inserted": 4,
            "merged": 1,
            "rejected": 5,
            "http_errors": {
                "404": 2,
                "429": 1
            },
            "fill_rates": {
                "title": 0.8,
                "description": 0.5,
                "company": 0.7,
                "city": 0.8
            }
        },
        {
            "run_id": "MOCK-RUN-003",
            "source": "mock",
            "started_at": "2026-12-21T10:00:00Z",
            "finished_at": "2026-12-21T10:01:00Z",
            "status": "failed",
            "pages_listed": 0,
            "details_fetched": 0,
            "inserted": 0,
            "merged": 0,
            "rejected": 0,
            "http_errors": {
                "503": 1
            },
            "fill_rates": {}
        }
    ]

def generate_search_response(offers):
    from collections import Counter

    # Simulation d'une recherche filtrée sur les stages
    matching_offers = [
        offer for offer in offers
        if offer["contract_type"] == "stage"
    ]

    facets = {}

    for field in ["city", "remote", "contract_type"]:
        counts = Counter(
            offer[field]
            for offer in matching_offers
            if offer[field] is not None
        )

        facets[field] = [
            {"value": value, "count": count}
            for value, count in counts.most_common()
        ]

    skill_counts = Counter(
        skill
        for offer in matching_offers
        for skill in offer["skills"]
    )

    facets["skills"] = [
        {"value": value, "count": count}
        for value, count in skill_counts.most_common()
    ]

    hits = [
        {
            **offer,
            "score": 1.0,
            "highlight": {}
        }
        for offer in matching_offers[:5]
    ]

    return {
        "total": len(matching_offers),
        "page": 1,
        "size": 5,
        "took_ms": 12,
        "cached": False,
        "hits": hits,
        "facets": facets
    }
    
if __name__ == "__main__":
    offers = generate_offers()
    invalid_offers = generate_invalid_offers(offers)

    save_fixture("offers_valid.json", offers)
    save_fixture("offers_invalid.json", invalid_offers)
    save_fixture("raw_offers.json", generate_raw_offers(offers))
    save_fixture("crawl_runs.json", generate_crawl_runs())
    
    
search_response = generate_search_response(offers)

with (FIXTURES_DIR / "search_response.json").open(
    "w", encoding="utf-8"
) as file:
    json.dump(search_response, file, ensure_ascii=False, indent=2)

print("Réponse API fictive générée : search_response.json")