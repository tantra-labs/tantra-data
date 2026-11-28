# 0035 — Lakehouse lacks NSE F&O contract/lot master, index OHLCV (`NIFTY 50` / `INDIA VIX`), and Rust sector/ETF classification projections

**Status**: open
**Area**: `tantra_data` (derivatives / reference / bridge_exporter)
**Plan**: [`0012`](../plans/0012-fno-lot-margin-and-sector-classification-lakehouse-projections.md) (root [`0024`](../../../docs/plans/0024-autonomous-portfolio-aware-verifiable-research-platform.md), root gap [`0032`](../../../docs/gaps/0032-missing-cashflow-sip-simulation-and-options-capital-suitability.md))

## What's missing

1. **Zero `NFO` contracts in runtime instrument master**: `CatalogInstrumentMaster` currently loads 3,768 NSE cash equities and `0` F&O contracts (`docs/design/0005` P2), leaving `fo_contracts`, `options_chain`, and `OptionsSuitabilityGate` (`lot_size × ask <= ₹10,000`) without offline/EOD NSE F&O bhavcopy contracts and lot sizes.
2. **Missing index OHLCV & `INDIA VIX` daily series in Lakehouse v3**: Regime gates, `1σ` IV vs historical VIX comparisons, and `NIFTY 50` benchmark `XIRR` comparisons lack standardized `NSE:NIFTY50-INDEX` / `NSE:INDIAVIX-INDEX` v3 partitions.
3. **Missing Rust-readable `reference/classifications` Parquet projection**: `PortfolioConcentrationGate` (`tantra-risk` gap `0017`) and `Constraint::GroupBounds` (`tantra-ledger` gap `0023`) require point-in-time `InstrumentId -> (Sector, Industry, MarketCapBucket, AssetClass)` exported via `LakehouseBridgeExporter`.

## Why

Equity cash bhavcopy (`gap 0004`) and Lakehouse v3 CAS (`gap 0025`/`0027`) shipped before F&O UDiFF bhavcopy + lot-master and sector classification bridge exports were prioritized.

## How to close it

1. Add NSE UDiFF F&O bhavcopy + `fo_mktlots` lot-size ingestion (`Decimal128` strikes/prices/quantities, zero float intermediates per `gap 0034`) and export `NFO` contracts into `CatalogInstrumentMaster` + `derivatives/bars`.
2. Add NSE index EOD (`NIFTY 50`, `NIFTY NEXT 50`, `NIFTY BANK`, `INDIA VIX`, sector indices) + liquid NSE ETF universe tagging into Lakehouse v3.
3. Export `reference/classifications` through `LakehouseBridgeExporter` using snapshot-merge commits (`gap 0027`), with `ManifestResolver` reader support in `tantra-market-store`.
