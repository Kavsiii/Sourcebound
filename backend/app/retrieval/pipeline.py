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
from ..ingestion.codes import Links, keys_in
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


@observe(name="retrieve")
def retrieve(
    query: str,
    *,
    mode: Mode = "hybrid_rerank",
    top_k: int | None = None,
    doc_ids: list[str] | None = None,
    links: Links | None = None,
) -> list[RetrievedChunk]:
    s = get_settings()
    final_k = top_k or s.final_top_k

    if mode == "dense":
        qvec = embed_query(query)
        return dense_search(qvec, final_k, doc_ids)

    # Gather candidates from both retrievers.
    qvec = embed_query(query)
    dense_hits = dense_search(qvec, s.dense_top_k, doc_ids)
    bm25_hits = bm25.bm25_search(query, s.bm25_top_k, doc_ids)
    fused = _rrf_merge([dense_hits, bm25_hits], s.rrf_k)

    if mode == "hybrid":
        return fused[:final_k]

    # Full pipeline: rerank the top fused candidates with the cross-encoder.
    candidates = fused[: s.rerank_candidates]
    return _rerank_final(query, candidates, final_k, links)


def _balance(
    ranked: list[RetrievedChunk], k: int, min_each: int, is_linked: Callable[[RetrievedChunk], bool]
) -> list[RetrievedChunk]:
    """Top-k by score, but keep at least ``min_each`` linked definitions and
    ``min_each`` ordinary hits when both exist, so "the spec says EN8 — how
    strong is it?" sees both the spec and the EN8 datasheet.
    """
    linked = [r for r in ranked if is_linked(r)]
    plain = [r for r in ranked if not is_linked(r)]
    min_each = min(min_each, k // 2)
    if not linked or not plain or min_each == 0:
        return ranked[:k]
    picked = plain[:min_each] + linked[:min_each]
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
    backlinks: dict[str, list[str]],
    fetch: Callable[[list[str]], list[Chunk]],
) -> list[RetrievedChunk]:
    """Bring in where the top linked code is *used* (e.g. the repair-log entry
    for that alarm). It takes the lowest-scored slot, keeping that position.
    """
    top = next((r for r in picked if r.chunk.id in backlinks), None)
    if top is None:
        return picked
    have = {r.chunk.id for r in picked}
    ids = backlinks[top.chunk.id]
    if any(i in have for i in ids):
        return picked
    found = fetch(ids[:1])
    if not found:
        return picked
    out = list(picked)
    if len(out) < k:
        out.append(RetrievedChunk(chunk=found[0], score=0.0, source="backlink"))
        return out
    victim = min((r for r in out if r is not top), key=lambda r: r.score)
    out[out.index(victim)] = RetrievedChunk(chunk=found[0], score=victim.score, source="backlink")
    return out


def _rerank_final(
    query: str, candidates: list[RetrievedChunk], final_k: int, links: Links | None
) -> list[RetrievedChunk]:
    if links is None:
        return rerank.rerank(query, candidates, final_k)

    def fetch(ids: list[str]) -> list[RetrievedChunk]:
        have = {r.chunk.id for r in candidates}
        return [RetrievedChunk(chunk=c, score=0.0, source="linked") for c in get_chunks([i for i in ids if i not in have])]

    ranked = rerank.rerank(query, candidates + fetch(links.chunk_ids), len(candidates) + len(links.chunk_ids))
    # Second hop: codes inside the chunks we're about to answer from ("Material: EN8",
    # "| 21-Mar | CV-02 | A922 |") pull in where those codes are defined.
    new = links.add(k for r in ranked[:final_k] for k in keys_in(r.chunk.text))
    if new:
        # ponytail: plain-question rerank, so a definition the question never names
        # ("the warning logged on 21 March" → A922) scores ~0 and misses. Scoring
        # against "question [code]" was tried and cost 3 other hits (inflated
        # scores); an LLM hop that reads the hit and asks for the code is the fix.
        ranked = sorted(ranked + rerank.rerank(query, fetch(new), len(new)), key=lambda r: r.score, reverse=True)
    if not links.chunk_ids:
        return ranked[:final_k]
    linked = set(links.chunk_ids)
    picked = _balance(ranked, final_k, get_settings().link_min_slots, lambda r: r.chunk.id in linked)
    for r in picked:
        r.defines = links.labels.get(r.chunk.id)
    return _add_backlink(picked, final_k, links.backlinks, get_chunks)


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
    links: Links | None = None,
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
    dense_hits = dense_search(qvec, s.dense_top_k, doc_ids)
    timings["dense"] = int((time.perf_counter() - t) * 1000)

    t = time.perf_counter()
    bm25_hits = bm25.bm25_search(query, s.bm25_top_k, doc_ids)
    timings["bm25"] = int((time.perf_counter() - t) * 1000)

    t = time.perf_counter()
    fused = _rrf_merge([dense_hits, bm25_hits], s.rrf_k)
    timings["fuse"] = int((time.perf_counter() - t) * 1000)

    t = time.perf_counter()
    reranked = _rerank_final(query, fused[: s.rerank_candidates], final_k, links)
    timings["rerank"] = int((time.perf_counter() - t) * 1000)
    linked_ids = set(links.chunk_ids) if links else set()

    trace = RetrievalTrace(
        query_used=query,
        dense=_trace_entries(dense_hits),
        bm25=_trace_entries(bm25_hits),
        fused=_trace_entries(fused),
        reranked=_trace_entries(reranked, limit=final_k),
        linked=_trace_entries([r for r in reranked if r.chunk.id in linked_ids]),
        timings_ms=timings,
    )
    return reranked, trace
