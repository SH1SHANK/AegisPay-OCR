# AegisPay-OCR

**OCR & Document Ingestion Pipeline** for **AegisPay** (*AI-Powered Adaptive Payment Firewall for Detecting Suspicious Payments and Invoice Manipulation*).

`AegisPay-OCR` converts raw PDF and image invoices into clean, normalized, arithmetic-validated JSON payloads for downstream **Data Ingestion → Risk Evaluation Engine → Adaptive Risk Scoring → Explainability & Tri-Tier Decision (Approve / Hold / Block)**.

## Quickstart

```bash
uv venv .venv
source .venv/bin/activate
pip install -e .
lit models pull ocria-nano
```

## CLI Usage

Both `aegispay-ocr` and `python -m aegispay_ocr.cli` are supported:

```bash
# Single invoice (lean JSON to stdout)
aegispay-ocr samples/synthetic_inr_fixture.pdf

# Include raw OCR text, confidences, and bounding boxes
aegispay-ocr samples/synthetic_inr_fixture.png --debug

# Batch a directory (reuses one model instance; summary printed to stderr)
aegispay-ocr samples/

# Save output to a file or directory (compact single-line JSON)
aegispay-ocr samples/ --out outputs/ --compact
```

## Python API

```python
from aegispay_ocr import InvoicePipeline, parse_invoice

# Single file
payload = parse_invoice("samples/synthetic_inr_fixture.pdf")

# Batch / reuse one loaded model across many files
pipeline = InvoicePipeline()
results = pipeline.process_directory("samples/")
```

## Output JSON Contract & Risk Signals

By default (`include_raw=False`), `aegispay-ocr` outputs lean JSON:

- `meta`: `source_file`, `num_pages`, `latency_ms`
- `vendor` / `buyer`: `name`, `tax_id`
- `invoice`: `number`, `date` (`YYYY-MM-DD`), `due_date`, `po_number`, `currency`
- `line_items`: `description`, `quantity`, `unit_price`, `line_total`
- `totals`: `subtotal`, `tax_rate`, `tax_amount`, `cgst`, `sgst`, `igst`, `discount`, `shipping_cost`, `round_off`, `total_amount`
- `validation`: `passed`, `needs_review`, `repairs`, `warnings`, `errors`

### Upstream Manipulation Signals for AegisPay Risk Engine
- **`validation.errors`**: Arithmetic mismatches (`sum(line_items) != subtotal`, `subtotal - discount + tax + shipping + round_off != total_amount`, or `due_date < invoice_date`) signal potential invoice manipulation or tampering.
- **`validation.needs_review`**: `true` when `errors` or automatic `repairs` occurred (e.g., checksum-verified single-char GSTIN OCR repair or missing `quantity` recovered via `line_total / unit_price`), routing the invoice for heightened scrutiny or human review.
- **`validation.warnings`**: Non-fatal notices (`"ambiguous date"`, `"implied round-off"`, or mod-36 GSTIN checksum warnings on unfixable/synthetic IDs).

## Testing & Verification

```bash
# Fast unit tests (<10 ms)
python -m unittest discover -s tests -v

# Integration smoke, v2 slice, and HF dev checks
python scripts/verify.py
```

## Repository Layout

```text
AegisPay-OCR/
├── pyproject.toml
├── README.md
├── .gitignore
├── docs/
│   └── ARCHITECTURE.md          # Pipeline architecture & AegisPay integration contract
├── eval/                        # Frozen held-out evaluation manifests
├── samples/                     # Built-in smoke fixtures (+ drop-in folder for real invoices)
├── scripts/
│   ├── generate_aegispay_dataset.py
│   └── verify.py                # Unified regression & held-out verification runner
├── src/
│   └── aegispay_ocr/            # Core package
└── tests/
    ├── phase1_manifest.json     # 12-invoice stratified test slice
    └── test_core.py             # Fast unit tests
```
