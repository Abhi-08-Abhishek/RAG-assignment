"""Internal-only parser gateway. No DB connection, provider credentials or outbound route."""
import asyncio
import os
import re

from fastapi import FastAPI, HTTPException, Request, Response

from . import worker_command

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
slots = asyncio.Semaphore(1)
limit = 10 * 1024 * 1024


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.post("/{method}")
async def convert(method: str, request: Request):
    if not re.fullmatch(r"docling|pymupdf|[1-9][0-9]?", method):
        raise HTTPException(404)
    if slots.locked():
        raise HTTPException(503)
    async with slots:
        data = bytearray()
        async for part in request.stream():
            data.extend(part)
            if len(data) > limit:
                raise HTTPException(413)
        if not data.startswith(b"%PDF-"):
            raise HTTPException(422)
        process = await asyncio.create_subprocess_exec(
            *worker_command(method), stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        try:
            result, _ = await asyncio.wait_for(process.communicate(bytes(data)),
                                               timeout=int(os.getenv("PARSER_TIMEOUT_SECONDS", "480")))
        except asyncio.TimeoutError:
            raise HTTPException(504) from None
        finally:
            if process.returncode is None:
                process.kill()
                await process.wait()
        if process.returncode:
            raise HTTPException(422 if process.returncode == 2 else 503)
        return Response(result, media_type="image/png" if method.isdecimal() else "application/json")
