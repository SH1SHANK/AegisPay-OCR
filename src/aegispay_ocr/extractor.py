"""Coordinate-based rule extractor operating on PageTokens (text_items)."""

from __future__ import annotations

import re

from aegispay_ocr.parser import PageTokens, ParsedDocument, Token, VisualRow
from aegispay_ocr.schema import (
    CURRENCY_CODES,
    CURRENCY_SYMBOL_MAP,
    FieldValue,
    InvoiceExtraction,
    LineItem,
)

_EXACT_SUMMARY_STOP_RE = re.compile(
    r"^(subtotal|sub\s*total|taxable\s+value|round(?:ed)?[\s-]+off|summary\b|total\s*amount|grand\s*total|total\b|continued\s+on\s+next\s+page)",
    re.IGNORECASE,
)
_AMBIGUOUS_SUMMARY_STOP_RE = re.compile(
    r"^(tax\b|sales\s*tax|vat\b|mwst\b|cgst|sgst|igst|discount|shipping|notes\b)",
    re.IGNORECASE,
)
_SUMMARY_STOP_RE = re.compile(
    r"^(subtotal|sub\s*total|taxable\s+value|round(?:ed)?[\s-]+off|summary\b|tax\b|sales\s*tax|vat\b|mwst\b|cgst|sgst|igst|discount|shipping|total\s*amount|grand\s*total|total\b|continued\s+on\s+next\s+page|notes\b)",
    re.IGNORECASE,
)
_LABEL_CONFUSABLES = str.maketrans({"0": "o", "1": "i", "|": "i"})


def _norm_label(text: str) -> str:
    """Normalize common OCR digit/letter confusables in label text only (never values)."""
    return text.lower().translate(_LABEL_CONFUSABLES)


_BILL_TO_RE = re.compile(r"\bbi[il]{2}\s*to\b")
_TAX_ID_LBL_RE = re.compile(r"^(?:tax\s*id|gstin|ust-idnr)\b")
_INVOICE_NO_LBL_RE = re.compile(r"^(?:i?nvo[il]ce\s*(?:no\.?|number|#)|bill)$")
_TAX_ID_RE = re.compile(r"(?:Tax\s*ID|GSTIN|USt-IdNr)\s*:\s*([A-Z0-9-]+)", re.IGNORECASE)
_INVOICE_NO_RE = re.compile(r"(?:I?nvo[il]ce\s*(?:No\.?|Number|#)|INVOICE\s*#|Bill\s*:)\s*:?\s*([A-Z0-9/-]+)", re.IGNORECASE)
_PO_RE = re.compile(r"(?:PO\s*Reference|PO\s*No\.?|PO\s*#)\s*:?\s*([A-Z0-9-]+)", re.IGNORECASE)
_DATE_RE = re.compile(r"\b(?<!Due\s)(?:Invoice\s+)?Date(?:\s+of\s+issue)?\s*:\s*([^|]+?)(?:\s*\||$)", re.IGNORECASE)
_DATE_COLLISION_RE = re.compile(
    r"ate\s*:\s*(\d{1,2}[-/.\s][A-Za-z0-9]+[-/.\s]\d{2,4}|\d{4}-\d{2}-\d{2}|[A-Za-z]+\s+\d{1,2},\s*\d{4})",
    re.IGNORECASE,
)
_DUE_RE = re.compile(r"\bDue(?:\s*Date)?\s*:\s*([^|]+?)(?:\s*\||$)", re.IGNORECASE)
_CURRENCY_LABEL_RE = re.compile(r"\bCurrency\s*:\s*([A-Z]{3})\b", re.IGNORECASE)
_CUR_ALT = "|".join([*CURRENCY_CODES, r"N\$", r"Rs\.?", *(re.escape(s) for s in CURRENCY_SYMBOL_MAP)])
_CURRENCY_IN_HDR_RE = re.compile(rf"\(({_CUR_ALT})\)", re.IGNORECASE)
_CURRENCY_IN_VAL_RE = re.compile(rf"(N\$|Rs\.?|{_CUR_ALT})", re.IGNORECASE)
_TAX_LABEL_RE = re.compile(r"\b(?:sales\s+tax|state\s+tax|county\s+tax|city\s+tax|local\s+tax|tax|vat|mwst|gst|hst|pst)\b", re.IGNORECASE)
_TAX_RATE_RE = re.compile(r"\(?(\d+(?:\.\d+)?)\s*%\)?")
_NON_VENDOR_WORDS = ("tax invoice", "invoice", "page ", "tax id", "gstin", "date of issue", "bill to", "seller", "client")


def _fv(tok: Token, value: str | None = None) -> FieldValue:
    return FieldValue(
        value=tok.text if value is None else value,
        confidence=tok.confidence,
        bbox=tok.bbox,
    )


def _normalize_currency(raw_cur: str) -> str:
    up = raw_cur.upper().rstrip(".")
    if up == "N$":
        return "NAD"
    if up == "RS":
        return "INR"
    return CURRENCY_SYMBOL_MAP.get(raw_cur, up)


def _detect_currency_in_value(val_text: str) -> str | None:
    m_cur = _CURRENCY_IN_VAL_RE.search(val_text)
    if m_cur:
        return _normalize_currency(m_cur.group(1))
    s = val_text.strip()
    if re.match(r"^R\s*\d", s):
        return "ZAR"
    if re.match(r"^Z?K\s*\d", s):
        return "ZMW"
    return None


def _find_table_header(page: PageTokens) -> tuple[int, dict[str, tuple[float, float]]] | None:
    """Locate the line-item table header row and derive column x-ranges."""
    for idx, row in enumerate(page.rows):
        row_l = row.text.lower()
        has_right_cols = any(k in row_l for k in ("qty", "quantity")) and any(
            k in row_l for k in ("unit price", "rate", "net price", "price")
        )
        if not ("description" in row_l or has_right_cols):
            continue

        tokens_to_scan = list(row.tokens)
        # Handle slight page rotation where 'Description' sits one visual row above right-side headers
        if "description" not in row_l and idx > 0 and "description" in page.rows[idx - 1].text.lower():
            tokens_to_scan.extend(page.rows[idx - 1].tokens)

        anchors: list[tuple[str, float]] = []
        has_net_worth = any("net worth" in t.text.lower() for t in tokens_to_scan)
        for tok in tokens_to_scan:
            tl = tok.text.lower()
            if "description" in tl:
                anchors.append(("description", tok.bbox.x))
            elif "hsn" in tl or tl == "sac" or "hsn/sac" in tl:
                anchors.append(("hsn_sac", tok.bbox.cx))
            elif "qty" in tl or "quantity" in tl:
                anchors.append(("quantity", tok.bbox.cx))
            elif "unit price" in tl or "rate" in tl or "net price" in tl or ("price" in tl and "total" not in tl):
                anchors.append(("unit_price", tok.bbox.cx))
            elif (
                "line total" in tl
                or "amount" in tl
                or tl == "total"
                or "net worth" in tl
                or "taxable" in tl
                or (not has_net_worth and "gross" in tl)
            ):
                anchors.append(("line_total", tok.bbox.x2))

        if len(anchors) >= 3:
            anchors.sort(key=lambda a: a[1])
            col_ranges: dict[str, tuple[float, float]] = {}
            for i, (name, pos) in enumerate(anchors):
                if name == "description":
                    left = 0.0
                elif i == 1 and anchors[i][0] == "quantity":
                    left = pos - 0.12 * page.width
                else:
                    left = (anchors[i - 1][1] + pos) / 2.0

                if i == len(anchors) - 1:
                    right = page.width * 1.1
                else:
                    next_name, next_pos = anchors[i + 1]
                    if i == 0 and next_name == "quantity":
                        right = next_pos - 0.12 * page.width
                    else:
                        right = (pos + next_pos) / 2.0
                col_ranges[name] = (left, right)
            return idx, col_ranges
    return None


def _split_two_column_tokens(rows: list[VisualRow], page_width: float) -> tuple[list[Token], list[Token]]:
    """Split header-band tokens into left and right columns by x-coordinate."""
    split_x = page_width * 0.45
    for row in rows:
        for tok in row.tokens:
            if "invoice details" in tok.text.lower():
                split_x = tok.bbox.x - 10.0
                break

    left: list[Token] = []
    right: list[Token] = []
    for row in rows:
        for tok in row.tokens:
            (left if tok.bbox.x < split_x else right).append(tok)
    return left, right


def _extract_masthead(masthead_rows: list[VisualRow], body_rows: list[VisualRow], page_width: float, ext: InvoiceExtraction) -> None:
    """Extract vendor_name, vendor_tax_id, and top-right invoice_number from masthead/seller block."""
    for b_idx, br in enumerate(body_rows):
        for tok in br.tokens:
            if tok.text.lower().strip().rstrip(":") in ("seller", "vendor", "from") and b_idx + 1 < len(body_rows):
                for ntok in body_rows[b_idx + 1].tokens:
                    if abs(ntok.bbox.x - tok.bbox.x) < page_width * 0.2:
                        ext.vendor_name = _fv(ntok, ntok.text)
                        break
                break

    for r in masthead_rows:
        for tok in r.tokens:
            txt = tok.text
            if ext.vendor_tax_id.value is None:
                lbl_part = txt.split(":", 1)[0] if ":" in txt else ""
                m_tax = _TAX_ID_RE.search(txt)
                if m_tax:
                    ext.vendor_tax_id = _fv(tok, m_tax.group(1).strip())
                elif _TAX_ID_LBL_RE.search(_norm_label(lbl_part)) and ":" in txt:
                    val = txt.split(":", 1)[1].strip()
                    if val:
                        ext.vendor_tax_id = _fv(tok, val)
            if ext.invoice_number.value is None:
                m_inv = _INVOICE_NO_RE.search(txt)
                if m_inv and "MISSING" not in m_inv.group(1).upper():
                    ext.invoice_number = _fv(tok, m_inv.group(1).strip())
            if ext.vendor_name.value is None:
                low = _norm_label(txt).strip()
                if not low.endswith(":") and not any(w in low for w in _NON_VENDOR_WORDS) and len(low) > 3:
                    ext.vendor_name = _fv(tok, txt)


def _extract_buyer_column(left_tokens: list[Token], ext: InvoiceExtraction) -> None:
    """Extract buyer_name and buyer_tax_id from the left Bill-To column."""
    saw_bill_to = False
    for tok in sorted(left_tokens, key=lambda t: (t.bbox.cy, t.bbox.x)):
        txt = tok.text
        low = _norm_label(txt)
        if _BILL_TO_RE.search(low):
            saw_bill_to = True
            continue
        if saw_bill_to and ext.buyer_name.value is None and "tax id" not in low and "gstin" not in low:
            ext.buyer_name = _fv(tok, txt)
            continue
        if ext.buyer_tax_id.value is None:
            lbl_part = txt.split(":", 1)[0] if ":" in txt else ""
            if _TAX_ID_LBL_RE.search(_norm_label(lbl_part)) or _TAX_ID_RE.search(txt):
                m_btax = _TAX_ID_RE.search(txt)
                val = m_btax.group(1).strip() if m_btax else txt.split(":", 1)[1].strip()
                if val:
                    ext.buyer_tax_id = _fv(tok, val)


def _extract_metadata_fields(top_rows: list[VisualRow], ext: InvoiceExtraction) -> None:
    """Extract invoice_number, po_number, invoice_date, and due_date across top rows."""
    for r_idx, r in enumerate(top_rows):
        for t_idx, tok in enumerate(r.tokens):
            txt = tok.text
            next_tok = r.tokens[t_idx + 1] if t_idx + 1 < len(r.tokens) else None
            is_label = next_tok is not None and txt.rstrip().endswith(":")
            combined = f"{txt} {next_tok.text}" if is_label and next_tok is not None else txt
            val_tok = next_tok if (is_label and next_tok is not None) else tok

            # Fallback to adjacent row (within 15pt) when label has no value on same row
            if txt.rstrip().endswith(":") and next_tok is None:
                for adj_idx in (r_idx + 1, r_idx - 1):
                    if 0 <= adj_idx < len(top_rows) and abs(top_rows[adj_idx].y_center - r.y_center) <= 15.0:
                        if top_rows[adj_idx].tokens:
                            cand_tok = top_rows[adj_idx].tokens[-1]
                            if not cand_tok.text.rstrip().endswith(":"):
                                combined = f"{txt} {cand_tok.text}"
                                val_tok = cand_tok
                                break

            # Normalize OCR confusables on the label prefix only (never on the value!)
            if ":" in txt:
                lbl_p, rest_p = txt.split(":", 1)
                norm_combined = f"{_norm_label(lbl_p)}:{rest_p}"
                if is_label and next_tok is not None:
                    norm_combined = f"{_norm_label(lbl_p)}: {next_tok.text}"
            else:
                norm_combined = combined

            if ext.invoice_number.value is None:
                m_inv = _INVOICE_NO_RE.search(norm_combined)
                if m_inv and "MISSING" not in m_inv.group(1).upper():
                    ext.invoice_number = _fv(val_tok, m_inv.group(1).strip())
            if ext.po_number.value is None:
                m_po = _PO_RE.search(norm_combined)
                if m_po:
                    ext.po_number = _fv(val_tok, m_po.group(1).strip())
            if ext.invoice_date.value is None:
                m_dt = _DATE_RE.search(norm_combined)
                if m_dt:
                    ext.invoice_date = _fv(val_tok, m_dt.group(1).strip())
                else:
                    m_col = _DATE_COLLISION_RE.search(txt)
                    if m_col and not txt[: m_col.start()].rstrip().lower().endswith(("due", "due d")):
                        ext.invoice_date = _fv(tok, m_col.group(1).strip())
            if ext.due_date.value is None:
                m_due = _DUE_RE.search(norm_combined)
                if m_due:
                    ext.due_date = _fv(val_tok, m_due.group(1).strip())
            if ext.currency.value is None:
                m_cur = _CURRENCY_LABEL_RE.search(norm_combined)
                if m_cur:
                    ext.currency = _fv(val_tok, _normalize_currency(m_cur.group(1)))


def _extract_header_and_metadata(page1: PageTokens, header_end_y: float, ext: InvoiceExtraction) -> None:
    """Extract vendor, buyer, and metadata from page 1 above the line-item table."""
    top_rows = [r for r in page1.rows if r.y_center < header_end_y]
    if not top_rows:
        return

    bill_to_y = header_end_y
    for r in top_rows:
        if any(
            _BILL_TO_RE.search(_norm_label(t.text))
            or any(lbl in _norm_label(t.text) for lbl in ("invoice details", "seller:", "client:"))
            for t in r.tokens
        ):
            bill_to_y = r.y_center
            break

    masthead_rows = [r for r in top_rows if r.y_center < bill_to_y - 2.0]
    body_rows = [r for r in top_rows if r.y_center >= bill_to_y - 2.0]

    _extract_masthead(masthead_rows, body_rows, page1.width, ext)
    left_tokens, _ = _split_two_column_tokens(body_rows, page1.width)
    _extract_buyer_column(left_tokens, ext)
    _extract_metadata_fields(top_rows, ext)


def _assign_row_to_columns(row: VisualRow, col_ranges: dict[str, tuple[float, float]]) -> LineItem:
    """Map tokens on a single VisualRow into LineItem columns by x-center."""
    item = LineItem()
    for tok in row.tokens:
        cx = tok.bbox.cx
        assigned = next((col for col, (x0, x1) in col_ranges.items() if x0 <= cx <= x1), None)
        if assigned is None:
            desc_right = col_ranges["description"][1] if "description" in col_ranges else min(x0 for x0, _ in col_ranges.values())
            lt_left = col_ranges["line_total"][0] if "line_total" in col_ranges else max(x1 for _, x1 in col_ranges.values())
            if tok.bbox.x < desc_right:
                assigned = "description"
            elif cx > lt_left:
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
    return item


def _try_merge_continuation(
    item: LineItem,
    hdr_row: VisualRow,
    rows_after: list[VisualRow],
    r_pos: int,
    col_ranges: dict[str, tuple[float, float]],
    ext: InvoiceExtraction,
) -> bool:
    """Merge skewed-row number halves or multi-line description continuations; return True if consumed."""
    has_nums = bool(item.quantity.value or item.unit_price.value or item.line_total.value)

    if ext.line_items and has_nums and not item.description.value:
        prev = ext.line_items[-1]
        if prev.description.value and not prev.line_total.value:
            prev.quantity = item.quantity
            prev.unit_price = item.unit_price
            prev.line_total = item.line_total
            return True

    desc_right = col_ranges["description"][1] if "description" in col_ranges else min(x0 for x0, _ in col_ranges.values())

    if not ext.line_items and has_nums and not item.description.value:
        for htok in hdr_row.tokens:
            if htok.bbox.x < desc_right and "description" not in htok.text.lower():
                item.description = _fv(htok, htok.text)
                break
        return False

    next_is_skewed_nums = False
    if r_pos + 1 < len(rows_after):
        nxt = rows_after[r_pos + 1]
        if not _SUMMARY_STOP_RE.match(nxt.text.strip()):
            nxt_has_desc = any(t.bbox.cx <= desc_right and not re.match(r"^\d+\.?$", t.text.strip()) for t in nxt.tokens)
            nxt_has_nums = any(t.bbox.cx > desc_right for t in nxt.tokens)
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
        return True

    return False


def _extract_table_rows_on_page(
    page: PageTokens,
    hdr_idx: int,
    col_ranges: dict[str, tuple[float, float]],
    ext: InvoiceExtraction,
) -> float:
    """Extract line items from hdr_idx+1 until summary/page-break; return stop y."""
    hdr_row = page.rows[hdr_idx]
    if ext.currency.value is None:
        m_cur = _CURRENCY_IN_HDR_RE.search(hdr_row.text)
        if m_cur:
            ext.currency = _fv(hdr_row.tokens[-1], _normalize_currency(m_cur.group(1)))

    stop_y = page.height
    rows_after = page.rows[hdr_idx + 1 :]
    for r_pos, row in enumerate(rows_after):
        rtext = row.text.strip()
        if not rtext:
            continue
        if r_pos == 0 and len(row.tokens) == 1 and row.tokens[0].text.lower() in ("worth", "amount", "total", "price"):
            continue

        item = _assign_row_to_columns(row, col_ranges)
        is_exact_stop = bool(
            _EXACT_SUMMARY_STOP_RE.match(rtext) or any(_EXACT_SUMMARY_STOP_RE.match(t.text.strip()) for t in row.tokens)
        )
        is_ambig_stop = bool(
            _AMBIGUOUS_SUMMARY_STOP_RE.match(rtext)
            or any(_AMBIGUOUS_SUMMARY_STOP_RE.match(t.text.strip()) for t in row.tokens)
        )
        has_both_line_cols = (
            item.quantity.value is not None and any(ch.isdigit() for ch in item.quantity.value)
        ) and (
            item.unit_price.value is not None and any(ch.isdigit() for ch in item.unit_price.value)
        )
        if is_exact_stop or (is_ambig_stop and not has_both_line_cols):
            stop_y = row.y_center
            break

        if _try_merge_continuation(item, hdr_row, rows_after, r_pos, col_ranges, ext):
            continue
        if item.description.value or item.line_total.value:
            ext.line_items.append(item)

    return stop_y


def _extract_totals(page: PageTokens, start_y: float, ext: InvoiceExtraction) -> None:
    """Extract summary totals (subtotal, taxes, discount, shipping, total_amount) from rows >= start_y."""
    for row in page.rows:
        if row.y_center < start_y - 2.0 or len(row.tokens) < 2:
            continue
        val_tok = row.tokens[-1]
        if not any(ch.isdigit() for ch in val_tok.text):
            continue

        # Build label from all tokens left of the first numeric, currency, or percent token
        label_tokens: list[Token] = []
        for tok in row.tokens[:-1]:
            if re.search(r"[\d₹$€£%]", tok.text):
                break
            label_tokens.append(tok)
        if not label_tokens:
            label_tokens = [row.tokens[0]]
        label_tok = label_tokens[0]
        label_l = _norm_label(" ".join(t.text for t in label_tokens)).strip()
        full_label_l = " ".join(t.text for t in row.tokens[:-1]).lower().strip()

        if ext.currency.value is None:
            detected_cur = _detect_currency_in_value(val_tok.text)
            if detected_cur:
                ext.currency = _fv(val_tok, detected_cur)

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

        if (label_l.startswith("subtotal") or "taxable value" in label_l) and ext.subtotal.value is None:
            ext.subtotal = _fv(val_tok, val_tok.text)
        elif _TAX_LABEL_RE.search(label_l) and "tax id" not in label_l and "subtotal" not in label_l:
            fv_tax = _fv(val_tok, val_tok.text)
            ext.tax_lines.append(fv_tax)
            if ext.tax_amount.value is None:
                ext.tax_amount = fv_tax
            m_rate = _TAX_RATE_RE.search(full_label_l)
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
        elif (label_l.startswith("shipping") or label_l == "s&h") and ext.shipping_cost.value is None:
            ext.shipping_cost = _fv(val_tok, val_tok.text)
        elif re.search(r"\bround(?:ed)?[\s-]+off\b", label_l) and ext.round_off.value is None:
            ext.round_off = _fv(val_tok, val_tok.text)
        elif "total invoice amount" in label_l:
            ext.total_amount = _fv(val_tok, val_tok.text)
        elif ("total amount" in label_l or label_l in ("total", "total due", "grand total", "amount due", "balance due")) and ext.total_amount.value is None:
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
