"""Parsers for NSE constituent lists and the ETF list -> classification rows."""

from __future__ import annotations

import csv
import io
import re
from datetime import date
from pathlib import Path

from tantra_data.domain.classification_projection import CAP_BUCKETS, ClassificationRow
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
