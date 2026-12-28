"""PigBear PyQt5 monitoring host (protocol v1).

Run as ``python -m host.pigbear_host`` from the repository root or
``python -m pigbear_host`` with ``host/`` and ``protocol/`` on PYTHONPATH.
Importing this package adds ``protocol/`` to ``sys.path`` so
``import pigbear_protocol`` always resolves to the repository's reference
implementation.
"""

from __future__ import annotations

import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
_PROTOCOL_DIR = str(_REPO_ROOT / "protocol")
if _PROTOCOL_DIR not in sys.path:
    sys.path.insert(0, _PROTOCOL_DIR)

__version__ = "1.0.0"
__all__ = ["__version__"]
