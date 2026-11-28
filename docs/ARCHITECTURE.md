# AegisPay-OCR Architecture

## 5-Stage Ingestion Pipeline

```text
Raw PDF / Image(s)
   │
   ▼  1. LiteParse + OCRia-nano-1 (aegispay_ocr.parser)
      CPU-only ONNX Runtime (8.1M params); extracts text_items (text, bbox, confidence)
      and groups tokens into VisualRows via adaptive y-center tolerance.
   │
   ▼  2. Coordinate Rule Extractor (aegispay_ocr.extractor)
      Two-column header split, adjacent-token label matching, header-anchored
      table columns, multi-page continuation, and skewed-row pairing.
   │
   ▼  3. Normalizer (aegispay_ocr.normalizer)
      Decimal parsing (Indian 1,23,456.78, Western 123,456.78, European 5.632,69),
      ISO YYYY-MM-DD dates, positive discount magnitude, 15-char GSTIN positional repair.
   │
   ▼  4. Arithmetic Validator & Recovery (aegispay_ocr.validator)
      Missing-quantity recovery (line_total / unit_price), line-item & invoice totals
      cross-checks, date ordering, mod-36 GSTIN checksum warnings.
   │
   ▼  5. JSON Payload (aegispay_ocr.schema & aegispay_ocr.pipeline)
      Lean JSON contract (with optional --debug raw provenance) for AegisPay
      Data Ingestion -> Risk Evaluation Engine -> Adaptive Risk Scoring.
```

## Key Design Decisions

- **Coordinate-first (`text_items`) over `pages[i].text` or `merged_table`:** Preserves per-token `bbox` and OCR `confidence` while avoiding LayoutNet's over-grouping of headers, line items, and totals into one table block.
- **Single-instance model reuse:** `InvoicePipeline` holds one `InvoiceParser` instance across batch runs so ONNX Runtime initializes once.
- **Per-file batch isolation:** Corrupted or unreadable documents emit `{"meta": {...}, "error": "..."}` without halting batch ingestion.

## Performance Benchmarks (Apple Silicon, 10 CPU cores)

- **Synthetic `AegisPay_Synthetic_Dataset_v2` (12 invoices, 14 pages):** `~89.8 ms/page` warm, `100.0%` scalar & line-item accuracy, `10/12` validation pass (`2` manipulated fraud invoices flagged by arithmetic cross-checks).
- **Unseen Hugging Face Invoices (20 invoices, 20 pages):** `~160.6 ms/page` warm (`100%` vendor/invoice_number/subtotal/total, `90%` line-item row count).

## Known Limitations

- **Handwriting:** `ocria-nano` is designed for printed/scanned text; handwritten invoices are not supported.
- **Ambiguous numeric dates:** Slash dates like `03/12/2024` default to `DD/MM/YYYY` (Indian convention) before `MM/DD/YYYY`.
- **Ambiguous currency symbols:** Standalone `$` maps to `USD` unless an explicit ISO code (`NAD`, `AUD`, etc.) is present.
