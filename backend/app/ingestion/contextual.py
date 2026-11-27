"""Contextual Retrieval (Anthropic, 2024) on the free LLM router.

A chunk like "Clean the switch and press $X to unlock" is useless to search on its
own: which machine? which alarm? Before embedding, a cheap model writes one
sentence situating each chunk in its document; that sentence is prepended for
dense search, BM25 and the reranker (``Chunk.search_text``) but never shown.

Chunks go to the model in batches to stay inside free-tier rate limits, and every
context is cached by (doc name, chunk text) so re-ingesting — or running the eval
in CI — makes no LLM calls. Failures leave chunks without context; never fatal.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re

from ..config import get_settings
from ..llm_compat import chat
from ..models import Chunk

log = logging.getLogger(__name__)

BATCH = 12
_HEAD_CHARS = 1500

_PROMPT = (
    "You help a search engine over factory documents (manuals, specs, logs). "
    "For EACH numbered chunk below, write ONE short sentence (max 30 words) that "
    "situates it within the document: which machine/product/part it concerns and "
    "what the chunk covers (e.g. which alarm, setting or procedure). Use names and "
    "codes from the document. Return ONLY a JSON array of strings, one per chunk, "
    "in order."
)


def _key(doc_name: str, text: str) -> str:
    return hashlib.sha1(f"{doc_name}\n{text}".encode()).hexdigest()[:16]


def _load() -> dict[str, str]:
    path = get_settings().context_cache
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save(cache: dict[str, str]) -> None:
    path = get_settings().context_cache
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cache, ensure_ascii=False, sort_keys=True, indent=0), encoding="utf-8")


def _ask(doc_name: str, head: str, batch: list[Chunk]) -> list[str]:
    numbered = "\n\n".join(
        f"[{i}] (page {c.page}{', section ' + c.section if c.section else ''})\n{c.text}"
        for i, c in enumerate(batch, start=1)
    )
    raw = chat(
        [
            {"role": "system", "content": _PROMPT},
            {"role": "user", "content": f"DOCUMENT: {doc_name}\nSTART OF DOCUMENT:\n{head}\n\nCHUNKS:\n{numbered}"},
        ],
        model=get_settings().rewrite_model,
        temperature=0.0,
        # gpt-oss reasons before answering; 1500 left empty / cut-off JSON on dense manual pages.
        max_tokens=4000,
        metadata={"trace_name": "sourcebound-context"},
    )
    m = re.search(r"\[.*\]", raw, re.DOTALL)
    out = json.loads(m.group(0) if m else raw)
    if not isinstance(out, list) or len(out) != len(batch):
        raise ValueError(f"expected {len(batch)} contexts, got {out!r:.200}")
    return [str(x).strip()[:300] for x in out]


def _ask_split(doc_name: str, head: str, batch: list[Chunk]) -> list[tuple[Chunk, str]]:
    """Ask for a batch; on a bad reply, halve it and retry (a single chunk that still fails is skipped)."""
    try:
        return list(zip(batch, _ask(doc_name, head, batch)))
    except Exception as e:  # rate limit, bad/truncated JSON
        if len(batch) == 1:
            log.warning("no context for a chunk of %s: %s", doc_name, e)
            return []
        mid = len(batch) // 2
        return _ask_split(doc_name, head, batch[:mid]) + _ask_split(doc_name, head, batch[mid:])


def add_context(doc_name: str, chunks: list[Chunk]) -> None:
    """Fill ``chunk.context`` in place (cached; uncached chunks cost one call per BATCH)."""
    if not get_settings().contextual_retrieval or not chunks:
        return
    cache = _load()
    head = "\n\n".join(c.text for c in chunks[:4])[:_HEAD_CHARS]
    todo = [c for c in chunks if _key(doc_name, c.text) not in cache]
    for i in range(0, len(todo), BATCH):
        for c, ctx in _ask_split(doc_name, head, todo[i : i + BATCH]):
            cache[_key(doc_name, c.text)] = ctx
        if i // BATCH % 10 == 9:
            _save(cache)  # keep progress on long manuals
    if todo:
        _save(cache)
    for c in chunks:
        c.context = cache.get(_key(doc_name, c.text))
