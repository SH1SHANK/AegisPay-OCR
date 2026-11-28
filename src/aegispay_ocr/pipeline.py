"""Unified invoice extraction pipeline reusing a single InvoiceParser."""

from __future__ import annotations

import sys
import time
from pathlib import Path
from typing import Any

from aegispay_ocr.extractor import extract_invoice
from aegispay_ocr.normalizer import normalize_invoice
from aegispay_ocr.parser import InvoiceParser
from aegispay_ocr.validator import validate_invoice

SUPPORTED_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg", ".tiff", ".webp"}


class InvoicePipeline:
    """Reusable pipeline holding one InvoiceParser across single or batch runs."""

    def __init__(self, ocr_backend: str = "ocria-nano", dpi: float | None = None, quiet: bool = True) -> None:
        self._parser = InvoiceParser(ocr_backend=ocr_backend, dpi=dpi, quiet=quiet)

    def process_file(self, path: str | Path, include_raw: bool = False) -> dict[str, Any]:
        """Parse, extract, normalize, and validate a single invoice file."""
        p = Path(path)
        if not p.is_file():
            raise FileNotFoundError(f"Invoice file not found: {p}")
        if p.suffix.lower() not in SUPPORTED_EXTENSIONS:
            raise ValueError(f"Unsupported file extension '{p.suffix}' for {p}")

        t0 = time.perf_counter()
        doc = self._parser.parse(p)
        raw = extract_invoice(doc)
        inv = validate_invoice(normalize_invoice(raw))
        inv.source_file = p.name
        inv.num_pages = len(doc.pages)
        inv.latency_ms = (time.perf_counter() - t0) * 1000.0
        return inv.to_dict(include_raw=include_raw)

    def process_directory(self, directory: str | Path, include_raw: bool = False) -> list[dict[str, Any]]:
        """Process all supported invoice files in a directory with per-file error isolation."""
        d = Path(directory)
        if not d.is_dir():
            raise NotADirectoryError(f"Directory not found: {d}")

        files = sorted(
            p for p in d.iterdir()
            if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS
        )
        results: list[dict[str, Any]] = []
        for f in files:
            try:
                results.append(self.process_file(f, include_raw=include_raw))
            except Exception as exc:
                print(f"Warning: failed to process {f.name}: {exc}", file=sys.stderr)
                results.append(
                    {
                        "meta": {"source_file": f.name, "num_pages": 0, "latency_ms": 0.0},
                        "error": str(exc),
                    }
                )
        return results


_DEFAULT_PIPELINE: InvoicePipeline | None = None


def parse_invoice(path: str | Path, include_raw: bool = False) -> dict[str, Any]:
    """Convenience entry point for parsing a single invoice file into a JSON-ready dict."""
    global _DEFAULT_PIPELINE
    if _DEFAULT_PIPELINE is None:
        _DEFAULT_PIPELINE = InvoicePipeline()
    return _DEFAULT_PIPELINE.process_file(path, include_raw=include_raw)
