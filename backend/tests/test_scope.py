"""Scope rule: regulation chunks are searched only when cited by something in scope."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from qdrant_client.http import models as qm  # noqa: E402

from app.models import Chunk  # noqa: E402
from app.retrieval import store  # noqa: E402


def _chunk(doc_id, source_type="pdf"):
    return Chunk(id=f"{doc_id}-0", doc_id=doc_id, doc_name=doc_id, page=1,
                 chunk_index=0, text="t", source_type=source_type)


def test_in_scope_selected_docs_plus_cited_clauses():
    assert store.in_scope(_chunk("rfp"), {"rfp"}, {"D21"})
    assert store.in_scope(_chunk("D21", "regulation"), {"rfp"}, {"D21"})
    assert not store.in_scope(_chunk("other"), {"rfp"}, {"D21"})
    assert not store.in_scope(_chunk("D9", "regulation"), {"rfp"}, {"D21"})


def test_in_scope_unscoped_excludes_uncited_regulation():
    assert store.in_scope(_chunk("any"), None, set())
    assert store.in_scope(_chunk("D21", "regulation"), None, {"D21"})
    assert not store.in_scope(_chunk("D9", "regulation"), None, {"D21"})


def test_doc_filter_selected_includes_clause_ids():
    f = store._doc_filter(["rfp"], ["D21"])
    assert f.must[0].match.any == ["rfp", "D21"]


def test_doc_filter_unscoped_without_clauses_is_must_not_regulation():
    f = store._doc_filter(None, [])
    assert f.must is None and f.should is None
    assert f.must_not[0].key == "source_type"
    assert f.must_not[0].match.value == "regulation"


def test_doc_filter_unscoped_with_clauses_uses_should():
    f = store._doc_filter(None, ["D21"])
    assert len(f.should) == 2
    not_reg, cited = f.should
    assert isinstance(not_reg, qm.Filter) and not_reg.must_not[0].key == "source_type"
    assert cited.match.any == ["D21"]
