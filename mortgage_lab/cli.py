"""Command line interface: `python -m mortgage_lab <command>`."""

from __future__ import annotations

import argparse
import sys
from typing import List, Optional

from .amortization import PMIPolicy, amortize, prepayment_benefit
from .arm import ARMTerms, RateCaps, compare_to_fixed, flat_index, ramp_index
from .arm import random_walk_index, simulate
from .refinance import CurrentLoan, RefinanceOffer, analyze, breakeven_rate


def money(x: float) -> str:
    return f"${x:,.2f}"


def pct(x: float) -> str:
    return f"{x * 100:.3f}%"


def months(n: Optional[int]) -> str:
    if n is None:
        return "never"
    return f"{n} mo ({n / 12:.1f} yr)"


def _rate(value: str) -> float:
    """Accept either 0.0625 or 6.25 for a rate."""
    r = float(value)
    return r / 100.0 if r > 1.0 else r


def _pmi(args) -> Optional[PMIPolicy]:
    if args.pmi_monthly and args.home_value:
        return PMIPolicy(
            monthly_cost=args.pmi_monthly,
            home_value=args.home_value,
            drop_ltv=args.pmi_drop_ltv,
        )
    return None


def cmd_amortize(args) -> int:
    pmi = _pmi(args)
    term = args.years * 12
    sched = amortize(
        args.principal,
        args.rate,
        term,
        extra_monthly=args.extra,
        pmi=pmi,
    )

    print(f"Loan            {money(args.principal)} @ {pct(args.rate)} for {args.years} yr")
    print(f"Payment (P&I)   {money(sched.scheduled_payment)}")
    if args.extra:
        print(f"Extra / month   {money(args.extra)}")
    print(f"Payoff          {months(sched.payoff_month)}")
    print(f"Total interest  {money(sched.total_interest)}")
    if pmi:
        print(f"Total PMI       {money(sched.total_pmi)}")
    print(f"Total paid      {money(sched.total_paid)}")

    if args.extra:
        b = prepayment_benefit(args.principal, args.rate, term, args.extra, pmi=pmi)
        print()
        print("Versus paying the minimum:")
        print(f"  Interest saved  {money(b['interest_saved'])}")
        if pmi:
            print(f"  PMI saved       {money(b['pmi_saved'])}")
        print(f"  Time saved      {months(int(b['months_saved']))}")

    if args.show > 0:
        print()
        print(f"{'Mo':>4} {'Payment':>11} {'Interest':>11} {'Principal':>11} "
              f"{'Extra':>9} {'PMI':>8} {'Balance':>13}")
        step = max(1, sched.payoff_month // args.show)
        rows = [p for p in sched.periods if p.month % step == 0 or p.month == sched.payoff_month]
        for p in rows[: args.show + 1]:
            print(f"{p.month:>4} {p.payment:>11,.2f} {p.interest:>11,.2f} "
                  f"{p.principal:>11,.2f} {p.extra:>9,.2f} {p.pmi:>8,.2f} {p.balance:>13,.2f}")
    return 0


def cmd_refi(args) -> int:
    current = CurrentLoan(
        original_principal=args.principal,
        annual_rate=args.rate,
        term_months=args.years * 12,
        months_paid=args.months_paid,
    )
    offer = RefinanceOffer(
        annual_rate=args.new_rate,
        term_months=args.new_years * 12,
        closing_costs=args.costs,
        roll_costs_into_loan=not args.pay_costs_upfront,
        cash_out=args.cash_out,
    )
    res = analyze(current, offer, horizon_months=args.horizon * 12, discount_rate=args.discount)

    print(f"Current balance      {money(res.payoff_balance)} "
          f"({current.remaining_months} mo left @ {pct(current.annual_rate)})")
    print(f"Current payment      {money(res.current_payment)}")
    print(f"New loan             {money(res.new_principal)} @ {pct(offer.annual_rate)} "
          f"for {args.new_years} yr")
    print(f"New payment          {money(res.new_payment)}")
    print(f"Monthly change       {money(-res.monthly_savings)} "
          f"({'lower' if res.monthly_savings > 0 else 'higher'} by "
          f"{money(abs(res.monthly_savings))})")
    if res.upfront_cash:
        print(f"Cash at closing      {money(res.upfront_cash)}")
    print()
    print(f"Break-even           {months(res.break_even_month)}")
    print(f"Over a {args.horizon}-yr hold:")
    print(f"  Keep  economic cost {money(res.keep_cost_at_horizon)}")
    print(f"  Refi  economic cost {money(res.refi_cost_at_horizon)}")
    print(f"  Advantage           {money(res.savings_at_horizon)}")
    print(f"  NPV @ {pct(args.discount)}       {money(res.npv_savings)}")
    print()
    print(f"Lifetime interest    keep {money(res.lifetime_interest_keep)} | "
          f"refi {money(res.lifetime_interest_refi)}")

    be = breakeven_rate(
        current,
        offer.term_months,
        args.costs,
        horizon_months=args.horizon * 12,
        roll_costs_into_loan=not args.pay_costs_upfront,
    )
    if be == be:  # not NaN
        print(f"Worth refinancing at any rate below {pct(be)}")
    else:
        print("No rate makes these closing costs pay back within the horizon.")
    return 0


def cmd_arm(args) -> int:
    caps = RateCaps(initial=args.cap_initial, periodic=args.cap_periodic,
                    lifetime=args.cap_lifetime)
    terms = ARMTerms(
        initial_rate=args.rate,
        margin=args.margin,
        fixed_period_months=args.fixed_years * 12,
        term_months=args.years * 12,
        caps=caps,
    )
    scenarios = [
        ("index flat", flat_index(args.index)),
        ("index +2pt over 5y", ramp_index(args.index, args.index + 0.02, 60)),
        ("index +4pt over 5y", ramp_index(args.index, args.index + 0.04, 60)),
        ("index -1.5pt over 5y", ramp_index(args.index, max(0.0, args.index - 0.015), 60)),
        ("random walk", random_walk_index(args.index, seed=args.seed)),
    ]
    rows = compare_to_fixed(args.principal, terms, args.fixed_rate, scenarios)

    print(f"{money(args.principal)} {args.fixed_years}/1 ARM @ {pct(args.rate)} "
          f"(margin {pct(args.margin)}, caps "
          f"{args.cap_initial * 100:.0f}/{args.cap_periodic * 100:.0f}/"
          f"{args.cap_lifetime * 100:.0f})")
    print(f"Fixed alternative @ {pct(args.fixed_rate)} -> "
          f"{money(rows[0]['fixed_payment'])}/mo, "
          f"{money(rows[0]['fixed_total_interest'])} interest")
    print()
    print(f"{'Scenario':<22} {'Max rate':>9} {'Max pmt':>11} {'Shock':>7} "
          f"{'Interest':>14} {'vs fixed':>14}")
    for r in rows:
        print(f"{r['scenario']:<22} {r['arm_max_rate'] * 100:>8.2f}% "
              f"{r['arm_max_payment']:>11,.2f} {r['payment_shock']:>6.2f}x "
              f"{r['arm_total_interest']:>14,.2f} {r['interest_delta']:>+14,.2f}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="mortgage_lab",
        description="Mortgage amortization, refinance break-even, and ARM stress tests.",
    )
    sub = p.add_subparsers(dest="command", required=True)

    a = sub.add_parser("amortize", help="amortization schedule and prepayment benefit")
    a.add_argument("--principal", type=float, default=400_000)
    a.add_argument("--rate", type=_rate, default=0.0675)
    a.add_argument("--years", type=int, default=30)
    a.add_argument("--extra", type=float, default=0.0, help="extra principal per month")
    a.add_argument("--pmi-monthly", type=float, default=0.0)
    a.add_argument("--home-value", type=float, default=0.0)
    a.add_argument("--pmi-drop-ltv", type=float, default=0.78)
    a.add_argument("--show", type=int, default=0, help="print N sampled rows")
    a.set_defaults(func=cmd_amortize)

    r = sub.add_parser("refi", help="refinance break-even analysis")
    r.add_argument("--principal", type=float, default=400_000, help="ORIGINAL loan amount")
    r.add_argument("--rate", type=_rate, default=0.0725)
    r.add_argument("--years", type=int, default=30)
    r.add_argument("--months-paid", type=int, default=24)
    r.add_argument("--new-rate", type=_rate, default=0.0575)
    r.add_argument("--new-years", type=int, default=30)
    r.add_argument("--costs", type=float, default=6_500)
    r.add_argument("--pay-costs-upfront", action="store_true")
    r.add_argument("--cash-out", type=float, default=0.0)
    r.add_argument("--horizon", type=int, default=7, help="expected years in the home")
    r.add_argument("--discount", type=_rate, default=0.04)
    r.set_defaults(func=cmd_refi)

    m = sub.add_parser("arm", help="ARM vs fixed across rate scenarios")
    m.add_argument("--principal", type=float, default=400_000)
    m.add_argument("--rate", type=_rate, default=0.0575, help="ARM teaser rate")
    m.add_argument("--fixed-rate", type=_rate, default=0.0675)
    m.add_argument("--margin", type=_rate, default=0.0275)
    m.add_argument("--index", type=_rate, default=0.0425)
    m.add_argument("--fixed-years", type=int, default=5)
    m.add_argument("--years", type=int, default=30)
    m.add_argument("--cap-initial", type=_rate, default=0.02)
    m.add_argument("--cap-periodic", type=_rate, default=0.02)
    m.add_argument("--cap-lifetime", type=_rate, default=0.05)
    m.add_argument("--seed", type=int, default=7)
    m.set_defaults(func=cmd_arm)

    return p


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
