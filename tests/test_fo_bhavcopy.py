"""Tests for the UDiFF F&O bhavcopy / mktlots parsers and symbol convention."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from tantra_data.domain.fo_contracts import FoContractDay, fo_symbol, monthly_expiries
from tantra_data.providers.fo_bhavcopy import FoBhavcopyError, parse_fo_mktlots, parse_fo_udiff

HDR = (
    "TradDt,FinInstrmTp,TckrSymb,XpryDt,StrkPric,OptnTp,OpnPric,HghPric,LwPric,ClsPric,"
    "SttlmPric,OpnIntrst,ChngInOpnIntrst,TtlTradgVol,TtlTrfVal,UndrlygPric,NewBrdLotQty"
)


def _row(tp: str, sym: str, exp: str, strike: str, ot: str, lot: str = "75") -> str:
    return (
        f"2026-11-27,{tp},{sym},{exp},{strike},{ot},100.5,120.25,90,110.10,110,"
        f"1500,-20,300,5000000.5,24100.55,{lot}"
    )


def _csv(*rows: str) -> str:
    return "\n".join([HDR, *rows]) + "\n"


def test_parse_basic() -> None:
    text = _csv(
        _row("IDO", "NIFTY", "2026-12-31", "24000.00", "CE"),
        _row("IDO", "NIFTY", "2026-12-31", "24000.00", "PE"),
        _row("STF", "RELIANCE", "2026-12-31", "", "", "500"),
        _row("CUR", "USDINR", "2026-12-31", "", "", "1000"),
    )
    cs = parse_fo_udiff(text)
    assert len(cs) == 3
    ce = cs[0]
    assert ce.is_option and ce.kind == "option" and ce.option_type == "CE"
    assert ce.strike == Decimal("24000") and ce.lot_size == Decimal("75")
    assert ce.close == Decimal("110.10") and isinstance(ce.close, Decimal)
    assert ce.change_in_oi == Decimal("-20")
    fut = cs[2]
    assert fut.kind == "future" and fut.strike is None and fut.lot_size == Decimal("500")


def test_lot_fallback_and_missing() -> None:
    text = _csv(_row("IDF", "NIFTY", "2026-12-31", "", "", ""))
    with pytest.raises(FoBhavcopyError):
        parse_fo_udiff(text)
    got = parse_fo_udiff(text, lot_overrides={("NIFTY", (2026, 12)): Decimal("75")})
    assert got[0].lot_size == Decimal("75")


def test_missing_header_raises() -> None:
    with pytest.raises(FoBhavcopyError):
        parse_fo_udiff("TradDt,TckrSymb\n2026-11-27,NIFTY\n")


def test_future_with_strike_rejected() -> None:
    with pytest.raises(FoBhavcopyError):
        parse_fo_udiff(_csv(_row("IDF", "NIFTY", "2026-12-31", "24000", "")))


def test_weekly_vs_monthly_symbols() -> None:
    text = _csv(
        _row("IDO", "NIFTY", "2026-12-03", "24000", "CE"),
        _row("IDO", "NIFTY", "2026-12-31", "24000", "CE"),
        _row("IDO", "NIFTY", "2026-12-31", "212.50", "PE"),
        _row("IDF", "NIFTY", "2026-12-31", "", ""),
    )
    cs = parse_fo_udiff(text)
    monthly = monthly_expiries(cs)
    assert monthly == {("NIFTY", date(2026, 12, 31))}
    syms = [fo_symbol(c, monthly=(c.underlying, c.expiry) in monthly) for c in cs]
    assert syms == [
        "NIFTY26D0324000CE",
        "NIFTY26DEC24000CE",
        "NIFTY26DEC212.5PE",
        "NIFTY26DECFUT",
    ]


def test_contract_validation() -> None:
    kw = {
        k: Decimal(1)
        for k in (
            "lot_size",
            "open",
            "high",
            "low",
            "close",
            "settle_price",
            "open_interest",
            "change_in_oi",
            "volume",
            "turnover",
        )
    }
    from tantra_data.domain.fo_contracts import FoInstrumentType

    with pytest.raises(ValueError):
        FoContractDay(
            trade_date=date(2026, 1, 1),
            instrument_type=FoInstrumentType.OPTIDX,
            underlying="NIFTY",
            expiry=date(2026, 1, 29),
            strike=None,
            option_type=None,
            underlying_price=None,
            **kw,
        )


def test_mktlots_wide() -> None:
    text = (
        "Derivatives on Individual Securities,,,,\n"
        "UNDERLYING ,SYMBOL ,Dec-26 ,Jan-27 ,Feb-27\n"
        "Nifty 50 ,NIFTY ,75 ,75 ,\n"
        "Reliance ,RELIANCE ,500 , - ,\n"
    )
    lots = parse_fo_mktlots(text)
    assert lots[("NIFTY", (2026, 12))] == Decimal("75")
    assert lots[("NIFTY", (2027, 1))] == Decimal("75")
    assert ("NIFTY", (2027, 2)) not in lots
    assert lots[("RELIANCE", (2026, 12))] == Decimal("500")
    assert ("RELIANCE", (2027, 1)) not in lots
