"""Point-in-time index membership rows for ``reference/index_membership``."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from itertools import pairwise

_VALID_INDEX_ID = re.compile(r"^[a-z0-9_-]{1,40}$")


def normalize_index_id(raw: str) -> str:
    """Normalize an index identifier to canonical lowercase ASCII snake-case."""
    cleaned = re.sub(r"[\s-]+", "_", raw.strip().lower()).strip("_")
    if not _VALID_INDEX_ID.match(cleaned):
        raise ValueError(
            f"invalid index_id {raw!r}: expected 1..40 ASCII alphanumeric, '_' or '-' chars"
        )
    return cleaned


@dataclass(frozen=True, slots=True)
class IndexMembershipRow:
    """One constituent membership interval ``[from_date, to_date)`` in an index universe."""

    index_id: str
    display_name: str | None
    exchange: str
    symbol: str
    series: str | None
    isin: str | None
    sector: str | None
    from_date: date
    to_date: date | None
    weight: Decimal | None
    source: str

    def __post_init__(self) -> None:
        normalized_id = normalize_index_id(self.index_id)
        object.__setattr__(self, "index_id", normalized_id)
        if not self.exchange or not self.exchange.strip():
            raise ValueError("index membership exchange must be non-empty")
        if not self.symbol or not self.symbol.strip():
            raise ValueError("index membership symbol must be non-empty")
        if not self.source or not self.source.strip():
            raise ValueError("index membership source must be non-empty")
        if self.to_date is not None and self.to_date <= self.from_date:
            raise ValueError(
                f"invalid interval [{self.from_date}, {self.to_date}) for {self.symbol}"
            )
        if self.weight is not None:
            if isinstance(self.weight, float):
                raise TypeError("zero-floats: weight must be Decimal or None, not float")
            if not self.weight.is_finite() or self.weight < Decimal(0):
                raise ValueError(f"invalid non-finite/negative weight {self.weight!r}")

    def active_on(self, day: date) -> bool:
        """Return True when ``day`` falls in half-open ``[from_date, to_date)``."""
        if day < self.from_date:
            return False
        return self.to_date is None or day < self.to_date


def merge_index_memberships(rows: Iterable[IndexMembershipRow]) -> list[IndexMembershipRow]:
    """Deduplicate exact intervals and reject overlapping windows per constituent."""
    deduped: dict[tuple[str, str, str, date, date | None], IndexMembershipRow] = {}
    for row in rows:
        key = (row.index_id, row.exchange, row.symbol, row.from_date, row.to_date)
        deduped.setdefault(key, row)

    by_member: dict[tuple[str, str, str], list[IndexMembershipRow]] = {}
    for row in deduped.values():
        by_member.setdefault((row.index_id, row.exchange, row.symbol), []).append(row)

    for (idx_id, exchange, symbol), spans in by_member.items():
        spans.sort(key=lambda s: s.from_date)
        for prev, cur in pairwise(spans):
            if prev.to_date is None or cur.from_date < prev.to_date:
                raise ValueError(
                    f"overlapping membership intervals for {idx_id}/{exchange}:{symbol}: "
                    f"[{prev.from_date}, {prev.to_date}) and [{cur.from_date}, {cur.to_date})"
                )

    return sorted(
        deduped.values(),
        key=lambda r: (r.index_id, r.exchange, r.symbol, r.from_date),
    )
