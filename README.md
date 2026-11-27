# Sourcebound: a factory knowledge copilot with page-level citations

Feed it a plant's documents (machine manuals, design specs, material datasheets, BOMs, SOPs, QC plans, repair logs) and ask questions. Every answer cites the exact page, click-through opens the source with the passage highlighted, and when the documents don't cover a question it says so.

The part generic "chat with your docs" tools miss: **factory documents point at each other by code.** An operator asks *"CV-02 shows A922, what now?"*; a design spec says *"Material: EN8"*; a repair log says *"replaced BRG-6205-2RS"*. The explanation lives in another file: the drive manual's alarm table, the material datasheet, the bearing datasheet. Sourcebound finds where each code is **defined** in whatever you upload and links every **mention** to it, so the answer cites both *where it's used* and *what it means*.

> Inspired by a real itch from Razorpay's *Fix My Itch* list: "Why do factory owners wait days for industrial repair technicians?"

## Results

38 answerable questions + 6 unanswerable, top-5 retrieval, real run:

| Config | Hit@5 | MRR | code question | code in a selected doc | plant history | plain |
|---|---:|---:|---:|---:|---:|---:|
| Dense only (typical demo) | 42.1% | 0.314 | 3/10 | 0/10 | 5/8 | 8/10 |
| Hybrid (dense + BM25, RRF) | 47.4% | 0.320 | 3/10 | 0/10 | 8/8 | 7/10 |
| Hybrid + rerank | 60.5% | 0.496 | 5/10 | 0/10 | 8/8 | 10/10 |
| + code linking | 92.1% | 0.723 | 10/10 | 7/10 | 8/8 | 10/10 |
| **+ Contextual Retrieval (Sourcebound)** | **92.1%** | **0.753** | **10/10** | **7/10** | **8/8** | **10/10** |

Honest refusal on unanswerable questions: 6/6. Code linking is the big jump: questions about a code a selected document only *mentions* ("how strong is this bracket's material?" → EN8 datasheet) go from 0/10 to 7/10, with no regressions elsewhere. Known miss (3/10): questions that point at a log entry by date ("the warning logged on 21 March") without naming the code; that needs an LLM hop that reads the log row first. Caveat: the linking heuristics were tuned while looking at this eval, so treat the numbers as optimistic until a held-out set exists.

Corpus: real **Siemens SINAMICS V20** drive manual (404 pages), real **ELGi EN 11** compressor manual, real **Grbl v1.1** CNC docs, plus synthetic documents for a fictional Pune plant (design spec, BOM, datasheets, SOPs, QC plan, maintenance log), written **before** the questions. Full table and per-question misses: [`backend/eval/results.md`](backend/eval/results.md). CI re-runs the eval on every push and fails the build if the full pipeline drops below the gate ([`.github/workflows/eval.yml`](.github/workflows/eval.yml)).

## How it works

```
upload ─► load pages ─► chunk (~256 tok) ─► Contextual Retrieval: 1 LLM sentence per chunk
                                          ─► bge-large embed ─► Qdrant
                                          ─► code index: which chunks DEFINE / MENTION each code

question ─► codes in question + codes in the top hits ─► their definition chunks ────────────┐
         ─► dense (bge-large) + BM25 ─► RRF ─► top 20 ───────────────────────────────────────┴► bge-reranker-v2-m3
         ─► top 5 (2 slots kept for linked definitions) + back-link to where the code is used ─► LLM answer with [n] citations
```

- **Hybrid retrieval.** Dense embeddings catch meaning, BM25 catches exact codes like `SV0401`, RRF fuses the two, and a local cross-encoder reranks.
- **Code linking** ([`app/ingestion/codes.py`](backend/app/ingestion/codes.py)). Definitions are found from table rows, lines that start with a code, headings, and file names. No curated library: whatever the plant uploads becomes the library, and codes nobody defines (`M6`, `A4`) are ignored.
- **Contextual Retrieval** ([`app/ingestion/contextual.py`](backend/app/ingestion/contextual.py)). A cheap model writes one sentence situating each chunk ("Table of CV-02 fault codes with operator actions…"), batched 12 chunks per call and cached.
- **Honest refusal**, follow-up condensing for multi-turn chat, a "How this answer was found" inspector (dense / BM25 / RRF / rerank / linked), and per-document summaries.

Stack: FastAPI · Qdrant · sentence-transformers (bge-large-en-v1.5, bge-reranker-v2-m3, local CPU) · rank-bm25 · LiteLLM router (Groq gpt-oss → Gemini Flash → Gemini Flash Lite fallback) · React + Vite + shadcn/ui · pdf.js.

## Run locally

Needs Docker, Python 3.11, Node 20, about 5 GB free RAM, and a free Groq key (Gemini optional as fallback).

```bash
cp .env.example .env                       # add GROQ_API_KEY (and GEMINI_API_KEY)
docker compose up -d                       # Qdrant
cd backend && uv venv && source .venv/bin/activate && uv pip install -r requirements-dev.txt
uvicorn app.api.main:app --reload          # http://localhost:8000
# in a second terminal:
cd frontend && npm install && npm run dev  # http://localhost:5173
```

Reproduce the eval:

```bash
cd backend
python eval/fetch_manuals.py               # Siemens + ELGi manuals (not committed: copyrighted)
python eval/run_eval.py --ingest           # index the corpus twice (with/without Contextual Retrieval), then score
python eval/run_eval.py --refusal          # + honest-refusal check (needs an LLM key)
python eval/run_multiturn_eval.py          # follow-up condensing: raw vs condensed query
```

## Docs

Product and technical docs live in [`docs/`](docs/):

- [`docs/PRD.md`](docs/PRD.md): what it does, feature by feature, and what is out of scope.
- [`docs/TRD.md`](docs/TRD.md): what it is built on, how it is hosted, and decisions still open.
- [`docs/APP_FLOW.md`](docs/APP_FLOW.md): every screen and click, including what happens when something fails.

**Rule:** any change that adds or changes a feature updates the relevant `docs/` file in the same commit or PR. A change whose docs are out of date is not done.
