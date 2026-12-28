"""Module entry point: ``python -m host.pigbear_host`` or ``python -m pigbear_host``."""

from __future__ import annotations

import sys

from .gui import main

if __name__ == "__main__":
    sys.exit(main())
