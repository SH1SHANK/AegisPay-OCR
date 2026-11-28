# AegisPay-OCR Architecture

This document describes the **actual implemented architecture**, module boundaries, data contracts, and error-handling semantics of `aegispay_ocr`.

---

## 1. System Overview

AegisPay-OCR is structured as a linear, deterministic 4-stage pipeline orchestrated by `InvoicePipeline` in `src/aegispay_ocr/pipeline.py`. Each stage consumes and produces strongly typed Python dataclasses defined in `src/aegispay_ocr/parser.py` and `src/aegispay_ocr/schema.py`.

```mermaid
flowchart LR
    A["Input File<br/>(PDF / Image)"] --> B["InvoiceParser.parse()<br/>(parser.py)"]
    B --> C["ParsedDocument<br/>(PageTokens, Token, VisualRow)"]
    C --> D["extract_invoice()<br/>(extractor.py)"]
    D --> E["InvoiceExtraction<br/>(FieldValue, LineItem)"]
    E --> F["normalize_invoice()<br/>(normalizer.py)"]
    F --> G["NormalizedInvoice<br/>(ISO dates, floats, GSTIN)"]
    G --> H["validate_invoice()<br/>(validator.py)"]
    H --> I["NormalizedInvoice + ValidationReport<br/>(to_dict / to_json)"]
```

---

## 2. Module Responsibilities

### `src/aegispay_ocr/parser.py`
- **Owns:** `Token`, `VisualRow`, `PageTokens`, `ParsedDocument`, `group_into_rows()`, `InvoiceParser`.
- **Responsibility:**
  - Lazily initializes `LiteParse(ocr_backend="ocria-nano")`.
  - Passes the input file path directly to `LiteParse.parse(str(src))` (LiteParse handles both native text extraction on born-digital PDFs and internal rasterisation + `ocria-nano` ONNX inference on images/scanned PDFs).
  - Normalises LiteParse `TextItem` objects into `Token(text, bbox, confidence)` with `BBox(x, y, width, height)` (plus `x2`, `y2`, `cx`, `cy` properties). Note that `confidence` is `float | None` (`None` for native digital PDF text; `float` for OCR'd tokens).
  - Groups tokens on each page into horizontal `VisualRow` bands via `group_into_rows()` using vertical centre proximity and row-height tolerance.

### `src/aegispay_ocr/extractor.py`
- **Owns:** `extract_invoice()` and spatial layout helpers (`_norm_label`, `_split_two_column_tokens`, `_extract_masthead`, `_extract_buyer_column`, `_extract_metadata_fields`, `_find_table_header`, `_assign_row_to_columns`, `_try_merge_continuation`, `_extract_table_rows_on_page`, `_extract_totals`).
- **Responsibility:**
  - Applies `_norm_label()` to normalize OCR confusables (`1/i/l`, `0/o`, etc.) on **labels only** before regex matching (never modifying extracted values).
  - Splits two-column header layouts so vendor and buyer blocks do not bleed into each other.
  - Extracts header metadata (`invoice_number`, `invoice_date`, `due_date`, `po_number`, `currency`, `vendor_tax_id`, `buyer_tax_id`).
  - Locates table header anchors (including `HSN`, `SAC`, `HSN/SAC` as explicit non-quantity columns so 6–8 digit HSN codes never land in `quantity` or `description`).
  - Extracts line items across pages, merges wrapped continuation descriptions, and stops at summary rows (`Subtotal`, `Total`, `Grand Total`, `Round Off`, etc.).

### `src/aegispay_ocr/normalizer.py`
- **Owns:** `parse_amount()`, `parse_int()`, `parse_tax_rate()`, `parse_date_iso()`, `resolve_document_dates()`, `repair_gstin()`, `normalize_invoice()`.
- **Responsibility:**
  - Parses formatted amounts (`1,23,456.78`, `₹50,000.00`, `$1,200.00`) and strips trailing unit words in `parse_int()`.
  - Resolves `invoice_date` and `due_date` consistently (`resolve_document_dates()`), using currency (`INR` -> `DD/MM/YYYY` preference) and `due_date >= invoice_date` consistency when numeric dates are ambiguous; attaches warnings when ambiguity remains.
  - Validates and repairs 15-character Indian GSTINs (`repair_gstin()`) via single-character OCR confusable substitution against the mod-36 check digit (`gstin_check_digit()`), recording every applied change in `repairs`.

### `src/aegispay_ocr/validator.py`
- **Owns:** `validate_invoice()`.
- **Responsibility:**
  - Checks `quantity * unit_price ≈ line_total` per line item and attempts missing-quantity recovery when `line_total / unit_price` is an integer.
  - Reconciles `subtotal + taxes + round_off + shipping_cost - discount ≈ total_amount` without double-subtracting discounts.
  - When `round_off` is absent but `|diff| < 1.00` and `total_amount` is a whole-rupee value matching the rounded expected total, emits an `"implied round-off"` **warning** rather than an error.
  - Checks `due_date >= invoice_date` and emits GSTIN mod-36 checksum warnings when `vendor_tax_id` or `buyer_tax_id` fails validation.
  - Populates `ValidationReport(passed, needs_review, repairs, warnings, errors)`.

### `src/aegispay_ocr/schema.py`
- **Owns:** All core dataclasses (`BBox`, `FieldValue`, `LineItem`, `InvoiceExtraction`, `NormalizedLineItem`, `ValidationReport`, `NormalizedInvoice`) plus `CURRENCY_SYMBOL_MAP`, `CURRENCY_CODES`, `GSTIN_REGEX`, `gstin_check_digit()`, and `gstin_checksum_valid()`.

### `src/aegispay_ocr/pipeline.py` & `src/aegispay_ocr/cli.py`
- **`pipeline.py` owns:** `SUPPORTED_EXTENSIONS`, `BatchSummary`, `summarize_batch()`, `InvoicePipeline`, `parse_invoice()`.
- **`cli.py` owns:** `main()`, implementing `aegispay-ocr [-h] [--out OUT] [--debug] [--compact] path`.

---

## 3. Input & Output Contracts

### Supported Inputs
`SUPPORTED_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg", ".tiff", ".webp"}`

### Output Contract (`NormalizedInvoice.to_dict()`)

| Top-Level Key | Fields | Notes |
|---|---|---|
| `meta` | `source_file`, `num_pages`, `latency_ms` | Execution provenance & timing |
| `vendor` | `name`, `tax_id` | Vendor masthead & GSTIN/VAT |
| `buyer` | `name`, `tax_id` | Bill-to party & GSTIN/VAT |
| `invoice` | `number`, `date`, `due_date`, `po_number`, `currency` | Dates in `YYYY-MM-DD`; ISO currency code |
| `line_items` | `[{description, quantity, unit_price, line_total}]` | Extracted & normalized table rows |
| `totals` | `subtotal`, `tax_rate`, `tax_amount`, `cgst`, `sgst`, `igst`, `discount`, `shipping_cost`, `round_off`, `total_amount` | `float \| null` |
| `validation` | `passed`, `needs_review`, `repairs`, `warnings`, `errors` | Downstream routing signal |

---

## 4. Multipage Processing & Error Handling

- **Multipage Invoices:** `InvoiceParser.parse()` preserves page-by-page `PageTokens`. `extract_invoice()` extracts header/vendor/buyer fields from page 1, iterates across all pages to collect line-item tables (re-detecting headers on subsequent pages), and extracts totals from the last page carrying summary rows.
- **Error Handling:**
  - Missing files or unsupported extensions raise explicit `FileNotFoundError` / `ValueError` exceptions in `InvoicePipeline.process_file()` (and are isolated per file in `process_directory()` with `"error"` entries) and non-zero exit codes in `cli.py`.
  - Ambiguous dates, unfixable GSTIN checksums, and implied round-offs are surfaced as `validation.warnings` (non-blocking) whereas arithmetic mismatches or `due_date < invoice_date` populate `validation.errors` and set `validation.passed = False` and `validation.needs_review = True`.

---

## 5. Downstream AegisPay Integration Contract

Downstream AegisPay payment and ledger workflows should consume `NormalizedInvoice.to_dict()` / `to_json()` using `validation` as the automated gate:

1. **`validation.passed == True` and `not validation.needs_review`:** Eligible for straight-through processing (STP).
2. **`validation.needs_review == True` or `len(validation.errors) > 0`:** Route to human-in-the-loop (HITL) AP review with `validation.errors` and `validation.warnings` attached.
3. **`validation.repairs`:** Audit trail of deterministic normalizer repairs (e.g., mod-36 GSTIN OCR character corrections).
