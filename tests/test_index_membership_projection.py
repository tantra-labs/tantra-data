"""Tests for point-in-time ``reference/index_membership`` projection export and CLI."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from tantra_data.adapters.manifest_store import ManifestStore
from tantra_data.cli.ingest_reference import main
from tantra_data.domain.index_membership_projection import (
    IndexMembershipRow,
    merge_index_memberships,
    normalize_index_id,
)
from tantra_data.providers.nse_classification import (
    ClassificationSourceError,
    parse_index_membership_csv,
)
from tantra_data.service.reference_projections import (
    INDEX_MEMBERSHIP_SCHEMA,
    ReferenceProjectionExporter,
)

SAMPLE_INDEX_CSV = (
    "Company Name,Industry,Symbol,Series,ISIN Code,Weightage(%)\n"
    "Reliance Industries Ltd.,Oil Gas & Consumable Fuels,RELIANCE,EQ,INE002A01018,9.85\n"
    "HDFC Bank Ltd.,Financial Services,HDFCBANK,EQ,INE040A01034,11.20\n"
)


def _table(root: Path, sha: str) -> pa.Table:
    return pq.read_table(root / "objects" / "sha256" / sha[:2] / f"{sha}.parquet")


def test_normalize_and_interval_semantics() -> None:
    assert normalize_index_id("Nifty-200 Alpha 30") == "nifty_200_alpha_30"
    row = IndexMembershipRow(
        index_id="nifty50",
        display_name="Nifty 50",
        exchange="NSE",
        symbol="RELIANCE-EQ",
        series="EQ",
        isin="INE002A01018",
        sector="Energy",
        from_date=date(2024, 1, 1),
        to_date=date(2025, 1, 1),
        weight=Decimal("9.5"),
        source="ind_nifty50list.csv",
    )
    assert not row.active_on(date(2023, 12, 31))
    assert row.active_on(date(2024, 1, 1))
    assert row.active_on(date(2024, 12, 31))
    assert not row.active_on(date(2025, 1, 1))

    with pytest.raises(ValueError, match="overlapping"):
        merge_index_memberships(
            [
                row,
                IndexMembershipRow(
                    index_id="nifty50",
                    display_name="Nifty 50",
                    exchange="NSE",
                    symbol="RELIANCE-EQ",
                    series="EQ",
                    isin=None,
                    sector=None,
                    from_date=date(2024, 6, 1),
                    to_date=None,
                    weight=None,
                    source="ind_nifty50list.csv",
                ),
            ]
        )


def test_parse_and_export_index_membership_projection(tmp_path: Path) -> None:
    rows = parse_index_membership_csv(
        SAMPLE_INDEX_CSV,
        index_id="nifty50",
        display_name="Nifty 50",
        from_date=date(2026, 11, 27),
        source_name="ind_nifty50list.csv",
    )
    assert [r.symbol for r in rows] == ["RELIANCE-EQ", "HDFCBANK-EQ"]
    assert rows[0].weight == Decimal("9.85")

    manifest = ManifestStore(tmp_path)
    exporter = ReferenceProjectionExporter(tmp_path, manifest)
    written = exporter.export_index_memberships(
        merge_index_memberships(rows),
        as_of=date(2026, 11, 27),
    )
    assert written == 2

    head = manifest.resolve_ref("main")
    assert head is not None
    entries = manifest.entries_for_commit(head.commit_sha)
    entry = next(e for e in entries if (e.domain, e.dataset) == ("reference", "index_membership"))
    assert entry.row_count == 2
    assert (tmp_path / "reference/index_membership/date=2026-11-27/part-0000.parquet").exists()

    tbl = _table(tmp_path, entry.object_sha)
    assert tbl.schema.names == INDEX_MEMBERSHIP_SCHEMA.names
    records = tbl.to_pylist()
    assert [r["symbol"] for r in records] == ["HDFCBANK-EQ", "RELIANCE-EQ"]
    assert records[0]["weight"] == Decimal("11.2000")


def test_parse_index_membership_rejects_bad_weight(tmp_path: Path) -> None:
    bad_csv = "Symbol,Series,ISIN Code,Industry,Weightage(%)\nRELIANCE,EQ,INE002A01018,Energy,NaN\n"
    with pytest.raises(ClassificationSourceError, match="weight"):
        parse_index_membership_csv(
            bad_csv,
            index_id="nifty50",
            from_date=date(2026, 11, 27),
            source_name="bad.csv",
        )


def test_cli_ingests_index_membership(tmp_path: Path) -> None:
    csv_path = tmp_path / "ind_nifty50list.csv"
    csv_path.write_text(SAMPLE_INDEX_CSV)
    lake = tmp_path / "lake"
    rc = main(
        [
            "--root",
            str(lake),
            "--index-membership",
            f"nifty50={csv_path}:Nifty 50",
            "--as-of",
            "2026-11-27",
        ]
    )
    assert rc == 0
    manifest = ManifestStore(lake)
    head = manifest.resolve_ref("main")
    assert head is not None
    entries = manifest.entries_for_commit(head.commit_sha)
    assert any(e.domain == "reference" and e.dataset == "index_membership" for e in entries)
