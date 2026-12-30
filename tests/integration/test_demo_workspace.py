"""The SYNTHETIC demo workspace must build, reopen, and contain the seeded records.

Phase 0.1 of the UI brief: the demo previously stopped at the trajectory step because the
survey stations were persisted without their IDs, and the UI read a ``well_id`` key the
controller never returned.  These tests drive the real controller end to end.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from drilling_intelligence.database.models import (
    BhaReport,
    Calculation,
    DdrReport,
    DrillingProgram,
    NptRecord,
    ProcedureRecord,
    SurveyRun,
    SurveyStation,
    Well,
)
from drilling_intelligence.engineering.trajectory import TRAJECTORY_METHOD_ID
from drilling_intelligence.ui.controller import ReviewController


@pytest.fixture(scope="module")
def demo(tmp_path_factory: pytest.TempPathFactory) -> dict:
    root = tmp_path_factory.mktemp("demo_root")
    controller = ReviewController()
    result = controller.create_demo_workspace(str(root))
    return {"result": result, "root": root}


def test_demo_build_returns_the_keys_the_ui_reads(demo: dict) -> None:
    result = demo["result"]
    assert result["synthetic"] is True
    assert len(result["wells"]) == 2
    # main_window.open_workspace_path is called with result["well_id"]; the contract must hold.
    assert result["well_id"] in result["wells"]
    assert result["program_id"] and result["procedure_id"] and result["survey_run_id"]


def test_demo_workspace_reopens_with_seeded_records(demo: dict) -> None:
    result = demo["result"]
    controller = ReviewController()
    controller.open_workspace(
        result["workspace"], config_path=Path(result["root"]) / "settings.toml"
    )
    workspace = controller.workspace
    assert workspace is not None
    with workspace.database.session() as session:
        wells = session.query(Well).all()
        assert len(wells) == 2
        assert all(well.id in result["wells"] for well in wells)
        assert session.query(DrillingProgram).count() >= 1
        assert session.query(ProcedureRecord).count() >= 1
        assert session.query(DdrReport).count() >= 1
        assert session.query(NptRecord).count() >= 1
        assert session.query(BhaReport).count() >= 1
        run = session.get(SurveyRun, result["survey_run_id"])
        assert run is not None
        stations = session.query(SurveyStation).filter_by(survey_run_id=run.id).all()
        assert len(stations) == 5
        trajectory = session.query(Calculation).filter_by(method_id=TRAJECTORY_METHOD_ID).all()
        assert trajectory, "the demo must persist a minimum-curvature trajectory calculation"


def test_every_demo_record_is_labelled_synthetic(demo: dict) -> None:
    result = demo["result"]
    assert "SYNTHETIC" in result["label"]
    controller = ReviewController()
    controller.open_workspace(
        result["workspace"], config_path=Path(result["root"]) / "settings.toml"
    )
    workspace = controller.workspace
    assert workspace is not None
    with workspace.database.session() as session:
        for well in session.query(Well).all():
            assert "SYNTHETIC" in well.name
