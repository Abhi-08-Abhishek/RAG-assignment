"""Page previews, explicit visual indexing and per-document evaluation."""
from uuid import UUID

from fastapi import APIRouter, HTTPException, Response
from sqlalchemy import select

from app.core.config import settings
from app.db.models import Job, Passage, Turn
from app.db.session import DB
from app.guardrails.checks import check
from app.routes.auth import Owner
from app.routes.chat import owned
from app.schemas import Review
from app.services import documents, jobs

router = APIRouter(prefix="/conversations/{key}")


@router.get("/pages/{page}/preview")
def preview(key: UUID, page: int, db: DB, user: Owner):
    chat = owned(db, user.id, key)
    if not chat.active_version or not 1 <= page <= chat.page_count:
        raise HTTPException(404, "Page not found.")
    db.commit()
    image = documents.render_page(key, page, chat.checksum)
    owned(db, user.id, key)
    return Response(image, media_type="image/png",
                    headers={"X-Content-Type-Options": "nosniff"})


@router.post("/pages/{page}/analyze")
def analyze(key: UUID, page: int, db: DB, user: Owner, response: Response):
    chat = owned(db, user.id, key, lock=True)
    if not chat.active_version or not 1 <= page <= chat.page_count:
        raise HTTPException(404, "Page not found.")
    existing = db.scalar(select(Passage).where(Passage.chat == key, Passage.version == chat.active_version,
                                               Passage.page == page, Passage.kind == "visual"))
    if existing:
        return {"description": existing.body}
    if not settings.gemini_api_key:
        raise HTTPException(503, "Image analysis is unavailable.")
    current = db.get(Job, key)
    if not current or current.status == "failed":
        jobs.limit(db, user.id)
    job = jobs.enqueue(db, chat, "visual", page=page)
    db.commit()
    response.status_code = 202
    return {"id": job.id, "status": job.status}


@router.get("/evaluation")
def evaluation(key: UUID, db: DB, user: Owner):
    owned(db, user.id, key)
    rows = db.execute(select(Turn.number, Turn.question, Turn.page, Turn.trace, Turn.review)
                      .where(Turn.chat == key).order_by(Turn.number.desc()).limit(100))
    results = []
    for number, question, page, trace, review in rows:
        trace = trace or {}
        results.append({"number": number, "question": question, "page": page, "review": review,
                        "rankings": trace.get("rankings", {}), "elapsed_ms": trace.get("elapsed_ms"),
                        "route": trace.get("route", "excerpt"), "fallback": trace.get("fallback", False)})
    return results


@router.get("/turns/{number}/evidence")
def evidence(key: UUID, number: int, db: DB, user: Owner):
    owned(db, user.id, key)
    turn = db.get(Turn, (key, number))
    if not turn:
        raise HTTPException(404, "Question not found.")
    trace = turn.trace or {}
    sources = trace.get("sources", [])
    rows = db.scalars(select(Passage).where(
        Passage.chat == key, Passage.id.in_([source["key"] for source in sources])))
    texts = {row.id: row for row in rows}
    excerpts = []
    for item in sources:
        record = texts.get(item["key"])
        body = record.body if record else None
        if body:
            check(body)
        excerpts.append({"page": item["page"], "kind": item["kind"], "body": body,
                         "location": record.provenance if record else None})
    return {"version": trace.get("version"), "image_page": trace.get("image_page"),
            "number": number, "answer": turn.answer, "sources": excerpts,
            "retrieval_ms": trace.get("retrieval_ms"), "attempts": trace.get("attempts", []),
            "expanded": trace.get("expanded", False), "search": trace.get("search", "local"),
            "citations": trace.get("citations", []), "request_id": trace.get("request_id")}


@router.put("/turns/{number}/review")
def review(key: UUID, number: int, data: Review, db: DB, user: Owner):
    chat = owned(db, user.id, key)
    turn = db.get(Turn, (key, number))
    if not turn:
        raise HTTPException(404, "Question not found.")
    if data.expected_page and data.expected_page > chat.page_count:
        raise HTTPException(422, "Choose a page in this document.")
    check(data.note)
    turn.review = data.model_dump()
    db.commit()
    return turn.review
