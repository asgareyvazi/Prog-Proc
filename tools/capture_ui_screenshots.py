"""Capture the focused Prog-Proc shell at the three sizes the UI brief requires.

Runs only where Qt can start (CI sets QT_QPA_PLATFORM=offscreen). Qt is imported inside
``main`` so the module imports, and its size plan can be tested, without a display.

For each size the script writes ``shell_<w>x<h>.png`` and a ``manifest.json`` that records the
real window size, the widget's minimum size hint and whether the image has any colour variety.
A blank or null capture is an error. A minimum size larger than the target is recorded, not hidden:
it is a layout finding for the report.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

SIZES: tuple[tuple[int, int], ...] = ((1280, 800), (1366, 768), (1920, 1080))


def _has_colour_variety(image: object) -> bool:
    # Sample a grid of pixels; a real window has many distinct colours, a blank one has one.
    width, height = image.width(), image.height()  # type: ignore[attr-defined]
    seen: set[int] = set()
    for x in range(0, width, max(1, width // 40)):
        for y in range(0, height, max(1, height // 25)):
            seen.add(image.pixel(x, y))  # type: ignore[attr-defined]
            if len(seen) > 4:
                return True
    return False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out-dir", type=Path, default=Path("screenshots"))
    args = parser.parse_args(argv)
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    args.out_dir.mkdir(parents=True, exist_ok=True)

    from PySide6.QtWidgets import QApplication

    from drilling_intelligence.ui.main_window import FOCUSED_NAVIGATION_MODE, MainWindow

    app = QApplication.instance() or QApplication([])
    records: list[dict[str, object]] = []
    failures: list[str] = []
    for width, height in SIZES:
        window = MainWindow(
            startup_workspace="",
            startup_well="",
            config_path="",
            navigation_mode=FOCUSED_NAVIGATION_MODE,
        )
        window.resize(width, height)
        window.show()
        for _ in range(5):
            app.processEvents()
        image = window.grab().toImage()
        name = f"shell_{width}x{height}.png"
        path = args.out_dir / name
        saved = image.save(str(path), "PNG")
        hint = window.minimumSizeHint()
        colour_ok = not image.isNull() and _has_colour_variety(image)
        if not (saved and colour_ok):
            failures.append(f"{name}: saved={saved} colour_variety={colour_ok}")
        records.append(
            {
                "file": name,
                "target": [width, height],
                "actual": [window.width(), window.height()],
                "minimum_size_hint": [hint.width(), hint.height()],
                "fits_minimum": hint.width() <= width and hint.height() <= height,
                "colour_variety": colour_ok,
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest() if saved else None,
            }
        )
        window.close()

    (args.out_dir / "manifest.json").write_text(
        json.dumps({"sizes": records, "failures": failures}, indent=2) + "\n", encoding="utf-8"
    )
    for record in records:
        print(record)
    if failures:
        print("screenshot failures:", failures, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
