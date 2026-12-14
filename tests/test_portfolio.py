from decimal import Decimal as D
from decimal import localcontext

import pytest

from portfolio import Portfolio, Position, Stock, shares_to_buy, shares_to_sell


def position(ticker: str, price: str, shares: str) -> Position:
    return Position(Stock(ticker, D(price)), D(shares))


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
