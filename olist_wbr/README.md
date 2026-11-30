# Case study 2: Marketplace fulfilment WBR on real data (Olist)

A Weekly Business Review for a marketplace's delivery operations, built on the
**real, public [Olist Brazilian E-Commerce dataset](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce)**:
about 99,000 orders from 2016 to 2018 across 8 linked tables. It answers the
questions an ops WBR asks every Monday:

- Are we on plan? Orders vs an AOP plan by region, with a quarter forecast.
- Are we delivering on time? Plus delivery speed, seller dispatch, cancellations and reviews, each against a target.
- If not, why, where, and what should we do? A dive deep that splits lateness by delivery leg and by segment.
- What does it cost? Late deliveries turned into 1-2 star reviews.
- Can we trust the numbers? 15 data-quality checks run before any KPI.

```bash
pip install -r wbr/requirements.txt
python olist_wbr/refresh_olist_wbr.py                     # latest complete week (13 Aug 2018)
python olist_wbr/refresh_olist_wbr.py --week 2018-03-26   # replay any past week
pytest olist_wbr/tests                                    # 13 tests
```

## What the WBRs found

**[Week of 26 Mar 2018](outputs/2018-03-26/WBR_summary.md), the worst week in the data:**
- On-time delivery fell to **73.8%** against a 93% target, and 23% of reviews were 1-2 stars.
- **Root cause: the carrier leg.** Carrier transit grew **+3.1 days** while sellers' dispatch time stayed flat (+0.1). Late deliveries rose from 7.2% to 18.6%, across every region. Rio de Janeiro customers were worst hit (17% to 42% late).
- **Impact:** late orders get a 1-2 star review 65% of the time vs 10% when on time. The 934 net extra late orders mean about **520 extra 1-2 star reviews**.
- **Action:** escalate transit times with the carrier, starting with the states listed.

**[Week of 13 Aug 2018](outputs/2018-08-13/WBR_summary.md), the latest complete week:**
- Volume is **+9.6% vs plan** quarter to date; the run-rate forecast puts the quarter at +16%.
- On-time is **91.8%**, below target for 2 weeks. **This time it is not the carrier.** The carrier leg got 2 days *faster*, but the **promised delivery window was cut by 5.2 days**. Short-distance orders (under 250 km) went from 3.6% late to 12.5% late, almost all of them in São Paulo.
- **Action:** review the promise-date change for short-distance São Paulo orders and restore some buffer.
- 5 alerts fired, including seller dispatch missing its 90% target 2 weeks running. The [ad-hoc seller call list](docs/request_log.md#4-which-sellers-should-we-call-about-dispatch) answers that alert.

![Delivery legs, March 2018](outputs/2018-03-26/charts/delivery_legs.png)
![Delivery legs, August 2018](outputs/2018-08-13/charts/delivery_legs.png)

Two weeks with the same symptom and opposite causes. That is why the dive deep
splits every late order into its delivery legs instead of just reporting the on-time rate.

## How it works

| Step | File | What it does |
|---|---|---|
| 0. Prepare | `data/prepare_olist.py` | Checks the Kaggle files' row counts against the official release, keeps needed columns, writes Parquet |
| 1. Validate | `sql/01_data_quality_checks.sql` | 15 checks (anti-joins, impossible timestamps, payment vs item totals, delivery-feed gaps); each row is excluded, corrected or flagged |
| 2. Model | `sql/02_build_model.sql` | Star schema: `fct_orders`, `fct_order_items`, `dim_seller`, `dim_product`, `dim_state_region`; joins all 8 raw tables, plus geodistance |
| 3. KPIs | `sql/03_wbr_weekly_kpis.sql` | 13-week KPI table: WoW (`LAG`), 4-week average, vs target; every figure as of the end of the WBR week |
| 4. Plan | `sql/04_plan_vs_actual.sql` | Orders vs AOP by region; week, QTD and run-rate quarter forecast |
| 5. Regions | `sql/05_region_scorecard.sql` | Each region's on-time, speed and reviews vs last week and target |
| 6. Dive deep | `sql/06_dive_deep_late_deliveries.sql` | Excess late orders by customer state, seller state, category and distance band |
| 7. Root cause | `sql/07_delivery_leg_breakdown.sql` | Was it the seller leg, the carrier leg, or a shorter promise? |
| 8. Impact | `sql/08_review_impact.sql` | Late vs on-time review scores; extra 1-2 star reviews expected |
| 9. Publish | `refresh_olist_wbr.py` | Alerts, written callouts, Excel pack with a live-formula tab, charts, Tableau extracts |
| 10. Automate | `../.github/workflows/wbr-refresh.yml` | Tests and both WBRs every Monday 08:00 IST; callouts on the run summary page |

The SQL is PostgreSQL syntax and runs unchanged on DuckDB, so anyone can
reproduce it from the committed Parquet files without a database server.

**Counting rules** (each metric is counted in the week it belongs to):
on-time % by the week delivery was *promised*, delivery days by the week it was
*delivered*, orders and cancellations by the week they were *placed*. Figures
are "as of" the end of the WBR week. When an old week is replayed, a delivery
that happened later counts as not delivered yet, so the replayed WBR shows what
the team would actually have seen that Monday.

## Outputs

| Path | What it is |
|---|---|
| `outputs/<week>/WBR_summary.md` | The written WBR: callouts, dive deep, next step, alerts, charts |
| `outputs/<week>/WBR_<week>.xlsx` | One tab per section, plus **Excel Calc**: the region view rebuilt with live `SUMIFS`, `INDEX/MATCH`, `XLOOKUP`, `SUMPRODUCT`, `IFERROR` and conditional formatting from a raw data tab. It ties out to the SQL. |
| `outputs/<week>/alerts.csv` | Alert rules that fired ([rules](docs/alerts.md)) |
| `outputs/tableau/*.csv` | Order-level and weekly region extracts for Tableau Public ([build spec](docs/tableau_build_spec.md)) |

## Supporting docs

- [Ad-hoc request log](docs/request_log.md): four stakeholder questions, each with the clarified ask, the query and the answer.
- [Incident log](../docs/incident_log.md): two reporting issues root-caused: a delivery-feed gap in this data, and a formula bug in case study 1.
- [Alert rules](docs/alerts.md) and [data notes](data/README.md).

## Limitations

- The AOP plan and KPI targets are **assumptions**, built from 2017 data only (`data/build_aop_plan.py`). Olist did not publish a plan.
- The public extract tails off after 22 Aug 2018, so the WBR stops at the last complete week. Order status is the final status at extract time, so a replayed week's cancellation rate uses information from later.
- This is a sample of Olist's marketplace, not all of it. It does not show carrier names, so carrier findings are at state and leg level.

_Data: Olist, Brazilian E-Commerce Public Dataset, CC BY-NC-SA 4.0. Not Amazon data._
