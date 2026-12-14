"""Portfolio rebalancing.

A Portfolio holds Positions (a Stock plus a number of shares) and a target
allocation (ticker -> weight). Rebalancing turns the gap between what the
portfolio holds and what the allocation asks for into buy and sell orders.

Money rules for the whole module:
- Every number is a Decimal. Ints are converted (they are exact); floats are
  rejected, because Decimal(0.1) is 0.1000000000000000055..., not 0.1.
- Arithmetic is exact or it fails loudly (see `_exact`).
"""

from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from decimal import Decimal, Inexact, localcontext
from enum import Enum
from types import MappingProxyType

# Smallest tradable fraction of a share. One step costs less than a cent for any
# price up to $10,000, so rounding to it moves each order by under a cent.
SHARE_STEP = Decimal("0.000001")


@contextmanager
def _exact() -> Iterator[None]:
    """Run Decimal arithmetic that must not round silently.

    Decimal rounds +, -, * and / to 28 significant digits by default, without
    telling anyone. Inside this context any operation that would round raises
    instead, so a result is either exact or an explicit ValueError.
    """
    with localcontext() as ctx:
        ctx.traps[Inexact] = True
        try:
            yield
        except Inexact as exc:
            raise ValueError("inputs have too many digits to compute exactly") from exc


def _to_decimal(name: str, value: Decimal | int) -> Decimal:
    """Return value as a finite Decimal. Ints are exact, so they are converted;
    floats (and anything else) are rejected, and so are NaN and Infinity."""
    if isinstance(value, int) and not isinstance(value, bool):
        value = Decimal(value)
    if not isinstance(value, Decimal):
        raise TypeError(
            f"{name} must be a Decimal or an int, not {type(value).__name__} "
            "(write decimals as strings, e.g. Decimal('10.5'))"
        )
    if not value.is_finite():
        raise ValueError(f"{name} must be a finite number, got {value}")
    return value


def _check_ticker(ticker: str) -> None:
    if not ticker:
        raise ValueError("ticker must not be empty")


@dataclass(frozen=True)
class Stock:
    """A tradable stock. Tickers are compared exactly: 'meta' is not 'META'."""

    ticker: str
    price: Decimal

    def __post_init__(self) -> None:
        _check_ticker(self.ticker)
        # Frozen dataclass: object.__setattr__ is the way to store the converted value.
        object.__setattr__(self, "price", _to_decimal("price", self.price))
        # The price is a divisor when converting money into shares.
        if self.price <= 0:
            raise ValueError(f"price of {self.ticker} must be > 0, got {self.price}")

    def current_price(self) -> Decimal:
        """Last available price.

        The Portfolio reads prices only through this method, so a live price
        feed could replace the stored value without touching the rebalance.
        """
        return self.price


@dataclass(frozen=True)
class Position:
    """How many shares of a stock the portfolio holds.

    Zero shares is valid: it is how the portfolio knows the price of a stock it
    aims to hold but doesn't own yet. Holdings may have any number of decimals.
    """

    stock: Stock
    shares: Decimal

    def __post_init__(self) -> None:
        object.__setattr__(self, "shares", _to_decimal("shares", self.shares))
        if self.shares < 0:
            raise ValueError(f"shares of {self.stock.ticker} must be >= 0 (no shorting)")


class Side(Enum):
    BUY = "BUY"
    SELL = "SELL"


def _whole_steps(amount: Decimal, price: Decimal) -> tuple[Decimal, Decimal]:
    """Split `amount` into whole SHARE_STEPs at `price`: (steps, exact remainder).

    Why divmod: `amount / price` would round the quotient to 28 digits *before*
    we round to a step, so a quotient just below a step boundary can become the
    boundary and a "round down" buy would overspend. divmod returns a whole
    number of steps and an exact remainder, so floor and ceiling are exact.
    Callers run inside `_exact()`, which covers the multiplications around it
    (like price * SHARE_STEP): if one can't be exact we get a ValueError
    instead of a silently wrong answer.
    """
    return divmod(amount, price * SHARE_STEP)


def shares_to_buy(amount: Decimal, price: Decimal) -> Decimal:
    """Shares to buy with a non-negative `amount`, rounded down to a SHARE_STEP,
    so the buy never costs more than `amount`."""
    with _exact():
        steps, _ = _whole_steps(amount, price)
        return steps * SHARE_STEP


def shares_to_sell(amount: Decimal, price: Decimal, held: Decimal) -> Decimal:
    """Shares to sell to raise a non-negative `amount`, rounded up to a
    SHARE_STEP so the sale raises at least `amount`, but never more than the
    `held` shares we own."""
    with _exact():
        steps, remainder = _whole_steps(amount, price)
        if remainder > 0:
            steps += 1
        return min(steps * SHARE_STEP, held)


@dataclass(frozen=True)
class Order:
    """One trade. `shares` and `amount` are exact; cents appear only in str()."""

    side: Side
    ticker: str
    shares: Decimal
    amount: Decimal  # shares * price, exact

    def __str__(self) -> str:
        return f"{self.side.value} {self.shares} {self.ticker} (${_cents(self.amount)})"


@dataclass(frozen=True)
class RebalancePlan:
    """The result of a rebalance: the orders to run and the cash left over.

    Orders come sells first (they fund the buys), then buys, each group sorted
    by ticker. leftover_cash = sells + cash - buys, and it is always >= 0.
    """

    orders: tuple[Order, ...]
    leftover_cash: Decimal

    def __str__(self) -> str:
        lines = [str(order) for order in self.orders]
        lines.append(f"leftover cash: ${_cents(self.leftover_cash)}")
        return "\n".join(lines)


def _cents(amount: Decimal) -> Decimal:
    """Round money to cents for display only (outside `_exact`, since it rounds)."""
    return amount.quantize(Decimal("0.01"))  # default rounding is ROUND_HALF_EVEN


@dataclass(frozen=True, init=False)
class Portfolio:
    """Positions plus a target allocation, validated once at construction.

    The portfolio is immutable, so the checks below stay true for its whole
    life and rebalance() never has to re-check them.
    """

    positions: tuple[Position, ...]
    allocation: Mapping[str, Decimal]

    def __init__(
        self, positions: Iterable[Position], allocation: Mapping[str, Decimal | int]
    ) -> None:
        # A hand-written __init__ (not __post_init__) so the signature can accept
        # any iterable and mapping while the fields declare what is stored: a
        # tuple and a read-only mapping. Copying also means later changes by the
        # caller can't reach in.
        object.__setattr__(self, "positions", tuple(positions))
        weights = {
            ticker: _to_decimal(f"weight of {ticker}", w) for ticker, w in allocation.items()
        }
        object.__setattr__(self, "allocation", MappingProxyType(weights))
        self._validate()

    def _validate(self) -> None:
        tickers = [position.stock.ticker for position in self.positions]
        duplicates = sorted({t for t in tickers if tickers.count(t) > 1})
        if duplicates:
            # One position per ticker means one price per ticker.
            raise ValueError(f"duplicate tickers in positions: {duplicates}")

        if not self.allocation:
            raise ValueError("allocation must not be empty")
        for ticker, weight in self.allocation.items():
            _check_ticker(ticker)
            if weight < 0:
                raise ValueError(f"weight of {ticker} must be >= 0, got {weight}")

        # Exactly 1, no tolerance: the leftover-cash guarantee relies on the
        # targets adding up to exactly the total value.
        with _exact():
            total_weight = sum(self.allocation.values(), Decimal(0))
        if total_weight != 1:
            raise ValueError(f"weights must add up to exactly 1, got {total_weight}")

        missing = sorted(set(self.allocation) - set(tickers))
        if missing:
            # The price of a stock comes from its position (0 shares is fine).
            raise ValueError(f"allocated tickers without a position: {missing}")
