"""Parsers for NSE UDiFF F&O bhavcopy and ``fo_mktlots.csv``.

All numerics go through ``decimal.Decimal`` (never float). Malformed rows fail closed
with :class:`FoBhavcopyError`. Rows whose ``FinInstrmTp`` is not one of the four F&O
types (e.g. currency / commodity derivatives) are ignored by design.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Mapping
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Literal

from tantra_data.domain.fo_contracts import FoContractDay, FoInstrumentType
from tantra_data.providers._text_source import read_text_source

LotKey = tuple[str, tuple[int, int]]
"""``(underlying symbol, (expiry year, expiry month))``."""

_UDIFF_TYPES = {
    "IDF": FoInstrumentType.FUTIDX,
    "STF": FoInstrumentType.FUTSTK,
    "IDO": FoInstrumentType.OPTIDX,
    "STO": FoInstrumentType.OPTSTK,
}
_REQUIRED = (
    "TRADDT",
    "FININSTRMTP",
    "TCKRSYMB",
    "XPRYDT",
    "STRKPRIC",
    "OPTNTP",
    "OPNPRIC",
    "HGHPRIC",
    "LWPRIC",
    "CLSPRIC",
    "STTLMPRIC",
    "OPNINTRST",
    "CHNGINOPNINTRST",
    "TTLTRADGVOL",
    "TTLTRFVAL",
    "UNDRLYGPRIC",
    "NEWBRDLOTQTY",
)


class FoBhavcopyError(ValueError):
    """Raised when an F&O bhavcopy / lot-size file cannot be parsed."""


def _dec(raw: str | None, field: str, *, default: Decimal | None = None) -> Decimal:
    text = (raw or "").strip().replace(",", "")
    if text in ("", "-"):
        if default is None:
            raise FoBhavcopyError(f"missing numeric field {field}")
        return default
    try:
        return Decimal(text)
    except InvalidOperation as exc:
        raise FoBhavcopyError(f"bad numeric {field}={raw!r}") from exc


def _date(raw: str | None, field: str) -> date:
    try:
        return date.fromisoformat((raw or "").strip())
    except ValueError as exc:
        raise FoBhavcopyError(f"bad date {field}={raw!r}") from exc


def parse_fo_udiff(
    source: str | bytes | Path,
    *,
    lot_overrides: Mapping[LotKey, Decimal] | None = None,
) -> list[FoContractDay]:
    """Parse a UDiFF F&O bhavcopy CSV (optionally zipped) into contract-days."""
    text = read_text_source(source, FoBhavcopyError)
    reader = csv.DictReader(io.StringIO(text))
    if reader.fieldnames is None:
        raise FoBhavcopyError("empty F&O bhavcopy")
    names = {n.strip().upper() for n in reader.fieldnames}
    missing = [k for k in _REQUIRED if k not in names]
    if missing:
        raise FoBhavcopyError(f"missing header keys: {missing}")
    out: list[FoContractDay] = []
    for line_no, raw_row in enumerate(reader, start=2):
        normalized = {(k or "").strip().upper(): v for k, v in raw_row.items()}
        if any(normalized.get(k) is None for k in _REQUIRED):
            # csv.DictReader pads short rows with None: a truncated row must not
            # silently zero-fill open interest / volume (fail closed).
            raise FoBhavcopyError(f"line {line_no}: truncated row (missing cells)")
        row = {k: (v or "").strip() for k, v in normalized.items()}
        tp_raw = row["FININSTRMTP"].upper()
        tp = _UDIFF_TYPES.get(tp_raw)
        if tp is None:
            try:
                tp = FoInstrumentType(tp_raw)
            except ValueError:
                continue  # non-F&O instrument family: ignored by design
        try:
            expiry = _date(row["XPRYDT"], "XpryDt")
            underlying = row["TCKRSYMB"].upper()
            lot = _dec(row["NEWBRDLOTQTY"], "NewBrdLotQty", default=Decimal(0))
            if lot <= 0:
                lot = (lot_overrides or {}).get((underlying, (expiry.year, expiry.month)), lot)
            if lot <= 0:
                raise FoBhavcopyError(
                    f"no lot size for {underlying} {expiry} (NewBrdLotQty empty, no override)"
                )
            strike: Decimal | None = None
            opt: Literal["CE", "PE"] | None = None
            if tp.is_option:
                strike = _dec(row["STRKPRIC"], "StrkPric")
                o = row["OPTNTP"].upper()
                if o not in ("CE", "PE"):
                    raise FoBhavcopyError(f"bad OptnTp={o!r}")
                opt = "CE" if o == "CE" else "PE"
            elif row["STRKPRIC"] not in ("", "-") and _dec(row["STRKPRIC"], "StrkPric") != 0:
                raise FoBhavcopyError("future row carries a strike")
            und_px = row["UNDRLYGPRIC"]
            out.append(
                FoContractDay(
                    trade_date=_date(row["TRADDT"], "TradDt"),
                    instrument_type=tp,
                    underlying=underlying,
                    expiry=expiry,
                    strike=strike,
                    option_type=opt,
                    lot_size=lot,
                    open=_dec(row["OPNPRIC"], "OpnPric", default=Decimal(0)),
                    high=_dec(row["HGHPRIC"], "HghPric", default=Decimal(0)),
                    low=_dec(row["LWPRIC"], "LwPric", default=Decimal(0)),
                    close=_dec(row["CLSPRIC"], "ClsPric"),
                    settle_price=_dec(row["STTLMPRIC"], "SttlmPric"),
                    open_interest=_dec(row["OPNINTRST"], "OpnIntrst"),
                    change_in_oi=_dec(row["CHNGINOPNINTRST"], "ChngInOpnIntrst"),
                    volume=_dec(row["TTLTRADGVOL"], "TtlTradgVol"),
                    turnover=_dec(row["TTLTRFVAL"], "TtlTrfVal"),
                    underlying_price=(None if und_px in ("", "-") else _dec(und_px, "UndrlygPric")),
                )
            )
        except (FoBhavcopyError, ValueError) as exc:
            raise FoBhavcopyError(f"line {line_no}: {exc}") from exc
    return out


def parse_fo_mktlots(source: str | bytes | Path) -> dict[LotKey, Decimal]:
    """Parse NSE ``fo_mktlots.csv`` (``UNDERLYING,SYMBOL,Dec-26,Jan-27,...``)."""
    text = read_text_source(source, FoBhavcopyError)
    rows = list(csv.reader(io.StringIO(text)))
    header_idx = next(
        (i for i, r in enumerate(rows) if len(r) > 2 and r[1].strip().upper() == "SYMBOL"), None
    )
    if header_idx is None:
        raise FoBhavcopyError("fo_mktlots header (UNDERLYING,SYMBOL,...) not found")
    months: list[tuple[int, int] | None] = []
    for cell in rows[header_idx][2:]:
        c = cell.strip()
        if not c:
            months.append(None)
            continue
        try:
            d = datetime.strptime(c, "%b-%y")
        except ValueError as exc:
            raise FoBhavcopyError(f"bad month header {c!r}") from exc
        months.append((d.year, d.month))
    out: dict[LotKey, Decimal] = {}
    for r in rows[header_idx + 1 :]:
        if len(r) < 3 or not r[1].strip():
            continue
        symbol = r[1].strip().upper()
        for ym, cell in zip(months, r[2:], strict=False):
            c = cell.strip()
            if ym is None or c in ("", "-"):
                continue
            lot = _dec(c, f"lot {symbol}")
            if lot <= 0:
                raise FoBhavcopyError(f"non-positive lot for {symbol}")
            out[(symbol, ym)] = lot
    return out
