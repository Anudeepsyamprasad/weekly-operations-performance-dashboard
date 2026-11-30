# Alert rules

The refresh checks these rules every run and writes the ones that fire to
`outputs/<week>/alerts.csv`, the WBR summary and the GitHub Actions run summary.
Thresholds are constants at the top of `refresh_olist_wbr.py`.

| Rule | Severity | Fires when | Why this threshold |
|---|---|---|---|
| `target_miss_streak` | high | Any KPI misses its target **2 weeks in a row** | One miss can be noise; two in a row is a trend worth an owner |
| `on_time_wow_drop` | high | On-time % falls **3+ points** in one week | In Feb to Nov 2017 the median weekly move was 1.1 points; a 3-point move was bigger than 9 in 10 weeks |
| `concentrated_late_deliveries` | medium | One segment (state, seller state, distance band or category) explains **40%+** of excess late orders **and** 50+ orders | Concentrated problems have an obvious owner; the 50-order floor stops small segments from triggering on noise |
| `data_quality_exclusions` | medium | Data-quality checks exclude more than **1%** of orders | Above this, KPIs may move because of data, not operations |

**Example (week of 13 Aug 2018):** 5 alerts fired. On-time and seller dispatch
had each missed target 2 weeks running, and São Paulo / short-distance orders
explained almost all the extra late deliveries. Each alert points to a section of
the WBR, so the reader goes straight from alert to cause.

**Not alerted on purpose:** order volume vs plan. Being above plan is good news,
and a drop shows up in the WBR's plan section. Add a rule if the business wants one.
