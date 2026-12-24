"""Regenerate qiro.ico from assets/widget/brij-dir-4.png.

Needs Pillow (PIL). Run from the repo root:
    python packaging/windows/make_icon.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ART = ROOT / "assets" / "widget" / "brij-dir-4.png"
OUT_DIR = Path(__file__).resolve().parent
ICO = OUT_DIR / "qiro.ico"
PNG = OUT_DIR / "qiro.png"
SIZES = [16, 24, 32, 48, 64, 128, 256]


def main() -> int:
    from PIL import Image

    art = Image.open(ART).convert("RGBA")
    side = max(art.size) + 24
    canvas = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    canvas.paste(art, ((side - art.width) // 2, (side - art.height) // 2), art)
    canvas.save(PNG)
    canvas.save(ICO, format="ICO", sizes=[(size, size) for size in SIZES])
    print(f"wrote {ICO} and {PNG}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
