# Tableau Public build spec

A step-by-step guide to building the fulfilment dashboard in **Tableau Public**
(free) from the extracts in `outputs/tableau/`. It takes about 2 to 3 hours the
first time. Every number in it can be checked against the WBR pack.

## 1. Connect the data

1. Open Tableau Public, then **Connect > Text file** and choose `olist_orders.csv`.
2. Add `weekly_region_kpis.csv` and `targets.csv` to the same workbook as separate data sources (**Data > New Data Source**). Don't join them to the order file.
3. In `olist_orders.csv`, check the types: dates as **Date**, `delivered_on_time` as **Boolean**, `distance_km` and `*_days` as **Number (decimal)**.

| File | Grain | Use it for |
|---|---|---|
| `olist_orders.csv` | one row per order (98,658) | on-time, speed, legs, reviews, maps, drill-down |
| `weekly_region_kpis.csv` | week x region | orders vs AOP plan |
| `targets.csv` | one row per KPI | reference lines |

## 2. Calculated fields (in `olist_orders.csv`)

```
Due Orders        = COUNTD(IF NOT [Is Canceled] THEN [Order Id] END)
On-Time Orders    = COUNTD(IF NOT [Is Canceled] AND [Delivered On Time] THEN [Order Id] END)
On-Time %         = [On-Time Orders] / [Due Orders]
Late Orders       = [Due Orders] - [On-Time Orders]
Avg Delivery Days = AVG([Delivery Days])
Low Review %      = SUM(IF [Review Score] <= 2 THEN 1 ELSE 0 END) / COUNT([Review Score])
Distance Band     = IF ISNULL([Distance Km]) THEN "unknown"
                    ELSEIF [Distance Km] < 250 THEN "<250 km"
                    ELSEIF [Distance Km] < 750 THEN "250-750 km"
                    ELSEIF [Distance Km] < 1500 THEN "750-1,500 km"
                    ELSE "1,500+ km" END
Delivery Status   = IF [Is Canceled] THEN "Canceled"
                    ELSEIF ISNULL([Delivered Date]) THEN "Not delivered"
                    ELSEIF [Delivered On Time] THEN "On time" ELSE "Late" END
```

In `weekly_region_kpis.csv`: `Orders vs Plan % = SUM([Orders]) / SUM([Planned Orders]) - 1`.

## 3. Sheets

| # | Sheet | Build | Notes |
|---|---|---|---|
| 1 | **KPI tiles** | 4 text sheets: On-Time %, Avg Delivery Days, Low Review %, Orders vs Plan %, each filtered to the latest complete week | Show the target under the number; colour the number red when it misses |
| 2 | **On-time trend** | Columns: `Promised Week` (continuous week). Rows: `On-Time %`. Reference line at 0.93 | Annotate 26 Mar 2018 (carrier delay) and Aug 2018 (shorter promise) |
| 3 | **Orders vs plan** | `weekly_region_kpis`: Columns `Week Start`; Rows `SUM(Orders)` and `SUM(Planned Orders)` as a dual-line chart (same axis, synchronised) | Filter 2018 |
| 4 | **Delivery legs** | Columns `Promised Week`; Rows `AVG(Seller Leg Days)`, `AVG(Carrier Leg Days)` as stacked bars, `AVG(Promised Days)` as a line | Shows *why* on-time moved: a taller bar means a slower leg, a lower line means a shorter promise |
| 5 | **Map** | Filled map on `Customer State` (set geographic role: State/Province, country Brazil), colour = `On-Time %` | Diverging palette centred on 93% |
| 6 | **Distance x region heatmap** | Rows `Customer Region`; Columns `Distance Band`; colour = late % (`1 - [On-Time %]`); label = `Due Orders` | Makes the Aug 2018 short-distance São Paulo issue visible |
| 7 | **Review impact** | Bar: `Delivery Status` vs `Low Review %` | Late is about 63%; on time is about 9% |

## 4. Dashboard

- Size: **Automatic** (or 1200 x 900). Title: *Olist fulfilment WBR*.
- Layout: KPI tiles across the top; on-time trend and orders vs plan in the middle; delivery legs, map and heatmap below; review impact on the right.
- Filters (apply to all sheets that use `olist_orders.csv`): `Promised Week` range, `Customer Region`, `Seller State`, `Category`.
- Action: click a state on the map to filter the trend and legs sheets.
- Caption: *Real public data: Olist Brazilian E-Commerce Public Dataset (CC BY-NC-SA 4.0). AOP plan and targets are assumptions. Not Amazon data.*

## 5. Check the numbers before publishing

Filter `Promised Week` to **13 Aug 2018** and check against `outputs/2018-08-13/WBR_summary.md`:

| Check | Expected |
|---|---|
| Due orders | 2,242 |
| On-Time % | 91.84% |
| Low Review %, filtered on `Review Date` in that week instead | 12.44% |

## 6. Publish

**File > Save to Tableau Public**. Then, in the viz's settings on your
profile, turn on **Allow access** so others can download the workbook, add the
GitHub repo link to the description, and paste the public URL into the main
README under *Live dashboards*.
