"""
Turn the raw Olist Kaggle download into the compact files this project commits.

Source: Olist, "Brazilian E-Commerce Public Dataset by Olist"
        https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce
        Licence CC BY-NC-SA 4.0 (attribution, non-commercial, share-alike).

Steps:
  1. Check every raw file has the row count of the official release, so a
     truncated or edited copy is caught before anything is built on it.
  2. Keep only the columns the WBR needs. Free-text review comments are
     dropped (not needed, and they are customer-written text).
  3. Shrink the 1M-row geolocation table to one lat/long per zip prefix,
     which is all the seller-to-customer distance needs.
  4. Write Parquet files to data/olist/ and record source file hashes.

Run once after downloading and unzipping the Kaggle archive into data/raw/:
    python olist_wbr/data/prepare_olist.py
data/raw/ is gitignored; data/olist/ is committed so CI and reviewers can
rerun the WBR without a Kaggle account.
"""

import hashlib
import json
import sys
from pathlib import Path

import duckdb

HERE = Path(__file__).parent
RAW = HERE / "raw"
OUT = HERE / "olist"

# Row counts of the official Kaggle release (version 2).
EXPECTED_ROWS = {
    "olist_orders_dataset.csv": 99_441,
    "olist_order_items_dataset.csv": 112_650,
    "olist_order_payments_dataset.csv": 103_886,
    "olist_order_reviews_dataset.csv": 99_224,
    "olist_customers_dataset.csv": 99_441,
    "olist_sellers_dataset.csv": 3_095,
    "olist_products_dataset.csv": 32_951,
    "olist_geolocation_dataset.csv": 1_000_163,
    "product_category_name_translation.csv": 71,
}

# table name -> (source file, SELECT list)
TABLES = {
    "orders": ("olist_orders_dataset.csv", """
        order_id, customer_id, order_status,
        order_purchase_timestamp, order_approved_at,
        order_delivered_carrier_date, order_delivered_customer_date,
        order_estimated_delivery_date"""),
    "order_items": ("olist_order_items_dataset.csv", """
        order_id, order_item_id, product_id, seller_id,
        shipping_limit_date, price, freight_value"""),
    "order_payments": ("olist_order_payments_dataset.csv", """
        order_id, payment_sequential, payment_type,
        payment_installments, payment_value"""),
    "order_reviews": ("olist_order_reviews_dataset.csv", """
        review_id, order_id, review_score,
        review_creation_date, review_answer_timestamp"""),
    "customers": ("olist_customers_dataset.csv", """
        customer_id, customer_unique_id,
        LPAD(CAST(customer_zip_code_prefix AS VARCHAR), 5, '0') AS customer_zip_code_prefix,
        customer_city, customer_state"""),
    "sellers": ("olist_sellers_dataset.csv", """
        seller_id,
        LPAD(CAST(seller_zip_code_prefix AS VARCHAR), 5, '0') AS seller_zip_code_prefix,
        seller_city, seller_state"""),
    "products": ("olist_products_dataset.csv", """
        product_id, product_category_name,
        product_weight_g, product_length_cm, product_height_cm, product_width_cm"""),
    "category_translation": ("product_category_name_translation.csv", """
        product_category_name, product_category_name_english"""),
}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def main() -> int:
    missing = [f for f in EXPECTED_ROWS if not (RAW / f).exists()]
    if missing:
        print(f"Missing raw files in {RAW}: {missing}")
        print("Download the archive from Kaggle and unzip it there first.")
        return 1

    con = duckdb.connect()
    problems = []
    for name, expected in EXPECTED_ROWS.items():
        n = con.execute(f"SELECT COUNT(*) FROM read_csv('{RAW / name}', header = true)").fetchone()[0]
        if n != expected:
            problems.append(f"{name}: {n:,} rows, expected {expected:,}")
    if problems:
        print("Raw files do not match the official release:\n  " + "\n  ".join(problems))
        return 1

    OUT.mkdir(parents=True, exist_ok=True)
    for table, (src, cols) in TABLES.items():
        con.execute(f"""
            COPY (SELECT {cols} FROM read_csv('{RAW / src}', header = true))
            TO '{OUT / f"{table}.parquet"}' (FORMAT parquet, COMPRESSION zstd)
        """)

    # One point per zip prefix (median of the many points Olist lists per prefix).
    con.execute(f"""
        COPY (
            SELECT LPAD(CAST(geolocation_zip_code_prefix AS VARCHAR), 5, '0') AS zip_code_prefix,
                   ROUND(MEDIAN(geolocation_lat), 4) AS lat,
                   ROUND(MEDIAN(geolocation_lng), 4) AS lng
            FROM read_csv('{RAW / "olist_geolocation_dataset.csv"}', header = true)
            GROUP BY 1
        ) TO '{OUT / "zip_geolocation.parquet"}' (FORMAT parquet, COMPRESSION zstd)
    """)

    manifest = {
        "source": "Olist, Brazilian E-Commerce Public Dataset (kaggle.com/datasets/olistbr/brazilian-ecommerce)",
        "licence": "CC BY-NC-SA 4.0",
        "raw_rows": EXPECTED_ROWS,
        "raw_sha256": {name: sha256(RAW / name) for name in EXPECTED_ROWS},
        "changes": [
            "Columns not used by the WBR removed",
            "Review comment titles and messages removed",
            "Zip prefixes zero-padded to 5 characters",
            "Geolocation reduced to one median point per zip prefix",
        ],
    }
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"Wrote {len(TABLES) + 1} Parquet files and manifest.json to {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
