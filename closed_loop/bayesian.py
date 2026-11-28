"""Beta-Binomial Monte Carlo win probability (variant beats control)."""
from __future__ import annotations

import random
from typing import Optional


def beta_binomial_win_probability(
    control_conversions: int,
    control_exposures: int,
    variant_conversions: int,
    variant_exposures: int,
    *,
    samples: int = 20000,
    alpha_prior: float = 1.0,
    beta_prior: float = 1.0,
    rng: Optional[random.Random] = None,
) -> float:
    """P(variant conversion rate > control | Beta-Binomial with uniform prior)."""
    if control_exposures < 0 or variant_exposures < 0:
        raise ValueError("exposures must be non-negative")
    if control_conversions > control_exposures or variant_conversions > variant_exposures:
        raise ValueError("conversions cannot exceed exposures")

    # Seeded from the inputs so the same counts always give the same number (reproducible evidence).
    gen = rng or random.Random(f"{control_conversions}/{control_exposures}/{variant_conversions}/{variant_exposures}")
    a_c = alpha_prior + control_conversions
    b_c = beta_prior + max(0, control_exposures - control_conversions)
    a_v = alpha_prior + variant_conversions
    b_v = beta_prior + max(0, variant_exposures - variant_conversions)

    wins = 0
    for _ in range(samples):
        rate_c = gen.betavariate(a_c, b_c)
        rate_v = gen.betavariate(a_v, b_v)
        if rate_v > rate_c:
            wins += 1
    return round(wins / samples, 4)