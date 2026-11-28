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
      Two-column header split, OCR-tolerant label matching, header-anchored table
      columns (including HSN/SAC), multi-page continuation, and skewed-row pairing.
   │
   ▼  3. Normalizer (aegispay_ocr.normalizer)
      Decimal parsing (Indian 1,23,456.78, Western 123,456.78, European 5.632,69),
      per-document ISO YYYY-MM-DD date resolution, positive discount magnitude,
      and checksum-validated single-character Indian GSTIN OCR repair.
   │
   ▼  4. Arithmetic Validator & Recovery (aegispay_ocr.validator)
      Missing-quantity recovery (line_total / unit_price), line-item & invoice totals
      cross-checks (including round_off / implied round-off), date ordering, and
      shared mod-36 GSTIN checksum verification.
   │
   ▼  5. JSON Payload (aegispay_ocr.schema & aegispay_ocr.pipeline)
      Lean JSON contract (with optional --debug raw provenance) for AegisPay
      Data Ingestion -> Risk Evaluation Engine -> Adaptive Risk Scoring.
```

## Key Design Decisions

- **Coordinate-first (`text_items`) over `pages[i].text` or `merged_table`:** Preserves per-token `bbox` and OCR `confidence` while avoiding LayoutNet's over-grouping of headers, line items, and totals into one table block.
- **Checksum-gated GSTIN repair:** Single-character OCR substitutions are accepted only when **exactly one** candidate passes the shared mod-36 GSTIN checksum; ambiguous or multi-char corruptions emit warnings instead of silent guesses.
- **Per-document date resolution:** Numeric dates resolve via `part > 12` → `INR`/GSTIN (`DD/MM`) → `due >= invoice` consistency → `DD/MM` default with `"ambiguous date"` warning.
- **Single-instance model reuse & batch isolation:** `InvoicePipeline` holds one `InvoiceParser` instance across batch runs; corrupted files emit `{"meta": {...}, "error": "..."}` without halting batch ingestion.

## Known Limitations

- **Handwriting:** `ocria-nano` targets printed/scanned text; handwritten invoices are out of scope.
- **Thermal 2-column receipts:** Single-column / 2-column thermal receipts (`Item | Amount`) are not yet supported.
- **Real Indian GST validation:** Indian GST tests so far use `Divya52/indian-gst-invoices` synthetic templates; real-world GSTIN label variants (`GSTIN/UIN`, `GSTIN No`, `GST No`) and Tally-style exports remain unverified until real personal invoices are tested.
