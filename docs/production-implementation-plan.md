# Polaris production implementation plan

See [Running Polaris](operations.md) for the implementation status, verification results and remaining release checks. This plan records the original baseline and estimates.

**Decision** — Keep one Next.js app, one FastAPI service and the existing PostgreSQL and Pinecone stores. Move document processing into a separate worker. Prove that jobs survive a restart using PyMuPDF before introducing Docling. Keep PyMuPDF for rendering original pages and recovering diagrams.

[One-page architecture PDF](../output/pdf/Polaris%20-%20Production%20architecture.pdf) · [Current pipeline](ingestion-and-retrieval.md) · [FAA case study](polaris-case-study.md)

## Delivery estimate

Plan for **21–31 engineering days** with one full-time engineer. This covers a limited production release for authenticated users with one PDF per conversation, at the current 10 MB and 80-page limits. It assumes staging, private storage, deployment access and provider quotas are available. Allow additional calendar time for approvals, provider outages and the pilot observation period. Re-estimate after measuring OCR throughput on the target hardware.

| Phase | Work | Days | Evidence required to move on |
|---|---|---:|---|
| 0 | Record the current behavior | 1–2 | Repeatable test set and baseline scores |
| 1 | Protect uploads and version existing records | 3–4 | Existing chats, page links and memory survive the migration |
| 2 | Run ingestion in a durable worker | 3–4 | A stopped job resumes without duplicate data |
| 3 | Compare Docling with PyMuPDF | 4–6 | Text, tables, scans and vector drawings pass review |
| 4 | Publish verified indexes and visual evidence | 3–4 | A failed rebuild leaves the current document searchable |
| 5 | Connect the dashboard and evaluation results | 2–3 | Users can inspect sources, recover failures and see pending work |
| 6 | Harden, measure and rehearse recovery | 3–5 | Isolation, load, provider failure and restore tests pass |
| 7 | Pilot and roll out gradually | 2–3 | Pilot owner signs off and rollback is demonstrated |

## What changes for a reader

A reader uploads a manual, receives a receipt and can leave the page. The dashboard shows progress when they return. A successful text index becomes searchable even when an optional figure is awaiting permission. An answer links to the original page. A question about a picture identifies which figure was actually inspected.

For example, the FAA test found Figure 4-8 on PDF page 9. The page contains vector drawings and no embedded raster image. The original text run received only text. Production acceptance requires that the viewer show the arrow, that the approved image reach the model and that the response identify the correct arrow. Finding page 9 alone does not pass.

## Phase 0 · Establish the baseline

- Run the existing backend suite, frontend build and browser test on an isolated database and Pinecone namespace. Preserve the two recorded FAA cases as comparison points.
- Start with 12 approved PDFs and at least 40 labeled questions. Include two-column pages, scans, tables with units, diagrams, repeated headers and questions that lack an answer. Use synthetic files for malformed input and access tests. Keep these out of the dashboard.
- Label the expected page, evidence type, supporting sentence, table cells or picture area, and whether the app should decline to answer. Record the baseline page hit rate at five, evidence hit rate at five, answer support, processing time and cost per document.
- Record the worker hardware, model IDs, prompts, parser settings and limits. Confirm which documents may reach Pinecone, Groq, Gemini and any remote safety classifier. Choose a retention period and recovery objective with the owner before enabling real uploads.

## Phase 1 · Protect the original and preserve existing chats

**Before migration.** [The upload route](../backend/app/routes/chat.py) reads and parses the PDF during the web request. The server stores originals and extracted images on its local disk. The current chat ID also identifies the document.

1. Keep the chat as the access boundary. Store new originals under generated object keys in private quarantine. Enforce size while streaming, including requests without a length header. Check the file signature, apply malware screening, and validate the page count, encryption, decompression and resource limits in isolation before previews or model calls. Remove abandoned uploads on a schedule. See [OWASP file upload guidance](https://cheatsheetseries.owasp.org/cheatsheets/File_Upload_Cheat_Sheet.html).
2. Add an Alembic migration after `b73d6aab5321`. Add nullable version references first. Migrate existing documents in batches, map their original IDs to a legacy version and check totals. Keep the old read path until existing citations work through both paths. Use an isolated index namespace for the new pipeline so existing document-only vector filters cannot return staged content. Do not change conversation IDs, note IDs or the memory namespace.
3. Copy originals to private storage with checksum verification. Keep local files until reconciliation and a restore drill pass. Existing documents without a readable original retain their text and show a preview availability notice.
4. Restrict storage reads to authorized requests and the worker. Use separate development, staging and production credentials. Keep secrets in server-side settings or the deployment secret store. Never expose provider keys through Next.js public variables.

### Minimum changes to stored data

| Record | Purpose |
|---|---|
| Existing conversation | Owner, current published version and deletion state |
| Document version | Original object key, checksum, parser and embedding revisions, processing state, expected counts |
| Ingestion job | Version, operation, current stage, attempts, retry time, lease owner, lease token, expiry and safe error category |
| Existing pages and passages | Version, stable source ID, page, kind, section, coordinates and structured table or figure reference |
| Existing turn trace | Evidence version, source IDs, lines or cells, image actually used, model route, timings and validation outcome |

Keep original content immutable. A new parsing run creates a candidate version of the same file. A different PDF continues to create its own conversation. Old answers must still locate the version they cited during the retention period. After expiry show that evidence is unavailable instead of resolving it against a different version.

## Phase 2 · Reliable background work

**Before migration.** [Indexing](../backend/app/services/ingestion.py) holds a row lock through safety checks, remote embeddings and vector verification. Upload, retry and page analysis schedule work inside FastAPI. A process restart can interrupt these tasks. [FastAPI background task guidance](https://fastapi.tiangolo.com/tutorial/background-tasks/)

1. Create the conversation, version and pending job in one database transaction after an original has been stored. A repeated request with the same owner and idempotency key must return the same receipt. An intentional upload into a new chat remains independent.
2. Start with a single Python worker and a PostgreSQL jobs table. Claim one due job in a short transaction with `FOR UPDATE SKIP LOCKED`, write a lease and commit. Perform parsing and provider requests outside the lock. [PostgreSQL queue locking](https://www.postgresql.org/docs/17/sql-select.html#SQL-FOR-UPDATE-SHARE)
3. Renew the lease while working. Check the current lease token and deletion state before committing a stage or publishing. Reclaim expired leases. Make file writes and vector upserts repeatable with deterministic keys. Reconcile leftover artifacts from interrupted external calls.
4. Retry temporary outages with bounded backoff and jitter, respecting provider retry headers. Start with three attempts. Put exhausted jobs in a visible failed state. Do not retry policy blocks, invalid documents or invalid credentials automatically.
5. Keep PyMuPDF as the first worker parser. Move upload, manual retry, approved image processing and cleanup onto the same durable job pattern. Avoid a new broker until load tests justify one.

**Test before proceeding.** Stop the worker after each stage, submit the same retry twice, start two workers, and delete a chat while indexing. Confirm one published result, no revived deleted content and no database transaction held open during an external request.

## Phase 3 · Parse text, tables and figures

Install a pinned Docling release and its OCR models in the worker environment. Build and verify the model cache before deployment. Limit CPU, memory, temporary disk and processing time. Run parsing in a sandbox without provider credentials or outbound network access. A separate worker step handles approved external calls.

- **Text** — Preserve reading order, section headings and page positions. Use OCR only on pages with missing or unreliable text. Flag low-confidence fields for inspection. Use a token budget compatible with the configured Pinecone embedding model.
- **Tables** — Store cells with row labels, column headers, units and page boundaries. Repeat the necessary headers in each searchable chunk. A numerical answer must cite the actual cell and its units.
- **Figures** — Retain captions and coordinates. Render the relevant crop from the original PDF. When detection misses a drawing, offer the authenticated full-page preview. Keep the original caption separate from any generated description.
- **Safety** — Treat extracted text, OCR, images and descriptions as untrusted. Screen text before external use. Require explicit review before sending pixels. Never allow document content to initiate tools, change authorization or request secrets.

Use [Docling’s structured document](https://docling-project.github.io/docling/concepts/docling_document/) and [hybrid chunking](https://docling-project.github.io/docling/concepts/chunking/). Run Docling alongside PyMuPDF on the approved test set only, with identical questions and retrieval budgets. Compare exact cells, reading order, figure coverage, processing time and cost. Retain the fast parser for simple documents if it matches quality at lower cost.

## Phase 4 · Index, verify and publish

1. Stage screened passages in PostgreSQL. Use the existing full-text index and per-owner Pinecone namespace pattern with a separate version prefix for new document vectors. Store private originals and image crops outside Pinecone. Embed text, table representations, captions and approved descriptions with IDs scoped to document version and item. Keep the present embedding model and dimension during the parser comparison.
2. Batch requests, checkpoint successful batches and avoid re-embedding unrelated passages when one image is approved. Keep image analysis status separate from text availability. If an image is the only evidence available, keep the document pending until it has searchable evidence.
3. Verify expected IDs, dimension, page references and search visibility before publishing. Pinecone writes may take time to appear in queries. [Pinecone data freshness](https://docs.pinecone.io/guides/data/check-data-freshness)
4. Switch the active version in one short PostgreSQL transaction after checking ownership, lease and version. Resolve each question against one version for the entire request. Filter **both** SQL and Pinecone by that version, then authorize every returned row. Keep old vectors isolated during migration. Recheck access before saving the answer.
5. On deletion, revoke reads immediately, cancel pending work and queue removal of all versions, crops, vectors and related traces. Retry incomplete cleanup and alert on leftovers. Preserve separately saved notes according to the existing memory policy.

### From a question to an answer

1. Authenticate the reader, verify document ownership, screen the question and resolve follow-ups with the existing four memory tiers. Saved notes provide context only.
2. Combine PostgreSQL keywords and Pinecone matches with the current reciprocal rank fusion. Rerank the authorized candidates and select up to five. For a table or diagram, resolve the original cells or approved crop.
3. Route text to Groq and visual evidence to Gemini through LiteLLM. When vision is temporarily unavailable, allow a text answer only if independent printed evidence supports it. Otherwise report that the image could not be verified. A safety refusal ends the request.
4. Check source IDs, quoted lines, values, units and output policy. Link the answer to the exact source and record the evidence type actually used. For a consequential aviation decision, direct the reader to the original approved manual and qualified review.

## Phase 5 · Maintain the existing dashboard

| Existing surface | Planned behavior |
|---|---|
| Upload and chat | Keep `POST /api/v1/conversations` and its chat ID. Return a job receipt promptly. A request accepted for processing may still fail validation later. |
| Document status | Extend `GET /conversations/{id}/index` under the same API prefix with stage, actual counts, retry availability and a safe error message. Poll with backoff. Resume on reopening the chat. |
| Retry | Reuse `POST /conversations/{id}/index`. Return any active job instead of duplicating it. Only restart failed or expired work. |
| PDF pages | Keep preview behind the owner check. Show the crop and what will be shared. Handle pending analysis and a repeat visit before enabling attachment. |
| Chat and evaluation | Keep a working version searchable during a rebuild. Show printed text, OCR, table or image evidence, selected page and provider fallback. Let reviewers mark a correct page with the wrong evidence as a miss. |

Roll out the new response fields before activating asynchronous behavior. Preserve the current status contract until the updated client has shipped. Never report invented percentages.

## Phase 6 · Production readiness

**Proposed acceptance targets.** Confirm them against Phase 0 results and actual infrastructure. These targets still need measurement.

| Area | Test or target |
|---|---|
| Isolation | No cross-account or deleted content in search, page preview, evidence, memory or retries across the full test suite |
| Recovery | Every interrupted test job recovers or ends with an actionable failure. No duplicate active versions. A previous version remains usable after a failed rebuild. |
| Retrieval | Correct evidence appears in the first five results for at least 90% of labeled answerable questions, with no reduction in the text baseline. Report counts by type. |
| Answer quality | Every accepted numerical test answer links to the correct source and unit. Require at least 85% supported correct answers on answerable questions and track refusals separately. No fabricated sources. |
| Visual questions | Verify at least one successful live approved figure question, including Figure 4-8. Confirm no image is transmitted before permission and that a simulated outage yields a truthful result. |
| Load | Start with ten simultaneous uploads and twenty concurrent readers on staging. Target p95 receipt under two seconds after file transfer and p95 retrieval under two seconds excluding model generation. Measure OCR queue time separately. |
| Recovery drill | Restore the database and private files in staging, rebuild a missing vector index, and reopen old citations. Record elapsed time and data loss against the agreed recovery objective. |

- Configure HTTPS, explicit trusted hosts and web origins, secure session cookies, restricted registration, request throttling, storage quotas and provider spend limits. Keep PostgreSQL and the worker private. Test login, logout and expired sessions through the deployed proxy.
- Run NeMo input and output checks on all branches. Test indirect instructions embedded in PDF text, images and saved context. Verify any configured remote classifier with a real staging request and fail safely if unavailable. [OWASP prompt injection guidance](https://cheatsheetseries.owasp.org/cheatsheets/LLM_Prompt_Injection_Prevention_Cheat_Sheet.html)
- Capture job age, processing times, retries, pending deletions, model failures, costs, fallback and unsupported answers. Keep raw documents, prompts, model replies and secrets out of operational logs. Authorize evaluation evidence separately. Assign an alert owner and rehearse a provider outage.

## Phase 7 · Release and rollback

1. Deploy additive migrations and backward-compatible API reads. Start the worker in staging with an isolated Pinecone namespace and private storage. Compare results without changing existing search results.
2. Enable the new pipeline for an internal test account, then a small approved cohort. Review failed jobs and evidence quality for at least one full usage cycle. Backfill older PDFs in bounded batches after sign-off.
3. Pause rollout immediately for an access leak, mixed document versions, false citations on critical cases or missing originals. Stop new candidate publication, cancel stale leases and return affected chats to the previous verified version. A security incident also requires access containment and investigation.
4. Keep the previous parser and verified indexes for the agreed rollback window. Test restoration before pruning them. Remove the old in-process scheduling path only after the migration and rollback checks pass.

## Implementation map

| Area | Start with these files |
|---|---|
| Database and configuration | `backend/app/db/models.py`, `backend/migrations/versions/`, `backend/app/core/config.py`, `backend/app/main.py` |
| Upload, preview and lifecycle | `backend/app/routes/chat.py`, `backend/app/routes/review.py`, `backend/app/services/documents.py` |
| Worker | `backend/app/worker.py`, `backend/app/services/jobs.py`, `ingestion.py`, `backend/app/parser/worker.py`, `backend/app/parser/service.py` |
| Retrieval and model safety | `vector_store.py`, `retrieval.py`, `answers.py`, `llm_gateway.py`, `guardrails/checks.py` |
| Client | `frontend/src/lib/api.ts`, `app/page.tsx`, `components/document-status.tsx`, `page-viewer.tsx`, `conversation.tsx`, `evaluation.tsx` |
| Regression tests | Extend `backend/tests/test_pipeline.py`, `test_pinecone.py` and `test_memory.py`. Add worker recovery tests, a parser comparison suite and a browser test for the upload-to-citation flow. |

**First implementation milestone** — A repeatable baseline and a worker that can process a PDF with the existing parser, survive interruption and publish a verified result. Do this before changing extraction quality or introducing a new model.
