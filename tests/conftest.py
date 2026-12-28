"""Pytest configuration: sys.path, offscreen Qt and font discovery.

Kept free of GUI imports so pure protocol/sim/navigation tests run even when
Qt cannot be loaded; tests/test_gui.py imports PyQt5 only inside the tests.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
for _p in (str(REPO), str(REPO / "host"), str(REPO / "protocol")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

# No display required: Qt uses the offscreen platform plugin.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# Qt's offscreen plugin on Windows looks for fonts in a directory conda's
# PyQt5 does not ship; point it at the Windows font directory when present.
if sys.platform == "win32":
    _fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    if _fonts.is_dir():
        os.environ.setdefault("QT_QPA_FONTDIR", str(_fonts))
