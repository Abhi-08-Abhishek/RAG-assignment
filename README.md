# Polaris Aviation · PDF question answering

Polaris helps a reader check an answer against the page it came from. Upload a manual, ask a question and open the cited passage in the original PDF. For a question about a drawing, preview the page and decide whether to send it to the vision model.

[Two-page case study](output/pdf/Polaris%20-%20RAG%20case%20study.pdf) · [Architecture diagram](output/pdf/Polaris%20-%20Production%20architecture.pdf) · [Pipeline walkthrough](docs/ingestion-and-retrieval.md) · [Setup and operations](docs/operations.md)

## What the assignment demonstrates

I tested the app with the FAA’s [Principles of Flight](https://www.faa.gov/sites/faa.gov/files/06_phak_ch4_0.pdf). Two questions illustrate why the type of evidence matters.

| Question | What to check |
| --- | --- |
| What percentage of the atmosphere is nitrogen? | The passage on PDF page 1 says **78 percent**. Open the citation to check the number and the unit. |
| In Figure 4-8, what color is the large arrow pointing toward the enlarged wingtip? | Text search found page 9 but the caption omitted the color. The drawing is part of the page. In a later test, Gemini identified the **green** arrow from the approved page image. |

The [case study](docs/polaris-case-study.md) records the original text-only result and the first vision outage. The [verification log](docs/operations.md#release-status) records the follow-up test. A correct page number alone would have missed this failure.

## How it works

```mermaid
flowchart TD
    Web["Next.js dashboard · 4000"] --> API["FastAPI · 7000"]
    API -->|Upload| Queue[("PostgreSQL job queue")]
    Queue --> Worker["Worker and isolated PDF parser"]
    Worker -->|Text, tables and OCR| Guard["Local screening"]
    Worker -->|Original and figures| Files[("Private storage")]
    Guard --> SQL[("PostgreSQL passages and page references")]
    Guard -->|Optional embeddings| Vectors[("Pinecone")]
    API -->|Screened question and context| Search["Search the active document"]
    SQL --> Search
    Vectors --> Search
    Search --> Rank["Merge results and rerank up to five passages"]
    Rank --> Answer["Source excerpt or LiteLLM response"]
    Files -->|Approved page only| Vision["Gemini Vision"]
    Vision --> Answer
    Answer --> Checks["Check evidence and generated output"]
    Checks -->|Answer and citations| Web
```

- **Retrieval** combines PostgreSQL full-text search and Pinecone vector results using reciprocal rank fusion. A local reranker accounts for exact terms, word order, page selection and visual relevance.
- **Evidence** stays linked to the account, document version and page. The server looks up quoted lines and checks generated numbers and units against cited evidence. A reader can inspect the evidence behind each answer.
- **Memory** uses the current request, a sliding window of four turns by default, a summary of older turns and notes the reader explicitly saves. Notes can help interpret follow-ups across chats. The open PDF supplies the evidence.
- **Evaluation** compares keyword, vector, combined and reranked results. Label an expected page to measure top-five hits and mean reciprocal rank. Review an answer separately for correctness.

## Run with Docker Compose

Use Docker Desktop in Linux container mode or Docker Engine with Compose v2. From the repository root, run these commands in PowerShell 7.2 or newer. They preserve existing settings and generate a private database password on first use.

```powershell
if (-not (Test-Path .env)) {
    $password = [Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(32))
    (Get-Content .env.example) -replace '^POSTGRES_PASSWORD=$', "POSTGRES_PASSWORD=$password" |
        Set-Content .env -Encoding utf8NoBOM
}
if (-not (Test-Path backend/.env)) { Copy-Item backend/.env.example backend/.env }
docker compose config --quiet
docker compose up --build -d --wait
docker compose ps
```

Open [the dashboard](http://127.0.0.1:4000) and upload a text PDF. The first build downloads the CPU dependencies. The API verifies the pinned prompt guard, downloads missing files and applies migrations before the worker and frontend start. With provider keys blank, a question returns an excerpt and a page link.

| File | What to set |
| --- | --- |
| [Root .env](.env.example) | Compose ports, private service URLs, browser origins, trusted hosts, model cache and PostgreSQL settings. Keep the generated password for the lifetime of the database volume. |
| [backend/.env](backend/.env.example) | Provider credentials, model selection, retrieval settings and the prompt guard download location. Compose overrides the local database and network addresses. |
| [frontend/.env](frontend/.env.example) | Used only when running Next.js outside Docker. The frontend container gets its API origin and listening settings from Compose at runtime. |

The API listens on port 7000 by default. Only the dashboard and API publish ports, both on loopback. PostgreSQL and the parser use separate private networks. The API, worker and parser share one image. Only the API and worker receive provider settings. Docker uses a separate PostgreSQL volume and a shared document volume. It leaves your local development database and uploads untouched.

**Docling and OCR.** The default parser is PyMuPDF. To reuse downloaded models, set `MODEL_CACHE=./backend/.model-cache` in the root `.env` if the directory is writable by the container user. Otherwise use the default volume and download the models once after building.

```powershell
docker compose run --rm --no-deps backend docling-tools models download layout tableformer rapidocr --rapidocr-backend-lang onnxruntime:en --output-dir /app/.model-cache/models
```

Set `PDF_PARSER=docling` in `backend/.env` and run `docker compose up -d --wait` to apply the change. Use the same command after editing ports or keys. Check progress with `docker compose logs -f backend worker parser`. Stop with `docker compose down` to retain data and models.

This Compose setup is for local development. See [production checks](docs/operations.md#before-any-production-use) before exposing the application.

## Run locally without Docker

These commands use PowerShell 7 on Windows, Git, Python 3.12, uv, PostgreSQL 17 and Node.js 24 with npm. The first setup needs internet access to download dependencies and the local screening model. **You can test text PDFs without any cloud API keys.** With the provider keys blank, Polaris returns matching source excerpts and page links.

### 1. Create the local settings

```powershell
git clone https://github.com/Abhi-08-Abhishek/RAG-assignment.git
Set-Location RAG-assignment
Copy-Item backend/.env.example backend/.env
Copy-Item frontend/.env.example frontend/.env
```

Create an empty database owned by a dedicated role on a running PostgreSQL server. For a new setup, run the following in a `psql` session as a database administrator. The password prompt keeps the password out of command history.

```sql
CREATE ROLE polaris LOGIN;
\password polaris
CREATE DATABASE polaris OWNER polaris;
```

Edit `DATABASE_URL` in `backend/.env`. Replace the password placeholder with your URL-encoded password and use the port your server listens on. The template uses port `55432`. For a server on `5432`, the format is

```dotenv
DATABASE_URL=postgresql+psycopg://polaris:REPLACE@127.0.0.1:5432/polaris
```

If you have an older `backend/.env`, copy `TRUSTED_HOSTS` and `PROMPT_GUARD_BASE_URL` from the backend template and adjust the hosts for your setup. Keep PostgreSQL running while you use Polaris. The frontend template already points to the local API.

### 2. Install and migrate

From the repository root, run once. The API, background worker and parser share one Python environment.

```powershell
Set-Location backend
uv venv --python 3.12 .venv
uv pip install --python .venv/Scripts/python.exe --torch-backend cpu -r requirements.lock
uv pip check --python .venv/Scripts/python.exe
.\.venv\Scripts\python.exe -m app.guardrails.detector
.\.venv\Scripts\python.exe -m alembic upgrade head
Set-Location ../frontend
npm ci
Set-Location ..
```

The default `PDF_PARSER=pymupdf` reads text PDFs. For scans, layout and structured tables, follow [Docling setup](docs/operations.md#local-startup) before uploading. This downloads the additional models and requires `PDF_PARSER=docling`. Changing parsers affects new uploads and rebuilds.

### 3. Start three processes

Open three terminals at the repository root. Keep all three running.

**API**

```powershell
Set-Location backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 7000
```

**Document worker**

```powershell
Set-Location backend
.\.venv\Scripts\python.exe -m app.worker
```

**Dashboard**

```powershell
Set-Location frontend
npm run dev
```

Open [Polaris](http://127.0.0.1:4000), create an account and select **Choose PDF**. Upload the FAA chapter linked above or your own approved document. Limits are 10 MB, 80 pages and 18,000 extracted characters per page.

If an upload stays queued, check the worker terminal. If the API is unavailable, check [readiness](http://127.0.0.1:7000/api/v1/health/ready), the database migration and the local screening files.

## Enable optional services

Set provider credentials only in `backend/.env`. The [backend template](backend/.env.example) includes model identifiers and thresholds. Restart the API and worker after changing settings.

| Service | Settings | What leaves the application |
| --- | --- | --- |
| Pinecone | `PINECONE_API_KEY`, `PINECONE_INDEX_HOST`, `PINECONE_NAMESPACE` | Screened passages, search queries and saved notes for embedding. The index stores vectors, IDs and references. |
| Groq | `GROQ_API_KEY`, `GROQ_TEXT_MODEL` | The question, selected passages and relevant prior questions for a generated answer. |
| Gemini | `GEMINI_API_KEY`, `GEMINI_VISION_MODEL` | An approved page image and relevant context. The app can reuse an approved page for later questions. |
| NVIDIA | `NVIDIA_API_KEY`, `NVIDIA_TEXT_MODEL` | The text request for an optional Inkling fallback after a temporary Groq failure. A policy refusal stops processing. |

For the template embedding settings, choose a **384-dimensional dense cosine index** with external embeddings. Set the host to the HTTPS index URL and choose a namespace prefix unique to this installation. Configure Pinecone before uploading to exercise hybrid search on the first document.

To test a figure, open **PDF pages**, select page 9 and choose **Analyze with Gemini**. After analysis, ask the figure question. Open **Review evidence** to inspect the passages and **Evaluation** to compare rankings. Try **Memory → Save note** to keep a note across conversations.

## Verification

Run backend tests against a dedicated, migrated development database. The tests clear provider keys in the test process. The optional OCR check requires the Docling models.

```powershell
Set-Location backend
.\.venv\Scripts\python.exe -m alembic check
.\.venv\Scripts\python.exe -m pytest -q
# Optional scan and table check
.\.venv\Scripts\python.exe -m tests.check_docling
Set-Location ../frontend
npm run check
npm run build
```

Local NeMo rules and a CPU prompt-injection classifier screen text. Missing or corrupt detector files stop affected requests. Screening can miss attacks and does not inspect raw pixels. Verify aviation information against the approved original before relying on it.

This repository is set up for local development. Review the [remaining production checks](docs/operations.md#before-any-production-use) before opening access to others.

## Code map

| Area | Start here |
| --- | --- |
| Dashboard, viewer and evaluation | [Next.js page](frontend/src/app/page.tsx) and [components](frontend/src/components) |
| Authentication and HTTP endpoints | [FastAPI routes](backend/app/routes) |
| Upload processing | [Job worker](backend/app/worker.py), [ingestion](backend/app/services/ingestion.py) and [parser](backend/app/parser) |
| Retrieval and memory | [Search](backend/app/services/retrieval.py), [vectors](backend/app/services/vector_store.py) and [memory](backend/app/services/memory.py) |
| Generation and screening | [LiteLLM gateway](backend/app/services/llm_gateway.py), [citation checks](backend/app/services/answers.py) and [guardrails](backend/app/guardrails) |
| Schema and regression checks | [Migrations](backend/migrations) and [tests](backend/tests) |
