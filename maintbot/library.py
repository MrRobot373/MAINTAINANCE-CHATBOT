"""Vehicles with their images, manuals and fault records, and the search index over them."""

import hashlib
import json
import logging
import secrets
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

from .db import Database
from .embedder import Embedder
from .knowledge import (
    FAULT_FIELDS,
    MANUAL_TYPES,
    chunk_text,
    clean_fault,
    fault_document,
    load_faults,
    manual_document,
    read_pages,
)
from .retrieval import Retriever

log = logging.getLogger(__name__)

MAX_IMAGE_SIDE = 1200
MAX_IMAGE_PIXELS = 50_000_000
MAX_ATTEMPTS = 2  # so a manual that crashes the server cannot do it on every restart
BATCH = 32
MAX_DOWNLOAD = 100 * 1024 * 1024


class Library:
    def __init__(self, db: Database, embedder: Embedder, data_dir: Path):
        self.db = db
        self._embedder = embedder
        self.images = data_dir / "images"
        self.files = data_dir / "manuals"
        for directory in (self.images, self.files):
            directory.mkdir(parents=True, exist_ok=True)
        self._retrievers: dict[int, Retriever] = {}
        self._changes = 0
        self._lock = threading.Lock()
        self._jobs = ThreadPoolExecutor(max_workers=1, thread_name_prefix="indexer")

    # Search

    def retriever(self, vehicle_id: int) -> Retriever:
        with self._lock:
            if found := self._retrievers.get(vehicle_id):
                return found
            changes = self._changes
        faults = self.db.all("SELECT * FROM faults WHERE vehicle_id = ? ORDER BY id", vehicle_id)
        chunks = self.db.all(
            "SELECT c.*, m.title FROM chunks c JOIN manuals m ON m.id = c.manual_id "
            "WHERE m.vehicle_id = ? AND m.status = 'ready' ORDER BY c.id",
            vehicle_id,
        )
        documents = [fault_document(f["id"], f) for f in faults]
        documents += [manual_document(c["id"], c["manual_id"], c["title"], c["page"], c["text"]) for c in chunks]
        rows = [np.frombuffer(r["vector"], dtype=np.float32) for r in (*faults, *chunks)]
        retriever = Retriever(documents, np.array(rows), self._embedder)
        with self._lock:
            if changes == self._changes:  # otherwise something changed while loading
                self._retrievers[vehicle_id] = retriever
        return retriever

    def _changed(self, vehicle_id: int):
        with self._lock:
            self._changes += 1
            self._retrievers.pop(vehicle_id, None)

    # Vehicles

    def seed(self, directory: Path):
        """Add the bundled vehicle to a new database."""
        vehicle = json.loads((directory / "vehicle.json").read_text(encoding="utf-8"))
        vehicle_id = self._add_bundled(directory, vehicle)
        self.add_faults(vehicle_id, load_faults(directory / "faults.json"))

    def add_samples(self, directory: Path) -> int:
        """Add the sample vehicles that are not there yet. Their manuals download in the background."""
        added = 0
        for vehicle in json.loads((directory / "samples.json").read_text(encoding="utf-8")):
            if self.db.one("SELECT 1 FROM vehicles WHERE make = ? AND model = ?", vehicle["make"], vehicle["model"]):
                continue
            vehicle_id = self._add_bundled(directory, vehicle)
            for manual in vehicle["manuals"]:
                manual_id = self.db.run(
                    "INSERT INTO manuals (vehicle_id, title, file, url, sha256) VALUES (?, ?, ?, ?, ?)",
                    vehicle_id,
                    manual["title"],
                    f"{secrets.token_hex(12)}.pdf",
                    manual["url"],
                    manual["sha256"],
                )
                self._jobs.submit(self._index, manual_id)
            added += 1
        return added

    def _add_bundled(self, directory: Path, vehicle: dict) -> int:
        with (directory / vehicle["image"]).open("rb") as file:
            image = self.save_image(file)
        return self.db.run(
            "INSERT INTO vehicles (make, model, type, notes, image, hotspots) VALUES (?, ?, ?, ?, ?, ?)",
            *(vehicle[k] for k in ("make", "model", "type", "notes")),
            image,
            json.dumps(vehicle.get("hotspots", [])),
        )

    def save_image(self, stream) -> str:
        """Re-encode an uploaded picture, which also strips location data. Returns its file name."""
        try:
            with Image.open(stream, formats=["JPEG", "PNG", "WEBP"]) as image:
                if image.width * image.height > MAX_IMAGE_PIXELS:
                    raise ValueError("That image is too large. Use one under 50 megapixels.")
                image = ImageOps.exif_transpose(image).convert("RGBA")
        except (UnidentifiedImageError, OSError, SyntaxError, Image.DecompressionBombError) as error:
            raise ValueError("That image could not be read. Use a JPG, PNG or WebP file.") from error
        image.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE))
        # Pictures with a transparent background are laid out differently: the name says which they are.
        kind = "cutout" if image.getchannel("A").getextrema()[0] < 128 else "photo"
        name = f"{kind}-{secrets.token_hex(12)}.webp"
        image.save(self.images / name, quality=85)
        return name

    def remove_image(self, name: str):
        if name:
            (self.images / name).unlink(missing_ok=True)

    def delete_vehicle(self, vehicle_id: int):
        vehicle = self.db.one("SELECT image FROM vehicles WHERE id = ?", vehicle_id)
        manuals = self.db.all("SELECT file FROM manuals WHERE vehicle_id = ?", vehicle_id)
        self.db.run("DELETE FROM vehicles WHERE id = ?", vehicle_id)
        self._changed(vehicle_id)
        self.remove_image(vehicle["image"])
        for manual in manuals:
            (self.files / manual["file"]).unlink(missing_ok=True)

    # Fault records

    def add_faults(self, vehicle_id: int, records: list[dict]):
        records = [clean_fault(r) for r in records]
        vectors = self._embedder.encode([fault_document(0, r).search_text for r in records])
        with self.db.connect() as db:
            db.executemany(
                f"INSERT INTO faults (vehicle_id, {', '.join(FAULT_FIELDS)}, vector) "  # noqa: S608
                f"VALUES (?, {', '.join('?' * len(FAULT_FIELDS))}, ?)",
                [(vehicle_id, *r.values(), v.tobytes()) for r, v in zip(records, vectors, strict=True)],
            )
        self._changed(vehicle_id)

    def delete_fault(self, vehicle_id: int, fault_id: int):
        self.db.run("DELETE FROM faults WHERE id = ? AND vehicle_id = ?", fault_id, vehicle_id)
        self._changed(vehicle_id)

    # Manuals

    @staticmethod
    def check_manual(upload) -> str:
        """Return the file's type, or explain why it cannot be used."""
        suffix = Path(upload.filename or "").suffix.lower()
        if suffix not in MANUAL_TYPES:
            raise ValueError(f"{upload.filename} cannot be used. Choose PDF, Markdown or text files.")
        return suffix

    def add_manual(self, vehicle_id: int, title: str, upload) -> int:
        """Store an uploaded manual and index it in the background."""
        suffix = self.check_manual(upload)
        name = f"{secrets.token_hex(12)}{suffix}"
        with (self.files / name).open("wb") as target:
            shutil.copyfileobj(upload.stream, target)
        title = title.strip() or Path(upload.filename).stem.replace("_", " ")
        manual_id = self.db.run(
            "INSERT INTO manuals (vehicle_id, title, file) VALUES (?, ?, ?)", vehicle_id, title[:150], name
        )
        self._jobs.submit(self._index, manual_id)
        return manual_id

    def delete_manual(self, manual_id: int):
        manual = self.db.one("SELECT * FROM manuals WHERE id = ?", manual_id)
        self.db.run("DELETE FROM manuals WHERE id = ?", manual_id)
        self._changed(manual["vehicle_id"])
        (self.files / manual["file"]).unlink(missing_ok=True)

    def resume(self):
        """Pick up manuals that were still being indexed when the server stopped."""
        for manual in self.db.all("SELECT id FROM manuals WHERE status = 'processing' ORDER BY id"):
            self._jobs.submit(self._index, manual["id"])

    def wait(self):
        """Block until the manuals queued so far are indexed."""
        self._jobs.submit(lambda: None).result()

    def _download(self, url: str, sha256: str, path: Path):
        partial = path.with_suffix(".part")
        digest, size = hashlib.sha256(), 0
        try:
            with (
                httpx.stream("GET", url, follow_redirects=True, timeout=60) as response,
                partial.open("wb") as file,
            ):
                response.raise_for_status()
                for block in response.iter_bytes():
                    size += len(block)
                    if size > MAX_DOWNLOAD:
                        raise ValueError("The download is larger than expected.")
                    digest.update(block)
                    file.write(block)
            if digest.hexdigest() != sha256:
                raise ValueError("The downloaded file is not the expected one, so it was not used.")
            partial.replace(path)
        except httpx.HTTPError as error:
            log.warning("Download failed: %s", error)
            raise ValueError("The download failed. Delete this manual, then upload the file yourself.") from error
        finally:
            partial.unlink(missing_ok=True)

    def _index(self, manual_id: int):
        manual = self.db.one("SELECT * FROM manuals WHERE id = ?", manual_id)
        if manual is None:
            return
        try:
            if manual["attempts"] >= MAX_ATTEMPTS:
                raise ValueError("Indexing kept stopping part-way. Try splitting the manual into smaller files.")
            with self.db.connect() as db:
                db.execute("UPDATE manuals SET attempts = attempts + 1 WHERE id = ?", (manual_id,))
                db.execute("DELETE FROM chunks WHERE manual_id = ?", (manual_id,))
            path = self.files / manual["file"]
            if manual["url"] and not path.exists():
                self._download(manual["url"], manual["sha256"], path)
            pages = read_pages(path)
            blank = sum(not text.strip() for _, text in pages)
            chunks = [(page, chunk) for page, text in pages for chunk in chunk_text(text)]
            if not chunks:
                raise ValueError("No readable text found. If this is a scan, run text recognition (OCR) on it first.")
            for start in range(0, len(chunks), BATCH):
                batch = chunks[start : start + BATCH]
                vectors = self._embedder.encode([text for _, text in batch])
                with self.db.connect() as db:
                    progress = 100 * (start + len(batch)) // len(chunks)
                    updated = db.execute("UPDATE manuals SET progress = ? WHERE id = ?", (progress, manual_id))
                    if not updated.rowcount:
                        return  # deleted while indexing
                    db.executemany(
                        "INSERT INTO chunks (manual_id, page, text, vector) VALUES (?, ?, ?, ?)",
                        [(manual_id, page, t, v.tobytes()) for (page, t), v in zip(batch, vectors, strict=True)],
                    )
            count = len(pages) if manual["file"].endswith(".pdf") else 0
            note = f"{blank} of {count} pages have no readable text and cannot be searched." if count and blank else ""
            self.db.run("UPDATE manuals SET status = 'ready', pages = ?, note = ? WHERE id = ?", count, note, manual_id)
            self._changed(manual["vehicle_id"])
            log.info("Indexed manual %d: %d extracts", manual_id, len(chunks))
        except Exception as error:
            if not isinstance(error, ValueError):
                log.exception("Indexing manual %d failed", manual_id)
            message = str(error) if isinstance(error, ValueError) else "Something went wrong while reading this file."
            self.db.run("UPDATE manuals SET status = 'failed', note = ? WHERE id = ?", message, manual_id)
