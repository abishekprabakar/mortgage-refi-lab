"""Fixed-rate loan amortization with extra payments, lump sums, and PMI.

Everything here is exact month-by-month accounting rather than closed-form
approximation, because extra payments and PMI drop-off break the closed form.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

# Safety valve so a pathological input (payment smaller than interest) cannot
# spin forever.
MAX_MONTHS = 12 * 60

# Anything under half a cent is float noise, not debt. Without this, a 360-month
# loan can leave a 1e-7 residue and appear to need a 361st payment.
PAYOFF_EPS = 0.005


def monthly_rate(annual_rate: float) -> float:
    """Nominal annual rate -> periodic monthly rate."""
    return annual_rate / 12.0


def monthly_payment(principal: float, annual_rate: float, term_months: int) -> float:
    """Level payment that fully amortizes `principal` over `term_months`."""
    if term_months <= 0:
        raise ValueError("term_months must be positive")
    if principal < 0:
        raise ValueError("principal must be non-negative")
    r = monthly_rate(annual_rate)
    if abs(r) < 1e-12:
        return principal / term_months
    return principal * r / (1.0 - (1.0 + r) ** (-term_months))


def remaining_balance(
    principal: float, annual_rate: float, term_months: int, months_paid: int
) -> float:
    """Balance after `months_paid` scheduled payments, closed form."""
    if months_paid < 0:
        raise ValueError("months_paid must be non-negative")
    months_paid = min(months_paid, term_months)
    r = monthly_rate(annual_rate)
    pmt = monthly_payment(principal, annual_rate, term_months)
    if abs(r) < 1e-12:
        return max(0.0, principal - pmt * months_paid)
    growth = (1.0 + r) ** months_paid
    bal = principal * growth - pmt * (growth - 1.0) / r
    return max(0.0, bal)


@dataclass(frozen=True)
class PMIPolicy:
    """Private mortgage insurance charged until the loan crosses `drop_ltv`.

    Federal rules auto-terminate PMI at 78% LTV against the *original* home
    value, which is what `home_value` means here.
    """

    monthly_cost: float
    home_value: float
    drop_ltv: float = 0.78

    def charge(self, balance: float) -> float:
        if self.home_value <= 0:
            return 0.0
        return self.monthly_cost if balance / self.home_value > self.drop_ltv else 0.0


@dataclass(frozen=True)
class Period:
    month: int
    payment: float
    interest: float
    principal: float
    extra: float
    pmi: float
    balance: float

    @property
    def cash_out(self) -> float:
        """Total cash leaving the borrower's pocket this month."""
        return self.payment + self.extra + self.pmi


@dataclass
class Schedule:
    periods: List[Period] = field(default_factory=list)
    scheduled_payment: float = 0.0
    original_principal: float = 0.0
    annual_rate: float = 0.0
    term_months: int = 0

    @property
    def payoff_month(self) -> int:
        return self.periods[-1].month if self.periods else 0

    @property
    def total_interest(self) -> float:
        return sum(p.interest for p in self.periods)

    @property
    def total_pmi(self) -> float:
        return sum(p.pmi for p in self.periods)

    @property
    def total_principal(self) -> float:
        return sum(p.principal + p.extra for p in self.periods)

    @property
    def total_paid(self) -> float:
        return sum(p.cash_out for p in self.periods)

    def balance_at(self, month: int) -> float:
        """Balance at the end of `month` (0 = before any payment)."""
        if month <= 0:
            return self.original_principal
        if month >= self.payoff_month:
            return 0.0
        return self.periods[month - 1].balance

    def cumulative_cash(self, month: int) -> float:
        """Total cash paid through the end of `month`."""
        return sum(p.cash_out for p in self.periods[:month])

    def economic_cost(self, month: int) -> float:
        """Cash paid through `month` plus what is still owed.

        This is the only fair way to compare loans with different terms: a
        cheaper monthly payment that leaves a bigger balance is not a saving.
        """
        return self.cumulative_cash(month) + self.balance_at(month)


def amortize(
    principal: float,
    annual_rate: float,
    term_months: int,
    extra_monthly: float = 0.0,
    lump_sums: Optional[Dict[int, float]] = None,
    pmi: Optional[PMIPolicy] = None,
) -> Schedule:
    """Build a month-by-month schedule.

    `lump_sums` maps 1-based month number -> extra principal paid that month.
    """
    if extra_monthly < 0:
        raise ValueError("extra_monthly must be non-negative")
    lump_sums = dict(lump_sums or {})
    pmt = monthly_payment(principal, annual_rate, term_months)
    r = monthly_rate(annual_rate)

    sched = Schedule(
        scheduled_payment=pmt,
        original_principal=principal,
        annual_rate=annual_rate,
        term_months=term_months,
    )

    balance = principal
    month = 0
    while balance > PAYOFF_EPS and month < MAX_MONTHS:
        month += 1
        interest = balance * r
        pmi_charge = pmi.charge(balance) if pmi else 0.0

        payment = min(pmt, balance + interest)
        principal_part = payment - interest
        if principal_part < 0:
            raise ValueError(
                "scheduled payment does not cover interest; loan never amortizes"
            )

        balance -= principal_part

        extra = extra_monthly + lump_sums.pop(month, 0.0)
        extra = min(extra, balance)
        balance -= extra

        if balance <= PAYOFF_EPS:
            # Sweep the rounding crumb into this month's principal so the
            # schedule ends exactly at zero and the totals still reconcile.
            payment += balance
            principal_part += balance
            balance = 0.0

        sched.periods.append(
            Period(
                month=month,
                payment=payment,
                interest=interest,
                principal=principal_part,
                extra=extra,
                pmi=pmi_charge,
                balance=balance,
            )
        )

    return sched


def prepayment_benefit(
    principal: float,
    annual_rate: float,
    term_months: int,
    extra_monthly: float,
    pmi: Optional[PMIPolicy] = None,
) -> Dict[str, float]:
    """Interest and time saved by adding `extra_monthly` to every payment."""
    base = amortize(principal, annual_rate, term_months, pmi=pmi)
    fast = amortize(principal, annual_rate, term_months, extra_monthly=extra_monthly, pmi=pmi)
    return {
        "months_saved": base.payoff_month - fast.payoff_month,
        "interest_saved": base.total_interest - fast.total_interest,
        "pmi_saved": base.total_pmi - fast.total_pmi,
        "baseline_interest": base.total_interest,
        "baseline_payoff_month": base.payoff_month,
        "accelerated_payoff_month": fast.payoff_month,
    }
