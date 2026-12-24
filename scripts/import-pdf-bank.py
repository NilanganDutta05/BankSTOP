#!/usr/bin/env python3
"""Convert the question-bank PDFs into content/*.json.

This is an authoring helper, not part of the site build. It needs:

    pip install pymupdf pymupdf4llm

Usage (from the repository root):

    python scripts/import-pdf-bank.py \
        --multimedia "C:\\path\\to\\Multimedia_Answer_Bank.pdf" \
        --cyber "C:\\path\\to\\CYBER_SECURITY_Question_Bank.pdf" \
        --project-management "C:\\path\\to\\PM_HSMC701_Question_Bank.pdf"

It writes content/multimedia-systems.json, content/cyber-security.json,
content/project-management-entrepreneurship.json and the vector diagrams
cropped from the Multimedia PDF into assets/diagrams/. Use --only to import a
single bank (multimedia, cyber or project-management).
Run `node build.mjs` afterwards to regenerate the HTML pages.
"""

from __future__ import annotations

import argparse
import csv
import html
import io
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONTENT_DIR = ROOT / "content"
DIAGRAMS_DIR = ROOT / "assets" / "diagrams"

FOOTER_RE = re.compile(r"^\s*(?:Multimedia|Cyber Security) Question Bank\s*\|\s*Page\s+\d+\s*$")
BULLET_RE = re.compile(r"^(\s*)[-*]\s+(.*)$")
ORDERED_RE = re.compile(r"^(\s*)\d+[.)]\s+(.*)$")
HEADING_RE = re.compile(r"^#{1,6}\s+(.+)$")
TABLE_SEP_RE = re.compile(r"^:?-{2,}:?$")
META_LINE_RE = re.compile(r"^\*\*(?:Topic|Syllabus):\*\*")
ANSWER_LABEL_RE = re.compile(r"\*\*<u>Answer:</u>\*\*\s*$")
ALLOWED_TAG_RE = re.compile(r"</?(?:u|mark|br)\s*/?>")

MULTIMEDIA_UNITS = [
    (1, "Introduction", "#1689f5"),
    (2, "Text and Audio, Image and Video", "#00a99d"),
    (3, "Synchronization, Storage Models and Access Techniques", "#f0553a"),
    (4, "Image and Video Database, Document Architecture and Content Management", "#c98300"),
    (5, "Multimedia Applications", "#7c4dff"),
]

MULTIMEDIA_TYPES = {
    "VSAQ": {"marks": 1, "difficulty": "Easy", "type": "Very short answer"},
    "SAQ": {"marks": 5, "difficulty": "Moderate", "type": "Short answer"},
    "LAQ": {"marks": 15, "difficulty": "Hard", "type": "Long answer"},
}

CYBER_CHAPTERS = [
    (1, "Introduction to Cyber Security, Cyberspace, CIA Triad & Critical Infrastructure", "#2f5bea"),
    (2, "Hackers, Malware & Cyber Attack Techniques", "#0e8f7e"),
    (3, "Ethical Hacking, Social Engineering, Threat Modelling & Enterprise Security", "#c2410c"),
    (4, "Cyber Forensics, Information Security Audit & ISMS (ISO 27001)", "#7c3aed"),
    (5, "Cyber Law, IT Act 2000, E-Governance, IPR & Network Security (IPSec)", "#be123c"),
]

# The Cyber Security PDF does not print marks, so answer type is mapped to the
# usual short / medium / long exam weights.
CYBER_TYPES = {
    "Short": {"marks": 2, "difficulty": "Easy", "type": "Short answer"},
    "Medium": {"marks": 5, "difficulty": "Moderate", "type": "Medium answer"},
    "Long": {"marks": 10, "difficulty": "Hard", "type": "Long answer"},
}


# --------------------------------------------------------------------------- #
# Minimal Markdown -> HTML for the subset pymupdf4llm emits
# --------------------------------------------------------------------------- #


class Inline:
    """Converts inline Markdown (bold, italics, code, a few HTML tags) to HTML."""

    def __init__(self) -> None:
        self._counter = 0

    def _token(self, store: dict[str, str], value: str) -> str:
        key = f"\x01{len(store)}\x01"
        store[key] = value
        return key

    def convert(self, text: str) -> str:
        text = text.strip()
        if not text:
            return ""

        pieces: list[str] = []
        pos = 0
        for match in re.finditer(r"`([^`]+)`", text):
            pieces.append(self._markdown(text[pos : match.start()]))
            pieces.append(f"<code>{html.escape(match.group(1), quote=False)}</code>")
            pos = match.end()
        pieces.append(self._markdown(text[pos:]))
        return "".join(pieces)

    def _markdown(self, text: str) -> str:
        if not text:
            return ""
        store: dict[str, str] = {}

        # Literal characters escaped with a backslash in the source Markdown.
        def keep_char(match: re.Match[str]) -> str:
            return self._token(store, html.escape(match.group(1), quote=False))

        text = re.sub(r"\\([\\`*_{}\[\]()#+\-.!|<>~])", keep_char, text)

        # The only raw HTML tags we allow from the PDFs.
        def keep_tag(match: re.Match[str]) -> str:
            tag = match.group(0)
            if tag.lower().startswith("<br"):
                return self._token(store, "<br>")
            return self._token(store, tag)

        text = ALLOWED_TAG_RE.sub(keep_tag, text)

        # Underscore runs are fill-in-the-blank lines in these banks, not emphasis.
        text = re.sub(r"_{2,}", lambda m: self._token(store, m.group(0)), text)

        text = html.escape(text, quote=False)
        text = re.sub(r"[ \t]+", " ", text)
        text = re.sub(r"\s+([.,;:!?])", r"\1", text)

        # Apply emphasis while tags, escapes and underscore runs are still
        # placeholders. They hold only control characters and digits, so they
        # never look like Markdown.
        text = re.sub(r"\*\*\*(.+?)\*\*\*", r"<strong><em>\1</em></strong>", text)
        text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
        text = re.sub(r"__(.+?)__", r"<strong>\1</strong>", text)
        text = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<em>\1</em>", text)
        text = re.sub(r"(?<![\w_])_(?!\s)(.+?)(?<!\s)_(?![\w_])", r"<em>\1</em>", text)

        # Restore escaped characters, allowed tags and underscore runs last.
        for key, value in store.items():
            text = text.replace(key, value)
        return text


INLINE = Inline()


def inline_md(text: str) -> str:
    return INLINE.convert(text)


@dataclass
class ListItem:
    text: str
    indent: int
    kind: str
    children: list["ListNode"] = field(default_factory=list)


@dataclass
class ListNode:
    kind: str
    level: int
    items: list[ListItem] = field(default_factory=list)

    def render(self) -> str:
        tag = "ul" if self.kind == "bullet" else "ol"
        parts = [f"<{tag}>"]
        for item in self.items:
            parts.append(f"<li>{inline_md(item.text)}")
            for child in item.children:
                parts.append(child.render())
            parts.append("</li>")
        parts.append(f"</{tag}>")
        return "".join(parts)


class MarkdownBody:
    """Turns an answer's Markdown block into the HTML stored in question JSON."""

    def __init__(self, figures: list[dict] | None = None) -> None:
        self.figures = figures or []
        self.figure_index = 0

    # -- table helpers ----------------------------------------------------- #

    @staticmethod
    def _split_row(line: str) -> list[str]:
        body = line.strip()
        if body.startswith("|"):
            body = body[1:]
        if body.endswith("|"):
            body = body[:-1]
        cells = re.split(r"(?<!\\)\|", body)
        return [cell.replace("\\|", "|").strip() for cell in cells]

    def _parse_table(self, table_lines: list[str]) -> tuple[list[str], list[list[str]]]:
        rows = []
        for line in table_lines:
            cells = self._split_row(line)
            if cells and all(TABLE_SEP_RE.match(cell.replace(" ", "")) for cell in cells):
                continue
            rows.append(cells)
        if not rows:
            return [], []

        width = len(rows[0])
        header = (rows[0] + [""] * width)[:width]
        data: list[list[str]] = []
        for raw in rows[1:]:
            row = (raw + [""] * width)[:width]
            # A page break can split one cell row in two; the continuation row
            # starts with an empty first column.
            if data and not row[0]:
                for col in range(width):
                    if row[col]:
                        data[-1][col] = (data[-1][col] + " " + row[col]).strip()
            else:
                data.append(row)
        return header, data

    @staticmethod
    def _render_table(header: list[str], rows: list[list[str]]) -> str:
        head_html = "".join(f"<th>{inline_md(cell) if cell else '&nbsp;'}</th>" for cell in header)
        body_rows = []
        for row in rows:
            cells = "".join(f"<td>{inline_md(cell)}</td>" for cell in row)
            body_rows.append(f"<tr>{cells}</tr>")
        return (
            '<div class="scroll"><table>'
            f"<thead><tr>{head_html}</tr></thead>"
            f"<tbody>{''.join(body_rows)}</tbody>"
            "</table></div>"
        )

    # -- lists ------------------------------------------------------------- #

    def _render_list_block(self, raw_items: list[tuple[str, int, str]]) -> str:
        indents = sorted({indent for _, indent, _ in raw_items})
        level_of = {indent: index for index, indent in enumerate(indents)}
        items = [ListItem(text=text, indent=indent, kind=kind) for kind, indent, text in raw_items]
        for item in items:
            item_level = level_of[item.indent]
            item.__dict__["level"] = item_level  # type: ignore[attr-defined]
        return self._build_lists(items)

    def _build_lists(self, items: list[ListItem]) -> str:
        roots: list[ListNode] = []
        stack: list[ListNode] = []
        last_item: ListItem | None = None

        for item in items:
            level = getattr(item, "level", 0)
            if not stack:
                node = ListNode(item.kind, level, [item])
                roots.append(node)
                stack = [node]
                last_item = item
                continue

            if level > stack[-1].level:
                node = ListNode(item.kind, level, [item])
                assert last_item is not None
                last_item.children.append(node)
                stack.append(node)
                last_item = item
                continue

            while stack and stack[-1].level > level:
                stack.pop()

            if not stack:
                node = ListNode(item.kind, level, [item])
                roots.append(node)
                stack = [node]
            elif stack[-1].level < level:
                # Jumped more than one level down; nest inside the last item.
                node = ListNode(item.kind, level, [item])
                assert last_item is not None
                last_item.children.append(node)
                stack.append(node)
            elif stack[-1].kind != item.kind:
                node = ListNode(item.kind, level, [item])
                if len(stack) == 1:
                    roots.append(node)
                else:
                    stack[-2].items[-1].children.append(node)
                stack[-1] = node
            else:
                stack[-1].items.append(item)
            last_item = item

        return "".join(node.render() for node in roots)

    # -- block parser ------------------------------------------------------ #

    def render(self, markdown: str) -> str:
        lines = []
        for raw in markdown.replace("\r\n", "\n").split("\n"):
            if FOOTER_RE.match(raw):
                continue
            lines.append(raw.rstrip())

        nodes: list[tuple] = []
        i = 0
        total = len(lines)
        while i < total:
            line = lines[i].strip()
            if not line:
                i += 1
                continue

            if "<!-- Start of picture text -->" in line:
                # Skip the OCR'd label text; it is replaced by the cropped figure.
                while i < total and "<!-- End of picture text -->" not in lines[i]:
                    i += 1
                i += 1
                while i < total and not lines[i].strip():
                    i += 1
                caption = ""
                if i < total:
                    caption_match = re.match(r"^_(.+)_$", lines[i].strip())
                    if caption_match:
                        caption = caption_match.group(1).strip()
                        i += 1
                if self.figure_index < len(self.figures):
                    spec = self.figures[self.figure_index]
                    self.figure_index += 1
                    nodes.append(("figure", spec, caption))
                else:
                    nodes.append(("paragraph", caption))
                continue

            if line.startswith("|"):
                table_lines = []
                while i < total and lines[i].strip().startswith("|"):
                    table_lines.append(lines[i])
                    i += 1
                header, rows = self._parse_table(table_lines)
                if not header:
                    continue
                header_html = [inline_md(cell) for cell in header]
                if nodes and nodes[-1][0] == "table" and nodes[-1][3] == header_html:
                    # Same table continued after a page break (header repeated).
                    nodes[-1][2].extend(rows)
                else:
                    nodes.append(("table", header, rows, header_html))
                continue

            bullet = BULLET_RE.match(lines[i])
            ordered = ORDERED_RE.match(lines[i])
            if bullet or ordered:
                raw_items: list[tuple[str, int, str]] = []
                while i < total:
                    raw_line = lines[i]
                    if not raw_line.strip():
                        i += 1
                        continue
                    b = BULLET_RE.match(raw_line)
                    o = ORDERED_RE.match(raw_line)
                    if b:
                        raw_items.append(("bullet", len(b.group(1).expandtabs(4)), b.group(2).strip()))
                    elif o:
                        raw_items.append(("ordered", len(o.group(1).expandtabs(4)), o.group(2).strip()))
                    else:
                        break
                    i += 1
                # A list block ends when the next non-blank line is not a list
                # item. Roll back trailing blank lines so the outer loop sees
                # the next block.
                while i > 0 and not lines[i - 1].strip():
                    i -= 1
                if raw_items:
                    nodes.append(("list", self._render_list_block(raw_items)))
                continue

            heading = HEADING_RE.match(line)
            if heading:
                title = strip_outer_bold(heading.group(1).strip())
                if not META_LINE_RE.match(title):
                    nodes.append(("heading", inline_md(title)))
                i += 1
                continue

            if META_LINE_RE.match(line):
                i += 1
                continue

            paragraph_lines = [line]
            i += 1
            while i < total:
                nxt = lines[i]
                if not nxt.strip():
                    break
                if (
                    nxt.strip().startswith("|")
                    or BULLET_RE.match(nxt)
                    or ORDERED_RE.match(nxt)
                    or HEADING_RE.match(nxt.strip())
                    or "<!-- Start of picture text -->" in nxt
                ):
                    break
                paragraph_lines.append(nxt.strip())
                i += 1
            paragraph = " ".join(paragraph_lines)
            if not META_LINE_RE.match(paragraph):
                nodes.append(("paragraph", inline_md(paragraph)))

        html_parts: list[str] = []
        for node in nodes:
            kind = node[0]
            if kind == "paragraph":
                if node[1]:
                    html_parts.append(f"<p>{node[1]}</p>")
            elif kind == "heading":
                if node[1]:
                    html_parts.append(f'<p class="ans-h">{node[1]}</p>')
            elif kind == "list":
                html_parts.append(node[1])
            elif kind == "table":
                html_parts.append(self._render_table(node[1], node[2]))
            elif kind == "figure":
                spec, caption = node[1], node[2]
                cap_html = f"<figcaption>{inline_md(caption)}</figcaption>" if caption else ""
                html_parts.append(
                    '<figure class="fig">'
                    f'<img src="../../assets/diagrams/{spec["file"]}" alt="{html.escape(spec["alt"])}" '
                    f'width="{spec["width"]}" height="{spec["height"]}" loading="lazy">'
                    f"{cap_html}</figure>"
                )
        return "".join(html_parts)


# --------------------------------------------------------------------------- #
# Shared helpers for extracting question data from the Markdown
# --------------------------------------------------------------------------- #


def strip_outer_bold(text: str) -> str:
    text = text.strip()
    if text.startswith("**") and text.endswith("**") and len(text) >= 4:
        inner = text[2:-2]
        if "**" not in inner:
            return inner.strip()
    return text


def block_title(markdown: str) -> str:
    return inline_md(strip_outer_bold(markdown.strip()))


# --------------------------------------------------------------------------- #
# Multimedia Answer Bank
# --------------------------------------------------------------------------- #

# The Multimedia PDF is a ReportLab layout whose diagrams and tables are drawn
# with vector shapes rather than embedded images. It is therefore parsed from
# positioned spans and drawings. These colours identify the PDF's parts.
MM_NAVY = (0.121569, 0.219608, 0.392157)
MM_BOX_FILL = (0.85098, 0.886275, 0.952941)
MM_TABLE_LINE = (0.556863, 0.662745, 0.858824)
MM_HEADING = 0x1F3864
MM_SUBHEADING = 0xC00000
MM_META = 0x385723
MM_MUTED = 0x666666
MM_PAGE_START = 5
MM_EXPECTED_QUESTIONS = 97


def _mm_load_pymupdf():
    try:
        import pymupdf
    except ImportError:  # pragma: no cover - only on developer machines
        try:
            import fitz as pymupdf  # type: ignore
        except ImportError as exc:
            raise SystemExit("PyMuPDF is required to read the Multimedia PDF: pip install pymupdf") from exc
    return pymupdf


def _mm_color_close(value, ref, tol: float = 0.03) -> bool:
    if not isinstance(value, (tuple, list)) or len(value) < 3:
        return False
    return all(abs(float(value[i]) - ref[i]) <= tol for i in range(3))


def _mm_gray_line(line: dict) -> bool:
    return all(s["color"] == MM_MUTED for s in line["spans"])


def _mm_meta_line(line: dict) -> bool:
    return all(s["color"] == MM_META for s in line["spans"])


def _mm_bold(line: dict) -> bool:
    return all("Bold" in s["font"] for s in line["spans"])


def _mm_spans_lines(spans: list[dict]) -> list[dict]:
    """Group spans on the same baseline into visual lines, top to bottom."""
    ordered = sorted(spans, key=lambda s: (s["baseline"], s["x0"]))
    groups: list[dict] = []
    for span in ordered:
        if groups and abs(span["baseline"] - groups[-1]["baseline"]) <= 1.5:
            groups[-1]["spans"].append(span)
        else:
            groups.append({"baseline": span["baseline"], "spans": [span]})
    for group in groups:
        group["spans"].sort(key=lambda s: s["x0"])
    return groups


def _mm_page_lines(page) -> list[dict]:
    spans: list[dict] = []
    for block in page.get_text("dict")["blocks"]:
        if block["type"] != 0:
            continue
        for line in block["lines"]:
            for span in line["spans"]:
                if not span["text"].strip():
                    continue
                x0, y0, x1, y1 = span["bbox"]
                spans.append(
                    {
                        "text": span["text"],
                        "x0": x0,
                        "y0": y0,
                        "x1": x1,
                        "y1": y1,
                        "font": span["font"],
                        "size": span["size"],
                        "color": span["color"],
                        "baseline": span["origin"][1],
                        "page": page.number + 1,
                    }
                )
    lines: list[dict] = []
    for group in _mm_spans_lines(spans):
        ln = {
            "baseline": group["baseline"],
            "page": page.number + 1,
            "spans": [s for s in group["spans"] if s["text"].strip()],
        }
        if not ln["spans"]:
            continue
        ln["x0"] = min(s["x0"] for s in ln["spans"])
        ln["x1"] = max(s["x1"] for s in ln["spans"])
        ln["y0"] = min(s["y0"] for s in ln["spans"])
        ln["y1"] = max(s["y1"] for s in ln["spans"])
        ln["text"] = "".join(s["text"] for s in ln["spans"])
        lines.append(ln)
    lines.sort(key=lambda ln: (ln["baseline"], ln["x0"]))
    return lines


def _mm_inline(spans: list[dict]) -> str:
    """Convert positioned spans on one or more lines to inline HTML."""
    parts: list[str] = []
    style: str | None = None
    buf: list[str] = []

    def flush() -> None:
        nonlocal buf
        if not buf:
            return
        text = re.sub(r"[ \t]+", " ", "".join(buf))
        buf = []
        if not text:
            return
        out = html.escape(text, quote=False)
        if style == "bi":
            out = f"<strong><em>{out}</em></strong>"
        elif style == "b":
            out = f"<strong>{out}</strong>"
        elif style == "i":
            out = f"<em>{out}</em>"
        parts.append(out)

    for span in spans:
        bold = "Bold" in span["font"]
        italic = "Oblique" in span["font"]
        want = ("b" if bold else "") + ("i" if italic else "")
        if want != style:
            flush()
            style = want
        buf.append(span["text"])
    flush()
    return "".join(parts).strip()


def _mm_cell_html(spans: list[dict]) -> str:
    rows = _mm_spans_lines(spans)
    texts = [_mm_inline(row["spans"]) for row in rows]
    return " ".join(t for t in texts if t).strip()


def _mm_table_html(rows: list[list[str]]) -> str:
    if not rows:
        return ""
    header = "".join(f"<th>{cell or '&nbsp;'}</th>" for cell in rows[0])
    body = []
    for row in rows[1:]:
        cells = "".join(f"<td>{cell}</td>" for cell in row)
        body.append(f"<tr>{cells}</tr>")
    return (
        '<div class="scroll"><table>'
        f"<thead><tr>{header}</tr></thead>"
        f"<tbody>{''.join(body)}</tbody>"
        "</table></div>"
    )


def _mm_unique(values: list[float], tol: float = 1.0) -> list[float]:
    out: list[float] = []
    for value in sorted(values):
        if not out or abs(value - out[-1]) > tol:
            out.append(value)
    return out


def _mm_tables(page, spans: list[dict]) -> list[dict]:
    """Read the ruled tables drawn by ReportLab from their border lines."""
    borders = []
    for drawing in page.get_drawings():
        if not _mm_color_close(drawing.get("color"), MM_TABLE_LINE):
            continue
        if abs((drawing.get("width") or 0) - 0.5) > 0.05:
            continue
        rect = drawing["rect"]
        borders.append((rect.x0, rect.y0, rect.x1, rect.y1))
    if not borders:
        return []

    # Border segments of one grid touch at corners, so connected components
    # separate multiple tables on the same page.
    parent = list(range(len(borders)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def touches(a, b) -> bool:
        return not (
            a[2] + 1.0 < b[0]
            or b[2] + 1.0 < a[0]
            or a[3] + 1.0 < b[1]
            or b[3] + 1.0 < a[1]
        )

    for i in range(len(borders)):
        for j in range(i + 1, len(borders)):
            if touches(borders[i], borders[j]):
                ri, rj = find(i), find(j)
                if ri != rj:
                    parent[ri] = rj

    components: dict[int, list[tuple[float, float, float, float]]] = {}
    for i, rect in enumerate(borders):
        components.setdefault(find(i), []).append(rect)

    tables: list[dict] = []
    for rects in components.values():
        xs: list[float] = []
        ys: list[float] = []
        for x0, y0, x1, y1 in rects:
            if y1 - y0 <= 0.6:  # horizontal rule
                ys.append((y0 + y1) / 2)
                xs.extend([x0, x1])
            if x1 - x0 <= 0.6:  # vertical rule
                xs.append((x0 + x1) / 2)
                ys.extend([y0, y1])
        # Keep the grid extremes only: internal column/row rules come from the
        # vertical/horizontal lines themselves, not from the rule endpoints.
        col_xs = _mm_unique(
            [(x0 + x1) / 2 for x0, y0, x1, y1 in rects if x1 - x0 <= 0.6], 1.0
        )
        row_ys = _mm_unique(
            [(y0 + y1) / 2 for x0, y0, x1, y1 in rects if y1 - y0 <= 0.6], 1.0
        )
        # Add outer horizontal extent (left/right ends of horizontal rules)
        # only when vertical rules are missing from the outside border.
        if rects:
            all_x = _mm_unique(xs, 1.0)
            all_y = _mm_unique(ys, 1.0)
            if all_x and (not col_xs or all_x[0] < col_xs[0] - 0.5):
                col_xs.insert(0, all_x[0])
            if all_x and all_x[-1] > col_xs[-1] + 0.5:
                col_xs.append(all_x[-1])
            if all_y and (not row_ys or all_y[0] < row_ys[0] - 0.5):
                row_ys.insert(0, all_y[0])
            if all_y and all_y[-1] > row_ys[-1] + 0.5:
                row_ys.append(all_y[-1])
        if len(col_xs) < 2 or len(row_ys) < 2:
            continue
        rows: list[list[str]] = []
        for r in range(len(row_ys) - 1):
            row: list[str] = []
            for c in range(len(col_xs) - 1):
                cx0, cx1 = col_xs[c], col_xs[c + 1]
                cy0, cy1 = row_ys[r], row_ys[r + 1]
                cell_spans = [
                    s
                    for s in spans
                    if cx0 - 0.5 <= (s["x0"] + s["x1"]) / 2 <= cx1 + 0.5
                    and cy0 - 0.5 <= (s["y0"] + s["y1"]) / 2 <= cy1 + 0.5
                ]
                row.append(_mm_cell_html(cell_spans))
            rows.append(row)
        if not rows:
            continue
        bbox = (col_xs[0], row_ys[0], col_xs[-1], row_ys[-1])
        if any(cell for row in rows for cell in row):
            tables.append({"bbox": bbox, "rows": rows})
    tables.sort(key=lambda t: (t["bbox"][1], t["bbox"][0]))
    return tables


def _mm_diagrams(page, lines: list[dict]) -> list[dict]:
    drawings = page.get_drawings()
    box_drawings = [
        d
        for d in drawings
        if _mm_color_close(d.get("fill"), MM_BOX_FILL)
        and _mm_color_close(d.get("color"), MM_NAVY)
    ]
    if not box_drawings:
        return []
    diagram_drawings = [
        d
        for d in drawings
        if _mm_color_close(d.get("fill"), MM_NAVY)
        or _mm_color_close(d.get("color"), MM_NAVY)
        or (
            _mm_color_close(d.get("fill"), MM_BOX_FILL)
            and _mm_color_close(d.get("color"), MM_NAVY)
        )
    ]
    rects = sorted((d["rect"] for d in diagram_drawings), key=lambda r: (r.y0, r.x0))
    clusters: list[dict] = []
    for rect in rects:
        if clusters and rect.y0 <= clusters[-1]["y1"] + 30:
            clusters[-1]["y1"] = max(clusters[-1]["y1"], rect.y1)
        else:
            clusters.append({"y0": rect.y0, "y1": rect.y1})

    all_spans = [s for line in lines for s in line["spans"]]
    diagrams: list[dict] = []
    for cluster in clusters:
        y0, y1 = cluster["y0"], cluster["y1"]
        sub = [
            d["rect"]
            for d in diagram_drawings
            if d["rect"].y0 >= y0 - 0.5 and d["rect"].y1 <= y1 + 0.5
        ]
        if not sub:
            continue
        x0 = min(r.x0 for r in sub)
        x1 = max(r.x1 for r in sub)

        def inside(span: dict, pad: float = 0.0) -> bool:
            cx = (span["x0"] + span["x1"]) / 2
            cy = (span["y0"] + span["y1"]) / 2
            return x0 - pad <= cx <= x1 + pad and y0 - pad <= cy <= y1 + pad

        # The crop grows just enough to include labels touching a box edge.
        crop = [x0, y0, x1, y1]
        for span in all_spans:
            if span["color"] in (MM_MUTED, MM_META):
                continue
            cx = (span["x0"] + span["x1"]) / 2
            cy = (span["y0"] + span["y1"]) / 2
            if x0 - 2 <= cx <= x1 + 2 and y0 - 2 <= cy <= y1 + 2:
                crop[0] = min(crop[0], span["x0"])
                crop[1] = min(crop[1], span["y0"])
                crop[2] = max(crop[2], span["x1"])
                crop[3] = max(crop[3], span["y1"])
        crop = [crop[0] - 5, crop[1] - 4, crop[2] + 5, crop[3] + 4]

        caption_lines = [
            ln
            for ln in lines
            if all(
                s["color"] == MM_MUTED and "Oblique" in s["font"]
                for s in ln["spans"]
            )
            and y1 - 1 <= ln["y0"] <= y1 + 55
        ]
        caption = re.sub(
            r"\s+",
            " ",
            " ".join(ln["text"].strip() for ln in sorted(caption_lines, key=lambda ln: ln["y0"])),
        ).strip()

        boxes = [
            d
            for d in box_drawings
            if d["rect"].y0 >= y0 - 0.5 and d["rect"].y1 <= y1 + 0.5
        ]
        boxes.sort(key=lambda d: ((d["rect"].y0 + d["rect"].y1) / 2, d["rect"].x0))
        rows: list[tuple[float, list]] = []
        for box in boxes:
            cy = (box["rect"].y0 + box["rect"].y1) / 2
            if rows and abs(cy - rows[-1][0]) <= 5:
                rows[-1][1].append(box)
            else:
                rows.append((cy, [box]))
        labels: list[str] = []
        for _, row_boxes in rows:
            for box in sorted(row_boxes, key=lambda d: d["rect"].x0):
                rect = box["rect"]
                cell_spans = [
                    s
                    for s in all_spans
                    if rect.x0 - 0.5 <= (s["x0"] + s["x1"]) / 2 <= rect.x1 + 0.5
                    and rect.y0 - 0.5 <= (s["y0"] + s["y1"]) / 2 <= rect.y1 + 0.5
                ]
                label = " ".join(
                    "".join(s["text"] for s in g["spans"])
                    for g in _mm_spans_lines(cell_spans)
                )
                label = re.sub(r"\s+", " ", label).strip()
                if label:
                    labels.append(label)
        alt = caption or ("Diagram: " + "; ".join(labels) if labels else "Multimedia diagram")
        diagrams.append(
            {
                "page": page.number + 1,
                "rect": crop,
                "caption": caption,
                "alt": alt,
            }
        )
    return diagrams


def _mm_is_question_line(line: dict) -> bool:
    return any(
        "Bold" in s["font"] and abs(s["size"] - 11.0) < 0.2 and s["color"] == MM_HEADING
        for s in line["spans"]
    )


def _mm_is_section_line(line: dict) -> bool:
    return (
        abs(line["spans"][0]["size"] - 12.0) < 0.2
        and line["spans"][0]["color"] == MM_HEADING
        and any(tag in line["text"] for tag in ("(VSAQ)", "(SAQ)", "(LAQ)"))
    )


def _mm_is_unit_line(line: dict) -> bool:
    return any(
        s["color"] == 0xFFFFFF and s["size"] >= 14.0 for s in line["spans"]
    )


def _mm_is_heading_line(line: dict) -> bool:
    colors = {s["color"] for s in line["spans"]}
    if not colors <= {MM_HEADING, MM_SUBHEADING}:
        return False
    return all(s["size"] >= 9.9 and ("Bold" in s["font"]) for s in line["spans"])


def _mm_is_answer_label(line: dict) -> bool:
    return (
        line["text"].strip() == "Answer:"
        and "Bold" in line["spans"][0]["font"]
        and abs(line["spans"][0]["size"] - 10.0) < 0.2
        and line["spans"][0]["color"] == 0
    )


def _mm_figure_html(spec: dict) -> str:
    cap = f"<figcaption>{html.escape(spec['caption'])}</figcaption>" if spec["caption"] else ""
    return (
        '<figure class="fig">'
        f'<img src="../../assets/diagrams/{spec["file"]}" alt="{html.escape(spec["alt"])}" '
        f'width="{spec["width"]}" height="{spec["height"]}" loading="lazy">'
        f"{cap}</figure>"
    )


def _mm_topics(meta_entries: list[str]) -> list[str]:
    topics: list[str] = []
    for entry in meta_entries:
        match = re.search(r"Topic:\s*(.+)$", entry, re.S)
        if not match:
            continue
        topic = re.sub(r"\s+", " ", match.group(1)).strip()
        if topic and topic not in topics:
            topics.append(topic)
    return topics


def parse_multimedia(pdf_path: Path) -> list[dict]:
    pymupdf = _mm_load_pymupdf()
    doc = pymupdf.open(pdf_path)
    DIAGRAMS_DIR.mkdir(parents=True, exist_ok=True)
    for stale in DIAGRAMS_DIR.glob("multimedia-*.png"):
        stale.unlink()

    unit_titles = {uid: title for uid, title, _ in MULTIMEDIA_UNITS}
    units: list[dict] = []
    used_ids: set[str] = set()
    current_unit: dict | None = None
    current_type: str | None = None
    current_q: dict | None = None

    para_parts: list[str] = []
    para_x: float | None = None
    para_y1: float | None = None
    para_page: int | None = None
    list_items: list[str] = []

    def flush_para() -> None:
        nonlocal para_parts, para_x, para_y1, para_page
        if para_parts and current_q is not None:
            current_q["nodes"].append(("p", " ".join(para_parts).strip()))
        para_parts = []
        para_x = None
        para_y1 = None
        para_page = None

    def flush_list() -> None:
        nonlocal list_items
        if list_items and current_q is not None:
            current_q["nodes"].append(("ul", list_items))
        list_items = []

    def flush_all() -> None:
        flush_para()
        flush_list()

    def finish_q() -> None:
        nonlocal current_q
        if current_q is None:
            return
        flush_all()
        q = current_q
        if q["phase"] != "answer":
            raise ValueError(f"Multimedia Q{q['number']}: answer body was not found")
        q["question_plain"] = re.sub(r"\s+", " ", " ".join(q["question_lines"])).strip()
        parts: list[str] = []
        for kind, payload in q["nodes"]:
            if kind == "p":
                parts.append(f"<p>{payload}</p>")
            elif kind == "h":
                parts.append(f'<p class="ans-h">{payload}</p>')
            elif kind == "ul":
                items = "".join(f"<li>{item}</li>" for item in payload)
                parts.append(f"<ul>{items}</ul>")
            elif kind == "table":
                parts.append(_mm_table_html(payload))
            elif kind == "figure":
                parts.append(_mm_figure_html(payload))
        answer = "".join(parts)
        if not answer:
            raise ValueError(f"Multimedia Q{q['number']}: empty answer")
        meta = MULTIMEDIA_TYPES[q["type"]]
        current_unit["questions"].append(
            {
                "id": q["id"],
                "label": f"Q{q['number']}",
                "marks": meta["marks"],
                "difficulty": meta["difficulty"],
                "type": meta["type"],
                "topic": "; ".join(_mm_topics(q["meta"])),
                "question": f"<p>{html.escape(q['question_plain'], quote=False)}</p>",
                "answer": answer,
            }
        )
        current_q = None

    def start_q(number: int, text: str) -> None:
        nonlocal current_q
        if current_unit is None or current_type is None:
            raise ValueError(f"Multimedia Q{number}: question outside a unit/section")
        qid = f"q{number}"
        if qid in used_ids:
            raise ValueError(f"Multimedia duplicate id {qid}")
        used_ids.add(qid)
        current_q = {
            "id": qid,
            "number": number,
            "unit": current_unit["id"],
            "type": current_type,
            "phase": "question",
            "question_lines": [text.strip()],
            "question_plain": "",
            "meta": [],
            "nodes": [],
            "figure_count": 0,
        }

    def add_heading(line: dict) -> None:
        if current_q is None:
            return
        flush_all()
        text = re.sub(r"\s+", " ", line["text"]).strip()
        escaped = html.escape(text, quote=False)
        if any(s["color"] == MM_SUBHEADING for s in line["spans"]):
            escaped = f"<em>{escaped}</em>"
        current_q["nodes"].append(("h", escaped))

    def add_bullet(line: dict) -> None:
        if current_q is None:
            return
        nonlocal list_items
        flush_para()
        spans = [dict(s) for s in line["spans"]]
        while spans and not spans[0]["text"].strip():
            spans.pop(0)
        if spans:
            stripped = spans[0]["text"].lstrip()
            if stripped.startswith("•"):
                rest = stripped[1:].lstrip(" ")
                spans[0]["text"] = rest
                if not rest:
                    spans.pop(0)
        item = _mm_inline(spans)
        if item:
            list_items.append(item)

    def add_bullet_continuation(line: dict) -> None:
        nonlocal list_items
        if not list_items or current_q is None:
            return
        cont = _mm_inline(line["spans"])
        if cont:
            list_items[-1] = f"{list_items[-1]} {cont}".strip()

    def add_para_line(line: dict) -> None:
        nonlocal para_parts, para_x, para_y1, para_page
        if current_q is None:
            return
        flush_list()
        line_html = _mm_inline(line["spans"])
        if not line_html:
            return
        if not para_parts:
            para_parts = [line_html]
            para_x = line["x0"]
            para_y1 = line["y1"]
            para_page = line["page"]
            return
        wrapped = (
            line["page"] == para_page
            and abs(line["x0"] - para_x) <= 1.5
            and line["y0"] - para_y1 <= 3.5
        )
        if wrapped:
            para_parts.append(line_html)
            para_y1 = line["y1"]
            para_page = line["page"]
        else:
            flush_para()
            para_parts = [line_html]
            para_x = line["x0"]
            para_y1 = line["y1"]
            para_page = line["page"]

    def add_table(table: dict) -> None:
        if current_q is None:
            return
        flush_all()
        nodes = current_q["nodes"]
        if nodes and nodes[-1][0] == "table" and nodes[-1][1][0] == table["rows"][0]:
            nodes[-1][1].extend(table["rows"][1:])
        else:
            nodes.append(("table", [list(row) for row in table["rows"]]))

    def add_figure(diagram: dict) -> None:
        nonlocal current_q
        if current_q is None:
            return
        flush_all()
        current_q["figure_count"] += 1
        count = current_q["figure_count"]
        suffix = f"-{count}" if count > 1 else ""
        filename = f"multimedia-u{current_q['unit']}-q{current_q['number']}{suffix}.png"
        page = doc[diagram["page"] - 1]
        rect = pymupdf.Rect(*diagram["rect"])
        pix = page.get_pixmap(matrix=pymupdf.Matrix(2.4, 2.4), clip=rect, alpha=False)
        pix.save(str(DIAGRAMS_DIR / filename))
        print(f"Wrote assets/diagrams/{filename} ({pix.width}x{pix.height})")
        current_q["nodes"].append(
            (
                "figure",
                {
                    "file": filename,
                    "caption": diagram["caption"],
                    "alt": diagram["alt"],
                    "width": pix.width,
                    "height": pix.height,
                },
            )
        )

    try:
        for page_index in range(MM_PAGE_START - 1, doc.page_count):
            page = doc[page_index]
            lines = _mm_page_lines(page)
            tables = _mm_tables(page, [s for ln in lines for s in ln["spans"]])
            diagrams = _mm_diagrams(page, lines)

            def in_table(span: dict) -> bool:
                cx = (span["x0"] + span["x1"]) / 2
                cy = (span["y0"] + span["y1"]) / 2
                return any(
                    t["bbox"][0] - 0.5 <= cx <= t["bbox"][2] + 0.5
                    and t["bbox"][1] - 0.5 <= cy <= t["bbox"][3] + 0.5
                    for t in tables
                )

            def in_diagram(span: dict) -> bool:
                cx = (span["x0"] + span["x1"]) / 2
                cy = (span["y0"] + span["y1"]) / 2
                return any(
                    d["rect"][0] - 0.5 <= cx <= d["rect"][2] + 0.5
                    and d["rect"][1] - 0.5 <= cy <= d["rect"][3] + 0.5
                    for d in diagrams
                )

            blocks: list[tuple] = []
            for table in tables:
                blocks.append(("table", table, table["bbox"][1], table["bbox"][0]))
            for diagram in diagrams:
                blocks.append(("figure", diagram, diagram["rect"][1], diagram["rect"][0]))
            for line in lines:
                if _mm_gray_line(line):
                    continue
                if all(in_table(s) or in_diagram(s) for s in line["spans"]):
                    continue
                blocks.append(("line", line, line["y0"], line["x0"]))
            blocks.sort(key=lambda item: (item[2], item[3]))

            for kind, payload, _, _ in blocks:
                if kind == "table":
                    add_table(payload)
                    continue
                if kind == "figure":
                    add_figure(payload)
                    continue
                line = payload
                if _mm_is_unit_line(line):
                    match = re.match(r"^Unit\s+(\d+)\s*-\s*(.+)$", line["text"].strip())
                    if match:
                        finish_q()
                        uid = int(match.group(1))
                        expected = [u for u, _, _ in MULTIMEDIA_UNITS]
                        if uid not in expected or any(u["id"] == uid for u in units):
                            raise ValueError(f"Multimedia: unexpected unit heading {uid}")
                        current_unit = {"id": uid, "title": unit_titles[uid], "questions": []}
                        units.append(current_unit)
                        current_type = None
                    continue
                if _mm_is_section_line(line):
                    finish_q()
                    text = line["text"]
                    if "(VSAQ)" in text:
                        current_type = "VSAQ"
                    elif "(SAQ)" in text:
                        current_type = "SAQ"
                    else:
                        current_type = "LAQ"
                    continue
                q_match = re.match(r"^Q(\d+)\.\s*(.*)$", line["text"].strip())
                if q_match and _mm_is_question_line(line):
                    finish_q()
                    start_q(int(q_match.group(1)), line["text"])
                    continue
                if current_q is None:
                    continue
                if _mm_meta_line(line):
                    entry = line["text"].strip()
                    if entry.startswith(("Syllabus:", "Topic:")) or not current_q["meta"]:
                        current_q["meta"].append(entry)
                    else:
                        current_q["meta"][-1] += " " + entry
                    if current_q["phase"] == "question":
                        current_q["phase"] = "meta"
                    continue
                if _mm_is_answer_label(line):
                    current_q["phase"] = "answer"
                    continue
                if current_q["phase"] == "question":
                    if _mm_is_question_line(line):
                        current_q["question_lines"].append(line["text"].strip())
                    continue
                if current_q["phase"] != "answer":
                    continue
                if _mm_is_heading_line(line):
                    add_heading(line)
                    continue
                if line["text"].lstrip().startswith("•"):
                    add_bullet(line)
                    continue
                if list_items and line["x0"] >= 80.0:
                    add_bullet_continuation(line)
                    continue
                add_para_line(line)

        finish_q()
    finally:
        doc.close()

    if len(units) != len(MULTIMEDIA_UNITS):
        raise ValueError(f"Multimedia: expected {len(MULTIMEDIA_UNITS)} units, found {len(units)}")
    for unit, (uid, title, color) in zip(units, MULTIMEDIA_UNITS):
        if unit["id"] != uid:
            raise ValueError(f"Multimedia: units out of order (expected {uid}, found {unit['id']})")
        unit["title"] = title
        unit["color"] = color
    total = sum(len(unit["questions"]) for unit in units)
    if total != MM_EXPECTED_QUESTIONS:
        raise ValueError(f"Multimedia: expected {MM_EXPECTED_QUESTIONS} questions, found {total}")
    return units


# --------------------------------------------------------------------------- #
# Cyber Security Question Bank
# --------------------------------------------------------------------------- #


def parse_cyber(markdown: str) -> list[dict]:
    lines = markdown.splitlines()
    # Strip page footers up front. They are never meaningful content and this
    # keeps question blocks contiguous across page breaks.
    clean_lines = [line.rstrip() for line in lines if not FOOTER_RE.match(line)]

    chapter_re = re.compile(r"^#\s+\*\*Chapter\s+(\d+)\*\*\s*$")
    type_re = re.compile(r"^##\s+\*\*<mark>(Short|Medium|Long) Answer Type Questions</mark>\*\*\s*$")
    q_re = re.compile(r"^(?:#{1,6}\s+)?\*\*(Q(\d+)\.\s*.*)$")
    answer_re = re.compile(r"^(?:#{1,6}\s+)?\*\*<u>Answer:</u>\*\*\s*$")

    chapters = {cid: {"id": cid, "title": title, "questions": [], "_color": color} for cid, title, color in CYBER_CHAPTERS}

    # Locate every boundary first so each question's block ends before the next
    # question, type heading or chapter heading.
    q_starts: list[int] = []
    for idx, raw in enumerate(clean_lines):
        if q_re.match(raw.strip()):
            q_starts.append(idx)

    chapter_idx = []
    type_idx = []
    for idx, raw in enumerate(clean_lines):
        s = raw.strip()
        cm = chapter_re.match(s)
        if cm:
            chapter_idx.append((idx, int(cm.group(1))))
        tm = type_re.match(s)
        if tm:
            type_idx.append((idx, tm.group(1)))

    def latest_before(events: list[tuple[int, object]], pos: int):
        result = None
        for idx, value in events:
            if idx <= pos:
                result = value
            else:
                break
        return result

    used_ids: set[str] = set()
    for pos, qi in enumerate(q_starts):
        next_q = q_starts[pos + 1] if pos + 1 < len(q_starts) else len(clean_lines)
        boundaries = [next_q]
        next_chapter = next((idx for idx, _ in chapter_idx if idx > qi), None)
        next_type = next((idx for idx, _ in type_idx if idx > qi), None)
        if next_chapter is not None:
            boundaries.append(next_chapter)
        if next_type is not None:
            boundaries.append(next_type)
        end = min(boundaries)

        chapter = latest_before(chapter_idx, qi)
        kind = latest_before(type_idx, qi)
        if chapter is None or kind is None:
            raise ValueError(f"Cyber question at line {qi + 1}: missing chapter or type")

        # ---- question line (may carry the Answer label on the same line) ---- #
        qline = clean_lines[qi].strip()
        qline = re.sub(r"^#{1,6}\s+", "", qline)
        inline_answer = bool(ANSWER_LABEL_RE.search(qline))
        qline = ANSWER_LABEL_RE.sub("", qline).strip()
        qline = strip_outer_bold(qline)
        m = re.match(r"^Q(\d+)\.\s*(.+)$", qline)
        if not m:
            raise ValueError(f"Cyber question at line {qi + 1}: cannot parse {clean_lines[qi]!r}")
        number = int(m.group(1))
        question_md = m.group(2).strip()

        # ---- lines between the question and the Answer label ---- #
        answer_idx: int | None = qi if inline_answer else None
        if answer_idx is None:
            for j in range(qi + 1, end):
                if answer_re.match(clean_lines[j].strip()):
                    answer_idx = j
                    break
        if answer_idx is None:
            raise ValueError(f"Cyber chapter {chapter} Q{number}: answer label not found")
        extras = clean_lines[qi + 1 : answer_idx]
        answer_md = "\n".join(clean_lines[answer_idx + 1 : end])

        question_extra_md: list[str] = []
        aliases: list[str] = []
        for raw in extras:
            s = raw.strip()
            if not s:
                continue
            heading = HEADING_RE.match(s)
            if heading:
                text = strip_outer_bold(heading.group(1).strip())
                if text:
                    question_extra_md.append(text)
                continue
            alias_match = re.match(r"^_Also asked as:\s*(.+?)_$", s)
            if alias_match:
                alias_text = alias_match.group(1).strip()
                if alias_text not in aliases:
                    aliases.append(alias_text)
                continue
            # Any other prose belongs to the question stem (page breaks can split it).
            question_extra_md.append(strip_outer_bold(s))

        if question_extra_md:
            question_md = (question_md + " " + " ".join(question_extra_md)).strip()

        def _plain(text: str) -> str:
            return re.sub(r"[^a-z0-9]+", " ", re.sub(r"[*_`]", "", text).lower()).strip()

        question_key = _plain(question_md)
        aliases = [alias for alias in aliases if _plain(alias) != question_key]

        meta = CYBER_TYPES[kind]
        qid = f"ch{chapter}-q{number}"
        if qid in used_ids:
            raise ValueError(f"Cyber duplicate id {qid}")
        used_ids.add(qid)

        body = MarkdownBody()
        answer_html = body.render(answer_md)
        if not answer_html:
            raise ValueError(f"Cyber {qid}: empty answer")

        question_html = f"<p>{inline_md(question_md)}</p>"
        for alias in aliases:
            question_html += f'<p class="alias"><em>Also asked as: {inline_md(alias)}</em></p>'

        chapters[chapter]["questions"].append(
            {
                "id": qid,
                "label": f"Q{number}",
                "marks": meta["marks"],
                "difficulty": meta["difficulty"],
                "type": meta["type"],
                "question": question_html,
                "answer": answer_html,
            }
        )

    units: list[dict] = []
    for cid, title, color in CYBER_CHAPTERS:
        unit = chapters[cid]
        unit["title"] = title
        unit["color"] = color
        del unit["_color"]
        if not unit["questions"]:
            raise ValueError(f"Cyber chapter {cid} has no questions")
        units.append(unit)
    return units


# --------------------------------------------------------------------------- #
# PDF -> Markdown
# --------------------------------------------------------------------------- #


def pdf_to_markdown(pdf_path: Path, cache_dir: Path | None, cache_name: str) -> str:
    if cache_dir is not None:
        cached = cache_dir / cache_name
        if cached.exists():
            return cached.read_text(encoding="utf-8")
    try:
        import pymupdf4llm
    except ImportError as exc:
        raise SystemExit("pymupdf4llm is required to read the PDFs: pip install pymupdf pymupdf4llm") from exc
    markdown = pymupdf4llm.to_markdown(str(pdf_path), show_progress=False, ignore_images=True, write_images=False)
    if cache_dir is not None:
        cache_dir.mkdir(parents=True, exist_ok=True)
        (cache_dir / cache_name).write_text(markdown, encoding="utf-8")
    return markdown


# --------------------------------------------------------------------------- #
# Project Management and Entrepreneurship (HSMC 701) question bank
# --------------------------------------------------------------------------- #
# The HSMC 701 PDF is a Google Docs export, not a laid-out InDesign document
# like the other two banks, so pymupdf4llm merges questions and flattens its
# tables and formulas. This parser reads PyMuPDF spans directly: it keeps the
# bold/italic runs, groups spans into lines by position, and rebuilds lists,
# tables and LaTeX from the geometry (left margins at 72 / 80.8 / 90 / 108 pt).

PM_UNITS = [
    (1, "Introduction (Entrepreneurship, Innovation, Society & Risk)", "#2563eb"),
    (2, "Entrepreneurship – An Innovation", "#0f766e"),
    (3, "Idea Incubation", "#c2410c"),
    (4, "Entrepreneurial Motivation", "#a16207"),
    (5, "Information (Funding New Ventures & Government Initiatives)", "#7c3aed"),
    (6, "Closing the Window (Sustaining Competitiveness)", "#be185d"),
    (7, "Applications and Project Reports Preparation", "#15803d"),
    (8, "Project Management — Concepts & Project Life Cycle", "#0e7490"),
    (9, "Project Feasibility Studies & Appraisal", "#4338ca"),
    (10, "Project Planning", "#b91c1c"),
    (11, "Project Scheduling and Costing", "#4d7c0f"),
    (12, "Project Monitoring and Control", "#a21caf"),
]

# The PDF groups questions under "Short / Medium / Long Answer Type Questions"
# without printing marks, so each type is mapped to the usual exam weight.
PM_TYPES = {
    "Short": {"marks": 2, "difficulty": "Easy", "type": "Short answer"},
    "Medium": {"marks": 5, "difficulty": "Moderate", "type": "Medium answer"},
    "Long": {"marks": 15, "difficulty": "Hard", "type": "Long answer"},
}


# --------------------------------------------------------------------------- #
# Lines and runs
# --------------------------------------------------------------------------- #


@dataclass
class Run:
    text: str
    style: str = ""


@dataclass
class VLine:
    page: int
    x: float
    y: float
    size: float
    runs: list[Run] = field(default_factory=list)

    def plain(self) -> str:
        return re.sub(r"[ \t]+", " ", "".join(r.text for r in self.runs)).strip()


def style_of(font: str) -> str:
    style = ""
    if "Bold" in font:
        style += "b"
    if "Italic" in font or "Oblique" in font:
        style += "i"
    return style


def extract_lines(pdf_path: Path) -> list[VLine]:
    import pymupdf

    doc = pymupdf.open(pdf_path)
    lines: list[VLine] = []
    try:
        for pno, page in enumerate(doc, 1):
            spans = []
            for block in page.get_text("dict")["blocks"]:
                if block["type"] != 0:
                    continue
                for line in block["lines"]:
                    for span in line["spans"]:
                        text = span["text"].replace("\u200b", "").replace("\xa0", " ")
                        if text == "":
                            continue
                        spans.append(
                            (
                                round(span["bbox"][1], 1),
                                round(span["bbox"][0], 1),
                                span["font"],
                                round(span["size"], 1),
                                text,
                            )
                        )
            spans.sort(key=lambda s: (s[0], s[1]))
            groups: list[dict] = []
            for y, x, font, size, text in spans:
                if not groups or abs(y - groups[-1]["y"]) > 1.4:
                    groups.append({"y": y, "spans": []})
                groups[-1]["spans"].append((x, font, size, text))
            for group in groups:
                spans_sorted = sorted(group["spans"], key=lambda s: s[0])
                runs: list[Run] = []
                for x, font, size, text in spans_sorted:
                    st = style_of(font)
                    if runs and runs[-1].style == st:
                        runs[-1].text += text
                    else:
                        runs.append(Run(text, st))
                if not any(r.text.strip() for r in runs):
                    continue
                lines.append(
                    VLine(
                        page=pno,
                        x=round(min(s[0] for s in spans_sorted), 1),
                        y=group["y"],
                        size=max(s[2] for s in spans_sorted),
                        runs=runs,
                    )
                )
    finally:
        doc.close()
    return lines


# --------------------------------------------------------------------------- #
# Whitespace-aware line flattening
# --------------------------------------------------------------------------- #


def _line_plain(runs: list[Run]) -> str:
    return re.sub(r"\s+", " ", "".join(r.text for r in runs)).strip()


def _join_no_space(prev: str, nxt: str) -> bool:
    if not prev or not nxt:
        return True
    trailing = len(prev) - len(prev.rstrip("\\"))
    if trailing % 2 == 1 and nxt.startswith("$"):
        return True
    if len(prev) >= 2 and prev.endswith("-") and prev[-2].isalpha() and nxt[0].islower():
        return True
    return False


def flatten_lines(lines: list[list[Run]]) -> list[tuple[str, str]]:
    """Join wrapped runs into one whitespace-collapsed styled char list."""
    chars: list[tuple[str, str]] = []
    prev_plain = ""
    for runs in lines:
        plain = _line_plain(runs)
        if not plain:
            continue
        add_space = bool(chars) and not _join_no_space(prev_plain, plain)
        if add_space:
            chars.append((" ", ""))
        # per-line trimming of leading/trailing whitespace while keeping styles
        seen = False
        line_chars: list[tuple[str, str]] = []
        for run in runs:
            for ch in run.text:
                ch = " " if ch.isspace() else ch
                line_chars.append((ch, run.style))
        while line_chars and line_chars[0][0] == " ":
            line_chars.pop(0)
        while line_chars and line_chars[-1][0] == " ":
            line_chars.pop()
        for ch, st in line_chars:
            if ch == " " and chars and chars[-1][0] == " ":
                continue
            chars.append((ch, st))
        prev_plain = plain
    while chars and chars[0][0] == " ":
        chars.pop(0)
    while chars and chars[-1][0] == " ":
        chars.pop()
    return chars


OPENERS = "(["
CLOSERS = ",.;:!?)]"


def trim_chars(chars: list[tuple[str, str]]) -> list[tuple[str, str]]:
    while chars and chars[0][0] == " ":
        chars.pop(0)
    while chars and chars[-1][0] == " ":
        chars.pop()
    return chars


def clean_chars(chars: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """Collapse spaces and remove spaces before punctuation / after opening brackets."""
    collapsed: list[tuple[str, str]] = []
    for ch, st in chars:
        if ch == " " and (not collapsed or collapsed[-1][0] == " "):
            continue
        collapsed.append((ch, st))
    collapsed = trim_chars(collapsed)
    out: list[tuple[str, str]] = []
    for i, (ch, st) in enumerate(collapsed):
        if ch == " ":
            prev = out[-1][0] if out else ""
            nxt = collapsed[i + 1][0] if i + 1 < len(collapsed) else ""
            if prev in OPENERS or nxt in CLOSERS:
                continue
        out.append((ch, st))
    return trim_chars(out)


# --------------------------------------------------------------------------- #
# LaTeX -> HTML
# --------------------------------------------------------------------------- #

SYMBOLS = {
    "ge": "≥",
    "le": "≤",
    "neq": "≠",
    "ne": "≠",
    "approx": "≈",
    "times": "×",
    "cdot": "·",
    "pm": "±",
    "infty": "∞",
    "rightarrow": "→",
    "to": "→",
    "Rightarrow": "⇒",
    "max": "max",
    "min": "min",
}


def _read_group(s: str, i: int) -> tuple[str, int]:
    while i < len(s) and s[i] == " ":
        i += 1
    if i >= len(s) or s[i] != "{":
        raise ValueError(f"expected '{{' at {i}: {s!r}")
    depth = 1
    j = i + 1
    while j < len(s) and depth:
        if s[j] == "\\":
            j += 2
            continue
        if s[j] == "{":
            depth += 1
        elif s[j] == "}":
            depth -= 1
        j += 1
    if depth:
        raise ValueError(f"unbalanced braces in {s!r}")
    return s[i + 1 : j - 1], j


def _read_arg(s: str, i: int) -> tuple[str, int]:
    while i < len(s) and s[i] == " ":
        i += 1
    if i >= len(s):
        raise ValueError(f"missing argument in {s!r}")
    if s[i] == "{":
        return _read_group(s, i)
    if s[i] == "\\":
        m = re.match(r"\\[A-Za-z]+|.", s[i:])
        assert m
        return m.group(0), i + len(m.group(0))
    return s[i], i + 1


def _tex(s: str) -> str:
    out: list[str] = []
    i = 0
    n = len(s)
    while i < n:
        c = s[i]
        if c == "\\":
            m = re.match(r"\\([A-Za-z]+)", s[i:])
            if m:
                cmd = m.group(1)
                i += len(m.group(0))
                if cmd == "text":
                    content, i = _read_group(s, i)
                    out.append(html.escape(re.sub(r"\s+", " ", content), quote=False))
                elif cmd == "frac":
                    num, i = _read_arg(s, i)
                    den, i = _read_arg(s, i)
                    out.append(
                        '<span class="frac"><span class="num">'
                        + _tex(num)
                        + '</span><span class="den">'
                        + _tex(den)
                        + "</span></span>"
                    )
                elif cmd in SYMBOLS:
                    out.append(SYMBOLS[cmd])
                else:
                    raise ValueError(f"unsupported TeX command \\{cmd} in {s!r}")
                continue
            nxt = s[i + 1] if i + 1 < n else ""
            if nxt in "{}%$#&_":
                out.append(html.escape(nxt))
                i += 2
                continue
            if nxt in ",;: ":
                out.append(" ")
                i += 2
                continue
            if nxt == "!":
                i += 2
                continue
            raise ValueError(f"unsupported TeX escape \\{nxt} in {s!r}")
        if c in "_^":
            arg, i = _read_arg(s, i + 1)
            tag = "sub" if c == "_" else "sup"
            out.append(f"<{tag}>{_tex(arg)}</{tag}>")
            continue
        if c == "{":
            content, i = _read_group(s, i)
            out.append(_tex(content))
            continue
        if c == "}":
            raise ValueError(f"unbalanced '}}' in {s!r}")
        if c.isspace():
            if out and not out[-1].endswith(" "):
                out.append(" ")
            i += 1
            continue
        if c == "-":
            out.append("−")
            i += 1
            continue
        out.append(html.escape(c, quote=False))
        i += 1
    return "".join(out)


def render_math(expr: str, display: bool) -> str:
    expr = re.sub(r"\s+", " ", expr.strip())
    inner = re.sub(r" {2,}", " ", _tex(expr)).strip()
    if display:
        return f'<div class="math math-block">{inner}</div>'
    return f'<span class="math">{inner}</span>'


def _looks_like_math(content: str) -> bool:
    stripped = content.strip()
    if not stripped:
        return False
    if any(ch in content for ch in "\\_^{}"):
        return True
    return bool(re.fullmatch(r"[-+]?\d+(?:\.\d+)?", stripped))


def find_math(plain: str) -> list[tuple[int, int, str]]:
    spans: list[tuple[int, int, str]] = []
    i = 0
    n = len(plain)
    while i < n:
        if plain[i] != "$" or (i > 0 and plain[i - 1] == "\\"):
            i += 1
            continue
        if plain.startswith("$$", i):
            j = plain.find("$$", i + 2)
            if j < 0:
                raise ValueError(f"unclosed display math near {plain[i:i+80]!r}")
            spans.append((i, j + 2, render_math(plain[i + 2 : j], True)))
            i = j + 2
            continue
        j = i + 1
        while j < n:
            if plain[j] == "\\":
                j += 2
                continue
            if plain[j] == "$":
                break
            j += 1
        if j < n and _looks_like_math(plain[i + 1 : j]):
            spans.append((i, j + 1, render_math(plain[i + 1 : j], False)))
            i = j + 1
            continue
        i += 1
    return spans


def _clean_segment(seg: list[tuple[str, str]]) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for i, (ch, st) in enumerate(seg):
        if ch == " ":
            prev = out[-1][0] if out else ""
            nxt = seg[i + 1][0] if i + 1 < len(seg) else ""
            if (prev and prev in OPENERS) or (nxt and nxt in CLOSERS):
                continue
        out.append((ch, st))
    return out


def render_chars(chars: list[tuple[str, str]], styles: bool = True) -> str:
    plain = "".join(ch for ch, _ in chars)
    math = find_math(plain)
    parts: list[str] = []
    pos = 0

    def text_html(start: int, end: int) -> str:
        seg = _clean_segment(chars[start:end])
        if not styles:
            return html.escape("".join(ch for ch, _ in seg), quote=False)
        out: list[str] = []
        k = 0
        while k < len(seg):
            st = seg[k][1]
            j = k
            while j < len(seg) and seg[j][1] == st:
                j += 1
            txt = html.escape("".join(ch for ch, _ in seg[k:j]), quote=False)
            if txt.strip():
                if "b" in st and "i" in st:
                    txt = f"<strong><em>{txt}</em></strong>"
                elif "b" in st:
                    txt = f"<strong>{txt}</strong>"
                elif "i" in st:
                    txt = f"<em>{txt}</em>"
            out.append(txt)
            k = j
        return "".join(out)

    for start, end, rendered in math:
        if start < pos:
            raise ValueError("overlapping math spans")
        parts.append(text_html(pos, start))
        parts.append(rendered)
        pos = end
    parts.append(text_html(pos, len(chars)))
    return "".join(parts)


# --------------------------------------------------------------------------- #
# Tables
# --------------------------------------------------------------------------- #

PM_TABLES = [
    {
        "header": "Economist,Primary Role of Entrepreneur,Core Mechanism,Source of Gain / Impact",
        "rows": ["Richard Cantillon", "Jean-Baptiste Say", "Joseph Schumpeter"],
    },
    {
        "header": "Probability / Impact,Low Impact,Medium Impact,High Impact",
        "rows": ["High Probability", "Medium Probability", "Low Probability"],
    },
    {
        "header": "Dimension,Divergent Thinking System,Convergent Thinking System",
        "rows": [
            "Core Purpose",
            "Approach & Nature",
            "Primary Focus",
            "Objective",
            "Typical Example",
            "Inherent Risks",
        ],
    },
    {
        "header": "Dimension,Red Ocean (Existing Market Space),Blue Ocean (New Market Space)",
        "rows": ["Competitive State", "Profitability", "Strategic Mechanism"],
    },
    {
        "header": "Basis,Pre-Feasibility Study,Feasibility Study",
        "rows": [
            "Depth of Investigation",
            "Timing in Sequence",
            "Resource Requirement",
            "Decision Purpose",
        ],
    },
    {
        "header": "Basis,PERT,CPM",
        "rows": ["Time Estimates", "Origin", "Primary Emphasis", "Network Orientation"],
    },
]


def _smart_join(prev: str, nxt: str) -> str:
    prev = prev.rstrip()
    nxt = nxt.lstrip()
    if not prev:
        return nxt
    if not nxt:
        return prev
    if _join_no_space(prev, nxt):
        return prev + nxt
    return prev + " " + nxt


def _normalize_cell(text: str) -> str:
    text = re.sub(r"(?<=[A-Za-z])-\n(?=[a-z])", "-", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _is_row_continuation(text: str) -> bool:
    t = text.lstrip()
    if not t:
        return False
    if t.lower().startswith("(note"):
        return False
    return t[0].islower() or t[0] == "("


def _try_csv(text: str) -> list[list[str]] | None:
    try:
        reader = csv.reader(io.StringIO(text), strict=True)
        return [rec for rec in reader]
    except csv.Error:
        return None


def parse_table_at(lines: list[VLine], start: int, spec: dict) -> tuple[list[list[str]], int]:
    width = len(next(csv.reader([spec["header"]])))
    rows: list[list[str]] = [next(csv.reader([spec["header"]]))]
    pos = start + 1
    for label in spec["rows"]:
        texts: list[str] = []
        cells: list[str] | None = None
        while True:
            if pos >= len(lines):
                raise ValueError(f"table row {label!r} ran past the answer")
            ln = lines[pos]
            if round(ln.x) != 72:
                raise ValueError(f"table row {label!r}: expected x=72, got {ln.x}: {ln.plain()[:60]!r}")
            text = ln.plain()
            if not texts and not text.startswith(label + ","):
                raise ValueError(f"table row {label!r}: line starts {text[:60]!r}")
            texts.append(text)
            recs = _try_csv("\n".join(texts))
            cells = None
            if recs is not None:
                total = sum(len(r) for r in recs)
                if total == width:
                    cells = [c for r in recs for c in r]
                elif total > width and total - width == len(recs) - 1:
                    merged: list[str] = []
                    for ri, rec in enumerate(recs):
                        if ri == 0:
                            merged = list(rec)
                        else:
                            merged[-1] = _smart_join(merged[-1], rec[0])
                            merged.extend(rec[1:])
                    if len(merged) == width:
                        cells = merged
            nxt = lines[pos + 1] if pos + 1 < len(lines) else None
            nxt_cont = nxt is not None and round(nxt.x) == 72 and _is_row_continuation(nxt.plain())
            if cells is not None and len(cells) == width and not nxt_cont:
                break
            pos += 1
        if cells is None:
            raise ValueError(f"table row {label!r}: could not parse {texts!r}")
        if not cells[0].strip() or cells[0].strip() != label:
            raise ValueError(f"table row {label!r}: first cell is {cells[0]!r}")
        rows.append([_normalize_cell(c) for c in cells])
        pos += 1
    return rows, pos


def render_table(rows: list[list[str]]) -> str:
    header, body = rows[0], rows[1:]

    def cell_html(text: str) -> str:
        chars = [(ch, "") for ch in text]
        return render_chars(chars, styles=False)

    head_html = "".join(f"<th>{cell_html(c)}</th>" for c in header)
    body_html = "".join(
        "<tr>" + "".join(f"<td>{cell_html(c)}</td>" for c in row) + "</tr>" for row in body
    )
    return (
        '<div class="scroll"><table>'
        f"<thead><tr>{head_html}</tr></thead>"
        f"<tbody>{body_html}</tbody>"
        "</table></div>"
    )


# --------------------------------------------------------------------------- #
# Question parsing
# --------------------------------------------------------------------------- #

META_TAG_RE = re.compile(
    r"\(\s*(?:"
    r"20\d\d\s*[–-]\s*\d\d[^()]*"
    r"|(?:Covered|Flagged|Reinforced)\b[^()]*"
    r")\s*\)"
)


def _remove_ranges(chars: list[tuple[str, str]], ranges: list[tuple[int, int]]) -> list[tuple[str, str]]:
    if not ranges:
        return chars
    remove: set[int] = set()
    for a, b in ranges:
        remove.update(range(a, b))
    return [c for i, c in enumerate(chars) if i not in remove]


def _remove_meta(chars: list[tuple[str, str]]) -> list[tuple[str, str]]:
    plain = "".join(ch for ch, _ in chars)
    ranges = [(m.start(), m.end()) for m in META_TAG_RE.finditer(plain)]
    out = _remove_ranges(chars, ranges)
    return clean_chars(out)


def _plain_key(chars: list[tuple[str, str]]) -> str:
    return re.sub(r"[^a-z0-9]+", " ", "".join(ch for ch, _ in chars).lower()).strip()


def parse_question(module: int, section: str, number: int, lines: list[VLine]) -> dict:
    answer_start = None
    for i, ln in enumerate(lines):
        if ln.x == 72 and ln.plain().startswith("Answer:"):
            answer_start = i
            break
    if answer_start is None:
        raise ValueError(f"Module {module} Q{number}: Answer label not found")
    prefix = re.compile(rf"^\s*Q{number}\.\s*")
    q_lines = []
    for ln in lines[:answer_start]:
        runs = _strip_prefix_runs(ln.runs, prefix) if not q_lines else ln.runs
        if any(r.text.strip() for r in runs):
            q_lines.append(runs)
    answer_lines = lines[answer_start:]
    if not q_lines:
        raise ValueError(f"Module {module} Q{number}: empty question")

    all_chars = flatten_lines(q_lines)
    plain = "".join(ch for ch, _ in all_chars)
    alias_marker = "Also asked as:"
    alias_idx = plain.find(alias_marker)
    if alias_idx >= 0:
        stem_chars = all_chars[:alias_idx]
        alias_chars = all_chars[alias_idx + len(alias_marker) :]
    else:
        stem_chars = all_chars
        alias_chars = []

    stem_chars = _remove_meta(stem_chars)
    if not stem_chars:
        raise ValueError(f"Module {module} Q{number}: empty question stem")
    alias_clean = _remove_meta(alias_chars) if alias_chars else []
    stem_key = _plain_key(stem_chars)
    alias_plain = ""
    if alias_clean and _plain_key(alias_clean) != stem_key:
        alias_plain = "".join(ch for ch, _ in alias_clean)

    # Split question into paragraphs at italic sub-part markers such as (a) / (b).
    cuts = []
    for i in range(len(stem_chars) - 2):
        ch, st = stem_chars[i]
        if ch == "(" and stem_chars[i + 1][0] in "ab" and stem_chars[i + 2][0] == ")" and "i" in st:
            before_ok = i > 0 and stem_chars[i - 1][0] == " "
            if i == 0 or before_ok:
                cuts.append(i)
    starts = [0] + cuts
    ends = cuts + [len(stem_chars)]
    parts = []
    for a, b in zip(starts, ends):
        seg = trim_chars(stem_chars[a:b])
        if seg:
            parts.append(render_chars(seg, styles=False))
    if not parts:
        raise ValueError(f"Module {module} Q{number}: empty question stem")
    question_html = "".join(f"<p>{p}</p>" for p in parts)
    if alias_plain:
        alias_html = render_chars(alias_clean, styles=False)
        question_html += f'<p class="alias"><em>Also asked as: {alias_html}</em></p>'

    body_html, stats = render_answer(answer_lines, module, number)
    return {
        "number": number,
        "section": section,
        "question": question_html,
        "answer": body_html,
        "alias": alias_plain,
        "stats": stats,
    }


# --------------------------------------------------------------------------- #
# Answer rendering
# --------------------------------------------------------------------------- #


def _strip_answer_label(lines: list[VLine]) -> list[VLine]:
    first = lines[0]
    joined = "".join(r.text for r in first.runs)
    m = re.match(r"^\s*Answer:\s*", joined)
    if not m:
        raise ValueError(f"answer line does not start with Answer: {joined[:60]!r}")
    skip = len(m.group(0))
    new_runs: list[Run] = []
    for r in first.runs:
        if skip >= len(r.text):
            skip -= len(r.text)
            continue
        new_runs.append(Run(r.text[skip:], r.style))
        skip = 0
    out: list[VLine] = []
    if any(r.text.strip() for r in new_runs):
        out.append(VLine(first.page, first.x, first.y, first.size, new_runs))
    out.extend(lines[1:])
    return out


def _first_style(ln: VLine) -> str:
    for run in ln.runs:
        if run.text.strip():
            return run.style
    return ""


def _line_all_bold(ln: VLine) -> bool:
    any_char = False
    for run in ln.runs:
        for ch in run.text:
            if ch.isspace():
                continue
            any_char = True
            if "b" not in run.style:
                return False
    return any_char


def _line_ends_sentence(ln: VLine) -> bool:
    text = ln.plain()
    return bool(re.search(r"[.!?:][\"')\]]?$", text))


def _strip_prefix_runs(runs: list[Run], pattern: re.Pattern[str]) -> list[Run]:
    out = [Run(r.text, r.style) for r in runs]
    for i, r in enumerate(out):
        m = pattern.match(r.text)
        if m and m.end() > 0:
            r.text = r.text[m.end() :]
            if r.text == "":
                out.pop(i)
            break
        if r.text == "":
            continue
    return [r for r in out if r.text != ""]


BULLET_PREFIX = re.compile(r"^\s*●\s*")
ORDERED_PREFIX = re.compile(r"^\s*\d+\.\s*")


def render_list_item(item_lines: list[list[Run]]) -> str:
    chars = flatten_lines(item_lines)
    return render_chars(chars)


def render_answer(raw_lines: list[VLine], module: int, number: int) -> tuple[str, dict]:
    lines = _strip_answer_label(raw_lines)
    blocks: list[tuple[str, object]] = []
    stats = {"paragraphs": 0, "headings": 0, "lists": 0, "tables": 0, "math": 0}

    cur_para: list[list[Run]] = []
    cur_para_last: VLine | None = None
    cur_list: dict | None = None

    table_by_header = {spec["header"]: spec for spec in PM_TABLES}

    def flush_para() -> None:
        nonlocal cur_para, cur_para_last
        if not cur_para:
            return
        chars = flatten_lines(cur_para)
        html_out = render_chars(chars)
        if html_out.strip():
            blocks.append(("p", html_out))
            stats["paragraphs"] += 1
        cur_para = []
        cur_para_last = None

    def flush_list() -> None:
        nonlocal cur_list
        if not cur_list:
            return
        items_html = [render_list_item(item) for item in cur_list["items"]]
        blocks.append((cur_list["kind"], items_html))
        stats["lists"] += 1
        cur_list = None

    i = 0
    n = len(lines)
    while i < n:
        ln = lines[i]
        x = round(ln.x, 1)
        plain = ln.plain()

        # ---- table start ------------------------------------------------ #
        if round(x) == 72 and plain in table_by_header:
            flush_para()
            flush_list()
            rows, nxt = parse_table_at(lines, i, table_by_header[plain])
            blocks.append(("table", render_table(rows)))
            stats["tables"] += 1
            i = nxt
            continue

        # ---- display math ----------------------------------------------- #
        if round(x) == 72 and plain.startswith("$$"):
            flush_para()
            flush_list()
            math_lines = [ln.runs]
            j = i + 1
            while True:
                joined = "".join(ch for ch, _ in flatten_lines(math_lines))
                if len(re.findall(r"(?<!\\)\$\$", joined)) >= 2 and joined.rstrip().endswith("$$"):
                    break
                if j >= n or round(lines[j].x, 1) != 72:
                    raise ValueError(f"Module {module} Q{number}: unclosed display math at {plain[:60]!r}")
                math_lines.append(lines[j].runs)
                j += 1
            joined = "".join(ch for ch, _ in flatten_lines(math_lines)).strip()
            m = re.fullmatch(r"\$\$(.+)\$\$", joined, re.S)
            if not m or "$$" in m.group(1):
                raise ValueError(f"Module {module} Q{number}: bad display math {joined[:80]!r}")
            blocks.append(("math", render_math(m.group(1), True)))
            stats["math"] += 1
            i = j
            continue

        # ---- bullets / ordered lists ------------------------------------ #
        is_bullet = x == 90.0 and BULLET_PREFIX.match(plain) is not None
        is_ordered = 72.0 < x < 90.0 and ORDERED_PREFIX.match(plain) is not None
        if is_bullet or is_ordered:
            flush_para()
            kind = "ul" if is_bullet else "ol"
            prefix = BULLET_PREFIX if kind == "ul" else ORDERED_PREFIX
            if cur_list is None or cur_list["kind"] != kind:
                flush_list()
                cur_list = {"kind": kind, "items": []}
            runs = _strip_prefix_runs(ln.runs, prefix)
            if not runs or not "".join(r.text for r in runs).strip():
                raise ValueError(f"Module {module} Q{number}: empty list marker at p{ln.page}: {plain[:60]!r}")
            cur_list["items"].append([runs])
            i += 1
            continue

        # ---- continuation of current list item --------------------------- #
        if x == 108.0:
            if cur_list is None:
                raise ValueError(f"Module {module} Q{number}: list continuation without item: {plain[:60]!r}")
            cur_list["items"][-1].append(ln.runs)
            i += 1
            continue

        # ---- body line at the left margin -------------------------------- #
        if round(x) != 72:
            raise ValueError(f"Module {module} Q{number}: unexpected x={ln.x} on p{ln.page}: {plain[:70]!r}")

        if cur_list is not None:
            flush_list()

        if _line_all_bold(ln) and plain.endswith(":"):
            flush_para()
            chars = flatten_lines([ln.runs])
            blocks.append(("h", render_chars(chars, styles=False)))
            stats["headings"] += 1
            i += 1
            continue

        if cur_para and cur_para_last is not None and _line_ends_sentence(cur_para_last) and "b" in _first_style(ln):
            flush_para()

        cur_para.append(ln.runs)
        cur_para_last = ln
        i += 1

    flush_para()
    flush_list()

    parts: list[str] = []
    for kind, payload in blocks:
        if kind == "p":
            parts.append(f"<p>{payload}</p>")
        elif kind == "h":
            parts.append(f'<p class="ans-h">{payload}</p>')
        elif kind == "math":
            parts.append(str(payload))
        elif kind in ("ul", "ol"):
            items = "".join(f"<li>{item}</li>" for item in payload)  # type: ignore[union-attr]
            parts.append(f"<{kind}>{items}</{kind}>")
        elif kind == "table":
            parts.append(str(payload))
    out = "".join(parts)
    stats["math"] += out.count('class="math')
    return out, stats


# --------------------------------------------------------------------------- #
# Whole document
# --------------------------------------------------------------------------- #

MODULE_RE = re.compile(r"^Module\s+(\d+):\s*(.+)$")
SECTION_RE = re.compile(r"^(Short|Medium|Long)\s+Answer\s+Type\s+Questions$")
QUESTION_RE = re.compile(r"^Q(\d+)\.\s*(.*)$")


def parse_pm_document(pdf_path: Path) -> dict:
    lines = extract_lines(pdf_path)
    modules: dict[int, dict] = {}
    order: list[int] = []
    cur_module: int | None = None
    cur_section: str | None = None
    cur_q: dict | None = None

    def finish() -> None:
        nonlocal cur_q
        if cur_q is None:
            return
        parsed = parse_question(cur_q["module"], cur_q["section"], cur_q["number"], cur_q["lines"])
        modules[cur_q["module"]]["questions"].append(parsed)
        cur_q = None

    for ln in lines:
        text = ln.plain()
        m = MODULE_RE.match(text)
        if m and ln.size >= 11.8 and round(ln.x) == 72:
            finish()
            cur_module = int(m.group(1))
            cur_section = None
            if cur_module not in modules:
                modules[cur_module] = {"id": cur_module, "title": m.group(2).strip(), "questions": []}
                order.append(cur_module)
            continue
        sm = SECTION_RE.match(text)
        if sm and cur_module is not None and round(ln.x) == 72 and ln.size == 11.0:
            finish()
            cur_section = sm.group(1)
            continue
        if cur_module is None or cur_section is None:
            continue
        qm = QUESTION_RE.match(text)
        if qm and round(ln.x) == 72 and ln.size == 11.0 and ln.runs and "b" in _first_style(ln):
            finish()
            cur_q = {
                "module": cur_module,
                "section": cur_section,
                "number": int(qm.group(1)),
                "lines": [ln],
            }
            continue
        if cur_q is not None:
            cur_q["lines"].append(ln)
        else:
            raise ValueError(f"unexpected line before first question in Module {cur_module} {cur_section}: {text[:80]!r}")
    finish()
    return {"modules": modules, "order": order}


def parse_project_management(pdf_path: Path) -> list[dict]:
    parsed = parse_pm_document(pdf_path)
    colours = {mid: colour for mid, _, colour in PM_UNITS}
    titles = {mid: title for mid, title, _ in PM_UNITS}
    units: list[dict] = []
    for mid in parsed["order"]:
        module = parsed["modules"][mid]
        if not module["questions"]:
            # Module 13 (MS-Project case studies) carries only a coverage note.
            continue
        questions = []
        for item in module["questions"]:
            kind = PM_TYPES[item["section"]]
            questions.append(
                {
                    "id": f"m{mid}-q{item['number']}",
                    "label": f"Q{item['number']}",
                    "marks": kind["marks"],
                    "difficulty": kind["difficulty"],
                    "type": kind["type"],
                    "question": item["question"],
                    "answer": item["answer"],
                }
            )
        units.append(
            {
                "id": mid,
                "title": titles.get(mid, module["title"]),
                "color": colours.get(mid, PM_UNITS[0][2]),
                "questions": questions,
            }
        )
    return units


# --------------------------------------------------------------------------- #
# Entry point
# --------------------------------------------------------------------------- #


def write_subject(subject: dict) -> None:
    CONTENT_DIR.mkdir(parents=True, exist_ok=True)
    target = CONTENT_DIR / f"{subject['slug']}.json"
    target.write_text(json.dumps(subject, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    total = sum(len(unit["questions"]) for unit in subject["units"])
    marks = sum(q["marks"] for unit in subject["units"] for q in unit["questions"])
    print(f"Wrote content/{target.name} — {len(subject['units'])} units, {total} questions, {marks} marks")


def diagnose(label: str, units: list[dict]) -> None:
    for unit in units:
        by_type: dict[str, int] = {}
        for q in unit["questions"]:
            by_type[q["type"]] = by_type.get(q["type"], 0) + 1
        mix = ", ".join(f"{k} {v}" for k, v in by_type.items())
        marks = sum(q["marks"] for q in unit["questions"])
        print(f"  {label} {unit['id']}: {len(unit['questions'])} Qs · {marks} marks · {mix}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--multimedia", type=Path, help="Path to Multimedia_Answer_Bank.pdf")
    parser.add_argument("--cyber", type=Path, help="Path to CYBER_SECURITY_Question_Bank.pdf")
    parser.add_argument("--project-management", type=Path, help="Path to the HSMC 701 Project Management and Entrepreneurship PDF")
    parser.add_argument("--cache-dir", type=Path, help="Optional folder for cached PDF-to-Markdown text")
    parser.add_argument("--only", choices=["multimedia", "cyber", "project-management"], help="Import just one bank")
    args = parser.parse_args()

    if args.only in (None, "multimedia"):
        if not args.multimedia:
            parser.error("--multimedia PDF is required")
        units = parse_multimedia(args.multimedia)
        diagnose("Unit", units)
        subject = {
            "slug": "multimedia-systems",
            "title": "Multimedia Systems",
            "code": "OEC-CS701B",
            "audience": "B.Tech CSE",
            "term": "Semester VII · 2026-27 odd semester",
            "tagline": "Unit-wise VSAQ, SAQ and LAQ with model answers, comparison tables and clean block diagrams.",
            "color": MULTIMEDIA_UNITS[0][2],
            "notes": [
                "Converted from the Multimedia Answer Bank PDF (OEC-CS701B): 97 questions tagged by syllabus unit and topic.",
                "Marks follow the answer type: VSAQ 1 mark, SAQ 5 marks, LAQ 15 marks.",
                "Every answer keeps the PDF's comparison tables and neatly drawn block diagrams.",
            ],
            "units": units,
        }
        write_subject(subject)

    if args.only in (None, "cyber"):
        if not args.cyber:
            parser.error("--cyber PDF is required")
        md = pdf_to_markdown(args.cyber, args.cache_dir, "cyber.md")
        units = parse_cyber(md)
        diagnose("Chapter", units)
        subject = {
            "slug": "cyber-security",
            "title": "Cyber Security",
            "code": "PEC-CS702E",
            "audience": "B.Tech CSE",
            "term": "Semester VII · 2026-27 odd semester",
            "tagline": "Five chapters of short, medium and long answer questions with full model answers and comparison tables.",
            "color": CYBER_CHAPTERS[0][2],
            "notes": [
                "Converted from the Cyber Security Question Bank PDF (PEC-CS702E): 296 questions across five chapters.",
                "Marks are mapped from the answer type: short 2 marks, medium 5 marks, long 10 marks.",
            ],
            "units": units,
        }
        write_subject(subject)

    if args.only in (None, "project-management"):
        if not args.project_management:
            parser.error("--project-management PDF is required")
        units = parse_project_management(args.project_management)
        diagnose("Module", units)
        subject = {
            "slug": "project-management-entrepreneurship",
            "title": "Project Management and Entrepreneurship",
            "code": "HSMC 701",
            "audience": "B.Tech CSE",
            "term": "Semester VII · 2026-27 odd semester",
            "tagline": "Twelve modules of short, medium and long answer questions with model answers, comparison tables and worked formulas.",
            "color": PM_UNITS[0][2],
            "notes": [
                "Converted from the Project Management and Entrepreneurship (HSMC 701) question bank PDF: 110 questions across 12 taught modules, numbered Q1.. within each module.",
                "Marks follow the answer type: short answer 2 marks, medium answer 5 marks, long answer 15 marks.",
                "Module 13 (Case Studies with Hands-on Training on MS-Project) has no questions in the source PDF and is omitted.",
            ],
            "units": units,
        }
        write_subject(subject)


if __name__ == "__main__":
    main()
