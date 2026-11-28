# TieGuard run: srm

**Hypothesis (pre-registered before any traffic):** Rehearsal: a client bug silently drops half of the 3-field version's signup submit exposure events.  
**Metric:** `signup_submit` (fires on form submit). **Planned split:** 50/50 (Flagsmith multivariate allocation). **Visitors:** 3200 labelled synthetic visitors (not real users).  
**Transport:** flagsmith CLI v2 (flagsmith api ...). **Started:** 2026-11-28 14:13:08 EST.

| Version | Visitors (Flagsmith assigned) | Signups | Rate |
|---|---|---|---|
| six_field (6 fields) | 1628 | 152 | 9.3% |
| three_field (3 fields) | 794 | 104 | 13.1% |

- **TieGuard's own Bayesian P(3-field beats 6-field): 0.9974** (uniform prior, seeded Monte Carlo; bar to promote: 0.95).
- Flagsmith's own `chance_to_win` for the same data: 0.9918.
- Flagsmith's own `srm_p_value`: None (TieGuard computes sample-ratio mismatch itself).
- Results freshness: as_of 2026-11-28T19:13:53.253231Z, refresh requested 2026-11-28T19:13:53.109086Z, fresh=True.

**Guard checks:** `sample_ratio_mismatch` (error)
  - sample_ratio_mismatch: observed {'control': 1628, 'variant_b': 794} vs planned 50/50, chi-square 287.1825 (veto at 10.828, p < 0.001).

**Decision:** `do_not_promote`. Flag written: **False**. Environment default `six_field` -> `six_field`.

Why: a guard check raised an ERROR, so the promote was vetoed even though the lift looks good and a rollout token was supplied. Nothing was written.
