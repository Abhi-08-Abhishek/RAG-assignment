"""Deterministic retrieval checks with generated PDFs. No data is seeded in the app."""
from time import perf_counter

import pymupdf
from fastapi.testclient import TestClient
from pydantic import ValidationError
import pytest

from app.core.config import Settings, settings
from app.services import documents
from test_memory import API, client, process


def test_table_numbers_must_come_from_selected_row():
    from types import SimpleNamespace
    from app.services import answers, llm_gateway

    source = SimpleNamespace(page=2, kind="table", body="First row — Maple | 32 seats\nAlder | 27 seats",
                             provenance={"first_row":["Maple","32 seats"],"cells":["Alder","27 seats"]})
    reply = llm_gateway.Reply(answer="Alder has 32 seats.", unsafe=False, citations=[{"id":1,"line":1}])
    assert answers.validate(reply, [source], False) is None
    reply.answer = "Alder has 27 seats."
    assert answers.validate(reply, [source], False)


def test_numeric_units_depend_on_cited_evidence():
    from types import SimpleNamespace
    from app.services import answers, llm_gateway

    passage = SimpleNamespace(page=1, kind="text", body="The value is 78 percent.")
    unrelated = SimpleNamespace(page=3, kind="table", body="Capacity | 78 kg")
    reply = llm_gateway.Reply(answer="78%", unsafe=False, citations=[{"id": 1, "line": 1}])
    for sources in ([passage], [passage, unrelated]):
        reply.answer = "78%"
        assert answers.validate(reply, sources, False)
        reply.answer = "78 kg"
        assert answers.validate(reply, sources, False) is None
    passage.body = "The value is 78%."
    reply.answer = "78 percent"
    assert answers.validate(reply, [passage], False)
    passage.body = "The value is 78."
    assert answers.validate(reply, [passage], False) is None


def test_guard_download_uses_configured_source_and_reuses_cache(tmp_path, monkeypatch):
    import hashlib
    from contextlib import contextmanager

    import httpx
    from app.guardrails import detector

    source = "https://models.example.org/resolve"
    content = b"test weights"
    requests = []

    @contextmanager
    def download(method, url, **kwargs):
        requests.append(url)
        yield httpx.Response(200, content=content, request=httpx.Request(method, url))

    monkeypatch.setattr(detector, "DIRECTORY", tmp_path)
    monkeypatch.setattr(detector, "FILES", {"weights": hashlib.sha256(content).hexdigest()})
    monkeypatch.setattr(httpx, "stream", download)
    monkeypatch.setattr(settings, "prompt_guard_base_url", "")
    with pytest.raises(ValueError, match="PROMPT_GUARD_BASE_URL"):
        detector.prepare()
    monkeypatch.setattr(settings, "prompt_guard_base_url", source + "/")
    detector.prepare()
    detector.prepare()
    assert requests == [f"{source}/{detector.REVISION}/weights"]


def test_configuration_refuses_unsafe_production_defaults():
    with pytest.raises(ValidationError):
        Settings(production=True, web_origins="http://localhost:4000")
    with pytest.raises(ValidationError):
        Settings(production=True, parser_url="https://parser.example.org", web_origins="https://example.org", allow_registration=True)


def test_registration_and_limits(client, monkeypatch):
    monkeypatch.setattr(settings, "allow_registration", False)
    assert client.get(API + "/access").json() == {"registration": False}
    assert client.post(API+"/register", json={"username": "testonly", "password":"unused-secret"}).status_code == 403
    assert client.get(API + "/health/ready").status_code == 200
    assert client.post(API+"/conversations", content=b"", headers={"content-length":"9999999999"}).status_code == 413
    assert client.post(API+"/conversations", content=b"", headers={"transfer-encoding":"chunked"}).status_code == 411


def test_storage_contract_and_cleanup(client, monkeypatch):
    from io import BytesIO
    from uuid import uuid4

    key = uuid4()
    objects = {}
    class S3:
        def put_object(self, Bucket, Key, ServerSideEncryption, Body, ChecksumSHA256):
            assert Bucket == "fixture" and ServerSideEncryption == "AES256" and len(ChecksumSHA256) == 44
            objects[Key] = Body
        def get_object(self, Bucket, Key):
            return {"Body": BytesIO(objects[Key])}
        def get_paginator(self, name):
            return self
        def paginate(self, Bucket, Prefix):
            return [{"Contents": [{"Key": k} for k in objects if k.startswith(Prefix)]}]
        def delete_object(self, Bucket, Key):
            objects.pop(Key, None)
    monkeypatch.setattr(settings, "s3_bucket", "fixture")
    monkeypatch.setattr(documents, "bucket", S3)
    documents.put(f"uploads/{key.hex}.pdf", b"%PDF-fixture")
    documents.put(f"extracted_images/{key.hex}-1.png", b"pixels")
    documents.put("extracted_images/another-1.png", b"unrelated")
    assert documents.original(key) == b"%PDF-fixture"
    documents.remove_files(key)
    assert list(objects.values()) == [b"unrelated"]


def test_parser_gateway(monkeypatch, tmp_path):
    from app.parser.service import app

    monkeypatch.chdir(tmp_path)
    with TestClient(app) as session:
        assert session.post("/invalid", content=b"%PDF-").status_code == 404
        assert session.post("/docling", content=b"not a PDF").status_code == 422
        with pymupdf.open() as doc:
            doc.new_page().insert_text((50,70),"Clean text from a parser fixture")
            data = doc.tobytes()
        assert session.post("/pymupdf",content=data).json()["pages"] == 1
        assert session.post("/1",content=data).content.startswith(b"\x89PNG")


def test_labeled_keyword_retrieval(client):
    """Twelve seven-page documents, 36 answerable questions and four missing terms."""
    labels = [
        ("Ticketing", "counter", "Alder"), ("Hangar", "bay", "Cedar"),
        ("Baggage", "carousel", "Indigo"), ("Catering", "desk", "Ochre"),
        ("Training", "classroom", "Violet"), ("Shuttle", "entrance", "Aspen"),
        ("Visitor", "lounge", "Maple"),
    ]
    hits = missing = 0
    timings = []
    for n in range(12):
        with pymupdf.open() as doc:
            for i in range(7):
                dept, place, label = labels[(n+i)%7]
                page = doc.new_page()
                page.insert_text((35, 60), "Terminal directory")
                page.insert_text((35, 110), f"{dept} {place} is in {label} {n+1}.")
                page.insert_text((325, 110), "Directory revision 12")
            response = client.post(API+"/conversations",files={"file": ("test.pdf",doc.tobytes(),"application/pdf")})
        path = API+"/conversations/"+response.json()["id"]
        process(path)
        for i in (0,2,5):
            dept, place, label = labels[(n+i)%7]
            start = perf_counter()
            record = client.post(path+"/ask",json={"question": f"Where is the {dept} {place}?"}).json()
            timings.append(perf_counter()-start)
            evidence = client.get(path+f"/turns/{record['number']}/evidence").json()
            hits += any(s["page"] == i+1 and f"{label} {n+1}." in s["body"] for s in evidence["sources"][:5])
        if n < 4:
            answer = client.post(path+"/ask",json={"question":"Helicopter registration?"}).json()
            missing += answer["route"] == "insufficient"
        assert client.delete(path).status_code == 200
        process(path)
    print(f"Local keyword retrieval {hits}/36, missing evidence {missing}/4, p95 request {sorted(timings)[34]:.3f}s")
    assert hits == 36 and missing == 4
