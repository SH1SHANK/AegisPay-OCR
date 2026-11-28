"""Thin LiteParse + OCRia-nano-1 wrapper producing coordinate-grouped page tokens."""

from __future__ import annotations

import os
import statistics
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from liteparse import LiteParse

from aegispay_ocr.schema import BBox


@dataclass(frozen=True)
class Token:
    """Normalized text_item token from LiteParse."""

    text: str
    bbox: BBox
    confidence: float | None = None
    font_name: str | None = None


@dataclass
class VisualRow:
    """Tokens aligned on the same horizontal visual line, sorted left-to-right."""

    y_center: float
    tokens: list[Token]

    @property
    def text(self) -> str:
        return " ".join(t.text for t in self.tokens)


@dataclass
class PageTokens:
    """Structured tokens and visual rows for a single page."""

    page_num: int
    width: float
    height: float
    tokens: list[Token]
    rows: list[VisualRow]


@dataclass
class ParsedDocument:
    """Parsed multi-page document ready for coordinate-based extraction."""

    pages: list[PageTokens]
    elapsed_ms: float


def group_into_rows(tokens: list[Token], y_tol: float | None = None) -> list[VisualRow]:
    """Group tokens into visual rows by y-center tolerance, sorted top-to-bottom, left-to-right."""
    if not tokens:
        return []

    if y_tol is None:
        heights = [t.bbox.height for t in tokens if t.bbox.height > 0]
        med_h = statistics.median(heights) if heights else 10.0
        y_tol = max(4.0, 0.45 * med_h)

    sorted_tokens = sorted(tokens, key=lambda t: (t.bbox.cy, t.bbox.x))
    rows: list[VisualRow] = []

    for tok in sorted_tokens:
        if rows and abs(tok.bbox.cy - rows[-1].y_center) <= y_tol:
            row = rows[-1]
            row.tokens.append(tok)
            row.y_center = sum(t.bbox.cy for t in row.tokens) / len(row.tokens)
        else:
            rows.append(VisualRow(y_center=tok.bbox.cy, tokens=[tok]))

    for row in rows:
        row.tokens.sort(key=lambda t: t.bbox.x)

    return rows


class InvoiceParser:
    """LiteParse + OCRia-nano-1 wrapper exposing coordinate-grouped text_items."""

    def __init__(
        self,
        ocr_backend: str = "ocria-nano",
        dpi: float | None = None,
        quiet: bool = True,
    ) -> None:
        if ocr_backend == "ocria-nano":
            model_root = Path(os.environ.get("LITEPARSE_MODEL_DIR", Path.home() / ".cache/liteparse/models"))
            if not (model_root / "ocria-nano").is_dir():
                raise RuntimeError(
                    "ocria-nano models not found in local LiteParse cache. "
                    "Run: lit models pull ocria-nano"
                )
        self._parser = LiteParse(
            ocr_backend=ocr_backend,
            dpi=dpi,
            quiet=quiet,
        )

    def parse(self, source: str | Path | Sequence[str | Path]) -> ParsedDocument:
        """Parse a PDF/image path or sequence of page image paths into PageTokens."""
        t0 = time.perf_counter()
        pages: list[PageTokens] = []

        if isinstance(source, (str, Path)):
            sources: list[str | Path] = [source]
            multi_image = False
        else:
            sources = list(source)
            multi_image = True

        page_offset = 0
        for src in sources:
            res = self._parser.parse(str(src))
            if not res.pages:
                raise ValueError(f"No extractable pages found in {src}")
            for idx, pg in enumerate(res.pages):
                pnum = (page_offset + 1) if multi_image else (pg.page_num or idx + 1)
                tokens = [
                    Token(
                        text=ti.text.strip(),
                        bbox=BBox(
                            x=float(ti.x),
                            y=float(ti.y),
                            width=float(ti.width),
                            height=float(ti.height),
                            page=pnum,
                        ),
                        confidence=ti.confidence,
                        font_name=ti.font_name,
                    )
                    for ti in pg.text_items
                    if ti.text and ti.text.strip()
                ]
                pages.append(
                    PageTokens(
                        page_num=pnum,
                        width=float(pg.width),
                        height=float(pg.height),
                        tokens=tokens,
                        rows=group_into_rows(tokens),
                    )
                )
                page_offset += 1

        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return ParsedDocument(pages=pages, elapsed_ms=elapsed_ms)
