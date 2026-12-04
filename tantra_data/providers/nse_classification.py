"""Parsers for NSE constituent lists and the ETF list -> classification rows."""

from __future__ import annotations

import csv
import io
import re
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

from tantra_data.domain.classification_projection import CAP_BUCKETS, ClassificationRow
from tantra_data.domain.index_membership_projection import (
    IndexMembershipRow,
    normalize_index_id,
)
from tantra_data.providers._text_source import read_text_source


class ClassificationSourceError(ValueError):
    """Raised when a classification source file is malformed."""


def _rows(source: str | bytes | Path, required: tuple[str, ...]) -> list[dict[str, str]]:
    text = read_text_source(source, ClassificationSourceError)
    reader = csv.DictReader(io.StringIO(text))
    if reader.fieldnames is None:
        raise ClassificationSourceError("empty classification file")
    names = {n.strip().lower() for n in reader.fieldnames}
    missing = [k for k in required if k.lower() not in names]
    if missing:
        raise ClassificationSourceError(f"missing header keys: {missing}")
    return [{(k or "").strip().lower(): (v or "").strip() for k, v in r.items()} for r in reader]


def _clean(text: str | None) -> str | None:
    out = re.sub(r"\s+", " ", text or "").strip()
    return out or None


def parse_index_constituents(
    source: str | bytes | Path,
    *,
    as_of: date,
    cap_bucket: str | None = None,
    source_name: str,
) -> list[ClassificationRow]:
    """Parse an ``ind_nifty*list.csv`` file; NSE's ``Industry`` column is the sector."""
    if cap_bucket is not None and cap_bucket not in CAP_BUCKETS:
        raise ClassificationSourceError(f"invalid cap bucket {cap_bucket!r}")
    out: list[ClassificationRow] = []
    for i, r in enumerate(_rows(source, ("Symbol", "Series", "ISIN Code", "Industry")), start=2):
        sym, series = r["symbol"], r["series"]
        if not sym or not series:
            raise ClassificationSourceError(f"line {i}: symbol/series required")
        try:
            out.append(
                ClassificationRow(
                    as_of=as_of,
                    exchange="NSE",
                    symbol=f"{sym}-{series}",
                    series=series,
                    isin=_clean(r["isin code"]),
                    asset_class="equity",
                    sector=_clean(r["industry"]),
                    industry=None,
                    market_cap_bucket=cap_bucket,
                    source=source_name,
                )
            )
        except ValueError as exc:
            raise ClassificationSourceError(f"line {i}: {exc}") from exc
    return out


def parse_index_membership_csv(
    source: str | bytes | Path,
    *,
    index_id: str,
    display_name: str | None = None,
    from_date: date,
    to_date: date | None = None,
    source_name: str,
    exchange: str = "NSE",
) -> list[IndexMembershipRow]:
    """Parse an ``ind_nifty*list.csv`` constituent snapshot into ``IndexMembershipRow`` items."""
    canonical_id = normalize_index_id(index_id)
    resolved_name = _clean(display_name)
    out: list[IndexMembershipRow] = []
    for i, r in enumerate(_rows(source, ("Symbol",)), start=2):
        sym = _clean(r.get("symbol"))
        series = _clean(r.get("series")) or "EQ"
        if not sym:
            raise ClassificationSourceError(f"line {i}: symbol required")
        raw_weight = _clean(r.get("weightage(%)") or r.get("weight(%)") or r.get("weight"))
        weight: Decimal | None = None
        if raw_weight is not None:
            try:
                weight = Decimal(raw_weight)
            except InvalidOperation as exc:
                raise ClassificationSourceError(f"line {i}: invalid weight {raw_weight!r}") from exc
            if not weight.is_finite() or weight < Decimal(0):
                raise ClassificationSourceError(f"line {i}: invalid weight {raw_weight!r}")
        full_symbol = sym if "-" in sym else f"{sym}-{series}"
        try:
            out.append(
                IndexMembershipRow(
                    index_id=canonical_id,
                    display_name=resolved_name,
                    exchange=exchange,
                    symbol=full_symbol,
                    series=series,
                    isin=_clean(r.get("isin code") or r.get("isin")),
                    sector=_clean(r.get("industry") or r.get("sector")),
                    from_date=from_date,
                    to_date=to_date,
                    weight=weight,
                    source=source_name,
                )
            )
        except (ValueError, TypeError) as exc:
            raise ClassificationSourceError(f"line {i}: {exc}") from exc
    return out


def parse_etf_list(
    source: str | bytes | Path, *, as_of: date, source_name: str
) -> list[ClassificationRow]:
    """Parse ``eq_etfseclist.csv`` into ETF classification rows."""
    out: list[ClassificationRow] = []
    for i, r in enumerate(_rows(source, ("Symbol", "ISINNumber")), start=2):
        sym = r["symbol"]
        if not sym:
            raise ClassificationSourceError(f"line {i}: symbol required")
        out.append(
            ClassificationRow(
                as_of=as_of,
                exchange="NSE",
                symbol=f"{sym}-EQ",
                series="EQ",
                isin=_clean(r["isinnumber"]),
                asset_class="etf",
                sector=None,
                industry=None,
                market_cap_bucket=None,
                source=source_name,
            )
        )
    return out
