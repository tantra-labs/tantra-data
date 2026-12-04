"""``tantra-ingest-reference``: ingest F&O, index and classification reference data."""

from __future__ import annotations

import argparse
import csv
import io
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

import polars as pl

from tantra_data.adapters.manifest_store import ManifestStore
from tantra_data.domain.classification_projection import ClassificationRow, merge_classifications
from tantra_data.domain.fo_contracts import FoContractDay
from tantra_data.domain.index_membership_projection import (
    IndexMembershipRow,
    merge_index_memberships,
)
from tantra_data.providers.fo_bhavcopy import LotKey, parse_fo_mktlots, parse_fo_udiff
from tantra_data.providers.nse_classification import (
    parse_etf_list,
    parse_index_constituents,
    parse_index_membership_csv,
)
from tantra_data.providers.nse_index_close import parse_index_close
from tantra_data.service.reference_projections import ReferenceProjectionExporter


def parse_freeze_qty(path: Path) -> dict[str, Decimal]:
    """Parse a ``SYMBOL,VOL_FRZ_QTY`` CSV (header case-insensitive)."""
    reader = csv.DictReader(io.StringIO(path.read_text(encoding="utf-8-sig")))
    header = {(n or "").strip().upper() for n in reader.fieldnames or []}
    if not {"SYMBOL", "VOL_FRZ_QTY"} <= header:
        raise ValueError("freeze qty file needs SYMBOL,VOL_FRZ_QTY header")
    out: dict[str, Decimal] = {}
    for i, raw in enumerate(reader, start=2):
        row = {(k or "").strip().upper(): (v or "").strip() for k, v in raw.items()}
        if "SYMBOL" not in row or "VOL_FRZ_QTY" not in row:
            raise ValueError("freeze qty file needs SYMBOL,VOL_FRZ_QTY header")
        try:
            out[row["SYMBOL"].upper()] = Decimal(row["VOL_FRZ_QTY"])
        except InvalidOperation as exc:
            raise ValueError(f"line {i}: bad VOL_FRZ_QTY {row['VOL_FRZ_QTY']!r}") from exc
    return out


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="tantra-ingest-reference", description=__doc__)
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--fo-udiff", type=Path, action="append", default=[])
    p.add_argument("--fo-mktlots", type=Path)
    p.add_argument("--freeze-qty", type=Path)
    p.add_argument("--index-close", type=Path, action="append", default=[])
    p.add_argument("--constituents", action="append", default=[], metavar="FILE[:BUCKET]")
    p.add_argument(
        "--index-membership",
        action="append",
        default=[],
        metavar="INDEX_ID=FILE[:DISPLAY_NAME]",
        help="Constituent CSV exported to reference/index_membership",
    )
    p.add_argument("--membership-from", type=date.fromisoformat)
    p.add_argument("--membership-to", type=date.fromisoformat)
    p.add_argument("--etf-list", type=Path)
    p.add_argument("--as-of", type=date.fromisoformat)
    return p


def _parse_membership_spec(spec: str) -> tuple[str, Path, str | None]:
    idx_id, sep, rest = spec.partition("=")
    if not sep or not idx_id.strip() or not rest.strip():
        raise ValueError(
            f"invalid --index-membership {spec!r}; expected INDEX_ID=FILE[:DISPLAY_NAME]"
        )
    file_part, _, display = rest.partition(":")
    return idx_id.strip(), Path(file_part.strip()), display.strip() or None


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    args = _build_parser().parse_args(argv)
    wants_class = bool(args.constituents) or args.etf_list is not None
    wants_membership = bool(args.index_membership)
    if (wants_class or wants_membership) and args.as_of is None:
        print("error: --as-of is required with --constituents/--etf-list/--index-membership")
        return 2
    manifest = ManifestStore(args.root)
    exporter = ReferenceProjectionExporter(args.root, manifest)

    if args.fo_udiff:
        lots: dict[LotKey, Decimal] = parse_fo_mktlots(args.fo_mktlots) if args.fo_mktlots else {}
        freeze = parse_freeze_qty(args.freeze_qty) if args.freeze_qty else None
        contracts: list[FoContractDay] = []
        for f in args.fo_udiff:
            contracts.extend(parse_fo_udiff(f, lot_overrides=lots))
        print(f"fo: {exporter.export_fo_contracts(contracts, freeze_qty=freeze)}")

    if args.index_close:
        frames = [parse_index_close(f) for f in args.index_close]
        print(f"index bars: {exporter.export_index_bars(pl.concat(frames))} rows")

    if wants_class:
        assert args.as_of is not None
        rows: list[ClassificationRow] = []
        for spec in args.constituents:
            path, _, bucket = spec.partition(":")
            rows.extend(
                parse_index_constituents(
                    Path(path),
                    as_of=args.as_of,
                    cap_bucket=bucket or None,
                    source_name=Path(path).name,
                )
            )
        if args.etf_list:
            rows.extend(
                parse_etf_list(args.etf_list, as_of=args.as_of, source_name=args.etf_list.name)
            )
        n = exporter.export_classifications(merge_classifications(rows), as_of=args.as_of)
        print(f"classifications: {n} rows")

    if wants_membership:
        assert args.as_of is not None
        from_day = args.membership_from or args.as_of
        memberships: list[IndexMembershipRow] = []
        for spec in args.index_membership:
            idx_id, file_path, display_name = _parse_membership_spec(spec)
            memberships.extend(
                parse_index_membership_csv(
                    file_path,
                    index_id=idx_id,
                    display_name=display_name,
                    from_date=from_day,
                    to_date=args.membership_to,
                    source_name=file_path.name,
                )
            )
        n = exporter.export_index_memberships(
            merge_index_memberships(memberships),
            as_of=args.as_of,
        )
        print(f"index_membership: {n} rows")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
