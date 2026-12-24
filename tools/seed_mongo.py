"""Charge les offres fictives du contrat dans MongoDB, à la place du scraper.

Sert à développer et tester la recherche sans dépendre de la collecte réelle :
    python tools/seed_mongo.py                      # contracts/fixtures/offers_valid.json
    python tools/seed_mongo.py --file autre.json

Chaque offre est d'abord validée contre contracts/offer.schema.json : une offre invalide arrête tout,
rien n'est écrit. L'écriture se fait par offer_id (upsert) : relancer le script ne crée aucun doublon.
"""

import argparse
import json
import os
import sys
from pathlib import Path

from jsonschema import Draft202012Validator
from pymongo import ASCENDING, MongoClient, ReplaceOne

REPO_ROOT = Path(__file__).resolve().parent.parent
SCHEMA_PATH = REPO_ROOT / "contracts" / "offer.schema.json"
DEFAULT_FILE = REPO_ROOT / "contracts" / "fixtures" / "offers_valid.json"


def load_offers(path: Path) -> list[dict]:
    """Lit les offres et les valide toutes ; lève ValueError à la première offre invalide."""
    offers = json.loads(path.read_text(encoding="utf-8"))
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER)
    for position, offer in enumerate(offers):
        errors = sorted(validator.iter_errors(offer), key=lambda e: list(e.path))
        if errors:
            first = errors[0]
            where = ".".join(str(p) for p in first.path) or "(racine)"
            raise ValueError(f"offre n°{position} ({offer.get('offer_id')}) invalide, champ {where} : {first.message}")
    return offers


def ensure_indexes(collection) -> None:
    """Mêmes index (mêmes noms) que la collecte, pour que les deux parties créent la même chose."""
    collection.create_index([("offer_id", ASCENDING)], unique=True, name="unique_offer_id")
    collection.create_index([("updated_at", ASCENDING)], name="offer_updated_at")


def seed(collection, offers: list[dict]) -> dict:
    """Écrit les offres par offer_id ; renvoie le nombre d'offres créées et remplacées."""
    ensure_indexes(collection)
    operations = [ReplaceOne({"offer_id": o["offer_id"]}, o, upsert=True) for o in offers]
    result = collection.bulk_write(operations, ordered=False)
    return {"inserted": result.upserted_count, "replaced": result.matched_count}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--file", type=Path, default=DEFAULT_FILE, help="fichier JSON d'offres")
    args = parser.parse_args()

    try:
        offers = load_offers(args.file)
    except ValueError as error:
        print(f"Aucune offre écrite : {error}", file=sys.stderr)
        return 1

    client = MongoClient(os.environ.get("MONGO_URI", "mongodb://localhost:27017"), serverSelectionTimeoutMS=5000)
    collection = client[os.environ.get("MONGO_DB", "internship_search")]["offers"]
    counts = seed(collection, offers)
    print(f"{len(offers)} offres chargées : {counts['inserted']} nouvelles, {counts['replaced']} déjà présentes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
