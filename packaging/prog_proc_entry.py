"""Frozen entry point for the Prog-Proc desktop executable.

PyInstaller imports this module with ``__name__ == "__main__"``, so the guard
below is what actually launches the product. Keeping the entry this thin means
the bundle exercises exactly the same ``drilling_intelligence.ui.app:main`` that
the ``prog-proc-ui`` console script runs, with no frozen-only code path.
"""

from __future__ import annotations

from drilling_intelligence.ui.app import main

if __name__ == "__main__":
    raise SystemExit(main())
