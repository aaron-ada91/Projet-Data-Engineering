"""Construction du corps de création de l'index Elasticsearch des offres.

mapping.json décrit les réglages et le mapping. synonyms.txt est lu à part et injecté dans le filtre
fr_synonyms : on modifie les synonymes dans un fichier texte lisible, sans toucher au JSON.
"""

import json
from pathlib import Path

INDEXER_DIR = Path(__file__).resolve().parent
MAPPING_PATH = INDEXER_DIR / "mapping.json"
SYNONYMS_PATH = INDEXER_DIR / "synonyms.txt"


def load_synonyms(path: Path = SYNONYMS_PATH) -> list[str]:
    """Renvoie les règles de synonymes, sans les commentaires ni les lignes vides."""
    rules = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            rules.append(line)
    return rules


def index_body() -> dict:
    """Renvoie settings + mappings prêts à passer à indices.create."""
    body = json.loads(MAPPING_PATH.read_text(encoding="utf-8"))
    body["settings"]["analysis"]["filter"]["fr_synonyms"]["synonyms"] = load_synonyms()
    return body
