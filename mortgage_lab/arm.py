"""Adjustable-rate mortgage simulation with caps and payment recasting.

A 5/1 ARM quoted as "2/2/5" means: the first adjustment can move the rate at
most 2 points, each later adjustment at most 2 points, and the rate can never
sit more than 5 points above the initial rate. At every adjustment the payment
is recast to fully amortize the *remaining* balance over the *remaining* term.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Callable, List, Optional, Sequence

from .amortization import (
    MAX_MONTHS,
    PAYOFF_EPS,
    Period,
    Schedule,
    monthly_payment,
    monthly_rate,
)


@dataclass(frozen=True)
class RateCaps:
    initial: float = 0.02
    periodic: float = 0.02
    lifetime: float = 0.05


@dataclass(frozen=True)
class ARMTerms:
    initial_rate: float
    margin: float
    fixed_period_months: int = 60
    adjust_every_months: int = 12
    term_months: int = 360
    caps: RateCaps = RateCaps()
    floor: float = 0.0


def apply_caps(
    terms: ARMTerms, current_rate: float, fully_indexed: float, is_first_adjustment: bool
) -> float:
    """Clamp the fully-indexed rate by the per-adjustment and lifetime caps."""
    step = terms.caps.initial if is_first_adjustment else terms.caps.periodic
    low = max(current_rate - step, terms.initial_rate - terms.caps.lifetime)
    high = min(current_rate + step, terms.initial_rate + terms.caps.lifetime)
    return max(terms.floor, min(max(fully_indexed, low), high))


def flat_index(level: float) -> Callable[[int], float]:
    return lambda month: level


def ramp_index(start: float, end: float, months: int) -> Callable[[int], float]:
    """Linear path from `start` to `end` over `months`, flat afterwards."""

    def path(month: int) -> float:
        if months <= 0 or month >= months:
            return end
        return start + (end - start) * (month / months)

    return path


def random_walk_index(
    start: float, annual_vol: float = 0.010, seed: Optional[int] = None, floor: float = 0.0
) -> Callable[[int], float]:
    """Seeded monthly random walk, memoized so repeated lookups agree."""
    rng = random.Random(seed)
    cache = {0: start}

    def path(month: int) -> float:
        last = max(cache)
        while last < month:
            last += 1
            step = rng.gauss(0.0, annual_vol / (12 ** 0.5))
            cache[last] = max(floor, cache[last - 1] + step)
        return cache[month]

    return path


@dataclass
class ARMSchedule(Schedule):
    rates: List[float] = None  # type: ignore[assignment]
    payments: List[float] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.rates is None:
            self.rates = []
        if self.payments is None:
            self.payments = []

    @property
    def max_rate(self) -> float:
        return max(self.rates) if self.rates else 0.0

    @property
    def max_payment(self) -> float:
        return max(self.payments) if self.payments else 0.0

    @property
    def payment_shock(self) -> float:
        """Largest payment relative to the initial payment, as a ratio."""
        if not self.payments:
            return 0.0
        return self.max_payment / self.payments[0]


def simulate(
    principal: float, terms: ARMTerms, index_path: Callable[[int], float]
) -> ARMSchedule:
    """Run the ARM month by month against a given index path."""
    rate = terms.initial_rate
    balance = principal
    remaining = terms.term_months
    payment = monthly_payment(principal, rate, remaining)

    sched = ARMSchedule(
        scheduled_payment=payment,
        original_principal=principal,
        annual_rate=terms.initial_rate,
        term_months=terms.term_months,
    )

    first_adjustment_done = False
    month = 0
    while balance > PAYOFF_EPS and month < min(terms.term_months, MAX_MONTHS):
        month += 1

        is_adjustment = (
            month > terms.fixed_period_months
            and (month - terms.fixed_period_months - 1) % terms.adjust_every_months == 0
        )
        if is_adjustment:
            fully_indexed = index_path(month) + terms.margin
            rate = apply_caps(terms, rate, fully_indexed, not first_adjustment_done)
            first_adjustment_done = True
            remaining = terms.term_months - month + 1
            payment = monthly_payment(balance, rate, remaining)

        interest = balance * monthly_rate(rate)
        pay = min(payment, balance + interest)
        principal_part = pay - interest
        balance = max(0.0, balance - principal_part)
        if balance <= PAYOFF_EPS:
            pay += balance
            principal_part += balance
            balance = 0.0

        sched.periods.append(
            Period(
                month=month,
                payment=pay,
                interest=interest,
                principal=principal_part,
                extra=0.0,
                pmi=0.0,
                balance=balance,
            )
        )
        sched.rates.append(rate)
        sched.payments.append(pay)

    return sched


def compare_to_fixed(
    principal: float, terms: ARMTerms, fixed_rate: float, index_paths: Sequence[tuple]
) -> List[dict]:
    """Score an ARM against a fixed-rate loan across named index scenarios."""
    from .amortization import amortize

    fixed = amortize(principal, fixed_rate, terms.term_months)
    rows = []
    for name, path in index_paths:
        arm = simulate(principal, terms, path)
        rows.append(
            {
                "scenario": name,
                "arm_total_interest": arm.total_interest,
                "fixed_total_interest": fixed.total_interest,
                "interest_delta": arm.total_interest - fixed.total_interest,
                "arm_max_rate": arm.max_rate,
                "arm_max_payment": arm.max_payment,
                "fixed_payment": fixed.scheduled_payment,
                "payment_shock": arm.payment_shock,
            }
        )
    return rows
