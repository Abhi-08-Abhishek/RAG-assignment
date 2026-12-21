"""Private, server-named PDF assets and the isolated parser boundary."""
import base64
import hashlib
import json
import os
import re
import socket
import subprocess
import tempfile
from functools import lru_cache
from pathlib import Path
from uuid import UUID

import httpx
from fastapi import HTTPException

from app.core.config import ROOT, settings
from app.guardrails.checks import check
from app.parser import worker_command

MAX_BYTES = 10 * 1024 * 1024
STORAGE = ROOT / "storage"


def scan(data):
    if not settings.clamd_host:
        return
    with socket.create_connection((settings.clamd_host, settings.clamd_port), timeout=30) as sock:
        sock.sendall(b"zINSTREAM\0")
        for start in range(0, len(data), 65536):
            chunk = data[start:start+65536]
            sock.sendall(len(chunk).to_bytes(4, "big") + chunk)
        sock.sendall(bytes(4))
        response = bytearray()
        while len(response) < 4096 and not response.endswith(b"\0"):
            packet = sock.recv(4096)
            if not packet:
                break
            response.extend(packet)
        result = bytes(response).strip(b"\x00\r\n")
    if result.endswith(b" FOUND"):
        raise HTTPException(422, "Document rejected by malware screening.")
    if result != b"stream: OK":
        raise RuntimeError("Scanner unavailable")


@lru_cache
def bucket():
    import boto3
    from botocore.config import Config

    return boto3.client("s3", endpoint_url=settings.s3_endpoint or None,
                        config=Config(connect_timeout=5, read_timeout=15, retries={"max_attempts": 2}))


def put(name, data):
    if settings.s3_bucket:
        bucket().put_object(Bucket=settings.s3_bucket, Key=f"{settings.storage_prefix}/{name}", Body=data,
                            ChecksumSHA256=base64.b64encode(hashlib.sha256(data).digest()).decode(),
                            ServerSideEncryption="AES256")
        return
    path = STORAGE / name
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        out.write(data)
    Path(out.name).replace(path)


def original(key: UUID):
    name = f"uploads/{key.hex}.pdf"
    if settings.s3_bucket:
        obj = bucket().get_object(Bucket=settings.s3_bucket, Key=f"{settings.storage_prefix}/{name}")
        with obj["Body"] as stream:
            data = stream.read(MAX_BYTES + 1)
    else:
        try:
            with (STORAGE / name).open("rb") as stream:
                data = stream.read(MAX_BYTES + 1)
        except FileNotFoundError:
            raise HTTPException(404, "The original PDF is unavailable.") from None
    if len(data) > MAX_BYTES or not data.startswith(b"%PDF-"):
        raise HTTPException(422, "Stored document failed verification.")
    return data


def remove_files(key: UUID):
    if settings.s3_bucket:
        client = bucket()
        prefix = settings.storage_prefix
        client.delete_object(Bucket=settings.s3_bucket, Key=f"{prefix}/uploads/{key.hex}.pdf")
        listing = client.get_paginator("list_objects_v2")
        for page in listing.paginate(Bucket=settings.s3_bucket, Prefix=f"{prefix}/extracted_images/{key.hex}-"):
            for item in page.get("Contents", []):
                client.delete_object(Bucket=settings.s3_bucket, Key=item["Key"])
        return
    (STORAGE / "uploads" / f"{key.hex}.pdf").unlink(missing_ok=True)
    for image in (STORAGE / "extracted_images").glob(f"{key.hex}-*"):
        image.unlink(missing_ok=True)


def run_parser(data, method):
    timeout = settings.parser_timeout_seconds
    if settings.parser_url:
        with httpx.stream("POST", f"{settings.parser_url}/{method}", content=data, timeout=timeout,
                          trust_env=False) as response:
            if response.status_code == 422:
                raise HTTPException(422, "Use a valid unlocked PDF within the processing limits.")
            response.raise_for_status()
            result = bytearray()
            for block in response.iter_bytes():
                result.extend(block)
                if len(result) > 60 * 1024 * 1024:
                    raise HTTPException(422, "Parser output too large.")
            return bytes(result)
    env = {k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR", "TEMP", "TMP", "PATH", "USERPROFILE")
           if k in os.environ}
    env.update(HF_HUB_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1", OMP_NUM_THREADS="2",
               PARSER_ARTIFACTS=settings.parser_artifacts or str(ROOT / ".model-cache" / "models"))
    with tempfile.TemporaryDirectory() as work:
        proc = subprocess.run(worker_command(method), input=data,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=timeout,
                              cwd=work, env=env, check=False)
    if proc.returncode == 2:
        raise HTTPException(422, "Use a valid unlocked PDF within the processing limits.")
    if proc.returncode:
        raise RuntimeError("Parser failed")
    return proc.stdout


def parse(data, method):
    result = json.loads(run_parser(data, method))
    if not (1 <= result["pages"] <= 80 and len(result["images"]) <= 80 and len(result["rows"]) <= 5000):
        raise HTTPException(422, "Document exceeds processing limits.")
    pages = {}
    for page, kind, body, meta in result["rows"]:
        if kind not in {"text", "table", "caption", "ocr"} or not 1 <= page <= result["pages"]:
            raise HTTPException(422, "Invalid document structure.")
        clean = body.replace("\x00", "").strip()
        pages[page] = pages.get(page, "") + clean + "\n"
        if len(pages[page]) > 18001:
            raise HTTPException(422, "A page exceeds the local text limit.")
    for text in pages.values():
        check(text)
    images = {}
    for name, encoded in result["images"].items():
        if not re.fullmatch(r"\d+-(?:figure-)?\d+\.(?:png|jpeg|jpg)", name):
            raise HTTPException(422, "Invalid image reference.")
        images[name] = base64.b64decode(encoded, validate=True)
    return result["rows"], images, result["pages"]


def chunks(rows):
    """Keep a table row intact and group neighboring paragraphs within the same section."""
    pending = None
    for page, kind, body, meta in rows:
        body = body.replace("\x00", "").strip()
        if not body:
            continue
        if kind == "table" and len(body.encode("utf-8")) > 1800:
            raise HTTPException(422, "A table row is too wide to index safely.")
        if (pending and kind in ("text", "ocr") and pending[:2] == [page, kind]
                and pending[3].get("section") == meta.get("section") and len(pending[2])+len(body) < 1000 and len((pending[2]+body).encode("utf-8")) < 1800):
            pending[2] += "\n" + body
            pending[3].setdefault("continuations", []).append(meta.get("box"))
            continue
        if pending:
            yield pending
        while kind != "table" and (len(body) > 1000 or len(body.encode("utf-8")) > 1800):
            ceiling = min(1000, len(body.encode("utf-8")[:1800].decode("utf-8", errors="ignore")))
            stop = body.rfind(" ", ceiling * 7 // 10, ceiling)
            stop = stop if stop > 0 else ceiling
            yield [page, kind, body[:stop], meta]
            body = body[stop-90:]
        pending = [page, kind, body, meta]
    if pending:
        yield pending


def render_page(key: UUID, number: int, checksum: str | None = None) -> bytes:
    if not 1 <= number <= 80:
        raise HTTPException(404, "Page not found.")
    data = original(key)
    if checksum and hashlib.sha256(data).hexdigest() != checksum:
        raise HTTPException(409, "Original PDF failed verification.")
    result = run_parser(data, str(number))
    if not result.startswith(b"\x89PNG"):
        raise HTTPException(503, "Preview unavailable.")
    return result
