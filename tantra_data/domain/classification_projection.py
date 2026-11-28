"""Classification rows for the ``reference/classifications`` projection."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date

ASSET_CLASSES = frozenset({"equity", "etf", "index", "future", "option"})
CAP_BUCKETS = frozenset({"large", "mid", "small", "micro"})


@dataclass(frozen=True, slots=True)
class ClassificationRow:
    """One (exchange, symbol) classification as of a date."""

    as_of: date
    exchange: str
    symbol: str
    series: str | None
    isin: str | None
    asset_class: str
    sector: str | None
    industry: str | None
    market_cap_bucket: str | None
    source: str

    def __post_init__(self) -> None:
        if not self.symbol or not self.exchange:
            raise ValueError("classification symbol/exchange must be non-empty")
        if self.asset_class not in ASSET_CLASSES:
            raise ValueError(f"invalid asset_class {self.asset_class!r}")
        if self.market_cap_bucket is not None and self.market_cap_bucket not in CAP_BUCKETS:
            raise ValueError(f"invalid market_cap_bucket {self.market_cap_bucket!r}")
        if not self.source:
            raise ValueError("classification source must be non-empty")


def merge_classifications(rows: Iterable[ClassificationRow]) -> list[ClassificationRow]:
    """Dedupe by (exchange, symbol).

    ETF wins asset_class over equity; a non-null cap bucket wins over null; the first
    non-null sector/industry/isin/series wins. Output sorted by (exchange, symbol).
    """
    out: dict[tuple[str, str], ClassificationRow] = {}
    for row in rows:
        key = (row.exchange, row.symbol)
        cur = out.get(key)
        if cur is None:
            out[key] = row
            continue
        out[key] = replace(
            cur,
            asset_class="etf" if "etf" in (cur.asset_class, row.asset_class) else cur.asset_class,
            market_cap_bucket=cur.market_cap_bucket or row.market_cap_bucket,
            sector=cur.sector or row.sector,
            industry=cur.industry or row.industry,
            isin=cur.isin or row.isin,
            series=cur.series or row.series,
        )
    return [out[k] for k in sorted(out)]
