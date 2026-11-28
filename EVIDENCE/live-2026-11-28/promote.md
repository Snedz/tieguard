# TieGuard run: promote

**Hypothesis (pre-registered before any traffic):** A 3-field signup form gets more people to submit than the 6-field form.  
**Metric:** `signup_submit` (fires on form submit). **Planned split:** 50/50 (Flagsmith multivariate allocation). **Visitors:** 1500 labelled synthetic visitors (not real users).  
**Transport:** flagsmith CLI v2 (flagsmith api ...). **Started:** 2026-11-28 14:12:22 EST.

| Version | Visitors (Flagsmith assigned) | Signups | Rate |
|---|---|---|---|
| six_field (6 fields) | 754 | 66 | 8.8% |
| three_field (3 fields) | 746 | 98 | 13.1% |

- **TieGuard's own Bayesian P(3-field beats 6-field): 0.9966** (uniform prior, seeded Monte Carlo; bar to promote: 0.95).
- Flagsmith's own `chance_to_win` for the same data: 0.9866.
- Flagsmith's own `srm_p_value`: None (TieGuard computes sample-ratio mismatch itself).
- Results freshness: as_of 2026-11-28T19:12:44.449645Z, refresh requested 2026-11-28T19:12:44.432729Z, fresh=True.

**Guard checks:** none raised

**Decision:** `promote_winner_as_default`. Flag written: **True**. Environment default `six_field` -> `three_field`.

Why: the 3-field form cleared the pre-registered bar, the split was healthy, and a human supplied the rollout token. TieGuard changed the default and read it back.
