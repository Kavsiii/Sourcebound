"""CLI: ingest one or more documents (PDF/DOCX/TXT/MD) into Sourcebound.

    python ingest_cli.py path/to/a.pdf path/to/b.docx

Like the API, the original file is stored as data/uploads/{doc_id}{ext} so
citations can open it in the PDF viewer.
"""
from __future__ import annotations

import sys
from pathlib import Path

from app.config import get_settings
from app.ingestion.chunker import new_doc_id
from app.service import ingest_file


def main(argv: list[str]) -> int:
    if not argv:
        print("usage: python ingest_cli.py <file1> [file2 ...]")
        return 1
    for arg in argv:
        p = Path(arg)
        if not p.exists():
            print(f"skip (not found): {p}")
            continue
        raw = p.read_bytes()
        dest = get_settings().upload_dir / f"{new_doc_id(p.name, raw)}{p.suffix.lower()}"
        dest.write_bytes(raw)
        info = ingest_file(str(dest), p.name, raw)
        print(f"[ok] {info.doc_name}: {info.pages} pages -> {info.chunks} chunks")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
