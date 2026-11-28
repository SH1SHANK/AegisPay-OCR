"""Data models for Phase 1 invoice extraction with bbox and confidence provenance."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from decimal import Decimal
from typing import Any, Optional


@dataclass(frozen=True)
class BBox:
    """Axis-aligned bounding box in page coordinates (origin top-left)."""

    x: float
    y: float
    width: float
    height: float
    page: int = 1

    @property
    def x2(self) -> float:
        return self.x + self.width

    @property
    def y2(self) -> float:
        return self.y + self.height

    @property
    def cx(self) -> float:
        return self.x + self.width / 2.0

    @property
    def cy(self) -> float:
        return self.y + self.height / 2.0


@dataclass
class FieldValue:
    """Extracted scalar field with optional OCR confidence and bounding box."""

    value: Optional[str] = None
    confidence: Optional[float] = None
    bbox: Optional[BBox] = None


@dataclass
class LineItem:
    """Extracted invoice line item (raw/lightly cleaned strings)."""

    description: FieldValue = field(default_factory=FieldValue)
    quantity: FieldValue = field(default_factory=FieldValue)
    unit_price: FieldValue = field(default_factory=FieldValue)
    line_total: FieldValue = field(default_factory=FieldValue)


@dataclass
class InvoiceExtraction:
    """Target Phase 1 extraction output for a single invoice."""

    # Header / Parties
    vendor_name: FieldValue = field(default_factory=FieldValue)
    vendor_tax_id: FieldValue = field(default_factory=FieldValue)
    buyer_name: FieldValue = field(default_factory=FieldValue)
    buyer_tax_id: FieldValue = field(default_factory=FieldValue)

    # Metadata
    invoice_number: FieldValue = field(default_factory=FieldValue)
    invoice_date: FieldValue = field(default_factory=FieldValue)
    due_date: FieldValue = field(default_factory=FieldValue)
    po_number: FieldValue = field(default_factory=FieldValue)
    currency: FieldValue = field(default_factory=FieldValue)

    # Line Items
    line_items: list[LineItem] = field(default_factory=list)

    # Totals
    subtotal: FieldValue = field(default_factory=FieldValue)
    tax_rate: FieldValue = field(default_factory=FieldValue)
    tax_amount: FieldValue = field(default_factory=FieldValue)
    cgst: FieldValue = field(default_factory=FieldValue)
    sgst: FieldValue = field(default_factory=FieldValue)
    igst: FieldValue = field(default_factory=FieldValue)
    discount: FieldValue = field(default_factory=FieldValue)
    shipping_cost: FieldValue = field(default_factory=FieldValue)
    total_amount: FieldValue = field(default_factory=FieldValue)

    def to_dict(self) -> dict[str, Any]:
        """Serialize extraction to a JSON-compatible dict."""
        return asdict(self)


def _dec_to_float(val: Optional[Decimal]) -> Optional[float]:
    if val is None:
        return None
    return round(float(val), 2)


@dataclass
class NormalizedLineItem:
    """Normalized and arithmetic-checked invoice line item."""

    description: Optional[str] = None
    quantity: Optional[int] = None
    unit_price: Optional[Decimal] = None
    line_total: Optional[Decimal] = None


@dataclass
class ValidationReport:
    """Outcome of arithmetic and sanity validation checks."""

    passed: bool = True
    needs_review: bool = False
    repairs: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


@dataclass
class NormalizedInvoice:
    """Normalized typed invoice alongside raw extraction provenance."""

    raw: InvoiceExtraction

    # Document metadata
    source_file: Optional[str] = None
    num_pages: int = 1
    latency_ms: float = 0.0

    # Header / Parties
    vendor_name: Optional[str] = None
    vendor_tax_id: Optional[str] = None
    buyer_name: Optional[str] = None
    buyer_tax_id: Optional[str] = None

    # Metadata
    invoice_number: Optional[str] = None
    invoice_date: Optional[str] = None
    due_date: Optional[str] = None
    po_number: Optional[str] = None
    currency: Optional[str] = None

    # Line Items
    line_items: list[NormalizedLineItem] = field(default_factory=list)

    # Totals
    subtotal: Optional[Decimal] = None
    tax_rate: Optional[Decimal] = None
    tax_amount: Optional[Decimal] = None
    cgst: Optional[Decimal] = None
    sgst: Optional[Decimal] = None
    igst: Optional[Decimal] = None
    discount: Optional[Decimal] = None
    shipping_cost: Optional[Decimal] = None
    total_amount: Optional[Decimal] = None

    repairs: list[str] = field(default_factory=list)
    validation: Optional[ValidationReport] = None

    def to_dict(self, include_raw: bool = False) -> dict[str, Any]:
        """Serialize normalized invoice to lean JSON (or include raw provenance when include_raw=True)."""
        val_dict = (
            asdict(self.validation)
            if self.validation is not None
            else {"passed": True, "needs_review": False, "repairs": list(self.repairs), "warnings": [], "errors": []}
        )
        out: dict[str, Any] = {
            "meta": {
                "source_file": self.source_file,
                "num_pages": self.num_pages,
                "latency_ms": round(self.latency_ms, 2),
            },
            "vendor": {
                "name": self.vendor_name,
                "tax_id": self.vendor_tax_id,
            },
            "buyer": {
                "name": self.buyer_name,
                "tax_id": self.buyer_tax_id,
            },
            "invoice": {
                "number": self.invoice_number,
                "date": self.invoice_date,
                "due_date": self.due_date,
                "po_number": self.po_number,
                "currency": self.currency,
            },
            "line_items": [
                {
                    "description": it.description,
                    "quantity": it.quantity,
                    "unit_price": _dec_to_float(it.unit_price),
                    "line_total": _dec_to_float(it.line_total),
                }
                for it in self.line_items
            ],
            "totals": {
                "subtotal": _dec_to_float(self.subtotal),
                "tax_rate": _dec_to_float(self.tax_rate),
                "tax_amount": _dec_to_float(self.tax_amount),
                "cgst": _dec_to_float(self.cgst),
                "sgst": _dec_to_float(self.sgst),
                "igst": _dec_to_float(self.igst),
                "discount": _dec_to_float(self.discount),
                "shipping_cost": _dec_to_float(self.shipping_cost),
                "total_amount": _dec_to_float(self.total_amount),
            },
            "validation": val_dict,
        }
        if include_raw:
            out["raw"] = self.raw.to_dict()
        return out
