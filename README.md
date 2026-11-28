# AegisPay-OCR

Local-first, CPU-only invoice extraction pipeline built on **LiteParse** + **OCRia-nano-1**.

> **Pipeline:** `PDF / PNG` → `LiteParse + OCRia-nano-1 (text_items)` → `Coordinate-Based Rule Extraction` → *(Phase 2: Normalisation & Arithmetic Validation)* → `JSON`

## Current Status

- **Phase 0 (Complete):** Workspace, synthetic dataset (`AegisPay_Synthetic_Dataset_v2`), and LiteParse + OCRia-nano-1 technical audit ([PHASE_0_AUDIT.md](PHASE_0_AUDIT.md)).
- **Phase 1 (Complete):** LiteParse wrapper (`src/parser.py`), extraction schema (`src/schema.py`), coordinate-based rule extractor (`src/extractor.py`), and 12-invoice + `₹` fixture verification ([docs/phase-1-report.md](docs/phase-1-report.md)).
- **Phase 2 (Planned):** Field normalization (`₹`, Indian lakh/crore grouping, GSTIN OCR repair, discount sign) and arithmetic validation/recovery (`qty = line_total / unit_price`).

## Quickstart

```bash
# 1. Create and activate virtual environment
uv venv .venv
source .venv/bin/activate

# 2. Install LiteParse and pull OCRia-nano-1 weights (~75 MB)
uv pip install liteparse
lit models pull ocria-nano

# 3. Run Phase 1 verification (12-invoice slice + synthetic ₹ fixture)
python scripts/check_phase1.py
```

## Repository Structure

```text
├── src/
│   ├── schema.py              # Extraction dataclasses with bbox & confidence provenance
│   ├── parser.py              # LiteParse + OCRia-nano-1 wrapper & visual row grouping
│   └── extractor.py           # Coordinate-based rule extractor
├── scripts/
│   └── check_phase1.py        # Phase 1 verification on 12-invoice slice & ₹ fixture
├── tests/
│   └── phase1_manifest.json   # Deterministic 12-invoice manifest (6 templates)
├── samples/
│   ├── synthetic_inr_fixture.pdf
│   └── synthetic_inr_fixture.png
├── docs/
│   ├── architecture.md        # Module seams, coordinate strategy & design decisions
│   └── phase-1-report.md      # Phase 1 accuracy, latency & failure breakdown
├── generate_aegispay_dataset.py
└── PHASE_0_AUDIT.md
```

## Documentation

- [Architecture & Design Decisions](docs/architecture.md)
- [Phase 0 Audit Report](PHASE_0_AUDIT.md)
- [Phase 1 Verification Report](docs/phase-1-report.md)
