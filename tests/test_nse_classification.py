"""Tests for classification parsers and merge precedence."""

from __future__ import annotations

from datetime import date

import pytest

from tantra_data.domain.classification_projection import ClassificationRow, merge_classifications
from tantra_data.providers.nse_classification import (
    ClassificationSourceError,
    parse_etf_list,
    parse_index_constituents,
)

D = date(2026, 11, 27)
CONS = (
    "Company Name,Industry,Symbol,Series,ISIN Code\n"
    "Reliance Industries Ltd.,Oil  Gas &  Consumable Fuels,RELIANCE,EQ,INE002A01018\n"
    "Foo Ltd.,,FOO,EQ,INE000000001\n"
)
ETF = (
    "Symbol,Underlying,SecurityName,DateofListing,MarketLot,ISINNumber,FaceValue\n"
    "NIFTYBEES,Nifty 50,Nippon Nifty BeES,28-Dec-2001,1,INF204KB14I2,1\n"
)


def test_constituents() -> None:
    rows = parse_index_constituents(CONS, as_of=D, cap_bucket="large", source_name="n100")
    assert rows[0].symbol == "RELIANCE-EQ" and rows[0].exchange == "NSE"
    assert rows[0].sector == "Oil Gas & Consumable Fuels"
    assert rows[0].market_cap_bucket == "large" and rows[0].asset_class == "equity"
    assert rows[1].sector is None


def test_bad_bucket_and_header() -> None:
    with pytest.raises(ClassificationSourceError):
        parse_index_constituents(CONS, as_of=D, cap_bucket="huge", source_name="x")
    with pytest.raises(ClassificationSourceError):
        parse_index_constituents("A,B\n1,2\n", as_of=D, source_name="x")
    with pytest.raises(ValueError):
        ClassificationRow(D, "NSE", "X-EQ", None, None, "bogus", None, None, None, "s")


def test_etf_and_merge() -> None:
    etf = parse_etf_list(ETF, as_of=D, source_name="etf")
    assert etf[0].symbol == "NIFTYBEES-EQ" and etf[0].asset_class == "etf"
    eq = parse_index_constituents(
        "Company Name,Industry,Symbol,Series,ISIN Code\nNippon,Financial Services,NIFTYBEES,EQ,\n"
        "A,Auto,AAA,EQ,I1\n",
        as_of=D,
        cap_bucket="mid",
        source_name="n",
    )
    only = parse_index_constituents(
        "Company Name,Industry,Symbol,Series,ISIN Code\nA,Auto2,AAA,EQ,I1\n",
        as_of=D,
        source_name="m",
    )
    merged = merge_classifications([*only, *eq, *etf])
    assert [r.symbol for r in merged] == ["AAA-EQ", "NIFTYBEES-EQ"]
    assert merged[0].market_cap_bucket == "mid" and merged[0].sector == "Auto2"
    assert merged[1].asset_class == "etf" and merged[1].isin == "INF204KB14I2"
