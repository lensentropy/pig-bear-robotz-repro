"""Convenience launcher: ``python host/run_host.py [--connect]``.

Equivalent to ``python -m host.pigbear_host`` from the repository root.
"""

from __future__ import annotations

import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_REPO = _HERE.parent
for _p in (str(_HERE), str(_REPO), str(_REPO / "protocol")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from pigbear_host.gui import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
