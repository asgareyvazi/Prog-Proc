"""The UI brief requires screenshots at three fixed sizes, produced by a CI job (no local Qt)."""

from __future__ import annotations

from pathlib import Path

from tools import capture_ui_screenshots as capture

ROOT = Path(__file__).resolve().parents[2]


def test_brief_sizes_are_exact() -> None:
    assert capture.SIZES == ((1280, 800), (1366, 768), (1920, 1080))


def test_screenshot_workflow_runs_on_this_branch_and_uploads_evidence() -> None:
    text = (ROOT / ".github/workflows/ci-screenshots.yml").read_text(encoding="utf-8")
    assert "- arena/7d0bc413-prog-proc" in text
    assert "workflow_dispatch" in text
    assert "tools/capture_ui_screenshots.py" in text
    assert "actions/upload-artifact@" in text
    assert "constraints/ui.txt" in text
