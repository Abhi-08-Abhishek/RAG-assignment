"""Run with python -m tests.load_check in backend on a local PostgreSQL development database."""
from concurrent.futures import ThreadPoolExecutor
from math import ceil
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from uuid import uuid4

import pymupdf
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateSchema, DropSchema

from app.core.config import settings
from app.db.models import Base
from app.db.session import engine, get_db
from app.main import app
from app.services import documents, ingestion


def trial():
    if settings.production or engine.url.host not in ("127.0.0.1","localhost"):
        raise SystemExit("Use a local development database.")
    schema = "polaris_trial_" + uuid4().hex
    local = engine.execution_options(schema_translate_map={None: schema})
    for key in ("groq_api_key", "gemini_api_key", "nvidia_api_key", "pinecone_api_key"):
        setattr(settings, key, SecretStr(""))
    settings.s3_bucket = settings.clamd_host = settings.parser_url = ""
    settings.allow_registration = True
    settings.max_jobs = 20
    settings.pdf_parser = "pymupdf"
    ingestion.engine = local

    def isolated():
        with Session(local, expire_on_commit=False) as db:
            yield db
    app.dependency_overrides[get_db] = isolated
    with engine.begin() as conn:
        conn.execute(CreateSchema(schema))
    try:
        Base.metadata.create_all(local)
        with TemporaryDirectory() as storage, TestClient(app, headers={"origin":settings.web_origin,"x-polaris":"1"}) as c:
            documents.STORAGE = Path(storage)
            with pymupdf.open() as pdf:
                pdf.new_page().insert_text((55,85), "The Maple classroom has 18 seats.")
                payload = pdf.tobytes()
            c.post("/api/v1/register", json={"username":uuid4().hex,"password":uuid4().hex}).raise_for_status()

            def upload(_):
                start = perf_counter()
                result = c.post("/api/v1/conversations",files={"file":("training.pdf",payload,"application/pdf")})
                result.raise_for_status()
                return (perf_counter()-start, result.json()["id"])

            def ask(key):
                start = perf_counter()
                result = c.post("/api/v1/conversations/"+key+"/ask",json={"question":"Maple seats?"})
                result.raise_for_status()
                assert result.json()["page"] == 1
                return perf_counter()-start

            def p95(times):
                return round(sorted(times)[ceil(.95*len(times))-1],3)

            with ThreadPoolExecutor(max_workers=20) as pool:
                receipts = list(pool.map(upload, range(10)))
                receipts.extend(pool.map(upload, range(10)))
                assert len(set(k for _, k in receipts)) == 20
                while ingestion.run_one():
                    pass
                times = list(pool.map(ask,[k for _,k in receipts]))
                writes = p95([s for s,_ in receipts])
                reads = p95(times)
                print("local receipt p95",writes,"s / local keyword question p95",reads,"s")
                assert max(writes,reads) < 2
    finally:
        app.dependency_overrides.clear()
        with engine.begin() as db:
            db.execute(DropSchema(schema,cascade=True))


if __name__ == "__main__":
    trial()
