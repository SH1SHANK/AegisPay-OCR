# Phase 1 Verification Report

**Command:** `python scripts/check_phase1.py`  
**Corpus:** 12 invoices (14 pages) from `AegisPay_Synthetic_Dataset_v2` across all 6 templates (5 digital PDFs, 5 scanned 130 DPI PNGs, 2 two-page digital PDFs) + `samples/synthetic_inr_fixture.{pdf,png}`.  
**Hardware:** macOS `arm64` (10 CPU cores), CPU-only ONNX Runtime (`ocria-nano@1.0.0`).

## Summary Metrics

- **Average warm latency:** `84.3 ms/page`
- **Line-item row count match:** `38/38` rows (`100.0%`)
  - `description`: `38/38` (`100.0%`)
  - `quantity`: `36/38` (`94.7%`)
  - `unit_price`: `38/38` (`100.0%`)
  - `line_total`: `38/38` (`100.0%`)

| Scalar Field | Match | Rate |
| :--- | :---: | :---: |
| `vendor_name` | `12/12` | `100.0%` |
| `vendor_tax_id` | `8/12` | `66.7%` |
| `buyer_name` | `12/12` | `100.0%` |
| `buyer_tax_id` | `12/12` | `100.0%` |
| `invoice_number` | `11/12` | `91.7%` |
| `invoice_date` | `11/12` | `91.7%` |
| `due_date` | `12/12` | `100.0%` |
| `po_number` | `12/12` | `100.0%` |
| `currency` | `12/12` | `100.0%` |
| `subtotal` | `12/12` | `100.0%` |
| `tax_rate` | `12/12` | `100.0%` |
| `tax_amount` | `12/12` | `100.0%` |
| `discount` | `6/12` | `50.0%` |
| `shipping_cost` | `12/12` | `100.0%` |
| `total_amount` | `12/12` | `100.0%` |

## Synthetic `₹` Fixture Check

- **PDF (`71.9 ms`):** `currency='INR'`, `subtotal='₹ 1,23,456.78'`, `cgst='₹ 11,111.11'`, `sgst='₹ 11,111.11'`, `igst='₹ 0.00'`, `total='₹ 1,45,679.00'`, `items=2`
- **PNG (`151.2 ms`):** `currency='INR'`, `subtotal='₹ 1,23,456.78'`, `cgst='₹ 11,111.11'`, `sgst='₹11,111.11'`, `igst='₹ 0.00'`, `total='₹1,45,679.00'`, `items=2`

## Known Phase 1 Misses (Targets for Phase 2)

1. **Discount sign / OCR prefix (6):** Raw extraction preserves `-USD 38.23` / `-INR 456.19` (and `HINR 902.91` on `DOC-00015` PNG) vs unsigned CSV ground truth.
2. **`modern_minimal` omits `vendor_tax_id` (2):** `DOC-00008` and `DOC-00012` do not render vendor tax IDs on the page.
3. **GSTIN OCR confusions (2):** `Z` → `2` on `DOC-00026` (`30BBANA7637Y124`), `1` → `I` on `DOC-00006` (`18VCKXT6319ZIZ8`).
4. **Dropped single-digit `quantity=1` on 130 DPI PNGs (2):** `DOC-00026` (`line_items[0]`) and `DOC-00012` (`line_items[1]`).
5. **Courier-font PNG header misses (2):** `DOC-00026` (`compact_ledger` PNG) missed `invoice_number` and `invoice_date`.
