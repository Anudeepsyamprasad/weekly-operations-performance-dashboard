# Ad-hoc request log

Four stakeholder questions answered from this project's data, in the format I
use for dive-deep requests: what was asked, what it was clarified to mean, how
it was answered, and the answer in a few lines. The stakeholders are
hypothetical; the data and the numbers are real.

---

## 1. "Why did on-time delivery crash in March 2018?"

**Asked by:** Ops lead, week of 2 Apr 2018.
**Clarified to:** Which part of the delivery got slower (seller dispatch, carrier transit, or the promise), and where? Measured by the week the delivery was promised, as the team saw it at the time.
**How:** Replayed the WBR as of that week (`refresh_olist_wbr.py --week 2018-03-26`), then ran `07_delivery_leg_breakdown.sql` and `06_dive_deep_late_deliveries.sql`. They compare the last 4 promised weeks with the 8 weeks before.

**Answer:** It was the **carrier**. Late deliveries went from 7.2% to 18.6%. Carrier transit grew **+3.1 days** (10.7 to 13.8) while seller dispatch was flat (+0.1 days), and the promise did not get longer to absorb it. Every region got worse, so this was not one bad lane. Rio de Janeiro customers were hit hardest (17% to 42% late). It cost about **520 extra 1-2 star reviews**.
**Recommended action:** Escalate transit times with the carrier, starting with RJ and the 250-750 km lanes (60% of the excess). Ask whether a disruption explains the timing, and add a buffer to promised dates on those lanes until transit recovers.
[WBR for that week](../outputs/2018-03-26/WBR_summary.md)

---

## 2. "On-time is below target again in August. Is the carrier slipping again?"

**Asked by:** Same ops lead, week of 20 Aug 2018.
**Clarified to:** Compare against the March pattern. Which leg moved?
**How:** Same queries, latest complete week (`refresh_olist_wbr.py`).

**Answer:** **No, the carrier got faster** (-2.0 days). What changed is the **promise**: the average promised window went from 25.3 to 20.0 days. Most orders still arrive in time, but **short-distance orders under 250 km**, almost all in São Paulo, went from 3.6% late to 12.5% late. The promise was cut most on short lanes: from 17.5 to 11.2 days (−36%), against 3 to 5 days on longer lanes. Overall on-time is 91.8% against a 93% target, but volume is 9.6% above plan.
**Recommended action:** Ask the team that sets delivery estimates what changed in July. The promise given at checkout fell steadily from 25 days (orders placed the week of 25 Jun) to 15 days (week of 30 Jul). Restore about a day of buffer on short-distance São Paulo lanes, or confirm the carrier can actually meet the new promise there.
[WBR for that week](../outputs/2018-08-13/WBR_summary.md)

---

## 3. "What does a late delivery actually cost us?"

**Asked by:** Customer experience manager.
**Clarified to:** The effect on review scores, comparing late with on-time orders over the same period. Revenue impact is out of scope (no repeat-purchase signal in a 2-year window with few repeat customers).
**How:** `08_review_impact.sql`, which joins orders to their latest review.

**Answer:** A late order gets a **1-2 star review 63% of the time**, against **9%** when on time (6.7 times as often). Its average score is **2.25 vs 4.29**. So each extra late order costs about 0.5 extra 1-2 star reviews (63% − 9%, times the 99% of delivered orders that get a review). On-time delivery is the main lever on review scores in this data.
**Caveat:** This is a correlation. Late orders may also differ in other ways, for example longer distances or different categories. The gap is large, though, and it holds in every region (60-66% vs 9-11%).

---

## 4. Which sellers should we call about dispatch?

**Asked by:** Seller account team, after the `target_miss_streak` alert on seller dispatch (89.65% vs 90%, 2 weeks running).
**Clarified to:** Sellers with enough volume to matter (20+ items due in the last 4 weeks), ranked by items handed to the carrier late, with the customer impact shown alongside.
**How:** [`sql/adhoc_seller_dispatch.sql`](../sql/adhoc_seller_dispatch.sql), which joins items, orders, sellers and reviews.

**Answer:** 1,350 sellers had items due; the **top 10 account for 187 of the 894 late dispatches (21%)**. Two stand out because their late dispatch reached customers:

| Seller (first 8 chars) | State | Items due | Dispatched late | Late % | Orders delivered late | 1-2 star |
|---|---|---|---|---|---|---|
| e9bc59e7 | PR | 70 | 29 | 41% | 15% | 24% |
| c70c1b0d | SP | 76 | 27 | 36% | 13% | 12% |
| 88460e8e | PR | 49 | 24 | 49% | 8% | 18% |
| 1025f0e2 | SP | 213 | 29 | 14% | 3% | 9% |

**Recommended action:** Call e9bc59e7 and c70c1b0d first; their late dispatch turns into late deliveries. 1025f0e2 misses many deadlines but still delivers on time. That looks like a deadline-setting issue rather than a service issue, so it can wait.
