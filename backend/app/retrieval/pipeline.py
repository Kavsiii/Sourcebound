"""Hybrid retrieval: dense + BM25 → RRF merge → cross-encoder rerank → top-k.

This is Sourcebound's differentiator over naive top-k RAG. Three modes are
exposed so the eval harness can quantify the lift from each stage:

  * ``dense``            — baseline: dense vectors only (what most demos ship)
  * ``hybrid``           — dense + BM25 fused with RRF (no rerank)
  * ``hybrid_rerank``    — full pipeline (default): fusion + cross-encoder
"""
from __future__ import annotations

import time
from typing import Callable, Literal

from ..config import get_settings
from ..models import Chunk, RetrievalTrace, RetrievedChunk, TraceEntry
from ..tracing_compat import observe  # thin re-export, keeps imports tidy
from . import bm25, rerank
from .embeddings import embed_query
from .store import dense_search, get_chunks

Mode = Literal["dense", "hybrid", "hybrid_rerank"]


def _rrf_merge(
    ranked_lists: list[list[RetrievedChunk]], rrf_k: int
) -> list[RetrievedChunk]:
    """Reciprocal Rank Fusion: score = Σ 1/(k + rank).

    RRF combines rankings without needing the scores to be on the same scale
    (cosine vs BM25 are not comparable), which is exactly why it's the right
    merge for dense + lexical.
    """
    scores: dict[str, float] = {}
    best: dict[str, RetrievedChunk] = {}
    for ranked in ranked_lists:
        for rank_pos, item in enumerate(ranked):
            cid = item.chunk.id
            scores[cid] = scores.get(cid, 0.0) + 1.0 / (rrf_k + rank_pos + 1)
            # keep one representative chunk object per id
            best.setdefault(cid, item)
    fused = [
        RetrievedChunk(chunk=best[cid].chunk, score=score, source="hybrid")
        for cid, score in scores.items()
    ]
    fused.sort(key=lambda r: r.score, reverse=True)
    return fused


def _candidate_lists(
    query: str,
    qvec: list[float],
    doc_ids: list[str] | None,
    clause_ids: list[str] | None,
) -> tuple[list[list[RetrievedChunk]], list[RetrievedChunk], list[RetrievedChunk]]:
    """Ranked lists for RRF, plus merged dense / BM25 hits for the trace.

    With FAR/DFARS clauses in scope the user's documents and the clauses are
    searched as separate pools: thousands of clause chunks would otherwise fill
    every dense/BM25 slot and the solicitation's own text (often a terse
    clause-list row) would never reach the reranker.
    """
    s = get_settings()
    doc_dense = dense_search(qvec, s.dense_top_k, doc_ids)
    doc_bm25 = bm25.bm25_search(query, s.bm25_top_k, doc_ids)
    if not clause_ids:
        return [doc_dense, doc_bm25], doc_dense, doc_bm25
    cl_dense = dense_search(qvec, s.dense_top_k, clause_ids)
    cl_bm25 = bm25.bm25_search(query, s.bm25_top_k, clause_ids)

    def by_score(hits: list[RetrievedChunk]) -> list[RetrievedChunk]:
        return sorted(hits, key=lambda r: r.score, reverse=True)

    return (
        [doc_dense, doc_bm25, cl_dense, cl_bm25],
        by_score(doc_dense + cl_dense),
        by_score(doc_bm25 + cl_bm25),
    )


def _balance(
    ranked: list[RetrievedChunk], k: int, min_each: int
) -> list[RetrievedChunk]:
    """Top-k by score, but keep at least ``min_each`` chunks from each source
    (user documents vs FAR/DFARS clauses) when both are present, so a question
    like "does the RFP require X, and what does X say?" sees both sides.
    """
    docs = [r for r in ranked if r.chunk.source_type != "regulation"]
    regs = [r for r in ranked if r.chunk.source_type == "regulation"]
    min_each = min(min_each, k // 2)
    if not docs or not regs or min_each == 0:
        return ranked[:k]
    picked = docs[:min_each] + regs[:min_each]
    seen = {r.chunk.id for r in picked}
    for r in ranked:
        if len(picked) >= k:
            break
        if r.chunk.id not in seen:
            picked.append(r)
            seen.add(r.chunk.id)
    picked.sort(key=lambda r: r.score, reverse=True)
    return picked


def _add_backlink(
    picked: list[RetrievedChunk],
    k: int,
    backlinks: dict[str, list[str]] | None,
    fetch: Callable[[list[str]], list[Chunk]],
) -> list[RetrievedChunk]:
    """Make sure the document row that cites the top clause is in the results.

    A solicitation's evidence for "does it include clause X?" is a terse
    clause-list row the reranker scores low; we know from ingest exactly which
    chunk it is, so fetch it deterministically. It takes the slot of the
    lowest-scored chunk (keeping that position — no rank boost).
    """
    top = next((r for r in picked if r.chunk.source_type == "regulation"), None)
    if top is None or not backlinks:
        return picked
    ids = backlinks.get(top.chunk.doc_id) or []
    have = {r.chunk.id for r in picked}
    if not ids or any(i in have for i in ids):
        return picked
    found = fetch(ids[:1])
    if not found:
        return picked
    out = list(picked)
    if len(out) < k:
        out.append(RetrievedChunk(chunk=found[0], score=0.0, source="backlink"))
        return out
    victim = min((r for r in out if r is not top), key=lambda r: r.score)
    i = out.index(victim)
    out[i] = RetrievedChunk(chunk=found[0], score=victim.score, source="backlink")
    return out


def _rerank_final(
    query: str,
    candidates: list[RetrievedChunk],
    final_k: int,
    clause_ids: list[str] | None,
    backlinks: dict[str, list[str]] | None = None,
) -> list[RetrievedChunk]:
    if not clause_ids:
        return rerank.rerank(query, candidates, final_k)
    ranked = rerank.rerank(query, candidates, len(candidates))
    picked = _balance(ranked, final_k, get_settings().source_min_slots)
    return _add_backlink(picked, final_k, backlinks, get_chunks)


@observe(name="retrieve")
def retrieve(
    query: str,
    *,
    mode: Mode = "hybrid_rerank",
    top_k: int | None = None,
    doc_ids: list[str] | None = None,
    clause_ids: list[str] | None = None,
    backlinks: dict[str, list[str]] | None = None,
) -> list[RetrievedChunk]:
    s = get_settings()
    final_k = top_k or s.final_top_k

    if mode == "dense":
        qvec = embed_query(query)
        return dense_search(qvec, final_k, doc_ids, clause_ids)

    # Gather candidates from both retrievers (per source pool when clauses are in scope).
    qvec = embed_query(query)
    lists, _, _ = _candidate_lists(query, qvec, doc_ids, clause_ids)
    fused = _rrf_merge(lists, s.rrf_k)

    if mode == "hybrid":
        return fused[:final_k]

    # Full pipeline: rerank the top fused candidates with the cross-encoder.
    candidates = fused[: s.rerank_candidates]
    return _rerank_final(query, candidates, final_k, clause_ids, backlinks)


def _trace_entries(hits: list[RetrievedChunk], limit: int = 10) -> list[TraceEntry]:
    return [
        TraceEntry(
            chunk_id=rc.chunk.id,
            doc_name=rc.chunk.doc_name,
            page=rc.chunk.page,
            rank=i + 1,
            score=round(rc.score, 4),
        )
        for i, rc in enumerate(hits[:limit])
    ]


@observe(name="retrieve-traced")
def retrieve_traced(
    query: str,
    *,
    top_k: int | None = None,
    doc_ids: list[str] | None = None,
    clause_ids: list[str] | None = None,
    backlinks: dict[str, list[str]] | None = None,
) -> tuple[list[RetrievedChunk], RetrievalTrace]:
    """Full hybrid_rerank pipeline, recording each stage for the UI inspector.

    Same behavior as ``retrieve(mode="hybrid_rerank")`` — kept separate so the
    eval harness's ``retrieve()`` stays byte-identical.
    """
    s = get_settings()
    final_k = top_k or s.final_top_k
    timings: dict[str, int] = {}

    t = time.perf_counter()
    qvec = embed_query(query)
    timings["embed"] = int((time.perf_counter() - t) * 1000)

    t = time.perf_counter()
    lists, dense_hits, bm25_hits = _candidate_lists(query, qvec, doc_ids, clause_ids)
    timings["search"] = int((time.perf_counter() - t) * 1000)  # dense + BM25

    t = time.perf_counter()
    fused = _rrf_merge(lists, s.rrf_k)
    timings["fuse"] = int((time.perf_counter() - t) * 1000)

    t = time.perf_counter()
    reranked = _rerank_final(
        query, fused[: s.rerank_candidates], final_k, clause_ids, backlinks
    )
    timings["rerank"] = int((time.perf_counter() - t) * 1000)

    trace = RetrievalTrace(
        query_used=query,
        dense=_trace_entries(dense_hits),
        bm25=_trace_entries(bm25_hits),
        fused=_trace_entries(fused),
        reranked=_trace_entries(reranked, limit=final_k),
        timings_ms=timings,
    )
    return reranked, trace
