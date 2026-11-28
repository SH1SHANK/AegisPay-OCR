# Datasets & Models Reference

This document records every dataset, OCR engine, and model artifact used to build and evaluate **AegisPay-OCR**, along with verified versions, licenses, and citations.

---

## 1. Datasets

| Dataset | Source | License | Role in AegisPay-OCR |
|---|---|---|---|
| **Drew-IPP Invoice Extraction Benchmark** | [huggingface.co/datasets/drew-ipp/invoice-extraction-benchmark](https://huggingface.co/datasets/drew-ipp/invoice-extraction-benchmark) | `cc-by-4.0` | Primary English/international invoice benchmark (`HF-20 dev` and frozen `HF-30 held-out` in `eval/heldout.txt`) |
| **GokulRajaR Invoice OCR JSON** | [huggingface.co/datasets/GokulRajaR/invoice-ocr-json](https://huggingface.co/datasets/GokulRajaR/invoice-ocr-json) | `cc-by-nc-sa-4.0` | Multi-layout invoice OCR reference & supplementary evaluation |
| **Divya52 Indian GST Invoices (Synthetic)** | [huggingface.co/datasets/Divya52/indian-gst-invoices](https://huggingface.co/datasets/Divya52/indian-gst-invoices) | `cc-by-4.0` | Indian GST evaluation across 4 layouts (`classic`, `minimal`, `thermal`, `handwritten`), including `HSN/SAC`, `CGST/SGST/IGST`, `Round Off`, and frozen `Indian Held-Out-30` (`eval/heldout_indian.txt`) |
| **AegisPay Synthetic INR Dataset** | Local generator (`samples/synthetic_inr_fixture.pdf`, `v2` regression slice) | Project internal (MIT/academic) | Deterministic smoke/regression testing (12-invoice `v2` slice + 1,000-invoice INR format stress test) with valid mod-36 GSTINs and known fraud fixtures |

### Dataset Usage Notes

- **Drew-IPP (`HF-30 held-out`):** Strictly frozen in `eval/heldout.txt`; used only for blind held-out reporting (no rule tuning on held-out failures).
- **Divya52 Indian GST Invoices (`synthetic` config):** Contains >2,000 invoices across `classic`, `minimal`, `thermal`, and `handwritten` layouts. `handwritten` invoices are marked out-of-scope for the deterministic spatial extractor; benchmark reports list metrics both with and without `handwritten`.
- **AegisPay Synthetic Dataset:** The 1,000-invoice INR dataset is used strictly as a format/throughput stress test, while the 12-invoice `v2` slice serves as a fast regression check (`scripts/verify.py`).

---

## 2. OCR Engine & Models

| Component | Version | Runtime / Backend | License | Purpose |
|---|---|---|---|---|
| **LiteParse** | `2.21.4` | Python package (`liteparse`) | MIT (LlamaIndex) | PDF text/rasterisation & OCR orchestration |
| **OCRia-nano-1** (`ocria-nano`) | `1.0.0` | `onnxruntime` `1.31.1` (CPU) | `OCRia-nano-1 MODEL LICENSE` (LlamaIndex, Inc., modified AI Pubs Open RAIL-M License v0.1) | Lightweight on-device text detection & recognition |

---

## 3. Reproducibility Requirements

1. **Python:** `>= 3.10` (verified on Python `3.12` in Docker and `3.13.13` locally).
2. **Model Cache:** `OCRia-nano-1` weights must be present in LiteParse's model directory (`~/.cache/liteparse/models/ocria-nano/` by default, or `LITEPARSE_MODEL_DIR` inside Docker), pulled via:
   ```bash
   lit models pull ocria-nano
   ```
3. **Evaluation Manifests:** Frozen held-out file lists live in `eval/heldout.txt` and `eval/heldout_indian.txt` and are executed via `scripts/verify.py`.

---

## 4. Citations

- **LiteParse & OCRia-nano-1:** LlamaIndex, Inc., *LiteParse (`2.21.4`)* and *OCRia-nano-1 (`1.0.0`)*. Model weights licensed under the `OCRia-nano-1 MODEL LICENSE` (modified AI Pubs Open RAIL-M License v0.1), stored in `~/.cache/liteparse/models/ocria-nano/LICENSE`.
- **Drew-IPP:** `drew-ipp/invoice-extraction-benchmark` on Hugging Face Datasets (`cc-by-4.0`).
- **GokulRajaR:** `GokulRajaR/invoice-ocr-json` on Hugging Face Datasets (`cc-by-nc-sa-4.0`).
- **Divya52:** `Divya52/indian-gst-invoices` on Hugging Face Datasets (`cc-by-4.0`).
