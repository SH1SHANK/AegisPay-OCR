"""Phase 1 verification script: 12-invoice slice + synthetic ₹ fixture."""

from __future__ import annotations

import json
import re
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.extractor import extract_invoice
from src.parser import InvoiceParser

SCALAR_FIELDS = [
    "vendor_name",
    "vendor_tax_id",
    "buyer_name",
    "buyer_tax_id",
    "invoice_number",
    "invoice_date",
    "due_date",
    "po_number",
    "currency",
    "subtotal",
    "tax_rate",
    "tax_amount",
    "discount",
    "shipping_cost",
    "total_amount",
]

NUMERIC_FIELDS = {"subtotal", "tax_amount", "discount", "shipping_cost", "total_amount"}
DATE_FIELDS = {"invoice_date", "due_date"}


def _clean_num(val: str | None) -> float | None:
    if val is None:
        return None
    s = re.sub(r"[₹,\s]|INR|USD|EUR", "", val, flags=re.IGNORECASE).strip()
    try:
        return float(s)
    except ValueError:
        return None


def _parse_date_to_iso(val: str | None) -> str | None:
    if val is None:
        return None
    s = val.strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%b-%Y", "%m/%d/%Y", "%d.%m.%Y", "%B %d, %Y"):
        try:
            return datetime.strptime(s, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return s


def _fields_match(field: str, extracted: str | None, expected: str | None) -> bool:
    if expected is None or expected == "":
        return extracted is None or extracted == ""
    if extracted is None:
        return False
    if field in NUMERIC_FIELDS:
        a, b = _clean_num(extracted), _clean_num(expected)
        return a is not None and b is not None and abs(a - b) < 0.015
    if field == "tax_rate":
        a, b = _clean_num(extracted), _clean_num(expected)
        if a is None or b is None:
            return False
        # expected is 0.18, extracted from label "Tax (18.0%)" is 18.0
        return abs(a - b * 100.0) < 0.05 or abs(a - b) < 0.001
    if field in DATE_FIELDS:
        return _parse_date_to_iso(extracted) == expected
    return extracted.strip() == expected.strip()


def main() -> None:
    manifest = json.loads((ROOT / "tests/phase1_manifest.json").read_text())
    parser = InvoiceParser(ocr_backend="ocria-nano", quiet=True)

    # Warmup ONNX Runtime once before timing
    parser.parse(ROOT / manifest[0]["relpath"])

    field_hits = {f: 0 for f in SCALAR_FIELDS}
    total_pages = 0
    total_ms = 0.0
    failures: list[tuple[str, str, str, str | None, str | None]] = []

    li_expected_rows = 0
    li_matched_rows = 0
    li_field_hits = {"description": 0, "quantity": 0, "unit_price": 0, "line_total": 0}

    for entry in manifest:
        doc_id = entry["document_id"]
        layout = entry["layout"]
        inp_type = entry["input_type"]
        label = f"{doc_id} ({inp_type})"
        exp = entry["expected"]

        doc = parser.parse(ROOT / entry["relpath"])
        ext = extract_invoice(doc)
        total_pages += len(doc.pages)
        total_ms += doc.elapsed_ms

        for f in SCALAR_FIELDS:
            got = getattr(ext, f).value
            want = exp.get(f)
            if _fields_match(f, got, want):
                field_hits[f] += 1
            else:
                failures.append((label, layout, f, want, got))

        exp_items = exp["line_items"]
        li_expected_rows += len(exp_items)
        if len(ext.line_items) == len(exp_items):
            li_matched_rows += len(exp_items)
        else:
            failures.append((label, layout, "line_items.count", str(len(exp_items)), str(len(ext.line_items))))

        for idx, want_it in enumerate(exp_items):
            if idx >= len(ext.line_items):
                failures.append((label, layout, f"line_items[{idx}]", want_it["description"], None))
                continue
            got_it = ext.line_items[idx]
            for lf in ("description", "quantity", "unit_price", "line_total"):
                gval = getattr(got_it, lf).value
                wval = want_it[lf]
                if lf in ("quantity", "unit_price", "line_total"):
                    a, b = _clean_num(gval), _clean_num(wval)
                    ok = a is not None and b is not None and abs(a - b) < 0.015
                else:
                    ok = gval is not None and gval.strip() == wval.strip()
                if ok:
                    li_field_hits[lf] += 1
                else:
                    failures.append((label, layout, f"line_items[{idx}].{lf}", wval, gval))

    n = len(manifest)
    print(f"\n=== Phase 1 Check: {n} Invoices ({total_pages} pages) ===")
    print(f"Avg warm latency: {total_ms / total_pages:.1f} ms/page\n")
    print(f"{'Field':20s} | {'Match':8s} | {'Rate':7s}")
    print("-" * 41)
    for f in SCALAR_FIELDS:
        print(f"{f:20s} | {field_hits[f]:2d}/{n:<5d} | {100.0 * field_hits[f] / n:5.1f}%")

    print("\n--- Line Items ---")
    print(f"Row count exact match: {li_matched_rows}/{li_expected_rows} rows across {n} invoices")
    for lf, hits in li_field_hits.items():
        print(f"  {lf:15s}: {hits:2d}/{li_expected_rows:<3d} ({100.0 * hits / li_expected_rows:5.1f}%)")

    # Synthetic ₹ fixture check
    print("\n=== Synthetic ₹ Fixture Check ===")
    for ext_name in ("pdf", "png"):
        fpath = ROOT / f"samples/synthetic_inr_fixture.{ext_name}"
        fdoc = parser.parse(fpath)
        fext = extract_invoice(fdoc)
        print(
            f"[{ext_name.upper()}] {fdoc.elapsed_ms:.1f}ms | "
            f"currency={fext.currency.value!r} | "
            f"subtotal={fext.subtotal.value!r} | "
            f"cgst={fext.cgst.value!r} | sgst={fext.sgst.value!r} | igst={fext.igst.value!r} | "
            f"total={fext.total_amount.value!r} | items={len(fext.line_items)}"
        )

    print(f"\n=== Failures ({len(failures)}) ===")
    for doc_lbl, layout, field, want, got in failures:
        print(f"  {doc_lbl:22s} | {layout:18s} | {field:24s} | exp={want!r} | got={got!r}")


if __name__ == "__main__":
    main()
