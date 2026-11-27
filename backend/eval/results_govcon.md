# Sourcebound — GovCon Retrieval Eval

24 answerable questions over 3 real SAM.gov solicitations · top-k = 5 · FAR 52 + DFARS 252 from eCFR 2026-11-19 · hybrid + rerank.

| Config | Hit@5 | MRR |
|---|---:|---:|
| Solicitation only (no library) | 29.2% | 0.215 |
| Library, unscoped (all clauses) | 62.5% | 0.389 |
| **Library scoped to cited clauses (Sourcebound)** | 70.8% | 0.469 |

### MRR by question type

| Type | rfp_only | library_unscoped | library_scoped |
|---|---:|---:|---:|
| clause_only | 0.000 | 0.500 | 0.708 |
| combined | 0.000 | 0.062 | 0.094 |
| rfp_only | 0.646 | 0.604 | 0.604 |

**Honest refusal:** 100% of 6 unanswerable questions.

Reproduce: `python scripts/build_clause_library.py && python ingest_cli.py eval/govcon_docs/*.pdf && python eval/run_govcon_eval.py`
