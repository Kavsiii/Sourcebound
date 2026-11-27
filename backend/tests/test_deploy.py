"""Public-demo safety (read-only) and demo-data seeding."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

from app.api import main  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.seed import seed_demo_data  # noqa: E402


def test_read_only_blocks_ingest_and_delete(monkeypatch):
    monkeypatch.setattr(get_settings(), "read_only", True)
    client = TestClient(main.app)  # no `with`: lifespan (model warm-up) doesn't run
    r = client.post("/ingest", files={"files": ("x.txt", b"hello", "text/plain")})
    assert r.status_code == 403
    assert client.delete("/documents/abc").status_code == 403
    assert client.get("/health").json()["read_only"] is True


def test_seed_copies_only_missing_files(tmp_path):
    src, dest = tmp_path / "demo", tmp_path / "data"
    (src / "meta").mkdir(parents=True)
    (src / "meta" / "a.json").write_text("seed")
    (src / "meta" / "b.json").write_text("seed")
    (dest / "meta").mkdir(parents=True)
    (dest / "meta" / "b.json").write_text("local")
    assert seed_demo_data(src, dest) == 1
    assert (dest / "meta" / "a.json").read_text() == "seed"
    assert (dest / "meta" / "b.json").read_text() == "local"


def test_seed_missing_source_is_noop(tmp_path):
    assert seed_demo_data(tmp_path / "nope", tmp_path / "data") == 0
