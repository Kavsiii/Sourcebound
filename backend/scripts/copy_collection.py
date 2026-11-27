"""Copy the local Qdrant collection (vectors + payloads) to another Qdrant, e.g. Qdrant Cloud.

    QDRANT_CLOUD_URL=https://xxx.cloud.qdrant.io QDRANT_CLOUD_API_KEY=... \
        python scripts/copy_collection.py

Reads the source from the normal settings (QDRANT_URL / QDRANT_API_KEY, local
by default) and copies points as-is, so nothing is re-embedded. Re-running is
safe: point ids are deterministic, so existing points are overwritten.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dotenv import load_dotenv  # noqa: E402
from qdrant_client import QdrantClient  # noqa: E402
from qdrant_client.http import models as qm  # noqa: E402

from app.config import get_settings  # noqa: E402

BATCH = 256


def main() -> int:
    load_dotenv(Path(__file__).resolve().parents[2] / ".env")
    url, key = os.getenv("QDRANT_CLOUD_URL"), os.getenv("QDRANT_CLOUD_API_KEY")
    if not url or not key:
        print("set QDRANT_CLOUD_URL and QDRANT_CLOUD_API_KEY", file=sys.stderr)
        return 1
    s = get_settings()
    name = s.sourcebound_collection
    src = QdrantClient(url=s.qdrant_url, api_key=s.qdrant_api_key or None)
    dst = QdrantClient(url=url, api_key=key, timeout=120)

    info = src.get_collection(name)
    if not dst.collection_exists(name):
        dst.create_collection(collection_name=name, vectors_config=info.config.params.vectors)
    for field in ("doc_id", "source_type"):  # both are filtered on at query time
        dst.create_payload_index(name, field_name=field, field_schema=qm.PayloadSchemaType.KEYWORD)

    offset, copied = None, 0
    while True:
        records, offset = src.scroll(
            collection_name=name, limit=BATCH, offset=offset, with_payload=True, with_vectors=True
        )
        if records:
            dst.upsert(
                collection_name=name,
                points=[qm.PointStruct(id=r.id, vector=r.vector, payload=r.payload) for r in records],
                wait=True,
            )
            copied += len(records)
            print(f"\rcopied {copied}", end="", flush=True)
        if offset is None:
            break
    print(f"\n[ok] {copied} points -> {name} (source {src.count(name).count}, target {dst.count(name).count})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
