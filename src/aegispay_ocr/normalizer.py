"""Phase 2 normalization: amounts (Indian/Western), dates, and Indian GSTIN repair."""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from aegispay_ocr.schema import (
    CURRENCY_CODES,
    CURRENCY_SYMBOL_MAP,
    InvoiceExtraction,
    NormalizedInvoice,
    NormalizedLineItem,
    gstin_checksum_valid,
)

_QUANT_2 = Decimal("0.01")

# Strip currency symbols, ISO codes, Rs./Rs, and OCR-corrupted sign/currency prefixes (e.g. -INR, HINR, -USD)
_SYMBOLS_ESC = re.escape("".join(CURRENCY_SYMBOL_MAP.keys()))
_CODES_ALT = "|".join(CURRENCY_CODES)
_AMOUNT_STRIP_RE = re.compile(rf"[{_SYMBOLS_ESC}\s]|(?:[+-]?H?(?:{_CODES_ALT}))|(?:\bRs\.?)", re.IGNORECASE)
_NUM_EXTRACT_RE = re.compile(r"-?\d+(?:[.,]\d+)*")

_UNAMBIGUOUS_DATE_FORMATS = (
    "%Y-%m-%d",
    "%Y/%m/%d",
    "%d-%b-%Y",
    "%d %b %Y",
    "%B %d, %Y",
    "%b %d, %Y",
    "%d %B %Y",
    "%b %d %Y",
)
_NUMERIC_DATE_RE = re.compile(r"^(\d{1,2})[/.-](\d{1,2})[/.-](\d{2}|\d{4})$")

_DIGIT_CONFUSIONS_MAP = {"O": "0", "Q": "0", "I": "1", "L": "1", "Z": "2", "S": "5", "B": "8"}
_LETTER_CONFUSIONS_MAP = {"0": "O", "1": "I", "2": "Z", "5": "S", "8": "B"}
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
    """Parse integer quantity string (including '2,00' or '2 PCS'), returning None if missing."""
    if not raw:
        return None
    s = raw.strip()
    m_unit = re.match(r"^(\d+(?:[.,]\d+)?)\s+[A-Za-z]+$", s)
    if m_unit:
        s = m_unit.group(1)
    d = parse_amount(s)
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


def _detect_numeric_order(raw: str | None) -> str | None:
    """Return 'DMY', 'MDY', 'AMBIGUOUS', or None for numeric dd/mm/yyyy-like strings."""
    if not raw:
        return None
    m = _NUMERIC_DATE_RE.match(" ".join(raw.strip().split()))
    if not m:
        return None
    a, b = int(m.group(1)), int(m.group(2))
    if a > 12 and 1 <= b <= 12:
        return "DMY"
    if b > 12 and 1 <= a <= 12:
        return "MDY"
    if 1 <= a <= 12 and 1 <= b <= 12 and a != b:
        return "AMBIGUOUS"
    return "EXACT"


def parse_date_iso(
    raw: str | None,
    *,
    prefer_order: str = "DMY",
    warnings: list[str] | None = None,
) -> str | None:
    """Parse date into ISO YYYY-MM-DD; return None + warning when unparseable."""
    if not raw:
        return None
    s = " ".join(raw.strip().split())
    for fmt in _UNAMBIGUOUS_DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue

    m = _NUMERIC_DATE_RE.match(s)
    if m:
        a, b, y_raw = int(m.group(1)), int(m.group(2)), m.group(3)
        y = (2000 + int(y_raw)) if len(y_raw) == 2 else int(y_raw)
        if a > 12:
            day, month = a, b
        elif b > 12:
            month, day = a, b
        elif prefer_order == "MDY":
            month, day = a, b
        else:
            day, month = a, b
        try:
            return date(y, month, day).strftime("%Y-%m-%d")
        except ValueError:
            pass

    if warnings is not None:
        warnings.append(f"unparsed date: {raw!r}")
    return None


def resolve_document_dates(
    raw_inv_date: str | None,
    raw_due_date: str | None,
    *,
    is_indian: bool,
    warnings: list[str],
) -> tuple[str | None, str | None]:
    """Resolve invoice_date and due_date consistently at the document level."""
    ord_inv = _detect_numeric_order(raw_inv_date)
    ord_due = _detect_numeric_order(raw_due_date)

    order: str | None = None
    if ord_inv in ("DMY", "MDY"):
        order = ord_inv
    elif ord_due in ("DMY", "MDY"):
        order = ord_due
    elif is_indian:
        order = "DMY"
    elif ord_inv == "AMBIGUOUS" or ord_due == "AMBIGUOUS":
        if raw_inv_date and raw_due_date:
            d_inv_dmy = parse_date_iso(raw_inv_date, prefer_order="DMY")
            d_due_dmy = parse_date_iso(raw_due_date, prefer_order="DMY")
            d_inv_mdy = parse_date_iso(raw_inv_date, prefer_order="MDY")
            d_due_mdy = parse_date_iso(raw_due_date, prefer_order="MDY")
            dmy_ok = bool(d_inv_dmy and d_due_dmy and d_due_dmy >= d_inv_dmy)
            mdy_ok = bool(d_inv_mdy and d_due_mdy and d_due_mdy >= d_inv_mdy)
            if not dmy_ok and mdy_ok:
                order = "MDY"
            elif dmy_ok and not mdy_ok:
                order = "DMY"

    if order is None:
        order = "DMY"
        if ord_inv == "AMBIGUOUS" or ord_due == "AMBIGUOUS":
            warnings.append("ambiguous date")

    inv_iso = parse_date_iso(raw_inv_date, prefer_order=order, warnings=warnings)
    due_iso = parse_date_iso(raw_due_date, prefer_order=order, warnings=warnings)
    return inv_iso, due_iso


def repair_gstin(
    raw: str | None,
    field_name: str,
    repairs: list[str],
    warnings: list[str] | None = None,
    *,
    is_gstin_context: bool = True,
) -> str | None:
    """Repair single-character OCR corruptions in 15-char Indian GSTINs using mod-36 checksum."""
    if not raw:
        return None
    s = re.sub(r"\s+", "", raw).upper()
    if not is_gstin_context or not _GSTIN_CANDIDATE_RE.match(s):
        return s

    if gstin_checksum_valid(s):
        return s

    candidates: set[str] = set()
    for idx, ch in enumerate(s):
        alts: list[str] = []
        if idx in (0, 1, 7, 8, 9, 10):
            if ch in _DIGIT_CONFUSIONS_MAP:
                alts.append(_DIGIT_CONFUSIONS_MAP[ch])
        elif idx in (2, 3, 4, 5, 6, 11):
            if ch in _LETTER_CONFUSIONS_MAP:
                alts.append(_LETTER_CONFUSIONS_MAP[ch])
        elif idx == 12:
            if ch == "I":
                alts.append("1")
        elif idx == 13:
            if ch != "Z":
                alts.append("Z")
        elif idx == 14:
            if ch in _DIGIT_CONFUSIONS_MAP:
                alts.append(_DIGIT_CONFUSIONS_MAP[ch])
            if ch in _LETTER_CONFUSIONS_MAP:
                alts.append(_LETTER_CONFUSIONS_MAP[ch])

        for alt in alts:
            cand = s[:idx] + alt + s[idx + 1 :]
            if gstin_checksum_valid(cand):
                candidates.add(cand)

    if len(candidates) == 1:
        repaired = next(iter(candidates))
        repairs.append(f"{field_name}: GSTIN OCR repair '{s}' -> '{repaired}'")
        return repaired

    if warnings is not None:
        warnings.append(f"{field_name}: GSTIN '{s}' failed checksum ({len(candidates)} repair candidates)")
    return s


def normalize_invoice(raw: InvoiceExtraction) -> NormalizedInvoice:
    """Normalize raw InvoiceExtraction into typed fields while retaining raw provenance."""
    repairs: list[str] = []
    warnings: list[str] = []

    items = [
        NormalizedLineItem(
            description=it.description.value.strip() if it.description.value else None,
            quantity=parse_int(it.quantity.value),
            unit_price=parse_amount(it.unit_price.value),
            line_total=parse_amount(it.line_total.value),
        )
        for it in raw.line_items
    ]

    tax_amount = parse_amount(raw.tax_amount.value)
    if len(raw.tax_lines) > 1:
        parsed_taxes = [parse_amount(tl.value) for tl in raw.tax_lines]
        valid_taxes = [t for t in parsed_taxes if t is not None]
        if valid_taxes:
            tax_amount = sum(valid_taxes, Decimal("0.00"))

    currency = raw.currency.value.strip().upper() if raw.currency.value else None
    has_gst_tax = any(t is not None for t in (raw.cgst.value, raw.sgst.value, raw.igst.value))
    is_gstin_ctx = currency == "INR" or has_gst_tax

    vendor_tax_id = repair_gstin(
        raw.vendor_tax_id.value, "vendor_tax_id", repairs, warnings, is_gstin_context=is_gstin_ctx
    )
    buyer_tax_id = repair_gstin(
        raw.buyer_tax_id.value, "buyer_tax_id", repairs, warnings, is_gstin_context=is_gstin_ctx
    )
    is_indian = (
        is_gstin_ctx
        or bool(vendor_tax_id and _GSTIN_CANDIDATE_RE.match(vendor_tax_id))
        or bool(buyer_tax_id and _GSTIN_CANDIDATE_RE.match(buyer_tax_id))
    )
    invoice_date, due_date = resolve_document_dates(
        raw.invoice_date.value,
        raw.due_date.value,
        is_indian=is_indian,
        warnings=warnings,
    )

    return NormalizedInvoice(
        raw=raw,
        vendor_name=raw.vendor_name.value.strip() if raw.vendor_name.value else None,
        vendor_tax_id=vendor_tax_id,
        buyer_name=raw.buyer_name.value.strip() if raw.buyer_name.value else None,
        buyer_tax_id=buyer_tax_id,
        invoice_number=raw.invoice_number.value.strip() if raw.invoice_number.value else None,
        invoice_date=invoice_date,
        due_date=due_date,
        po_number=raw.po_number.value.strip() if raw.po_number.value else None,
        currency=currency,
        line_items=items,
        subtotal=parse_amount(raw.subtotal.value),
        tax_rate=parse_tax_rate(raw.tax_rate.value),
        tax_amount=tax_amount,
        cgst=parse_amount(raw.cgst.value),
        sgst=parse_amount(raw.sgst.value),
        igst=parse_amount(raw.igst.value),
        discount=parse_amount(raw.discount.value, positive_only=True),
        shipping_cost=parse_amount(raw.shipping_cost.value),
        round_off=parse_amount(raw.round_off.value),
        total_amount=parse_amount(raw.total_amount.value),
        repairs=repairs,
        warnings=warnings,
    )
