"""Phase 2 normalization: amounts (Indian/Western), dates, and Indian GSTIN repair."""

from __future__ import annotations

import re
from datetime import datetime
from decimal import Decimal, InvalidOperation

from aegispay_ocr.schema import InvoiceExtraction, NormalizedInvoice, NormalizedLineItem

_QUANT_2 = Decimal("0.01")

# Strip currency symbols, ISO codes, and OCR-corrupted sign/currency prefixes (e.g. -INR, HINR, -USD)
_AMOUNT_STRIP_RE = re.compile(r"[₹$€£\s]|(?:[+-]?H?(?:INR|USD|EUR|GBP|ZAR|NAD|ZMW))", re.IGNORECASE)
_NUM_EXTRACT_RE = re.compile(r"-?\d+(?:[.,]\d+)*")

_DATE_FORMATS = (
    "%Y-%m-%d",
    "%Y/%m/%d",
    "%d/%m/%Y",
    "%d-%m-%Y",
    "%d-%b-%Y",
    "%d %b %Y",
    "%d.%m.%Y",
    "%B %d, %Y",
    "%d %B %Y",
    "%m/%d/%Y",
)

_DIGIT_CONFUSIONS = str.maketrans({"O": "0", "Q": "0", "I": "1", "L": "1", "Z": "2", "S": "5", "B": "8"})
_LETTER_CONFUSIONS = str.maketrans({"0": "O", "1": "I", "2": "Z", "5": "S", "8": "B"})
_GSTIN_CANDIDATE_RE = re.compile(r"^[0-9A-Z]{15}$")


def parse_amount(raw: str | None, *, positive_only: bool = False) -> Decimal | None:
    """Parse Indian (1,23,456.78), Western (123,456.78), and European (5.632,69) amounts into Decimal."""
    if not raw:
        return None
    cleaned = _AMOUNT_STRIP_RE.sub("", raw).strip()
    m = _NUM_EXTRACT_RE.search(cleaned)
    if not m:
        return None
    num_str = m.group(0)
    if "," in num_str and "." in num_str:
        # Whichever separator appears last is the decimal point
        if num_str.rfind(",") > num_str.rfind("."):
            num_str = num_str.replace(".", "").replace(",", ".")
        else:
            num_str = num_str.replace(",", "")
    elif "," in num_str:
        # Comma-only: treat as decimal if 1-2 trailing digits (e.g. 247,84), else thousands
        if re.search(r",\d{1,2}$", num_str):
            num_str = num_str.replace(",", ".")
        else:
            num_str = num_str.replace(",", "")
    try:
        val = Decimal(num_str).quantize(_QUANT_2)
    except InvalidOperation:
        return None
    return abs(val) if positive_only else val


def parse_int(raw: str | None) -> int | None:
    """Parse integer quantity string (including '2,00' or '2.00'), returning None if missing."""
    if not raw:
        return None
    d = parse_amount(raw)
    if d is not None and d == d.to_integral_value():
        return int(d)
    return None


def parse_tax_rate(raw: str | None) -> Decimal | None:
    """Normalize tax rate string (e.g. '18%' or '18.0') into numeric percentage Decimal."""
    if not raw:
        return None
    cleaned = raw.replace("%", "").strip()
    m = _NUM_EXTRACT_RE.search(cleaned)
    if not m:
        return None
    try:
        return Decimal(m.group(0))
    except InvalidOperation:
        return None


def parse_date_iso(raw: str | None) -> str | None:
    """Parse common Indian and ISO date formats into YYYY-MM-DD."""
    if not raw:
        return None
    s = " ".join(raw.strip().split())
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return s


def repair_gstin(raw: str | None, field_name: str, repairs: list[str]) -> str | None:
    """Normalize and apply positional OCR repair to 15-char Indian GSTIN candidates."""
    if not raw:
        return None
    s = re.sub(r"\s+", "", raw).upper()
    # Skip non-Indian tax IDs (e.g. US-85-..., DE761...)
    if not _GSTIN_CANDIDATE_RE.match(s):
        return s

    chars = list(s)
    # Digit-only positions: 0-1 (state code), 7-10 (PAN digits)
    for idx in (0, 1, 7, 8, 9, 10):
        chars[idx] = chars[idx].translate(_DIGIT_CONFUSIONS)

    # Letter-only positions: 2-6 (PAN letters), 11 (PAN last char)
    for idx in (2, 3, 4, 5, 6, 11):
        chars[idx] = chars[idx].translate(_LETTER_CONFUSIONS)

    # Position 12 (13th char, entity number 1-9/A-Z): prefer '1' over 'I', '0'->'O'
    if chars[12] == "I":
        chars[12] = "1"
    elif chars[12] == "O":
        chars[12] = "0"

    # Position 13 (14th char): always 'Z'
    chars[13] = "Z"

    repaired = "".join(chars)
    if repaired != s:
        repairs.append(f"{field_name}: GSTIN OCR repair '{s}' -> '{repaired}'")
    return repaired


def normalize_invoice(raw: InvoiceExtraction) -> NormalizedInvoice:
    """Normalize raw InvoiceExtraction into typed fields while retaining raw provenance."""
    repairs: list[str] = []

    items = [
        NormalizedLineItem(
            description=it.description.value.strip() if it.description.value else None,
            quantity=parse_int(it.quantity.value),
            unit_price=parse_amount(it.unit_price.value),
            line_total=parse_amount(it.line_total.value),
        )
        for it in raw.line_items
    ]

    return NormalizedInvoice(
        raw=raw,
        vendor_name=raw.vendor_name.value.strip() if raw.vendor_name.value else None,
        vendor_tax_id=repair_gstin(raw.vendor_tax_id.value, "vendor_tax_id", repairs),
        buyer_name=raw.buyer_name.value.strip() if raw.buyer_name.value else None,
        buyer_tax_id=repair_gstin(raw.buyer_tax_id.value, "buyer_tax_id", repairs),
        invoice_number=raw.invoice_number.value.strip() if raw.invoice_number.value else None,
        invoice_date=parse_date_iso(raw.invoice_date.value),
        due_date=parse_date_iso(raw.due_date.value),
        po_number=raw.po_number.value.strip() if raw.po_number.value else None,
        currency=raw.currency.value.strip().upper() if raw.currency.value else None,
        line_items=items,
        subtotal=parse_amount(raw.subtotal.value),
        tax_rate=parse_tax_rate(raw.tax_rate.value),
        tax_amount=parse_amount(raw.tax_amount.value),
        cgst=parse_amount(raw.cgst.value),
        sgst=parse_amount(raw.sgst.value),
        igst=parse_amount(raw.igst.value),
        discount=parse_amount(raw.discount.value, positive_only=True),
        shipping_cost=parse_amount(raw.shipping_cost.value),
        total_amount=parse_amount(raw.total_amount.value),
        repairs=repairs,
    )
