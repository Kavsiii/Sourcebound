"""Seed bundled demo data (sidecars, clause index, original files) at startup.

Hosted demos (HF Spaces free tier) have no persistent disk: Qdrant Cloud keeps
the vectors, but data/meta and data/uploads vanish on every restart. The image
ships them under demo_data/ and they are copied in here. Existing files are
never overwritten, so local dev data is left alone.
"""
from __future__ import annotations

import shutil
from pathlib import Path

DEMO_DIR = Path(__file__).resolve().parents[1] / "demo_data"


def seed_demo_data(src: Path, dest: Path) -> int:
    """Copy files from src into dest where missing. Returns how many were copied."""
    if not src.is_dir():
        return 0
    copied = 0
    for f in src.rglob("*"):
        if not f.is_file():
            continue
        target = dest / f.relative_to(src)
        if target.exists():
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, target)
        copied += 1
    return copied
