"""Local operator commands, run from the backend directory using python -m app.manage."""
import argparse
from getpass import getpass
from hashlib import sha256
from uuid import UUID

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models import Conversation, DocumentVersion, Job, Passage, User
from app.db.session import engine


def provision(db):
    from app.routes.auth import Account, hasher
    name = input("Username: ").strip().lower()
    password = getpass("Password: ")
    if password != getpass("Repeat password: "):
        raise SystemExit("Passwords differ.")
    try:
        account = Account(username=name, password=password)
    except ValueError:
        raise SystemExit("Invalid username or password length.") from None
    if db.scalar(select(User.id).where(User.username == name)):
        raise SystemExit("Account already exists.")
    db.add(User(username=account.username, password_hash=hasher.hash(password)))
    db.commit()
    print("Account created.")


def status(db, health):
    rows = db.execute(select(Job.status, Job.operation, func.count(), func.min(Job.due))
                      .group_by(Job.status, Job.operation)).all()
    for state, op, count, due in rows:
        print(state, op, count, "earliest due", due)
    if health and db.scalar(text("SELECT EXISTS (SELECT 1 FROM ingestion_jobs WHERE "
                                 "(status <> 'failed' AND due < now() - interval '5 minutes') "
                                 "OR (status='failed' AND operation='purge'))")):
        raise SystemExit("Queue needs attention.")


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("action", choices=["create-user","status","health","retry-cleanup","copy-original","verify"])
    cli.add_argument("chat", type=UUID, nargs="?")
    args = cli.parse_args()
    with Session(engine, expire_on_commit=False) as db:
        if args.action == "create-user":
            return provision(db)
        if args.action in ("health","status"):
            return status(db, args.action == "health")
        if not args.chat:
            cli.error("Supply the conversation UUID.")
        from app.services import documents, jobs, vector_store
        chat = db.get(Conversation, args.chat, with_for_update=True)
        if chat is None:
            raise SystemExit("Unknown document.")
        if args.action == "retry-cleanup":
            task = db.get(Job, args.chat, with_for_update=True)
            if not (chat.deleted and task and task.operation == "purge" and task.status == "failed"):
                raise SystemExit("No failed cleanup for this document.")
            task.status, task.attempts, task.due, task.error = "queued", 0, jobs.now(), None
            db.commit()
            return
        if chat.deleted or not chat.active_version:
            raise SystemExit("No published document.")
        version = db.get(DocumentVersion, chat.active_version)
        ids = list(db.scalars(select(Passage.id).where(Passage.chat == chat.id, Passage.version == version.id)))
        db.commit()
        if args.action == "copy-original":
            if not settings.s3_bucket:
                raise SystemExit("Configure private S3 storage before copying.")
            name = f"uploads/{chat.id.hex}.pdf"
            data = (documents.STORAGE / name).read_bytes()
            if chat.checksum and sha256(data).hexdigest() != chat.checksum:
                raise SystemExit("Local checksum mismatch.")
            documents.scan(data)
            documents.put(name, data)
            if sha256(documents.original(chat.id)).digest() != sha256(data).digest():
                raise SystemExit("Copy verification failed.")
            print("Verified private copy. Local original retained.")
            return
        digest = sha256(documents.original(chat.id)).hexdigest()
        if (chat.checksum and digest != chat.checksum) or len(ids) != version.chunks:
            raise SystemExit("Original or evidence count mismatch.")
        if version.indexed and ids:
            vector_store.verify_document(chat.owner, chat.id, version.id, ids)
        print("Retrieved original and verified evidence count",len(ids))


if __name__ == "__main__":
    main()
