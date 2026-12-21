"""Only complete turns enter history. Cross-chat memories require an explicit save."""
from dataclasses import dataclass
import logging
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.guardrails.checks import check
from app.db.models import Conversation, Memory, Turn
from app.services import vector_store

log = logging.getLogger(__name__)
MAX_MATCHES = 3
SUMMARY_LINES = 8


def compact(text: str, size: int):
    text = " ".join(text.split())
    return text if len(text) <= size else text[:size - 1].rstrip() + "…"


def recent(db: Session, chat: Conversation):
    return list(db.scalars(select(Turn).where(
        Turn.chat == chat.id, Turn.number > chat.count - settings.window_turns
    ).order_by(Turn.number)))


def digest(db: Session, chat: Conversation):
    end = chat.count - settings.window_turns
    if end <= 0:
        return ""
    # Rebuild only the bounded slice when the window changes or a new turn retires.
    if chat.summary and chat.summary.splitlines()[-1].startswith(f"#{end} "):
        return chat.summary
    rows = db.scalars(select(Turn).where(
        Turn.chat == chat.id, Turn.number.between(max(1, end - SUMMARY_LINES + 1), end)
    ).order_by(Turn.number))
    lines = []
    for old in rows:
        line = f"#{old.number} {compact(old.question, 100)}"
        if old.page:
            line += f" → p. {old.page} · {compact(old.answer, 110)}"
        lines.append(line)
    return "\n".join(lines)


def remember_turn(db: Session, chat: Conversation, question: str, answer: str, page: int | None, trace: dict | None = None):
    # The caller locks the conversation before advancing its sequence number.
    chat.count += 1
    chat.summary = digest(db, chat)
    db.add(Turn(chat=chat.id, number=chat.count, question=question, answer=answer, page=page, trace=trace))


def sync(db: Session, owner: UUID, key: UUID):
    """A forgotten ID is excluded locally even when the remote delete needs a retry."""
    row = db.scalar(select(Memory).where(Memory.id == key, Memory.owner == owner).with_for_update())
    if not row:
        return
    try:
        if row.forgotten:
            vector_store.remove(owner, key)
            db.delete(row)
        elif not row.indexed:
            check(row.text)
            vector_store.save(owner, key, row.text)
            row.indexed = True
    except Exception as exc:
        log.warning("Memory sync failed (%s)", type(exc).__name__)
        db.rollback()
        return
    db.commit()


def recall(db: Session, owner: UUID, question: str):
    if not settings.semantic:
        return [], "unconfigured"
    available = db.scalar(select(Memory.id).where(
        Memory.owner == owner, Memory.indexed, ~Memory.forgotten
    ).limit(1))
    if not available:
        return [], "empty"
    try:
        ids = list(dict.fromkeys(vector_store.search(owner, question)))
    except Exception as exc:
        log.warning("Semantic recall unavailable (%s)", type(exc).__name__)
        return [], "unavailable"
    if not ids:
        return [], "searched"
    # IDs and scores from the index are hints. Only live rows owned by this user are eligible.
    rows = db.scalars(select(Memory).where(
        Memory.owner == owner, Memory.id.in_(ids), Memory.indexed, ~Memory.forgotten
    ).execution_options(populate_existing=True))
    allowed = {m.id: m.text for m in rows}
    matches = [allowed[key] for key in ids if key in allowed][:MAX_MATCHES]
    for match in matches:
        check(match)
    return matches, "searched"


@dataclass
class Context:
    question: str
    window: list[Turn]
    summary: str
    memories: list[str]
    recall_status: str


def context(db: Session, chat: Conversation, question: str) -> Context:
    matches, status = recall(db, chat.owner, question)
    return Context(question, recent(db, chat), digest(db, chat), matches, status)
