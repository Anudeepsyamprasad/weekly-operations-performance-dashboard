# Data

## Source and licence

**Olist, "Brazilian E-Commerce Public Dataset by Olist"**:
https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce

Real, anonymised orders from Olist's Brazilian marketplace, 2016 to 2018,
released by Olist under **CC BY-NC-SA 4.0** (attribution, non-commercial,
share-alike). The files in `olist/` are an adapted subset of that dataset and
are shared under the same licence. This is public data. It contains no Amazon
data and nothing internal or confidential.

## Files

| File | What it is |
|---|---|
| `olist/*.parquet` | The 8 Olist tables the WBR uses, with only the columns it needs; geolocation cut to one point per zip prefix |
| `olist/manifest.json` | Row counts and SHA-256 hashes of the raw files used, and the list of changes |
| `aop_plan_2018.csv` | **Assumed** 2018 AOP: planned weekly orders by region, built by `build_aop_plan.py` from 2017 data only |
| `targets.csv` | **Assumed** KPI targets (on-time 93%, delivery days 12, dispatch 90%, 1-2 star 13%, cancel 0.8%) |
| `br_national_holidays.csv` | Brazilian national holidays 2017 to 2018, used so quiet holiday delivery days are not flagged as data gaps |

## Changes from the raw download (`prepare_olist.py`)

1. Each raw file's row count is checked against the official release (for example, orders = 99,441), so a truncated or edited copy fails loudly.
2. Columns not used are dropped, including **all review comment text** (customer-written, and not needed).
3. Zip prefixes are zero-padded to 5 characters, so they join correctly.
4. The 1,000,163-row geolocation table is reduced to one median point per zip prefix (19,015 rows).

Nothing else is changed. Bad rows are kept and handled by the data-quality checks, so those checks run on the data as Olist published it.

## Rebuilding from Kaggle

```bash
# download the archive from the Kaggle page above (free account), then:
unzip archive.zip -d olist_wbr/data/raw/
python olist_wbr/data/prepare_olist.py
python olist_wbr/data/build_aop_plan.py
```

`data/raw/` is gitignored. The ~120 MB of raw CSVs stay out of the repo;
the Parquet copies are 22 MB.
