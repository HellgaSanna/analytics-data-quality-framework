# Dataset Design: Synthetic Online Store

## 1. Purpose and scope

This document defines a synthetic dataset for a fictional online store selling home goods. The dataset contains five intentional data quality problems, each with a known number of affected records, so that data quality checks can be verified against exact expected results.

**In scope:** table structure, keys, business rules, and the defect specification.

**Out of scope for this stage:** data generation, BigQuery setup, and dbt installation.

All data is fully synthetic. Customer names and street names are invented, and email addresses use the reserved `example.com` domain. City names are real, and postal codes only follow the format of the country.

## 2. Overview

| Table | Grain | Clean rows | Rows with defects |
|---|---|---:|---:|
| `customers` | One customer | 1,000 | 1,000 |
| `orders` | One order | 5,000 | 5,050 |
| `order_items` | One line within an order | 15,000 | 15,000 |

The extra 50 rows in `orders` are the injected duplicates.

```mermaid
erDiagram
    customers ||--o{ orders : places
    orders ||--|{ order_items : contains

    customers {
        STRING customer_id PK
        STRING email
        STRING address_line
        STRING country_code
        TIMESTAMP registered_at
    }
    orders {
        STRING order_id PK
        STRING customer_id FK
        TIMESTAMP ordered_at
        STRING shipping_address_line
        STRING shipping_country_code
        NUMERIC order_total
    }
    order_items {
        STRING order_item_id PK
        STRING order_id FK
        STRING sku
        NUMERIC line_total
    }
```

The diagram shows the intended model and a subset of the fields. The raw data deliberately violates parts of it (section 5).

### Conventions

- Data types are BigQuery types.
- Timestamps are in UTC.
- All amounts are in EUR and stored as `NUMERIC` to avoid floating-point errors.
- **Required** describes the business rule, not a database constraint. Raw columns must be created as `NULLABLE`, otherwise the missing values could not be loaded.
- Primary and foreign keys are logical. BigQuery does not enforce them, so tests must.

## 3. Tables

### 3.1 `customers`

**Grain:** one row per customer.
**Primary key:** `customer_id`

| Field | Type | Required | Description |
|---|---|:---:|---|
| `customer_id` | STRING | Yes | Primary key. Format `CUST-000001` to `CUST-001000` |
| `first_name` | STRING | Yes | Synthetic first name |
| `last_name` | STRING | Yes | Synthetic last name |
| `email` | STRING | Yes | Unique when present. **Contains injected NULLs** |
| `address_line` | STRING | Yes | Street and building number of the customer's address |
| `city` | STRING | Yes | City of the customer's address |
| `postal_code` | STRING | Yes | Postal code. Stored as text to keep leading zeros |
| `country_code` | STRING | Yes | Country of the customer's address. ISO 3166-1 alpha-2 code, e.g. `DE` |
| `registered_at` | TIMESTAMP | Yes | Registration time, from 2024-01-01 to 2025-12-31 |

The table stores only the customer's current address. Address history is not modelled.

### 3.2 `orders`

**Grain:** one row per order.
**Primary key:** `order_id` (**contains injected duplicates**)
**Foreign key:** `customer_id` → `customers.customer_id` (**contains injected orphans**)

| Field | Type | Required | Description |
|---|---|:---:|---|
| `order_id` | STRING | Yes | Primary key. Format `ORD-000001` to `ORD-005000` |
| `customer_id` | STRING | Yes | Foreign key to `customers` |
| `order_status` | STRING | Yes | `placed`, `shipped`, `delivered`, or `cancelled` |
| `ordered_at` | TIMESTAMP | Yes | Order time, within 2025. **Contains injected NULLs** |
| `delivered_at` | TIMESTAMP | No | Populated only when `order_status = 'delivered'` |
| `shipping_address_line` | STRING | Yes | Street and building number of the delivery address |
| `shipping_city` | STRING | Yes | City of the delivery address |
| `shipping_postal_code` | STRING | Yes | Postal code of the delivery address. Stored as text |
| `shipping_country_code` | STRING | Yes | Country of the delivery address. ISO 3166-1 alpha-2 code |
| `order_total` | NUMERIC | Yes | Order amount in EUR. **Contains injected mismatches** |
| `updated_at` | TIMESTAMP | Yes | Last change to the record. Used to choose the current version of a duplicated order |

The delivery address is the one given for this order. It may legitimately differ from the customer's address (section 4). **Contains injected notation differences** (DQ-5).

### 3.3 `order_items`

**Grain:** one row per line within an order.
**Primary key:** `order_item_id`
**Foreign key:** `order_id` → `orders.order_id`
**Alternate key:** (`order_id`, `line_number`)

| Field | Type | Required | Description |
|---|---|:---:|---|
| `order_item_id` | STRING | Yes | Primary key. Format `ITEM-000001` to `ITEM-015000` |
| `order_id` | STRING | Yes | Foreign key to `orders` |
| `line_number` | INT64 | Yes | Position within the order, starting at 1 |
| `sku` | STRING | Yes | Product code, e.g. `SKU-0042`. **Contains injected NULLs** |
| `product_name` | STRING | Yes | Synthetic product name |
| `category` | STRING | Yes | `kitchen`, `textiles`, `lighting`, `storage`, or `decor` |
| `quantity` | INT64 | Yes | Units ordered, from 1 to 5 |
| `unit_price` | NUMERIC | Yes | Price per unit in EUR at the time of the order, greater than 0 |
| `line_total` | NUMERIC | Yes | `quantity * unit_price` |

Product attributes are kept in `order_items` to limit the model to three tables. The generator will draw them from a fixed list of 200 products.

## 4. Rules for clean data

These rules hold for every record except where section 5 says otherwise.

1. Every order belongs to an existing customer and has at least one item.
2. `order_total` equals the sum of `line_total` across the order's items. Shipping, taxes, and discounts are not modelled.
3. `line_total` equals `quantity * unit_price`. This rule has no exceptions.
4. `registered_at <= ordered_at <= updated_at`, and `ordered_at <= delivered_at <= updated_at` when the order is delivered.
5. Cancelled orders keep their items and original total.
6. Address fields are always populated, and the city, postal code format, and country are consistent within each address.
7. When an order ships to the customer's address, all four address fields match exactly, including spelling. DQ-5 is the exception.

**Delivery address compared with customer address:**

| Case | Orders | Example reason |
|---|---:|---|
| Same address, identical notation | 4,120 | Home delivery |
| Same address, different notation | 80 | Address typed again at checkout (DQ-5) |
| Different address, same country | 650 | Workplace, gift, or the customer has moved |
| Different address, different country | 100 | Gift sent abroad |
| Not comparable | 50 | Orphan order with no customer record (DQ-3) |
| **Total** | **5,000** | |

**Items per order:**

| Items in order | 1 | 2 | 3 | 4 | 5 | 6 | Total |
|---|---:|---:|---:|---:|---:|---:|---:|
| Orders | 750 | 1,250 | 1,250 | 1,000 | 500 | 250 | **5,000** |
| Item rows | 750 | 2,500 | 3,750 | 4,000 | 2,500 | 1,500 | **15,000** |

**Valid patterns that are not defects.** Checks should not flag any of these:

- 200 customers have no orders.
- `delivered_at` is NULL for undelivered orders.
- 750 orders ship to an address other than the customer's. These are different places, unlike the 80 orders in DQ-5.

**Reporting by country:** the 100 cross-border orders make "revenue by country" ambiguous. Each report must state whether it uses the customer's country (`country_code`) or the delivery country (`shipping_country_code`). Orphan orders have only the latter.

## 5. Intentional data quality problems

| ID | Dimension | Location | Problem | Expected count |
|---|---|---|---|---:|
| DQ-1 | Uniqueness | `orders.order_id` | Duplicate order identifiers | 50 IDs |
| DQ-2 | Completeness | `customers.email`, `orders.ordered_at`, `order_items.sku` | Missing required values | 100 rows |
| DQ-3 | Referential integrity | `orders.customer_id` | Customer does not exist | 50 orders |
| DQ-4 | Business logic | `orders.order_total` | Total differs from the sum of items | 100 orders |
| DQ-5 | Consistency | `orders.shipping_*` | Same address as the customer's, written differently | 80 orders |

### DQ-1. Uniqueness: duplicate orders

Fifty orders appear twice, adding 50 rows. Items are not duplicated.

| Variant | Orders | Description | Simulated cause |
|---|---:|---|---|
| Exact copy | 35 | All fields are identical | The same batch was loaded twice |
| Conflicting version | 15 | The original is `shipped`. The second row is `delivered`, with `delivered_at` populated and a later `updated_at`. All other fields, including the delivery address, are identical | An update was appended instead of merged |

**Impact:** order counts and revenue are overstated, and joins to `order_items` multiply rows.
**Detection:** group by `order_id` and keep groups with more than one row.
**Resolution:** keep the row with the latest `updated_at`. For exact copies, keep either row. `SELECT DISTINCT` alone does not resolve the 15 conflicting versions.

### DQ-2. Completeness: missing required values

| Field | NULL rows | Share of table | Impact |
|---|---:|---:|---|
| `customers.email` | 30 | 3.0% | Customer cannot be contacted or matched by email |
| `orders.ordered_at` | 25 | 0.5% | Order drops out of time-based reports |
| `order_items.sku` | 45 | 0.3% | Sales cannot be attributed to a product |

**Detection:** count NULLs in each required field.
**Note:** missing values are always NULL, never empty strings or placeholders such as `N/A`. Fields used in amount calculations have no missing values, so DQ-2 cannot cause DQ-4 failures.

### DQ-3. Referential integrity: orphan orders

Fifty orders refer to 20 customer identifiers that are absent from `customers`. The identifiers use the range `CUST-900001` to `CUST-900020`, so they look valid but never collide with real ones.

**Impact:** an inner join silently removes these orders and understates revenue.
**Detection:** left join `orders` to `customers` and keep rows with no match.
**Note:** `orders.customer_id` is never NULL, which keeps this problem separate from DQ-2.

### DQ-4. Business logic: order total mismatch

| Variant | Orders | Description | Simulated cause |
|---|---:|---|---|
| Altered total | 60 | `order_total` is 5–20% above or below the correct amount | Total was not recalculated after the order was edited |
| Omitted item | 40 | `order_total` excludes one item. Applies only to orders with at least two items | An item was added after the total was calculated |

Every mismatch is at least EUR 1.00. The check uses a tolerance of EUR 0.01.

**Impact:** revenue differs depending on whether it is calculated from orders or items.
**Detection:** deduplicate orders, aggregate items, then compare:

```sql
WITH current_orders AS (
    SELECT order_id, order_total
    FROM orders
    QUALIFY ROW_NUMBER() OVER (
        PARTITION BY order_id
        ORDER BY updated_at DESC
    ) = 1
),

item_totals AS (
    SELECT order_id, SUM(line_total) AS items_total
    FROM order_items
    GROUP BY order_id
)

SELECT
    o.order_id,
    o.order_total,
    i.items_total,
    o.order_total - i.items_total AS difference
FROM current_orders AS o
LEFT JOIN item_totals AS i USING (order_id)
WHERE i.order_id IS NULL
   OR ABS(o.order_total - i.items_total) > 0.01;
```

Expected result: 100 rows. Joining raw orders directly to items and grouping by `order_id` would also double the item totals of the 50 duplicated orders and report them as false mismatches.

### DQ-5. Consistency: same address, different notation

In 80 orders, the delivery address is the customer's address but is written differently. Each order uses one variant.

| Variant | Orders | Customer address | Delivery address |
|---|---:|---|---|
| Letter case or extra spaces | 30 | `Lindenhofer Straße 12` | `LINDENHOFER  STRAßE 12` |
| Abbreviated street type | 25 | `Lindenhofer Straße 12` | `Lindenhofer Str. 12` |
| Transliterated characters | 15 | `München` | `Muenchen` |
| Postal code spacing | 10 | `1234 AB` | `1234AB` |

`shipping_country_code` is never altered. The version in `customers` is treated as the reference.

**Impact:** the share of orders shipped to another address is overstated, and one address is counted as several.
**Detection:** compare the addresses twice, first as stored and then after normalization. An order is affected if the addresses differ as stored but match after normalization.

Normalization steps, in order:

1. Convert to lower case, trim, and collapse repeated spaces.
2. Replace `ä`, `ö`, `ü`, `ß` with `ae`, `oe`, `ue`, `ss`, then remove remaining diacritics.
3. Expand street type abbreviations using a fixed mapping, e.g. `str.` to `strasse`.
4. Remove spaces from postal codes.

| Comparison (deduplicated, excluding orphans) | Orders that differ |
|---|---:|
| As stored | 830 |
| After normalization | 750 |
| **Difference: DQ-5** | **80** |

**Note:** the 750 genuinely different addresses must still differ after normalization. Typos are not included, because they would require fuzzy matching and would have no exact expected result.

## 6. Defect isolation

Each order carries at most one type of defect. The affected order sets do not overlap:

| Affected orders | Count |
|---|---:|
| Duplicated (DQ-1) | 50 |
| Missing `ordered_at` (DQ-2) | 25 |
| Containing one item with a missing `sku` (DQ-2) | 45 |
| Orphaned (DQ-3) | 50 |
| Total mismatch (DQ-4) | 100 |
| Address notation (DQ-5) | 80 |
| **Total** | **350 of 5,000 (7.0%)** |

Missing customer emails are assigned independently, because they do not affect any order-level check.

Real defects often overlap. They are separated here so that each check has one exact expected result.

## 7. Acceptance criteria for the generated data

| Check | Expected result |
|---|---:|
| Rows in `customers` | 1,000 |
| Rows in `orders` | 5,050 |
| Distinct `orders.order_id` | 5,000 |
| Rows in `order_items` | 15,000 |
| `order_id` values appearing more than once | 50 |
| NULLs in `customers.email` | 30 |
| NULLs in `orders.ordered_at` | 25 |
| NULLs in `order_items.sku` | 45 |
| Orders without a matching customer | 50 |
| Orders with a total mismatch, after deduplication | 100 |
| Orders where the addresses differ as stored, after deduplication and excluding orphans | 830 |
| Orders where the addresses still differ after normalization | 750 |
| Orders with a notation difference only | 80 |
| Orders shipped to a different country | 100 |
| NULLs in any address field of `customers` or `orders` | 0 |
| Duplicates in `customer_id` or `order_item_id` | 0 |
| Items without a matching order | 0 |
| Rows where `line_total` differs from `quantity * unit_price` | 0 |

## 8. Requirements for the next stage

- Use a fixed random seed so that the dataset is reproducible.
- Generate clean data first, validate it against section 4, then inject defects.
- Include enough customer addresses that support each DQ-5 variant: street types that can be abbreviated, names with special characters, and postal codes with spaces.
- Export a `defect_manifest` file listing the defect ID, table, record key, and variant for each injected defect. It should contain 380 entries and serve as the answer key for the checks.
