"""Loads the knowledge base: structured fault records plus any manuals."""

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

FAULT_FIELDS = ("id", "system", "part", "issue", "symptom", "clue", "inspection", "action")
MANUAL_TYPES = {".pdf", ".md", ".txt"}
# The embedding model reads at most 256 word pieces, so chunks stay well below that.
CHUNK_WORDS = 150
CHUNK_OVERLAP = 30


@dataclass(frozen=True)
class Document:
    id: str
    kind: str  # "fault" or "manual"
    title: str
    text: str  # what the language model sees
    search_text: str  # what gets indexed
    fields: dict = field(default_factory=dict)

    def as_source(self) -> dict:
        return {
            "id": self.id,
            "kind": self.kind,
            "title": self.title,
            "text": self.text,
            "fields": self.fields,
        }


def load_faults(path: Path) -> list[Document]:
    docs, seen = [], set()
    for number, record in enumerate(json.loads(path.read_text(encoding="utf-8")), 1):
        missing = [name for name in FAULT_FIELDS if not str(record.get(name, "")).strip()]
        if missing:
            raise ValueError(f"{path.name}: record {number} is missing {', '.join(missing)}")
        content = tuple(record[name].strip().lower() for name in FAULT_FIELDS[1:])
        if record["id"] in seen or content in seen:
            raise ValueError(f"{path.name}: record {number} ({record['id']}) is a duplicate")
        seen.update((record["id"], content))
        r = {name: record[name].strip() for name in FAULT_FIELDS}
        docs.append(
            Document(
                id=r["id"],
                kind="fault",
                title=f"{r['system']}: {r['part']}",
                text=(
                    f"System: {r['system']}\nPart: {r['part']}\nIssue: {r['issue']}\n"
                    f"Symptom: {r['symptom']}\nDiagnostic clue: {r['clue']}\n"
                    f"Inspection: {r['inspection']}\nAction: {r['action']}"
                ),
                search_text=(
                    f"{r['symptom']}. {r['system']} {r['part']}, {r['issue']}. "
                    f"{r['clue']}. {r['inspection']}. {r['action']}."
                ),
                fields=r,
            )
        )
    return docs


def chunk_words(text: str) -> list[str]:
    words = re.sub(r"\s+", " ", text).strip().split(" ")
    if words == [""]:
        return []
    chunks, start = [], 0
    while True:
        chunks.append(" ".join(words[start : start + CHUNK_WORDS]))
        if start + CHUNK_WORDS >= len(words):
            return chunks
        start += CHUNK_WORDS - CHUNK_OVERLAP


def load_manual(path: Path) -> list[Document]:
    if path.suffix.lower() == ".pdf":
        from pypdf import PdfReader

        pages = [(f"p. {n}", page.extract_text() or "") for n, page in enumerate(PdfReader(path).pages, 1)]
        if not any(text.strip() for _, text in pages):
            raise ValueError(f"{path.name} has no extractable text. Run OCR on scanned PDFs first.")
    else:
        pages = [("", path.read_text(encoding="utf-8"))]
    docs = []
    for label, text in pages:
        for n, chunk in enumerate(chunk_words(text), 1):
            place = f" {label}" if label else ""
            docs.append(
                Document(
                    id=f"{path.name}{place} #{n}",
                    kind="manual",
                    title=f"{path.stem.replace('_', ' ')}{',' + place if place else ''}",
                    text=chunk,
                    search_text=chunk,
                )
            )
    return docs


def load_knowledge(directory: Path) -> list[Document]:
    docs = load_faults(directory / "faults.json")
    manuals = directory / "manuals"
    if manuals.is_dir():
        for path in sorted(manuals.iterdir()):
            if path.suffix.lower() in MANUAL_TYPES and path.name.lower() != "readme.md":
                docs.extend(load_manual(path))
    return docs
