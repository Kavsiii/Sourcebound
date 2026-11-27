"""Qdrant dense-vector store + document bookkeeping.

Qdrant holds the dense embeddings and the full chunk payload (text + page +
section), so it doubles as our source of truth for the BM25 index, which is
rebuilt in-memory from the payloads (see ``bm25.py``).
"""
from __future__ import annotations

from functools import lru_cache

from qdrant_client import QdrantClient
from qdrant_client.http import models as qm

from ..config import get_settings
from ..models import Chunk, DocumentInfo, RetrievedChunk
from .embeddings import embedding_dim


@lru_cache(maxsize=1)
def get_client() -> QdrantClient:
    s = get_settings()
    return QdrantClient(url=s.qdrant_url, api_key=s.qdrant_api_key or None)


REGULATION = "regulation"


def _is_regulation() -> qm.FieldCondition:
    return qm.FieldCondition(key="source_type", match=qm.MatchValue(value=REGULATION))


def _ids_filter(doc_ids: list[str]) -> qm.Filter:
    return qm.Filter(
        must=[qm.FieldCondition(key="doc_id", match=qm.MatchAny(any=list(doc_ids)))]
    )


def _doc_filter(
    doc_ids: list[str] | None, clause_ids: list[str] | None = None
) -> qm.Filter:
    """Retrieval scope (see clauses.resolve_scope).

    Selected docs → those docs + their cited clauses. Nothing selected → every
    non-regulation doc + clauses cited by any doc. Uncited clauses never match.
    """
    clause_ids = list(clause_ids or [])
    if doc_ids:
        return _ids_filter(list(doc_ids) + clause_ids)
    not_regulation = qm.Filter(must_not=[_is_regulation()])
    if not clause_ids:
        return not_regulation
    return qm.Filter(
        should=[
            not_regulation,
            qm.FieldCondition(key="doc_id", match=qm.MatchAny(any=clause_ids)),
        ]
    )


def in_scope(chunk: Chunk, doc_ids: set[str] | None, clause_ids: set[str]) -> bool:
    """Python mirror of _doc_filter, for BM25's post-scoring filter."""
    if chunk.doc_id in clause_ids:
        return True
    if doc_ids:
        return chunk.doc_id in doc_ids
    return chunk.source_type != REGULATION


def ensure_collection() -> None:
    client = get_client()
    name = get_settings().sourcebound_collection
    if client.collection_exists(name):
        return
    client.create_collection(
        collection_name=name,
        vectors_config=qm.VectorParams(
            size=embedding_dim(), distance=qm.Distance.COSINE
        ),
    )
    # Index doc_id so per-document filtering stays fast.
    client.create_payload_index(
        collection_name=name,
        field_name="doc_id",
        field_schema=qm.PayloadSchemaType.KEYWORD,
    )


def upsert_chunks(chunks: list[Chunk], vectors: list[list[float]]) -> None:
    client = get_client()
    name = get_settings().sourcebound_collection
    points = [
        qm.PointStruct(id=c.id, vector=v, payload=c.model_dump())
        for c, v in zip(chunks, vectors)
    ]
    client.upsert(collection_name=name, points=points, wait=True)


def _payload_to_chunk(payload: dict) -> Chunk:
    return Chunk(**payload)


def dense_search(
    query_vector: list[float],
    top_k: int,
    doc_ids: list[str] | None = None,
    clause_ids: list[str] | None = None,
) -> list[RetrievedChunk]:
    client = get_client()
    name = get_settings().sourcebound_collection
    hits = client.query_points(
        collection_name=name,
        query=query_vector,
        limit=top_k,
        query_filter=_doc_filter(doc_ids, clause_ids),
        with_payload=True,
    ).points
    return [
        RetrievedChunk(
            chunk=_payload_to_chunk(h.payload), score=float(h.score), source="dense"
        )
        for h in hits
    ]


def get_chunks(chunk_ids: list[str]) -> list[Chunk]:
    """Fetch specific chunks by point id (order follows ``chunk_ids``)."""
    if not chunk_ids:
        return []
    records = get_client().retrieve(
        collection_name=get_settings().sourcebound_collection,
        ids=chunk_ids,
        with_payload=True,
        with_vectors=False,
    )
    by_id = {str(r.id): _payload_to_chunk(r.payload) for r in records}
    return [by_id[i] for i in chunk_ids if i in by_id]


def scroll_all_chunks(
    doc_ids: list[str] | None = None, *, exclude_regulation: bool = False
) -> list[Chunk]:
    """Fetch stored chunks — all of them by default (used to build BM25)."""
    client = get_client()
    name = get_settings().sourcebound_collection
    if doc_ids:
        scroll_filter = _ids_filter(doc_ids)
    elif exclude_regulation:
        scroll_filter = qm.Filter(must_not=[_is_regulation()])
    else:
        scroll_filter = None
    out: list[Chunk] = []
    offset = None
    while True:
        records, offset = client.scroll(
            collection_name=name,
            scroll_filter=scroll_filter,
            with_payload=True,
            with_vectors=False,
            limit=256,
            offset=offset,
        )
        out.extend(_payload_to_chunk(r.payload) for r in records)
        if offset is None:
            break
    return out


def list_documents() -> list[DocumentInfo]:
    docs: dict[str, DocumentInfo] = {}
    # The clause library is not a user document: don't list or even scan it.
    for c in scroll_all_chunks(exclude_regulation=True):
        info = docs.get(c.doc_id)
        if info is None:
            docs[c.doc_id] = DocumentInfo(
                doc_id=c.doc_id,
                doc_name=c.doc_name,
                pages=c.page,
                chunks=1,
                source_type=c.source_type,
            )
        else:
            info.chunks += 1
            info.pages = max(info.pages, c.page)
    return sorted(docs.values(), key=lambda d: d.doc_name)


def delete_document(doc_id: str) -> None:
    client = get_client()
    name = get_settings().sourcebound_collection
    client.delete(
        collection_name=name,
        points_selector=qm.FilterSelector(filter=_ids_filter([doc_id])),
        wait=True,
    )


def delete_regulation() -> None:
    """Drop the whole clause library (used by the library rebuild script)."""
    client = get_client()
    name = get_settings().sourcebound_collection
    if not client.collection_exists(name):
        return
    client.delete(
        collection_name=name,
        points_selector=qm.FilterSelector(filter=qm.Filter(must=[_is_regulation()])),
        wait=True,
    )


def collection_count() -> int:
    client = get_client()
    name = get_settings().sourcebound_collection
    if not client.collection_exists(name):
        return 0
    return client.count(collection_name=name).count
