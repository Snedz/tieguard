"""Closed-loop experiment analysis — Flagsmith results → Bayesian win → gated flag proposal."""

from closed_loop.bayesian import beta_binomial_win_probability
from closed_loop.flagsmith_results import FlagsmithResultsClient, VariationStats
from closed_loop.loop import ClosedLoopEngine, VariantProposal

__all__ = [
    "ClosedLoopEngine",
    "FlagsmithResultsClient",
    "VariantProposal",
    "VariationStats",
    "beta_binomial_win_probability",
]