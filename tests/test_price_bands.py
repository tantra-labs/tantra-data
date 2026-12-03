"""Tests for NSE daily price-band ingestion (tantra-runtime gap 0039)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from tantra_data.adapters.manifest_store import ManifestStore
from tantra_data.cli import ingest_price_bands as cli
from tantra_data.domain.price_bands import PriceBandRecord
from tantra_data.providers.bhavcopy import BhavcopyRow
from tantra_data.providers.price_bands import (
    SecurityBand,
    compute_bands,
    fetch_sec_list,
    ingest_price_bands,
    parse_sec_list,
)
from tantra_data.service.bridge_exporter import LakehouseBridgeExporter

D = Decimal
TRADE = date(2026, 12, 3)
PREV = date(2026, 12, 2)
AS_OF = datetime(2026, 12, 3, 1, 0, tzinfo=UTC)

SEC_LIST = (
    "Symbol,Series,Security Name,Band,Remarks\n"
    "ABC,EQ,Abc Ltd,5,\n"
    "RELIANCE,EQ,Reliance,No Band,\n"
    "XYZ,BE,Xyz,20,\n"
)


def _bhav(symbol: str, series: str, close: str) -> BhavcopyRow:
    return BhavcopyRow(
        symbol=symbol,
        series=series,
        trade_date=PREV,
        prev_close=D(close),
        open=D(close),
        high=D(close),
        low=D(close),
        last=D(close),
        close=D(close),
        average_price=D(close),
        total_traded_quantity=1,
        turnover_lacs=D(1),
        no_of_trades=1,
        deliverable_qty=0,
    )


def _record(**over: object) -> PriceBandRecord:
    kw: dict[str, object] = {
        "symbol": "ABC",
        "series": "EQ",
        "trade_date": TRADE,
        "reference_price": D("2450.10"),
        "band_pct": D("0.05"),
        "band_kind": "fixed",
        "lower": D("2327.60"),
        "upper": D("2572.60"),
        "as_of": AS_OF,
    }
    kw.update(over)
    return PriceBandRecord(**kw)  # type: ignore[arg-type]


def test_parse_fixed_and_no_band() -> None:
    rows = parse_sec_list(SEC_LIST)
    assert rows == [
        SecurityBand("ABC", "EQ", D("0.05")),
        SecurityBand("RELIANCE", "EQ", None),
        SecurityBand("XYZ", "BE", D("0.2")),
    ]


def test_parse_header_whitespace_and_case() -> None:
    rows = parse_sec_list(" SYMBOL , series ,Security Name, BAND ,Remarks\nABC , EQ ,x, 10 ,\n")
    assert rows == [SecurityBand("ABC", "EQ", D("0.1"))]


def test_parse_bad_band_names_row() -> None:
    with pytest.raises(ValueError, match="FOO"):
        parse_sec_list("Symbol,Series,Security Name,Band,Remarks\nFOO,EQ,x,wide,\n")


def test_compute_bands_fixed_and_dynamic_and_skip() -> None:
    secs = parse_sec_list(SEC_LIST)
    closes = {("ABC", "EQ"): D("2450.10"), ("RELIANCE", "EQ"): D("1000.00")}
    records, skipped = compute_bands(secs, closes, TRADE, AS_OF)
    assert skipped == ["XYZ"]
    abc, rel = records
    assert (abc.lower, abc.upper, abc.band_kind) == (D("2327.60"), D("2572.60"), "fixed")
    assert (rel.band_pct, rel.lower, rel.upper, rel.band_kind) == (
        D("0.10"),
        D("900.00"),
        D("1100.00"),
        "dynamic",
    )


def test_domain_rejects_inverted_band() -> None:
    with pytest.raises(ValueError):
        _record(lower=D("2500.00"))
    with pytest.raises(ValueError):
        _record(band_kind="weird")
    with pytest.raises(ValueError):
        _record(band_pct=D("0"))


def test_fetch_sec_list_injected() -> None:
    urls: list[str] = []

    def fake(url: str) -> bytes:
        urls.append(url)
        return SEC_LIST.encode()

    assert len(fetch_sec_list(fake)) == 3
    assert urls and urls[0].endswith("sec_list.csv")


def test_ingest_price_bands_fakes() -> None:
    seen: list[str] = []

    def bhav(text: str) -> list[BhavcopyRow]:
        seen.append(text)
        return [_bhav("ABC", "EQ", "2450.10")]

    records, skipped = ingest_price_bands(
        TRADE,
        PREV,
        fetch_sec_list=lambda: parse_sec_list(SEC_LIST),
        fetch_bhavcopy=bhav,
        as_of=AS_OF,
    )
    assert seen == ["2026-12-02"]
    assert [r.symbol for r in records] == ["ABC"]
    assert skipped == ["RELIANCE", "XYZ"]


def test_exporter_roundtrip_and_projection(tmp_path: Path) -> None:
    manifest = ManifestStore(tmp_path / "lake")
    try:
        exporter = LakehouseBridgeExporter(manifest=manifest)
        assert exporter.export_price_bands(tmp_path / "lake", [_record()]) == 1
        table = pq.read_table(tmp_path / "lake" / "price_bands" / "2026-12-03.parquet")
        assert table.schema.field("lower").type == pa.decimal128(18, 4)
        assert table.schema.field("as_of").type == pa.timestamp("us", tz="UTC")
        row = table.to_pylist()[0]
        assert row["exchange"] == "NSE"
        assert row["reference_price"] == D("2450.1000")
        assert row["lower"] == D("2327.6000")
        assert row["upper"] == D("2572.6000")
        assert row["band_pct"] == D("0.0500")
        assert len(manifest.resolve_partition("reference", "price_bands")) == 1
    finally:
        manifest.close()


def test_cli_main_writes_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "ingest_price_bands", lambda t, p: ([_record()], ["Z"]))
    rc = cli.main(
        ["--root", str(tmp_path), "--trade-date", "2026-12-03", "--prev-session", "2026-12-02"]
    )
    assert rc == 0
    assert (tmp_path / "price_bands" / "2026-12-03.parquet").exists()


def test_cli_failure_returns_1(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(t: date, p: date) -> None:
        raise RuntimeError("nope")

    monkeypatch.setattr(cli, "ingest_price_bands", boom)
    assert cli.main(["--root", str(tmp_path), "--prev-session", "2026-12-02"]) == 1


@pytest.mark.parametrize("bad", ["NaN", "Infinity", "-Infinity"])
def test_parse_non_finite_band_rejected(bad: str) -> None:
    with pytest.raises(ValueError, match="FOO"):
        parse_sec_list(f"Symbol,Series,Security Name,Band,Remarks\nFOO,EQ,x,{bad},\n")


def test_compute_bands_skips_off_tick_reference() -> None:
    secs = [SecurityBand("LOW", "EQ", D("0.02")), SecurityBand("ABC", "EQ", D("0.05"))]
    closes = {("LOW", "EQ"): D("0.53"), ("ABC", "EQ"): D("2450.10")}
    records, skipped = compute_bands(secs, closes, TRADE, AS_OF)
    assert skipped == ["LOW:off-tick"]
    assert [r.symbol for r in records] == ["ABC"]


def test_cli_empty_records_returns_1(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(cli, "ingest_price_bands", lambda t, p: ([], []))
    rc = cli.main(["--root", str(tmp_path), "--prev-session", "2026-12-02"])
    assert rc == 1
    assert "2026-12-02" in capsys.readouterr().err
    assert not (tmp_path / "price_bands").exists()
