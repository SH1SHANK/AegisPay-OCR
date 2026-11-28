"""CLI entry point: invox <path> / python -m src.cli <path>."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from aegispay_ocr.pipeline import SUPPORTED_EXTENSIONS, InvoicePipeline


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="aegispay-ocr",
        description="Extract structured JSON from invoice PDFs or images using LiteParse + OCRia-nano-1.",
    )
    p.add_argument("path", help="Path to a single invoice file or a directory of invoices.")
    p.add_argument("--out", default=None, help="Output JSON file path (or directory in batch mode).")
    p.add_argument("--debug", action="store_true", help="Include raw extracted strings, confidences, and bounding boxes.")
    p.add_argument("--compact", action="store_true", help="Emit single-line compact JSON instead of pretty-printed.")
    return p


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    target = Path(args.path)
    if not target.exists():
        print(f"Error: path not found: {target}", file=sys.stderr)
        return 1

    if target.is_file() and target.suffix.lower() not in SUPPORTED_EXTENSIONS:
        print(
            f"Error: unsupported file extension '{target.suffix}'. "
            f"Supported: {', '.join(sorted(SUPPORTED_EXTENSIONS))}",
            file=sys.stderr,
        )
        return 1

    indent = None if args.compact else 2
    try:
        pipeline = InvoicePipeline()
    except RuntimeError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    if target.is_file():
        try:
            result = pipeline.process_file(target, include_raw=args.debug)
        except Exception as exc:
            print(f"Error processing {target}: {exc}", file=sys.stderr)
            return 1

        payload = json.dumps(result, indent=indent, ensure_ascii=False)
        if args.out:
            out_path = Path(args.out)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(payload + "\n", encoding="utf-8")
        else:
            print(payload)
        return 0

    results = pipeline.process_directory(target, include_raw=args.debug)
    total_files = len(results)
    errors = sum(1 for r in results if "error" in r)
    passed = sum(1 for r in results if "validation" in r and r["validation"]["passed"])
    needs_review = sum(1 for r in results if "validation" in r and r["validation"]["needs_review"])
    total_pages = sum(r["meta"]["num_pages"] for r in results)
    total_ms = sum(r["meta"]["latency_ms"] for r in results)
    avg_ms = (total_ms / total_pages) if total_pages else 0.0

    if args.out:
        out_path = Path(args.out)
        if out_path.suffix.lower() == ".json":
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(json.dumps(results, indent=indent, ensure_ascii=False) + "\n", encoding="utf-8")
        else:
            out_path.mkdir(parents=True, exist_ok=True)
            for r in results:
                stem = Path(r["meta"]["source_file"]).stem
                (out_path / f"{stem}.json").write_text(
                    json.dumps(r, indent=indent, ensure_ascii=False) + "\n", encoding="utf-8"
                )
    else:
        print(json.dumps(results, indent=indent, ensure_ascii=False))

    err_part = f" | {errors} errors" if errors else ""
    print(
        f"Processed {total_files} files | {passed} passed | {needs_review} needs_review{err_part} | avg {avg_ms:.1f} ms/page",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
