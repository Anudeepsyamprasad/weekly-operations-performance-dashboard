# Reporting incident log

Two reporting issues found in this repo's own data, each written up the way I
would log a BI incident: symptom, impact, root cause, fix and prevention.

---

## INC-1: Delivered volume dropped 75% in one week (case study 2, Olist)

| | |
|---|---|
| **Symptom** | In the weekly KPI table, orders delivered in the week of 16 Jul 2018 fell to **367**, from 1,482 the week before and 1,840 the week after. On-time delivery that week was normal (98.6%). |
| **Impact** | Any metric counted by delivery date was wrong for that week: delivered volume understated by about 75%, and average delivery days based on 367 orders instead of ~1,500. On-time %, which is counted by promised date, was unaffected. |
| **Investigation** | 1. Split by day: delivery events fell to 58, 14, 5 and 10 on Mon 16 to Thu 19 Jul, against ~300 on a normal weekday. Not a holiday. 2. Carrier pickups on the same days were normal (223 to 298 a day), so orders kept moving. 3. Review creation (Olist sends the survey on delivery) collapsed on the same days, then spiked on 21 Jul. 4. Orders promised that week were still delivered on time. |
| **Root cause** | Delivery *events* were not recorded for about four days, while deliveries themselves carried on: pickups were normal and promised orders arrived on time. The likely cause is a gap in the delivery-status feed from the carrier, with events flowing again from 20 Jul. Without access to the source system this can't be confirmed, so it is logged as *probable*. |
| **Fix** | No data was changed; the gap is real in the source. The WBR's data-quality section flags it (`delivery_event_gap_days`), so a reader knows that week's delivered volume is understated. |
| **Prevention** | Added the check `delivery_event_gap_days` to `olist_wbr/sql/01_data_quality_checks.sql`: a weekday with under 25% of the same weekday's average over the previous 4 weeks is flagged. National holidays are excluded via a holiday calendar table, which cut the flagged days from 22 to 9. Next step in a real team: alert the feed owner the same day, not at the WBR. |

---

## INC-2: Two error rates for the same week (case study 1, synthetic team ops)

| | |
|---|---|
| **Symptom** | The v1 Google Sheets dashboard showed a 7.27% headline error rate, but its Weekly_Metrics tab showed weekly error rates of 6.15% to 7.33%, all lower than the headline. |
| **Impact** | Four published weekly figures were understated by 0.4 to 0.7 points. A reader comparing weeks against the headline would have seen a better trend than the real one. |
| **Investigation** | v2 recomputed all 17 figures v1 published from task-level data (`wbr/sql/06_v1_reconciliation.sql`): 13 matched and 4 did not. All 4 mismatches were in the same tab. |
| **Root cause** | Formula inconsistency. The Weekly_Metrics tab divided errors by tasks **assigned**, while the headline and team figures divided by tasks **completed**. |
| **Fix** | One definition everywhere: errors ÷ tasks completed. The corrected weekly rates are 6.56%, 7.72%, 7.22% and 7.97%. The correction is stated at the top of the main README. |
| **Prevention** | The reconciliation runs on every refresh and is covered by a unit test, so if a definition drifts again the build fails instead of a stakeholder noticing. |
