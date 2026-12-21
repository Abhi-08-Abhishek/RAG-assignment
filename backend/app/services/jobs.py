"""Postgres queue. No locks are held across parser or provider requests."""
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models import Conversation, DocumentVersion, Job, User


def now():
    return datetime.now(timezone.utc)


def limit(db, owner, *, upload=False):
    if not upload:
        db.execute(select(User.id).where(User.id == owner).with_for_update())
    scope = select(Conversation.id).where(Conversation.owner == owner)
    pending = db.scalar(select(func.count()).select_from(Job).where(Job.chat.in_(scope), Job.status != "failed"))
    if pending >= settings.max_jobs:
        raise HTTPException(429, "There are several jobs in progress. Try again shortly.")
    if upload and db.scalar(select(func.count()).select_from(scope.subquery())) >= settings.max_documents:
        raise HTTPException(429, "Your workspace has reached its document limit.")


def enqueue(db, chat, operation, *, upload=None, page=None):
    previous = db.get(Job, chat.id, with_for_update=True)
    if operation == "rebuild":
        versions = db.scalar(select(func.count()).select_from(DocumentVersion).where(DocumentVersion.chat == chat.id))
        if versions >= settings.max_versions:
            raise HTTPException(409, "Version limit reached. Retry a failed version or restore an existing one.")
    if previous and operation != "purge":
        if previous.status != "failed":
            if previous.operation == operation and previous.page == page:
                return previous
            raise HTTPException(409, "This document is already being processed.")
        if operation == "retry":
            if previous.error in ("blocked", "invalid"):
                raise HTTPException(409, "Replace this document before retrying.")
            previous.status = previous.stage = "queued"
            previous.attempts = 0
            previous.error, previous.due = None, now()
            if not chat.active_version or chat.index_state == "failed":
                chat.index_state = "indexing"
            return previous
        if not chat.active_version:
            raise HTTPException(409, "Retry the original upload first.")
    due = now()
    if previous:
        if previous.status == "running":
            due = max(previous.due, due)
        db.delete(previous)
        db.flush()
    if operation in ("upload", "rebuild"):
        version = DocumentVersion(id=uuid4(), chat=chat.id, parser=settings.pdf_parser)
        db.add(version)
        key = version.id
    else:
        key = chat.active_version or chat.id
    job = Job(chat=chat.id, id=uuid4(), operation=operation, version=key, page=page, upload=upload, due=due)
    db.add(job)
    return job


def claim(engine, chat_id=None):
    with Session(engine, expire_on_commit=False) as db, db.begin():
        query = select(Job).where(Job.status.in_(("queued", "running")), Job.due <= now())
        if chat_id:
            query = query.where(Job.chat == chat_id)
        job = db.scalar(query.order_by(Job.due).limit(1).with_for_update(skip_locked=True))
        if job is None:
            return None
        if job.attempts >= settings.max_attempts:
            job.status, job.error, job.lease = "failed", "interrupted", None
            return None
        job.attempts += 1
        job.lease = uuid4()
        job.status = "running"
        job.due = now() + timedelta(seconds=settings.lease_seconds)
        return job


class LostLease(Exception):
    pass


def locked(db, ticket):
    chat = db.get(Conversation, ticket.chat, with_for_update=True)
    task = db.get(Job, ticket.chat, with_for_update=True)
    if (not chat or not task or task.lease != ticket.lease or task.id != ticket.id
            or task.due <= now() or chat.deleted != (task.operation == "purge")):
        raise LostLease
    return chat, task


def touch(engine, ticket, **changes):
    with Session(engine) as db, db.begin():
        stmt = update(Job).where(Job.chat == ticket.chat, Job.lease == ticket.lease,
                                 Job.status == "running", Job.due > now())
        if not db.execute(stmt.values(**changes, due=now()+timedelta(seconds=settings.lease_seconds))).rowcount:
            raise LostLease


def fail(engine, ticket, reason, temporary):
    with Session(engine) as db, db.begin():
        chat, task = locked(db, ticket)
        task.lease, task.error = None, reason
        if temporary and task.attempts < settings.max_attempts:
            from random import uniform
            task.status = "queued"
            task.due = now() + timedelta(seconds=min(120, 3**task.attempts) + uniform(0, 2))
        else:
            task.status = "failed"
            if reason in ("blocked", "invalid"):
                task.upload = None
            if not chat.active_version or (task.version == chat.active_version and chat.index_state != "ready"):
                chat.index_state = "failed"


def publish(chat, version):
    if not version or version.chat != chat.id or chat.deleted:
        raise LostLease
    chat.active_version = version.id
    chat.index_state = "ready" if version.indexed else "local"
    chat.page_count, chat.image_count, chat.chunk_count = version.page_count, version.image_count, version.chunks
    version.published = version.published or now()
