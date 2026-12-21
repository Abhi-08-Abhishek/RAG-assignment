from uuid import UUID

from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from app.core.config import settings
from app.guardrails.checks import check
from app.db.models import Memory
from app.db.session import DB
from app.routes.auth import Owner
from app.schemas import Note, Question
from app.services import memory

router = APIRouter(prefix="/memories")


@router.get("")
def saved(db: DB, user: Owner):
    rows = list(db.scalars(select(Memory).where(Memory.owner == user.id).order_by(Memory.created.desc())))
    return {
        "semantic": settings.semantic,
        "pending_deletes": sum(row.forgotten for row in rows),
        "items": [{"id": row.id, "text": row.text, "indexed": row.indexed} for row in rows if not row.forgotten],
    }


@router.post("", status_code=201)
def save(note: Note, db: DB, user: Owner):
    check(note.text)
    row = Memory(owner=user.id, text=note.text)
    db.add(row)
    db.commit()
    if settings.semantic:
        memory.sync(db, user.id, row.id)
    return saved(db, user)


@router.post("/search")
def search(data: Question, db: DB, user: Owner):
    check(data.question)
    matches, status = memory.recall(db, user.id, data.question)
    return {"matches": matches, "status": status}


@router.post("/sync")
def retry(db: DB, user: Owner):
    if not settings.semantic:
        raise HTTPException(503, "Pinecone is not configured.")
    ids = list(db.scalars(select(Memory.id).where(
        Memory.owner == user.id, Memory.forgotten | ~Memory.indexed
    ).order_by(Memory.forgotten.desc(), Memory.created).limit(10)))
    for key in ids:
        memory.sync(db, user.id, key)
    return saved(db, user)


@router.delete("/{key}")
def forget(key: UUID, db: DB, user: Owner):
    row = db.scalar(select(Memory).where(
        Memory.owner == user.id, Memory.id == key, ~Memory.forgotten
    ).with_for_update())
    if not row:
        raise HTTPException(404, "Memory not found.")
    if settings.semantic or row.indexed:
        row.forgotten = True
        row.text = ""
    else:
        db.delete(row)
    db.commit()
    if settings.semantic:
        memory.sync(db, user.id, key)
    return saved(db, user)
