⚠️  WORK IN PROGRESS!

## GovCon: solicitations + the FAR/DFARS clauses they cite

Upload a federal solicitation (PDF/DOCX). Sourcebound detects every FAR/DFARS clause it cites by number, and answers cite **both** the RFP page and the exact clause text — with an **Open on eCFR** link and a note when the RFP cites an older dated version.

### Setup

```bash
docker compose up -d                                  # Qdrant
cd backend
python scripts/build_clause_library.py                # FAR 52 + DFARS 252 from eCFR (one-time, minutes on CPU)
# restart the API so its in-memory BM25 index includes the clauses
```

### Retrieval scope

| `doc_ids` in the request | Searched |
|---|---|
| list (selected docs) | those docs + the clauses they cite |
| `null` (nothing selected) | every user doc + clauses cited by any doc |

Uncited clauses are never searched. When clauses are in scope, documents and clauses are retrieved as separate pools, the final top-5 keeps at least 2 chunks from each, and the RFP row that cites the top clause (recorded at ingest) is pulled in if the reranker dropped it.

### Results — 3 real SAM.gov solicitations, 24 answerable questions

| Config | Hit@5 | MRR |
|---|---:|---:|
| Solicitation only (no library) | 29.2% | 0.215 |
| Library, unscoped (all clauses) | 66.7% | 0.397 |
| **Library scoped to cited clauses (Sourcebound)** | **79.2%** | **0.485** |

Clause-only questions: 0/8 → 8/8 in the top-5 (MRR 0.000 → 0.708). Combined "does the RFP require X, and what does X say?" questions: 0/8 → 5/8. Honest refusal: 6/6. Full breakdown: [`backend/eval/results_govcon.md`](backend/eval/results_govcon.md).

Reproduce: `python scripts/build_clause_library.py && python ingest_cli.py eval/govcon_docs/* && python eval/run_govcon_eval.py --refusal`
