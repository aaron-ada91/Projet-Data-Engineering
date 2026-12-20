import hashlib
import json
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path


def clean_text(value):

    if not isinstance(value, str):
        return None

    value = unicodedata.normalize("NFC", value)
    value = value.replace("\u200b", "").replace("\ufeff", "")
    value = " ".join(value.split())

    return value or None




def normalize_date(value, reference_date=None):

    value = clean_text(value)

    if value is None:
        return None

    # Formats absolus
    for date_format in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):

        try:
            return datetime.strptime(value, date_format).date().isoformat()
        except ValueError:
            continue

    # Dates relatives
    match = re.fullmatch(r"il y a (\d+) jours?", value.casefold())

    if match and reference_date is not None:

        days = int(match.group(1))

        try:
            return (reference_date - timedelta(days=days)).isoformat()
        except OverflowError:
            return None

    # Date non reconnue
    return None


def normalize_city(value):

    value = clean_text(value)

    if value is None:
        return None

    # Premier élément d'une localisation structurée
    city = value.split(",")[0].strip()

    # Suppression des arrondissements
    city = re.sub(
        r"\s+\d+(?:er|e|eme|ème)?(?:\s+arrondissement)?$",
        "",
        city,
        flags=re.IGNORECASE,
    )

    # Suppression d'un éventuel code postal
    city = re.sub(r"^\d{5}\s+", "", city)
    city = re.sub(r"\s+\d{5}$", "", city)

    return city.strip().title() or None


def normalize_duration(value):

    value = clean_text(value)

    if value is None:
        return None

    value = value.casefold()

    # Durée exprimée en mois
    match = re.fullmatch(r"(\d+)\s*(?:mois|months?)", value)

    if match:
        months = int(match.group(1))
        return months if 1 <= months <= 24 else None

    # Durée exprimée en années
    match = re.fullmatch(r"(\d+)\s*(?:ans?|années?|years?)", value)

    if match:
        months = int(match.group(1)) * 12
        return months if 1 <= months <= 24 else None

    return None


def normalize_salary(value):

    value = clean_text(value)

    if value is None:
        return None

    pattern = (
        r"((?:\d{1,3}(?: \d{3})+|\d+)(?:[,.]\d{1,2})?)"
        r"\s*(?:€|euros?|eur)"
        r"\s*(?:/\s*mois|par mois|/\s*month|per month)"
    )

    match = re.fullmatch(pattern, value, flags=re.IGNORECASE)

    if not match:
        return None

    amount = match.group(1)
    amount = amount.replace(" ", "").replace(",", ".")

    return float(amount)




@lru_cache(maxsize=1)
def load_skill_patterns():

    root = Path(__file__).resolve().parents[2]

    with open(root / "contracts/skills.json", encoding="utf-8") as file:
        dictionary = json.load(file)

    patterns = []

    for skill, aliases in dictionary.items():

        for alias in aliases:

            # R seul est traité de manière conservatrice
            if alias == "r":
                pattern = re.compile(r"(?<!\w)R(?!\w|\s*&\s*D)")
            else:
                pattern = re.compile(
                    rf"(?<!\w){re.escape(alias)}(?!\w)",
                    flags=re.IGNORECASE,
                )

            patterns.append((skill, pattern))

    return patterns


def extract_skills(value):

    value = clean_text(value)

    if value is None:
        return []

    matches = []

    for skill, pattern in load_skill_patterns():

        for match in pattern.finditer(value):
            matches.append((match.start(), match.end(), skill))

    # Priorité aux expressions les plus longues
    matches.sort(key=lambda match: (-(match[1] - match[0]), match[0]))

    selected = []
    skills = set()

    for start, end, skill in matches:

        if any(start < previous_end and end > previous_start
               for previous_start, previous_end in selected):
            continue

        selected.append((start, end))
        skills.add(skill)

    return sorted(skills)


def normalize_remote(value):

    value = clean_text(value)

    if value is None:
        return "unknown"

    value = value.casefold()

    if value in {
        "non",
        "sans télétravail",
        "pas de télétravail",
        "présentiel",
        "on-site",
        "none",
    }:
        return "none"

    if value in {
        "hybride",
        "hybrid",
        "télétravail partiel",
        "partial",
    }:
        return "partial"

    if value in {
        "full remote",
        "100% télétravail",
        "télétravail intégral",
        "full",
    }:
        return "full"

    return "unknown"


def normalize_contract_type(value):

    value = clean_text(value)

    if value is None:
        return "other"

    value = value.casefold()

    if value in {"stage", "internship", "stagiaire"}:
        return "stage"

    if value in {
        "alternance",
        "apprentissage",
        "contrat d'apprentissage",
        "contrat de professionnalisation",
        "apprenticeship",
    }:
        return "alternance"

    return "other"




def generate_offer_id(source, source_id):

    source = clean_text(source)
    source_id = clean_text(source_id)

    if not source or not source_id:
        raise ValueError("Source and source_id are required")

    key = f"{source.casefold()}:{source_id}"

    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def generate_business_fingerprint(title, company, city):

    values = [
        clean_text(title),
        clean_text(company),
        normalize_city(city),
    ]

    # Éviter de rapprocher des offres insuffisamment renseignées
    if not all(values):
        return None

    normalized = []

    for value in values:

        value = unicodedata.normalize("NFKD", value.casefold())

        value = "".join(
            char for char in value
            if not unicodedata.combining(char)
        )

        normalized.append(value)

    key = json.dumps(normalized, ensure_ascii=False)

    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def normalize_offer(raw):

    # Ne pas normaliser les documents rejetés par le scraper
    if raw.get("parse_status") != "ok":
        return None

    extracted = raw.get("extracted", {})

    source = clean_text(raw.get("source"))
    source_id = clean_text(raw.get("source_id"))
    url = clean_text(raw.get("url"))

    title = clean_text(extracted.get("title"))
    description = clean_text(extracted.get("description"))

    # Vérification des champs indispensables
    if not source or not source_id or not url:
        return None

    if not title or not 3 <= len(title) <= 200:
        return None

    if not description or len(description) < 50:
        return None

    # Horodatage de référence
    try:
        fetched_at = datetime.fromisoformat(raw["fetched_at"])

        if fetched_at.tzinfo is None:
            return None

        fetched_at = fetched_at.astimezone(timezone.utc)

    except (KeyError, ValueError, TypeError):
        return None

    timestamp = fetched_at.isoformat()

    # Employeur et localisation
    company = (
        clean_text(extracted.get("company"))
        or clean_text(extracted.get("administration"))
    )

    city = normalize_city(
        extracted.get("location") or extracted.get("city")
    )

    # Extraction des compétences depuis le texte
    skills = set(extract_skills(f"{title} {description}"))

    # Conservation des compétences déjà structurées
    known_skills = {
        skill for skill, pattern in load_skill_patterns()
    }

    for skill in extracted.get("skills") or []:

        skill = clean_text(skill)

        if skill:

            if skill.casefold() in known_skills:
                skills.add(skill.casefold())
            else:
                skills.update(extract_skills(skill))

    # Type de contrat
    raw_contract = clean_text(extracted.get("contract_type"))
    contract_type = normalize_contract_type(raw_contract)

    if raw_contract is None:

        # Notre spider PASS collecte uniquement les résultats
        # filtrés sur les stages.
        if source == "pass":
            contract_type = "stage"

        elif re.search(
            r"\b(stage|internship|stagiaire)\b",
            title,
            flags=re.IGNORECASE,
        ):
            contract_type = "stage"

    # Construction des 17 champs du contrat K2
    return {
        "schema_version": 1,
        "offer_id": generate_offer_id(source, source_id),
        "title": title,
        "company": company,
        "description": description,
        "city": city,
        "remote": normalize_remote(extracted.get("remote")),
        "contract_type": contract_type,
        "duration_months": normalize_duration(extracted.get("duration")),
        "start_date": normalize_date(
            extracted.get("start_date"),
            fetched_at.date(),
        ),
        "salary_monthly_eur": normalize_salary(extracted.get("salary")),
        "skills": sorted(skills),
        "published_at": normalize_date(
            extracted.get("published_at"),
            fetched_at.date(),
        ),
        "sources": [
            {
                "source": source,
                "source_id": source_id,
                "url": url,
                "first_seen_at": timestamp,
            }
        ],
        "first_seen_at": timestamp,
        "last_seen_at": timestamp,
        "updated_at": timestamp,
    }

