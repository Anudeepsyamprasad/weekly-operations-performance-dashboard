# Weekly Operations Performance Dashboard

**Automated Weekly Business Reviews (WBRs) for operations teams: SQL, Python, Excel and BI dashboards, with data-quality checks, dive deeps and plan-vs-actual tracking.**

Two case studies, one workflow: validate the data, model it, report KPIs against
targets and plan, dive deep into what moved, tie it to customer impact, and
refresh it automatically every Monday.

| | Case study 1: Team operations | Case study 2: Marketplace fulfilment |
|---|---|---|
| Data | Synthetic task data (3 teams, 12 weeks) | **Real public data**: [Olist](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce), ~99k orders across 8 tables |
| Question | Why did the error rate rise? | Are we on plan and on time, and if not, why? |
| Headline finding | 46% of extra errors trace to one team and workflow | Same symptom in two weeks, opposite causes: a **carrier delay** (Mar 2018) and a **shortened delivery promise** (Aug 2018) |
| Folder | [`wbr/`](wbr/README.md) | [`olist_wbr/`](olist_wbr/README.md) |

## Repo map

Both case studies live on `main`, each in its own folders:

| Case study 1: Team operations (synthetic data) | Case study 2: Marketplace fulfilment (real Olist data) |
|---|---|
| [`sql/`](sql/): v1 SQL queries behind the Google Sheets dashboard | [`olist_wbr/sql/`](olist_wbr/sql/): checks → star schema → WBR sections, plus an ad-hoc query |
| [`data/`](data/): v1 weekly metrics export | [`olist_wbr/data/`](olist_wbr/data/): Olist Parquet files, assumed AOP plan, targets, holiday calendar |
| [`findings/`](findings/): v1 findings and recommendations | [`olist_wbr/outputs/`](olist_wbr/outputs/): weekly WBR packs (summary, Excel, charts, alerts) and Tableau extracts |
| [`screenshots/`](screenshots/): v1 dashboard screenshot | [`olist_wbr/docs/`](olist_wbr/docs/): request log, alert rules, Tableau build spec |
| [`wbr/`](wbr/README.md): v2 automated WBR (SQL, Python, tests, outputs) | [`olist_wbr/README.md`](olist_wbr/README.md): findings and how it works |

Shared: [`docs/incident_log.md`](docs/incident_log.md) (reporting incidents from both case studies) and [`.github/workflows/`](.github/workflows/) (refreshes and tests both WBRs every Monday).

## Live dashboards

- **[Tableau Public dashboard](https://public.tableau.com/app/profile/anudeep.syamprasad.rotta/viz/OlistFulfilmentWBR/Dashboard1)** (case study 2): KPIs, on-time trend vs the 93% target, and late % by region and distance. Built from [`olist_wbr/outputs/tableau/`](olist_wbr/outputs/tableau/) following the [build spec](olist_wbr/docs/tableau_build_spec.md).
- **[Google Sheets dashboard](https://docs.google.com/spreadsheets/d/1JMYr6Crc37rYLAKmLGatFd8JOZos8KqSbY_yd6HPihk/edit?usp=sharing)** (case study 1, v1).

<img width="959" height="476" alt="Google Sheets dashboard for case study 1" src="https://github.com/user-attachments/assets/4998ce93-9d54-4751-b29c-750ac18f15ba" />

## Skills demonstrated

| Skill | Where to find it |
|---|---|
| Maintain and refresh WBRs | One command per WBR (`refresh_wbr.py`, `refresh_olist_wbr.py`), scheduled every Monday in [GitHub Actions](.github/workflows/wbr-refresh.yml); any past week can be replayed with `--week` |
| SQL: joins and aggregate/analytical functions | [Star schema](olist_wbr/sql/02_build_model.sql) joining 8 tables; anti-joins in the [data-quality checks](olist_wbr/sql/01_data_quality_checks.sql); `LAG`, `ROW_NUMBER`, rolling `AVG() OVER`, `FILTER`, `FULL OUTER JOIN`, CTEs throughout |
| Python and scripting | Refresh pipelines, alert rules, chart and Excel generation, 17 `pytest` tests |
| MS Excel | Each WBR pack has an **Excel Calc** tab that rebuilds the region view with live `SUMIFS`, `INDEX/MATCH`, `XLOOKUP`, `SUMPRODUCT`, `IFERROR` and conditional formatting, and ties out to the SQL |
| Data visualization (Tableau / QuickSight) | Tableau Public dashboard and [build spec](olist_wbr/docs/tableau_build_spec.md); Google Sheets dashboard; WBR charts |
| Data validation and accuracy | 15 checks on the Olist data (each row excluded, corrected or flagged); source row counts verified; v1 figures reconciled; tests that tie Excel, SQL and source totals together |
| Root-cause reporting and data issues | [Incident log](docs/incident_log.md): a delivery-feed gap and a dashboard formula bug, each with root cause and prevention |
| Dive deeps and ad-hoc requests | [Delivery-leg](olist_wbr/sql/07_delivery_leg_breakdown.sql) and [segment](olist_wbr/sql/06_dive_deep_late_deliveries.sql) dive deeps; [request log](olist_wbr/docs/request_log.md) of four stakeholder questions |
| Plan vs actual (AOP) | [Orders vs plan by region](olist_wbr/sql/04_plan_vs_actual.sql), quarter-to-date and run-rate forecast |
| Business impact on the ground | Late deliveries get 1-2 star reviews **63% vs 9%** of the time; each WBR turns its late orders into expected bad reviews |
| Automation and improving existing work | v2 automated v1's manual weekly pull and corrected its formula; [alert rules](olist_wbr/docs/alerts.md) flag misses before the meeting |

## Run it

```bash
pip install -r wbr/requirements.txt

python wbr/refresh_wbr.py                  # case study 1
python olist_wbr/refresh_olist_wbr.py      # case study 2, latest complete week
pytest wbr/tests olist_wbr/tests           # 17 tests
```

The SQL is PostgreSQL syntax and runs on DuckDB, so no database server is needed.

## Case study 1 correction

v2 found that v1's Weekly_Metrics tab divided errors by tasks *assigned*, while
the dashboard headline (7.27%) and team figures divided by tasks *completed*.
Using one definition (completed), the weekly error rates are 6.56%, 7.72%,
7.22% and 7.97%. See [INC-2](docs/incident_log.md).

## Tools

SQL (PostgreSQL / DuckDB), Python (pandas, matplotlib, openpyxl, pytest),
Excel, Google Sheets, Tableau Public, Git, GitHub Actions.

## Data

Case study 1 uses synthetic data. Case study 2 uses the Olist Brazilian
E-Commerce Public Dataset (CC BY-NC-SA 4.0); see [data notes](olist_wbr/data/README.md).
AOP plans and targets are assumptions. **No Amazon data, and no internal or confidential data of any company, is used.**
