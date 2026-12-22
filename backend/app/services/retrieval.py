"""Rank only stored, authorized passages. Keep each ranking so reviews are reproducible."""
import logging
import re
from dataclasses import dataclass
from time import perf_counter

from sqlalchemy import func, literal_column, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models import Conversation, Passage
from app.guardrails.checks import check
from app.services import vector_store
from app.services.memory import Context

log = logging.getLogger(__name__)
LIMIT = 10
STOP = set("the this that from about what which how when why does did can was are were and for with have "
           "tell more please could would who there these those their has its they them you me here".split())
VISUAL = re.compile(r"\b(chart|diagram|graph|figure|photo|image|illustration|picture|depict\w*)\b", re.I)


@dataclass
class Retrieval:
    passages: list[Passage]
    trace: dict
    visual: bool


def terms(text):
    return [w for w in re.findall(r"[^\W_]+", text.lower()) if w not in STOP and (len(w) > 2 or w.isdigit())]


def rewrite(ctx: Context):
    question = ctx.question
    if not terms(question) or re.search(r"\b(it|that|they|those|its|them|more)\b", question, re.I):
        topic = next((turn.question for turn in reversed(ctx.window) if terms(turn.question)), "")
        if not topic and ctx.summary:
            topic = ctx.summary.splitlines()[-1][:140]
        if not topic and ctx.memories:
            topic = ctx.memories[0][:140]
        if topic:
            question = question + " " + topic[:240]
    return question


def lexical(db: Session, chat, words):
    if not words:
        return []
    # Only Unicode letters and digits make it into the bound tsquery parameter.
    query = func.to_tsquery(literal_column("'english'::regconfig"), " | ".join(dict.fromkeys(words[:40])))
    rank = func.ts_rank_cd(Passage.search, query, 32)
    stmt = select(Passage.id).where(Passage.chat == chat.id, Passage.version == chat.active_version, Passage.search.op("@@")(query))
    return list(db.scalars(stmt.order_by(rank.desc(), Passage.page, Passage.id).limit(LIMIT)))


def fusion(*lists):
    scores = {}
    for ranking in lists:
        for rank, key in enumerate(ranking, 1):
            scores[key] = scores.get(key, 0) + 1 / (60 + rank)
    return scores


def retrieve(db: Session, chat: Conversation, ctx: Context, image_page: int | None = None):
    started = perf_counter()
    query = rewrite(ctx)
    # The API screened the original question before memory lookup.
    if query != ctx.question:
        check(query)
    words = terms(query)
    visual = bool(image_page or VISUAL.search(ctx.question))
    keywords = lexical(db, chat, words)
    db.commit()
    hits = {}
    mode = "local"
    if settings.semantic and chat.index_state == "ready":
        try:
            hits = vector_store.search_document(chat.owner, chat.id, query, chat.active_version)
            mode = "hybrid"
        except Exception as error:
            log.warning("Vector lookup failed (%s)", type(error).__name__)
            mode = "fallback"

    dense = sorted(hits, key=hits.get, reverse=True)[:LIMIT]
    selected = []
    if image_page:
        selected = list(db.scalars(select(Passage.id).where(
            Passage.chat == chat.id, Passage.version == chat.active_version, Passage.page == image_page
        ).order_by(Passage.kind.desc(), Passage.id).limit(5)))
    ids = set(dense + keywords + selected)
    rows = db.scalars(select(Passage).where(Passage.chat == chat.id, Passage.version == chat.active_version, Passage.id.in_(ids)))
    by_id = {p.id: p for p in rows if p.kind != "visual" or (visual and (not image_page or p.page == image_page))}
    dense = [key for key in dense if key in by_id]
    keywords = [key for key in keywords if key in by_id]
    scores = fusion(keywords, dense)
    for key in selected:
        if key in by_id:
            scores.setdefault(key, 0)
    fused = sorted(scores, key=scores.get, reverse=True)
    requested = set(words)
    pairs = set(zip(words, words[1:]))
    context = set(terms(" ".join(ctx.memories) + " " + ctx.summary))
    identifiers = set(re.findall(r"\b[\w]+[-/][\w-]+\b", query.casefold()))

    def rank(key):
        row = by_id[key]
        tokens = terms(row.body)
        distinct = set(tokens)
        coverage = len(requested & distinct) / max(1, len(requested))
        proximity = len(pairs.intersection(zip(tokens, tokens[1:]))) / max(1, len(pairs))
        exact = sum(code in row.body.casefold() for code in identifiers)
        relevance = 20 * scores[key] + coverage + 0.3 * proximity + exact
        if row.page == image_page:
            relevance += 3
        if row.kind == "visual":
            relevance += 0.35
        return bool(image_page and row.page == image_page and row.kind == "visual"), relevance, len(context & distinct)

    ordered = sorted(fused, key=rank, reverse=True)
    passages = [by_id[key] for key in ordered[:5]]
    if visual:
        chosen = next((p for p in passages if p.kind == "visual"), None)
        if chosen:
            passages = [p for p in passages if p.kind != "visual" or p.id == chosen.id]
    db.commit()
    for passage in passages:
        check(passage.body)
    rankings = {"keyword": keywords, "semantic": dense, "combined": fused, "reranked": [p.id for p in passages]}
    trace = {
        "version": str(chat.active_version), "search": mode, "expanded": query != ctx.question,
        "rankings": {name: [by_id[key].page for key in keys[:5]] for name, keys in rankings.items()},
        "sources": [{"key": p.id, "page": p.page, "kind": p.kind} for p in passages],
        "retrieval_ms": round((perf_counter() - started) * 1000),
        "attempts": [], "fallback": False,
    }
    return Retrieval(passages, trace, visual)
