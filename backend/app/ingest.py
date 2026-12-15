"""Turn a PDF manual into page-accurate chunks.

Chunks never cross a page, so every citation points at exactly one page.
Tables are kept row by row, and rows of fault tables become one chunk each.
"""
import re
from collections import Counter
from dataclasses import dataclass, field

import pymupdf

MAX_CHARS = 1200
MIN_CHARS = 40
MAX_DRAWINGS_FOR_TABLES = 1500

BULLETS = str.maketrans({"": "•", "": "•", "": "•", "": " ", "": "", " ": " "})
FAULT_FIRST_COL = re.compile(r"^(code|fault|alarm|warning|error|id no)\b", re.I)
FAULT_OTHER_COL = re.compile(r"cause|remed|what to do|action|description|solution", re.I)
CODE_CELL = re.compile(r"^[A-Za-z]{0,4}[\-\s]?\d{1,5}$|^[A-Za-z]{2,5}\d?$")
# "1: Over-current during acceleration (ocA)" style lists map numeric IDs to keypad codes.
CODE_LIST = re.compile(r"^\s*(\d{1,3}):\s*([^\n(]{4,80}(?:\n[^\n(:]{0,60})?)\(\s*([A-Za-z][A-Za-z0-9]{1,5})\s*\)", re.M)


@dataclass
class ChunkData:
    page: int
    section: str
    kind: str
    text: str
    codes: list[str] = field(default_factory=list)
    has_figure: bool = False


def clean(text: str) -> str:
    text = (text or "").translate(BULLETS)
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\s*\n\s*", "\n", text).strip()


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _boilerplate(pages_text: list[str]) -> set[str]:
    """Running headers and footers: short lines repeated on many pages (page numbers masked)."""
    if len(pages_text) < 8:
        return set()
    counts = Counter()
    for text in pages_text:
        lines = [l.strip() for l in text.split("\n") if l.strip()]
        for line in set(lines[:4] + lines[-3:]):
            counts[re.sub(r"\d+", "#", line)] += 1
    threshold = max(5, len(pages_text) * 0.15)
    # Pure numbers are kept: they are often fault IDs, not page numbers.
    return {line for line, n in counts.items() if n >= threshold and len(line) < 90 and re.search(r"[A-Za-z]{3}", line)}


def _code_map(pages_text: list[str]) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for i, text in enumerate(pages_text):
        if "fault record" not in text.lower():
            continue
        # The list usually continues onto the next page or two.
        for page_text in pages_text[i:i + 3]:
            for num, _name, code in CODE_LIST.findall(page_text.translate(BULLETS)):
                mapping.setdefault(num, code)
    return mapping


def _split(lines: list[str], limit: int = MAX_CHARS) -> list[str]:
    parts, buf = [], ""
    for line in lines:
        while len(line) > limit:
            cut = line.rfind(" ", 0, limit)
            cut = cut if cut > 0 else limit
            if buf:
                parts.append(buf)
                buf = ""
            parts.append(line[:cut])
            line = line[cut:].strip()
        if buf and len(buf) + len(line) + 1 > limit:
            parts.append(buf)
            # Carry the last line over so a sentence split across chunks stays findable.
            tail = buf.rsplit("\n", 1)[-1]
            buf = tail if len(tail) < 200 else ""
        buf = f"{buf}\n{line}" if buf else line
    if buf:
        parts.append(buf)
    return parts


def _section_path(stack: list[tuple[int, str]]) -> str:
    return " > ".join(title for _, title in stack)[:500]


def _push(stack: list[tuple[int, str]], level: int, title: str) -> None:
    while stack and stack[-1][0] >= level:
        stack.pop()
    stack.append((level, title))


def _table_chunks(rows: list[list[str]], page: int, section: str, codes_by_id: dict[str, str]) -> list[ChunkData]:
    rows = [[clean(c) for c in row] for row in rows]
    rows = [r for r in rows if any(r)]
    if len(rows) < 2:
        return []
    header = [c.replace("\n", " ") for c in rows[0]]
    body = rows[1:]
    is_fault = bool(FAULT_FIRST_COL.match(header[0])) and any(FAULT_OTHER_COL.search(h) for h in header[1:])

    def row_text(row: list[str]) -> str:
        return "\n".join(f"{h or 'Info'}: {c}" for h, c in zip(header, row) if c)

    if not is_fault:
        return [ChunkData(page, section, "table", part) for part in _split([row_text(r).replace("\n", "; ") for r in body])]

    merged: list[list[str]] = []
    for row in body:
        if not row[0] and merged:  # continuation of the row above
            merged[-1] = [f"{a}\n{b}".strip() for a, b in zip(merged[-1], row)]
        else:
            merged.append(row)

    uses_ids = header[0].lower().startswith("id no") and re.search(r"error|fault", section, re.I)
    chunks = []
    for row in merged:
        first = row[0].split("\n")[0].strip()
        codes = [first] if CODE_CELL.match(first) else []
        text = row_text(row)
        if uses_ids and first in codes_by_id:
            codes.append(codes_by_id[first])
            text = f"Fault code: {codes_by_id[first]}\n{text}"
        for part in _split(text.split("\n"), MAX_CHARS * 2):
            chunks.append(ChunkData(page, section, "fault", part, codes))
    return chunks


def parse_pdf(path: str, progress=None) -> tuple[list[ChunkData], int]:
    """Return (chunks, page_count). Raises ValueError for PDFs with no readable text."""
    doc = pymupdf.open(path)
    if doc.needs_pass:
        raise ValueError("This PDF is password protected.")
    pages_text = [page.get_text() for page in doc]
    boiler = _boilerplate(pages_text)
    codes_by_id = _code_map(pages_text)
    headings: dict[int, list[tuple[int, str]]] = {}
    for level, title, page_no in doc.get_toc():
        title = clean(title).replace("\n", " ")
        if title:
            headings.setdefault(page_no, []).append((level, title))

    stack: list[tuple[int, str]] = []
    chunks: list[ChunkData] = []
    for number, page in enumerate(doc, start=1):
        if progress and number % 50 == 0:
            progress(number, len(doc))
        pending = list(headings.get(number, []))
        raw = pages_text[number - 1]
        if raw.count(". . .") > 8 or raw.count(".....") > 8:  # table of contents page
            for level, title in pending:
                _push(stack, level, title)
            continue

        drawings = page.get_drawings()
        has_figure = bool(page.get_images()) or len(drawings) > 60
        tables = []
        # Ruled tables need vector lines. Pages with thousands of them are diagrams, where the
        # table search takes minutes; their page image is still shown with citations.
        if 0 < len(drawings) <= MAX_DRAWINGS_FOR_TABLES:
            try:
                tables = [(pymupdf.Rect(t.bbox), t.extract()) for t in page.find_tables(use_layout=False).tables]
            except Exception:  # a malformed table must not stop the whole manual
                tables = []

        lines: list[str] = []

        def flush():
            for part in _split(lines):
                if len(part) >= MIN_CHARS:
                    chunks.append(ChunkData(number, _section_path(stack), "text", part, has_figure=has_figure))
            lines.clear()

        for block in page.get_text("blocks", sort=True):
            x0, y0, x1, y1, text, _no, block_type = block
            if block_type != 0:
                continue
            center = pymupdf.Point((x0 + x1) / 2, (y0 + y1) / 2)
            if any(center in rect for rect, _ in tables):
                continue
            for line in clean(text).split("\n"):
                if not line or re.sub(r"\d+", "#", line) in boiler:
                    continue
                for i, (level, title) in enumerate(pending):
                    if len(line) > 2 and _norm(line) and _norm(title).endswith(_norm(line)):
                        flush()
                        _push(stack, level, title)
                        del pending[i]
                        break
                lines.append(line)
        # Headings whose text was not found (graphics, odd fonts) still apply to this page.
        for level, title in pending:
            _push(stack, level, title)
        flush()

        for _rect, rows in tables:
            for chunk in _table_chunks(rows, number, _section_path(stack), codes_by_id):
                chunk.has_figure = has_figure
                if len(chunk.text) >= 20:
                    chunks.append(chunk)

    page_count = len(doc)
    doc.close()
    if not chunks:
        raise ValueError("No readable text found. Scanned PDFs need OCR before upload.")
    return chunks, page_count


def render_page(path: str, number: int, zoom: float = 1.6) -> bytes:
    """PNG of one page, so citations show tables and diagrams exactly as printed."""
    with pymupdf.open(path) as doc:
        if not 1 <= number <= len(doc):
            raise IndexError("page out of range")
        return doc[number - 1].get_pixmap(matrix=pymupdf.Matrix(zoom, zoom)).tobytes("png")
