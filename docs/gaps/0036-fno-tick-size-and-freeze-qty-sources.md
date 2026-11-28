# 0036 — NSE F&O `tick_size` hardcoded and `freeze_qty` falls back to `lot_size`

**Status**: open
**Filed**: 2026-11-28 — while implementing plan [0012](../plans/0012-fno-lot-margin-and-sector-classification-lakehouse-projections.md) · **Kind**: hardcoded-workaround · **Severity**: medium

## What's stubbed or hardcoded

- `tantra_data/service/reference_projections.py` (`export_fo_contracts`) writes every `NFO`
  contract into `reference/instruments` with `tick_size = 0.05`. The UDiFF F&O bhavcopy carries
  no tick size, and NSE's per-contract tick sizes are not ingested.
- When no NSE quantity-freeze file is supplied (`--freeze-qty`), `freeze_qty` falls back to the
  contract's `lot_size`. This is conservative: the `tantra-exec` freeze slicer never exceeds the
  exchange limit, but it slices every order down to one lot.
- Index rows (`kind = "index"`) use `lot_size = 1`, `tick_size = 0.05`, `freeze_qty = 0`. Indices
  are not tradable, so these are placeholders.

## Why

The UDiFF F&O bhavcopy (`NewBrdLotQty`) and `fo_mktlots.csv` give lot sizes but not tick sizes
or freeze limits. NSE publishes those separately (contract master `NSE_FO_contract_*.csv`,
`qtyfreeze.xls`), and they were out of scope for plan 0012.

## How to close it

1. Ingest NSE's F&O contract master (tick size per contract) and the quantity-freeze file
   (`qtyfreeze.xls` → `SYMBOL, VOL_FRZ_QTY`) through the existing HTTP transport port.
2. Feed both into `ReferenceProjectionExporter.export_fo_contracts` and remove the constant and
   the `lot_size` fallback. Fail closed (raise) when a contract's tick size is unknown.
3. Add fixture-backed tests that assert the per-contract tick size and freeze quantity.
