import pytest

from mortgage_lab.amortization import monthly_payment
from mortgage_lab.arm import (
    ARMTerms,
    RateCaps,
    apply_caps,
    compare_to_fixed,
    flat_index,
    ramp_index,
    random_walk_index,
    simulate,
)
from mortgage_lab.refinance import CurrentLoan, RefinanceOffer, analyze, breakeven_rate


def make_current(rate=0.0725, months_paid=24):
    return CurrentLoan(
        original_principal=400_000, annual_rate=rate, term_months=360, months_paid=months_paid
    )


def test_current_loan_balance_and_term():
    cur = make_current()
    assert cur.remaining_months == 336
    assert 385_000 < cur.balance < 400_000
    sched = cur.schedule()
    assert sched.payoff_month == 336
    # Payment on the remaining balance/term equals the original payment.
    assert sched.scheduled_payment == pytest.approx(
        monthly_payment(400_000, 0.0725, 360), abs=0.01
    )


def test_rate_cut_lowers_payment_and_breaks_even():
    cur = make_current()
    offer = RefinanceOffer(annual_rate=0.0550, term_months=360, closing_costs=6_500)
    res = analyze(cur, offer, horizon_months=84)
    assert res.monthly_savings > 0
    assert res.break_even_month is not None
    assert 0 < res.break_even_month < 84
    assert res.savings_at_horizon > 0
    assert res.npv_savings > 0


def test_worse_rate_never_breaks_even():
    cur = make_current()
    offer = RefinanceOffer(annual_rate=0.0850, term_months=360, closing_costs=6_500)
    res = analyze(cur, offer, horizon_months=84)
    assert res.monthly_savings < 0
    assert res.savings_at_horizon < 0
    assert res.npv_savings < 0


def test_term_reset_is_priced_honestly():
    """A tiny rate cut plus a full term reset lowers the payment but is not
    automatically a win once the larger remaining balance is counted."""
    cur = make_current()
    offer = RefinanceOffer(annual_rate=0.0715, term_months=360, closing_costs=6_500)
    res = analyze(cur, offer, horizon_months=60)
    assert res.monthly_savings > 0  # payment drops
    assert res.savings_at_horizon < 0  # economic cost still rises


def test_rolling_costs_versus_paying_upfront():
    cur = make_current()
    rolled = analyze(
        cur, RefinanceOffer(0.055, 360, closing_costs=6_500, roll_costs_into_loan=True), 84
    )
    upfront = analyze(
        cur, RefinanceOffer(0.055, 360, closing_costs=6_500, roll_costs_into_loan=False), 84
    )
    assert rolled.new_principal > upfront.new_principal
    assert rolled.new_payment > upfront.new_payment
    assert upfront.upfront_cash == 6_500
    assert rolled.upfront_cash == 0


def test_cash_out_increases_principal_and_payment():
    cur = make_current()
    plain = analyze(cur, RefinanceOffer(0.06, 360, closing_costs=5_000), 84)
    cashed = analyze(cur, RefinanceOffer(0.06, 360, closing_costs=5_000, cash_out=50_000), 84)
    assert cashed.new_principal == pytest.approx(plain.new_principal + 50_000, abs=0.01)
    assert cashed.new_payment > plain.new_payment


def test_breakeven_rate_is_a_real_threshold():
    cur = make_current()
    be = breakeven_rate(cur, 360, closing_costs=6_500, horizon_months=84)
    assert 0.0 < be < cur.annual_rate
    just_below = analyze(cur, RefinanceOffer(be - 0.0005, 360, 6_500), 84)
    just_above = analyze(cur, RefinanceOffer(be + 0.0005, 360, 6_500), 84)
    assert just_below.savings_at_horizon > 0
    assert just_above.savings_at_horizon < 0


def test_shorter_term_costs_more_monthly_but_less_overall():
    cur = make_current()
    res = analyze(cur, RefinanceOffer(0.0525, 180, closing_costs=6_500), 180)
    assert res.new_payment > res.current_payment
    assert res.lifetime_interest_refi < res.lifetime_interest_keep


def test_caps_clamp_the_fully_indexed_rate():
    terms = ARMTerms(initial_rate=0.05, margin=0.0275, caps=RateCaps(0.02, 0.02, 0.05))
    # First adjustment cannot exceed +2 points even if the index spikes.
    assert apply_caps(terms, 0.05, 0.20, True) == pytest.approx(0.07)
    # Lifetime cap binds at initial + 5.
    assert apply_caps(terms, 0.09, 0.20, False) == pytest.approx(0.10)
    # Downward moves are capped too.
    assert apply_caps(terms, 0.07, 0.00, False) == pytest.approx(0.05)


def test_arm_holds_teaser_rate_through_fixed_period():
    terms = ARMTerms(initial_rate=0.0575, margin=0.0275, fixed_period_months=60)
    sched = simulate(400_000, terms, flat_index(0.06))
    assert all(r == pytest.approx(0.0575) for r in sched.rates[:60])
    assert sched.rates[60] > 0.0575  # month 61 adjusts upward
    assert len(set(sched.rates[60:72])) == 1  # then holds for a year


def test_arm_matches_fixed_when_index_reproduces_teaser():
    """With margin + index equal to the teaser, the ARM never moves and its
    interest matches a fixed loan at the same rate."""
    from mortgage_lab.amortization import amortize

    terms = ARMTerms(initial_rate=0.06, margin=0.02, fixed_period_months=60)
    arm = simulate(300_000, terms, flat_index(0.04))
    fixed = amortize(300_000, 0.06, 360)
    assert arm.total_interest == pytest.approx(fixed.total_interest, rel=1e-9)
    assert arm.payment_shock == pytest.approx(1.0, abs=1e-9)


def test_arm_never_exceeds_lifetime_cap():
    terms = ARMTerms(initial_rate=0.0575, margin=0.03, caps=RateCaps(0.02, 0.02, 0.05))
    sched = simulate(400_000, terms, ramp_index(0.04, 0.15, 60))
    assert sched.max_rate <= 0.0575 + 0.05 + 1e-12
    assert sched.payment_shock > 1.2  # a real payment shock, not a rounding artifact


def test_arm_fully_amortizes_after_recasts():
    terms = ARMTerms(initial_rate=0.0575, margin=0.0275)
    sched = simulate(400_000, terms, ramp_index(0.04, 0.07, 120))
    assert sched.payoff_month == 360
    assert sched.periods[-1].balance == pytest.approx(0.0, abs=1e-6)


def test_random_walk_is_seed_stable():
    a = random_walk_index(0.0425, seed=11)
    b = random_walk_index(0.0425, seed=11)
    assert [a(m) for m in (12, 60, 120)] == [b(m) for m in (12, 60, 120)]
    # Memoization must not depend on lookup order.
    c = random_walk_index(0.0425, seed=11)
    assert c(120) == pytest.approx(a(120))


def test_compare_to_fixed_reports_every_scenario():
    terms = ARMTerms(initial_rate=0.0575, margin=0.0275)
    rows = compare_to_fixed(
        400_000,
        terms,
        0.0675,
        [("flat", flat_index(0.0425)), ("rising", ramp_index(0.0425, 0.0825, 60))],
    )
    assert [r["scenario"] for r in rows] == ["flat", "rising"]
    assert rows[0]["interest_delta"] < rows[1]["interest_delta"]
    for r in rows:
        assert r["fixed_payment"] == pytest.approx(monthly_payment(400_000, 0.0675, 360))
