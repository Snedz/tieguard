# TieGuard run: tie

**Hypothesis (pre-registered before any traffic):** A/A rehearsal: the signup submit rate is the same in both versions (nothing to ship).  
**Metric:** `signup_submit` (fires on form submit). **Planned split:** 50/50 (Flagsmith multivariate allocation). **Visitors:** 1500 labelled synthetic visitors (not real users).  
**Transport:** flagsmith CLI v2 (flagsmith api ...). **Started:** 2026-11-28 14:12:47 EST.

| Version | Visitors (Flagsmith assigned) | Signups | Rate |
|---|---|---|---|
| six_field (6 fields) | 757 | 88 | 11.6% |
| three_field (3 fields) | 743 | 66 | 8.9% |

- **TieGuard's own Bayesian P(3-field beats 6-field): 0.0391** (uniform prior, seeded Monte Carlo; bar to promote: 0.95).
- Flagsmith's own `chance_to_win` for the same data: 0.0229.
- Flagsmith's own `srm_p_value`: None (TieGuard computes sample-ratio mismatch itself).
- Results freshness: as_of 2026-11-28T19:13:06.762116Z, refresh requested 2026-11-28T19:13:06.598211Z, fresh=True.

**Guard checks:** none raised

**Decision:** `continue_experiment`. Flag written: **False**. Environment default `six_field` -> `six_field`.

Why: the evidence did not clear the pre-registered bar, so the experiment keeps running. Nothing was written, even with the rollout token supplied.
