# Architecture & Design Decisions

## Pipeline Overview

```text
PDF / PNG(s)
   │
   ▼
InvoiceParser (src/parser.py)
   │  LiteParse(ocr_backend="ocria-nano") -> PageTokens (text_items + VisualRows)
   ▼
extract_invoice (src/extractor.py)
   │  Two-column split, label-proximity matching, header-anchored table columns
   ▼
InvoiceExtraction (src/schema.py)
      Raw/lightly cleaned fields + BBox & OCR confidence provenance
```

## Key Design Decisions

1. **Operate on `text_items`, not `pages[i].text` or `merged_table`:**
   - `pages[i].text` discards bounding boxes and per-token OCR confidence.
   - LayoutNet's `merged_table` block over-groups two-column invoice headers (`Bill To:` / `Invoice Details:`), line items, and summary totals into a single table on `AegisPay_Synthetic_Dataset_v2` templates.
   - `InvoiceParser` extracts `text_items` (`text, x, y, width, height, confidence`) and groups them into `VisualRow`s using an adaptive `y`-center tolerance (`max(4.0, 0.45 * median_height)`).

2. **Two-Column Header & Wide-Font Handling:**
   - The header band above the line-item table is split into left (`Bill To:`) and right (`Invoice Details:`) columns anchored on `Invoice Details:` (fallback `0.45 * page_width`).
   - Metadata regexes (`Invoice No:`, `PO Reference:`, `Date:`, `Due:`) scan all header-body rows so wide-font merges (e.g., Courier in `compact_ledger`) are still captured.

3. **Header-Anchored Table Columns & Skewed-Row Pairing:**
   - Table column `x`-ranges are derived dynamically on each page from header anchors (`Description`, `Qty`/`Quantity`, `Unit Price`/`Rate`, `Line Total`/`Amount`), continuing cleanly across page breaks.
   - On slightly rotated scans where a line-item description sits one visual row above its numeric columns, `extract_invoice` merges the skewed-row pair into a single `LineItem`.

4. **Default OCR Flags:**
   - Smoke checks on `DOC-00001_p1.png` showed `preserve_very_small_text=True` and `ocr_despeckle_scans=True` did not recover dropped single-digit quantities on 130 DPI scans (`118.4–119.5 ms` vs `118.7 ms` baseline). Arithmetic recovery (`qty = line_total / unit_price`) is deferred to Phase 2.
