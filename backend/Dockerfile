FROM python:3.12-slim-bookworm

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir uv==0.13.6
COPY requirements.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv pip install --system --torch-backend cpu -r requirements.lock && uv pip check --system

RUN useradd --create-home polaris && mkdir storage .model-cache \
    && chown polaris:polaris storage .model-cache
COPY alembic.ini ./
COPY migrations/ migrations/
COPY app/ app/
USER polaris
CMD ["python", "-m", "uvicorn", "app.main:app"]
