"""Refinance break-even analysis.

The naive break-even ("closing costs divided by monthly savings") is wrong
whenever the new loan resets the term, because a lower payment on a longer
schedule leaves more debt outstanding. Everything below compares *economic
cost* -- cash paid so far plus the balance still owed -- so a term reset is
priced honestly.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from .amortization import PMIPolicy, Schedule, amortize, monthly_payment


@dataclass(frozen=True)
class CurrentLoan:
    """The mortgage already in place."""

    original_principal: float
    annual_rate: float
    term_months: int
    months_paid: int = 0
    pmi: Optional[PMIPolicy] = None

    @property
    def remaining_months(self) -> int:
        return self.term_months - self.months_paid

    @property
    def balance(self) -> float:
        from .amortization import remaining_balance

        return remaining_balance(
            self.original_principal, self.annual_rate, self.term_months, self.months_paid
        )

    def schedule(self) -> Schedule:
        """Schedule for the remaining life of the loan, as of today."""
        return amortize(
            self.balance, self.annual_rate, self.remaining_months, pmi=self.pmi
        )


@dataclass(frozen=True)
class RefinanceOffer:
    annual_rate: float
    term_months: int
    closing_costs: float = 0.0
    roll_costs_into_loan: bool = True
    cash_out: float = 0.0
    pmi: Optional[PMIPolicy] = None

    def new_principal(self, payoff_balance: float) -> float:
        principal = payoff_balance + self.cash_out
        if self.roll_costs_into_loan:
            principal += self.closing_costs
        return principal

    def upfront_cash(self) -> float:
        return 0.0 if self.roll_costs_into_loan else self.closing_costs

    def schedule(self, payoff_balance: float) -> Schedule:
        return amortize(
            self.new_principal(payoff_balance),
            self.annual_rate,
            self.term_months,
            pmi=self.pmi,
        )


@dataclass
class RefinanceResult:
    current_payment: float
    new_payment: float
    payoff_balance: float
    new_principal: float
    upfront_cash: float
    break_even_month: Optional[int]
    horizon_months: int
    keep_cost_at_horizon: float
    refi_cost_at_horizon: float
    npv_savings: float
    lifetime_interest_keep: float
    lifetime_interest_refi: float

    @property
    def monthly_savings(self) -> float:
        return self.current_payment - self.new_payment

    @property
    def savings_at_horizon(self) -> float:
        return self.keep_cost_at_horizon - self.refi_cost_at_horizon


def _economic_cost(sched: Schedule, month: int, upfront: float = 0.0) -> float:
    return upfront + sched.economic_cost(month)


def analyze(
    current: CurrentLoan,
    offer: RefinanceOffer,
    horizon_months: int = 60,
    discount_rate: float = 0.04,
) -> RefinanceResult:
    """Compare keeping `current` against taking `offer`.

    `horizon_months` is how long the borrower expects to hold the house.
    `discount_rate` is the annual rate used to present-value the cash flows
    (a reasonable proxy is the borrower's savings or opportunity rate).
    """
    if horizon_months <= 0:
        raise ValueError("horizon_months must be positive")

    payoff = current.balance
    keep = current.schedule()
    refi = offer.schedule(payoff)
    upfront = offer.upfront_cash()

    # Cash-out is money in the borrower's pocket, so it offsets upfront cost.
    upfront_net = upfront - offer.cash_out

    break_even = None
    horizon_cap = max(horizon_months, keep.payoff_month, refi.payoff_month)
    for m in range(1, horizon_cap + 1):
        if _economic_cost(refi, m, upfront_net) <= _economic_cost(keep, m):
            break_even = m
            break

    keep_cost = _economic_cost(keep, horizon_months)
    refi_cost = _economic_cost(refi, horizon_months, upfront_net)

    # NPV of the difference in cash flows, plus the terminal balance gap.
    d = discount_rate / 12.0
    npv = -upfront_net
    for m in range(1, horizon_months + 1):
        keep_cf = keep.periods[m - 1].cash_out if m <= len(keep.periods) else 0.0
        refi_cf = refi.periods[m - 1].cash_out if m <= len(refi.periods) else 0.0
        npv += (keep_cf - refi_cf) / (1.0 + d) ** m
    terminal_gap = keep.balance_at(horizon_months) - refi.balance_at(horizon_months)
    npv += terminal_gap / (1.0 + d) ** horizon_months

    return RefinanceResult(
        current_payment=keep.scheduled_payment,
        new_payment=refi.scheduled_payment,
        payoff_balance=payoff,
        new_principal=offer.new_principal(payoff),
        upfront_cash=upfront,
        break_even_month=break_even,
        horizon_months=horizon_months,
        keep_cost_at_horizon=keep_cost,
        refi_cost_at_horizon=refi_cost,
        npv_savings=npv,
        lifetime_interest_keep=keep.total_interest,
        lifetime_interest_refi=refi.total_interest,
    )


def breakeven_rate(
    current: CurrentLoan,
    term_months: int,
    closing_costs: float,
    horizon_months: int = 60,
    roll_costs_into_loan: bool = True,
    tolerance: float = 1e-7,
) -> float:
    """Highest new rate at which refinancing still breaks even by the horizon.

    Solved by bisection on rate; the economic cost of the new loan is monotone
    increasing in its rate, so the root is unique on a sane bracket.
    """
    lo, hi = 0.0001, max(current.annual_rate * 2.0, 0.30)

    def surplus(rate: float) -> float:
        offer = RefinanceOffer(
            annual_rate=rate,
            term_months=term_months,
            closing_costs=closing_costs,
            roll_costs_into_loan=roll_costs_into_loan,
        )
        res = analyze(current, offer, horizon_months=horizon_months)
        return res.savings_at_horizon

    if surplus(lo) < 0:
        return float("nan")  # even a free loan does not pay for the costs
    if surplus(hi) > 0:
        return hi

    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if surplus(mid) > 0:
            lo = mid
        else:
            hi = mid
        if hi - lo < tolerance:
            break
    return 0.5 * (lo + hi)
