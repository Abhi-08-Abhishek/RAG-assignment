import hashlib
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Header, File, HTTPException, UploadFile
from sqlalchemy import select

from app.core.config import settings
from app.db.models import Conversation, DocumentVersion, Job, Passage, Turn, User
from app.db.session import DB
from app.guardrails.checks import check
from app.routes.auth import Owner
from app.schemas import Question
from app.services import answers, documents, jobs, memory

router = APIRouter()


def owned(db, owner, key, *, lock=False):
    stmt = select(Conversation).where(Conversation.id == key, Conversation.owner == owner, ~Conversation.deleted)
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    chat = db.scalar(stmt)
    if not chat:
        raise HTTPException(404, "Conversation not found.")
    return chat


@router.get("/workspace")
def workspace(db: DB, user: Owner):
    chats = db.scalars(select(Conversation).where(
        Conversation.owner == user.id, ~Conversation.deleted
    ).order_by(Conversation.updated.desc()).limit(100))
    return {"username": user.username, "window": settings.window_turns,
            "chats": [{"id": c.id, "title": c.title, "count": c.count} for c in chats]}


@router.post("/conversations", status_code=201)
def upload(db: DB, user: Owner, file: Annotated[UploadFile, File()],
           idempotency_key: Annotated[UUID | None, Header()] = None):
    title = memory.compact((file.filename or "Document").replace(chr(0), ""), 90)
    data = file.file.read(documents.MAX_BYTES + 1)
    if len(data) > documents.MAX_BYTES:
        raise HTTPException(413, "Choose a PDF under 10 MB.")
    if not data.startswith(b"%PDF-"):
        raise HTTPException(422, "Choose a valid PDF.")
    digest = hashlib.sha256(data).hexdigest()
    # Serialize receipt deduplication and workspace quota checks for this owner.
    db.execute(select(User.id).where(User.id == user.id).with_for_update())
    if idempotency_key:
        previous = db.scalar(select(Conversation).where(
            Conversation.owner == user.id, Conversation.upload_key == idempotency_key))
        if previous:
            if previous.deleted or digest != previous.checksum:
                raise HTTPException(409, "Upload key already used.")
            return {"id": previous.id, **index_info(db, previous)}
    jobs.limit(db, user.id, upload=True)
    chat = Conversation(id=uuid4(), owner=user.id, title=title, upload_key=idempotency_key,
                        checksum=digest, index_state="indexing")
    db.add(chat)
    db.flush()
    jobs.enqueue(db, chat, "upload", upload=data)
    db.flush()
    receipt = {"id": chat.id, **index_info(db, chat)}
    db.commit()
    return receipt


def index_info(db, chat):
    job = db.get(Job, chat.id)
    progress = None
    if job:
        progress = {"id": job.id, "operation": job.operation, "stage": job.stage,
                    "status": job.status, "attempt": job.attempts, "page": job.page,
                    "completed": job.completed, "total": job.total, "error": job.error}
    return {"index_state": chat.index_state, "chunk_count": chat.chunk_count, "job": progress,
            "image_count": chat.image_count, "configured": settings.semantic,
            "active_version": chat.active_version}


@router.get("/conversations/{key}/index")
def status(key: UUID, db: DB, user: Owner):
    return index_info(db, owned(db, user.id, key))


def has_passages(db, chat):
    return chat.chunk_count > 0 or db.scalar(select(Passage.id).where(
        Passage.chat == chat.id, Passage.version == chat.active_version).limit(1)) is not None


@router.post("/conversations/{key}/index", status_code=202)
def retry_index(key: UUID, db: DB, user: Owner, rebuild: bool = False):
    chat = owned(db, user.id, key, lock=True)
    previous = db.get(Job, key, with_for_update=True)
    if previous and previous.status != "failed":
        return index_info(db, chat)
    jobs.limit(db, user.id)
    if rebuild and chat.active_version:
        jobs.enqueue(db, chat, "rebuild")
    elif previous:
        jobs.enqueue(db, chat, "retry")
    elif not has_passages(db, chat):
        raise HTTPException(409, "Analyze a PDF page before indexing this scan.")
    elif not settings.semantic:
        raise HTTPException(503, "Configure Pinecone before indexing.")
    elif chat.index_state != "ready":
        jobs.enqueue(db, chat, "index")
    db.commit()
    return index_info(db, chat)


@router.get("/conversations/{key}/versions")
def versions(key: UUID, db: DB, user: Owner):
    chat = owned(db, user.id, key)
    items = db.scalars(select(DocumentVersion).where(DocumentVersion.chat == key,
        DocumentVersion.published.is_not(None)).order_by(DocumentVersion.published.desc()))
    return [{"id": v.id, "parser": v.parser, "published": v.published, "active": v.id == chat.active_version}
            for v in items]


@router.post("/conversations/{key}/versions/{version}/restore")
def restore(key: UUID, version: UUID, db: DB, user: Owner):
    chat = owned(db, user.id, key, lock=True)
    candidate = db.get(DocumentVersion, version)
    if not candidate or candidate.chat != chat.id or not candidate.published:
        raise HTTPException(404, "Published version not found.")
    job = db.get(Job, key, with_for_update=True)
    if job and job.status != "failed":
        raise HTTPException(409, "Wait until processing finishes.")
    if job:
        db.delete(job)
    jobs.publish(chat, candidate)
    db.commit()
    return index_info(db, chat)


@router.get("/conversations/{key}")
def history(key: UUID, db: DB, user: Owner):
    chat = owned(db, user.id, key)
    turns = db.scalars(select(Turn).where(Turn.chat == key).order_by(Turn.number.desc()).limit(100))
    history_rows = []
    for turn in turns:
        trace = turn.trace or {}
        history_rows.append({"number": turn.number, "question": turn.question, "answer": turn.answer,
                             "page": turn.page, "route": trace.get("route", "excerpt"),
                             "citations": trace.get("citations", []), "fallback": trace.get("fallback", False),
                             "unverified": trace.get("unverified", False),
                             "text_unavailable": trace.get("text_unavailable", False)})
    visuals = db.scalars(select(Passage.page).where(Passage.chat == key, Passage.version == chat.active_version, Passage.kind == "visual"))
    return {"id": key, "title": chat.title, "count": chat.count, "summary": memory.digest(db, chat),
            "page_count": chat.page_count, "visual_pages": list(visuals), "has_passages": has_passages(db, chat),
            "vision_enabled": bool(settings.gemini_api_key), "text_enabled": bool(settings.groq_api_key),
            **index_info(db, chat), "turns": history_rows[::-1]}


@router.post("/conversations/{key}/ask")
def ask(key: UUID, data: Question, db: DB, user: Owner):
    chat = owned(db, user.id, key)
    if not chat.active_version:
        raise HTTPException(409, "Wait for the document to finish processing.")
    version = chat.active_version
    check(data.question)
    ctx = memory.context(db, chat, data.question)
    previous = chat.count
    if data.image_page and data.image_page > chat.page_count:
        raise HTTPException(422, "Choose a page in this PDF.")
    answer, page, trace = answers.answer(db, chat, ctx, data.image_page)
    chat = owned(db, user.id, key, lock=True)
    if chat.count != previous or chat.active_version != version:
        raise HTTPException(409, "This conversation changed. Reload before asking again.")
    memory.remember_turn(db, chat, data.question, answer, page, trace)
    db.commit()
    return {"answer": answer, "page": page, "number": chat.count, "search": trace["search"],
            "route": trace["route"], "citations": trace["citations"], "fallback": trace["fallback"],
            "used_turns": [turn.number for turn in ctx.window],
            "recall_status": ctx.recall_status, "matches": ctx.memories}


@router.delete("/conversations/{key}")
def delete_chat(key: UUID, db: DB, user: Owner):
    chat = owned(db, user.id, key, lock=True)
    chat.deleted = True
    jobs.enqueue(db, chat, "purge")
    db.commit()
    return {"deleted": True}
