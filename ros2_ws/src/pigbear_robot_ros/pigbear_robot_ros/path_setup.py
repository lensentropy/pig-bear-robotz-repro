from __future__ import annotations

import sys
from pathlib import Path
from typing import Optional


def ensure_repo_paths() -> Optional[Path]:
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "protocol" / "pigbear_protocol.py").is_file() and (
            parent / "host" / "pigbear_host" / "navigation.py"
        ).is_file():
            for p in (str(parent), str(parent / "protocol"), str(parent / "host")):
                if p not in sys.path:
                    sys.path.insert(0, p)
            return parent
    return None
