"""Fast, dependency-free unit tests for normalizer, validator, extractor, and batch summary."""

from __future__ import annotations

import unittest
from decimal import Decimal

from aegispay_ocr.extractor import extract_invoice
from aegispay_ocr.normalizer import normalize_invoice, parse_amount, parse_date_iso, repair_gstin, resolve_document_dates
from aegispay_ocr.parser import PageTokens, ParsedDocument, Token, group_into_rows
from aegispay_ocr.pipeline import summarize_batch
from aegispay_ocr.schema import BBox, InvoiceExtraction, NormalizedInvoice, NormalizedLineItem, gstin_check_digit
from aegispay_ocr.validator import validate_invoice


class TestNormalizer(unittest.TestCase):
    def test_parse_amount_formats(self) -> None:
        self.assertEqual(parse_amount("₹ 1,23,456.78"), Decimal("123456.78"))
        self.assertEqual(parse_amount("USD 123,456.78"), Decimal("123456.78"))
        self.assertEqual(parse_amount("5.632,69 €"), Decimal("5632.69"))
        self.assertEqual(parse_amount("37 501,09"), Decimal("37501.09"))
        self.assertEqual(parse_amount("-INR 456.19", positive_only=True), Decimal("456.19"))
        self.assertEqual(parse_amount("HINR 902.91", positive_only=True), Decimal("902.91"))
        self.assertIsNone(parse_amount(None))

    def test_parse_date_iso(self) -> None:
        self.assertEqual(parse_date_iso("2026/06/19"), "2026-06-19")
        self.assertEqual(parse_date_iso("28/11/2026"), "2026-11-28")
        self.assertEqual(parse_date_iso("08-Dec-2024"), "2024-12-08")
        self.assertEqual(parse_date_iso("November 21, 2024"), "2024-11-21")
        w: list[str] = []
        self.assertIsNone(parse_date_iso("not-a-date", warnings=w))
        self.assertEqual(len(w), 1)

    def test_resolve_document_dates_table(self) -> None:
        cases = [
            # (inv_raw, due_raw, is_indian, exp_inv, exp_due, expect_ambig_warn, expect_unparsed_warn)
            ("13/04/2023", None, False, "2023-04-13", None, False, False),
            ("03/05/2024", None, True, "2024-05-03", None, False, False),
            ("03/05/2024", "03/15/2024", False, "2024-03-05", "2024-03-15", False, False),
            ("03/05/2024", None, False, "2024-05-03", None, True, False),
            ("not-a-date", None, False, None, None, False, True),
        ]
        for inv_r, due_r, is_ind, exp_inv, exp_due, exp_ambig, exp_unp in cases:
            w: list[str] = []
            got_inv, got_due = resolve_document_dates(inv_r, due_r, is_indian=is_ind, warnings=w)
            self.assertEqual((got_inv, got_due), (exp_inv, exp_due))
            self.assertEqual("ambiguous date" in w, exp_ambig)
            self.assertEqual(any("unparsed date" in msg for msg in w), exp_unp)

    def test_repair_gstin(self) -> None:
        valid_prefix = "29AABCK1234F1Z"
        valid_gstin = valid_prefix + gstin_check_digit(valid_prefix)
        # Corrupt one char at digit position (2->Z) and one at position 13 (Z->2)
        corrupt_digit = "29AABCK1Z34F1Z" + valid_gstin[14]
        corrupt_z = valid_prefix[:13] + "2" + valid_gstin[14]

        repairs: list[str] = []
        warnings: list[str] = []
        self.assertEqual(repair_gstin(corrupt_digit, "vendor_tax_id", repairs, warnings), valid_gstin)
        self.assertEqual(repair_gstin(corrupt_z, "vendor_tax_id", repairs, warnings), valid_gstin)
        self.assertEqual(len(repairs), 2)
        self.assertEqual(warnings, [])

        # Unfixable (2 corruptions) -> keep original and emit warning, not repair
        unfixable = "29AABCK1Z34F12" + valid_gstin[14]
        self.assertEqual(repair_gstin(unfixable, "vendor_tax_id", repairs, warnings), unfixable)
        self.assertEqual(len(repairs), 2)
        self.assertEqual(len(warnings), 1)

        # Multiple valid candidates (29AABCK1234LIZI -> ...1ZI and ...IZ1) -> warn, not repair
        multi = "29AABCK1234LIZI"
        self.assertEqual(repair_gstin(multi, "vendor_tax_id", repairs, warnings), multi)
        self.assertEqual(len(repairs), 2)
        self.assertEqual(len(warnings), 2)

        # Removed O->0 at index 12: 'O' at index 12 must NOT be mapped to '0'
        o_at_12 = "29AABCK1234FOZ" + gstin_check_digit("29AABCK1234F0Z")
        self.assertEqual(repair_gstin(o_at_12, "vendor_tax_id", repairs, warnings), o_at_12)
        self.assertEqual(len(repairs), 2)
        self.assertEqual(len(warnings), 3)

        # Non-Indian tax IDs are left untouched
        self.assertEqual(repair_gstin("US-85-8078673", "vendor_tax_id", repairs, warnings, is_gstin_context=False), "US-85-8078673")


class TestValidator(unittest.TestCase):
    def test_missing_quantity_recovery(self) -> None:
        inv = NormalizedInvoice(
            raw=InvoiceExtraction(),
            line_items=[
                NormalizedLineItem(
                    description="Enterprise API Gateway License",
                    quantity=None,
                    unit_price=Decimal("21910.30"),
                    line_total=Decimal("131461.80"),
                )
            ],
            subtotal=Decimal("131461.80"),
            total_amount=Decimal("131461.80"),
        )
        out = validate_invoice(inv)
        self.assertTrue(out.validation is not None and out.validation.passed)
        self.assertTrue(out.validation.needs_review)
        self.assertEqual(out.line_items[0].quantity, 6)

    def test_totals_mismatch_flags_error(self) -> None:
        inv = NormalizedInvoice(
            raw=InvoiceExtraction(),
            line_items=[NormalizedLineItem(description="Item", quantity=1, unit_price=Decimal("100.00"), line_total=Decimal("100.00"))],
            subtotal=Decimal("150.00"),
            total_amount=Decimal("150.00"),
        )
        out = validate_invoice(inv)
        self.assertFalse(out.validation.passed)
        self.assertTrue(out.validation.needs_review)
        self.assertTrue(any("subtotal mismatch" in e for e in out.validation.errors))

    def test_round_off_table(self) -> None:
        cases = [
            # (round_off, total_amount, expect_passed, expect_implied_warn)
            (Decimal("0.25"), Decimal("168850.00"), True, False),
            (Decimal("-0.22"), Decimal("168849.53"), True, False),
            (None, Decimal("168850.00"), True, True),     # implied round-off (168849.75 -> 168850)
            (None, Decimal("168855.00"), False, False),   # genuine mismatch must error
        ]
        for ro, tot, exp_pass, exp_warn in cases:
            inv = NormalizedInvoice(
                raw=InvoiceExtraction(),
                subtotal=Decimal("143264.24"),
                igst=Decimal("25585.51"),
                round_off=ro,
                total_amount=tot,
            )
            out = validate_invoice(inv)
            self.assertEqual(out.validation.passed, exp_pass)
            self.assertEqual(any("implied round-off" in w for w in out.validation.warnings), exp_warn)


class TestExtractorAndPipeline(unittest.TestCase):
    def test_header_currency_dollar_maps_to_usd(self) -> None:
        tokens = [
            Token("Acme Corp", BBox(50, 30, 100, 14)),
            Token("Bill To:", BBox(50, 80, 40, 10)),
            Token("Buyer LLC", BBox(50, 95, 60, 10)),
            Token("Invoice #: INV-101", BBox(310, 80, 100, 10)),
            Token("Description", BBox(50, 140, 60, 10)),
            Token("Qty", BBox(320, 140, 20, 10)),
            Token("Unit Price", BBox(390, 140, 50, 10)),
            Token("Amount ($)", BBox(480, 140, 60, 10)),
            Token("Widget", BBox(50, 160, 40, 10)),
            Token("2", BBox(325, 160, 10, 10)),
            Token("50.00", BBox(395, 160, 30, 10)),
            Token("100.00", BBox(485, 160, 40, 10)),
            Token("Subtotal", BBox(310, 200, 50, 10)),
            Token("100.00", BBox(485, 200, 40, 10)),
            Token("TOTAL", BBox(310, 220, 40, 10)),
            Token("100.00", BBox(485, 220, 40, 10)),
        ]
        doc = ParsedDocument(
            pages=[PageTokens(page_num=1, width=595.0, height=842.0, tokens=tokens, rows=group_into_rows(tokens))],
            elapsed_ms=10.0,
        )
        norm = validate_invoice(normalize_invoice(extract_invoice(doc)))
        self.assertEqual(norm.currency, "USD")
        self.assertEqual(norm.invoice_number, "INV-101")
        self.assertEqual(norm.total_amount, Decimal("100.00"))
        self.assertTrue(norm.validation.passed)

    def test_phase3_totals_split_label_and_table_stop(self) -> None:
        tokens = [
            Token("Acme Corp", BBox(50, 30, 100, 14)),
            Token("Description", BBox(50, 100, 60, 10)),
            Token("Qty", BBox(320, 100, 20, 10)),
            Token("Unit Price", BBox(390, 100, 50, 10)),
            Token("Amount", BBox(480, 100, 50, 10)),
            # Line item whose description starts with 'Shipping' must NOT stop table when qty+unit_price exist
            Token("Shipping charges", BBox(50, 120, 90, 10)),
            Token("1", BBox(325, 120, 10, 10)),
            Token("500.00", BBox(395, 120, 35, 10)),
            Token("500.00", BBox(485, 120, 35, 10)),
            Token("Subtotal", BBox(310, 160, 50, 10)),
            Token("500.00", BBox(485, 160, 35, 10)),
            # Split tax label ('Sales' + 'Tax')
            Token("Sales", BBox(310, 180, 30, 10)),
            Token("Tax", BBox(345, 180, 20, 10)),
            Token("18%", BBox(370, 180, 20, 10)),
            Token("90.00", BBox(485, 180, 35, 10)),
            Token("TOTAL", BBox(310, 200, 40, 10)),
            Token("590.00", BBox(485, 200, 35, 10)),
        ]
        doc = ParsedDocument(
            pages=[PageTokens(page_num=1, width=595.0, height=842.0, tokens=tokens, rows=group_into_rows(tokens))],
            elapsed_ms=5.0,
        )
        norm = validate_invoice(normalize_invoice(extract_invoice(doc)))
        self.assertEqual(len(norm.line_items), 1)
        self.assertEqual(norm.line_items[0].description, "Shipping charges")
        self.assertEqual(norm.tax_amount, Decimal("90.00"))
        self.assertEqual(norm.total_amount, Decimal("590.00"))
        self.assertTrue(norm.validation.passed)

    def test_exact_total_row_with_qty_sum_stops_table(self) -> None:
        tokens = [
            Token("Acme Corp", BBox(50, 30, 100, 14)),
            Token("Description", BBox(50, 100, 60, 10)),
            Token("Qty", BBox(320, 100, 20, 10)),
            Token("Unit Price", BBox(390, 100, 50, 10)),
            Token("Amount", BBox(480, 100, 50, 10)),
            Token("Steel Rod", BBox(50, 120, 60, 10)),
            Token("12", BBox(325, 120, 15, 10)),
            Token("100.00", BBox(395, 120, 35, 10)),
            Token("1,200.00", BBox(485, 120, 45, 10)),
            # Summary Total row carrying a quantity sum (12) in the qty column
            Token("Total", BBox(50, 150, 35, 10)),
            Token("12", BBox(325, 150, 15, 10)),
            Token("1,200.00", BBox(485, 150, 45, 10)),
        ]
        doc = ParsedDocument(
            pages=[PageTokens(page_num=1, width=595.0, height=842.0, tokens=tokens, rows=group_into_rows(tokens))],
            elapsed_ms=5.0,
        )
        norm = normalize_invoice(extract_invoice(doc))
        self.assertEqual(len(norm.line_items), 1)
        self.assertEqual(norm.total_amount, Decimal("1200.00"))

    def test_hsn_sac_column_and_ocr_bill_to_label(self) -> None:
        tokens = [
            Token("Bharat Traders Pvt Ltd", BBox(50, 30, 140, 14)),
            Token("Bil1 To:", BBox(50, 80, 45, 10)),
            Token("Om Industries Pvt Ltd", BBox(50, 95, 120, 10)),
            Token("Description", BBox(40, 140, 60, 10)),
            Token("HSN/SAC", BBox(190, 140, 50, 10)),
            Token("Qty Unit", BBox(270, 140, 45, 10)),
            Token("Rate", BBox(350, 140, 30, 10)),
            Token("Taxable", BBox(430, 140, 50, 10)),
            Token("Housekeeping Services", BBox(40, 160, 110, 10)),
            Token("998533", BBox(195, 160, 35, 10)),
            Token("2 MONTH", BBox(272, 160, 40, 10)),
            Token("15,930.00", BBox(345, 160, 45, 10)),
            Token("31,860.00", BBox(430, 160, 45, 10)),
            Token("Taxable Value", BBox(310, 200, 70, 10)),
            Token("31,860.00", BBox(430, 200, 45, 10)),
            Token("Round Off", BBox(310, 215, 55, 10)),
            Token("0.00", BBox(430, 215, 25, 10)),
            Token("Grand Total", BBox(310, 230, 65, 10)),
            Token("31,860.00", BBox(430, 230, 45, 10)),
        ]
        doc = ParsedDocument(
            pages=[PageTokens(page_num=1, width=595.0, height=842.0, tokens=tokens, rows=group_into_rows(tokens))],
            elapsed_ms=5.0,
        )
        norm = validate_invoice(normalize_invoice(extract_invoice(doc)))
        self.assertEqual(norm.buyer_name, "Om Industries Pvt Ltd")
        self.assertEqual(len(norm.line_items), 1)
        self.assertEqual(norm.line_items[0].description, "Housekeeping Services")
        self.assertEqual(norm.line_items[0].quantity, 2)
        self.assertEqual(norm.round_off, Decimal("0.00"))
        self.assertTrue(norm.validation.passed)

    def test_summarize_batch(self) -> None:
        results = [
            {"meta": {"source_file": "a.pdf", "num_pages": 2, "latency_ms": 200.0}, "validation": {"passed": True, "needs_review": False}},
            {"meta": {"source_file": "b.pdf", "num_pages": 0, "latency_ms": 0.0}, "error": "corrupt"},
        ]
        s = summarize_batch(results)
        self.assertEqual(s.total_files, 2)
        self.assertEqual(s.passed, 1)
        self.assertEqual(s.errors, 1)
        self.assertEqual(s.avg_ms_per_page, 100.0)


if __name__ == "__main__":
    unittest.main()
