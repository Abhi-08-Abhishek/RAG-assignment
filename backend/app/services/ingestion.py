"""Run one leased operation. Each SQL transaction is shorter than a provider call."""
import hashlib
import logging
import threading
from time import perf_counter
from itertools import batched

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models import DocumentVersion, Job, Passage
from app.db.session import engine
from app.guardrails.checks import check
from app.services import documents, jobs, llm_gateway, vector_store

log = logging.getLogger(__name__)


def stage(ticket, parser, expected):
    jobs.touch(engine, ticket, stage="screening")
    with Session(engine) as db:
        data = db.scalar(select(Job.upload).where(Job.lease == ticket.lease, Job.chat == ticket.chat))
    if data is None:
        data = documents.original(ticket.chat)
    digest = hashlib.sha256(data).hexdigest()
    if expected and digest != expected:
        raise HTTPException(422, "Checksum mismatch.")
    documents.scan(data)
    jobs.touch(engine, ticket, stage="parsing")
    rows, images, count = documents.parse(data, parser)
    chunks = list(documents.chunks(rows))
    if len(chunks) > 5000:
        raise HTTPException(422, "Document contains too many passages.")
    jobs.touch(engine, ticket, stage="storing")
    if ticket.operation == "upload":
        documents.put(f"uploads/{ticket.chat.hex}.pdf", data)
        if hashlib.sha256(documents.original(ticket.chat)).hexdigest() != digest:
            raise IOError("Storage verification failed")
    for suffix, image in images.items():
        jobs.touch(engine, ticket)
        documents.put(f"extracted_images/{ticket.chat.hex}-{ticket.version.hex}-{suffix}", image)
    with Session(engine) as db, db.begin():
        chat, task = jobs.locked(db, ticket)
        version = db.get(DocumentVersion, ticket.version)
        task.upload = None
        chat.checksum = digest
        version.chunks, version.page_count, version.image_count = len(chunks), count, len(images)
        for i, (page, kind, body, meta) in enumerate(chunks):
            db.add(Passage(id=f"{chat.id.hex}-{version.id.hex}-{i:05d}", version=version.id,
                           chat=chat.id, page=page, kind=kind, body=body, provenance=meta))
        if not chat.active_version:
            # A first upload may use screened local text while vectors are being built.
            jobs.publish(chat, version)
            if settings.semantic and chunks:
                chat.index_state = "indexing"


def describe(ticket, checksum):
    identity = f"{ticket.chat.hex}-{ticket.version.hex}-{ticket.page}-visual"
    with Session(engine) as db:
        if db.get(Passage, identity):
            return identity
    jobs.touch(engine, ticket, stage="analyzing")
    image = documents.render_page(ticket.chat, ticket.page, checksum)
    jobs.touch(engine, ticket)
    text = llm_gateway.describe(image, ticket.page)
    with Session(engine) as db, db.begin():
        chat, task = jobs.locked(db, ticket)
        if chat.active_version != ticket.version:
            raise jobs.LostLease
        db.add(Passage(id=identity, version=ticket.version, chat=chat.id, page=task.page,
                       kind="visual", body=text, provenance={"model": settings.gemini_vision_model}))
        version = db.get(DocumentVersion, task.version)
        version.chunks += 1
        chat.chunk_count = version.chunks
    return identity


def purge(ticket, owner):
    jobs.touch(engine, ticket, stage="deleting")
    with Session(engine) as db:
        targets = db.execute(select(Passage.id, Passage.version).join(
            DocumentVersion, Passage.version == DocumentVersion.id).where(
            Passage.chat == ticket.chat, (DocumentVersion.indexed | DocumentVersion.embedding.is_not(None))
        )).all()
    if targets and not settings.semantic:
        raise RuntimeError("Restore Pinecone before cleanup")
    for legacy in (True, False):
        ids = [key for key, version in targets if (version == ticket.chat) == legacy]
        if ids:
            vector_store.remove_document(owner, ids, legacy)
    documents.remove_files(ticket.chat)
    with Session(engine) as db, db.begin():
        chat, _ = jobs.locked(db, ticket)
        db.delete(chat)


def execute(ticket):
    with Session(engine) as db, db.begin():
        chat, task = jobs.locked(db, ticket)
        owner, checksum = chat.owner, chat.checksum
        if task.operation != "purge":
            version = db.get(DocumentVersion, task.version)
            parser, parsed = version.parser, bool(version.page_count)
    if ticket.operation == "purge":
        return purge(ticket, owner)
    if not parsed and ticket.operation in ("upload", "rebuild"):
        stage(ticket, parser, checksum)
    single = describe(ticket, checksum) if ticket.operation == "visual" else None
    with Session(engine) as db, db.begin():
        chat, task = jobs.locked(db, ticket)
        version = db.get(DocumentVersion, ticket.version)
        if not settings.semantic or not version.chunks:
            if ticket.operation == "rebuild" and chat.index_state == "ready":
                raise RuntimeError("Candidate lacks a verified index")
            if not version.indexed:
                jobs.publish(chat, version)
            db.delete(task)
            return
        profile = f"{settings.pinecone_embed_model}/{settings.pinecone_dimension}"
        if version.embedding and version.embedding != profile:
            raise HTTPException(409, "Rebuild with the current embedding profile.")
        version.embedding = profile
        query = select(Passage).where(Passage.chat == chat.id, Passage.version == version.id)
        partial = single and version.indexed
        if partial:
            query = query.where(Passage.id == single)
        chunks = {p.id: (p.body, p.page) for p in db.scalars(query.order_by(Passage.id))}
        if len(chunks) != (1 if partial else version.chunks):
            raise RuntimeError("Incomplete SQL evidence")
        task.total = len(chunks)
        completed = task.completed

    keys = list(chunks)
    for batch in batched(keys[completed:], 32):
        jobs.touch(engine, ticket, stage="embedding")
        for item in batch:
            check(chunks[item][0])
        jobs.touch(engine, ticket)
        vector_store.write_document(owner, ticket.chat, {k: chunks[k] for k in batch}, ticket.version)
        completed += len(batch)
        jobs.touch(engine, ticket, completed=completed)
    jobs.touch(engine, ticket, stage="verifying")
    vector_store.verify_document(owner, ticket.chat, ticket.version, keys)
    with Session(engine) as db, db.begin():
        chat, task = jobs.locked(db, ticket)
        version = db.get(DocumentVersion, task.version)
        version.indexed = True
        jobs.publish(chat, version)
        db.delete(task)


def heartbeat(ticket, stop):
    while not stop.wait(settings.lease_seconds / 3):
        try:
            jobs.touch(engine, ticket)
        except Exception:
            return


def run_one(chat_id=None):
    started = perf_counter()
    ticket = jobs.claim(engine, chat_id)
    if not ticket:
        return False
    stop = threading.Event()
    pulse = threading.Thread(target=heartbeat, args=(ticket, stop), daemon=True)
    pulse.start()
    try:
        execute(ticket)
        log.info("job=%s operation=%s result=done elapsed_ms=%d", ticket.id, ticket.operation,
                 round((perf_counter()-started)*1000))
    except jobs.LostLease:
        log.info("job=%s result=cancelled", ticket.id)
    except Exception as exc:
        reason, retry = "unavailable", True
        if isinstance(exc, HTTPException):
            if exc.status_code < 500:
                reason = "blocked" if "policy" in exc.detail or "screening" in exc.detail else "invalid"
                retry = False
        elif isinstance(exc, llm_gateway.ProviderError):
            reason, retry = exc.reason, exc.reason == "temporary"
        elif getattr(exc, "status", 0) in (400, 401, 403, 404):
            reason, retry = "configuration", False
        log.warning("job=%s operation=%s attempt=%s error=%s", ticket.id, ticket.operation, ticket.attempts,
                    type(exc).__name__)
        try:
            jobs.fail(engine, ticket, reason, retry)
        except jobs.LostLease:
            pass
    finally:
        stop.set()
        pulse.join(timeout=2)
    return True
