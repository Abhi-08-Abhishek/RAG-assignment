"""Pinecone stores embeddings and stable IDs. Text comes from authorized database rows."""
from functools import lru_cache
from itertools import batched
from time import sleep
from uuid import UUID

from pinecone import Pinecone

from app.core.config import settings


@lru_cache(maxsize=1)
def client():
    return Pinecone(api_key=settings.pinecone_api_key.get_secret_value())


@lru_cache(maxsize=1)
def index():
    return client().Index(host=settings.pinecone_index_host)


def embed_many(texts: list[str], kind: str):
    result = client().inference.embed(
        model=settings.pinecone_embed_model, inputs=texts,
        parameters={"input_type": kind, "dimension": settings.pinecone_dimension, "truncate": "NONE"},
    )
    vectors = [item.values for item in result]
    if len(vectors) != len(texts) or any(len(v) != settings.pinecone_dimension for v in vectors):
        raise ValueError("Embedding response does not match the requested shape.")
    return vectors


def namespace(owner: UUID, kind="memory"):
    return f"{settings.pinecone_namespace}-{kind}-v1-{owner.hex}"


def save(owner: UUID, key: UUID, text: str):
    vector = embed_many([text], "passage")[0]
    space = namespace(owner)
    index().upsert(vectors=[(str(key), vector)], namespace=space, _request_timeout=8)
    verify_write(space, [str(key)])


def search(owner: UUID, text: str) -> list[UUID]:
    result = index().query(vector=embed_many([text], "query")[0], namespace=namespace(owner),
                           top_k=8, include_values=False, include_metadata=False, _request_timeout=8)
    return [UUID(match.id) for match in result.matches if match.score >= settings.memory_min_score]


def remove(owner: UUID, key: UUID):
    index().delete(ids=[str(key)], namespace=namespace(owner), _request_timeout=8)


def document_space(owner, legacy):
    return namespace(owner, "documents" if legacy else "document-versions")


def filters(chat, version):
    scope = {"document": {"$eq": chat.hex}}
    if version != chat:
        scope["version"] = {"$eq": version.hex}
    return scope


def write_document(owner: UUID, chat: UUID, chunks: dict[str, tuple[str, int]], version: UUID):
    space = document_space(owner, version == chat)
    vectors = embed_many([text for text, _ in chunks.values()], "passage")
    rows = [(key, vec, {"document": chat.hex, "page": chunks[key][1], "version": version.hex})
            for key, vec in zip(chunks, vectors, strict=True)]
    response = index().upsert(vectors=rows, namespace=space, _request_timeout=15)
    if response.upserted_count != len(rows):
        raise RuntimeError("Incomplete vector write.")


def verify_document(owner, chat, version, keys):
    space = document_space(owner, version == chat)
    verify_write(space, keys)
    # Fetch visibility can precede query visibility. Probe the last batch too.
    for delay in (0, 1, 2, 4):
        sleep(delay)
        hits = index().query(id=keys[-1], namespace=space, top_k=1, filter=filters(chat, version),
                             include_values=False, include_metadata=False, _request_timeout=8)
        if hits.matches and hits.matches[0].id in keys:
            return
    raise TimeoutError("Document search is not ready.")


def verify_write(space: str, keys: list[str]):
    # A successful upsert can precede visibility to readers.
    for ids in batched(keys, 100):
        for delay in (0, 0.5, 1, 2, 4):
            sleep(delay)
            found = index().fetch(ids=list(ids), namespace=space, _request_timeout=8)
            if all(key in found.vectors for key in ids):
                break
        else:
            raise TimeoutError("Vectors are not yet visible.")


def search_document(owner: UUID, chat: UUID, question: str, version: UUID) -> dict[str, float]:
    result = index().query(vector=embed_many([question], "query")[0],
                           namespace=document_space(owner, version == chat), top_k=10,
                           filter=filters(chat, version),
                           include_values=False, include_metadata=False, _request_timeout=8)
    return {m.id: m.score for m in result.matches if m.score >= settings.document_min_score}


def remove_document(owner: UUID, keys: list[str], legacy: bool):
    for batch in batched(keys, 500):
        index().delete(ids=list(batch), namespace=document_space(owner, legacy), _request_timeout=12)
