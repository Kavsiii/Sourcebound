# Sourcebound: factory eval results

38 answerable questions over a small plant's documents (eval/factory_docs); top-k = 5.
Per-type columns are hits / questions. Reproduce: `python eval/run_eval.py` (see its docstring).

| Config | Hit@5 | MRR | code_query | code_in_doc | history | plain |
|---|---|---|---|---|---|---|
| Dense only | 42.1% | 0.314 | 3/10 | 0/10 | 5/8 | 8/10 |
| Hybrid (dense + BM25, RRF) | 47.4% | 0.320 | 3/10 | 0/10 | 8/8 | 7/10 |
| Hybrid + rerank | 60.5% | 0.496 | 5/10 | 0/10 | 8/8 | 10/10 |
| + code linking | 92.1% | 0.723 | 10/10 | 7/10 | 8/8 | 10/10 |
| + contextual retrieval | 92.1% | 0.753 | 10/10 | 7/10 | 8/8 | 10/10 |

Misses per config: Dense only: c02, c03, c04, c05, c06, c07, c10, d01, d02, d03, d04, d05, d06, d07, d08, d09, d10, h01, h02, h04, p04, p05; Hybrid (dense + BM25, RRF): c01, c03, c04, c05, c06, c07, c10, d01, d02, d03, d04, d05, d06, d07, d08, d09, d10, p04, p05, p08; Hybrid + rerank: c03, c04, c05, c07, c10, d01, d02, d03, d04, d05, d06, d07, d08, d09, d10; + code linking: d08, d09, d10; + contextual retrieval: d08, d09, d10

Honest refusal on unanswerable questions: 6/6.
