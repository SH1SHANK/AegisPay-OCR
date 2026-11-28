<p align="center">
  <img src="docs/assets/banner.jpg" alt="AegisPay-OCR Banner" width="100%">
</p>

# AegisPay-OCR

Deterministic, CPU-first invoice OCR, spatial field extraction, normalisation, and accounting validation pipeline for AegisPay.

Built on **LiteParse (`2.21.4`)** and **OCRia-nano-1 (`1.0.0`, ONNX Runtime `1.31.1`)**, AegisPay-OCR converts born-digital PDFs and scanned invoice images into structured, validated JSON without external LLM APIs or GPU dependencies.

---

## 1. Overview

AegisPay-OCR is an end-to-end document intelligence module designed for accounts-payable automation. Rather than sending raw documents to cloud vision-language models, it runs a deterministic 4-stage pipeline locally on CPU:

1. **Parse** (`parser.py`) — Extracts word-level bounding boxes and text via `LiteParse(ocr_backend="ocria-nano")`, then groups tokens into `VisualRow` bands.
2. **Extract** (`extractor.py`) — Uses two-column layout splitting, OCR-tolerant label matching, header-anchored table column detection (including `HSN/SAC`), and summary-row detection to build an `InvoiceExtraction`.
3. **Normalize** (`normalizer.py`) — Parses multi-format currencies/amounts, disambiguates `DD/MM/YYYY` vs `MM/DD/YYYY` dates (`resolve_document_dates`), and repairs single-character OCR confusables in Indian GSTINs using the mod-36 check digit (`repair_gstin`).
4. **Validate** (`validator.py`) — Audits line-item arithmetic (`qty * unit_price ≈ line_total`), subtotal/tax/`round_off`/total reconciliation, date ordering, and GSTIN checksums to produce a `ValidationReport` inside `NormalizedInvoice`.

---

## 2. Key Features

- **100% Local CPU Execution:** Runs `LiteParse` + `OCRia-nano-1` via ONNX Runtime; no API keys or GPU required.
- **Spatial & OCR-Tolerant Extraction:** Handles two-column vendor/buyer headers, multi-page tables, continuation rows, and common OCR label confusables (`1/i/l`, `0/o`).
- **Indian GST & INR Ready:** Supports `CGST`, `SGST`, `IGST`, `HSN/SAC` non-quantity columns, `round_off` / implied whole-rupee rounding warnings, and mod-36 GSTIN validation & repair.
- **Self-Auditing Output:** Every `NormalizedInvoice` includes `validation.passed`, `validation.needs_review`, `repairs`, `warnings`, and `errors` so downstream payment systems can route clean invoices vs. exceptions automatically.
- **Reproducible Packaging:** Ships as a standard Python package (`aegispay-ocr`), CLI (`aegispay-ocr`), Jupyter walkthrough notebook, and CPU Docker image.

---

## 3. Architecture Overview

```text
PDF / PNG / JPG / TIFF / BMP / WEBP
   │
   ▼  InvoiceParser.parse()  [LiteParse + ocria-nano-1]
ParsedDocument (PageTokens -> Token + VisualRow)
   │
   ▼  extract_invoice()
InvoiceExtraction (raw FieldValue & LineItem objects)
   │
   ▼  normalize_invoice()
NormalizedInvoice (ISO dates, floats, repaired GSTINs, currency)
   │
   ▼  validate_invoice()
NormalizedInvoice + ValidationReport (passed, needs_review, repairs, warnings, errors)
```

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for module contracts and [docs/PIPELINE_GUIDE.md](docs/PIPELINE_GUIDE.md) for stage-by-stage details.

---

## 4. Quickstart

### Local Python Environment

Requires **Python >= 3.10**.

```bash
# Clone and enter the repository
cd AegisPay-OCR

# Create a virtual environment and install the package
python3 -m venv .venv
source .venv/bin/activate
pip install -e .

# Pull the OCRia-nano-1 model weights into the local LiteParse cache
lit models pull ocria-nano

# Run on the bundled sample invoice
aegispay-ocr samples/synthetic_inr_fixture.pdf
```

### Docker (CPU)

```bash
docker build -t aegispay-ocr .
docker run --rm -v "$(pwd)/samples:/data" aegispay-ocr /data/synthetic_inr_fixture.pdf
```

---

## 5. CLI Usage

```text
usage: aegispay-ocr [-h] [--out OUT] [--debug] [--compact] path
```

| Argument / Flag | Description |
|---|---|
| `path` | Path to a single invoice file (`.pdf`, `.png`, `.jpg`, `.jpeg`, `.tiff`, `.webp`) or a directory for batch processing |
| `--out OUT` | Write JSON output to a file path (or directory in batch mode) instead of stdout |
| `--debug` | Include raw extracted strings, confidences, and bounding boxes in the JSON output |
| `--compact` | Emit minified single-line JSON instead of pretty-printed JSON |

**Examples:**

```bash
# Single file to stdout
aegispay-ocr samples/synthetic_inr_fixture.pdf

# Single file to JSON output with debug logs
aegispay-ocr samples/synthetic_inr_fixture.png --out out.json --debug

# Batch directory processing
aegispay-ocr samples/ --out ./outputs/ --compact
```

---

## 6. Python API

Public exports from `aegispay_ocr`:

- **High-level functions & classes:** `parse_invoice`, `InvoicePipeline`
- **Stage functions:** `InvoiceParser`, `extract_invoice`, `normalize_invoice`, `validate_invoice`
- **Data structures:** `ParsedDocument`, `PageTokens`, `Token`, `VisualRow`, `BBox`, `FieldValue`, `LineItem`, `InvoiceExtraction`, `NormalizedInvoice`, `NormalizedLineItem`, `ValidationReport`

```python
import json
from aegispay_ocr import parse_invoice, InvoicePipeline

# Single invoice (returns a JSON-serializable dict)
result = parse_invoice("samples/synthetic_inr_fixture.pdf")
print(result["vendor"]["name"], result["totals"]["total_amount"], result["validation"]["passed"])
print(json.dumps(result, indent=2))

# Batch processing with reused parser instance
pipeline = InvoicePipeline()
records = pipeline.process_directory("samples/")
```

---

## 7. Output JSON Contract

Sample output from `aegispay-ocr samples/synthetic_inr_fixture.pdf`:

```json
{
  "meta": {
    "source_file": "synthetic_inr_fixture.pdf",
    "num_pages": 1,
    "latency_ms": 184.74
  },
  "vendor": {
    "name": "Kaveri Cloud Solutions Pvt Ltd",
    "tax_id": "29AABCK1234F1Z5"
  },
  "buyer": {
    "name": "AegisPay Technologies Pvt Ltd",
    "tax_id": "36AABCA9999K1Z5"
  },
  "invoice": {
    "number": "KAV-2611-0042",
    "date": "2026-11-28",
    "due_date": "2026-12-28",
    "po_number": "PO-09912",
    "currency": "INR"
  },
  "line_items": [
    {
      "description": "Cloud GPU Compute Cluster",
      "quantity": 2,
      "unit_price": 50000.0,
      "line_total": 100000.0
    },
    {
      "description": "Managed Kubernetes Support",
      "quantity": 1,
      "unit_price": 23456.78,
      "line_total": 23456.78
    }
  ],
  "totals": {
    "subtotal": 123456.78,
    "tax_rate": null,
    "tax_amount": null,
    "cgst": 11111.11,
    "sgst": 11111.11,
    "igst": 0.0,
    "discount": null,
    "shipping_cost": null,
    "round_off": null,
    "total_amount": 145679.0
  },
  "validation": {
    "passed": true,
    "needs_review": false,
    "repairs": [],
    "warnings": [
      "vendor_tax_id: GSTIN '29AABCK1234F1Z5' failed checksum (0 repair candidates)",
      "buyer_tax_id: GSTIN '36AABCA9999K1Z5' failed checksum (0 repair candidates)"
    ],
    "errors": []
  }
}
```

---

## 8. Benchmark Summary

All evaluations were run on CPU against frozen held-out and regression slices using `scripts/verify.py`:

| Suite | Scope | Key Metrics | Latency |
|---|---|---|---|
| **Unit Tests** (`tests/test_core.py`) | 12 core unit tests | `12/12` passed | `< 10 ms` |
| **v2 Smoke / Regression** | 12 invoices (14 pages) | `scalars=176/178` (2 known fixture defects), `line_items=152/152`, `validation=10/12` (2 fraud flagged) | `86.0 ms/page` |
| **HF-20 Dev** | 20 invoices (20 pages) | `full_docs=15/20`, `tax_amount=13/13` | `149.5 ms/page` |
| **HF-30 Held-Out** (`eval/heldout.txt`) | 30 invoices (30 pages) | `full_docs=18/30`, `invoice_number=21/21`, `total_amount=21/21`, `li_count=26/27` | `118.8 ms` cold / `145.8 ms/page` warm |
| **Indian Held-Out-30** (`eval/heldout_indian.txt`) | 30 invoices (30 pages; 4 layouts) | `full_docs=12/30` all (`10/24` excl. handwritten), `val_passed=26/30` (`20/24` excl. handwritten) | `126.5 ms` cold / `172.9 ms/page` warm |

> Note: Handwritten-layout invoices are explicitly out of scope for the deterministic spatial extractor.

---

## 9. Project Structure

```text
AegisPay-OCR/
├── Dockerfile                    # CPU container with pre-pulled ocria-nano weights
├── .dockerignore
├── pyproject.toml                # Package metadata & aegispay-ocr CLI entry point
├── README.md
├── docs/
│   ├── ARCHITECTURE.md           # System design, module contracts & downstream schema
│   ├── PIPELINE_GUIDE.md         # Stage-by-stage walkthrough of the 4-stage pipeline
│   └── DATASETS_AND_MODELS.md    # Datasets, model versions, licenses & citations
├── notebooks/
│   └── aegispay_ocr_walkthrough.ipynb  # Interactive walkthrough using aegispay_ocr
├── samples/
│   ├── synthetic_inr_fixture.pdf
│   └── synthetic_inr_fixture.png
├── scripts/
│   └── verify.py                 # Automated regression & benchmark harness
├── src/aegispay_ocr/
│   ├── __init__.py               # Public package exports
│   ├── cli.py                    # CLI entry point (aegispay-ocr)
│   ├── extractor.py              # Spatial token & table extraction
│   ├── normalizer.py             # Amount, date & GSTIN repair/normalisation
│   ├── parser.py                 # LiteParse + ocria-nano wrapper & VisualRow grouping
│   ├── pipeline.py               # InvoicePipeline & parse_invoice orchestrator
│   ├── schema.py                 # Dataclasses, regexes & mod-36 GSTIN helpers
│   └── validator.py              # Arithmetic, date & GSTIN validation rules
└── tests/
    └── test_core.py              # Core unit test suite
```

---

## 10. References

- **Datasets & Models:** See [docs/DATASETS_AND_MODELS.md](docs/DATASETS_AND_MODELS.md) for dataset URLs, licenses (`cc-by-4.0`, `cc-by-nc-sa-4.0`), and `LiteParse` / `OCRia-nano-1` citations.
- **Architecture & Pipeline:** [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [docs/PIPELINE_GUIDE.md](docs/PIPELINE_GUIDE.md).
- **Interactive Notebook:** [notebooks/aegispay_ocr_walkthrough.ipynb](notebooks/aegispay_ocr_walkthrough.ipynb).
