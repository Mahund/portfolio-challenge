from decimal import Decimal as D
from decimal import localcontext

import pytest

from portfolio import (
    SHARE_STEP,
    Order,
    Portfolio,
    Position,
    Side,
    Stock,
    shares_to_buy,
    shares_to_sell,
)


def position(ticker: str, price: str, shares: str) -> Position:
    return Position(Stock(ticker, D(price)), D(shares))


def portfolio(rows: list[tuple[str, str, str]], allocation: dict[str, str]) -> Portfolio:
    """rows are (ticker, price, shares); allocation is ticker -> weight."""
    return Portfolio(
        [position(*row) for row in rows], {ticker: D(w) for ticker, w in allocation.items()}
    )


# --- Construction ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("build", "message"),
    [
        pytest.param(lambda: Stock("", D("1")), "ticker must not be empty", id="empty ticker"),
        pytest.param(lambda: Stock("META", D("0")), "must be > 0", id="zero price"),
        pytest.param(lambda: Stock("META", D("-1")), "must be > 0", id="negative price"),
        pytest.param(
            lambda: Stock("META", D("Infinity")), "must be a finite number", id="infinite price"
        ),
        pytest.param(
            lambda: position("META", "100", "-1"),
            "must be >= 0 \\(no shorting\\)",
            id="negative shares",
        ),
        pytest.param(
            lambda: Portfolio(
                [position("META", "100", "1"), position("META", "200", "1")], {"META": D("1")}
            ),
            "duplicate tickers",
            id="duplicate tickers",
        ),
        pytest.param(
            lambda: Portfolio(
                [position("A", "1", "1"), position("B", "1", "1"), position("C", "1", "1")],
                {"A": D("0.3333"), "B": D("0.3333"), "C": D("0.3333")},
            ),
            "must add up to exactly 1",
            id="weights add up to 0.9999",
        ),
        pytest.param(
            lambda: Portfolio(
                [position("A", "1", "1"), position("B", "1", "1")],
                {"A": D("1.5"), "B": D("-0.5")},
            ),
            "weight of B must be >= 0",
            id="negative weight even though the sum is 1",
        ),
        pytest.param(
            lambda: Portfolio([position("META", "100", "1")], {"META": D("0.4"), "AAPL": D("0.6")}),
            "without a position",
            id="allocated ticker without a position",
        ),
        pytest.param(
            lambda: Portfolio([position("META", "100", "1")], {}),
            "allocation must not be empty",
            id="empty allocation",
        ),
    ],
)
def test_rejects_invalid_construction(build, message):
    with pytest.raises(ValueError, match=message):
        build()


@pytest.mark.parametrize(
    "build",
    [
        pytest.param(lambda: Stock("META", 100.0), id="price"),
        pytest.param(lambda: Position(Stock("META", D("100")), 1.5), id="shares"),
        pytest.param(lambda: Portfolio([position("META", "100", "1")], {"META": 1.0}), id="weight"),
        pytest.param(
            lambda: Portfolio([position("META", "100", "1")], {"META": D("1")}).rebalance(cash=1.0),
            id="cash",
        ),
    ],
)
def test_rejects_floats(build):
    with pytest.raises(TypeError, match="must be a Decimal"):
        build()


def test_accepts_ints_as_exact_decimals():
    portfolio = Portfolio([Position(Stock("META", 100), 10)], {"META": 1})

    (meta,) = portfolio.positions
    assert meta.stock.current_price() == D("100") and isinstance(meta.stock.price, D)
    assert meta.shares == D("10") and isinstance(meta.shares, D)
    assert portfolio.allocation["META"] == D("1") and isinstance(portfolio.allocation["META"], D)


def test_accepts_thirds_written_out():
    Portfolio(
        [position("A", "1", "1"), position("B", "1", "1"), position("C", "1", "1")],
        {"A": D("0.3334"), "B": D("0.3333"), "C": D("0.3333")},
    )


# --- Share rounding -------------------------------------------------------------


@pytest.mark.parametrize(
    ("amount", "price", "expected"),
    [
        pytest.param("600", "200", "3", id="exact amount stays exact"),
        pytest.param("2", "3", "0.666666", id="rounds down"),
    ],
)
def test_shares_to_buy(amount, price, expected):
    assert shares_to_buy(D(amount), D(price)) == D(expected)


@pytest.mark.parametrize(
    ("amount", "price", "held", "expected"),
    [
        pytest.param("600", "100", "10", "6", id="exact amount stays exact"),
        pytest.param("2", "3", "10", "0.666667", id="rounds up"),
        pytest.param("2", "3", "0.6666665", "0.6666665", id="never more than held"),
    ],
)
def test_shares_to_sell(amount, price, held, expected):
    assert shares_to_sell(D(amount), D(price), D(held)) == D(expected)


def test_adversarial_correct():
    # A budget a hair below the cost of 0.666667 shares at $3. It has 31 digits,
    # so `budget / price` at the default 28 digits rounds up to exactly 0.666667
    # and a naive round-down buy would overspend by 1e-30.
    with localcontext() as ctx:
        ctx.prec = 100
        budget = D("2.000001") - D("1e-30")

    shares = shares_to_buy(budget, D("3"))

    assert shares == D("0.666666")


# --- Rebalance ------------------------------------------------------------------


def test_statement_example():
    # 10 META at $100 and 0 AAPL at $200 is $1,000. 40/60 means $400 / $600.
    meta_aapl = portfolio(
        [("META", "100", "10"), ("AAPL", "200", "0")], {"META": "0.4", "AAPL": "0.6"}
    )

    plan = meta_aapl.rebalance()

    assert plan.orders == (
        Order(Side.SELL, "META", D("6"), D("600")),
        Order(Side.BUY, "AAPL", D("3"), D("600")),
    )
    assert plan.leftover_cash == 0


def test_rebalance_does_not_change_portfolio():
    rows = [("META", "100", "10"), ("AAPL", "200", "0")]
    allocation = {"META": "0.4", "AAPL": "0.6"}
    rebalanced = portfolio(rows, allocation)

    rebalanced.rebalance()

    assert rebalanced == portfolio(rows, allocation)


def test_sells_unallocated_completely():
    # X isn't in the allocation and its holding isn't a whole number of steps.
    with_unallocated = portfolio([("X", "3", "1.2345678"), ("A", "1", "0")], {"A": "1"})

    plan = with_unallocated.rebalance()

    sells = [order for order in plan.orders if order.ticker == "X"]
    assert sells == [Order(Side.SELL, "X", D("1.2345678"), D("3.7037034"))]


def test_orders_sells_first_then_alphabetical():
    # $20 in total, $5 target each: B and D sell $5, A and C buy $5.
    mixed = portfolio(
        [("D", "1", "10"), ("C", "1", "0"), ("B", "1", "10"), ("A", "1", "0")],
        {"A": "0.25", "B": "0.25", "C": "0.25", "D": "0.25"},
    )

    plan = mixed.rebalance()

    assert [(order.side, order.ticker) for order in plan.orders] == [
        (Side.SELL, "B"),
        (Side.SELL, "D"),
        (Side.BUY, "A"),
        (Side.BUY, "C"),
    ]


@pytest.mark.parametrize(
    "unchanged",
    [
        pytest.param(
            portfolio([("META", "100", "4"), ("AAPL", "200", "3")], {"META": "0.4", "AAPL": "0.6"}),
            id="already balanced",
        ),
        pytest.param(portfolio([("META", "100", "0")], {"META": "1"}), id="nothing held"),
    ],
)
def test_no_orders(unchanged):
    plan = unchanged.rebalance()

    assert plan.orders == ()
    assert plan.leftover_cash == 0


def test_drops_zero_orders():
    # $1 in total, $0.50 target each. B is short by $0.0000004, less than one
    # step ($0.000001), so its buy rounds down to 0 shares and is dropped.
    tiny_gap = portfolio(
        [("A", "1", "0.5000004"), ("B", "1", "0.4999996")], {"A": "0.5", "B": "0.5"}
    )

    plan = tiny_gap.rebalance()

    assert [order.ticker for order in plan.orders] == ["A"]


@pytest.mark.parametrize(
    ("unbalanced", "cash"),
    [
        # Every case leaves leftover cash > 0, i.e. rounding changes the result.
        pytest.param(
            portfolio([("A", "3", "0"), ("B", "1", "2")], {"A": "0.5", "B": "0.5"}),
            "0",
            id="one third of a share at $3",
        ),
        pytest.param(
            portfolio(
                [("A", "3", "1"), ("B", "7", "2"), ("C", "11", "3")],
                {"A": "0.3334", "B": "0.3333", "C": "0.3333"},
            ),
            "0",
            id="thirds written out",
        ),
        pytest.param(
            portfolio(
                [("A", "123.45", "1.5"), ("B", "0.07", "1000"), ("C", "9999.99", "0.01")],
                {"A": "0.2", "B": "0.3", "C": "0.5"},
            ),
            "0",
            id="awkward prices",
        ),
        pytest.param(
            portfolio(
                [("X", "13.37", "2.7182818"), ("A", "2.99", "1"), ("B", "41.03", "0")],
                {"A": "0.6", "B": "0.4"},
            ),
            "0",
            id="unallocated holding off the step",
        ),
        pytest.param(
            portfolio([("A", "3", "0"), ("B", "1", "2")], {"A": "0.5", "B": "0.5"}),
            "2",
            id="deposit buys two thirds of a share at $3",
        ),
        pytest.param(
            # $6, balanced. Taking out $1 means selling 1/6 of a share of each,
            # so both sells round up while money goes out.
            portfolio([("A", "3", "1"), ("B", "3", "1")], {"A": "0.5", "B": "0.5"}),
            "-1",
            id="withdrawal rounds both sells up",
        ),
    ],
)
def test_invariant_holds(unbalanced, cash):
    plan = unbalanced.rebalance(cash=D(cash))

    # Each order is off from its exact amount by less than one step of its stock.
    highest_price = max(p.stock.current_price() for p in unbalanced.positions)
    bound = len(plan.orders) * SHARE_STEP * highest_price
    # The guarantee is >= 0; the cases are picked so rounding always leaves something.
    assert 0 < plan.leftover_cash <= bound


def test_adversarial_raises():
    # A price with 31 significant digits: shares * price can't be exact at 28.
    too_precise = portfolio(
        [("A", "1.000000000000000000000000000001", "1"), ("B", "1", "1")],
        {"A": "0.5", "B": "0.5"},
    )

    with pytest.raises(ValueError, match="too many digits"):
        too_precise.rebalance()


# --- Cash -----------------------------------------------------------------------


def meta_aapl(meta_shares: str, aapl_shares: str) -> Portfolio:
    return portfolio(
        [("META", "100", meta_shares), ("AAPL", "200", aapl_shares)],
        {"META": "0.4", "AAPL": "0.6"},
    )


@pytest.mark.parametrize(
    ("start", "cash", "expected"),
    [
        pytest.param(
            meta_aapl("4", "3"),  # $1,000, balanced
            "1000",
            [Order(Side.BUY, "AAPL", D("3"), D("600")), Order(Side.BUY, "META", D("4"), D("400"))],
            id="deposit",
        ),
        pytest.param(
            meta_aapl("0", "0"),
            "1000",
            [Order(Side.BUY, "AAPL", D("3"), D("600")), Order(Side.BUY, "META", D("4"), D("400"))],
            id="deposit into an empty portfolio",
        ),
        pytest.param(
            meta_aapl("4", "3"),
            "-500",
            [
                Order(Side.SELL, "AAPL", D("1.5"), D("300")),
                Order(Side.SELL, "META", D("2"), D("200")),
            ],
            id="withdrawal",
        ),
        pytest.param(
            meta_aapl("4", "3"),
            "-1000",
            [
                Order(Side.SELL, "AAPL", D("3"), D("600")),
                Order(Side.SELL, "META", D("4"), D("400")),
            ],
            id="withdraw exactly the total",
        ),
    ],
)
def test_cash_flows(start, cash, expected):
    plan = start.rebalance(cash=D(cash))

    assert list(plan.orders) == expected
    assert plan.leftover_cash == 0


def test_rejects_withdrawal_above_value():
    with pytest.raises(ValueError, match="more than the portfolio value"):
        meta_aapl("4", "3").rebalance(cash=D("-1000.01"))
