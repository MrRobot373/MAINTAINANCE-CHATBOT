"""What the assistant can search: fault records and extracts from manuals."""

import json
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path

import pypdfium2 as pdfium

FAULT_FIELDS = ("system", "part", "issue", "symptom", "clue", "inspection", "action")
OPTIONAL_FAULT_FIELDS = {"issue", "clue"}
MANUAL_TYPES = {".pdf", ".md", ".txt"}
# The embedding model reads at most 256 word pieces, so chunks stay well below that.
CHUNK_WORDS = 150
CHUNK_OVERLAP = 30

_pdfium_lock = threading.Lock()  # PDFium is not thread-safe


@dataclass(frozen=True)
class Document:
    id: str
    kind: str  # "fault" or "manual"
    title: str
    text: str  # what the language model sees
    search_text: str  # what gets indexed
    fields: dict = field(default_factory=dict)

    def as_source(self) -> dict:
        return {"id": self.id, "kind": self.kind, "title": self.title, "text": self.text, "fields": self.fields}


def clean_fault(record: dict) -> dict:
    """Trim a fault record and check that the required fields are filled in."""
    cleaned = {name: str(record.get(name) or "").strip() for name in FAULT_FIELDS}
    missing = [n for n in FAULT_FIELDS if not cleaned[n] and n not in OPTIONAL_FAULT_FIELDS]
    if missing:
        raise ValueError(f"Fill in {', '.join(missing)}.")
    return cleaned


def fault_document(number: int, r: dict) -> Document:
    lines = [
        ("System", r["system"]),
        ("Part", r["part"]),
        ("Issue", r["issue"]),
        ("Symptom", r["symptom"]),
        ("Diagnostic clue", r["clue"]),
        ("Inspection", r["inspection"]),
        ("Action", r["action"]),
    ]
    sentences = [r["symptom"], f"{r['system']} {r['part']}, {r['issue']}", r["clue"], r["inspection"], r["action"]]
    return Document(
        id=f"FR-{number:02}",
        kind="fault",
        title=f"{r['system']}: {r['part']}",
        text="\n".join(f"{label}: {value}" for label, value in lines if value),
        search_text=". ".join(s.strip(", ") for s in sentences if s) + ".",
        fields={"id": f"FR-{number:02}", **{name: r[name] for name in FAULT_FIELDS}},
    )


def manual_document(chunk_id: int, manual_id: int, title: str, page: int, text: str) -> Document:
    return Document(
        id=f"M{manual_id}-{chunk_id}",
        kind="manual",
        title=f"{title}, page {page}" if page else title,
        text=text,
        search_text=text,
        fields={"manual": manual_id, "page": page},
    )


def load_faults(path: Path) -> list[dict]:
    records = [clean_fault(r) for r in json.loads(path.read_text(encoding="utf-8"))]
    if len({tuple(r.values()) for r in records}) != len(records):
        raise ValueError(f"{path.name} contains duplicate records")
    return records


def chunk_text(text: str) -> list[str]:
    """Split into overlapping extracts, keeping line breaks so tables stay readable."""
    words = list(re.finditer(r"\S+", text))
    chunks, start = [], 0
    while start < len(words):
        end = min(start + CHUNK_WORDS, len(words))
        chunks.append(text[words[start].start() : words[end - 1].end()])
        if end == len(words):
            break
        start = end - CHUNK_OVERLAP
    return chunks


def read_pages(path: Path) -> list[tuple[int, str]]:
    """Return (page number, text) pairs. Text files are a single page numbered 0."""
    if path.suffix != ".pdf":
        return [(0, path.read_text(encoding="utf-8", errors="replace"))]
    pages = []
    with _pdfium_lock:
        document = _open_pdf(path)
        count = len(document)
    try:
        for n in range(count):
            with _pdfium_lock:  # released between pages so viewers are not held up
                page = document[n]
                text = page.get_textpage().get_text_bounded()
                page.close()
            # PDFium marks end-of-line hyphens with one of these: rejoin those words.
            pages.append((n + 1, re.sub(r"[\x02\ufffe\u00ad]\s*", "", text).replace("\r\n", "\n")))
    finally:
        with _pdfium_lock:
            document.close()
    return pages


def render_page(path: Path, number: int):
    """Draw one PDF page as a Pillow image, or return None if there is no such page."""
    with _pdfium_lock:
        document = _open_pdf(path)
        try:
            if not 1 <= number <= len(document):
                return None
            page = document[number - 1]
            scale = min(2.0, 1400 / max(page.get_size()))  # bounded whatever the page size
            return page.render(scale=scale).to_pil().convert("RGB")
        finally:
            document.close()


def _open_pdf(path: Path) -> pdfium.PdfDocument:
    try:
        return pdfium.PdfDocument(path)
    except pdfium.PdfiumError as error:
        if "password" in str(error).lower():
            raise ValueError("This PDF is password protected. Remove the password and upload it again.") from error
        raise ValueError("This file is not a readable PDF.") from error
