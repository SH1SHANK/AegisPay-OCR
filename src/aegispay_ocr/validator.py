"""Phase 2 arithmetic validation, missing-quantity recovery, and sanity checks."""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal

from aegispay_ocr.schema import NormalizedInvoice, ValidationReport

_GSTIN_REGEX = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
_MOD36_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def _gstin_checksum_valid(gstin: str) -> bool:
    """Verify standard Indian GSTIN mod-36 check digit (15th character)."""
    if not _GSTIN_REGEX.match(gstin):
        return False
    total = 0
    for idx, ch in enumerate(gstin[:14]):
        code = _MOD36_CHARS.index(ch)
        factor = 1 if idx % 2 == 0 else 2
        prod = code * factor
        total += (prod // 36) + (prod % 36)
    expected_code = (36 - (total % 36)) % 36
    return gstin[14] == _MOD36_CHARS[expected_code]


def validate_invoice(inv: NormalizedInvoice) -> NormalizedInvoice:
    """Run arithmetic cross-checks, safe quantity recovery, and sanity checks."""
    repairs = list(inv.repairs)
    warnings: list[str] = []
    errors: list[str] = []

    # 1. Line-item math & missing-quantity recovery
    line_sum = Decimal("0.00")
    has_line_totals = False

    for idx, item in enumerate(inv.line_items):
        if (
            (item.quantity is None or item.quantity <= 0)
            and item.unit_price is not None
            and item.unit_price > Decimal("0")
            and item.line_total is not None
            and item.line_total > Decimal("0")
        ):
            inferred = item.line_total / item.unit_price
            rounded = int(round(inferred))
            if rounded >= 1 and abs(inferred - Decimal(rounded)) <= Decimal("0.01"):
                item.quantity = rounded
                repairs.append(
                    f"line_items[{idx}].quantity: recovered {rounded} from {item.line_total}/{item.unit_price}"
                )

        if item.quantity is not None and item.unit_price is not None and item.line_total is not None:
            expected_lt = Decimal(item.quantity) * item.unit_price
            if abs(expected_lt - item.line_total) > Decimal("0.02"):
                errors.append(
                    f"line_items[{idx}]: {item.quantity} * {item.unit_price} = {expected_lt} != {item.line_total}"
                )

        if item.line_total is not None:
            line_sum += item.line_total
            has_line_totals = True

    # 2. Invoice totals math
    if has_line_totals and inv.subtotal is not None:
        if abs(line_sum - inv.subtotal) > Decimal("0.05"):
            errors.append(f"subtotal mismatch: sum(line_totals)={line_sum} != subtotal={inv.subtotal}")

    if inv.tax_amount is not None:
        effective_tax = inv.tax_amount
    elif any(t is not None for t in (inv.cgst, inv.sgst, inv.igst)):
        effective_tax = (inv.cgst or Decimal("0.00")) + (inv.sgst or Decimal("0.00")) + (inv.igst or Decimal("0.00"))
    else:
        effective_tax = Decimal("0.00")

    if inv.subtotal is not None and inv.total_amount is not None:
        discount = inv.discount or Decimal("0.00")
        shipping = inv.shipping_cost or Decimal("0.00")
        expected_total = inv.subtotal - discount + effective_tax + shipping
        if abs(expected_total - inv.total_amount) > Decimal("0.05"):
            errors.append(
                f"total mismatch: {inv.subtotal} - {discount} + {effective_tax} + {shipping} = {expected_total} != {inv.total_amount}"
            )

    # 3. Date sanity check
    if inv.invoice_date and inv.due_date:
        try:
            d_inv = date.fromisoformat(inv.invoice_date)
            d_due = date.fromisoformat(inv.due_date)
            if d_due < d_inv:
                errors.append(f"due_date ({inv.due_date}) < invoice_date ({inv.invoice_date})")
        except ValueError:
            warnings.append(f"unparsed date format: invoice_date={inv.invoice_date!r}, due_date={inv.due_date!r}")

    # 4. GSTIN format & checksum warning
    for fname in ("vendor_tax_id", "buyer_tax_id"):
        val = getattr(inv, fname)
        if not val:
            continue
        if len(val) == 15 and not val.startswith(("US", "DE")):
            if not _GSTIN_REGEX.match(val):
                warnings.append(f"{fname}: '{val}' does not match Indian GSTIN schema")
            elif not _gstin_checksum_valid(val):
                warnings.append(f"{fname}: '{val}' failed mod-36 GSTIN checksum (synthetic/non-standard)")

    inv.repairs = repairs
    inv.validation = ValidationReport(
        passed=(len(errors) == 0),
        needs_review=bool(errors or repairs),
        repairs=repairs,
        warnings=warnings,
        errors=errors,
    )
    return inv
