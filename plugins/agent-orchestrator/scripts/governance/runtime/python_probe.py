"""Exit successfully only when the discovered interpreter is supported."""

from __future__ import annotations

import sys


raise SystemExit(0 if sys.version_info >= (3, 10) else 1)
