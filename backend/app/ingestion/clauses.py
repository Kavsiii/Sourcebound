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

from ..models import Chunk, Citation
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
        head_el = div.find("HEAD")
        head = _text(head_el) if head_el is not None else ""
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


_MAX_CITING_CHUNKS = 3  # back-link candidates kept per clause


def resolve(
    refs: dict[str, str | None],
    index: dict | None,
    chunks: list[Chunk] | None = None,
) -> tuple[list[dict], list[str]]:
    """Split refs into library hits and unresolved numbers.

    With ``chunks`` (the citing document's chunks), each hit also records the
    ids of the chunks that mention it, so retrieval can bring the RFP's own
    clause-list row next to the clause text (see pipeline._add_backlink).
    """
    lib = (index or {}).get("clauses", {})
    mentions: dict[str, list[str]] = {}
    for c in chunks or []:
        for no in extract_clause_refs(c.text):
            ids = mentions.setdefault(no, [])
            if len(ids) < _MAX_CITING_CHUNKS:
                ids.append(c.id)
    cited: list[dict] = []
    unresolved: list[str] = []
    for no, date in refs.items():
        hit = lib.get(no)
        if hit:
            cited.append({
                "clause": no, "doc_id": hit["doc_id"], "title": hit["title"],
                "cited_date": date, "chunk_ids": mentions.get(no, []),
            })
        else:
            unresolved.append(no)
    return cited, unresolved


@dataclass
class Scope:
    doc_ids: list[str] | None
    clause_ids: list[str] = field(default_factory=list)
    cited_dates: dict[str, str] = field(default_factory=dict)
    # clause doc_id → ids of in-scope document chunks that cite that clause
    backlinks: dict[str, list[str]] = field(default_factory=dict)


def resolve_scope(doc_ids: list[str] | None) -> Scope:
    """Selected docs (or all docs when None) + the library clauses they cite."""
    if doc_ids:
        metas = [docmeta.read_meta(d) or {} for d in doc_ids]
    else:
        metas = docmeta.all_meta()
    clause_ids: list[str] = []
    dates: dict[str, str] = {}
    conflicts: set[str] = set()
    backlinks: dict[str, list[str]] = {}
    for meta in metas:
        for c in meta.get("cited_clauses") or []:
            if c["doc_id"] not in clause_ids:
                clause_ids.append(c["doc_id"])
            links = backlinks.setdefault(c["doc_id"], [])
            links.extend(i for i in c.get("chunk_ids") or [] if i not in links)
            d = c.get("cited_date")
            if not d:
                continue
            if c["clause"] in dates and dates[c["clause"]] != d:
                conflicts.add(c["clause"])
            dates.setdefault(c["clause"], d)
    for no in conflicts:
        dates.pop(no, None)
    backlinks = {k: v for k, v in backlinks.items() if v}
    return Scope(list(doc_ids) if doc_ids else None, clause_ids, dates, backlinks)


def annotate_versions(
    citations: list[Citation], cited_dates: dict[str, str], index: dict | None
) -> None:
    """Mutates regulation citations: version_note when RFP and library dates differ."""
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
