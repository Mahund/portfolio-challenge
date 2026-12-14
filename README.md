# Portfolio rebalance

A `Portfolio` holds stocks and a target allocation (for example 40% META, 60% AAPL).
`rebalance()` returns the orders that bring it back to that allocation at current prices.

```python
from decimal import Decimal

from portfolio import Portfolio, Position, Stock

portfolio = Portfolio(
    positions=[
        Position(Stock("META", Decimal("100")), Decimal("10")),
        Position(Stock("AAPL", Decimal("200")), Decimal("0")),
    ],
    allocation={"META": Decimal("0.4"), "AAPL": Decimal("0.6")},
)
print(portfolio.rebalance())
```

```
SELL 6.000000 META ($600.00)
BUY 3.000000 AAPL ($600.00)
leftover cash: $0.00
```

`rebalance(cash=...)` also handles a deposit (`> 0`) or a withdrawal (`< 0`) in the same step.

Run it: `uv sync`, then `uv run pytest` (the tests) and `uv run ruff check .`.
Everything is in [`portfolio.py`](portfolio.py) and [`tests/test_portfolio.py`](tests/test_portfolio.py).

Time spent: 67 minutes (most of it on design, before writing code).

## How it works

Money first, shares second. Total value = Σ shares × price. Each stock's target is
(total + cash) × weight, and the gap between target and current value becomes a buy or a
sell. The math is exact; the only rounding is turning each gap into shares.

The interface and test plan were written before any code: [`docs/design-sketch.md`](docs/design-sketch.md).

## Assumptions

- The statement says the portfolio holds "a collection of Stocks", but rebalancing needs
  quantities, so it holds positions (stock + shares).
- `current_price()` takes no arguments and returns the last price. Prices are read only
  through it, and once per `rebalance()`, so a live price feed could replace it.
- The allocation is ticker → weight. Every allocated ticker needs a position (0 shares
  is fine), so each ticker has exactly one price.
- A held stock that isn't in the allocation has a target of 0 and is sold completely.
- Fractional shares are allowed, like in an app where you "invest $X". Orders use steps
  of 0.000001 shares.
- Tickers are compared exactly: `"meta"` is not `"META"`.

## Decisions

- Decimal only. Floats are rejected (`Decimal(0.1)` isn't 0.1); ints are converted because they're exact.
- Weights add up to exactly 1, with no tolerance, because the leftover-cash proof below depends on it. Thirds are written as 0.3334 / 0.3333 / 0.3333.
- Validation happens in the constructors and the objects are frozen, so an invalid portfolio can't exist and `rebalance()` never re-checks.
- `rebalance()` returns orders and doesn't change the portfolio, so you see the plan before anything runs.
- `cash` is a parameter, not a stored balance. Deposits and withdrawals use the same formula, and a withdrawal above the portfolio value fails before any order is built.
- Sells come first, then buys, each group in ticker order. The sells fund the buys, and the output is deterministic.
- Amounts are stored exact; cents only appear when printing.

## Rounding and the leftover-cash guarantee

Buys round down and sells round up, never past the shares held. A 0% target sells
exactly what's held, so nothing is left behind. Then `leftover = sells + cash − buys ≥ 0`, always:

- With exact math, Σ(target − current) = cash, because the weights add up to exactly 1.
- Rounding only makes sells bigger and buys smaller, so leftover can only go up from 0.
  That holds for withdrawals too: a sell that rounds up raises a bit more than needed.
- Each order is off by less than one step × its price, so leftover ≤ orders × 0.000001 × highest price.

Why `divmod` and an `Inexact` trap: Python's Decimal quietly rounds every operation to
28 digits. `amount / price` can round a quotient just below a step up to the step, and a
"round down" buy then spends more than it has. `divmod` gives whole steps plus an exact
remainder, and the trap makes any other rounding raise. So the result is either correct
or an explicit error, and there's a test for each case.

## Next steps

- Invest a deposit only into underweight stocks, so nothing is sold. That avoids fees and,
  more importantly, taxes: every sale makes a gain real.
- Fees, taxes, drift bands (rebalance only past ±X%), minimum order sizes.
- Whole shares only, which leaves uninvested cash and needs a different algorithm.
- A property-based test (hypothesis) of the leftover invariant.
- A live price feed behind `current_price()`.

## How I used AI

I usually delegate to multiple agents, but given the time and scope of this task I focused on understanding it well, defining the main calls and the non-negotiables, and then iterating
with the agent on plan review, implementation and code review.

The most relevant part for me was finding out how well I understood the logic of the investment domain, the trade-offs, and where the value really lives in a financial product.

The conversation is in [`docs/llm-conversations/`](docs/llm-conversations/).
I used Claude Code with a few general-purpose skills; its local config (`CLAUDE.md`, `docs/agents/`) isn't part of the submission.
