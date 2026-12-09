"""Public identity contract for the standalone Prog-Proc desktop product."""

from __future__ import annotations

import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_desktop_parser_uses_prog_proc_identity_without_importing_qt() -> None:
    import sys

    before = sys.modules.get("PySide6.QtWidgets")
    from drilling_intelligence.ui.app import build_parser

    parser = build_parser()
    assert parser.prog == "prog-proc"
    assert "programs" in parser.description.lower()
    assert "procedures" in parser.description.lower()
    assert sys.modules.get("PySide6.QtWidgets") is before


def test_product_identity_is_centralized_and_english() -> None:
    from drilling_intelligence.ui.product_identity import (
        DESKTOP_COMMAND,
        PRODUCT_DESCRIPTION,
        PRODUCT_DISPLAY_NAME,
        PRODUCT_NAME,
    )

    assert PRODUCT_NAME == "Prog-Proc"
    assert PRODUCT_DISPLAY_NAME.startswith("Prog-Proc")
    assert "Drilling Program" in PRODUCT_DISPLAY_NAME
    assert "program" in PRODUCT_DESCRIPTION.lower()
    assert "procedure" in PRODUCT_DESCRIPTION.lower()
    assert DESKTOP_COMMAND == "prog-proc"


def test_supported_desktop_launcher_and_compatibility_alias_share_one_entry_point() -> None:
    metadata = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    scripts = metadata["project"]["scripts"]
    assert scripts["prog-proc"] == "drilling_intelligence.ui.app:main"
    assert scripts["drillintel-ui"] == scripts["prog-proc"]


def test_distribution_metadata_describes_prog_proc_not_ai_or_realtime_monitoring() -> None:
    metadata = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    description = metadata["description"].lower()
    keywords = {item.lower() for item in metadata["keywords"]}
    assert "drilling program" in description
    assert "operational procedure" in description
    assert "rag" not in keywords
    assert "digital-twin" not in keywords
    assert "real-time" not in keywords
