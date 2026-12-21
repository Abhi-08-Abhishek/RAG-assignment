"""Cite stored evidence and keep provider failures separate from policy decisions."""
import re
from decimal import Decimal
from time import perf_counter
from uuid import uuid4

from fastapi import HTTPException

from app.core.config import settings
from app.guardrails.checks import check
from app.services import documents, llm_gateway as gateway, retrieval

NO_EVIDENCE = "I couldn’t verify that from this PDF. Try a more specific question or select a page."
NO_VISUAL = "I couldn’t verify the image. Open the page to review it or ask about the printed text."


def compact(value):
    return " ".join(value.split())


def lines(text):
    return re.split(r"(?<=[.!?])\s+", compact(text))


def numbers(value):
    return set(re.findall(r"(?<!\w)-?\d+(?:\.\d+)?", value.replace(",", "")))


def units(value):
    text = value.lower().replace("%", " percent ")
    return set(re.findall(r"(?<![a-z])(?:kg|lb|lbs|ft|m|km|nm|kt|knots?|mph|hours?|minutes?|gal|liters?|percent)\b", text))


def validate(reply, sources, has_image):
    """Only quote IDs supplied to this request. Calculate changes from cited printed numbers."""
    if not reply.answer.strip() or not reply.citations:
        return None
    if re.search(r"https?://|www\.|<[^>]+>", reply.answer, re.I):
        return None
    citations = []
    printed = set()
    for citation in reply.citations:
        if citation.id > len(sources):
            return None
        source = sources[citation.id - 1]
        content = lines(source.body)
        if citation.line > len(content):
            return None
        quote = source.body if source.kind == "table" else content[citation.line - 1]
        if source.kind != "visual":
            if source.kind == "table" and (source.provenance or {}).get("first_row"):
                printed.update(numbers(" ".join(source.provenance["cells"])))
            else:
                printed.update(numbers(quote))
        elif not has_image:
            return None
        citations.append({"id": citation.id, "page": source.page, "quote": quote})
    answer = reply.answer.strip()
    values = numbers(answer)
    if values - printed:
        return None
    if values or any(sources[c.id - 1].kind == "table" for c in reply.citations):
        cited = " ".join(c["quote"] for c in citations)
        if units(answer) - units(cited):
            return None
    calc = reply.calculation
    if calc:
        if {calc.start, calc.end} - printed:
            return None
        start, end = Decimal(calc.start), Decimal(calc.end)
        diff = end - start
        change = "decrease" if diff < 0 else "increase"
        if not diff:
            answer += " The value stayed the same."
        else:
            percent = f" ({abs(diff / start) * 100:.1f}%)" if start else ""
            answer += f" That is a {change} of {abs(diff):f}{percent}."
    check(answer, output=True)
    return answer, citations


def provider_error(reason, request_id):
    if reason == "refused":
        return HTTPException(422, "The provider declined this request. No other model was called.")
    if reason in ("configuration", "unconfigured"):
        return HTTPException(503, f"Check the provider key and model settings. Request {request_id}.")
    return HTTPException(503, f"Couldn’t complete the model request. Try again. Request {request_id}.")


def answer(db, chat, ctx, image_page=None):
    start = perf_counter()
    result = retrieval.retrieve(db, chat, ctx, image_page)
    trace = result.trace
    trace["request_id"] = uuid4().hex[:12]
    sources = result.passages

    def finish(text, route, citations=None):
        check(text, output=True)
        refs = citations or []
        trace.update(route=route, citations=refs, elapsed_ms=round((perf_counter() - start) * 1000))
        return text, refs[0]["page"] if refs else None, trace

    db.commit()  # Release the read transaction while waiting on providers.
    approved = next((p.page for p in sources if p.kind == "visual"), None)
    if image_page and image_page != approved:
        raise HTTPException(409, "Review and analyze the page before attaching it.")
    if not sources:
        return finish(NO_VISUAL if result.visual else NO_EVIDENCE, "insufficient")

    image = None
    if approved and settings.gemini_api_key:
        try:
            image = documents.render_page(chat.id, approved, chat.checksum)
            trace["image_page"] = approved
        except HTTPException as error:
            if error.status_code != 404:
                raise
            trace["image_missing"] = True

    history = [turn.question for turn in ctx.window] if trace["expanded"] else []
    for item in history:
        check(item)

    def ask(items, picture=None):
        payload = [{"id": i, "page": p.page, "kind": p.kind,
                    "lines": dict(enumerate(lines(p.body), 1))} for i, p in enumerate(items, 1)]
        return gateway.generate(ctx.question, history, payload, trace["attempts"], picture)

    if image:
        try:
            reply = ask(sources, image)
        except gateway.ProviderError as error:
            if error.reason != "temporary":
                raise provider_error(error.reason, trace["request_id"]) from None
            trace["vision_unavailable"] = True
        else:
            checked = validate(reply, sources, True)
            if checked:
                return finish(checked[0], "vision", checked[1])
            return finish(NO_VISUAL, "insufficient")

    text_sources = [p for p in sources if p.kind != "visual"]
    if approved:
        text_sources = [p for p in text_sources if p.page == approved]
    if not text_sources:
        return finish(NO_VISUAL if result.visual else NO_EVIDENCE, "insufficient")

    def excerpt():
        first = text_sources[0]
        return finish(first.body, "excerpt", [{"id": sources.index(first) + 1, "page": first.page,
                                               "quote": compact(first.body[:240])}])

    if not settings.groq_api_key:
        return excerpt()
    try:
        reply = ask(text_sources)
    except gateway.ProviderError as error:
        if error.reason == "temporary" and not image:
            trace["text_unavailable"] = True
            return excerpt()
        raise provider_error(error.reason, trace["request_id"]) from None

    checked = validate(reply, text_sources, False)
    if not checked:
        trace["unverified"] = bool(reply.answer.strip())
        return finish(NO_EVIDENCE, "insufficient")
    text, citations = checked
    for citation in citations:
        citation["id"] = sources.index(text_sources[citation["id"] - 1]) + 1
    trace["fallback"] = len(trace["attempts"]) > 1
    return finish(text, "text", citations)
