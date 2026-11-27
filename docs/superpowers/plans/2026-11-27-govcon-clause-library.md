# GovCon Clause Library Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let Sourcebound answer questions about a federal solicitation while automatically searching the FAR/DFARS clauses that solicitation cites, and prove the lift with a real-RFP eval.

**Architecture:** A one-time script indexes FAR Part 52 + DFARS Part 252 from the eCFR API as `source_type="regulation"` documents in the existing Qdrant collection. At ingest, a regex records which clauses a document cites in its sidecar JSON. At ask time, a `Scope` (user doc_ids + cited clause doc_ids) is resolved and threaded through the existing dense + BM25 + RRF + rerank pipeline; uncited clauses are never searched.

**Tech Stack:** Python 3.11, FastAPI, Qdrant (`qdrant-client`), `rank-bm25`, sentence-transformers (bge-large, bge-reranker-v2-m3), stdlib `xml.etree` / `urllib` / `gzip`, pytest; React 19 + TypeScript + Tailwind v4 + lucide-react.

**Spec:** `docs/superpowers/specs/2026-11-27-govcon-clause-library-design.md`

## Global Constraints

- New `source_type` value is exactly `"regulation"`.
- Clause regex: `(?<![\d.])(52\.\d{3}-\d{1,3}|252\.\d{3}-\d{4})\b`.
- Clause date regex: `\(([A-Z]{3}) (\d{4})\)` → stored as `"NOV 2021"`.
- Clause doc_id: `str(uuid.uuid5(uuid.NAMESPACE_URL, f"clause:{clause_no}"))`.
- Clause index file: `<upload_dir.parent>/meta/clause_index.json` with shape `{"ecfr_date": str, "clauses": {clause_no: {"doc_id", "title", "date"}}}`.
- eCFR endpoints require `Accept-Encoding: gzip`.
- eCFR link format: `https://www.ecfr.gov/current/title-48/section-{clause}`.
- Clause handling must never fail an ingest.
- No new runtime dependencies. Dev-only: `pytest`.
- Commits: no AI co-author / "Generated with" lines (user rule).
- All commands run from `backend/` with `.venv/bin/python` unless stated.

## File Map

| File | Responsibility |
|---|---|
| `backend/app/ingestion/clauses.py` (new) | Clause regex extraction, eCFR XML parsing, index load, resolve, `Scope` + `resolve_scope`, `annotate_versions` |
| `backend/app/ingestion/docmeta.py` | + `update_meta`, `all_meta`, `meta_path` |
| `backend/app/models.py` | + `Citation.version_note`, `DocumentInfo.cited_clauses/unresolved_clauses` |
| `backend/app/retrieval/store.py` | scope-aware `_doc_filter`, `in_scope`, `scroll_all_chunks(exclude_regulation)`, `delete_regulation` |
| `backend/app/retrieval/bm25.py` | scope predicate via `store.in_scope` |
| `backend/app/retrieval/pipeline.py` | `clause_ids` param on `retrieve` / `retrieve_traced` |
| `backend/app/generation/answer.py` | `Document:` / `Clause:` source labels + attribution rule |
| `backend/app/service.py` | ingest hook writes cited clauses |
| `backend/app/api/main.py` | resolve scope, pass to retrieval, annotate versions, merge sidecar fields |
| `backend/scripts/build_clause_library.py` (new) | fetch eCFR, parse, embed, upsert, write index |
| `backend/tests/test_clauses.py`, `backend/tests/test_scope.py` (new) | unit tests |
| `backend/requirements-dev.txt` (new) | pytest |
| `backend/eval/run_govcon_eval.py`, `backend/eval/govcon_dataset.json`, `backend/eval/govcon_docs/` (new) | GovCon eval |
| `frontend/src/lib/api.ts`, `components/MessageBubble.tsx`, `components/DocumentsPanel.tsx` | regulation citation card, clause badge |
| `README.md`, `GUIDE.md` | GovCon section |

---

### Task 1: Clause extraction, index resolution, sidecar merge, scope, version notes

**Files:**
- Create: `backend/app/ingestion/clauses.py`
- Modify: `backend/app/ingestion/docmeta.py` (add helpers after `delete_meta`)
- Modify: `backend/app/models.py` (`Citation`, `DocumentInfo`)
- Create: `backend/requirements-dev.txt`
- Test: `backend/tests/test_clauses.py`

**Interfaces:**
- Produces:
  - `extract_clause_refs(text: str) -> dict[str, str | None]`
  - `parse_ecfr_sections(xml_bytes: bytes) -> list[dict]` — each `{"clause", "title", "date", "text"}`
  - `clause_doc_id(clause_no: str) -> str`
  - `index_path() -> Path`, `load_clause_index() -> dict | None`
  - `resolve(refs: dict[str, str | None], index: dict | None) -> tuple[list[dict], list[str]]` — cited items `{"clause", "doc_id", "title", "cited_date"}`
  - `@dataclass Scope(doc_ids: list[str] | None, clause_ids: list[str], cited_dates: dict[str, str])`
  - `resolve_scope(doc_ids: list[str] | None) -> Scope`
  - `annotate_versions(citations: list[Citation], cited_dates: dict[str, str], index: dict | None) -> None` (mutates)
  - `docmeta.update_meta(doc_id: str, **fields) -> None`, `docmeta.all_meta() -> list[dict]`
  - `Citation.version_note: str | None`, `DocumentInfo.cited_clauses: list[dict]`, `DocumentInfo.unresolved_clauses: list[str]`

- [ ] **Step 1: Install pytest and add dev requirements**

Create `backend/requirements-dev.txt`:
```text
# Dev/test-only deps (not needed to serve the API).
-r requirements.txt
pytest>=8.3
```
Run: `uv pip install --python .venv/bin/python pytest` (fallback: `.venv/bin/python -m pip install pytest`)
Expected: pytest installed; `.venv/bin/python -m pytest --version` prints a version.

- [ ] **Step 2: Write the failing tests**

Create `backend/tests/test_clauses.py`:
```python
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
        {"clause": "52.204-21", "doc_id": "D21", "title": "Basic Safeguarding", "cited_date": "NOV 2016"}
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
```

- [ ] **Step 3: Run tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_clauses.py -q`
Expected: FAIL — `ImportError: cannot import name 'clauses'`.

- [ ] **Step 4: Add model fields**

In `backend/app/models.py`, `Chunk.source_type` description → `"pdf | docx | text | regulation"`. In `Citation`, after `source_type`:
```python
    version_note: str | None = Field(
        None, description="Set when the solicitation cites a different clause date "
        "than the library's current eCFR text."
    )
```
In `DocumentInfo`, after `suggested_questions`:
```python
    cited_clauses: list[dict] = Field(
        default_factory=list,
        description="FAR/DFARS clauses this doc cites that exist in the library: "
        "{clause, doc_id, title, cited_date}.",
    )
    unresolved_clauses: list[str] = Field(
        default_factory=list, description="Cited clause numbers not in the library."
    )
```

- [ ] **Step 5: Add docmeta helpers**

In `backend/app/ingestion/docmeta.py`, after `delete_meta`:
```python
# The clause library index shares the meta dir but is not a per-doc sidecar.
CLAUSE_INDEX_NAME = "clause_index.json"


def meta_dir() -> Path:
    return _meta_dir()


def update_meta(doc_id: str, **fields) -> None:
    """Merge fields into a doc's sidecar (creating it), keeping existing keys."""
    meta = read_meta(doc_id) or {}
    meta.update(fields)
    path = _meta_dir() / f"{doc_id}.json"
    path.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")


def all_meta() -> list[dict]:
    """Every per-document sidecar (skips the clause index and unreadable files)."""
    out: list[dict] = []
    for path in sorted(_meta_dir().glob("*.json")):
        if path.name == CLAUSE_INDEX_NAME:
            continue
        try:
            out.append(json.loads(path.read_text(encoding="utf-8")))
        except Exception:
            continue
    return out
```

- [ ] **Step 6: Implement `clauses.py`**

Create `backend/app/ingestion/clauses.py`:
```python
"""FAR/DFARS clause handling for solicitation Q&A.

* extract_clause_refs  — which clauses a document cites (and which dated version)
* parse_ecfr_sections  — eCFR title-48 XML → clause records for the library
* resolve / resolve_scope — map citations to library doc_ids for retrieval scope
* annotate_versions    — flag when a solicitation cites an older clause date

Clause library docs live in the main collection with source_type="regulation";
they are only searched when something in scope cites them (see store._doc_filter).
"""
from __future__ import annotations

import json
import re
import uuid
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

from ..models import Citation
from . import docmeta

CLAUSE_PATTERN = r"52\.\d{3}-\d{1,3}|252\.\d{3}-\d{4}"
_CLAUSE_RE = re.compile(rf"(?<![\d.])({CLAUSE_PATTERN})\b")
_DATE_RE = re.compile(r"\(([A-Z]{3}) (\d{4})\)")
_DATE_WINDOW = 200  # chars after a clause number to look for its "(MON YYYY)"


def extract_clause_refs(text: str) -> dict[str, str | None]:
    """Clause number → cited date ("NOV 2021") or None, sorted by clause number.

    The date search stops at the next clause number so a list like
    "52.204-21 ... 52.204-23 ... (DEC 2023)" can't lend one clause's date to another.
    """
    matches = list(_CLAUSE_RE.finditer(text))
    refs: dict[str, str | None] = {}
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        window = text[m.end() : min(end, m.end() + _DATE_WINDOW)]
        d = _DATE_RE.search(window)
        date = f"{d.group(1)} {d.group(2)}" if d else None
        if refs.get(m.group(1)) is None:
            refs[m.group(1)] = date
    return dict(sorted(refs.items()))


def clause_label(clause_no: str) -> str:
    return "DFARS" if clause_no.startswith("252.") else "FAR"


def clause_doc_id(clause_no: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"clause:{clause_no}"))


def _text(el: ET.Element) -> str:
    return " ".join("".join(el.itertext()).split())


def parse_ecfr_sections(xml_bytes: bytes) -> list[dict]:
    """Parse an eCFR title-48 part XML into clause records.

    Keeps only real clause sections (52.2xx-N / 252.2xx-NNNN), skipping Part 52
    instructions (52.101) and "[Reserved]" sections.
    """
    root = ET.fromstring(xml_bytes)
    out: list[dict] = []
    for div in root.iter("DIV8"):
        no = div.get("N", "")
        if div.get("TYPE") != "SECTION" or not re.fullmatch(CLAUSE_PATTERN, no):
            continue
        head = _text(div.find("HEAD")) if div.find("HEAD") is not None else ""
        title = head.removeprefix(no).strip().rstrip(".")
        if not title or "[Reserved]" in title:
            continue
        paras = [_text(el) for el in div.iter() if el.tag in ("P", "FP", "HD1", "HD2", "HD3")]
        paras = [p for p in paras if p]
        if not paras:
            continue
        date = None
        for el in div.iter("HD1"):
            d = _DATE_RE.search(_text(el))
            if d:
                date = f"{d.group(1)} {d.group(2)}"
                break
        body = "\n\n".join([f"{clause_label(no)} {no} {title}", *paras])
        out.append({"clause": no, "title": title, "date": date, "text": body})
    return out


def index_path() -> Path:
    return docmeta.meta_dir() / docmeta.CLAUSE_INDEX_NAME


def load_clause_index() -> dict | None:
    path = index_path()
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def resolve(
    refs: dict[str, str | None], index: dict | None
) -> tuple[list[dict], list[str]]:
    lib = (index or {}).get("clauses", {})
    cited: list[dict] = []
    unresolved: list[str] = []
    for no, date in refs.items():
        hit = lib.get(no)
        if hit:
            cited.append({"clause": no, "doc_id": hit["doc_id"], "title": hit["title"], "cited_date": date})
        else:
            unresolved.append(no)
    return cited, unresolved


@dataclass
class Scope:
    doc_ids: list[str] | None
    clause_ids: list[str] = field(default_factory=list)
    cited_dates: dict[str, str] = field(default_factory=dict)


def resolve_scope(doc_ids: list[str] | None) -> Scope:
    """Selected docs (or all docs when None) + the library clauses they cite."""
    if doc_ids:
        metas = [docmeta.read_meta(d) or {} for d in doc_ids]
    else:
        metas = docmeta.all_meta()
    clause_ids: list[str] = []
    dates: dict[str, str] = {}
    conflicts: set[str] = set()
    for meta in metas:
        for c in meta.get("cited_clauses") or []:
            if c["doc_id"] not in clause_ids:
                clause_ids.append(c["doc_id"])
            d = c.get("cited_date")
            if not d:
                continue
            if c["clause"] in dates and dates[c["clause"]] != d:
                conflicts.add(c["clause"])
            dates.setdefault(c["clause"], d)
    for no in conflicts:
        dates.pop(no, None)
    return Scope(list(doc_ids) if doc_ids else None, clause_ids, dates)


def annotate_versions(
    citations: list[Citation], cited_dates: dict[str, str], index: dict | None
) -> None:
    if not index:
        return
    lib = index.get("clauses", {})
    for c in citations:
        if c.source_type != "regulation" or not c.section:
            continue
        lib_date = (lib.get(c.section) or {}).get("date")
        cited = cited_dates.get(c.section)
        if lib_date and cited and lib_date != cited:
            c.version_note = (
                f"Solicitation cites the {cited} version; library text is current "
                f"eCFR as of {index.get('ecfr_date')}."
            )
```

- [ ] **Step 7: Run tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/test_clauses.py -q`
Expected: all PASS.

- [ ] **Step 8: Commit**

```bash
git add backend/app/ingestion/clauses.py backend/app/ingestion/docmeta.py backend/app/models.py backend/requirements-dev.txt backend/tests/test_clauses.py
git commit -m "feat: clause extraction, eCFR parsing, scope resolution and version notes"
```

---

### Task 2: Scope-aware retrieval plumbing

**Files:**
- Modify: `backend/app/retrieval/store.py` (`_doc_filter`, `dense_search`, `scroll_all_chunks`, `list_documents`; add `in_scope`, `delete_regulation`)
- Modify: `backend/app/retrieval/bm25.py` (`search`, `bm25_search`)
- Modify: `backend/app/retrieval/pipeline.py` (`retrieve`, `retrieve_traced`)
- Test: `backend/tests/test_scope.py`

**Interfaces:**
- Consumes: `Chunk.source_type` (`"regulation"`).
- Produces:
  - `store.REGULATION = "regulation"`
  - `store._doc_filter(doc_ids: list[str] | None, clause_ids: list[str] | None = None) -> qm.Filter | None`
  - `store.in_scope(chunk: Chunk, doc_ids: set[str] | None, clause_ids: set[str]) -> bool`
  - `store.dense_search(query_vector, top_k, doc_ids=None, clause_ids=None)`
  - `store.scroll_all_chunks(doc_ids=None, *, exclude_regulation=False)` — `doc_ids=None` returns **all** chunks (BM25 needs them)
  - `store.delete_regulation() -> None`
  - `bm25.bm25_search(query, top_k, doc_ids=None, clause_ids=None)`
  - `pipeline.retrieve(query, *, mode, top_k=None, doc_ids=None, clause_ids=None)` and `retrieve_traced(query, *, top_k=None, doc_ids=None, clause_ids=None)`

- [ ] **Step 1: Write the failing tests**

Create `backend/tests/test_scope.py`:
```python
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
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_scope.py -q`
Expected: FAIL — `AttributeError: module 'app.retrieval.store' has no attribute 'in_scope'`.

- [ ] **Step 3: Implement scope filter in `store.py`**

Replace `_doc_filter` in `backend/app/retrieval/store.py` with:
```python
REGULATION = "regulation"


def _is_regulation() -> qm.FieldCondition:
    return qm.FieldCondition(key="source_type", match=qm.MatchValue(value=REGULATION))


def _doc_filter(
    doc_ids: list[str] | None, clause_ids: list[str] | None = None
) -> qm.Filter:
    """Retrieval scope (see clauses.resolve_scope).

    Selected docs → those docs + their cited clauses. Nothing selected → every
    non-regulation doc + clauses cited by any doc. Uncited clauses never match.
    """
    clause_ids = list(clause_ids or [])
    if doc_ids:
        return qm.Filter(
            must=[qm.FieldCondition(key="doc_id", match=qm.MatchAny(any=list(doc_ids) + clause_ids))]
        )
    not_regulation = qm.Filter(must_not=[_is_regulation()])
    if not clause_ids:
        return not_regulation
    return qm.Filter(
        should=[not_regulation, qm.FieldCondition(key="doc_id", match=qm.MatchAny(any=clause_ids))]
    )


def in_scope(chunk: Chunk, doc_ids: set[str] | None, clause_ids: set[str]) -> bool:
    """Python mirror of _doc_filter, for BM25's post-scoring filter."""
    if chunk.doc_id in clause_ids:
        return True
    if doc_ids:
        return chunk.doc_id in doc_ids
    return chunk.source_type != REGULATION
```

Update `delete_document` (it relied on the old `_doc_filter`; keep it exact):
```python
def delete_document(doc_id: str) -> None:
    client = get_client()
    name = get_settings().sourcebound_collection
    client.delete(
        collection_name=name,
        points_selector=qm.FilterSelector(
            filter=qm.Filter(must=[qm.FieldCondition(key="doc_id", match=qm.MatchValue(value=doc_id))])
        ),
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
```

Update `dense_search` signature and filter:
```python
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
```
(rest unchanged).

Update `scroll_all_chunks` so `None` still means *everything* (BM25 index must include clauses):
```python
def scroll_all_chunks(
    doc_ids: list[str] | None = None, *, exclude_regulation: bool = False
) -> list[Chunk]:
    """Fetch stored chunks — all of them by default (used to build BM25)."""
    client = get_client()
    name = get_settings().sourcebound_collection
    if doc_ids:
        scroll_filter = qm.Filter(must=[qm.FieldCondition(key="doc_id", match=qm.MatchAny(any=doc_ids))])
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
```
(rest unchanged). In `list_documents`, change the loop source to `scroll_all_chunks(exclude_regulation=True)`.

- [ ] **Step 4: BM25 uses the same predicate**

In `backend/app/retrieval/bm25.py`, change `_Bm25Cache.search` signature and filter loop:
```python
    def search(
        self,
        query: str,
        top_k: int,
        doc_ids: list[str] | None = None,
        clause_ids: list[str] | None = None,
    ) -> list[RetrievedChunk]:
```
replace
```python
        allowed = set(doc_ids) if doc_ids else None
        for chunk, score in ranked:
            if score <= 0:
                continue
            if allowed and chunk.doc_id not in allowed:
                continue
```
with
```python
        allowed = set(doc_ids) if doc_ids else None
        cited = set(clause_ids or [])
        for chunk, score in ranked:
            if score <= 0:
                continue
            if not store.in_scope(chunk, allowed, cited):
                continue
```
and the module function:
```python
def bm25_search(
    query: str,
    top_k: int,
    doc_ids: list[str] | None = None,
    clause_ids: list[str] | None = None,
) -> list[RetrievedChunk]:
    return _cache.search(query, top_k, doc_ids, clause_ids)
```

- [ ] **Step 5: Thread `clause_ids` through the pipeline**

In `backend/app/retrieval/pipeline.py`, `retrieve` gains `clause_ids: list[str] | None = None` after `doc_ids`, and every `dense_search(...)` / `bm25.bm25_search(...)` call passes it:
```python
    if mode == "dense":
        qvec = embed_query(query)
        return dense_search(qvec, final_k, doc_ids, clause_ids)

    qvec = embed_query(query)
    dense_hits = dense_search(qvec, s.dense_top_k, doc_ids, clause_ids)
    bm25_hits = bm25.bm25_search(query, s.bm25_top_k, doc_ids, clause_ids)
```
Same in `retrieve_traced` (signature `clause_ids: list[str] | None = None` after `doc_ids`):
```python
    dense_hits = dense_search(qvec, s.dense_top_k, doc_ids, clause_ids)
    ...
    bm25_hits = bm25.bm25_search(query, s.bm25_top_k, doc_ids, clause_ids)
```

- [ ] **Step 6: Run all tests**

Run: `.venv/bin/python -m pytest tests -q`
Expected: all PASS.

- [ ] **Step 7: Commit**

```bash
git add backend/app/retrieval/store.py backend/app/retrieval/bm25.py backend/app/retrieval/pipeline.py backend/tests/test_scope.py
git commit -m "feat: scope-aware retrieval that only searches cited clauses"
```

---

### Task 3: Ingest hook, API wiring, source labels

**Files:**
- Modify: `backend/app/service.py` (`ingest_file`)
- Modify: `backend/app/api/main.py` (`documents`, `ask`, `ask_stream`)
- Modify: `backend/app/generation/answer.py` (`SYSTEM_PROMPT`, `build_context`)
- Test: `backend/tests/test_clauses.py` (append label test)

**Interfaces:**
- Consumes: `clauses.extract_clause_refs`, `clauses.resolve`, `clauses.load_clause_index`, `clauses.resolve_scope`, `clauses.annotate_versions`, `docmeta.update_meta`, `retrieve(..., clause_ids=)`, `retrieve_traced(..., clause_ids=)`.
- Produces: `/documents` items with `cited_clauses`, `unresolved_clauses`; `/ask` + `/ask/stream` citations with `version_note`.

- [ ] **Step 1: Write the failing label test**

Append to `backend/tests/test_clauses.py`:
```python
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
```

- [ ] **Step 2: Run to verify it fails**

Run: `.venv/bin/python -m pytest tests/test_clauses.py::test_build_context_labels_documents_and_clauses -q`
Expected: FAIL — assertion error (`Document:` not in context).

- [ ] **Step 3: Label sources and add the attribution rule**

In `backend/app/generation/answer.py`, add rule 7 to `SYSTEM_PROMPT` (after rule 6, before the closing `"""`):
```text
7. Sources labeled "Clause:" are FAR/DFARS regulation text; sources labeled \
"Document:" are the user's files. Say which one a statement comes from, and never \
present clause text as a requirement of a document unless that document cites the clause.
```
Replace the loop body in `build_context`:
```python
    for i, rc in enumerate(chunks, start=1):
        c = rc.chunk
        if c.source_type == "regulation":
            loc = f"Clause: {c.doc_name}"
        else:
            loc = f"Document: {c.doc_name}, page {c.page}"
            if c.section:
                loc += f", section “{c.section}”"
        lines.append(f"[{i}] ({loc})\n{c.text}")
```

- [ ] **Step 4: Run to verify it passes**

Run: `.venv/bin/python -m pytest tests -q`
Expected: all PASS.

- [ ] **Step 5: Ingest hook**

In `backend/app/service.py`, add import `from .ingestion import clauses, docmeta` (replace the existing `from .ingestion import docmeta`), and `import logging` + `log = logging.getLogger(__name__)` at module top. After the `meta = docmeta.generate_meta(...)` line:
```python
    # Record which FAR/DFARS clauses this doc cites. Written AFTER generate_meta,
    # which rewrites the sidecar. Never fatal.
    cited: list[dict] = []
    unresolved: list[str] = []
    try:
        refs = clauses.extract_clause_refs("\n".join(p.text for p in pages))
        cited, unresolved = clauses.resolve(refs, clauses.load_clause_index())
        docmeta.update_meta(doc_id, cited_clauses=cited, unresolved_clauses=unresolved)
    except Exception:
        log.exception("clause extraction failed for %s", doc_name)
```
and pass `cited_clauses=cited, unresolved_clauses=unresolved` into the returned `DocumentInfo(...)`.

- [ ] **Step 6: API wiring**

In `backend/app/api/main.py`, add import `from ..ingestion import clauses`. In `documents()` inside `if meta:` add:
```python
            d.cited_clauses = meta.get("cited_clauses") or []
            d.unresolved_clauses = meta.get("unresolved_clauses") or []
```
Add a helper above `ask`:
```python
def _retrieve_scoped(req: AskRequest, search_query: str, scope: clauses.Scope):
    if req.include_trace:
        chunks, trace = retrieve_traced(
            search_query, top_k=req.top_k, doc_ids=scope.doc_ids, clause_ids=scope.clause_ids
        )
        return chunks, trace
    chunks = retrieve(
        search_query, mode="hybrid_rerank", top_k=req.top_k,
        doc_ids=scope.doc_ids, clause_ids=scope.clause_ids,
    )
    return chunks, None
```
Rewrite `ask`:
```python
@app.post("/ask", response_model=AnswerResponse)
def ask(req: AskRequest) -> AnswerResponse:
    t0 = time.perf_counter()
    # Follow-ups are condensed into a standalone query before retrieval;
    # first turns (no history) skip the extra LLM call entirely.
    search_query, rewritten = condense_question(req.question, req.history)
    scope = clauses.resolve_scope(req.doc_ids)
    chunks, trace = _retrieve_scoped(req, search_query, scope)
    if trace is not None:
        trace.rewritten = rewritten
    t1 = time.perf_counter()
    resp = generate_answer(req.question, chunks, req.history)
    clauses.annotate_versions(resp.citations, scope.cited_dates, clauses.load_clause_index())
    t2 = time.perf_counter()
    resp.retrieval_ms = int((t1 - t0) * 1000)
    resp.generation_ms = int((t2 - t1) * 1000)
    resp.trace = trace
    flush()
    return resp
```
In `ask_stream`, replace the retrieval block with:
```python
    search_query, rewritten = condense_question(req.question, req.history)
    scope = clauses.resolve_scope(req.doc_ids)
    chunks, trace = _retrieve_scoped(req, search_query, scope)
    if trace is not None:
        trace.rewritten = rewritten
```
and in `event_gen`, after `citations, grounded = _collect_citations(answer, chunks)`:
```python
        clauses.annotate_versions(citations, scope.cited_dates, clauses.load_clause_index())
```

- [ ] **Step 7: Import smoke check**

Run: `.venv/bin/python -c "import app.api.main"`
Expected: no output, exit 0.

- [ ] **Step 8: Commit**

```bash
git add backend/app/service.py backend/app/api/main.py backend/app/generation/answer.py backend/tests/test_clauses.py
git commit -m "feat: record cited clauses at ingest and scope /ask to them"
```

---

### Task 4: Clause library builder (and live build)

**Files:**
- Create: `backend/scripts/build_clause_library.py`

**Interfaces:**
- Consumes: `clauses.parse_ecfr_sections`, `clauses.clause_doc_id`, `clauses.clause_label`, `clauses.index_path`, `store.ensure_collection`, `store.delete_regulation`, `store.upsert_chunks`, `chunk_document`, `PageText`, `embed_passages`.
- Produces: library chunks in Qdrant + `data/meta/clause_index.json`.

- [ ] **Step 1: Write the script**

Create `backend/scripts/build_clause_library.py`:
```python
"""Build (or rebuild) the FAR Part 52 + DFARS Part 252 clause library from eCFR.

    python scripts/build_clause_library.py            # latest eCFR title-48 date
    python scripts/build_clause_library.py --date 2026-11-19

Fetches and parses everything BEFORE touching Qdrant, so a network or parse
failure exits non-zero and leaves the existing library untouched.
Restart the API afterwards so its in-memory BM25 index picks up the clauses.
"""
from __future__ import annotations

import argparse
import gzip
import json
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.ingestion import clauses  # noqa: E402
from app.ingestion.chunker import chunk_document  # noqa: E402
from app.ingestion.loader import PageText  # noqa: E402
from app.retrieval import store  # noqa: E402
from app.retrieval.embeddings import embed_passages  # noqa: E402

ECFR = "https://www.ecfr.gov/api/versioner/v1"
PARTS = ["52", "252"]  # FAR clauses (Ch. 1), DFARS clauses (Ch. 2)
BATCH = 256


def _get(url: str) -> bytes:
    # eCFR rejects requests that don't accept a compressed response.
    req = urllib.request.Request(
        url, headers={"Accept-Encoding": "gzip", "User-Agent": "sourcebound-clause-builder"}
    )
    with urllib.request.urlopen(req, timeout=180) as resp:
        data = resp.read()
        if resp.headers.get("Content-Encoding") == "gzip":
            data = gzip.decompress(data)
    return data


def latest_date() -> str:
    titles = json.loads(_get(f"{ECFR}/titles.json"))["titles"]
    return next(t["latest_amended_on"] for t in titles if t["number"] == 48)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", help="eCFR point-in-time date (default: latest)")
    args = ap.parse_args()

    date = args.date or latest_date()
    sections: list[dict] = []
    for part in PARTS:
        secs = clauses.parse_ecfr_sections(_get(f"{ECFR}/full/{date}/title-48.xml?part={part}"))
        print(f"part {part}: {len(secs)} clauses")
        sections.extend(secs)
    if not sections:
        print("no clauses parsed; aborting", file=sys.stderr)
        return 1

    chunks = []
    index = {"ecfr_date": date, "clauses": {}}
    for s in sections:
        doc_id = clauses.clause_doc_id(s["clause"])
        doc_name = f"{clauses.clause_label(s['clause'])} {s['clause']} {s['title']}"
        doc_chunks = chunk_document(doc_id, doc_name, [PageText(page=1, text=s["text"])], "regulation")
        for c in doc_chunks:
            c.section = s["clause"]  # citations link to eCFR by clause number
        chunks.extend(doc_chunks)
        index["clauses"][s["clause"]] = {"doc_id": doc_id, "title": s["title"], "date": s["date"]}
    print(f"{len(sections)} clauses -> {len(chunks)} chunks; embedding (CPU, takes minutes)...")

    vectors = embed_passages([c.text for c in chunks])

    store.ensure_collection()
    store.delete_regulation()
    for i in range(0, len(chunks), BATCH):
        store.upsert_chunks(chunks[i : i + BATCH], vectors[i : i + BATCH])
    path = clauses.index_path()
    path.write_text(json.dumps(index, ensure_ascii=False), encoding="utf-8")
    print(f"[ok] library built from eCFR {date}; index at {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 2: Start Qdrant and run the build**

Run (from repo root): `docker compose up -d` then (from `backend/`): `.venv/bin/python scripts/build_clause_library.py`
Expected: lines like `part 52: ~600 clauses`, `part 252: ~350 clauses`, then `[ok] library built ...`. A non-zero exit means fix before continuing.

- [ ] **Step 3: Verify the index and Qdrant contents**

Run:
```bash
.venv/bin/python -c "
from app.ingestion import clauses; from app.retrieval import store
idx = clauses.load_clause_index(); print(idx['ecfr_date'], len(idx['clauses']))
print(idx['clauses']['52.204-21'])
print('user docs listed:', len(store.list_documents()))
"
```
Expected: date + clause count matching the build; `52.204-21` entry with `"date": "NOV 2021"`; `list_documents` count equals user docs only (no clauses).

- [ ] **Step 4: End-to-end smoke test (scoped retrieval)**

Run:
```bash
printf 'Section I clauses.\n\n52.204-21 Basic Safeguarding of Covered Contractor Information Systems (NOV 2016)\n\nOfferors must meet all requirements.\n' > data/uploads/sb_smoke_rfp.txt
.venv/bin/python -c "
from pathlib import Path
from app.service import ingest_file
from app.ingestion import clauses
from app.retrieval.pipeline import retrieve
p = Path('data/uploads/sb_smoke_rfp.txt'); info = ingest_file(str(p), p.name, p.read_bytes())
print(info.cited_clauses, info.unresolved_clauses)
s = clauses.resolve_scope([info.doc_id]); print(s.cited_dates)
for h in retrieve('What does the safeguarding clause require for passwords?', mode='hybrid_rerank', doc_ids=s.doc_ids, clause_ids=s.clause_ids):
    print(round(h.score,3), h.chunk.source_type, h.chunk.doc_name[:60])
from app.service import remove_document; remove_document(info.doc_id)
"
```
Expected: `cited_clauses` has `52.204-21` with `cited_date: "NOV 2016"`; results include `regulation` chunks from FAR 52.204-21 only (no other clauses).

- [ ] **Step 5: Commit**

```bash
git add backend/scripts/build_clause_library.py
git commit -m "feat: eCFR FAR/DFARS clause library builder"
```

---

### Task 5: Frontend — regulation citation cards and clause badge

**Files:**
- Modify: `frontend/src/lib/api.ts:5-26`
- Modify: `frontend/src/components/MessageBubble.tsx` (imports; citation card ~lines 103-141)
- Modify: `frontend/src/components/DocumentsPanel.tsx` (badges ~lines 123-128)

**Interfaces:**
- Consumes: API fields `source_type: "regulation"`, `section` (clause number), `version_note`, `cited_clauses`, `unresolved_clauses`.

- [ ] **Step 1: Types**

In `frontend/src/lib/api.ts`:
```ts
export type SourceType = "pdf" | "docx" | "text" | "regulation";

export interface CitedClause {
  clause: string;
  doc_id: string;
  title: string;
  cited_date: string | null;
}
```
Add to `DocumentInfo`:
```ts
  cited_clauses?: CitedClause[];
  unresolved_clauses?: string[];
```
Add to `Citation`:
```ts
  version_note?: string | null;
```

- [ ] **Step 2: Citation card**

In `frontend/src/components/MessageBubble.tsx`, change the lucide import to:
```ts
import { ExternalLink, FileText, Scale, ShieldCheck, ShieldAlert } from "lucide-react";
```
In the citation card, replace `<FileText className="h-3 w-3 text-muted-foreground" />` with:
```tsx
                {c.source_type === "regulation" ? (
                  <Scale className="h-3 w-3 text-muted-foreground" />
                ) : (
                  <FileText className="h-3 w-3 text-muted-foreground" />
                )}
```
Replace the page span and the section span with:
```tsx
                {c.source_type !== "regulation" && (
                  <span className="text-muted-foreground">
                    · {c.source_type === "pdf" ? "page" : "part"} {c.page}
                  </span>
                )}
                {c.section && c.source_type !== "regulation" && (
                  <span className="truncate text-muted-foreground">
                    · {c.section}
                  </span>
                )}
```
After `<p className="mt-1 text-muted-foreground">{c.snippet}</p>` add:
```tsx
              {c.version_note && (
                <p className="mt-1 text-amber-700 dark:text-amber-400">{c.version_note}</p>
              )}
              {c.source_type === "regulation" && c.section && (
                <a
                  href={`https://www.ecfr.gov/current/title-48/section-${c.section}`}
                  target="_blank"
                  rel="noreferrer"
                  onClick={(e) => e.stopPropagation()}
                  className="mt-1 inline-flex items-center gap-1 font-medium text-primary hover:underline"
                >
                  Open on eCFR <ExternalLink className="h-3 w-3" />
                </a>
              )}
```

- [ ] **Step 3: Clause badge on document cards**

In `frontend/src/components/DocumentsPanel.tsx`, inside the badges row after the chunks badge:
```tsx
                      {(() => {
                        const linked = d.cited_clauses?.length ?? 0;
                        const missing = d.unresolved_clauses ?? [];
                        const total = linked + missing.length;
                        if (!total) return null;
                        return (
                          <Tooltip>
                            <TooltipTrigger asChild>
                              <span>
                                <Badge variant="secondary">
                                  Cites {total} clauses · {linked} linked
                                </Badge>
                              </span>
                            </TooltipTrigger>
                            <TooltipContent side="right" className="max-w-64">
                              {missing.length
                                ? `Not in library: ${missing.join(", ")}`
                                : "All cited clauses are in the FAR/DFARS library."}
                            </TooltipContent>
                          </Tooltip>
                        );
                      })()}
```
Add `flex-wrap` to that row's className: `"mt-1 flex flex-wrap items-center gap-2"`.

- [ ] **Step 4: Type-check and build**

Run (from `frontend/`): `npm run lint && npm run build`
Expected: no TypeScript errors; Vite build succeeds.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/lib/api.ts frontend/src/components/MessageBubble.tsx frontend/src/components/DocumentsPanel.tsx
git commit -m "feat(ui): eCFR clause citation cards and cited-clause badge"
```

---

### Task 6: GovCon eval on real SAM.gov solicitations

**Files:**
- Create: `backend/eval/govcon_docs/` (3 public solicitation PDFs)
- Create: `backend/eval/govcon_dataset.json`
- Create: `backend/eval/run_govcon_eval.py`
- Output: `backend/eval/results_govcon.md`

**Interfaces:**
- Consumes: `retrieve(query, mode="hybrid_rerank", top_k=5, doc_ids=, clause_ids=)`, `clauses.resolve_scope`, `clauses.load_clause_index`, `store.list_documents`, `run_eval._first_hit_rank`, `ingest_cli.py`.

- [ ] **Step 1: Acquire 3 real solicitations**

Pick 3 active public SAM.gov notices (combined synopsis/solicitation or RFP) that each attach a solicitation PDF citing FAR/DFARS clauses (Section I clause lists). Prefer at least one DoD notice (cites `252.204-7012`). Download the PDFs into `backend/eval/govcon_docs/` with short names (`rfp_a.pdf`, `rfp_b.pdf`, `rfp_c.pdf`). Record each notice ID + URL in the dataset `sources` field. If SAM.gov is not reachable without an API key from this machine, stop and ask the user for 3 PDFs.

- [ ] **Step 2: Ingest them**

Run: `.venv/bin/python ingest_cli.py eval/govcon_docs/*.pdf`
Then check: `.venv/bin/python -c "from app.retrieval import store; [print(d.doc_name, len(d.cited_clauses), d.unresolved_clauses) for d in store.list_documents()]"`
Note: `list_documents` doesn't merge sidecars; use `from app.ingestion import docmeta` + `docmeta.read_meta(d.doc_id)` to print `cited_clauses` counts. Expected: each RFP cites ≥5 linked clauses.

- [ ] **Step 3: Author the dataset**

Read each PDF and write `backend/eval/govcon_dataset.json` with exactly this shape — 30 cases: 8 `rfp_only`, 8 `clause_only`, 8 `combined`, 6 `unanswerable`. `gold_substrings` must be verbatim, lowercase-insensitive substrings of chunk text (copy from the PDF / the eCFR clause text; keep them short, 3–10 words, distinctive). Clause-only and combined questions must be about clauses the RFP actually cites.
```json
{
  "sources": [{"doc": "rfp_a.pdf", "notice_id": "<SAM notice id>", "url": "<sam.gov url>"}],
  "cases": [
    {"id": "a-rfp-1", "type": "rfp_only", "doc": "rfp_a.pdf",
     "question": "When are proposals due?", "gold_substrings": ["<verbatim due-date phrase>"]},
    {"id": "a-clause-1", "type": "clause_only", "doc": "rfp_a.pdf",
     "question": "What does 52.204-21 require for identifying system users?",
     "gold_substrings": ["identify information system users"]},
    {"id": "a-comb-1", "type": "combined", "doc": "rfp_a.pdf",
     "question": "Does this solicitation require basic safeguarding of contractor systems, and what must we do?",
     "gold_substrings": ["<verbatim RFP line citing 52.204-21>", "limit information system access to authorized users"]},
    {"id": "a-none-1", "type": "unanswerable", "doc": "rfp_a.pdf", "unanswerable": true,
     "question": "What was the incumbent's final contract price?", "gold_substrings": []}
  ]
}
```
(The `<...>` values above are filled from the actual PDFs in this step — every committed case has real text.)

- [ ] **Step 4: Write the eval runner**

Create `backend/eval/run_govcon_eval.py`:
```python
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


def scope_for(config: str, rfp_id: str, all_clause_ids: list[str]) -> tuple[list[str], list[str]]:
    if config == "rfp_only":
        return [rfp_id], []
    if config == "library_unscoped":
        return [rfp_id], all_clause_ids
    s = clauses.resolve_scope([rfp_id])
    return s.doc_ids, s.clause_ids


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
        for case in answerable:
            d, cl = scope_for(config, doc_ids[case["doc"]], all_clause_ids)
            chunks = retrieve(case["question"], mode="hybrid_rerank", top_k=TOP_K, doc_ids=d, clause_ids=cl)
            rr, hit = case_rr(chunks, case["gold_substrings"])
            rrs.append(rr)
            by_type[case["type"]].append(rr)
            hits += int(hit)
        out[config] = {
            "hit_at_5": hits / len(answerable),
            "mrr": statistics.mean(rrs),
            "mrr_by_type": {t: statistics.mean(v) for t, v in by_type.items() if v},
            "n": len(answerable),
        }
    return out


def run_refusal(cases: list[dict], doc_ids: dict[str, str]) -> dict:
    from app.generation.answer import _NOT_FOUND, generate_answer

    unanswerable = [c for c in cases if c.get("unanswerable")]
    correct = 0
    for case in unanswerable:
        s = clauses.resolve_scope([doc_ids[case["doc"]]])
        chunks = retrieve(case["question"], mode="hybrid_rerank", top_k=TOP_K, doc_ids=s.doc_ids, clause_ids=s.clause_ids)
        resp = generate_answer(case["question"], chunks)
        correct += int((not resp.grounded) or _NOT_FOUND.lower() in resp.answer.lower())
    return {"refusal_accuracy": correct / len(unanswerable) if unanswerable else 0.0, "n": len(unanswerable)}


def write_report(res: dict, refusal: dict | None, ecfr_date: str) -> None:
    label = {"rfp_only": "Solicitation only (no library)",
             "library_unscoped": "Library, unscoped (all clauses)",
             "library_scoped": "**Library scoped to cited clauses (Sourcebound)**"}
    n = res["library_scoped"]["n"]
    lines = [
        "# Sourcebound — GovCon Retrieval Eval", "",
        f"{n} answerable questions over 3 real SAM.gov solicitations · top-k = {TOP_K} · "
        f"FAR 52 + DFARS 252 from eCFR {ecfr_date} · hybrid + rerank.", "",
        "| Config | Hit@5 | MRR |", "|---|---:|---:|",
    ]
    for c in CONFIGS:
        lines.append(f"| {label[c]} | {res[c]['hit_at_5']:.1%} | {res[c]['mrr']:.3f} |")
    types = sorted(res["library_scoped"]["mrr_by_type"])
    lines += ["", "### MRR by question type", "",
              "| Type | " + " | ".join(CONFIGS) + " |", "|---|" + "---:|" * len(CONFIGS)]
    for t in types:
        lines.append(f"| {t} | " + " | ".join(f"{res[c]['mrr_by_type'].get(t, 0):.3f}" for c in CONFIGS) + " |")
    if refusal:
        lines += ["", f"**Honest refusal:** {refusal['refusal_accuracy']:.0%} of {refusal['n']} unanswerable questions."]
    lines += ["", "Reproduce: `python scripts/build_clause_library.py && "
              "python ingest_cli.py eval/govcon_docs/*.pdf && python eval/run_govcon_eval.py`"]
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
    missing = {c["doc"] for c in data["cases"]} - doc_ids.keys()
    if missing:
        print(f"not ingested: {sorted(missing)}", file=sys.stderr)
        return 1
    all_clause_ids = [v["doc_id"] for v in index["clauses"].values()]

    res = run(data["cases"], doc_ids, all_clause_ids)
    refusal = run_refusal(data["cases"], doc_ids) if args.refusal else None
    write_report(res, refusal, index["ecfr_date"])
    for c in CONFIGS:
        print(f"{c:18s} Hit@5={res[c]['hit_at_5']:.1%}  MRR={res[c]['mrr']:.3f}")
    print(f"report -> {RESULTS}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 5: Run it**

Run: `.venv/bin/python eval/run_govcon_eval.py` (add `--refusal` if `GROQ_API_KEY`/`GEMINI_API_KEY` is set).
Expected: three config lines + `results_govcon.md` written. Record the numbers exactly as printed. If `library_scoped` does not beat `library_unscoped`, do not tune the dataset to force it — report the result honestly and investigate with the inspector-style per-case ranks.

- [ ] **Step 6: Re-run the existing evals (library present)**

Run: `.venv/bin/python eval/run_eval.py --no-ragas` (needs the original sample docs ingested: `python eval/make_sample_docs.py && python ingest_cli.py eval/sample_docs/*.pdf`).
Expected: completes; numbers may shift slightly vs before (BM25 IDF now includes clause text). Keep the regenerated `results.md` as-is.

- [ ] **Step 7: Commit**

```bash
git add backend/eval/govcon_docs backend/eval/govcon_dataset.json backend/eval/run_govcon_eval.py backend/eval/results_govcon.md backend/eval/results.md
git commit -m "eval: GovCon retrieval eval over real SAM.gov solicitations"
```

---

### Task 7: Docs

**Files:**
- Modify: `README.md` (new "GovCon: solicitations + FAR/DFARS clauses" section)
- Modify: `GUIDE.md` (new §4.13 + eval table in §6)

- [ ] **Step 1: README section**

Add a section covering: what it does (upload a solicitation → answers cite RFP pages and the exact FAR/DFARS clauses it incorporates, with eCFR links and version-mismatch notes); setup (`docker compose up -d`, `python scripts/build_clause_library.py`, restart API); the scope rule table from spec §4.4; the `results_govcon.md` table copied verbatim from the Task 6 output.

- [ ] **Step 2: GUIDE section**

Add §4.13 "GovCon clause library" explaining: eCFR fetch (`Accept-Encoding: gzip` requirement), parsing rules (clause-only sections, `[Reserved]` skipped), scope rule and why uncited clauses are excluded (unscoped questions would drown in thousands of clause chunks), the sidecar merge-order gotcha (`generate_meta` rewrites the file), and version notes. Add the GovCon results table to §6 verbatim from `results_govcon.md`.

- [ ] **Step 3: Commit**

```bash
git add README.md GUIDE.md
git commit -m "docs: document GovCon clause library and eval results"
```

---

## Self-Review Notes

- Spec coverage: §4.1 → Task 4 (+ parser in Task 1); §4.2 → Task 1; §4.3 → Task 3 Step 5; §4.4 → Task 1 (`resolve_scope`) + Task 2; §4.5 → Task 3 Step 6; §4.6/§4.6a → Tasks 2, 3; §4.7 → Task 5; §5 error handling → Tasks 1 (missing index), 3 (never-fatal ingest), 4 (fetch-before-write); §6 → Task 6; §7 → Tasks 1–3 tests; §8 → Task 7.
- Deviation from spec, deliberate: prompt labels use `Document:` (not `Solicitation:`) because Sourcebound still serves non-solicitation docs.
- `scroll_all_chunks(None)` keeps returning every chunk (BM25 must index clauses); only `list_documents` excludes regulation.
