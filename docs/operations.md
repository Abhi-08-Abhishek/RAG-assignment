# Running Polaris

## Release status

The Windows build has been exercised with local PostgreSQL, private disk storage, offline Docling models, live Pinecone, Groq and Gemini, and the real FAA chapter. The results below describe local tests. Production infrastructure must be supplied and verified separately.

| Check | Result from this machine |
|---|---|
| Regression checks | 41 backend tests passed with one NeMo deprecation warning. Tests cover malicious PDF text, chat and memory inputs, overlapping token windows and corrupt or missing model files. The frontend production build and TypeScript check passed. |
| Migration | A legacy passage retained its original ID and was readable after upgrade. Rehearsal downgrade passed. |
| Recovery | A local schema backup was restored with PostgreSQL 17. The copied PDF matched byte for byte and the old citation resolved. |
| Text verification | On the complete chapter, live hybrid retrieval and Groq returned 78 percent nitrogen with a page 1 citation. The validator accepts the equivalent percent sign. Regression tests reject a mismatched unit and an unsupported number. |
| Browser | A real upload continued across reload. The 10-page FAA document yielded 85 searchable passages and 8 stored images or crops. Desktop and mobile evidence review passed. |
| Figure 4-8 | The browser sent the approved page to Gemini Flash-Lite. The live answer identified the green arrow and cited page 9. The earlier Gemini model intermittently returned HTTP 503. The dashboard kept text available during failures. |
| Cleanup | After browser deletion the test PDF and crops were absent on disk. The test account had no remaining chats or document vectors in its Pinecone namespace. |
| Layout | A generated scan and table tested two independent paths. OCR found the expected sentence. When column flags were missing, the row retained the first row as context. |
| Local retrieval | 36 of 36 synthetic questions retrieved the expected evidence in the first five results. All four missing-term questions returned insufficient evidence. No LLM was used for this fixture. |
| Local concurrency | Two batches of ten tiny fixture uploads, then 20 simultaneous readers. Observed p95 receipt 0.301 s and local keyword question 1.654 s. These numbers exclude queued parsing and remote providers. |
| Safety and fallback | Local NeMo rules and Prompt Injection Guard run before generation. On the public FAA chapter the guard accepted all 10 pages, all 85 Docling passages and all 47 PyMuPDF passages. During the Docling check the backend attempted zero external connections. Three test injections were rejected and two ordinary questions passed. These examples do not measure overall accuracy. NVIDIA provides the optional Inkling text fallback. |
| Deployment | Live S3, ClamAV, private ingress and staging restore are unverified. |

The earlier [FAA case study](polaris-case-study.md) records a separate run with PyMuPDF. Use those results as the baseline. The synthetic tests do not establish accuracy on real manuals. Review aviation decisions against an approved original.

## Local startup

Use Python 3.12 and uv. The API, job worker and PDF parser share `backend/.venv`. Use a dedicated PostgreSQL database and copy the example settings before starting. On a new Windows machine, run these commands from the repository root.

```powershell
Set-Location backend
uv venv --python 3.12 .venv
uv pip install --python .venv\Scripts\python.exe --torch-backend cpu -r requirements.lock
uv pip check --python .venv\Scripts\python.exe
```

Edit direct dependencies only in `requirements.txt`. To update the Windows and Linux lockfile from `backend`, run `uv pip compile requirements.txt --universal --python-version 3.12 --torch-backend cpu --no-annotate --no-header --no-build -o requirements.lock` and review the changed versions.

From `backend`, run `.\.venv\Scripts\python.exe -m app.guardrails.detector` once with network access. This downloads about 303 MB to `.model-cache/prompt-guard` and checks the SHA-256 digests. The API and worker verify the files on first load and use the CPU offline. No detection API key is required.

If the local model is missing or corrupt, API readiness fails. Stop the services, move the affected files out of that directory, run the preparation command again, and restart. A model outage keeps pending uploads available for retry. A policy rejection stops the job. The output filter still uses local NeMo rules.

For Docling, download the OCR and layout models once. Run this command from `backend`. Processing uses the local cache.

```powershell
.\.venv\Scripts\docling-tools.exe models download layout tableformer rapidocr --rapidocr-backend-lang onnxruntime:en --output-dir .model-cache/models
```

This machine uses `GEMINI_VISION_MODEL=gemini/gemini-3.5-flash-lite`. The model name is a backend setting. Check availability and run the approved page test after changing models.

Select `PDF_PARSER=docling` and set `PARSER_TIMEOUT_SECONDS=480` in the local backend settings. The local worker starts `app/parser/worker.py` with its own Python executable in isolated mode. For a lightweight local test use `PDF_PARSER=pymupdf`. Restart the worker and API after configuration changes. A parser change only affects new jobs and rebuilds.

```powershell
# From the repository root with PostgreSQL already running.
# Only use .\start-db.ps1 if you have an existing .local/pgdata cluster.
Set-Location backend
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m app.worker
```

```powershell
# In backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 7000
```

```powershell
# In frontend after npm ci
npm run dev
```

The [dashboard](http://127.0.0.1:4000) submits an upload with an idempotency key. Keep that key unchanged when retrying the same HTTP request. Each intentional new upload gets a new key. A 201 receipt means the document and job were committed. The worker validates the file, extracts evidence and verifies vectors. A page preview is available after initial processing. Use **PDF pages** to approve an image analysis. A failed optional analysis can be retried without replacing the text index.

### Verification commands

Run from `backend` with a dedicated development database. Never run test fixtures against production. Load checks use their own generated schema and no external providers. The automated tests clear provider credentials in their test process only. The OCR check uses local models.

```powershell
.\.venv\Scripts\python.exe -m alembic check
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m tests.check_docling
.\.venv\Scripts\python.exe -m tests.load_check
.\.venv\Scripts\python.exe -m app.manage status
```

## Before any production use

This repository covers local development. Running the application for other users requires separate infrastructure and verification.

1. Provision a private PostgreSQL database, encrypted backups and a private S3 bucket. Use a dedicated storage prefix and test recovery of the database, original PDFs and vector index together.
2. Run the parser service on a restricted network without application secrets. Prepare its models separately and provide the model path through `PARSER_ARTIFACTS`. Configure an HTTPS `PARSER_URL` and a reachable malware scanner through `CLAMD_HOST` and `CLAMD_PORT`. Test timeout and rejection behavior.
3. Supply production settings to the API and worker through the host environment. Set `PRODUCTION=true`, `ALLOW_REGISTRATION=false`, explicit `TRUSTED_HOSTS` and HTTPS `WEB_ORIGINS`. Set the private database URL, S3 bucket, region, separate Pinecone namespace, index host and provider credentials. Keep secrets off the frontend.
4. Apply migrations before accepting traffic. Provision approved users with `python -m app.manage create-user` from the backend. Put the dashboard behind HTTPS with rate limits. Keep the API, parser, scanner and database private.
5. Check account isolation, ingestion, lease recovery, page approval, provider fallback, deletion and restoration in staging. Verify which data each provider receives and review usage limits. Keep raw prompts, replies and credentials out of logs.

## Operating the queue

- `GET /api/v1/health/live` checks the API process. `GET /api/v1/health/ready` loads the local prompt guard and checks access to the ingestion jobs table. Check the worker and remote providers separately.
- Run `python -m app.manage status` inside the backend to inspect queue age and counts. The worker logs job ID, operation, outcome and elapsed time. Alert on a failed cleanup, repeated lease expiration, rising failure rate, unhealthy processes, cost limits, or oldest overdue job above five minutes. Use host and provider monitoring for CPU, memory, paid usage and provider errors.
- Use the dashboard retry for a transient document failure. Invalid or blocked files require replacement. A deleted chat is immediately hidden. The worker removes vectors, originals, crops and database rows. A failed purge is retained until an operator fixes the provider and runs `python -m app.manage retry-cleanup <chat-uuid>`. Confirm deletion in the provider, including historical copies under the approved retention policy.
- For migration from local disk, mount the old private storage read-only at `backend/storage` for the one-time copy operation. Configure the target bucket and run `python -m app.manage copy-original <chat-uuid>` per approved file. This verifies a local original against its saved digest where available, scans it, copies it and compares bytes. Retain the source through the recovery window. Rebuild to generate fresh crops. An existing chat with a missing file retains text, but previews require the original.
- Authenticated routes use the existing session, allowed Origin and `x-polaris` header on writes. Under `/api/v1/conversations/{id}`, use `POST /index?rebuild=true` to build a candidate, `GET /index` to monitor it, `GET /versions` to list published versions and `POST /versions/{version}/restore` to select a previous version. A rebuild needs fresh visual approvals. A previous version retains the approvals made for it. The default limit is five versions per chat. Retain old versions for citations. Do not delete version rows manually.
- Run `python -m app.manage verify <chat-uuid>` after restoring database and objects. This verifies the original digest when available, passage count and indexed IDs. If the vector index was lost, rebuild in a new environment with the same embedding profile. Test a prior citation and a new query before allowing traffic. Run the same drill with the separate memory namespace. Record recovery time and actual data loss.

## Release decision

Keep the previous deployment and verified indexes for rollback. Start with a small authorized cohort and monitor one complete usage cycle. Stop promotion for an ownership leak, missing source, unsupported critical value or mixed versions. Restore the last working version, or restore the matched database and storage snapshot if needed. The migration refuses a destructive downgrade after new versions exist.

Approve wider use only after the [release criteria](production-implementation-plan.md) pass on the target environment, including a successful live figure answer. Record the deployment owner, staging evidence, incident contact, approved quotas and recovery results.
