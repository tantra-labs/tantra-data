"""NSE F&O contract-day value object and canonical tradingsymbol convention.

Symbol convention (exchange ``NFO``):

* futures: ``{UND}{YY}{MON}FUT`` e.g. ``NIFTY26DECFUT``
* monthly options: ``{UND}{YY}{MON}{STRIKE}{CE|PE}`` e.g. ``NIFTY26DEC24000CE``
* weekly options: ``{UND}{YY}{M}{DD}{STRIKE}{CE|PE}`` where ``M`` is ``1``..``9``,
  ``O``, ``N``, ``D`` and ``DD`` is zero padded, e.g. ``NIFTY2612324000CE``.

An option expiry is *monthly* iff it is the latest expiry of that underlying's
option contracts within the same (year, month) in the parsed file.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Literal

_MON = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
_WEEK_MONTH = ("1", "2", "3", "4", "5", "6", "7", "8", "9", "O", "N", "D")


class FoInstrumentType(StrEnum):
    """F&O instrument family (legacy bhavcopy names)."""

    FUTIDX = "FUTIDX"
    FUTSTK = "FUTSTK"
    OPTIDX = "OPTIDX"
    OPTSTK = "OPTSTK"

    @property
    def is_option(self) -> bool:
        return self in (FoInstrumentType.OPTIDX, FoInstrumentType.OPTSTK)


@dataclass(frozen=True, slots=True)
class FoContractDay:
    """One F&O contract's end-of-day record."""

    trade_date: date
    instrument_type: FoInstrumentType
    underlying: str
    expiry: date
    strike: Decimal | None
    option_type: Literal["CE", "PE"] | None
    lot_size: Decimal
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    settle_price: Decimal
    open_interest: Decimal
    change_in_oi: Decimal
    volume: Decimal
    turnover: Decimal
    underlying_price: Decimal | None

    def __post_init__(self) -> None:
        if not self.underlying:
            raise ValueError("underlying must be non-empty")
        if self.instrument_type.is_option:
            if self.strike is None or self.strike <= 0:
                raise ValueError(f"{self.underlying}: option needs strike > 0")
            if self.option_type not in ("CE", "PE"):
                raise ValueError(f"{self.underlying}: option needs option_type CE/PE")
        elif self.strike is not None or self.option_type is not None:
            raise ValueError(f"{self.underlying}: future must not carry strike/option_type")
        if self.lot_size <= 0:
            raise ValueError(f"{self.underlying}: lot_size must be > 0")
        for name in ("open", "high", "low", "close", "settle_price", "volume", "turnover"):
            if getattr(self, name) < 0:
                raise ValueError(f"{self.underlying}: {name} must be >= 0")
        if self.high < self.low:
            raise ValueError(f"{self.underlying}: high < low")
        if self.open_interest < 0:
            raise ValueError(f"{self.underlying}: open_interest must be >= 0")

    @property
    def is_option(self) -> bool:
        return self.instrument_type.is_option

    @property
    def kind(self) -> Literal["option", "future"]:
        return "option" if self.is_option else "future"


def _fmt_strike(strike: Decimal) -> str:
    text = format(strike.normalize(), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def monthly_expiries(contracts: Iterable[FoContractDay]) -> set[tuple[str, date]]:
    """Return ``(underlying, expiry)`` pairs that are the last option expiry of their month."""
    latest: dict[tuple[str, int, int], date] = {}
    for c in contracts:
        if not c.is_option:
            continue
        key = (c.underlying, c.expiry.year, c.expiry.month)
        if key not in latest or c.expiry > latest[key]:
            latest[key] = c.expiry
    return {(k[0], v) for k, v in latest.items()}


def fo_symbol(contract: FoContractDay, *, monthly: bool) -> str:
    """Canonical NFO tradingsymbol for ``contract``; ``monthly`` only affects options."""
    yy = f"{contract.expiry.year % 100:02d}"
    if not contract.is_option:
        return f"{contract.underlying}{yy}{_MON[contract.expiry.month - 1]}FUT"
    assert contract.strike is not None  # validated in __post_init__
    strike = _fmt_strike(contract.strike)
    if monthly:
        head = f"{contract.underlying}{yy}{_MON[contract.expiry.month - 1]}"
    else:
        head = (
            f"{contract.underlying}{yy}{_WEEK_MONTH[contract.expiry.month - 1]}"
            f"{contract.expiry.day:02d}"
        )
    return f"{head}{strike}{contract.option_type}"
