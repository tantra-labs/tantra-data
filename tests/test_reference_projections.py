"""End-to-end tests for the reference projection exporter and CLI."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from tantra_data.adapters.manifest_store import ManifestStore
from tantra_data.cli.ingest_reference import main
from tantra_data.domain.classification_projection import merge_classifications
from tantra_data.providers.fo_bhavcopy import parse_fo_udiff
from tantra_data.providers.nse_classification import parse_index_constituents
from tantra_data.providers.nse_index_close import parse_index_close
from tantra_data.service.reference_projections import (
    CLASSIFICATIONS_SCHEMA,
    INSTRUMENTS_SCHEMA,
    OPEN_INTEREST_SCHEMA,
    ReferenceProjectionExporter,
)

HDR = (
    "TradDt,FinInstrmTp,TckrSymb,XpryDt,StrkPric,OptnTp,OpnPric,HghPric,LwPric,ClsPric,"
    "SttlmPric,OpnIntrst,ChngInOpnIntrst,TtlTradgVol,TtlTrfVal,UndrlygPric,NewBrdLotQty"
)
FO = (
    f"{HDR}\n"
    "2026-11-27,IDO,NIFTY,2026-12-31,24000,CE,100,120,90,110,110,1500,5,300,5000,24100,75\n"
    "2026-11-27,IDF,NIFTY,2026-12-31,,,24100,24200,24000,24150,24150,9000,1,700,7000,24100,75\n"
)
IDX = (
    "Index Name,Index Date,Open Index Value,High Index Value,Low Index Value,"
    "Closing Index Value,Points Change,Change(%),Volume,Turnover (Rs. Cr.),P/E,P/B,Div Yield\n"
    "Nifty 50,27-11-2026,24000,24100,23900,24050,50,0.2,1000,10,22,3,1\n"
)
CONS = (
    "Company Name,Industry,Symbol,Series,ISIN Code\n"
    "Reliance Industries Ltd.,Oil Gas,RELIANCE,EQ,INE002A01018\n"
)


def _table(root: Path, sha: str) -> pa.Table:
    return pq.read_table(root / "objects" / "sha256" / sha[:2] / f"{sha}.parquet")


def _assert_schema(actual: pa.Schema, expected: pa.Schema) -> None:
    assert actual.names == expected.names
    for a, e in zip(actual, expected, strict=True):
        if pa.types.is_decimal(e.type):
            # cas_store canonicalises every decimal column to decimal128(18, 4) and drops
            # its nullability flag (values are unchanged); see report / Rust reader casts.
            assert pa.types.is_decimal(a.type) and a.type.scale == 4, a.name
            continue
        assert a.type == e.type, a.name
        assert a.nullable == e.nullable, a.name


def test_end_to_end(tmp_path: Path) -> None:
    manifest = ManifestStore(tmp_path)
    ex = ReferenceProjectionExporter(tmp_path, manifest)
    counts = ex.export_fo_contracts(parse_fo_udiff(FO))
    assert counts == {"instruments": 2, "bars": 2, "open_interest": 2}
    assert ex.export_index_bars(parse_index_close(IDX)) == 1
    rows = merge_classifications(
        parse_index_constituents(
            CONS, as_of=date(2026, 11, 27), cap_bucket="large", source_name="n100"
        )
    )
    assert ex.export_classifications(rows, as_of=date(2026, 11, 27)) == 1

    head = manifest.resolve_ref("main")
    assert head is not None
    entries = manifest.entries_for_commit(head.commit_sha)
    by = {(e.domain, e.dataset, e.exchange, e.asset_class): e for e in entries}
    inst_fo = by[("reference", "instruments", "NFO", "FO")]
    inst_ix = by[("reference", "instruments", "NSE", "INDEX")]
    assert ("market", "bars", "NFO", "FO") in by
    assert ("market", "bars", "NSE", "INDEX") in by
    oi = by[("derivatives", "open_interest", "NFO", None)]
    cls = by[("reference", "classifications", None, None)]

    t = _table(tmp_path, inst_fo.object_sha)
    _assert_schema(t.schema, INSTRUMENTS_SCHEMA)
    got = {r["symbol"]: r for r in t.to_pylist()}
    opt = got["NIFTY26DEC24000CE"]
    assert opt["lot_size"] == Decimal("75") and opt["strike"] == Decimal("24000")
    assert opt["freeze_qty"] == opt["lot_size"] and opt["tick_size"] == Decimal("0.05")
    assert opt["kind"] == "option" and opt["expiry"] == "2026-12-31"
    assert opt["underlying"] == "NIFTY" and opt["effective_from"] == date(2026, 11, 27)
    assert got["NIFTY26DECFUT"]["strike"] is None

    ti = _table(tmp_path, inst_ix.object_sha)
    _assert_schema(ti.schema, INSTRUMENTS_SCHEMA)
    assert ti.to_pylist()[0]["symbol"] == "NIFTY50-INDEX"
    assert ti.to_pylist()[0]["kind"] == "index"

    to = _table(tmp_path, oi.object_sha)
    _assert_schema(to.schema, OPEN_INTEREST_SCHEMA)
    assert to.to_pylist()[0]["as_of"] == "2026-11-27"

    tc = _table(tmp_path, cls.object_sha)
    _assert_schema(tc.schema, CLASSIFICATIONS_SCHEMA)
    assert tc.to_pylist()[0]["symbol"] == "RELIANCE-EQ"
    assert (tmp_path / "reference/classifications/date=2026-11-27/part-0000.parquet").exists()

    for key in (("market", "bars", "NFO", "FO"), ("market", "bars", "NSE", "INDEX")):
        e = by[key]
        assert e.timeframe == "1d" and e.time_bucket == "year=2026"
        assert _table(tmp_path, e.object_sha).num_rows == e.row_count


def test_cli_smoke(tmp_path: Path, capsys: object) -> None:
    fo = tmp_path / "fo.csv"
    fo.write_text(FO)
    ix = tmp_path / "ix.csv"
    ix.write_text(IDX)
    cons = tmp_path / "cons.csv"
    cons.write_text(CONS)
    frz = tmp_path / "frz.csv"
    frz.write_text("symbol,vol_frz_qty\nNIFTY,1800\n")
    root = tmp_path / "lake"
    rc = main(
        [
            "--root", str(root), "--fo-udiff", str(fo), "--freeze-qty", str(frz),
            "--index-close", str(ix), "--constituents", f"{cons}:large",
            "--as-of", "2026-11-27",
        ]
    )  # fmt: skip
    assert rc == 0
    manifest = ManifestStore(root)
    head = manifest.resolve_ref("main")
    assert head is not None
    inst = next(
        e
        for e in manifest.entries_for_commit(head.commit_sha)
        if (e.dataset, e.exchange) == ("instruments", "NFO")
    )
    rows = _table(root, inst.object_sha).to_pylist()
    assert {r["freeze_qty"] for r in rows} == {Decimal("1800")}


def test_cli_requires_as_of(tmp_path: Path) -> None:
    c = tmp_path / "c.csv"
    c.write_text(CONS)
    assert main(["--root", str(tmp_path / "l"), "--constituents", str(c)]) == 2


def test_freeze_qty_header_checked_even_without_rows(tmp_path: Path) -> None:
    import pytest

    from tantra_data.cli.ingest_reference import parse_freeze_qty

    bad = tmp_path / "freeze.csv"
    bad.write_text("NAME,QTY\n")
    with pytest.raises(ValueError, match="SYMBOL,VOL_FRZ_QTY"):
        parse_freeze_qty(bad)
