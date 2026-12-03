"""NSE daily equity price-band ingestion (tantra-runtime gap 0039, root gap 0013).

Bands come from NSE's ``sec_list.csv`` (fixed 2/5/10/20% bands; ``No Band`` for
F&O names that trade under dynamic bands) applied to the previous session's
bhavcopy close.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal, InvalidOperation

from tantra_data.domain.price_bands import PriceBandRecord
from tantra_data.providers import bhavcopy as _bhavcopy

SEC_LIST_URL = "https://nsearchives.nseindia.com/content/equities/sec_list.csv"
_NSE_HOME = "https://www.nseindia.com"

#: NSE's initial dynamic operating range for F&O names. Conservative stand-in
#: until real per-day dynamic bands are published; see
#: tantra-runtime/docs/gaps/0039-risk-reference-data-loading.md.
DYNAMIC_BAND_PCT = Decimal("0.10")
EQUITY_TICK = Decimal("0.05")

_NO_BAND = "no band"


@dataclass(frozen=True, slots=True)
class SecurityBand:
    """One ``sec_list.csv`` row; ``band_pct`` is ``None`` for ``No Band``."""

    symbol: str
    series: str
    band_pct: Decimal | None


def ceil_to_tick(value: Decimal, tick: Decimal = EQUITY_TICK) -> Decimal:
    """Round ``value`` up to the next multiple of ``tick``."""
    return (value / tick).to_integral_value(rounding=ROUND_CEILING) * tick


def floor_to_tick(value: Decimal, tick: Decimal = EQUITY_TICK) -> Decimal:
    """Round ``value`` down to the previous multiple of ``tick``."""
    return (value / tick).to_integral_value(rounding=ROUND_FLOOR) * tick


def parse_sec_list(text: str) -> list[SecurityBand]:
    """Parse ``sec_list.csv`` text into :class:`SecurityBand` rows."""
    reader = csv.reader(io.StringIO(text.lstrip("﻿")))
    header: dict[str, int] | None = None
    out: list[SecurityBand] = []
    for line_no, raw in enumerate(reader, start=1):
        cells = [c.strip() for c in raw]
        if not any(cells):
            continue
        if header is None:
            header = {c.lower(): i for i, c in enumerate(cells)}
            for required in ("symbol", "series", "band"):
                if required not in header:
                    raise ValueError(f"sec_list header missing column {required!r}")
            continue
        try:
            symbol = cells[header["symbol"]]
            series = cells[header["series"]]
            band_text = cells[header["band"]]
        except IndexError as exc:
            raise ValueError(f"sec_list row {line_no} is too short: {raw!r}") from exc
        if not symbol or not series:
            raise ValueError(f"sec_list row {line_no} has empty symbol/series: {raw!r}")
        if band_text.lower() == _NO_BAND:
            out.append(SecurityBand(symbol, series, None))
            continue
        try:
            pct = Decimal(band_text) / 100
        except InvalidOperation as exc:
            raise ValueError(
                f"sec_list row {line_no} has unknown band {band_text!r}: {raw!r}"
            ) from exc
        if not pct.is_finite() or not (0 < pct <= 1):
            raise ValueError(f"sec_list row {line_no} has out-of-range band {band_text!r}: {raw!r}")
        out.append(SecurityBand(symbol, series, pct))
    return out


def compute_bands(
    securities: Sequence[SecurityBand],
    prev_closes: Mapping[tuple[str, str], Decimal],
    trade_date: date,
    as_of: datetime,
) -> tuple[list[PriceBandRecord], list[str]]:
    """Apply bands to previous closes; returns ``(records, skipped_symbols)``.

    Bounds round inward to the tick (lower up, upper down) so the band is the
    more restrictive one. Securities without a previous close are skipped.
    """
    records: list[PriceBandRecord] = []
    skipped: list[str] = []
    for sec in securities:
        ref = prev_closes.get((sec.symbol, sec.series))
        if ref is None or ref <= 0:
            skipped.append(sec.symbol)
            continue
        pct = sec.band_pct or DYNAMIC_BAND_PCT
        kind = "fixed" if sec.band_pct is not None else "dynamic"
        lower = ceil_to_tick(ref * (1 - pct))
        upper = floor_to_tick(ref * (1 + pct))
        if not (0 < lower <= ref <= upper):
            # Inward tick rounding would invert the band (e.g. off-tick low prices).
            skipped.append(f"{sec.symbol}:off-tick")
            continue
        records.append(
            PriceBandRecord(
                symbol=sec.symbol,
                series=sec.series,
                trade_date=trade_date,
                reference_price=ref,
                band_pct=pct,
                band_kind=kind,
                lower=lower,
                upper=upper,
                as_of=as_of,
            )
        )
    return records, skipped


def _requests_session() -> object:
    """Chrome-impersonating session (lazy ``curl_cffi`` import; patchable in tests)."""
    from curl_cffi import requests

    return requests.Session(impersonate="chrome124")


def default_fetch(url: str) -> bytes:
    """GET ``url`` through an NSE-warmed curl_cffi session."""
    session = _requests_session()
    session.get(_NSE_HOME, timeout=30)  # type: ignore[attr-defined]
    response = session.get(url, timeout=30)  # type: ignore[attr-defined]
    if response.status_code != 200:
        raise RuntimeError(f"fetch failed for {url}: HTTP {response.status_code}")
    return bytes(response.content)


def fetch_sec_list(fetch: Callable[[str], bytes] = default_fetch) -> list[SecurityBand]:
    """Fetch and parse NSE ``sec_list.csv``."""
    return parse_sec_list(fetch(SEC_LIST_URL).decode("utf-8-sig"))


def ingest_price_bands(
    trade_date: date,
    prev_session: date,
    *,
    fetch_sec_list: Callable[[], list[SecurityBand]] = fetch_sec_list,
    fetch_bhavcopy: Callable[[str], list[_bhavcopy.BhavcopyRow]] = _bhavcopy.fetch_bhavcopy,
    as_of: datetime | None = None,
) -> tuple[list[PriceBandRecord], list[str]]:
    """Build the session's bands from ``sec_list`` and the previous session's closes."""
    securities = fetch_sec_list()
    rows = fetch_bhavcopy(prev_session.isoformat())
    prev_closes = {(r.symbol.strip(), r.series.strip()): r.close for r in rows}
    return compute_bands(securities, prev_closes, trade_date, as_of or datetime.now(UTC))


__all__ = [
    "DYNAMIC_BAND_PCT",
    "EQUITY_TICK",
    "SEC_LIST_URL",
    "SecurityBand",
    "ceil_to_tick",
    "compute_bands",
    "default_fetch",
    "fetch_sec_list",
    "floor_to_tick",
    "ingest_price_bands",
    "parse_sec_list",
]
