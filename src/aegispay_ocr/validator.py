"""Phase 2 arithmetic validation, missing-quantity recovery, and sanity checks."""

from __future__ import annotations

from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from aegispay_ocr.schema import GSTIN_REGEX, NormalizedInvoice, ValidationReport, gstin_checksum_valid


def validate_invoice(inv: NormalizedInvoice) -> NormalizedInvoice:
    """Run arithmetic cross-checks, safe quantity recovery, and sanity checks."""
    repairs = list(inv.repairs)
    warnings: list[str] = list(inv.warnings)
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
        round_off = inv.round_off or Decimal("0.00")
        expected_total = inv.subtotal - discount + effective_tax + shipping + round_off
        diff = abs(expected_total - inv.total_amount)
        if diff > Decimal("0.05"):
            is_implied_round_off = (
                inv.round_off is None
                and diff < Decimal("1.00")
                and inv.total_amount == inv.total_amount.to_integral_value()
                and expected_total.quantize(Decimal("1"), rounding=ROUND_HALF_UP) == inv.total_amount
            )
            if is_implied_round_off:
                warnings.append(
                    f"implied round-off: {expected_total} rounds to {inv.total_amount}"
                )
            else:
                errors.append(
                    f"total mismatch: {inv.subtotal} - {discount} + {effective_tax} + {shipping} + {round_off} = {expected_total} != {inv.total_amount}"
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

    # 4. GSTIN format & checksum warning (when 15-char candidate and Indian GST context)
    is_gstin_ctx = inv.currency == "INR" or any(t is not None for t in (inv.cgst, inv.sgst, inv.igst))
    for fname in ("vendor_tax_id", "buyer_tax_id"):
        val = getattr(inv, fname)
        if not val or not is_gstin_ctx or len(val) != 15:
            continue
        if not GSTIN_REGEX.match(val):
            warnings.append(f"{fname}: '{val}' does not match Indian GSTIN schema")
        elif not gstin_checksum_valid(val):
            msg = f"{fname}: '{val}' failed mod-36 GSTIN checksum (synthetic/non-standard)"
            if not any(fname in w and "failed checksum" in w for w in warnings):
                warnings.append(msg)

    inv.repairs = repairs
    inv.validation = ValidationReport(
        passed=(len(errors) == 0),
        needs_review=bool(errors or repairs),
        repairs=repairs,
        warnings=warnings,
        errors=errors,
    )
    return inv
