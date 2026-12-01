# 0037 — Lakehouse v3 lacks continuous near-month futures 50-session OI series and minute-level option-chain timeseries commits

**Status**: open
**Filed**: 2026-11-30 — surfaced while shipping `Options Lab` and `Futures Lab` workbenches (`tantra-ui-web` design `0003`, plan `0019`) · **Kind**: missing-pipeline · **Severity**: medium

## What's missing

1. **Continuous near-month futures 50-session `(close, price_chg_pct, open_interest, oi_chg_pct)` projection**:
   - Plan `0012` (closed gap `0035`) exported `derivatives/open_interest` per dated `NFO` contract from the NSE UDiFF bhavcopy, but there is no continuous near-month rollover projection joining spot close, futures close, and aggregate near+next-month `open_interest` / `chg_in_oi` across contract expiries (`FUTIDX` / `FUTSTK`) over a 50-session rolling window.
   - Until this projection lands, `FuturesLabWorkbench` (`tantra-ui-web/src/lib/futures-lab.ts`) surfaces an explicit `ShieldCheck` provenance banner (`bars_participation_proxy`) rather than fabricating live futures OI history.
2. **Lakehouse v3 CAS commits for minute-level intraday option-chain (`PE − CE` OI diff, PCR, ATM straddle) & expired chains**:
   - `export_option_chain` (closed gap `0016`) writes unversioned `option_chain/{expiry}/YYYY-MM-DD-HHMM.parquet` files outside the Lakehouse v3 `ManifestStore` (`derivatives/intraday_chain`) and does not retain rolled/expired weekly index chains for historical theta-decay and OI-crossover replay in `OptionsLabWorkbench`.

## Why

Plan `0012` (`gap 0035`) targeted EOD contract-master (`lot_size`), index bars, and single-day `derivatives/open_interest` for `OptionsSuitabilityGate`; StockMojo-style 50-day rolling futures OI sentiment cycles and minute-by-minute intraday OI/straddle replay were added subsequently in `tantra-ui-web` (`Options Lab` & `Futures Lab`).

## How to close it

1. Add a pure-`Decimal` continuous futures rollover projection (`derivatives/futures_continuous_oi`) in `tantra_data/service/` aggregating near+next-month `open_interest` and `chg_in_oi` alongside underlying spot close (`Decimal128(38, 8)`), committed through `ManifestStore` (`snapshot-merge`, closed gap `0027`).
2. Promote `export_option_chain` into Lakehouse v3 CAS (`domain = "derivatives"`, `dataset = "intraday_chain"`) preserving expired weekly/monthly snapshots keyed by `(underlying_uid, expiry_date, chain_as_of)`.
3. Wire Rust readers in `tantra-market-store` (`tantra-market/docs/gaps/0020-options-intraday-oi-timeseries-and-futures-buildup-projections.md`) and REST/MCP endpoints in `tantra-runtime` (`tantra-runtime/docs/gaps/0046-derivatives-lab-oi-timeseries-and-futures-cycle-endpoints.md`).
