"""Generate the synthetic online store dataset described in docs/dataset_design.md.

Current stage: clean `customers` table. Intentional defects (such as missing
emails, DQ-2) are injected in a later step, after the clean data is validated.

Usage:
    python scripts/generate_data.py

Requires Python 3.9+ and no third-party packages.
"""

import csv
import random
import re
import unicodedata
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

SEED = 42
CUSTOMER_COUNT = 1_000
REGISTERED_FROM = datetime(2024, 1, 1, tzinfo=timezone.utc)
REGISTERED_UNTIL = datetime(2026, 1, 1, tzinfo=timezone.utc)  # exclusive

PROJECT_ROOT = Path(__file__).resolve().parents[1]
CUSTOMERS_PATH = PROJECT_ROOT / "data" / "raw" / "customers.csv"

CUSTOMER_FIELDS = [
    "customer_id",
    "first_name",
    "last_name",
    "email",
    "address_line",
    "city",
    "postal_code",
    "country_code",
    "registered_at",
]

# In postal masks, "9" is a digit from 1 to 9, "0" is any digit, "A" is a letter.
# The mix deliberately includes abbreviable street types, special characters,
# and postal codes with spaces, which the DQ-5 variants need later.
COUNTRIES = {
    "DE": {
        "weight": 35,
        "first_names": ["Anna", "Lukas", "Jürgen", "Sophie", "Felix", "Käthe",
                        "Jonas", "Mia", "Paul", "Lena", "Björn", "Clara"],
        "last_names": ["Müller", "Schneider", "Weiß", "Fischer", "Schäfer",
                       "Becker", "Köhler", "Hoffmann", "Krüger", "Wagner"],
        "streets": ["Lindenhofer Straße", "Silberbacher Straße",
                    "Rabenfelder Straße", "Mühlgartener Straße",
                    "Ahornweg", "Drosselgrund", "Am Kupferteich"],
        "cities": ["München", "Köln", "Berlin", "Hamburg", "Leipzig", "Nürnberg"],
        "postal_masks": ["00900"],
        "number_first": False,
    },
    "AT": {
        "weight": 10,
        "first_names": ["Johanna", "Tobias", "Elisabeth", "Maximilian",
                        "Katharina", "Florian", "Theresa", "Jörg"],
        "last_names": ["Gruber", "Huber", "Steiner", "Mayr", "Pichler",
                       "Grünwald", "Hofer", "Lechner"],
        "streets": ["Gamsbacher Straße", "Enzianhofer Straße", "Föhrenweg",
                    "Almrauschgasse", "Steinadlergasse"],
        "cities": ["Wien", "Graz", "Linz", "Salzburg", "Innsbruck"],
        "postal_masks": ["9000"],
        "number_first": False,
    },
    "NL": {
        "weight": 20,
        "first_names": ["Daan", "Emma", "Sem", "Julia", "Bram", "Fleur",
                        "Lotte", "Thijs", "Noor", "Ruben"],
        "last_names": ["de Vries", "Jansen", "Bakker", "Visser", "Smit",
                       "Mulder", "van Dijk", "Bos", "Dekker"],
        "streets": ["Zilverreigerstraat", "Molenwiekstraat", "Koperdraadstraat",
                    "Waterlelielaan", "Turfschipperspad"],
        "cities": ["Amsterdam", "Utrecht", "Rotterdam", "Eindhoven", "Groningen"],
        "postal_masks": ["9000 AA"],
        "number_first": False,
    },
    "FR": {
        "weight": 20,
        "first_names": ["Camille", "Hugo", "Léa", "Théo", "Chloé", "Louis",
                        "Élodie", "Antoine", "Manon", "Zoé"],
        "last_names": ["Martin", "Bernard", "Lefèvre", "Moreau", "Girard",
                       "Mercier", "Rousseau", "Béranger", "Fontaine"],
        "streets": ["Avenue des Tilleuls Argentés", "Avenue du Vieux Phare",
                    "Boulevard des Horlogers", "Rue du Renard Bleu",
                    "Rue des Trois Lanternes"],
        "cities": ["Paris", "Lyon", "Nantes", "Bordeaux", "Lille", "Orléans"],
        "postal_masks": ["09000", "90000"],
        "number_first": True,
    },
    "SE": {
        "weight": 15,
        "first_names": ["Elsa", "Oskar", "Maja", "Åke", "Linnéa", "Axel",
                        "Saga", "Göran", "Ebba", "Nils"],
        "last_names": ["Andersson", "Lindström", "Nyberg", "Sjöberg",
                       "Holmgren", "Åström", "Bergman", "Ekdahl"],
        "streets": ["Björkdungegatan", "Silverrävsgatan", "Älvkvarnsvägen",
                    "Lyktbärargatan", "Norrskensstigen"],
        "cities": ["Stockholm", "Göteborg", "Malmö", "Uppsala", "Västerås"],
        "postal_masks": ["900 00"],
        "number_first": False,
    },
}

POSTAL_PATTERNS = {
    "DE": r"\d{5}",
    "AT": r"[1-9]\d{3}",
    "NL": r"[1-9]\d{3} [A-Z]{2}",
    "FR": r"\d{5}",
    "SE": r"[1-9]\d{2} \d{2}",
}

GERMANIC_LETTERS = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})


def to_email_part(name):
    """Convert a name to lowercase ASCII letters for use in an email address."""
    text = name.lower().translate(GERMANIC_LETTERS)
    text = unicodedata.normalize("NFKD", text)
    return re.sub(r"[^a-z]", "", text)


def make_postal_code(rng, mask):
    """Fill a postal code mask with random characters."""
    alphabets = {"9": "123456789", "0": "0123456789", "A": "ABCDEFGHJKLMNPRSTUVWXZ"}
    return "".join(rng.choice(alphabets[c]) if c in alphabets else c for c in mask)


def make_registration_times(rng, count):
    """Return sorted registration times, so customer IDs follow signup order."""
    seconds = int((REGISTERED_UNTIL - REGISTERED_FROM).total_seconds())
    offsets = sorted(rng.randrange(seconds) for _ in range(count))
    return [REGISTERED_FROM + timedelta(seconds=offset) for offset in offsets]


def generate_customers(rng, count=CUSTOMER_COUNT):
    """Return clean customer rows: one dictionary per customer."""
    country_codes = list(COUNTRIES)
    weights = [COUNTRIES[code]["weight"] for code in country_codes]
    email_uses = Counter()
    customers = []

    for number, registered_at in enumerate(make_registration_times(rng, count), 1):
        country_code = rng.choices(country_codes, weights=weights)[0]
        country = COUNTRIES[country_code]
        first_name = rng.choice(country["first_names"])
        last_name = rng.choice(country["last_names"])

        # Repeated names get a numeric suffix, which keeps emails unique.
        mailbox = f"{to_email_part(first_name)}.{to_email_part(last_name)}"
        email_uses[mailbox] += 1
        suffix = email_uses[mailbox] if email_uses[mailbox] > 1 else ""

        street = rng.choice(country["streets"])
        building = rng.randint(1, 180)
        address_line = (
            f"{building} {street}" if country["number_first"] else f"{street} {building}"
        )

        customers.append({
            "customer_id": f"CUST-{number:06d}",
            "first_name": first_name,
            "last_name": last_name,
            "email": f"{mailbox}{suffix}@example.com",
            "address_line": address_line,
            "city": rng.choice(country["cities"]),
            "postal_code": make_postal_code(rng, rng.choice(country["postal_masks"])),
            "country_code": country_code,
            "registered_at": registered_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
        })

    return customers


def validate_customers(customers, expected_count=CUSTOMER_COUNT):
    """Raise ValueError if the clean customers break the design rules."""
    errors = []

    if len(customers) != expected_count:
        errors.append(f"expected {expected_count} rows, got {len(customers)}")

    for field in ("customer_id", "email"):
        duplicates = len(customers) - len({row[field] for row in customers})
        if duplicates:
            errors.append(f"{field}: {duplicates} duplicate values")

    for field in CUSTOMER_FIELDS:
        missing = sum(not (row.get(field) or "").strip() for row in customers)
        if missing:
            errors.append(f"{field}: {missing} missing values")

    bad_postal_codes = sum(
        not re.fullmatch(POSTAL_PATTERNS[row["country_code"]], row["postal_code"])
        for row in customers
    )
    if bad_postal_codes:
        errors.append(f"postal_code: {bad_postal_codes} values in the wrong format")

    if errors:
        raise ValueError("customers validation failed: " + "; ".join(errors))


def write_csv(path, fieldnames, rows):
    """Write rows as UTF-8 CSV with the same line endings on every platform."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def main():
    rng = random.Random(SEED)
    customers = generate_customers(rng)
    validate_customers(customers)
    write_csv(CUSTOMERS_PATH, CUSTOMER_FIELDS, customers)
    print(f"Wrote {len(customers)} rows to {CUSTOMERS_PATH.relative_to(PROJECT_ROOT)}")


if __name__ == "__main__":
    main()
