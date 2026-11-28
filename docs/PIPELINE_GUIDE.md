# AegisPay-OCR Pipeline Guide

This guide walks through the exact runtime stages executed when you run `parse_invoice(path)` or `aegispay-ocr <path>`.

---

## Stage 1 — Document Loading (`pipeline.py` & `parser.py`)

`InvoicePipeline.process_file(path)` validates that the target file exists and has an extension in `SUPPORTED_EXTENSIONS`:

```python
{".pdf", ".png", ".jpg", ".jpeg", ".tiff", ".webp"}
```

For batch runs (`InvoicePipeline.process_directory(dir_path)`), the pipeline reuses a single `InvoiceParser` instance so the `ocria-nano` ONNX session is loaded once per process rather than once per file.

---

## Stage 2 — Document Parsing & Rasterisation (`parser.py`)

`InvoiceParser.parse(path)` delegates directly to `LiteParse(ocr_backend="ocria-nano").parse(str(src))`:

- **Born-digital PDFs:** LiteParse extracts embedded PDF text items directly. In this mode, `Token.confidence` is `None`.
- **Images & scanned PDFs:** LiteParse rasterises PDF pages internally and runs the `ocria-nano` OCR model, returning word bounding boxes and `float` confidence scores.

Each LiteParse item is converted into a `Token(text, bbox=BBox(x, y, width, height), confidence)`.

---

## Stage 3 — Visual Row Grouping (`parser.py`)

`group_into_rows(tokens)` sorts tokens top-to-bottom and clusters tokens whose vertical centres fall within a row-height tolerance into `VisualRow(y_center, y_top, y_bottom, tokens)` objects, with tokens inside each row sorted left-to-right by `x`.

This converts unstructured OCR boxes into a reading-order grid without losing exact `(x, y, width, height)` coordinates.

---

## Stage 4 — Spatial Field & Table Extraction (`extractor.py`)

`extract_invoice(doc)` operates on `ParsedDocument` in four sub-steps:

1. **Two-Column Header Splitting (`_split_two_column_tokens`):** Detects side-by-side vendor/buyer blocks using horizontal x-gaps so left-column addresses and right-column invoice metadata do not merge.
2. **OCR-Tolerant Label Matching (`_norm_label`):** Normalises common OCR confusables (`1/i/l`, `0/o`) on label prefixes *only* before regex matching for `Bill To`, `Invoice`, `Total`, `Date`, and `GSTIN` labels.
3. **Table Header Detection (`_find_table_header`):** Scans rows for column headers (`Description`, `Qty`, `Unit Price`, `Amount`/`Total`, plus `HSN` / `SAC` / `HSN/SAC` as non-quantity columns) and maps subsequent rows via horizontal column boundaries (`_assign_row_to_columns`).
4. **Continuation & Summary Stopping:** Multi-line item descriptions are merged via `_try_merge_continuation()`. Table scanning stops cleanly at summary rows (`Subtotal`, `Grand Total`, `Total Amount`, `Round Off`, etc.).

The output of Stage 4 is an `InvoiceExtraction` containing raw `FieldValue` and `LineItem` strings.

---

## Stage 5 — Normalization & GSTIN Repair (`normalizer.py`)

`normalize_invoice(extraction)` converts raw strings into canonical types:

- **Amounts & Integers (`parse_amount`, `parse_int`, `parse_tax_rate`):** Strips currency symbols (`₹`, `$`, `€`, `£`), handles Indian comma grouping (`1,23,456.78`), and strips trailing unit tokens (e.g. `2 Nos` -> `2`).
- **Dates (`resolve_document_dates`):** Parses `YYYY-MM-DD`, `DD/MM/YYYY`, `MM/DD/YYYY`, and named-month formats. When a numeric date is ambiguous (both parts `<= 12`), it uses currency context (`INR` prefers `DD/MM/YYYY`) and `due_date >= invoice_date` consistency, recording an `"ambiguous date"` warning if unresolved.
- **GSTIN Repair (`repair_gstin`):** Matches 15-character GSTINs against `GSTIN_REGEX` and verifies `gstin_checksum_valid()` (mod-36 weighted sum over the first 14 characters). If invalid, it tests single-character OCR confusable substitutions and applies a repair only when a **unique** valid candidate exists.

---

## Stage 6 — Arithmetic & Compliance Validation (`validator.py`)

`validate_invoice(normalized)` runs deterministic checks and populates `ValidationReport`:

1. **Line-Item Math:** Verifies `quantity * unit_price ≈ line_total` (within rounding tolerance). If `quantity` is missing (`None`) but `line_total / unit_price` is an exact integer, it recovers `quantity`.
2. **Totals Reconciliation:** Computes expected total from `subtotal` (or sum of line totals), taxes (`tax_amount` or `cgst + sgst + igst`), `round_off`, `shipping_cost`, and `discount` (ensuring `discount` is not subtracted twice).
3. **Implied Round-Off Handling:** If no explicit `round_off` field was extracted, `|diff| < 1.00`, and `total_amount` is a whole-rupee value equal to the rounded expected total, the validator records an `"implied round-off"` **warning** instead of a `total_mismatch` error.
4. **Date & GSTIN Sanity:** Flags `due_date < invoice_date` as an error and failed GSTIN checksums as warnings.

---

## Stage 7 — Pipeline Output (`pipeline.py` & `cli.py`)

`NormalizedInvoice.to_dict()` / `to_json()` serializes the final structured payload (`meta`, `vendor`, `buyer`, `invoice`, `line_items`, `totals`, `validation`) for CLI output or downstream AegisPay ingestion.
