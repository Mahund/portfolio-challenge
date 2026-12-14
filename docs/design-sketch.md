# Design sketch (interface + tests)

Rough on purpose, written before any code. Names and types can change, the intent of each piece shouldn't.

## Interface

```
SHARE_STEP = 0.000001 (Decimal)   # 1 step * price stays under a cent up to ~$10k per share

Stock(ticker, price)
  current_price() -> price
  checks: ticker not empty, price Decimal > 0

Position(stock, shares)        # shares can be 0 = stock we want but don't have yet
  checks: shares Decimal >= 0

Order(side BUY/SELL, ticker, shares, amount)   # amount = shares * price

RebalancePlan(orders, leftover_cash)
  orders: sells first then buys, by ticker
  leftover_cash = sells + cash - buys, always >= 0

Portfolio(positions, allocation)   # allocation = {ticker: weight}
  checks: no duplicate tickers, allocation not empty,
          weights >= 0 and sum exactly 1,
          every allocation ticker has a position
  total_value()
  rebalance(cash=0) -> RebalancePlan
    checks cash is Decimal and value + cash >= 0

shares_to_trade(amount, price, side, held)   # name not final
  divmod by price * STEP
  buy -> round down, sell -> round up but max = held
```

Everything frozen. floats -> TypeError, other bad input -> ValueError.

## Tests

building stuff
- price <= 0 rejected
- floats rejected (price, shares, weights, cash)
- negative shares rejected
- duplicate tickers rejected
- weights must sum exactly 1 (0.3334/0.3333/0.3333 ok, 0.3333 x3 not)
- negative weight rejected even if sum is 1
- allocation ticker without a position rejected
- empty allocation rejected

rebalance
- the example from the statement: 10 META @100, 0 AAPL @200, 40/60 -> sell 6 META, buy 3 AAPL
- already balanced -> no orders, leftover 0
- held but not allocated -> sell all of it, exact shares
- allocated with 0 shares -> buy
- sells before buys, alphabetical
- rebalance doesn't change the portfolio
- no value and no cash -> no orders

cash
- deposit gets invested by the allocation (also into an empty portfolio)
- withdrawal gets covered by selling
- withdraw exactly the total -> sell everything
- withdraw more than the total -> error before computing anything

rounding
- invariant holds on a few fractional cases: 0 <= leftover <= n_orders * STEP * max price
- shares_to_trade: buy rounds down, sell rounds up, never sells more than held
- an order that rounds to 0 shares is dropped
- adversarial "correct": 31 digit budget at $3 -> 0.666666
- adversarial "error": too many digits through rebalance() -> raises, no orders

## Open questions
1. Wrap decimal.Inexact in a ValueError with a clear message?
2. ~24 tests feels like a lot for "about an hour". Merge some with parametrize?