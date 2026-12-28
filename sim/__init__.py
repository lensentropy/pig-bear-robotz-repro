"""PigBear robot / active-suspension simulator package.

Importing this package makes the repository's ``protocol/`` directory
importable as ``pigbear_protocol`` so ``python -m sim.robot_sim`` works from a
plain checkout without setting PYTHONPATH.
"""

from __future__ import annotations

import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
_PROTOCOL_DIR = str(_REPO_ROOT / "protocol")
if _PROTOCOL_DIR not in sys.path:
    sys.path.insert(0, _PROTOCOL_DIR)

__all__ = ["__version__"]
__version__ = "1.0.0"
