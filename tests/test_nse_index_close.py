"""Tests for the NSE index close parser."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from tantra_data.providers.nse_index_close import IndexCloseError, index_symbol, parse_index_close

HDR = (
    "Index Name,Index Date,Open Index Value,High Index Value,Low Index Value,"
    "Closing Index Value,Points Change,Change(%),Volume,Turnover (Rs. Cr.),P/E,P/B,Div Yield"
)
TEXT = (
    f"{HDR}\n"
    "Nifty 50,27-11-2026,24000.10,24100.00,23900.50,24050.25,50.25,0.21,"
    "250000000,18000.5,22,3.5,1.2\n"
    "India VIX,27-11-2026,-,-,-,13.5000,-0.25,-1.8,-,-,-,-,-\n"
)


def test_symbols() -> None:
    assert index_symbol("Nifty 50") == "NIFTY50-INDEX"
    assert index_symbol("Nifty Bank") == "NIFTYBANK-INDEX"
    assert index_symbol("India VIX") == "INDIAVIX-INDEX"
    assert index_symbol("Nifty Next 50") == "NIFTYNEXT50-INDEX"


def test_parse() -> None:
    df = parse_index_close(TEXT)
    n50, vix = df.to_dicts()
    assert n50["instrument_uid"] == "NSE:NIFTY50-INDEX" and n50["series"] == "INDEX"
    assert n50["trade_date"] == date(2026, 11, 27)
    assert n50["close"] == Decimal("24050.2500")
    assert n50["prev_close"] == Decimal("24000.0000")
    assert n50["turnover"] == Decimal("180005000000.0000")
    assert n50["volume"] == Decimal("250000000")
    assert vix["open"] == vix["close"] == Decimal("13.5")
    assert vix["volume"] is None and vix["turnover"] is None
    assert vix["index_name"] == "India VIX" and vix["source"] == "nse_index_close"


def test_include_and_missing_close() -> None:
    assert parse_index_close(TEXT, include=["NIFTY50-INDEX"]).height == 1
    bad = f"{HDR}\nNifty 50,27-11-2026,-,-,-,-,-,-,-,-,-,-,-\n"
    with pytest.raises(IndexCloseError):
        parse_index_close(bad)
