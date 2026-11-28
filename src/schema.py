"""Data models for Phase 1 invoice extraction with bbox and confidence provenance."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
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
