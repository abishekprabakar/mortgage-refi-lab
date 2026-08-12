"""mortgage-refi-lab: amortization, refinance break-even, and ARM stress tools."""

from .amortization import (
    PMIPolicy,
    Period,
    Schedule,
    amortize,
    monthly_payment,
    prepayment_benefit,
    remaining_balance,
)
from .arm import ARMTerms, RateCaps, compare_to_fixed, flat_index, ramp_index
from .arm import random_walk_index, simulate as simulate_arm
from .refinance import CurrentLoan, RefinanceOffer, analyze, breakeven_rate

__version__ = "1.0.0"

__all__ = [
    "PMIPolicy",
    "Period",
    "Schedule",
    "amortize",
    "monthly_payment",
    "prepayment_benefit",
    "remaining_balance",
    "ARMTerms",
    "RateCaps",
    "compare_to_fixed",
    "flat_index",
    "ramp_index",
    "random_walk_index",
    "simulate_arm",
    "CurrentLoan",
    "RefinanceOffer",
    "analyze",
    "breakeven_rate",
]
