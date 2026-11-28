"""Coordinate-based rule extractor operating on PageTokens (text_items)."""

from __future__ import annotations

import re
from typing import Optional

from aegispay_ocr.parser import PageTokens, ParsedDocument, Token, VisualRow
from aegispay_ocr.schema import BBox, FieldValue, InvoiceExtraction, LineItem

_TABLE_HEADER_KEYWORDS = ("description", "qty", "quantity", "unit price", "rate", "line total", "amount")
_SUMMARY_STOP_RE = re.compile(
    r"^(subtotal|sub\s*total|summary\b|tax\b|sales\s*tax|vat\b|mwst\b|cgst|sgst|igst|discount|shipping|total\s*amount|total\b|continued\s+on\s+next\s+page|notes\b)",
    re.IGNORECASE,
)
_TAX_ID_RE = re.compile(r"(?:Tax\s*ID|GSTIN|USt-IdNr)\s*:\s*([A-Z0-9-]+)", re.IGNORECASE)
_INVOICE_NO_RE = re.compile(r"(?:I?nvoice\s*(?:No\.?|Number|#)|INVOICE\s*#)\s*:?\s*([A-Z0-9/-]+)", re.IGNORECASE)
_PO_RE = re.compile(r"(?:PO\s*Reference|PO\s*No\.?|PO\s*#)\s*:?\s*([A-Z0-9-]+)", re.IGNORECASE)
_DATE_RE = re.compile(r"\b(?<!Due\s)Date(?:\s+of\s+issue)?\s*:\s*([^|]+?)(?:\s*\||$)", re.IGNORECASE)
_DATE_COLLISION_RE = re.compile(
    r"ate\s*:\s*(\d{1,2}[-/.\s][A-Za-z0-9]+[-/.\s]\d{2,4}|\d{4}-\d{2}-\d{2}|[A-Za-z]+\s+\d{1,2},\s*\d{4})",
    re.IGNORECASE,
)
_DUE_RE = re.compile(r"\bDue(?:\s*Date)?\s*:\s*([^|]+?)(?:\s*\||$)", re.IGNORECASE)
_CURRENCY_IN_HDR_RE = re.compile(r"\((INR|USD|EUR|GBP|ZAR|NAD|ZMW|₹|\$|€|£)\)", re.IGNORECASE)
_CURRENCY_IN_VAL_RE = re.compile(r"(₹|\$|€|£|INR|USD|EUR|GBP|ZAR|NAD|ZMW)")
_CURRENCY_SYMBOL_MAP = {"₹": "INR", "$": "USD", "€": "EUR", "£": "GBP"}
_TAX_RATE_RE = re.compile(r"\(?(\d+(?:\.\d+)?)\s*%\)?")
_NON_VENDOR_WORDS = ("tax invoice", "invoice", "page ", "tax id", "gstin", "date of issue", "bill to", "seller", "client")


def _fv(tok: Token, value: Optional[str] = None) -> FieldValue:
    return FieldValue(
        value=tok.text if value is None else value,
        confidence=tok.confidence,
        bbox=tok.bbox,
    )


def _find_table_header(page: PageTokens) -> Optional[tuple[int, dict[str, tuple[float, float]]]]:
    """Locate the line-item table header row and derive column x-ranges."""
    for idx, row in enumerate(page.rows):
        row_l = row.text.lower()
        has_right_cols = any(k in row_l for k in ("qty", "quantity")) and any(
            k in row_l for k in ("unit price", "rate", "net price")
        )
        if not ("description" in row_l or has_right_cols):
            continue

        anchors: list[tuple[str, float]] = []
        tokens_to_scan = list(row.tokens)
        # Handle slight page rotation where 'Description' sits one visual row above right-side headers
        if "description" not in row_l and idx > 0 and "description" in page.rows[idx - 1].text.lower():
            tokens_to_scan.extend(page.rows[idx - 1].tokens)

        has_net_worth = any("net worth" in t.text.lower() for t in tokens_to_scan)
        for tok in tokens_to_scan:
            tl = tok.text.lower()
            if "description" in tl:
                anchors.append(("description", tok.bbox.x))
            elif "qty" in tl or "quantity" in tl:
                anchors.append(("quantity", tok.bbox.cx))
            elif "unit price" in tl or "rate" in tl or "net price" in tl:
                anchors.append(("unit_price", tok.bbox.cx))
            elif "line total" in tl or "amount" in tl or tl == "total" or "net worth" in tl or (not has_net_worth and "gross" in tl):
                anchors.append(("line_total", tok.bbox.x2))

        if len(anchors) >= 3:
            anchors.sort(key=lambda a: a[1])
            col_ranges: dict[str, tuple[float, float]] = {}
            for i, (name, pos) in enumerate(anchors):
                if name == "description":
                    left = 0.0
                else:
                    left = (anchors[i - 1][1] + pos) / 2.0
                    if i == 1:
                        left = pos - 0.12 * page.width
                if i == len(anchors) - 1:
                    right = page.width * 1.1
                else:
                    next_pos = anchors[i + 1][1]
                    if i == 0:
                        right = next_pos - 0.12 * page.width
                    else:
                        right = (pos + next_pos) / 2.0
                col_ranges[name] = (left, right)
            return idx, col_ranges
    return None


def _split_two_column_tokens(rows: list[VisualRow], page_width: float) -> tuple[list[Token], list[Token]]:
    """Split header-band tokens into left and right columns by x-coordinate."""
    split_x = page_width * 0.45
    # Prefer anchoring on 'Invoice Details:' if present
    for row in rows:
        for tok in row.tokens:
            if "invoice details" in tok.text.lower():
                split_x = tok.bbox.x - 10.0
                break

    left: list[Token] = []
    right: list[Token] = []
    for row in rows:
        for tok in row.tokens:
            if tok.bbox.x < split_x:
                left.append(tok)
            else:
                right.append(tok)
    return left, right


def _extract_header_and_metadata(page1: PageTokens, header_end_y: float, ext: InvoiceExtraction) -> None:
    """Extract vendor, buyer, and metadata from page 1 above the line-item table."""
    top_rows = [r for r in page1.rows if r.y_center < header_end_y]
    if not top_rows:
        return

    # Find Bill To / Seller / Invoice Details row to separate vendor masthead from 2-column body
    bill_to_y = header_end_y
    for r in top_rows:
        if any(
            any(lbl in t.text.lower() for lbl in ("bill to", "invoice details", "seller:", "client:"))
            for t in r.tokens
        ):
            bill_to_y = r.y_center
            break

    masthead_rows = [r for r in top_rows if r.y_center < bill_to_y - 2.0]
    body_rows = [r for r in top_rows if r.y_center >= bill_to_y - 2.0]

    # Check if Seller: / Vendor: appears explicitly in body_rows
    for b_idx, br in enumerate(body_rows):
        for tok in br.tokens:
            if tok.text.lower().strip().rstrip(":") in ("seller", "vendor", "from"):
                if b_idx + 1 < len(body_rows):
                    for ntok in body_rows[b_idx + 1].tokens:
                        if abs(ntok.bbox.x - tok.bbox.x) < page1.width * 0.2:
                            ext.vendor_name = _fv(ntok, ntok.text)
                            break
                break

    # Masthead: vendor_name, vendor_tax_id, and sometimes invoice_number (modern_minimal)
    for r in masthead_rows:
        for tok in r.tokens:
            txt = tok.text
            if ext.vendor_tax_id.value is None:
                m_tax = _TAX_ID_RE.search(txt)
                if m_tax:
                    ext.vendor_tax_id = _fv(tok, m_tax.group(1).strip())
            if ext.invoice_number.value is None:
                m_inv = _INVOICE_NO_RE.search(txt)
                if m_inv and "MISSING" not in m_inv.group(1).upper():
                    ext.invoice_number = _fv(tok, m_inv.group(1).strip())
            if ext.vendor_name.value is None:
                low = txt.lower().strip()
                if (
                    not low.endswith(":")
                    and not any(w in low for w in _NON_VENDOR_WORDS)
                    and len(low) > 3
                ):
                    ext.vendor_name = _fv(tok, txt)

    # Two-column body: split left (Bill To / Seller) and right (Invoice Details / Client)
    left_tokens, right_tokens = _split_two_column_tokens(body_rows, page1.width)

    # Left column: buyer_name (line after Bill To:) and buyer_tax_id
    saw_bill_to = False
    for tok in sorted(left_tokens, key=lambda t: (t.bbox.cy, t.bbox.x)):
        txt = tok.text
        low = txt.lower()
        if "bill to" in low:
            saw_bill_to = True
            continue
        if saw_bill_to and ext.buyer_name.value is None and "tax id" not in low and "gstin" not in low:
            ext.buyer_name = _fv(tok, txt)
            continue
        if ext.buyer_tax_id.value is None:
            m_btax = _TAX_ID_RE.search(txt)
            if m_btax:
                ext.buyer_tax_id = _fv(tok, m_btax.group(1).strip())

    # Metadata: scan all top_rows (both single-token 'Label: Val' and adjacent-token 'Label:' + 'Val')
    for r in top_rows:
        for t_idx, tok in enumerate(r.tokens):
            txt = tok.text
            next_tok = r.tokens[t_idx + 1] if t_idx + 1 < len(r.tokens) else None
            combined = f"{txt} {next_tok.text}" if (next_tok is not None and txt.rstrip().endswith(":")) else txt

            if ext.invoice_number.value is None:
                m_inv = _INVOICE_NO_RE.search(combined)
                if m_inv and "MISSING" not in m_inv.group(1).upper():
                    ext.invoice_number = _fv(next_tok if (next_tok and txt.rstrip().endswith(":")) else tok, m_inv.group(1).strip())
            if ext.po_number.value is None:
                m_po = _PO_RE.search(combined)
                if m_po:
                    ext.po_number = _fv(next_tok if (next_tok and txt.rstrip().endswith(":")) else tok, m_po.group(1).strip())
            if ext.invoice_date.value is None:
                m_dt = _DATE_RE.search(combined)
                if m_dt:
                    ext.invoice_date = _fv(next_tok if (next_tok and txt.rstrip().endswith(":")) else tok, m_dt.group(1).strip())
                else:
                    m_col = _DATE_COLLISION_RE.search(txt)
                    if m_col and not txt[: m_col.start()].rstrip().lower().endswith(("due", "due d")):
                        ext.invoice_date = _fv(tok, m_col.group(1).strip())
            if ext.due_date.value is None:
                m_due = _DUE_RE.search(combined)
                if m_due:
                    ext.due_date = _fv(next_tok if (next_tok and txt.rstrip().endswith(":")) else tok, m_due.group(1).strip())


def _extract_table_rows_on_page(
    page: PageTokens,
    hdr_idx: int,
    col_ranges: dict[str, tuple[float, float]],
    ext: InvoiceExtraction,
) -> float:
    """Extract line items from hdr_idx+1 until summary/page-break; return stop y."""
    # Check currency in table header row
    if ext.currency.value is None:
        hdr_row = page.rows[hdr_idx]
        m_cur = _CURRENCY_IN_HDR_RE.search(hdr_row.text)
        if m_cur:
            cur = "INR" if m_cur.group(1) == "₹" else m_cur.group(1).upper()
            ext.currency = _fv(hdr_row.tokens[-1], cur)

    stop_y = page.height
    rows_after = page.rows[hdr_idx + 1 :]
    for r_pos, row in enumerate(rows_after):
        rtext = row.text.strip()
        if not rtext:
            continue
        if _SUMMARY_STOP_RE.match(rtext) or any(_SUMMARY_STOP_RE.match(t.text.strip()) for t in row.tokens):
            stop_y = row.y_center
            break
        # Skip wrapped table-header fragments (e.g. 'worth' from 'Gross worth') right below header
        if r_pos == 0 and len(row.tokens) == 1 and row.tokens[0].text.lower() in ("worth", "amount", "total", "price"):
            continue

        item = LineItem()
        for tok in row.tokens:
            cx = tok.bbox.cx
            # Assign token to column by x-center
            assigned = None
            for col_name, (x0, x1) in col_ranges.items():
                if x0 <= cx <= x1:
                    assigned = col_name
                    break
            if assigned is None:
                # Fallback: rightmost token is line_total, leftmost is description
                if tok.bbox.x < col_ranges["description"][1]:
                    assigned = "description"
                elif cx > col_ranges["line_total"][0]:
                    assigned = "line_total"

            if assigned == "description":
                if item.description.value is None:
                    item.description = _fv(tok, tok.text)
                else:
                    item.description = FieldValue(
                        value=f"{item.description.value} {tok.text}",
                        confidence=item.description.confidence,
                        bbox=item.description.bbox,
                    )
            elif assigned == "quantity" and item.quantity.value is None:
                item.quantity = _fv(tok, tok.text)
            elif assigned == "unit_price" and item.unit_price.value is None:
                item.unit_price = _fv(tok, tok.text)
            elif assigned == "line_total" and item.line_total.value is None:
                item.line_total = _fv(tok, tok.text)

        # Merge skewed-row pairs (e.g. rotated scans where description is one visual row above numbers)
        has_nums = bool(item.quantity.value or item.unit_price.value or item.line_total.value)
        if (
            ext.line_items
            and has_nums
            and not item.description.value
            and ext.line_items[-1].description.value
            and not ext.line_items[-1].line_total.value
        ):
            prev = ext.line_items[-1]
            prev.quantity = item.quantity
            prev.unit_price = item.unit_price
            prev.line_total = item.line_total
            continue

        # Also check if description was on the header row due to rotation (e.g. DOC-00050)
        if (
            not ext.line_items
            and has_nums
            and not item.description.value
        ):
            for htok in page.rows[hdr_idx].tokens:
                if htok.bbox.x < col_ranges["description"][1] and "description" not in htok.text.lower():
                    item.description = _fv(htok, htok.text)
                    break

        # Multi-line item description continuation (text only in description column),
        # unless the next row is a numbers-only skewed row belonging to this description.
        next_is_skewed_nums = False
        if r_pos + 1 < len(rows_after):
            nxt = rows_after[r_pos + 1]
            if not _SUMMARY_STOP_RE.match(nxt.text.strip()):
                nxt_has_desc = any(t.bbox.cx <= col_ranges["description"][1] and not re.match(r"^\d+\.?$", t.text.strip()) for t in nxt.tokens)
                nxt_has_nums = any(t.bbox.cx > col_ranges["description"][1] for t in nxt.tokens)
                next_is_skewed_nums = nxt_has_nums and not nxt_has_desc

        if (
            ext.line_items
            and item.description.value
            and not has_nums
            and not next_is_skewed_nums
            and not re.match(r"^\d+\.?$", item.description.value.strip())
        ):
            prev = ext.line_items[-1]
            if prev.description.value:
                prev.description = FieldValue(
                    value=f"{prev.description.value} {item.description.value}",
                    confidence=prev.description.confidence,
                    bbox=prev.description.bbox,
                )
            continue

        if item.description.value or item.line_total.value:
            ext.line_items.append(item)

    return stop_y


def _extract_totals(page: PageTokens, start_y: float, ext: InvoiceExtraction) -> None:
    """Extract summary totals (subtotal, taxes, discount, shipping, total_amount) from rows >= start_y."""
    for row in page.rows:
        if row.y_center < start_y - 2.0:
            continue
        if len(row.tokens) < 2:
            continue
        label_tok = row.tokens[0]
        label_l = label_tok.text.lower().strip()
        val_tok = row.tokens[-1]

        # Capture currency from total/subtotal value if not yet set
        if ext.currency.value is None:
            m_cur = _CURRENCY_IN_VAL_RE.search(val_tok.text)
            if m_cur:
                raw_c = m_cur.group(1)
                cur = _CURRENCY_SYMBOL_MAP.get(raw_c, raw_c.upper())
                ext.currency = _fv(val_tok, cur)

        # Handle multi-column summary row: Total | <net> | <vat> | <gross> (even if '$' is split)
        if label_l == "total" and len(row.tokens) >= 4:
            val_toks = [t for t in row.tokens[1:] if any(ch.isdigit() for ch in t.text)]
            if len(val_toks) == 3:
                if ext.subtotal.value is None:
                    ext.subtotal = _fv(val_toks[0], val_toks[0].text)
                if ext.tax_amount.value is None:
                    ext.tax_amount = _fv(val_toks[1], val_toks[1].text)
                if ext.total_amount.value is None:
                    ext.total_amount = _fv(val_toks[2], val_toks[2].text)
                continue

        if label_l.startswith("subtotal") and ext.subtotal.value is None:
            ext.subtotal = _fv(val_tok, val_tok.text)
        elif (
            label_l.startswith(("tax", "sales tax", "vat", "mwst"))
            and ext.tax_amount.value is None
        ):
            ext.tax_amount = _fv(val_tok, val_tok.text)
            m_rate = _TAX_RATE_RE.search(label_tok.text)
            if m_rate and ext.tax_rate.value is None:
                ext.tax_rate = _fv(label_tok, m_rate.group(1))
        elif label_l.startswith("cgst") and ext.cgst.value is None:
            ext.cgst = _fv(val_tok, val_tok.text)
        elif label_l.startswith("sgst") and ext.sgst.value is None:
            ext.sgst = _fv(val_tok, val_tok.text)
        elif label_l.startswith("igst") and ext.igst.value is None:
            ext.igst = _fv(val_tok, val_tok.text)
        elif label_l.startswith("discount") and ext.discount.value is None:
            ext.discount = _fv(val_tok, val_tok.text)
        elif label_l.startswith("shipping") and ext.shipping_cost.value is None:
            ext.shipping_cost = _fv(val_tok, val_tok.text)
        elif ("total amount" in label_l or label_l in ("total", "grand total", "amount due", "balance due")) and ext.total_amount.value is None:
            ext.total_amount = _fv(val_tok, val_tok.text)


def extract_invoice(doc: ParsedDocument) -> InvoiceExtraction:
    """Extract structured invoice fields from a ParsedDocument using coordinate rules."""
    ext = InvoiceExtraction()
    if not doc.pages:
        return ext

    for page_idx, page in enumerate(doc.pages):
        hdr = _find_table_header(page)
        header_end_y = page.rows[hdr[0]].y_center if hdr is not None else page.height * 0.35

        if page_idx == 0:
            _extract_header_and_metadata(page, header_end_y, ext)

        if hdr is not None:
            hdr_idx, col_ranges = hdr
            stop_y = _extract_table_rows_on_page(page, hdr_idx, col_ranges, ext)
            _extract_totals(page, stop_y, ext)
        else:
            _extract_totals(page, page.height * 0.5, ext)

    return ext
