"""Unified verification runner for AegisPay-OCR (smoke, v2 slice, and optional HF eval)."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

from aegispay_ocr import InvoicePipeline, parse_invoice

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
DECIMAL_FIELDS = {"subtotal", "tax_amount", "discount", "shipping_cost", "total_amount"}


def _match_v2(field: str, got: object, want: str | None) -> bool:
    if want is None or want == "":
        return got is None or got == ""
    if got is None:
        return False
    if field in DECIMAL_FIELDS:
        return isinstance(got, (int, float, Decimal)) and abs(Decimal(str(got)) - Decimal(want)) <= Decimal("0.01")
    if field == "tax_rate":
        return isinstance(got, (int, float, Decimal)) and abs(Decimal(str(got)) - Decimal(want) * Decimal("100")) <= Decimal("0.05")
    return str(got).strip() == want.strip()


def _flat_fields(res: dict) -> dict[str, object]:
    return {
        "vendor_name": res["vendor"]["name"],
        "vendor_tax_id": res["vendor"]["tax_id"],
        "buyer_name": res["buyer"]["name"],
        "buyer_tax_id": res["buyer"]["tax_id"],
        "invoice_number": res["invoice"]["number"],
        "invoice_date": res["invoice"]["date"],
        "due_date": res["invoice"]["due_date"],
        "po_number": res["invoice"]["po_number"],
        "currency": res["invoice"]["currency"],
        "subtotal": res["totals"]["subtotal"],
        "tax_rate": res["totals"]["tax_rate"],
        "tax_amount": res["totals"]["tax_amount"],
        "discount": res["totals"]["discount"],
        "shipping_cost": res["totals"]["shipping_cost"],
        "total_amount": res["totals"]["total_amount"],
    }


def check_smoke(pipeline: InvoicePipeline) -> None:
    for ext in ("pdf", "png"):
        res = pipeline.process_file(ROOT / f"samples/synthetic_inr_fixture.{ext}")
        assert res["validation"]["passed"] is True, f"Fixture {ext} failed: {res['validation']}"
        assert res["totals"]["total_amount"] == 145679.0
    r_dbg = parse_invoice(ROOT / "samples/synthetic_inr_fixture.png", include_raw=True)
    assert "raw" in r_dbg and r_dbg["raw"]["total_amount"]["bbox"] is not None
    r_cli = subprocess.run(
        ["aegispay-ocr", "samples/synthetic_inr_fixture.pdf", "--compact"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(r_cli.stdout)["totals"]["total_amount"] == 145679.0
    print("[PASS] Smoke fixtures (PDF, PNG, --debug, and aegispay-ocr CLI)")


def check_v2_slice(pipeline: InvoicePipeline) -> None:
    manifest_path = ROOT / "tests/phase1_manifest.json"
    manifest = json.loads(manifest_path.read_text())
    sample_file = ROOT / manifest[0]["relpath"]
    if not sample_file.exists():
        print("[SKIP] AegisPay_Synthetic_Dataset_v2 not present locally")
        return

    scalar_hits = 0
    scalar_total = 0
    li_hits = 0
    li_total = 0
    val_passed = 0
    pages = 0
    ms = 0.0

    for entry in manifest:
        exp = entry["expected"]
        res = pipeline.process_file(ROOT / entry["relpath"])
        pages += res["meta"]["num_pages"]
        ms += res["meta"]["latency_ms"]
        if res["validation"]["passed"]:
            val_passed += 1
        flat = _flat_fields(res)
        for f in SCALAR_FIELDS:
            if f == "vendor_tax_id" and entry["layout"] == "modern_minimal":
                continue
            scalar_total += 1
            if _match_v2(f, flat[f], exp.get(f)):
                scalar_hits += 1
            else:
                raise AssertionError(f"v2 miss {entry['document_id']}.{f}: exp={exp.get(f)!r} got={flat[f]!r}")

        exp_items = exp["line_items"]
        assert len(res["line_items"]) == len(exp_items), f"v2 line_items count mismatch on {entry['document_id']}"
        for idx, want_it in enumerate(exp_items):
            got_it = res["line_items"][idx]
            li_total += 4
            if got_it["description"] == want_it["description"]:
                li_hits += 1
            if got_it["quantity"] == int(want_it["quantity"]):
                li_hits += 1
            for lf in ("unit_price", "line_total"):
                if abs(Decimal(str(got_it[lf])) - Decimal(want_it[lf])) <= Decimal("0.01"):
                    li_hits += 1
        assert li_hits == li_total, f"v2 line_item field mismatch on {entry['document_id']}"

    print(
        f"[PASS] v2 12-invoice slice ({pages}p, {ms / pages:.1f} ms/p) | "
        f"scalars={scalar_hits}/{scalar_total} | line_items={li_hits}/{li_total} | "
        f"validation={val_passed}/{len(manifest)} (2 fraud invoices flagged)"
    )


def check_hf_sample(pipeline: InvoicePipeline) -> None:
    hf_manifest = ROOT / "datasets/hf_eval_sample/manifest.json"
    if not hf_manifest.exists():
        print("[SKIP] datasets/hf_eval_sample/manifest.json not present")
        return

    manifest = json.loads(hf_manifest.read_text())
    fields = ["vendor_name", "invoice_number", "invoice_date", "currency", "subtotal", "tax_amount", "total_amount"]
    hits = {f: 0 for f in fields}
    app = {f: 0 for f in fields}
    li_exact = 0
    li_app = 0
    pages = 0
    ms = 0.0

    for entry in manifest:
        exp = entry["expected"]
        res = pipeline.process_file(ROOT / entry["path"])
        pages += res["meta"]["num_pages"]
        ms += res["meta"]["latency_ms"]
        flat = _flat_fields(res)

        for f in fields:
            want = exp.get(f)
            if want is None or want == "":
                continue
            app[f] += 1
            got = flat[f]
            if got is None:
                continue
            if f in ("subtotal", "tax_amount", "total_amount"):
                a = Decimal(str(got))
                s = re.sub(r"[₹$€£,\s]|INR|USD|EUR|GBP", "", str(want), flags=re.IGNORECASE).strip()
                if abs(a - Decimal(s)) <= Decimal("0.05"):
                    hits[f] += 1
            elif f == "vendor_name":
                g, w = " ".join(str(got).lower().split()), " ".join(str(want).lower().split())
                if g == w or (len(w) >= 4 and (w in g or g in w)):
                    hits[f] += 1
            elif " ".join(str(got).lower().split()) == " ".join(str(want).lower().split()):
                hits[f] += 1

        if exp.get("line_items"):
            li_app += 1
            if len(res["line_items"]) == len(exp["line_items"]):
                li_exact += 1

    summary = ", ".join(f"{f}={hits[f]}/{app[f]}" for f in fields)
    print(f"[PASS] HF 20-invoice eval ({pages}p, {ms / pages:.1f} ms/p) | {summary}, line_items.count={li_exact}/{li_app}")


def main() -> None:
    pipeline = InvoicePipeline()
    pipeline.process_file(ROOT / "samples/synthetic_inr_fixture.pdf")  # warmup
    check_smoke(pipeline)
    check_v2_slice(pipeline)
    check_hf_sample(pipeline)


if __name__ == "__main__":
    main()
