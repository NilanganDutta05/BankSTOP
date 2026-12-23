#!/usr/bin/env python3
"""Convert the Multimedia and Cyber Security question-bank PDFs into content/*.json.

This is an authoring helper, not part of the site build. It needs:

    pip install pymupdf pymupdf4llm

Usage (from the repository root):

    python scripts/import-pdf-bank.py \
        --multimedia "C:\\path\\to\\Multimedia_Answer_Bank.pdf" \
        --cyber "C:\\path\\to\\CYBER_SECURITY_Question_Bank.pdf"

It writes content/multimedia-systems.json, content/cyber-security.json and the
four vector diagrams cropped from the Multimedia PDF into assets/diagrams/.
Run `node build.mjs` afterwards to regenerate the HTML pages.
"""

from __future__ import annotations

import argparse
import html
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

# The four pictures in the Multimedia PDF, in document order. The crop boxes are
# PDF points (origin top-left) enclosing the boxes/arrows but not their captions.
MULTIMEDIA_FIGURES = [
    {
        "page": 7,
        "crop": (56, 113, 551, 220),
        "file": "multimedia-u1-block-diagram.png",
        "alt": "Block diagram of a multimedia system: input, processing, storage, output, software and network blocks",
    },
    {
        "page": 10,
        "crop": (56, 608, 551, 714),
        "file": "multimedia-u1-components.png",
        "alt": "Block diagram of the components of a multimedia system",
    },
    {
        "page": 14,
        "crop": (56, 400, 551, 506),
        "file": "multimedia-u2-jpeg-encoder.png",
        "alt": "Block diagram of a JPEG encoder from source image to compressed JPEG data",
    },
    {
        "page": 16,
        "crop": (56, 228, 551, 334),
        "file": "multimedia-u2-adc.png",
        "alt": "Block diagram of analogue-to-digital conversion from sound wave to binary data",
    },
]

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


def parse_multimedia(markdown: str) -> list[dict]:
    lines = markdown.splitlines()
    units: list[dict] = []
    current_unit: dict | None = None
    current_type: str | None = None
    used_ids: set[str] = set()

    unit_re = re.compile(r"^##\s+\*\*Unit\s+(\d+)\s*-\s*(.+?)\*\*\s*$")
    type_re = re.compile(r"^###\s+\*\*(Very Short Answer Questions \(VSAQ\)|Short Answer Questions \(SAQ\)|Long Answer Questions \(LAQ\))\*\*\s*$")
    q_re = re.compile(r"^(?:#{1,6}\s+)?\*\*Q(\d+)\.\s*(.*?)\*\*\s*$")
    answer_re = re.compile(r"^(?:#{1,6}\s+)?\*\*Answer:\*\*\s*$")
    syllabus_re = re.compile(r"^\*\*Syllabus:\*\*\s*(.+?)\s*$")

    unit_titles = {uid: title for uid, title, _ in MULTIMEDIA_UNITS}
    # One body for the whole bank so each picture block takes the next crop.
    body = MarkdownBody(MULTIMEDIA_FIGURES)

    i = 0
    while i < len(lines):
        line = lines[i].strip()

        m = unit_re.match(line)
        if m:
            uid = int(m.group(1))
            title = unit_titles.get(uid, m.group(2).strip())
            current_unit = {"id": uid, "title": title, "questions": []}
            units.append(current_unit)
            current_type = None
            i += 1
            continue

        m = type_re.match(line)
        if m:
            block = m.group(1)
            if "VSAQ" in block:
                current_type = "VSAQ"
            elif "SAQ" in block:
                current_type = "SAQ"
            else:
                current_type = "LAQ"
            i += 1
            continue

        m = q_re.match(line)
        if m and current_unit is not None and current_type is not None:
            number = int(m.group(1))
            question_md = m.group(2).strip()
            start = i + 1
            end = start
            while end < len(lines):
                nxt = lines[end].strip()
                if q_re.match(nxt) or unit_re.match(nxt) or type_re.match(nxt):
                    break
                end += 1

            answer_idx = None
            topic = ""
            for j in range(start, end):
                candidate = lines[j].strip()
                if answer_re.match(candidate):
                    answer_idx = j
                    break
                sm = syllabus_re.match(candidate)
                if sm and "|" in sm.group(1):
                    topic_match = re.search(r"Topic:\*\*\s*(.+?)\s*$", candidate)
                    if topic_match:
                        topic = topic_match.group(1).strip()

            if answer_idx is None:
                raise ValueError(f"Multimedia Q{number}: answer label not found")
            answer_md = "\n".join(lines[answer_idx + 1 : end])

            meta = MULTIMEDIA_TYPES[current_type]
            qid = f"q{number}"
            if qid in used_ids:
                raise ValueError(f"Multimedia duplicate id {qid}")
            used_ids.add(qid)

            answer_html = body.render(answer_md)
            if not answer_html:
                raise ValueError(f"Multimedia Q{number}: empty answer")

            current_unit["questions"].append(
                {
                    "id": qid,
                    "label": f"Q{number}",
                    "marks": meta["marks"],
                    "difficulty": meta["difficulty"],
                    "type": meta["type"],
                    "topic": topic,
                    "question": f"<p>{inline_md(question_md)}</p>",
                    "answer": answer_html,
                }
            )
            i = end
            continue

        i += 1

    if len(units) != len(MULTIMEDIA_UNITS):
        raise ValueError(f"Multimedia: expected {len(MULTIMEDIA_UNITS)} units, found {len(units)}")
    if body.figure_index != len(MULTIMEDIA_FIGURES):
        raise ValueError(
            f"Multimedia: {len(MULTIMEDIA_FIGURES)} figure crops defined, "
            f"but {body.figure_index} picture blocks were found in the PDF"
        )
    for unit, (uid, title, color) in zip(units, MULTIMEDIA_UNITS):
        if unit["id"] != uid:
            raise ValueError(f"Multimedia: units out of order (expected {uid}, found {unit['id']})")
        unit["title"] = title
        unit["color"] = color
    return units


def extract_multimedia_figures(pdf_path: Path) -> None:
    try:
        import pymupdf
    except ImportError:  # pragma: no cover - only on developer machines
        try:
            import fitz as pymupdf  # type: ignore
        except ImportError as exc:
            raise SystemExit("PyMuPDF is required to crop the diagrams: pip install pymupdf") from exc

    DIAGRAMS_DIR.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open(pdf_path)
    try:
        for spec in MULTIMEDIA_FIGURES:
            page = doc[spec["page"] - 1]
            clip = pymupdf.Rect(*spec["crop"])
            pix = page.get_pixmap(matrix=pymupdf.Matrix(2.6, 2.6), clip=clip, alpha=False)
            spec["width"], spec["height"] = pix.width, pix.height
            target = DIAGRAMS_DIR / spec["file"]
            target.write_bytes(pix.tobytes("png"))
            print(f"Wrote assets/diagrams/{spec['file']} ({pix.width}x{pix.height})")
    finally:
        doc.close()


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
    parser.add_argument("--cache-dir", type=Path, help="Optional folder for cached PDF-to-Markdown text")
    parser.add_argument("--only", choices=["multimedia", "cyber"], help="Import just one bank")
    args = parser.parse_args()

    if args.only in (None, "multimedia"):
        if not args.multimedia:
            parser.error("--multimedia PDF is required")
        md = pdf_to_markdown(args.multimedia, args.cache_dir, "multimedia.md")
        extract_multimedia_figures(args.multimedia)
        units = parse_multimedia(md)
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


if __name__ == "__main__":
    main()
