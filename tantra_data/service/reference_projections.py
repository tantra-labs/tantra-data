"""Reference-data projections consumed by the Rust ``tantra-market-store`` readers.

Writes content-addressed (CAS) parquet objects and snapshot-merge commits for:

* ``reference/instruments`` - NFO F&O contracts and NSE index instruments
* ``market/bars`` - NFO (``FO``) and NSE ``INDEX`` daily bars (also mirrored as Hive files)
* ``derivatives/open_interest`` - NFO open interest per contract per date
* ``reference/classifications`` - sector / cap-bucket / asset-class rows
* ``reference/index_membership`` - point-in-time index constituent intervals

Symbol conventions: see :mod:`tantra_data.domain.fo_contracts` (F&O) and
:mod:`tantra_data.providers.nse_index_close` (indices). No floats: every price,
quantity, strike, lot and OI value is ``Decimal`` / Arrow decimal128.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime, time
from decimal import Decimal
from pathlib import Path

import polars as pl
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from tantra_data.adapters.cas_store import write_cas_object
from tantra_data.adapters.lakehouse_v3 import BARS_SCHEMA, bars_path, write_daily_bars
from tantra_data.adapters.manifest_store import SCHEMA_VERSION, ManifestStore
from tantra_data.domain.classification_projection import ClassificationRow
from tantra_data.domain.fo_contracts import FoContractDay, fo_symbol, monthly_expiries
from tantra_data.domain.index_membership_projection import IndexMembershipRow
from tantra_data.domain.lakehouse import ManifestEntry

_PIPELINE = "tantra-data.reference_projections"  # ref-name safe (no colon)
_D = pa.decimal128(18, 4)

# Stand-in for tantra-data/docs/gaps/0036-fno-tick-size-and-freeze-qty-sources.md
_FO_TICK = Decimal("0.05")
_INDEX_TICK = Decimal("0.05")

INSTRUMENTS_SCHEMA = pa.schema(
    [
        pa.field("symbol", pa.utf8(), nullable=False),
        pa.field("exchange", pa.utf8(), nullable=False),
        pa.field("kind", pa.utf8(), nullable=False),
        pa.field("currency", pa.utf8(), nullable=False),
        pa.field("lot_size", _D, nullable=False),
        pa.field("tick_size", _D, nullable=False),
        pa.field("freeze_qty", _D, nullable=False),
        pa.field("expiry", pa.utf8(), nullable=True),
        pa.field("strike", _D, nullable=True),
        pa.field("option_type", pa.utf8(), nullable=True),
        pa.field("underlying", pa.utf8(), nullable=True),
        pa.field("display_name", pa.utf8(), nullable=True),
        pa.field("effective_from", pa.date32(), nullable=False),
    ]
)
OPEN_INTEREST_SCHEMA = pa.schema(
    [
        pa.field("symbol", pa.utf8(), nullable=False),
        pa.field("exchange", pa.utf8(), nullable=False),
        pa.field("as_of", pa.utf8(), nullable=False),
        pa.field("open_interest", pa.decimal128(38, 4), nullable=False),
    ]
)
CLASSIFICATIONS_SCHEMA = pa.schema(
    [
        pa.field("as_of", pa.date32(), nullable=False),
        pa.field("exchange", pa.utf8(), nullable=False),
        pa.field("symbol", pa.utf8(), nullable=False),
        pa.field("series", pa.utf8(), nullable=True),
        pa.field("isin", pa.utf8(), nullable=True),
        pa.field("asset_class", pa.utf8(), nullable=False),
        pa.field("sector", pa.utf8(), nullable=True),
        pa.field("industry", pa.utf8(), nullable=True),
        pa.field("market_cap_bucket", pa.utf8(), nullable=True),
        pa.field("source", pa.utf8(), nullable=False),
    ]
)
INDEX_MEMBERSHIP_SCHEMA = pa.schema(
    [
        pa.field("index_id", pa.utf8(), nullable=False),
        pa.field("display_name", pa.utf8(), nullable=True),
        pa.field("exchange", pa.utf8(), nullable=False),
        pa.field("symbol", pa.utf8(), nullable=False),
        pa.field("series", pa.utf8(), nullable=True),
        pa.field("isin", pa.utf8(), nullable=True),
        pa.field("sector", pa.utf8(), nullable=True),
        pa.field("from_date", pa.date32(), nullable=False),
        pa.field("to_date", pa.date32(), nullable=True),
        pa.field("weight", _D, nullable=True),
        pa.field("source", pa.utf8(), nullable=False),
    ]
)
_BARS_FRAME_SCHEMA: dict[str, pl.DataType | type[pl.DataType]] = {
    "instrument_uid": pl.Utf8,
    "symbol": pl.Utf8,
    "series": pl.Utf8,
    "trade_date": pl.Date,
    "open": pl.Decimal(18, 4),
    "high": pl.Decimal(18, 4),
    "low": pl.Decimal(18, 4),
    "close": pl.Decimal(18, 4),
    "prev_close": pl.Decimal(18, 4),
    "volume": pl.Decimal(18, 4),
    "turnover": pl.Decimal(18, 4),
    "trades": pl.Int64,
    "source": pl.Utf8,
}


def _day_bounds(lo: date, hi: date) -> tuple[datetime, datetime]:
    return (
        datetime.combine(lo, time.min, tzinfo=UTC),
        datetime.combine(hi, time.max, tzinfo=UTC),
    )


def _q4(v: Decimal) -> Decimal:
    return v.quantize(Decimal("0.0001"))


class ReferenceProjectionExporter:
    """Exports F&O / index / classification projections into the lakehouse."""

    def __init__(self, root: Path, manifest: ManifestStore) -> None:
        self._root = Path(root)
        self._manifest = manifest

    # -- helpers ---------------------------------------------------------------------------
    def _commit(self, summary: str, as_of: date, entries: list[ManifestEntry]) -> None:
        parent = self._manifest.resolve_ref("main")
        self._manifest.commit(
            summary,
            as_of_ist=as_of,
            schema_version=SCHEMA_VERSION,
            entries=sorted(entries, key=lambda e: (e.min_ts, e.max_ts)),
            parent=parent,
            pipeline=_PIPELINE,
        )

    def _entry(
        self,
        table: pa.Table,
        *,
        domain: str,
        dataset: str,
        exchange: str | None,
        asset_class: str | None,
        timeframe: str | None,
        time_bucket: str,
        sort_cols: Sequence[str],
        sort_label: str,
        lo: datetime,
        hi: datetime,
    ) -> ManifestEntry:
        sha = write_cas_object(table, sort_key=list(sort_cols), root=self._manifest.root)
        return ManifestEntry(
            domain=domain,
            dataset=dataset,
            exchange=exchange,
            asset_class=asset_class,
            timeframe=timeframe,
            time_bucket=time_bucket,
            object_sha=sha,
            min_ts=lo,
            max_ts=hi,
            row_count=table.num_rows,
            sort_key=sort_label,
        )

    def _year_bars_entry(
        self, year: int, *, exchange: str, hive_class: str, label: str
    ) -> ManifestEntry:
        path = bars_path(self._root, year, exchange=exchange, asset_class=hive_class)
        table = pq.read_table(path).cast(BARS_SCHEMA)
        mm = pc.min_max(table["ts"]).as_py()
        return self._entry(
            table,
            domain="market",
            dataset="bars",
            exchange=exchange,
            asset_class=label,
            timeframe="1d",
            time_bucket=f"year={year}",
            sort_cols=["instrument_uid", "ts"],
            sort_label="(instrument_uid, ts)",
            lo=mm["min"],
            hi=mm["max"],
        )

    # -- F&O -------------------------------------------------------------------------------
    def export_fo_contracts(
        self,
        contracts: Sequence[FoContractDay],
        *,
        freeze_qty: Mapping[str, Decimal] | None = None,
    ) -> dict[str, int]:
        """Commit instruments, daily bars and open interest, one commit per trade date."""
        totals = {"instruments": 0, "bars": 0, "open_interest": 0}
        by_date: dict[date, list[FoContractDay]] = {}
        for c in contracts:
            by_date.setdefault(c.trade_date, []).append(c)
        freeze = freeze_qty or {}
        for day in sorted(by_date):
            rows = by_date[day]
            # Monthly vs weekly is decided per trade date: an NSE bhavcopy is one session
            # and always lists the month's last (monthly) expiry, so a day's rows suffice.
            monthly = monthly_expiries(rows)
            named = sorted(
                ((fo_symbol(c, monthly=(c.underlying, c.expiry) in monthly), c) for c in rows),
                key=lambda t: t[0],
            )
            seen: set[str] = set()
            for sym, _ in named:
                if sym in seen:
                    raise ValueError(f"duplicate F&O symbol {sym} on {day}")
                seen.add(sym)
            lo, hi = _day_bounds(day, day)

            inst: dict[str, list[object]] = {n: [] for n in INSTRUMENTS_SCHEMA.names}
            for sym, c in named:
                # tick/freeze fallback: docs/gaps/0036-fno-tick-size-and-freeze-qty-sources.md
                opt = c.option_type
                name = (
                    f"{c.underlying} {c.expiry:%d %b %Y} {c.strike:f} {opt}"
                    if c.is_option and c.strike is not None
                    else f"{c.underlying} {c.expiry:%d %b %Y} FUT"
                )
                values: dict[str, object] = {
                    "symbol": sym,
                    "exchange": "NFO",
                    "kind": c.kind,
                    "currency": "INR",
                    "lot_size": _q4(c.lot_size),
                    "tick_size": _FO_TICK,
                    # freeze_qty falls back to lot_size when no NSE freeze file covers the
                    # underlying (conservative: never exceeds the exchange limit) — gap 0036.
                    "freeze_qty": _q4(freeze.get(c.underlying, c.lot_size)),
                    "expiry": c.expiry.isoformat(),
                    "strike": None if c.strike is None else _q4(c.strike),
                    "option_type": opt,
                    "underlying": c.underlying,
                    "display_name": name,
                    "effective_from": day,
                }
                for k, v in values.items():
                    inst[k].append(v)
            inst_tbl = pa.table(inst, schema=INSTRUMENTS_SCHEMA)

            bars = pl.DataFrame(
                [
                    {
                        "instrument_uid": f"NFO:{sym}",
                        "symbol": sym,
                        "series": "OPT" if c.is_option else "FUT",
                        "trade_date": day,
                        "open": _q4(c.open),
                        "high": _q4(c.high),
                        "low": _q4(c.low),
                        "close": _q4(c.close),
                        "prev_close": None,
                        "volume": _q4(c.volume),
                        "turnover": _q4(c.turnover),
                        "trades": None,
                        "source": "udiff",
                    }
                    for sym, c in named
                ],
                schema=_BARS_FRAME_SCHEMA,
            )
            write_daily_bars(self._root, bars, exchange="NFO", asset_class="fo")

            oi_tbl = pa.table(
                {
                    "symbol": [s for s, _ in named],
                    "exchange": ["NFO"] * len(named),
                    "as_of": [day.isoformat()] * len(named),
                    "open_interest": [
                        c.open_interest.quantize(Decimal("0.0001")) for _, c in named
                    ],
                },
                schema=OPEN_INTEREST_SCHEMA,
            )
            entries = [
                self._entry(
                    inst_tbl,
                    domain="reference",
                    dataset="instruments",
                    exchange="NFO",
                    asset_class="FO",
                    timeframe=None,
                    time_bucket=f"date={day}",
                    sort_cols=["symbol"],
                    sort_label="(symbol)",
                    lo=lo,
                    hi=hi,
                ),
                self._year_bars_entry(day.year, exchange="NFO", hive_class="fo", label="FO"),
                self._entry(
                    oi_tbl,
                    domain="derivatives",
                    dataset="open_interest",
                    exchange="NFO",
                    asset_class=None,
                    timeframe=None,
                    time_bucket=f"date={day}",
                    sort_cols=["symbol"],
                    sort_label="(symbol)",
                    lo=lo,
                    hi=hi,
                ),
            ]
            self._commit(f"fo contracts {day}", day, entries)
            totals["instruments"] += inst_tbl.num_rows
            totals["bars"] += bars.height
            totals["open_interest"] += oi_tbl.num_rows
        return totals

    # -- indices ---------------------------------------------------------------------------
    def export_index_bars(self, frame: pl.DataFrame) -> int:
        """Commit index daily bars and one ``kind=index`` instrument row per index.

        Indices are not tradable: lot 1, tick 0.05, freeze_qty 0 (gap 0036).
        """
        if frame.height == 0:
            return 0
        names = {
            s: n
            for s, n in frame.select("symbol", "index_name").unique(subset="symbol").iter_rows()
        }
        bars = frame.drop("index_name")
        write_daily_bars(self._root, bars, exchange="NSE", asset_class="index")
        years = sorted({d.year for d in bars["trade_date"].to_list()})
        max_day: date = bars["trade_date"].max()  # type: ignore[assignment]
        entries = [
            self._year_bars_entry(y, exchange="NSE", hive_class="index", label="INDEX")
            for y in years
        ]
        syms = sorted(names)
        inst = {
            "symbol": syms,
            "exchange": ["NSE"] * len(syms),
            "kind": ["index"] * len(syms),
            "currency": ["INR"] * len(syms),
            "lot_size": [Decimal(1)] * len(syms),
            "tick_size": [_INDEX_TICK] * len(syms),
            "freeze_qty": [Decimal(0)] * len(syms),  # gap 0036: indices are not tradable
            "expiry": [None] * len(syms),
            "strike": [None] * len(syms),
            "option_type": [None] * len(syms),
            "underlying": [None] * len(syms),
            "display_name": [names[s] for s in syms],
            "effective_from": [max_day] * len(syms),
        }
        lo, hi = _day_bounds(max_day, max_day)
        entries.append(
            self._entry(
                pa.table(inst, schema=INSTRUMENTS_SCHEMA),
                domain="reference",
                dataset="instruments",
                exchange="NSE",
                asset_class="INDEX",
                timeframe=None,
                time_bucket=f"date={max_day}",
                sort_cols=["symbol"],
                sort_label="(symbol)",
                lo=lo,
                hi=hi,
            )
        )
        self._commit(f"index bars through {max_day}", max_day, entries)
        return int(bars.height)

    # -- classifications -------------------------------------------------------------------
    def export_classifications(self, rows: Sequence[ClassificationRow], *, as_of: date) -> int:
        """Commit the classification snapshot for ``as_of`` and mirror it as a Hive file."""
        if not rows:
            return 0
        ordered = sorted(rows, key=lambda r: (r.exchange, r.symbol))
        table = pa.table(
            {
                "as_of": [as_of] * len(ordered),
                "exchange": [r.exchange for r in ordered],
                "symbol": [r.symbol for r in ordered],
                "series": [r.series for r in ordered],
                "isin": [r.isin for r in ordered],
                "asset_class": [r.asset_class for r in ordered],
                "sector": [r.sector for r in ordered],
                "industry": [r.industry for r in ordered],
                "market_cap_bucket": [r.market_cap_bucket for r in ordered],
                "source": [r.source for r in ordered],
            },
            schema=CLASSIFICATIONS_SCHEMA,
        )
        mirror = (
            self._root / "reference" / "classifications" / f"date={as_of}" / "part-0000.parquet"
        )
        mirror.parent.mkdir(parents=True, exist_ok=True)
        pq.write_table(table, mirror)
        lo, hi = _day_bounds(as_of, as_of)
        entry = self._entry(
            table,
            domain="reference",
            dataset="classifications",
            exchange=None,
            asset_class=None,
            timeframe=None,
            time_bucket=f"date={as_of}",
            sort_cols=["exchange", "symbol"],
            sort_label="(exchange, symbol)",
            lo=lo,
            hi=hi,
        )
        self._commit(f"classifications {as_of}", as_of, [entry])
        return int(table.num_rows)

    # -- index membership ------------------------------------------------------------------
    def export_index_memberships(self, rows: Sequence[IndexMembershipRow], *, as_of: date) -> int:
        """Commit the point-in-time index membership snapshot for ``as_of`` and mirror to Hive."""
        if not rows:
            return 0
        ordered = sorted(rows, key=lambda r: (r.index_id, r.exchange, r.symbol, r.from_date))
        table = pa.table(
            {
                "index_id": [r.index_id for r in ordered],
                "display_name": [r.display_name for r in ordered],
                "exchange": [r.exchange for r in ordered],
                "symbol": [r.symbol for r in ordered],
                "series": [r.series for r in ordered],
                "isin": [r.isin for r in ordered],
                "sector": [r.sector for r in ordered],
                "from_date": [r.from_date for r in ordered],
                "to_date": [r.to_date for r in ordered],
                "weight": [None if r.weight is None else _q4(r.weight) for r in ordered],
                "source": [r.source for r in ordered],
            },
            schema=INDEX_MEMBERSHIP_SCHEMA,
        )
        mirror = (
            self._root / "reference" / "index_membership" / f"date={as_of}" / "part-0000.parquet"
        )
        mirror.parent.mkdir(parents=True, exist_ok=True)
        pq.write_table(table, mirror)
        lo, hi = _day_bounds(as_of, as_of)
        entry = self._entry(
            table,
            domain="reference",
            dataset="index_membership",
            exchange=None,
            asset_class=None,
            timeframe=None,
            time_bucket=f"date={as_of}",
            sort_cols=["index_id", "exchange", "symbol", "from_date"],
            sort_label="(index_id, exchange, symbol, from_date)",
            lo=lo,
            hi=hi,
        )
        self._commit(f"index_membership {as_of}", as_of, [entry])
        return int(table.num_rows)
