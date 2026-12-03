"""NSE daily price-band ingestion CLI (tantra-runtime gap 0039)."""

from __future__ import annotations

import argparse
import sys
from datetime import date, datetime
from zoneinfo import ZoneInfo

from tantra_data.providers.price_bands import ingest_price_bands
from tantra_data.service.bridge_exporter import LakehouseBridgeExporter


def main(argv: list[str] | None = None) -> int:
    """Fetch bands, write ``{root}/price_bands/<date>.parquet``; 0 ok, 1 failure."""
    parser = argparse.ArgumentParser(
        prog="ingest-price-bands",
        description="Ingest NSE daily equity price bands into the lakehouse.",
    )
    parser.add_argument("--root", required=True, help="Lakehouse root directory")
    parser.add_argument(
        "--trade-date", default=None, help="Session YYYY-MM-DD (default: today IST)"
    )
    parser.add_argument("--prev-session", required=True, help="Previous trading session YYYY-MM-DD")
    args = parser.parse_args(argv)

    try:
        trade_date = (
            date.fromisoformat(args.trade_date)
            if args.trade_date
            else datetime.now(ZoneInfo("Asia/Kolkata")).date()
        )
        prev_session = date.fromisoformat(args.prev_session)
        records, skipped = ingest_price_bands(trade_date, prev_session)
        if not records:
            print(
                f"Price-band ingestion failed: no bands produced for previous session "
                f"{prev_session} (holiday or empty bhavcopy?)",
                file=sys.stderr,
            )
            return 1
        LakehouseBridgeExporter().export_price_bands(args.root, records)
    except (RuntimeError, OSError, ValueError) as exc:  # network / vendor / parse
        print(f"Price-band ingestion failed: {exc}", file=sys.stderr)
        return 1
    print(f"Wrote {len(records)} price bands, skipped {len(skipped)} without a previous close")
    return 0


if __name__ == "__main__":
    sys.exit(main())
