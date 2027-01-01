"""Generate the synthetic online store dataset described in docs/dataset_design.md.

Current stage: clean `customers`, `orders`, and `order_items` tables. Intentional
defects (DQ-1 to DQ-5) are injected in a later step, after the clean data is
validated.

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
from decimal import Decimal
from pathlib import Path

SEED = 42
CUSTOMER_COUNT = 1_000
REGISTERED_FROM = datetime(2024, 1, 1, tzinfo=timezone.utc)
REGISTERED_UNTIL = datetime(2026, 1, 1, tzinfo=timezone.utc)  # exclusive

ORDER_COUNT = 5_000
CUSTOMERS_WITH_ORDERS = 800
ORDERED_FROM = datetime(2025, 1, 1, tzinfo=timezone.utc)
# End of the ordering period and the moment the data is "exported": no event in
# the dataset happens at or after it, so recent orders are still in progress.
SNAPSHOT_AT = datetime(2026, 1, 1, tzinfo=timezone.utc)
CANCELLED_SHARE = 0.06

# Clean "same" orders = 4,120 identical + 80 for DQ-5 + 50 for DQ-3 in the design.
SHIPPING_CASES = {"same": 4_250, "same_country": 650, "other_country": 100}

# Number of items in an order -> number of such orders.
ITEMS_PER_ORDER = {1: 750, 2: 1_250, 3: 1_250, 4: 1_000, 5: 500, 6: 250}

PROJECT_ROOT = Path(__file__).resolve().parents[1]
CUSTOMERS_PATH = PROJECT_ROOT / "data" / "raw" / "customers.csv"
ORDERS_PATH = PROJECT_ROOT / "data" / "raw" / "orders.csv"
ORDER_ITEMS_PATH = PROJECT_ROOT / "data" / "raw" / "order_items.csv"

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

ORDER_FIELDS = [
    "order_id",
    "customer_id",
    "order_status",
    "ordered_at",
    "delivered_at",
    "shipping_address_line",
    "shipping_city",
    "shipping_postal_code",
    "shipping_country_code",
    "order_total",
    "updated_at",
]
ORDER_ITEM_FIELDS = [
    "order_item_id",
    "order_id",
    "line_number",
    "sku",
    "product_name",
    "category",
    "quantity",
    "unit_price",
    "line_total",
]
ORDER_OPTIONAL_FIELDS = {"delivered_at"}
ORDER_STATUSES = {"placed", "shipped", "delivered", "cancelled"}
ADDRESS_FIELDS = ["address_line", "city", "postal_code", "country_code"]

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

# Five styles x eight products x five categories = 200 products.
PRODUCT_STYLES = ["Classic", "Nordic", "Rustic", "Modern", "Compact"]
PRODUCT_TYPES = {
    "kitchen": ["Mug", "Cutting Board", "Saucepan", "Teapot", "Salad Bowl",
                "Knife Set", "Spice Rack", "Baking Dish"],
    "textiles": ["Throw Blanket", "Cushion Cover", "Bath Towel", "Tablecloth",
                 "Duvet Cover", "Curtain Panel", "Kitchen Towel", "Floor Rug"],
    "lighting": ["Table Lamp", "Floor Lamp", "Pendant Light", "Desk Lamp",
                 "String Lights", "Wall Sconce", "Night Light", "Lantern"],
    "storage": ["Storage Basket", "Shelf Unit", "Shoe Rack", "Drawer Organizer",
                "Glass Jar", "Laundry Hamper", "Wall Hook Set", "Storage Box"],
    "decor": ["Vase", "Wall Mirror", "Picture Frame", "Candle Holder",
              "Wall Clock", "Plant Pot", "Bookend Pair", "Serving Tray"],
}
PRICE_RANGE_CENTS = {
    "kitchen": (600, 7_000),
    "textiles": (900, 9_000),
    "lighting": (1_200, 14_000),
    "storage": (500, 11_000),
    "decor": (500, 8_000),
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


def make_address(rng, country_code):
    """Return a synthetic address in the given country."""
    country = COUNTRIES[country_code]
    street = rng.choice(country["streets"])
    building = rng.randint(1, 180)
    return {
        "address_line": (
            f"{building} {street}" if country["number_first"] else f"{street} {building}"
        ),
        "city": rng.choice(country["cities"]),
        "postal_code": make_postal_code(rng, rng.choice(country["postal_masks"])),
        "country_code": country_code,
    }


def format_timestamp(value):
    """Format a UTC datetime. The fixed format also sorts correctly as text."""
    return value.strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_timestamp(text):
    """Parse a timestamp written by format_timestamp."""
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def random_delay(rng, min_hours, max_hours):
    """Return a random duration between the given numbers of hours."""
    return timedelta(seconds=rng.randint(min_hours * 3_600, max_hours * 3_600))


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

        customers.append({
            "customer_id": f"CUST-{number:06d}",
            "first_name": first_name,
            "last_name": last_name,
            "email": f"{mailbox}{suffix}@example.com",
            **make_address(rng, country_code),
            "registered_at": format_timestamp(registered_at),
        })

    return customers


def assign_orders_to_customers(rng, customers):
    """Return one (ordered_at, customer) pair per order, sorted by time.

    Each of the chosen customers gets one order. The rest are distributed at
    random, favouring frequent buyers and customers who registered earlier.
    """
    buyers = rng.sample(customers, CUSTOMERS_WITH_ORDERS)
    starts = [max(parse_timestamp(c["registered_at"]), ORDERED_FROM) for c in buyers]
    weights = [
        (SNAPSHOT_AT - start).total_seconds() * rng.lognormvariate(0, 0.4)
        for start in starts
    ]
    indexes = list(range(len(buyers)))
    indexes += rng.choices(indexes, weights=weights, k=ORDER_COUNT - len(buyers))

    pairs = []
    for index in indexes:
        available = int((SNAPSHOT_AT - starts[index]).total_seconds())
        ordered_at = starts[index] + timedelta(seconds=rng.randrange(available))
        pairs.append((ordered_at, buyers[index]))
    return sorted(pairs, key=lambda pair: (pair[0], pair[1]["customer_id"]))


def make_order_progress(rng, ordered_at):
    """Return (status, delivered_at, updated_at) as of the snapshot time."""
    is_cancelled = rng.random() < CANCELLED_SHARE
    cancelled_at = ordered_at + random_delay(rng, 1, 48)
    shipped_at = ordered_at + random_delay(rng, 4, 72)
    delivered_at = shipped_at + random_delay(rng, 24, 192)

    if is_cancelled and cancelled_at < SNAPSHOT_AT:
        return "cancelled", None, cancelled_at
    if is_cancelled or shipped_at >= SNAPSHOT_AT:
        return "placed", None, ordered_at
    if delivered_at >= SNAPSHOT_AT:
        return "shipped", None, shipped_at
    return "delivered", delivered_at, delivered_at


def make_shipping_address(rng, customer, case):
    """Return the delivery address for one of the SHIPPING_CASES."""
    if case == "same":
        return {field: customer[field] for field in ADDRESS_FIELDS}

    country_code = customer["country_code"]
    if case == "other_country":
        country_code = rng.choice([code for code in COUNTRIES if code != country_code])

    # Both the street line and the postal code must change, so the addresses
    # remain different after the normalization described in DQ-5.
    while True:
        address = make_address(rng, country_code)
        if (address["address_line"] != customer["address_line"]
                and address["postal_code"] != customer["postal_code"]):
            return address


def generate_orders(rng, customers):
    """Return clean order rows. `order_total` is set later from the items."""
    cases = [case for case, count in SHIPPING_CASES.items() for _ in range(count)]
    rng.shuffle(cases)
    orders = []

    pairs = assign_orders_to_customers(rng, customers)
    for number, ((ordered_at, customer), case) in enumerate(zip(pairs, cases), 1):
        status, delivered_at, updated_at = make_order_progress(rng, ordered_at)
        address = make_shipping_address(rng, customer, case)
        orders.append({
            "order_id": f"ORD-{number:06d}",
            "customer_id": customer["customer_id"],
            "order_status": status,
            "ordered_at": format_timestamp(ordered_at),
            "delivered_at": format_timestamp(delivered_at) if delivered_at else None,
            **{f"shipping_{field}": address[field] for field in ADDRESS_FIELDS},
            "order_total": None,
            "updated_at": format_timestamp(updated_at),
        })

    return orders


def generate_products(rng):
    """Return the fixed list of 200 products used by order items."""
    products = []
    for category, product_types in PRODUCT_TYPES.items():
        for product_type in product_types:
            for style in PRODUCT_STYLES:
                cents = rng.randint(*PRICE_RANGE_CENTS[category])
                products.append({
                    "sku": f"SKU-{len(products) + 1:04d}",
                    "product_name": f"{style} {product_type}",
                    "category": category,
                    "unit_price": Decimal(cents).scaleb(-2),  # keeps two decimals
                })
    return products


def generate_order_items(rng, orders):
    """Return clean order item rows with different products within an order."""
    products = generate_products(rng)
    sizes = [size for size, count in ITEMS_PER_ORDER.items() for _ in range(count)]
    rng.shuffle(sizes)
    items = []

    for order, size in zip(orders, sizes):
        for line_number, product in enumerate(rng.sample(products, size), 1):
            quantity = rng.choices([1, 2, 3, 4, 5], weights=[60, 22, 10, 5, 3])[0]
            items.append({
                "order_item_id": f"ITEM-{len(items) + 1:06d}",
                "order_id": order["order_id"],
                "line_number": line_number,
                **product,
                "quantity": quantity,
                "line_total": quantity * product["unit_price"],
            })

    return items


def sum_items_by_order(items):
    """Return a dictionary of order_id -> sum of line totals."""
    totals = {}
    for item in items:
        order_id = item["order_id"]
        totals[order_id] = totals.get(order_id, Decimal(0)) + item["line_total"]
    return totals


def set_order_totals(orders, items):
    """Fill `order_total` with the sum of the order's items."""
    totals = sum_items_by_order(items)
    for order in orders:
        order["order_total"] = totals[order["order_id"]]


def find_missing_values(rows, fields):
    """Return an error message for each field that has empty values."""
    errors = []
    for field in fields:
        missing = sum(
            row.get(field) is None or not str(row[field]).strip() for row in rows
        )
        if missing:
            errors.append(f"{field}: {missing} missing values")
    return errors


def validate_customers(customers, expected_count=CUSTOMER_COUNT):
    """Raise ValueError if the clean customers break the design rules."""
    errors = []

    if len(customers) != expected_count:
        errors.append(f"expected {expected_count} rows, got {len(customers)}")

    for field in ("customer_id", "email"):
        duplicates = len(customers) - len({row[field] for row in customers})
        if duplicates:
            errors.append(f"{field}: {duplicates} duplicate values")

    errors += find_missing_values(customers, CUSTOMER_FIELDS)

    bad_postal_codes = sum(
        not re.fullmatch(POSTAL_PATTERNS[row["country_code"]], row["postal_code"])
        for row in customers
    )
    if bad_postal_codes:
        errors.append(f"postal_code: {bad_postal_codes} values in the wrong format")

    if errors:
        raise ValueError("customers validation failed: " + "; ".join(errors))


def validate_orders(orders, customers, items):
    """Raise ValueError if the clean orders break the design rules."""
    customers_by_id = {row["customer_id"]: row for row in customers}
    item_totals = sum_items_by_order(items)
    required = [field for field in ORDER_FIELDS if field not in ORDER_OPTIONAL_FIELDS]
    errors = find_missing_values(orders, required)
    if errors:  # the checks below need complete rows
        raise ValueError("orders validation failed: " + "; ".join(errors))

    if len(orders) != ORDER_COUNT:
        errors.append(f"expected {ORDER_COUNT} rows, got {len(orders)}")

    duplicates = len(orders) - len({row["order_id"] for row in orders})
    if duplicates:
        errors.append(f"order_id: {duplicates} duplicate values")

    buyers = {row["customer_id"] for row in orders}
    if len(buyers) != CUSTOMERS_WITH_ORDERS:
        errors.append(f"expected {CUSTOMERS_WITH_ORDERS} buyers, got {len(buyers)}")

    problems = Counter()
    cases = Counter()
    for row in orders:
        customer = customers_by_id.get(row["customer_id"])
        if customer is None:
            problems["customer does not exist"] += 1
            continue

        delivered_at = row["delivered_at"]
        if row["order_status"] not in ORDER_STATUSES:
            problems["unknown status"] += 1
        if (row["order_status"] == "delivered") != bool(delivered_at):
            problems["delivered_at does not match the status"] += 1

        timeline = [customer["registered_at"], row["ordered_at"]]
        timeline += [delivered_at] if delivered_at else []
        timeline += [row["updated_at"]]
        if timeline != sorted(timeline):
            problems["events out of order"] += 1
        if (row["ordered_at"] < format_timestamp(ORDERED_FROM)
                or row["updated_at"] >= format_timestamp(SNAPSHOT_AT)):
            problems["event outside the dataset period"] += 1

        if row["order_total"] != item_totals.get(row["order_id"]):
            problems["total differs from the sum of items"] += 1

        if all(row[f"shipping_{field}"] == customer[field] for field in ADDRESS_FIELDS):
            cases["same"] += 1
        elif row["shipping_country_code"] == customer["country_code"]:
            cases["same_country"] += 1
        else:
            cases["other_country"] += 1

    errors += [f"{problem}: {count} orders" for problem, count in problems.items()]
    if cases != SHIPPING_CASES:
        errors.append(f"unexpected shipping address cases: {dict(cases)}")

    if errors:
        raise ValueError("orders validation failed: " + "; ".join(errors))


def validate_order_items(items, orders):
    """Raise ValueError if the clean order items break the design rules.

    The match between item sums and `order_total` is checked in validate_orders.
    """
    errors = find_missing_values(items, ORDER_ITEM_FIELDS)
    if errors:  # the checks below need complete rows
        raise ValueError("order_items validation failed: " + "; ".join(errors))

    duplicates = len(items) - len({row["order_item_id"] for row in items})
    if duplicates:
        errors.append(f"order_item_id: {duplicates} duplicate values")

    order_ids = {row["order_id"] for row in orders}
    line_numbers = {}
    problems = Counter()
    for row in items:
        line_numbers.setdefault(row["order_id"], []).append(row["line_number"])
        if row["order_id"] not in order_ids:
            problems["order does not exist"] += 1
        if not 1 <= row["quantity"] <= 5:
            problems["quantity outside 1-5"] += 1
        if row["unit_price"] <= 0:
            problems["unit_price is not positive"] += 1
        if row["line_total"] != row["quantity"] * row["unit_price"]:
            problems["line_total differs from quantity * unit_price"] += 1
    errors += [f"{problem}: {count} items" for problem, count in problems.items()]

    empty_orders = len(order_ids - line_numbers.keys())
    if empty_orders:
        errors.append(f"{empty_orders} orders have no items")

    misnumbered = sum(
        sorted(numbers) != list(range(1, len(numbers) + 1))
        for numbers in line_numbers.values()
    )
    if misnumbered:
        errors.append(f"line_number: wrong sequence in {misnumbered} orders")

    sizes = Counter(len(numbers) for numbers in line_numbers.values())
    if sizes != ITEMS_PER_ORDER:
        errors.append(f"unexpected items per order: {dict(sorted(sizes.items()))}")

    if errors:
        raise ValueError("order_items validation failed: " + "; ".join(errors))


def write_csv(path, fieldnames, rows):
    """Write rows as UTF-8 CSV with the same line endings on every platform."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def main():
    # Each table has its own generator, so changing one table does not change
    # the random values of the others.
    customers = generate_customers(random.Random(SEED))
    orders = generate_orders(random.Random(f"{SEED}:orders"), customers)
    items = generate_order_items(random.Random(f"{SEED}:order_items"), orders)
    set_order_totals(orders, items)

    # Validate everything before writing, so invalid data never reaches the files.
    validate_customers(customers)
    validate_order_items(items, orders)
    validate_orders(orders, customers, items)

    for path, fields, rows in [
        (CUSTOMERS_PATH, CUSTOMER_FIELDS, customers),
        (ORDERS_PATH, ORDER_FIELDS, orders),
        (ORDER_ITEMS_PATH, ORDER_ITEM_FIELDS, items),
    ]:
        write_csv(path, fields, rows)
        print(f"Wrote {len(rows)} rows to {path.relative_to(PROJECT_ROOT)}")


if __name__ == "__main__":
    main()
