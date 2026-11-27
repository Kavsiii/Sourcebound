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


# --- per-source slot reservation ----------------------------------------

def _rc(doc_id, score, source_type="pdf"):
    from app.models import RetrievedChunk
    return RetrievedChunk(chunk=_chunk(doc_id, source_type), score=score)


def test_balance_reserves_slots_for_each_source():
    from app.retrieval.pipeline import _balance
    ranked = [_rc(f"c{i}", 10 - i, "regulation") for i in range(6)] + [_rc("d1", 2), _rc("d2", 1)]
    out = _balance(ranked, 5, 2)
    assert [r.chunk.doc_id for r in out] == ["c0", "c1", "c2", "d1", "d2"]


def test_balance_single_source_is_plain_top_k():
    from app.retrieval.pipeline import _balance
    ranked = [_rc(f"d{i}", 10 - i) for i in range(8)]
    assert [r.chunk.doc_id for r in _balance(ranked, 5, 2)] == ["d0", "d1", "d2", "d3", "d4"]


def test_balance_small_k_caps_reservation():
    from app.retrieval.pipeline import _balance
    ranked = [_rc("c0", 9, "regulation"), _rc("c1", 8, "regulation"), _rc("d0", 1)]
    assert [r.chunk.doc_id for r in _balance(ranked, 1, 2)] == ["c0"]


# --- back-link: bring the RFP row that cites the top clause ---------------

def test_backlink_swaps_lowest_for_citing_chunk():
    from app.retrieval.pipeline import _add_backlink
    picked = [_rc("D21", 9, "regulation"), _rc("D21", 8, "regulation"), _rc("x", 3), _rc("y", 1)]
    picked[1].chunk.id = "D21-1"
    row = _rc("rfp", 0.5)
    row.chunk.id = "rfp-row"
    out = _add_backlink(picked, 4, {"D21": ["rfp-row"]}, lambda ids: [row.chunk])
    assert [r.chunk.id for r in out] == ["D21-0", "D21-1", "x-0", "rfp-row"]
    assert out[-1].source == "backlink"


def test_backlink_noop_when_row_already_present_or_no_map():
    from app.retrieval.pipeline import _add_backlink
    picked = [_rc("D21", 9, "regulation"), _rc("rfp", 3)]
    assert _add_backlink(picked, 5, {"D21": ["rfp-0"]}, lambda ids: []) == picked
    assert _add_backlink(picked, 5, {}, lambda ids: []) == picked


def test_backlink_appends_when_room():
    from app.retrieval.pipeline import _add_backlink
    row = _rc("rfp", 0.5)
    out = _add_backlink([_rc("D21", 9, "regulation")], 5, {"D21": ["rfp-0"]}, lambda ids: [row.chunk])
    assert [r.chunk.id for r in out] == ["D21-0", "rfp-0"]
