"""Download the real machine manuals used by the factory eval (not committed: copyrighted).

    python eval/fetch_manuals.py

Files land in eval/factory_docs/ next to the committed synthetic plant documents
and the GPLv3 Grbl docs. Already-downloaded files are skipped.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

DEST = Path(__file__).resolve().parent / "factory_docs"

MANUALS = {
    # Siemens SINAMICS V20 inverter, Operating Instructions 01/2018 (official Siemens CDN).
    "Siemens_SINAMICS_V20_Operating_Instructions.pdf":
        "https://cache.industry.siemens.com/dl/files/193/109756193/att_942991/v1/V20_op_instr_0118_en-US.pdf",
    # ELGi EN 11 screw air compressor product manual (hosted by an ELGi dealer).
    "ELGi_EN11_Compressor_Product_Manual.pdf":
        "https://penryair.com/cdn/shop/files/en11-product_manual.pdf",
}


def main() -> int:
    DEST.mkdir(parents=True, exist_ok=True)
    for name, url in MANUALS.items():
        out = DEST / name
        if out.exists():
            print(f"[skip] {name}")
            continue
        # curl, not urllib/httpx: it uses the OS trust store, which has the DigiCert
        # G5 root Siemens' CDN chains to (older certifi bundles don't).
        data = subprocess.run(
            ["curl", "-fsSL", "-A", "Mozilla/5.0", "--max-time", "600", url],
            check=True, capture_output=True,
        ).stdout
        if not data.startswith(b"%PDF"):
            print(f"[fail] {name}: not a PDF", file=sys.stderr)
            return 1
        out.write_bytes(data)
        print(f"[ok] {name} ({len(data) / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
