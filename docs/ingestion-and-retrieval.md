# How a PDF becomes a cited answer

## From upload to search

Next.js runs on port 4000. FastAPI runs on port 7000. A separate worker claims jobs from PostgreSQL. Each conversation belongs to one account and one PDF. See [Running Polaris](operations.md) for startup and recovery.

```mermaid
flowchart TD
    U[Choose a PDF] --> V[Check login, signature, size and quota]
    V --> Q[(PostgreSQL quarantine, version and job)]
    Q --> R[Return receipt and show progress]
    Q --> W[Worker claims a short lease]
    W --> M[Check digest and scan in production]
    M --> D[Docling layout and OCR]
    D --> T[Text blocks, captions and table rows]
    D --> F[Private original, embedded pictures and rendered crops]
    T --> N[Run local NeMo rules and prompt guard]
    N --> S[(PostgreSQL exact evidence and keyword index)]
    S --> I[Pinecone embedding batches]
    I --> A[Verify IDs and search visibility]
    A --> P[Publish searchable version]
    F --> B[Reader previews and approves a page]
    B --> G[Gemini describes the approved page]
    G --> N
```

1. The API checks the owner and accepts a PDF up to 10 MB. A single transaction saves the original bytes, its checksum, a version and the pending job. A repeated request with the same owner, upload key and content returns the same receipt. The browser can reload during processing.
2. The worker checks the original and runs the parser with a time limit. Production requires a scanner and a separate parser service. Local development uses a subprocess. PyMuPDF validates the page count and renders previews. This installation uses Docling for reading order, scanned text and structured tables. Documents are limited to 80 pages and 18,000 characters per page.
3. NeMo rules and a local classifier check extracted text before publication. The worker groups neighboring paragraphs within a section, preserves table cells, and saves the original page reference and coordinates when available. SQL provides keyword search. Screenshots and original PDFs stay in private storage. The vector index stores embeddings and references.
4. On a first upload, local search can use screened text while vectors are being built. The worker checkpoints embedding batches and checks visibility before reporting a verified index. A rebuild keeps the previous version active until the candidate passes. A failed rebuild leaves the old results accessible. Expired leases allow another worker to pick up interrupted work.
5. For visual questions, open **PDF pages**, review the entire page and choose **Analyze with Gemini**. The worker sends the approved rendering. A successful description becomes a separate visual passage. Later questions can send that approved page again. A vision failure leaves the text accessible. A new version requires new approval.

## How a question is answered

```mermaid
flowchart LR
    Q[Question] --> O[Check access and screen input locally]
    O --> M[Resolve follow-up from memory]
    M --> L[PostgreSQL keywords]
    M --> D[Pinecone semantic search]
    L --> H[Reciprocal rank fusion]
    D --> H
    H --> E[Rerank and check up to five sources]
    E --> T[Groq for text]
    E --> V[Gemini for a reviewed image]
    V -->|temporary error with printed evidence| T
    T --> C[Validate source IDs, numbers and output]
    T -->|temporary error| B[Configured NVIDIA text model]
    B --> C
    V --> C
    C --> Z[Save answer and review details]
```

The two rankings contribute reciprocal scores with a constant of 60. A deterministic second pass considers word coverage, adjacent words, exact identifiers, explicitly selected pages and visual relevance. The model receives a small set of numbered source lines. The server retrieves the quotation for each cited line. It rejects missing line IDs and numeric values absent from cited printed evidence. It can calculate an absolute change and percentage from two cited operands using decimal arithmetic. These checks cannot prove every qualitative claim.

**Fallback.** A timeout, rate limit or temporary vision outage permits one text-only Groq attempt using original text from the same page. A policy refusal, malformed reply or configuration problem stops the request. A failed first-time page analysis can be retried from the viewer. When Groq has a temporary failure, the configured NVIDIA model gets one text-only attempt with the same numbered sources. Both models go through the same citation, number, unit and output checks. If both text requests fail temporarily, the interface returns a labeled excerpt for a text question. A question with an unavailable image and no verified alternative receives an error or an insufficient evidence message. The local detector runs independently of provider keys. A blocked request never triggers model fallback.

**Evaluation.** Each saved question records its keyword, semantic, combined and reranked page lists. Reviewers can read up to five retrieved passages, see the cited pages, compare timings and mark a response helpful or missed. Enter an expected page to measure first-five hit count and mean reciprocal rank across labeled turns. A correct page can still contain the wrong evidence type. Review the original page before marking an answer correct.

## Verification

Local development runs the parser as a separate process. See [the operations guide](operations.md#before-any-production-use) for isolation, storage and verification requirements before opening access.

The release test for the FAA chapter includes Figure 4-8 on PDF page 9. Inspect the arrow in the original preview, approve that page, then check the answer and the recorded model route. A correct page number alone is insufficient. Record separate results for printed facts, table rows, scanned text and images.

## Implementation references

- [PostgreSQL 17 row locking for job queues](https://www.postgresql.org/docs/17/sql-select.html#SQL-FOR-UPDATE-SHARE)
- [Docling document structure](https://docling-project.github.io/docling/concepts/docling_document/)
- [Docling hierarchy and hybrid chunking](https://docling-project.github.io/docling/concepts/chunking/)
- [LiteLLM Gemini adapter](https://docs.litellm.ai/docs/providers/gemini)
- [Prompt Injection Guard Small model card and limits](https://huggingface.co/Horizon-Labs/prompt-injection-guard-small/blob/e06f9626dc214338093993e1ac7a6bc687b1a555/README.md)
