from sqlalchemy import text
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.core.config import settings
from app.db.session import DB
from app.guardrails.checks import require_detector
from app.routes import auth, chat, memories, review

origins = set(settings.origins)

app = FastAPI(title="Polaris", docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.hosts)


@app.middleware("http")
async def protect(request: Request, call_next):
    if request.method not in ("GET", "HEAD"):
        if request.headers.get("origin") not in origins or request.headers.get("x-polaris") != "1":
            return JSONResponse({"detail": "Request origin not allowed."}, status_code=403)
        if "transfer-encoding" in request.headers:
            return JSONResponse({"detail": "Send the request with its content length."}, status_code=411)
        size = request.headers.get("content-length", "0")
        is_pdf = request.url.path == "/api/v1/conversations"
        if is_pdf and request.method == "POST" and size == "0":
            return JSONResponse({"detail": "A PDF with a known length is required."}, status_code=411)
        if not size.isdigit() or len(size) > 10 or int(size) > (11 * 1024 * 1024 if is_pdf else 65536):
            return JSONResponse({"detail": "Upload too large."}, status_code=413)
    response = await call_next(request)
    response.headers["Cache-Control"] = "private, no-store"
    return response


@app.exception_handler(RequestValidationError)
async def invalid_input(request, exc):
    return JSONResponse({"detail": "Check the length and format of your entry."}, status_code=422)


@app.get("/api/v1/health/live")
def health():
    return {"status": "ok"}


@app.get("/api/v1/health/ready")
def ready(db: DB):
    require_detector()
    db.execute(text("SELECT 1 FROM ingestion_jobs LIMIT 1"))
    return {"status": "ok"}


for router in (auth.router, chat.router, memories.router, review.router):
    app.include_router(router, prefix="/api/v1")
