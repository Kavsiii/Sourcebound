"""Code linking: alarm/fault codes, parameters, material grades, part numbers, standards.

Factory documents are full of codes that point at other documents: an operator
asks about ``ALARM:1``, a design spec says ``Material: EN8``, a repair log says
``replaced BRG-6205``. The explanation lives elsewhere — a manual's alarm table,
a datasheet, a parts list.

At ingest each document records, per code:
  * **definitions** — chunks that *explain* the code (a table row or line that
    starts with it, a heading that names it, a file named after it);
  * **mentions**    — chunks that merely use it.

At ask time, codes in the question and codes mentioned by the selected documents
are linked to their definitions in *any* document (``resolve_links``). Codes that
nobody defines are ignored, which is what keeps junk tokens ("M6", "A4") harmless.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..models import Chunk
from . import docmeta
from .loader import PageText

_CODE = (
    r"(?:IS|ISO|EN|ASTM|DIN|BS)\s\d{2,5}"                 # standards: IS 2062, ISO 9001
    r"|(?i:alarm|error|fault)\s?[:#]?\s?\d{1,4}"           # ALARM:1, error:15, Alarm 401
    r"|[A-Z]{1,6}-?\d{1,5}[A-Z]{0,3}(?:-[A-Z0-9]{1,6})*"   # SV0401, EN8, SS304L, F1, BRG-6205-2RS
)
CODE_RE = re.compile(rf"(?<![\w-])({_CODE})(?![\w-])")
_AT_START = re.compile(rf"({_CODE})(?![\w-])")
# Table header naming the code family of numeric rows: "| ID | Alarm Code Description |"
_FAMILY_RE = re.compile(r"\b(alarm|error|fault)\s+codes?\b", re.I)
_NUM_ROW_RE = re.compile(r"(\d{1,4})\b\W+(.*)")
_ROW_PREFIX_RE = re.compile(r"^[\s|*`>#\-•]+")
_WORD_RE = re.compile(r"[A-Za-z]{2,}")

MAX_DEFS = 3      # definition chunks kept per code from table rows / headings
FILE_DEFS = 8     # a file named after a code defines it with all of its chunks (up to this)
MAX_MENTIONS = 3  # mention chunks kept per code per doc (back-link candidates)


def code_key(code: str) -> str:
    """Normalise for matching: ``SV-0401`` == ``SV0401``, ``ALARM:1`` == ``alarm 1``."""
    return re.sub(r"[\s:#\-]", "", code.upper())


def find_codes(text: str) -> list[str]:
    """Code-shaped tokens in running text, in order (surface form)."""
    return [m.group(1) for m in CODE_RE.finditer(text)]


def _squash(text: str) -> str:
    return " ".join(text.split())


def definition_lines(raw: str) -> list[tuple[str, str, str]]:
    """(key, label, line) for each line that defines a code.

    A line defines a code when it *starts* with it and goes on to describe it
    (2+ words), or when it is a numeric row under an "Alarm/Error/Fault code"
    table header. ponytail: line heuristics, a PDF line that wraps so a code
    lands at its start reads as a definition; layout-aware parsing if it bites.
    """
    out: list[tuple[str, str, str]] = []
    family: str | None = None
    lines = [_ROW_PREFIX_RE.sub("", ln).strip() for ln in raw.splitlines()]
    for i, s in enumerate(lines):
        if not s:
            family = None
            continue
        fam = _FAMILY_RE.search(s)
        if fam and len(s.split()) <= 8:
            family = fam.group(1).upper()
            continue
        m = _AT_START.match(s)
        if m and len(_WORD_RE.findall(s[m.end():])) >= 2:
            out.append((code_key(m.group(1)), m.group(1), s))
            continue
        # Code alone on its line, description on the next (PDF table cells: "F1" / "Overcurrent").
        nxt = next((x for x in lines[i + 1 : i + 3] if x), "")
        if m and m.end() == len(s) and _WORD_RE.search(nxt) and not _AT_START.match(nxt):
            out.append((code_key(m.group(1)), m.group(1), f"{s} {nxt}"))
            continue
        n = _NUM_ROW_RE.match(s) if family else None
        if n and len(_WORD_RE.findall(n.group(2))) >= 2:
            out.append((f"{family}{n.group(1)}", f"{family}:{n.group(1)}", s))
    return out


def index_document(doc_name: str, pages: list[PageText], chunks: list[Chunk]) -> dict:
    """Sidecar ``codes`` field: {key: {"label", "defs": [chunk_id], "mentions": [chunk_id]}}."""
    codes: dict[str, dict] = {}

    def entry(key: str, label: str) -> dict:
        return codes.setdefault(key, {"label": label, "defs": [], "mentions": []})

    def add(lst: list[str], cid: str, cap: int) -> None:
        if cid not in lst and len(lst) < cap:
            lst.append(cid)

    by_page: dict[int, list[Chunk]] = {}
    for c in chunks:
        by_page.setdefault(c.page, []).append(c)

    # 1. Table rows / lines that start with a code → the chunk holding that line.
    # Pages that define many codes are the real lists (fault table, parameter
    # list); a page defining one is usually a passing reference, so dense pages
    # win the MAX_DEFS slots.
    # A lone code-led line in prose ("EN8 shall conform to IS 1570") is a mention,
    # so a page needs 2+ such lines to count as a list.
    found = [(p, d) for p in pages if len(d := definition_lines(p.raw or p.text)) >= 2]
    for p, defs in sorted(found, key=lambda pd: -len(pd[1])):
        page_chunks = by_page.get(p.page, [])
        for key, label, line in defs:
            probe = _squash(line)[:40]
            hit = next((c for c in page_chunks if probe in _squash(c.text)), None)
            if hit:
                add(entry(key, label)["defs"], hit.id, MAX_DEFS)

    # 2. Headings name a section's code; a file named after a code is about it as a
    # whole — its property table may never repeat the code ("EN8_Material_Datasheet.md").
    named = {code_key(x): x for x in find_codes(re.sub(r"[_.]", " ", doc_name))}
    for c in chunks:
        for code in find_codes(c.section or ""):
            add(entry(code_key(code), code)["defs"], c.id, MAX_DEFS)
        for key, label in named.items():
            add(entry(key, label)["defs"], c.id, FILE_DEFS)

    # 3. Everything else is a mention (codes this doc defines itself don't count).
    for c in chunks:
        for code in find_codes(c.text):
            key = code_key(code)
            if key in codes and codes[key]["defs"]:
                continue
            add(entry(key, code)["mentions"], c.id, MAX_MENTIONS)
    return codes


@dataclass
class Links:
    """Definition chunks to add to the rerank pool for one question.

    Built from the question's codes (``resolve_links``); the pipeline then calls
    ``add`` with the codes found in its top hits, so whatever the answer is about
    to cite pulls in what its codes mean (second hop).
    """

    chunk_ids: list[str] = field(default_factory=list)
    labels: dict[str, str] = field(default_factory=dict)        # def chunk id → code label
    backlinks: dict[str, list[str]] = field(default_factory=dict)  # def chunk id → mention chunk ids
    index: dict[str, dict] = field(default_factory=dict, repr=False)  # key → {label, defs, mentions}
    limit: int = 24

    def add(self, keys) -> list[str]:
        """Link these code keys; returns the newly added definition chunk ids."""
        new: list[str] = []
        for key in dict.fromkeys(keys):
            e = self.index.get(key)
            for cid in (e or {}).get("defs", [])[:FILE_DEFS]:
                if len(self.chunk_ids) >= self.limit:
                    return new
                if cid in self.chunk_ids:
                    continue
                self.chunk_ids.append(cid)
                new.append(cid)
                self.labels[cid] = e["label"]
                if e["mentions"]:
                    self.backlinks[cid] = e["mentions"][:MAX_MENTIONS]
        return new


def keys_in(text: str) -> list[str]:
    return [code_key(c) for c in find_codes(text)]


def resolve_links(question: str, doc_ids: list[str] | None, limit: int) -> Links:
    """Index every defined code, then link the ones the question names.

    Back-links (where a code is used) come from the selected docs, or from all
    docs when nothing is selected. ponytail: reads every sidecar per question,
    fine for hundreds of docs; an in-memory index invalidated on ingest/delete
    is the upgrade if it ever shows up in a trace.
    """
    index: dict[str, dict] = {}
    for meta in docmeta.all_meta():
        in_scope = not doc_ids or meta.get("doc_id") in doc_ids
        for key, e in (meta.get("codes") or {}).items():
            slot = index.setdefault(key, {"label": e.get("label") or key, "defs": [], "mentions": []})
            if e.get("defs"):
                slot["defs"].extend(e["defs"])
                slot["label"] = e.get("label") or key
            if in_scope:
                slot["mentions"].extend(e.get("mentions") or [])
    links = Links(index=index, limit=limit)
    links.add(keys_in(question.upper()))
    return links


def code_counts(meta: dict, linked: set[str]) -> tuple[int, int]:
    """(codes this doc mentions, how many of them some document defines)."""
    mentioned = [k for k, e in (meta.get("codes") or {}).items() if e.get("mentions")]
    return len(mentioned), sum(1 for k in mentioned if k in linked)


def defined_keys() -> set[str]:
    return {
        k
        for meta in docmeta.all_meta()
        for k, e in (meta.get("codes") or {}).items()
        if e.get("defs")
    }
