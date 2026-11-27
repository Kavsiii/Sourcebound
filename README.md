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

Uncited clauses are never searched. When clauses are in scope, documents and clauses are retrieved as separate pools and the final top-5 keeps at least 2 chunks from each.

### Results — 3 real SAM.gov solicitations, 24 answerable questions

| Config | Hit@5 | MRR |
|---|---:|---:|
| Solicitation only (no library) | 29.2% | 0.215 |
| Library, unscoped (all clauses) | 62.5% | 0.389 |
| **Library scoped to cited clauses (Sourcebound)** | **70.8%** | **0.469** |

Clause-only questions: MRR 0.000 → 0.708. Combined RFP + clause questions remain the weak spot (MRR 0.094). Honest refusal: 6/6. Full breakdown: [`backend/eval/results_govcon.md`](backend/eval/results_govcon.md).

Reproduce: `python scripts/build_clause_library.py && python ingest_cli.py eval/govcon_docs/* && python eval/run_govcon_eval.py --refusal`
