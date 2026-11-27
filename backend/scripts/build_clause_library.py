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
        doc_chunks = chunk_document(
            doc_id, doc_name, [PageText(page=1, text=s["text"])], "regulation"
        )
        for c in doc_chunks:
            c.section = s["clause"]  # citations link to eCFR by clause number
        chunks.extend(doc_chunks)
        index["clauses"][s["clause"]] = {
            "doc_id": doc_id, "title": s["title"], "date": s["date"],
        }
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
