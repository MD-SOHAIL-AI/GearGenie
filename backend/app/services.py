"""Adding manuals to the library."""
import hashlib
import logging
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from sqlalchemy import delete, select

from .config import get_settings
from .db import Chunk, Manual, session
from .ingest import parse_pdf

log = logging.getLogger("geargenie.ingest")
_worker = ThreadPoolExecutor(max_workers=1)  # one manual at a time keeps memory low
progress: dict[int, str] = {}


def store_pdf(data: bytes) -> tuple[Path, str]:
    """Save under the content hash, never under the uploaded file name."""
    digest = hashlib.sha256(data).hexdigest()
    folder = get_settings().data_dir / "uploads"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{digest}.pdf"
    path.write_bytes(data)
    return path, digest


def process_manual(manual_id: int, retriever) -> None:
    with session() as db:
        manual = db.get(Manual, manual_id)
        if manual is None:
            return
        try:
            progress[manual_id] = "Reading pages"
            chunks, pages = parse_pdf(
                manual.path, lambda n, total: progress.update({manual_id: f"Reading page {n} of {total}"}))
            retriever.delete_manual(manual_id)
            db.execute(delete(Chunk).where(Chunk.manual_id == manual_id))
            rows = [Chunk(manual_id=manual_id, machine_id=manual.machine_id, page=c.page, section=c.section,
                          kind=c.kind, text=c.text, codes=" ".join(c.codes)[:200], has_figure=c.has_figure)
                    for c in chunks]
            db.add_all(rows)
            db.commit()
            retriever.index_chunks(
                rows, lambda n, total: progress.update({manual_id: f"Indexing {n} of {total} passages"}))
            manual.pages, manual.status, manual.error = pages, "ready", ""
            db.commit()
        except Exception as error:
            log.exception("Manual %s failed", manual_id)
            db.rollback()
            manual = db.get(Manual, manual_id)
            if manual:
                manual.status = "failed"
                manual.error = str(error) if isinstance(error, ValueError) else "Could not process this PDF."
                db.commit()
        finally:
            progress.pop(manual_id, None)


def queue_manual(manual_id: int, retriever) -> None:
    _worker.submit(process_manual, manual_id, retriever)


def resume_unfinished(retriever) -> None:
    with session() as db:
        for manual_id in db.scalars(select(Manual.id).where(Manual.status == "processing")):
            queue_manual(manual_id, retriever)
