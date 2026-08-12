import pytest

from mortgage_lab.amortization import (
    PMIPolicy,
    amortize,
    monthly_payment,
    prepayment_benefit,
    remaining_balance,
)


def test_payment_matches_textbook_value():
    # $200,000 at 6% for 30 years is the canonical $1,199.10 payment.
    pmt = monthly_payment(200_000, 0.06, 360)
    assert pmt == pytest.approx(1199.10, abs=0.01)


def test_zero_rate_is_straight_line():
    assert monthly_payment(120_000, 0.0, 120) == pytest.approx(1000.0)
    sched = amortize(120_000, 0.0, 120)
    assert sched.total_interest == pytest.approx(0.0)
    assert sched.payoff_month == 120


def test_schedule_fully_amortizes():
    sched = amortize(350_000, 0.0625, 360)
    assert sched.payoff_month == 360
    assert sched.periods[-1].balance == pytest.approx(0.0, abs=1e-6)
    assert sched.total_principal == pytest.approx(350_000, abs=0.01)


def test_totals_reconcile():
    sched = amortize(250_000, 0.055, 180)
    assert sched.total_paid == pytest.approx(
        sched.total_interest + sched.total_principal + sched.total_pmi, abs=0.01
    )


def test_closed_form_balance_matches_schedule():
    sched = amortize(300_000, 0.07, 360)
    for m in (1, 12, 60, 200, 359):
        assert remaining_balance(300_000, 0.07, 360, m) == pytest.approx(
            sched.periods[m - 1].balance, abs=0.01
        )


def test_interest_falls_and_principal_rises():
    sched = amortize(300_000, 0.07, 360)
    interests = [p.interest for p in sched.periods]
    principals = [p.principal for p in sched.periods]
    assert interests == sorted(interests, reverse=True)
    assert principals == sorted(principals)


def test_extra_payment_shortens_and_saves():
    base = amortize(400_000, 0.0675, 360)
    fast = amortize(400_000, 0.0675, 360, extra_monthly=300)
    assert fast.payoff_month < base.payoff_month
    assert fast.total_interest < base.total_interest
    # Principal repaid is identical; only the interest differs.
    assert fast.total_principal == pytest.approx(base.total_principal, abs=0.01)


def test_lump_sum_reduces_balance_immediately():
    plain = amortize(300_000, 0.06, 360)
    lump = amortize(300_000, 0.06, 360, lump_sums={13: 25_000})
    assert lump.periods[12].balance == pytest.approx(plain.periods[12].balance - 25_000, abs=0.01)
    assert lump.payoff_month < plain.payoff_month


def test_final_payment_never_overshoots():
    sched = amortize(180_000, 0.045, 240, extra_monthly=1_000)
    last = sched.periods[-1]
    assert last.balance == 0.0
    assert last.payment + last.extra <= sched.scheduled_payment + 1_000 + 1e-6


def test_pmi_drops_off_at_threshold():
    pmi = PMIPolicy(monthly_cost=180.0, home_value=400_000, drop_ltv=0.78)
    sched = amortize(380_000, 0.065, 360, pmi=pmi)
    charged = [p for p in sched.periods if p.pmi > 0]
    assert charged, "PMI should apply at 95% LTV"
    last_charged = charged[-1]
    # The month after the last charge must sit at or below the drop threshold.
    after = sched.periods[last_charged.month]
    assert after.balance / 400_000 <= 0.78
    assert all(p.pmi == 0 for p in sched.periods[last_charged.month:])


def test_prepayment_benefit_summary():
    b = prepayment_benefit(400_000, 0.0675, 360, 300)
    assert b["months_saved"] > 60
    assert b["interest_saved"] > 100_000
    assert b["accelerated_payoff_month"] + b["months_saved"] == b["baseline_payoff_month"]


def test_economic_cost_accounts_for_remaining_balance():
    sched = amortize(300_000, 0.06, 360)
    # At month zero nothing has been paid and the whole balance is owed.
    assert sched.economic_cost(0) == pytest.approx(300_000)
    # Economic cost only ever rises, since interest accrues.
    assert sched.economic_cost(120) > sched.economic_cost(12)


def test_invalid_inputs_rejected():
    with pytest.raises(ValueError):
        monthly_payment(100_000, 0.05, 0)
    with pytest.raises(ValueError):
        monthly_payment(-1, 0.05, 360)
    with pytest.raises(ValueError):
        amortize(100_000, 0.05, 360, extra_monthly=-50)
