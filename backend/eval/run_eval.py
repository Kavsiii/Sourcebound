"""Factory eval: what each retrieval stage buys on a real plant's documents.

Corpus: eval/factory_docs — real Siemens V20 + ELGi EN11 manuals (fetched by
fetch_manuals.py), real Grbl docs, synthetic plant documents. Questions:
eval/dataset.json (types: code_query, code_in_doc, history, plain, unanswerable).

The corpus is indexed twice, into separate Qdrant collections and data dirs (the
app's own data is never touched):
  * plain — chunks as-is
  * ctx   — Contextual Retrieval: an LLM sentence situating each chunk is
            prepended before embedding/BM25/rerank (cached in eval/context_cache.json,
            so re-runs and CI make no LLM calls)

Configs compared (Hit@5 / MRR on answerable questions):
  dense → hybrid → hybrid+rerank → + code linking → + contextual retrieval

    python eval/fetch_manuals.py            # once: real manuals (not committed)
    python eval/run_eval.py --ingest        # index both variants (ctx needs an LLM key unless cached)
    python eval/run_eval.py                 # retrieval metrics → eval/results.md
    python eval/run_eval.py --refusal       # + honest-refusal check on unanswerable Qs (needs LLM)
    python eval/run_eval.py --gate 0.85     # exit 1 if the full pipeline's Hit@5 is below 85% (CI)
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
from pathlib import Path

EVAL_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(EVAL_DIR.parent))

DOCS = EVAL_DIR / "factory_docs"
DATASET = EVAL_DIR / "dataset.json"
RESULTS = EVAL_DIR / "results.md"
WORK = EVAL_DIR / ".work"
TOP_K = 5

# (label, index variant, retrieval mode, code linking on?)
CONFIGS = [
    ("Dense only", "plain", "dense", False),
    ("Hybrid (dense + BM25, RRF)", "plain", "hybrid", False),
    ("Hybrid + rerank", "plain", "hybrid_rerank", False),
    ("+ code linking", "plain", "hybrid_rerank", True),
    ("+ contextual retrieval", "ctx", "hybrid_rerank", True),
]
FULL = CONFIGS[-1][0]


def use_variant(variant: str) -> None:
    """Point the app's settings at this variant's collection + data dir."""
    os.environ["SOURCEBOUND_COLLECTION"] = f"sourcebound_eval_{variant}"
    os.environ["UPLOAD_DIR"] = str(WORK / variant / "uploads")
    os.environ["CONTEXTUAL_RETRIEVAL"] = "true" if variant == "ctx" else "false"
    os.environ["CONTEXT_CACHE"] = str(EVAL_DIR / "context_cache.json")
    from app.config import get_settings
    from app.retrieval import bm25, store

    get_settings.cache_clear()
    store.get_client.cache_clear()
    bm25.invalidate()


def doc_paths() -> list[Path]:
    return sorted(p for p in DOCS.iterdir() if p.suffix.lower() in {".pdf", ".md", ".docx", ".txt"})


def ingest(variant: str) -> None:
    use_variant(variant)
    from app.service import ingest_file

    for p in doc_paths():
        info = ingest_file(str(p), p.name, p.read_bytes())
        print(f"[{variant}] {p.name}: {info.chunks} chunks, codes {info.codes_linked}/{info.codes_mentioned} linked")


def doc_id_for(name: str) -> str:
    from app.ingestion.chunker import new_doc_id

    return new_doc_id(name, (DOCS / name).read_bytes())


def check_gold(cases: list[dict]) -> None:
    """Every gold span must exist somewhere in the indexed corpus, or the case is broken."""
    from app.retrieval.store import scroll_all_chunks

    texts = [c.text.lower() for c in scroll_all_chunks()]
    missing = [c["id"] for c in cases if not any(c["gold_substring"].lower() in t for t in texts)]
    if missing:
        raise SystemExit(f"gold span not in corpus for: {missing}")


def run(cases: list[dict]) -> dict:
    from app.config import get_settings
    from app.ingestion import codes
    from app.retrieval.pipeline import retrieve

    out: dict[str, dict] = {}
    checked: set[str] = set()
    for label, variant, mode, linking in CONFIGS:
        use_variant(variant)
        if variant not in checked:
            check_gold(cases)
            checked.add(variant)
        per_type: dict[str, list[float]] = {}
        misses: list[str] = []
        for case in cases:
            doc_ids = [doc_id_for(case["doc"])] if case.get("doc") else None
            links = (
                codes.resolve_links(case["question"], doc_ids, get_settings().max_linked_chunks)
                if linking else None
            )
            hits = retrieve(case["question"], mode=mode, top_k=TOP_K, doc_ids=doc_ids, links=links)
            gold = case["gold_substring"].lower()
            rank = next((i for i, rc in enumerate(hits, 1) if gold in rc.chunk.text.lower()), None)
            per_type.setdefault(case["type"], []).append(1.0 / rank if rank else 0.0)
            if not rank:
                misses.append(case["id"])
        rrs = [rr for v in per_type.values() for rr in v]
        out[label] = {
            "hit": sum(rr > 0 for rr in rrs) / len(rrs),
            "mrr": statistics.mean(rrs),
            "hit_by_type": {t: (sum(r > 0 for r in v), len(v)) for t, v in per_type.items()},
            "misses": misses,
        }
        print(f"{label:30s} Hit@5 {out[label]['hit']:.1%}  MRR {out[label]['mrr']:.3f}  misses {misses}")
    return out


def run_refusal(cases: list[dict]) -> tuple[int, int]:
    from app.config import get_settings
    from app.generation.answer import _NOT_FOUND, generate_answer
    from app.ingestion import codes
    from app.retrieval.pipeline import retrieve

    use_variant(CONFIGS[-1][1])
    ok = 0
    for case in cases:
        links = codes.resolve_links(case["question"], None, get_settings().max_linked_chunks)
        resp = generate_answer(case["question"], retrieve(case["question"], top_k=TOP_K, links=links))
        refused = (not resp.grounded) or _NOT_FOUND.lower() in resp.answer.lower()
        ok += refused
        print(f"  {case['id']} refused={refused}  {resp.answer[:90]!r}")
    return ok, len(cases)


def write_report(results: dict, types: list[str], n: int, refusal: tuple[int, int] | None) -> None:
    head = "| Config | Hit@5 | MRR | " + " | ".join(types) + " |"
    lines = [
        "# Sourcebound: factory eval results",
        "",
        f"{n} answerable questions over a small plant's documents (eval/factory_docs); top-k = {TOP_K}.",
        "Per-type columns are hits / questions. Reproduce: `python eval/run_eval.py` (see its docstring).",
        "",
        head,
        "|" + "---|" * (3 + len(types)),
    ]
    for label, r in results.items():
        cells = [f"{r['hit_by_type'][t][0]}/{r['hit_by_type'][t][1]}" for t in types]
        lines.append(f"| {label} | {r['hit']:.1%} | {r['mrr']:.3f} | " + " | ".join(cells) + " |")
    lines += ["", "Misses per config: " + "; ".join(f"{k}: {', '.join(v['misses']) or 'none'}" for k, v in results.items())]
    if refusal:
        lines += ["", f"Honest refusal on unanswerable questions: {refusal[0]}/{refusal[1]}."]
    RESULTS.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {RESULTS}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ingest", nargs="*", choices=["plain", "ctx"],
                    help="(re)index the corpus; no value = both variants")
    ap.add_argument("--refusal", action="store_true", help="also check honest refusal (needs LLM)")
    ap.add_argument("--gate", type=float, help="fail if the full pipeline's Hit@5 is below this (0-1)")
    args = ap.parse_args()

    all_cases = json.loads(DATASET.read_text(encoding="utf-8"))["cases"]
    cases = [c for c in all_cases if not c.get("unanswerable")]
    if args.ingest is not None:
        for variant in args.ingest or ("plain", "ctx"):
            ingest(variant)
    results = run(cases)
    refusal = run_refusal([c for c in all_cases if c.get("unanswerable")]) if args.refusal else None
    types = [t for t in ("code_query", "code_in_doc", "history", "plain") if t in results[FULL]["hit_by_type"]]
    write_report(results, types, len(cases), refusal)
    if args.gate is not None and results[FULL]["hit"] < args.gate:
        print(f"GATE FAILED: {FULL} Hit@5 {results[FULL]['hit']:.1%} < {args.gate:.0%}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
