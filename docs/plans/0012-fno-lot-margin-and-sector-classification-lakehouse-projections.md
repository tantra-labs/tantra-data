# Plan 0012: NSE F&O Contract/Lot Master, Index OHLCV & Sector/ETF Diversification Lakehouse Projections

**Status**: Proposed (Planning-Only — No Code Landed)
**Date**: 2026-11-28
**Target Scope**: `tantra_data/providers/`, `tantra_data/store/`, `tantra_data/service/bridge_exporter.py`
**Master Plan**: [`docs/plans/0024-autonomous-portfolio-aware-verifiable-research-platform.md`](../../../docs/plans/0024-autonomous-portfolio-aware-verifiable-research-platform.md) · Coordinates with [`0007-instrument-master-index-membership.md`](0007-instrument-master-index-membership.md)

## 0. Executive Summary & Objective

Provision the authoritative Lakehouse v3 reference and market projections required by Use Cases 1–3 so autonomous MCP/ACP agents never degrade to missing-data stubs during local EOD/research runs:
1. **NSE F&O Contract Master, Lot Sizes & EOD Option/Futures Bhavcopy (`UC2 — ₹10,000` options check)**: Populates `NFO` contracts, exact `lot_size` (`Quantity`), strike, expiry, settlement/close price, and OI into Lakehouse v3 (`CatalogInstrumentMaster` + `derivatives/`).
2. **NSE Broad/Sector Index Bars (`NIFTY 50`, `NIFTY BANK`, `INDIA VIX`, sector indices) & Liquid ETFs (`UC1` & `UC3`)**: Required for regime detection, benchmark `XIRR`/`TWRR` comparison, IV regime percentile, and low-cost ETF core sleeves.
3. **Point-in-Time `Sector` / `Industry` / `AssetClass` Bridge Projection (`UC1` & `UC3`)**: Required by `PortfolioValuationService` and `Constraint::GroupBounds` to detect single-point accumulation and verify diversification delta.

## 1. Context & Gaps Covered

- [`docs/gaps/0035-nse-fno-contract-lot-and-sector-benchmark-projections.md`](../gaps/0035-nse-fno-contract-lot-and-sector-benchmark-projections.md)
