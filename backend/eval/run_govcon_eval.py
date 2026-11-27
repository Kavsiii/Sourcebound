"""GovCon eval: does scoping retrieval to a solicitation's cited clauses help?

Configs (all hybrid_rerank, top-5):
  rfp_only          doc_ids=[rfp], no clauses           (baseline: no library)
  library_unscoped  doc_ids=[rfp] + every library clause
  library_scoped    resolve_scope([rfp])                (Sourcebound)

Metric per case: rank of each gold span = first top-5 chunk containing it.
Hit@5 = all spans found; RR = 1 / max(ranks), 0 if any span missing.

    python eval/run_govcon_eval.py               # retrieval only (free)
    python eval/run_govcon_eval.py --refusal     # + honest-refusal check (needs LLM key)
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path

EVAL_DIR = Path(__file__).parent
sys.path.insert(0, str(EVAL_DIR.parent))
sys.path.insert(0, str(EVAL_DIR))

from app.ingestion import clauses  # noqa: E402
from app.retrieval import store  # noqa: E402
from app.retrieval.pipeline import retrieve  # noqa: E402
from run_eval import _first_hit_rank  # noqa: E402

DATASET = EVAL_DIR / "govcon_dataset.json"
RESULTS = EVAL_DIR / "results_govcon.md"
CONFIGS = ["rfp_only", "library_unscoped", "library_scoped"]
TOP_K = 5


def scope_for(
    config: str, rfp_id: str, all_clause_ids: list[str]
) -> tuple[list[str], list[str], dict[str, list[str]] | None]:
    if config == "rfp_only":
        return [rfp_id], [], None
    s = clauses.resolve_scope([rfp_id])
    if config == "library_unscoped":
        # Same pipeline (incl. back-links); only the clause scope differs.
        return [rfp_id], all_clause_ids, s.backlinks
    return s.doc_ids, s.clause_ids, s.backlinks


def case_rr(chunks, golds: list[str]) -> tuple[float, bool]:
    ranks = [_first_hit_rank(chunks, g) for g in golds]
    if not ranks or None in ranks:
        return 0.0, False
    return 1.0 / max(ranks), True


def run(cases: list[dict], doc_ids: dict[str, str], all_clause_ids: list[str]) -> dict:
    answerable = [c for c in cases if not c.get("unanswerable")]
    types = sorted({c["type"] for c in answerable})
    out: dict = {}
    for config in CONFIGS:
        rrs, hits = [], 0
        by_type: dict[str, list[float]] = {t: [] for t in types}
        hits_by_type: dict[str, list[int]] = {t: [] for t in types}
        for case in answerable:
            d, cl, bl = scope_for(config, doc_ids[case["doc"]], all_clause_ids)
            chunks = retrieve(
                case["question"], mode="hybrid_rerank", top_k=TOP_K,
                doc_ids=d, clause_ids=cl, backlinks=bl,
            )
            rr, hit = case_rr(chunks, case["gold_substrings"])
            rrs.append(rr)
            by_type[case["type"]].append(rr)
            hits_by_type[case["type"]].append(int(hit))
            hits += int(hit)
        out[config] = {
            "hit_at_5": hits / len(answerable),
            "mrr": statistics.mean(rrs),
            "mrr_by_type": {t: statistics.mean(v) for t, v in by_type.items() if v},
            "hits_by_type": {t: (sum(v), len(v)) for t, v in hits_by_type.items() if v},
            "n": len(answerable),
        }
    return out


def run_refusal(cases: list[dict], doc_ids: dict[str, str]) -> dict:
    from app.generation.answer import _NOT_FOUND, generate_answer

    unanswerable = [c for c in cases if c.get("unanswerable")]
    correct = 0
    for case in unanswerable:
        s = clauses.resolve_scope([doc_ids[case["doc"]]])
        chunks = retrieve(
            case["question"], mode="hybrid_rerank", top_k=TOP_K,
            doc_ids=s.doc_ids, clause_ids=s.clause_ids, backlinks=s.backlinks,
        )
        resp = generate_answer(case["question"], chunks)
        correct += int((not resp.grounded) or _NOT_FOUND.lower() in resp.answer.lower())
    return {
        "refusal_accuracy": correct / len(unanswerable) if unanswerable else 0.0,
        "n": len(unanswerable),
    }


def write_report(res: dict, refusal: dict | None, ecfr_date: str, n_docs: int) -> None:
    label = {
        "rfp_only": "Solicitation only (no library)",
        "library_unscoped": "Library, unscoped (all clauses)",
        "library_scoped": "**Library scoped to cited clauses (Sourcebound)**",
    }
    n = res["library_scoped"]["n"]
    lines = [
        "# Sourcebound — GovCon Retrieval Eval", "",
        f"{n} answerable questions over {n_docs} real SAM.gov solicitations · top-k = {TOP_K} · "
        f"FAR 52 + DFARS 252 from eCFR {ecfr_date} · hybrid + rerank.", "",
        "| Config | Hit@5 | MRR |", "|---|---:|---:|",
    ]
    for c in CONFIGS:
        lines.append(f"| {label[c]} | {res[c]['hit_at_5']:.1%} | {res[c]['mrr']:.3f} |")
    types = sorted(res["library_scoped"]["mrr_by_type"])
    lines += [
        "", "### Hit@5 by question type", "",
        "| Type | " + " | ".join(CONFIGS) + " |", "|---|" + "---:|" * len(CONFIGS),
    ]
    for t in types:
        lines.append(f"| {t} | " + " | ".join(
            "{}/{}".format(*res[c]["hits_by_type"].get(t, (0, 0))) for c in CONFIGS) + " |")
    lines += [
        "", "### MRR by question type", "",
        "| Type | " + " | ".join(CONFIGS) + " |", "|---|" + "---:|" * len(CONFIGS),
    ]
    for t in types:
        lines.append(
            f"| {t} | " + " | ".join(f"{res[c]['mrr_by_type'].get(t, 0):.3f}" for c in CONFIGS) + " |"
        )
    if refusal:
        lines += [
            "", f"**Honest refusal:** {refusal['refusal_accuracy']:.0%} of "
            f"{refusal['n']} unanswerable questions.",
        ]
    lines += [
        "", "Reproduce: `python scripts/build_clause_library.py && "
        "python ingest_cli.py eval/govcon_docs/* && python eval/run_govcon_eval.py`",
    ]
    RESULTS.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--refusal", action="store_true", help="also score honest refusal (needs LLM key)")
    args = ap.parse_args()

    data = json.loads(DATASET.read_text(encoding="utf-8"))
    index = clauses.load_clause_index()
    if not index:
        print("clause library missing: run scripts/build_clause_library.py first", file=sys.stderr)
        return 1
    doc_ids = {d.doc_name: d.doc_id for d in store.list_documents()}
    wanted = {c["doc"] for c in data["cases"]}
    missing = wanted - doc_ids.keys()
    if missing:
        print(f"not ingested: {sorted(missing)}", file=sys.stderr)
        return 1
    all_clause_ids = [v["doc_id"] for v in index["clauses"].values()]

    res = run(data["cases"], doc_ids, all_clause_ids)
    refusal = run_refusal(data["cases"], doc_ids) if args.refusal else None
    write_report(res, refusal, index["ecfr_date"], len(wanted))
    for c in CONFIGS:
        print(f"{c:18s} Hit@5={res[c]['hit_at_5']:.1%}  MRR={res[c]['mrr']:.3f}")
    print(f"report -> {RESULTS}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
