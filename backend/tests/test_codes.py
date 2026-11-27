"""Code linking: detection, definition vs mention, ask-time links, slot balancing."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.ingestion import codes  # noqa: E402
from app.ingestion.loader import PageText  # noqa: E402
from app.models import Chunk, RetrievedChunk  # noqa: E402


def _chunk(cid, text, doc="d", page=1, section=None):
    return Chunk(id=cid, doc_id=doc, doc_name=doc, page=page, chunk_index=0,
                 text=text, section=section)


def test_find_codes_and_keys():
    text = "Alarm SV-0401 on spindle; material EN8 per IS 2062; replaced BRG-6205-2RS. ALARM:1 then error:15."
    assert codes.find_codes(text) == ["SV-0401", "EN8", "IS 2062", "BRG-6205-2RS", "ALARM:1", "error:15"]
    assert codes.code_key("SV-0401") == codes.code_key("sv0401") == "SV0401"
    assert codes.code_key("alarm 1") == codes.code_key("ALARM:1") == "ALARM1"
    assert codes.find_codes("Step 3: remove the cover.") == []  # mixed case, no digit glue


def test_definition_lines():
    raw = "\n".join([
        "F1 Overcurrent Motor power does not correspond to inverter power",  # defines F1
        "If F1 persists, check the motor cable.",                             # mention only
        "| ID | Alarm Code Description |",
        "| 1 | Hard limit has been triggered. Re-homing is recommended. |",  # defines ALARM1
        "| 2 | Soft limit alarm. Target exceeds travel. |",
        "",
        "| 3 | not under a family header any more |",                         # no family
    ])
    got = [(k, label) for k, label, _ in codes.definition_lines(raw)]
    assert got == [("F1", "F1"), ("ALARM1", "ALARM:1"), ("ALARM2", "ALARM:2")]


def test_index_document_defs_mentions_and_filename():
    manual = [_chunk("m0", "F1 Overcurrent Motor power does not correspond", doc="man"),
              _chunk("m2", "F2 Overvoltage Main supply voltage too high", doc="man"),
              _chunk("m1", "Reset F1 by pressing the OK key twice.", doc="man")]
    pages = [PageText(page=1, text=" ".join(c.text for c in manual),
                      raw="\n".join(c.text for c in manual))]
    idx = codes.index_document("V20 manual.pdf", pages, manual)
    assert idx["F1"]["defs"] == ["m0"] and idx["F1"]["mentions"] == []  # own code: not a mention

    sheet = [_chunk("s0", "Grade EN8 medium carbon steel, tensile 700 MPa")]
    assert codes.index_document("EN8_datasheet.md", [PageText(1, sheet[0].text)], sheet)["EN8"]["defs"] == ["s0"]

    spec = [_chunk("p0", "Bracket material: EN8, drive fault F1 seen at commissioning"),
            _chunk("p1", "EN8 shall conform to IS 1570 grade 40C8.")]  # lone code-led prose line
    idx = codes.index_document("bracket_spec.md", [PageText(1, "\n".join(c.text for c in spec))], spec)
    assert idx["EN8"] == {"label": "EN8", "defs": [], "mentions": ["p0", "p1"]}


def test_resolve_links_query_codes_then_second_hop(monkeypatch):
    metas = [
        {"doc_id": "man", "codes": {"ALARM1": {"label": "ALARM:1", "defs": ["m0"], "mentions": []}}},
        {"doc_id": "sheet", "codes": {"EN8": {"label": "EN8", "defs": ["s0"], "mentions": []}}},
        {"doc_id": "spec", "codes": {"EN8": {"label": "EN8", "defs": [], "mentions": ["p0"]}}},
        {"doc_id": "log", "codes": {"ALARM1": {"label": "ALARM:1", "defs": [], "mentions": ["l3"]}}},
    ]
    monkeypatch.setattr(codes.docmeta, "all_meta", lambda: metas)

    q = codes.resolve_links("what does alarm 1 mean?", None, limit=12)
    assert q.chunk_ids == ["m0"] and q.labels == {"m0": "ALARM:1"} and q.backlinks == {"m0": ["l3"]}

    # No code in the question: nothing linked yet. The pipeline's second hop then
    # adds the codes found in its top hits (here the spec's "Material: EN8" chunk).
    s = codes.resolve_links("how strong is the bracket?", ["spec"], limit=12)
    assert s.chunk_ids == []
    assert s.add(codes.keys_in("Bracket material: EN8")) == ["s0"] and s.backlinks == {"s0": ["p0"]}
    assert s.add(["EN8"]) == []  # already linked

    assert codes.resolve_links("nothing coded here", None, limit=12).chunk_ids == []
    assert codes.resolve_links("ALARM:1 and EN8", None, limit=1).chunk_ids == ["m0"]


def _rc(cid, score):
    return RetrievedChunk(chunk=_chunk(cid, "t"), score=score)


def test_balance_keeps_slots_for_linked_and_plain():
    from app.retrieval.pipeline import _balance
    ranked = [_rc(f"p{i}", 10 - i) for i in range(6)] + [_rc("L1", 1), _rc("L2", 0.5)]
    out = _balance(ranked, 5, 2, lambda r: r.chunk.id.startswith("L"))
    assert [r.chunk.id for r in out] == ["p0", "p1", "p2", "L1", "L2"]
    assert [r.chunk.id for r in _balance(ranked[:6], 3, 2, lambda r: False)] == ["p0", "p1", "p2"]


def test_backlink_swaps_lowest_slot():
    from app.retrieval.pipeline import _add_backlink
    picked = [_rc("m0", 9), _rc("x", 3), _rc("y", 1)]
    log = _chunk("l3", "2026-03-04 ALARM:1 cleaned X limit switch")
    out = _add_backlink(picked, 3, {"m0": ["l3"]}, lambda ids: [log])
    assert [r.chunk.id for r in out] == ["m0", "x", "l3"] and out[-1].source == "backlink"
    assert _add_backlink(out, 3, {"m0": ["l3"]}, lambda ids: []) == out  # already present


def test_upsert_chunks_batches_under_qdrant_body_limit(monkeypatch):
    from app.retrieval import store

    calls = []

    class FakeClient:
        def upsert(self, collection_name, points, wait):
            calls.append(len(points))

    monkeypatch.setattr(store, "get_client", lambda: FakeClient())
    n = store.UPSERT_BATCH * 2 + 5
    chunks = [_chunk(f"00000000-0000-0000-0000-{i:012d}", "t") for i in range(n)]
    store.upsert_chunks(chunks, [[0.0]] * n)
    assert calls == [store.UPSERT_BATCH, store.UPSERT_BATCH, 5]
