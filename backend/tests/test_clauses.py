"""Unit tests for clause extraction, resolution, scope and version notes.

No Qdrant, no models, no network: sidecars live in a temp dir.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_settings  # noqa: E402
from app.ingestion import clauses, docmeta  # noqa: E402
from app.models import Citation  # noqa: E402


@pytest.fixture(autouse=True)
def tmp_data(tmp_path, monkeypatch):
    # docmeta + clause index live under upload_dir.parent/meta
    monkeypatch.setattr(get_settings(), "upload_dir", tmp_path / "uploads")
    return tmp_path


# --- extract_clause_refs -------------------------------------------------

def test_extracts_far_and_dfars_with_dates():
    text = (
        "52.204-21 Basic Safeguarding of Covered Contractor Information Systems "
        "(NOV 2021) 252.204-7012 Safeguarding Covered Defense Information (MAY 2024)"
    )
    assert clauses.extract_clause_refs(text) == {
        "252.204-7012": "MAY 2024",
        "52.204-21": "NOV 2021",
    }


def test_dfars_number_is_not_also_read_as_far():
    refs = clauses.extract_clause_refs("See DFARS 252.204-7012 for details.")
    assert list(refs) == ["252.204-7012"]


def test_ignores_lookalikes():
    refs = clauses.extract_clause_refs("Part 152.204-21 and v1.52.204-21 and 52.101")
    assert refs == {}


def test_date_not_borrowed_from_next_clause():
    refs = clauses.extract_clause_refs("52.204-21 Basic Safeguarding 52.204-23 Kaspersky (DEC 2023)")
    assert refs == {"52.204-21": None, "52.204-23": "DEC 2023"}


def test_first_non_null_date_wins():
    refs = clauses.extract_clause_refs("52.204-21 in Section I. 52.204-21 Basic (NOV 2021)")
    assert refs == {"52.204-21": "NOV 2021"}


# --- parse_ecfr_sections -------------------------------------------------

_XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<DIV5 N="52" TYPE="PART">
<DIV8 N="52.101" TYPE="SECTION"><HEAD>52.101 Using Part 52.</HEAD><P>Intro.</P></DIV8>
<DIV8 N="52.204-21" TYPE="SECTION">
<HEAD>52.204-21 Basic Safeguarding of Covered Contractor Information Systems.</HEAD>
<P>As prescribed in 4.1903, insert the following clause:</P>
<EXTRACT><HD1>Basic Safeguarding of Covered Contractor Information Systems (NOV 2021)</HD1>
<P>(a) <I>Definitions.</I> As used in this clause&#x2014;</P></EXTRACT>
</DIV8>
<DIV8 N="52.204-22" TYPE="SECTION"><HEAD>52.204-22 [Reserved]</HEAD></DIV8>
</DIV5>"""


def test_parse_keeps_only_real_clauses():
    secs = clauses.parse_ecfr_sections(_XML)
    assert [s["clause"] for s in secs] == ["52.204-21"]
    s = secs[0]
    assert s["title"] == "Basic Safeguarding of Covered Contractor Information Systems"
    assert s["date"] == "NOV 2021"
    assert "(a) Definitions. As used in this clause" in s["text"]
    assert s["text"].startswith("FAR 52.204-21 Basic Safeguarding")


# --- resolve -------------------------------------------------------------

_INDEX = {
    "ecfr_date": "2026-11-19",
    "clauses": {
        "52.204-21": {"doc_id": "D21", "title": "Basic Safeguarding", "date": "NOV 2021"},
    },
}


def test_resolve_splits_cited_and_unresolved():
    cited, unresolved = clauses.resolve({"52.204-21": "NOV 2016", "552.212-71": None}, _INDEX)
    assert cited == [
        {"clause": "52.204-21", "doc_id": "D21", "title": "Basic Safeguarding", "cited_date": "NOV 2016", "chunk_ids": []}
    ]
    assert unresolved == ["552.212-71"]


def test_resolve_without_index_marks_all_unresolved():
    assert clauses.resolve({"52.204-21": None}, None) == ([], ["52.204-21"])


def test_index_roundtrip():
    clauses.index_path().parent.mkdir(parents=True, exist_ok=True)
    clauses.index_path().write_text(json.dumps(_INDEX), encoding="utf-8")
    assert clauses.load_clause_index() == _INDEX


def test_load_index_missing_returns_none():
    assert clauses.load_clause_index() is None


# --- docmeta.update_meta / all_meta -------------------------------------

def test_update_meta_merges_without_dropping_fields():
    docmeta.update_meta("doc1", summary="S", questions=["q"])
    docmeta.update_meta("doc1", cited_clauses=[{"clause": "52.204-21"}])
    assert docmeta.read_meta("doc1") == {
        "summary": "S",
        "questions": ["q"],
        "cited_clauses": [{"clause": "52.204-21"}],
    }


def test_all_meta_skips_clause_index():
    docmeta.update_meta("doc1", summary="S")
    clauses.index_path().write_text(json.dumps(_INDEX), encoding="utf-8")
    assert docmeta.all_meta() == [{"summary": "S"}]


# --- resolve_scope -------------------------------------------------------

def _cite(no, doc_id, date=None):
    return {"clause": no, "doc_id": doc_id, "title": "t", "cited_date": date}


def test_scope_for_selected_docs():
    docmeta.update_meta("rfpA", cited_clauses=[_cite("52.204-21", "D21", "NOV 2016")])
    docmeta.update_meta("rfpB", cited_clauses=[_cite("52.219-9", "D9")])
    s = clauses.resolve_scope(["rfpA"])
    assert s.doc_ids == ["rfpA"]
    assert s.clause_ids == ["D21"]
    assert s.cited_dates == {"52.204-21": "NOV 2016"}


def test_scope_missing_sidecar_is_empty():
    s = clauses.resolve_scope(["nope"])
    assert (s.doc_ids, s.clause_ids, s.cited_dates) == (["nope"], [], {})


def test_scope_none_unions_all_and_drops_conflicting_dates():
    docmeta.update_meta("rfpA", cited_clauses=[_cite("52.204-21", "D21", "NOV 2016")])
    docmeta.update_meta("rfpB", cited_clauses=[_cite("52.204-21", "D21", "NOV 2021"), _cite("52.219-9", "D9", "OCT 2022")])
    s = clauses.resolve_scope(None)
    assert s.doc_ids is None
    assert sorted(s.clause_ids) == ["D21", "D9"]
    assert s.cited_dates == {"52.219-9": "OCT 2022"}


# --- annotate_versions ---------------------------------------------------

def _citation(source_type="regulation", section="52.204-21"):
    return Citation(marker=1, doc_id="D21", doc_name="FAR 52.204-21 Basic", page=1,
                    section=section, snippet="x", source_type=source_type)


def test_version_note_when_dates_differ():
    c = _citation()
    clauses.annotate_versions([c], {"52.204-21": "NOV 2016"}, _INDEX)
    assert c.version_note == (
        "Solicitation cites the NOV 2016 version; library text is current eCFR as of 2026-11-19."
    )


def test_no_version_note_when_equal_missing_or_not_regulation():
    same, missing, pdf = _citation(), _citation(), _citation(source_type="pdf")
    clauses.annotate_versions([same], {"52.204-21": "NOV 2021"}, _INDEX)
    clauses.annotate_versions([missing], {}, _INDEX)
    clauses.annotate_versions([pdf], {"52.204-21": "NOV 2016"}, _INDEX)
    assert same.version_note is None and missing.version_note is None and pdf.version_note is None


# --- source labels in the prompt ----------------------------------------

def test_build_context_labels_documents_and_clauses():
    from app.generation.answer import build_context
    from app.models import Chunk, RetrievedChunk

    rfp = Chunk(id="a", doc_id="rfp", doc_name="RFP.pdf", page=12, chunk_index=0,
                text="Offerors shall comply with 52.204-21.", source_type="pdf")
    far = Chunk(id="b", doc_id="D21", doc_name="FAR 52.204-21 Basic Safeguarding", page=1,
                chunk_index=0, text="(a) Definitions.", section="52.204-21",
                source_type="regulation")
    ctx = build_context([RetrievedChunk(chunk=rfp, score=1), RetrievedChunk(chunk=far, score=1)])
    assert "[1] (Document: RFP.pdf, page 12)" in ctx
    assert "[2] (Clause: FAR 52.204-21 Basic Safeguarding)" in ctx


def test_resolve_records_citing_chunk_ids_and_scope_backlinks():
    from app.models import Chunk
    chunks = [
        Chunk(id="c0", doc_id="rfp", doc_name="r", page=1, chunk_index=0, text="Intro text."),
        Chunk(id="c1", doc_id="rfp", doc_name="r", page=2, chunk_index=1, text="52.204-21 Basic Safeguarding (NOV 2021)"),
    ]
    refs = clauses.extract_clause_refs(" ".join(c.text for c in chunks))
    cited, _ = clauses.resolve(refs, _INDEX, chunks)
    assert cited[0]["chunk_ids"] == ["c1"]
    docmeta.update_meta("rfp", cited_clauses=cited)
    assert clauses.resolve_scope(["rfp"]).backlinks == {"D21": ["c1"]}
