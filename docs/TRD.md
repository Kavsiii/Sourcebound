# Sourcebound

Technical requirements · version 1

The tools it's built on, decided once and written down, so nobody is guessing halfway through.

## Stack

| Area | Choice | Why, in plain English |
|---|---|---|
| Backend API | FastAPI on Python 3.11 (`backend/app/api/main.py`) | One small service handles uploads, document lists, and questions, and can stream answers as they are written. |
| Frontend | React 19 + Vite + Tailwind + shadcn/ui (`frontend/`) | A single-page app; Vite proxies `/api` to the backend in development. |
| Frontend state | zustand (saved to the browser's localStorage) and TanStack Query | Chats survive a page reload without a server-side database; server data is fetched and refreshed in one place. |
| Vector database | Qdrant: Docker locally (`docker-compose.yml`), Qdrant Cloud for the hosted demo | Stores each chunk's vector and its text, page and document id, so meaning-based search and document filtering happen in one place. |
| Keyword search | rank-bm25, held in memory | Catches exact codes like `SV0401` that meaning-based search misses. Rebuilt from Qdrant after any upload or delete. |
| Embeddings | `BAAI/bge-large-en-v1.5`, run locally on CPU | No per-query cost and no document text sent out for search. |
| Reranker | `BAAI/bge-reranker-v2-m3`, run locally on CPU | Re-scores the top 20 candidates so the best 5 reach the answer. |
| Answer model | LiteLLM router (`backend/shared/llm.py`): `groq/openai/gpt-oss-120b`, then `gemini/gemini-3.5-flash`, then `gemini/gemini-3.1-flash-lite` | Free tiers with separate rate limits; if one is exhausted the next takes over. |
| Small-task model | `groq/openai/gpt-oss-20b` (`REWRITE_MODEL`) | Cheap calls: rewriting follow-ups, document summaries, and Contextual Retrieval sentences. |
| Document reading | pypdf, python-docx | Keeps PDF page numbers, which are what citations point to. DOCX, TXT and MD are split into "parts" of about 4,000 characters. |
| Chunking | About 256 tokens per chunk, 15% overlap (tiktoken) | Smaller chunks gave more precise page citations on this corpus than the ~400-token starting point. Tunable with `CHUNK_TOKENS`. |
| Original files | Backend disk: `backend/data/uploads/{doc_id}{ext}` | Lets a citation open the original file. |
| Per-document extras | Backend disk: `backend/data/meta/{doc_id}.json` | Summary, suggested questions and code index live beside Qdrant, not copied onto every chunk. |
| PDF viewer | react-pdf (pdf.js), loaded only when a citation is first opened | pdf.js is about 1 MB, so the first page load stays light. |
| Hosting | Backend: Hugging Face Space, Docker, free CPU tier (`deploy/hf-space/`), read-only. Frontend: Vercel. | Free hosting. The Space pulls code from the GitHub repo at build time. |
| Logging in | None | Not built. Anyone with the URL can use every endpoint the deployment allows. Browser access is limited to the origins in `CORS_ORIGINS`. |
| Backups | TBD | Nothing in the code schedules backups. Qdrant data sits in the `qdrant_storage` Docker volume and uploads sit on the backend's disk. `backend/scripts/copy_collection.py` copies a collection to another Qdrant once, by hand. |
| Tracing | Langfuse (optional) | Each LLM and retrieval call is traced when Langfuse keys are set; without them, tracing does nothing. |
| Tests and CI | pytest (`backend/tests/`), GitHub Actions (`.github/workflows/eval.yml`) | Unit tests plus the retrieval eval run on every push to `main` and every pull request; the build fails below 85% Hit@5. |

## How a question is answered

1. If there is chat history, the follow-up is rewritten into a standalone question (`generation/rewrite.py`). First questions skip this.
2. Codes named in the question are matched to the chunks that define them, in any document (`ingestion/codes.py`). Codes nobody defines are ignored.
3. Meaning-based search (top 20) and keyword search (top 20) run, and their rankings are merged with Reciprocal Rank Fusion (k = 60).
4. The top 20 merged chunks, plus up to 24 linked definition chunks, are reranked. Codes found inside the top hits (for example "Material: EN8" in a selected spec) pull in their own definitions too (a second hop).
5. The final 5 keep at least 2 slots for linked definitions when there are any, and one slot may go to where the top linked code is used (for example the repair-log row).
6. The answer model writes an answer using only those 5 sources, citing them as [n]. Only markers it actually used become citations.

At upload, each chunk also gets one LLM-written sentence that places it in its document (Contextual Retrieval, batches of 12, cached). That sentence is used for search and reranking but never shown.

## API

| Method and path | What it does |
|---|---|
| `GET /health` | Qdrant status, chunk count, whether models are loaded, whether the server is read-only. |
| `POST /ingest` | Upload one or more files (multipart field `files`). 403 when read-only. |
| `GET /documents` | List documents with summary, suggested questions and code counts. |
| `DELETE /documents/{doc_id}` | Delete a document's chunks, file and extras. 403 when read-only. |
| `GET /documents/{doc_id}/file` | Serve the original file for the viewer. |
| `POST /ask` | Ask and get the full answer as JSON. |
| `POST /ask/stream` | Ask and get Server-Sent Events: `meta`, `sources`, `trace` (if asked for), `token` (repeated), `done`. The frontend uses this one. |

Interactive API docs are served at `/docs` by FastAPI.

## Settings

Every setting is read from `.env` (see [`.env.example`](../.env.example)) with the defaults in `backend/app/config.py`. Retrieval defaults: `dense_top_k` 20, `bm25_top_k` 20, `rrf_k` 60, `rerank_candidates` 20, `final_top_k` 5, `max_linked_chunks` 24, `link_min_slots` 2.

## Connects to

- Groq API and Google AI Studio (Gemini) for LLM calls.
- Qdrant (local Docker) or Qdrant Cloud for vectors.
- Hugging Face Hub, to download the embedding and reranker models on first run or at image build.
- Langfuse, optional, for tracing.
- GitHub, which the Hugging Face Space pulls code from at build time.
- Vercel, which hosts the frontend for the demo.

## Decisions still needed

- **Demo data for Docker builds.** Both `backend/Dockerfile` and `deploy/hf-space/Dockerfile` copy `backend/demo_data/`, which `app/seed.py` restores at startup. That folder is not in the repo (its earlier contents were removed in commit `d06522e`), so both image builds stop at that step. Either commit factory demo data there or drop the copy step.
- **Backups.** TBD: whether and how often Qdrant data and uploaded files are backed up.
- **Access control.** TBD: whether a non-demo deployment needs logins before uploads and deletes are open to anyone with the URL.
