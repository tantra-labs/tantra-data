"""Parser for NSE ``ind_close_all_DDMMYYYY.csv`` index end-of-day files.

Canonical index symbol: uppercase name with non-alphanumerics removed plus ``-INDEX``
(``"Nifty 50"`` -> ``NIFTY50-INDEX``); exchange ``NSE``, series ``INDEX``,
``instrument_uid = "NSE:<symbol>"``.
"""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Iterable
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

import polars as pl

from tantra_data.providers._text_source import read_text_source

_DEC = pl.Decimal(18, 4)
_Q = Decimal("0.0001")
_CRORE = Decimal(10_000_000)

FRAME_SCHEMA: dict[str, pl.DataType | type[pl.DataType]] = {
    "instrument_uid": pl.Utf8,
    "symbol": pl.Utf8,
    "series": pl.Utf8,
    "trade_date": pl.Date,
    "open": _DEC,
    "high": _DEC,
    "low": _DEC,
    "close": _DEC,
    "prev_close": _DEC,
    "volume": _DEC,
    "turnover": _DEC,
    "trades": pl.Int64,
    "source": pl.Utf8,
    "index_name": pl.Utf8,
}


class IndexCloseError(ValueError):
    """Raised when an index close file cannot be parsed."""


def index_symbol(name: str) -> str:
    """Canonical symbol for an NSE index name."""
    core = re.sub(r"[^A-Z0-9]", "", name.upper())
    if not core:
        raise IndexCloseError(f"empty index name {name!r}")
    return f"{core}-INDEX"


def _opt(raw: str | None) -> Decimal | None:
    text = (raw or "").strip().replace(",", "")
    if text in ("", "-"):
        return None
    try:
        return Decimal(text)
    except InvalidOperation as exc:
        raise IndexCloseError(f"bad numeric {raw!r}") from exc


def _q(v: Decimal | None) -> Decimal | None:
    return None if v is None else v.quantize(_Q)


def parse_index_close(
    source: str | bytes | Path, *, include: Iterable[str] | None = None
) -> pl.DataFrame:
    """Parse an index close file into a bars-shaped frame (plus ``index_name``)."""
    text = read_text_source(source, IndexCloseError)
    reader = csv.DictReader(io.StringIO(text))
    if reader.fieldnames is None:
        raise IndexCloseError("empty index close file")
    wanted = None if include is None else {s.upper() for s in include}
    recs: list[dict[str, object]] = []
    for line_no, raw in enumerate(reader, start=2):
        row = {(k or "").strip().lower(): (v or "").strip() for k, v in raw.items()}
        try:
            name = row["index name"]
            if not name:
                continue
            symbol = index_symbol(name)
            if wanted is not None and symbol not in wanted:
                continue
            date_raw = next((v for k, v in row.items() if k.startswith("index date")), "")
            td = datetime.strptime(date_raw, "%d-%m-%Y").date()
            close = _opt(row["closing index value"])
            if close is None:
                raise IndexCloseError("closing index value required")
            chg = _opt(row.get("points change"))
            turn = _opt(row.get("turnover (rs. cr.)"))
            recs.append(
                {
                    "instrument_uid": f"NSE:{symbol}",
                    "symbol": symbol,
                    "series": "INDEX",
                    "trade_date": td,
                    "open": _q(_opt(row["open index value"]) or close),
                    "high": _q(_opt(row["high index value"]) or close),
                    "low": _q(_opt(row["low index value"]) or close),
                    "close": _q(close),
                    "prev_close": None if chg is None else _q(close - chg),
                    "volume": _q(_opt(row.get("volume"))),
                    "turnover": None if turn is None else _q(turn * _CRORE),
                    "trades": None,
                    "source": "nse_index_close",
                    "index_name": name,
                }
            )
        except (KeyError, ValueError) as exc:
            raise IndexCloseError(f"line {line_no}: {exc}") from exc
    return pl.DataFrame(recs, schema=FRAME_SCHEMA)
