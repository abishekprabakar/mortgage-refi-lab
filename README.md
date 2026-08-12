# mortgage-refi-lab

Mortgage math that does not cheat: amortization with extra payments and PMI, a
refinance break-even that prices the term reset honestly, and an ARM simulator
with real rate caps and payment recasting.

Pure Python, standard library only. No API keys, no market data feeds, no
network calls.

## Why another mortgage calculator

Most refinance calculators compute break-even as `closing_costs / monthly_savings`.
That answer is wrong whenever the new loan resets the clock. Dropping from a
28-year remaining term back to a fresh 30-year term lowers the payment even at
the *same* rate — the "saving" is just debt pushed into the future.

This library compares **economic cost** instead: cash paid so far, plus the
balance still owed at that moment. On that basis a term reset has to earn its
keep. `test_term_reset_is_priced_honestly` pins the difference down: a 7.25% →
7.15% refi with a fresh 30-year term lowers the monthly payment and still leaves
the borrower worse off at every point in a five-year hold.

## Install

```bash
git clone https://github.com/abishekprabakar/mortgage-refi-lab.git
cd mortgage-refi-lab
python -m pytest -q          # 28 tests, no dependencies beyond pytest
```

Rates can be given either way: `--rate 6.75` and `--rate 0.0675` both mean 6.75%.

## Amortization and prepayment

```bash
python -m mortgage_lab amortize --principal 400000 --rate 6.75 \
    --extra 300 --pmi-monthly 165 --home-value 440000 --show 6
```

```
Loan            $400,000.00 @ 6.750% for 30 yr
Payment (P&I)   $2,594.39
Extra / month   $300.00
Payoff          268 mo (22.3 yr)
Total interest  $375,154.87
Total PMI       $11,880.00
Total paid      $787,034.87

Versus paying the minimum:
  Interest saved  $158,826.39
  PMI saved       $7,590.00
  Time saved      92 mo (7.7 yr)

  Mo     Payment    Interest   Principal     Extra      PMI       Balance
  44    2,594.39    2,074.23      520.16    300.00   165.00    367,931.43
  88    2,594.39    1,844.64      749.75    300.00     0.00    326,885.87
 132    2,594.39    1,550.78    1,043.61    300.00     0.00    274,350.36
 176    2,594.39    1,174.66    1,419.73    300.00     0.00    207,108.51
 220    2,594.39      693.25    1,901.14    300.00     0.00    121,043.56
 264    2,594.39       77.08    2,517.31    300.00     0.00     10,886.31
 268    2,352.10       13.16    2,338.94      0.00     0.00          0.00
```

$300 a month knocks 7.7 years and $158k off the loan, and kills PMI 4 years
early — PMI terminates automatically at 78% LTV against the original home
value, which is what federal rules require.

## Refinance break-even

```bash
python -m mortgage_lab refi --principal 400000 --rate 7.25 --months-paid 24 \
    --new-rate 5.75 --costs 6500 --horizon 7
```

```
Current balance      $391,966.95 (336 mo left @ 7.250%)
Current payment      $2,728.71
New loan             $398,466.95 @ 5.750% for 30 yr
New payment          $2,325.34
Monthly change       $-403.36 (lower by $403.36)

Break-even           15 mo (1.2 yr)
Over a 7-yr hold:
  Keep  economic cost $581,872.49
  Refi  economic cost $550,895.05
  Advantage           $30,977.44
  NPV @ 4.000%       $27,313.10

Lifetime interest    keep $524,877.97 | refi $438,657.24
Worth refinancing at any rate below 6.858%
```

That last line is the useful one for shopping: `breakeven_rate` bisects for the
highest rate at which the deal still pays for itself over the stated hold. Here
a 150bp cut clears the bar easily, but anything above 6.86% does not.

Supported wrinkles: rolling closing costs into the loan versus paying at the
table (`--pay-costs-upfront`), cash-out (`--cash-out`), and term changes
(`--new-years 15`).

## ARM stress test

```bash
python -m mortgage_lab arm --principal 400000 --rate 5.75 --fixed-rate 6.75 \
    --margin 2.75 --index 4.25
```

```
$400,000.00 5/1 ARM @ 5.750% (margin 2.750%, caps 2/2/5)
Fixed alternative @ 6.750% -> $2,594.39/mo, $533,981.26 interest

Scenario                Max rate     Max pmt   Shock       Interest       vs fixed
index flat                 7.00%    2,622.50   1.12x     526,806.09      -7,175.17
index +2pt over 5y         9.00%    3,106.08   1.33x     668,240.46    +134,259.20
index +4pt over 5y        10.75%    3,545.13   1.52x     791,673.16    +257,691.90
index -1.5pt over 5y       5.75%    2,334.29   1.00x     423,626.67    -110,354.59
random walk               10.75%    3,123.56   1.34x     558,868.14     +24,886.88
```

Even with the index perfectly flat, the ARM's payment climbs 12% at first
adjustment — because the fully-indexed rate (index + 2.75% margin = 7.00%) is
already above the 5.75% teaser. The teaser was never the real price of the loan.
Under a 4-point index rise the payment shocks to 1.52x and the lifetime interest
runs $258k above the fixed alternative.

Caps are enforced as quoted: `2/2/5` limits the first adjustment to 2 points,
each later adjustment to 2 points, and the rate to 5 points over the teaser for
the life of the loan. At every adjustment the payment recasts to fully amortize
the remaining balance over the remaining term.

## Library use

```python
from mortgage_lab import CurrentLoan, RefinanceOffer, analyze, breakeven_rate

current = CurrentLoan(original_principal=400_000, annual_rate=0.0725,
                      term_months=360, months_paid=24)
offer = RefinanceOffer(annual_rate=0.0575, term_months=360, closing_costs=6_500)

result = analyze(current, offer, horizon_months=84, discount_rate=0.04)
print(result.break_even_month, result.npv_savings)
print(breakeven_rate(current, 360, closing_costs=6_500, horizon_months=84))
```

```python
from mortgage_lab import amortize, PMIPolicy

pmi = PMIPolicy(monthly_cost=165, home_value=440_000, drop_ltv=0.78)
sched = amortize(400_000, 0.0675, 360, extra_monthly=300,
                 lump_sums={13: 20_000}, pmi=pmi)
sched.payoff_month, sched.total_interest, sched.economic_cost(60)
```

## Layout

| File | What it holds |
| --- | --- |
| `mortgage_lab/amortization.py` | Payment formula, closed-form balance, month-by-month schedule, extra payments, lump sums, PMI drop-off |
| `mortgage_lab/refinance.py` | Current-loan state, offer terms, economic-cost break-even, NPV, break-even rate solver |
| `mortgage_lab/arm.py` | Rate caps, index paths (flat / ramp / seeded random walk), recasting simulator, ARM-vs-fixed comparison |
| `mortgage_lab/cli.py` | `amortize`, `refi`, and `arm` subcommands |
| `tests/` | 28 tests covering textbook payment values, schedule reconciliation, PMI termination, cap clamping, and the term-reset trap |

## Notes and limitations

- Interest accrues monthly on the outstanding balance. Actual servicers use
  daily accrual on some products, which moves totals by a few dollars.
- Taxes, insurance, and HOA are excluded — every figure is principal, interest,
  and PMI only.
- Payments are assumed to land on time; no late fees, forbearance, or negative
  amortization products.
- The random-walk index is a seeded Gaussian walk for scenario shaping, not a
  calibrated rate model. Do not read it as a forecast.

## License

MIT — see [LICENSE](LICENSE).
