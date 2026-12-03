"""NSE daily equity price-band record (tantra-runtime gap 0039)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

_VALID_KINDS = ("fixed", "dynamic")


@dataclass(frozen=True, slots=True)
class PriceBandRecord:
    """Circuit band for one equity on one trading session.

    ``reference_price`` is the previous session close; ``band_pct`` is a
    fraction (``0.05`` for a 5% band); ``lower``/``upper`` are tick-aligned.
    """

    symbol: str
    series: str
    trade_date: date
    reference_price: Decimal
    band_pct: Decimal
    band_kind: str
    lower: Decimal
    upper: Decimal
    as_of: datetime

    def __post_init__(self) -> None:
        if not self.symbol.strip():
            raise ValueError("symbol must be non-empty")
        if not self.series.strip():
            raise ValueError("series must be non-empty")
        if self.reference_price <= 0:
            raise ValueError(f"reference_price must be positive, got {self.reference_price}")
        if not (0 < self.band_pct <= 1):
            raise ValueError(f"band_pct must be in (0, 1], got {self.band_pct}")
        if self.band_kind not in _VALID_KINDS:
            raise ValueError(f"band_kind must be one of {_VALID_KINDS}, got {self.band_kind!r}")
        if not (0 < self.lower <= self.reference_price <= self.upper):
            raise ValueError(
                f"require 0 < lower <= reference_price <= upper, got "
                f"{self.lower} / {self.reference_price} / {self.upper}"
            )
