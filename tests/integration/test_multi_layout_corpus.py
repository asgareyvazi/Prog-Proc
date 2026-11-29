"""D-22: multi-layout golden corpus for DDR extraction.

Three synthetic DDR PDFs with deliberately different layouts (prose paragraph,
labelled key-value block, tabular activity grid) must all classify as DDR and
extract their report number through the real router. All fixtures are synthetic
and labelled; no real well data.
"""

from __future__ import annotations

import json
from pathlib import Path

from tests.integration.test_ddr_batch_import import _pdf_bytes
from tests.integration.test_ddr_candidates import _pdf_bytes_multiline

from drilling_intelligence.documents.registry import DocumentRegistry
from drilling_intelligence.documents.repository import DocumentRepository
from drilling_intelligence.extraction.registry import build_default_router
from drilling_intelligence.operations.ddr_batch import MANIFEST_FORMAT, import_ddr_batch

LAYOUTS = {
    "prose": (
        "Daily Drilling Report - SYNTHETIC LAYOUT-A - Report No. LAY-A1. "
        "Well A-1 spudded; depth from 10 to 30 m. Activity code DRILL."
    ),
    "keyvalue": (
        "DAILY DRILLING REPORT SYNTHETIC LAYOUT-B\n"
        "Report No.: LAY-B1\nWell: B-1\nDepth From: 40 m To: 55 m\nActivity: DRILL\n"
    ),
    "grid": (
        "DAILY DRILLING REPORT - SYNTHETIC LAYOUT-C - Report No. LAY-C1 | well C-1 | "
        "interval 60-75 m | code DRILL | 06:00 08:00 | 08:00 10:00"
    ),
}


def _build_corpus(base: Path) -> Path:
    files = []
    for name, text in LAYOUTS.items():
        fname = f"ddr_{name}_syn.pdf"
        (base / fname).write_bytes(_pdf_bytes(text))
        files.append({"path": fname, "note": f"synthetic layout {name}"})
    manifest = base / "manifest.json"
    manifest.write_text(json.dumps({"format": MANIFEST_FORMAT, "files": files}))
    return manifest


def test_multi_layout_corpus_all_classify_ddr(workspace, tmp_path):
    base = tmp_path / "corpus"
    base.mkdir()
    manifest = _build_corpus(base)
    with workspace.database.unit_of_work() as session:
        registry = DocumentRegistry(
            DocumentRepository(session),
            router=build_default_router(workspace.settings),
            settings=workspace.settings,
        )
        from drilling_intelligence.cli.app import _workspace_row_id

        summary = import_ddr_batch(
            registry,
            manifest_path=manifest,
            base_dir=base,
            workspace_root=workspace.root,
            workspace_id=_workspace_row_id(workspace),
        )
    assert summary.total == 3
    assert summary.imported == 3, [(e.filename, e.error) for e in summary.entries]
    assert all(e.classification == "DDR" for e in summary.entries)
    # Each layout's extracted text must be retrievable from the extraction cache
    # and carry that layout's report token.
    from sqlalchemy import select

    from drilling_intelligence.database.models import Extraction

    numbers = set()
    with workspace.database.read_only() as session:
        for entry in summary.entries:
            version = DocumentRepository(session).version(entry.document_version_id)
            assert version is not None and version.sha256 == entry.sha256
            rows = (
                session.execute(
                    select(Extraction).where(Extraction.document_version_id == version.id)
                )
                .scalars()
                .all()
            )
            text = " ".join(
                (r.text_blob or "") + " " + json.dumps(r.document_json or {}) for r in rows
            )
            for token in ("LAY-A1", "LAY-B1", "LAY-C1"):
                if token in text:
                    numbers.add(token)
    assert numbers == {"LAY-A1", "LAY-B1", "LAY-C1"}, numbers


# --- Phase I (2026-11-29A): expanded multi-layout corpus with ground truth ------

EXPANDED_LAYOUTS = {
    # multi-page-style narrative with repeated header/footer lines
    "narrative": (
        "DAILY DRILLING REPORT - SYNTHETIC LAYOUT-D - SYNTHETIC\n"
        "Report No. LAY-D1\nWell D-1\n"
        "Drilled ahead from 100 m to 145 m in the 8.5 in section. Circulated and conditioned mud.\n"
        "No incidents. Footer: end of page - SYNTHETIC\n"
        "Report No. LAY-D1\n"
    ),
    # key-value block with explicit units and times
    "keyvalue_units": (
        "DAILY DRILLING REPORT SYNTHETIC LAYOUT-E\n"
        "Report No.: LAY-E1\nWell: E-1\nDepth From: 200 m\nDepth To: 260 m\n"
        "WOB: 15 t\nRPM: 120 rpm\nSPP: 3000 psi\nDuration: 6.0 h\n"
    ),
    # tabular grid, multiple rows
    "grid_rows": (
        "DAILY DRILLING REPORT - SYNTHETIC LAYOUT-F\n"
        "Report No. LAY-F1 | well F-1\n"
        "06:00 08:00 DRILL 40 m\n08:00 09:30 CIRC 0 m\n09:30 11:00 TRIP 0 m\n"
    ),
    # mixed Persian/English synthetic labels (ground truth declared synthetic)
    "mixed_fa_en": (
        "DAILY DRILLING REPORT SYNTHETIC LAYOUT-G - گزارش روزانه حفاری - SYNTHETIC\n"
        "Report No. LAY-G1\nWell G-1\nDepth From: 500 m To: 512 m\n"
    ),
}

# documents that must NOT classify as DDR
NON_DDR = {
    "invoice": "INVOICE SYNTHETIC - invoice number INV-9 - amount due 1200 USD - SYNTHETIC",
    "memo": "INTERNAL MEMO SYNTHETIC - lunch menu for the rig - SYNTHETIC",
}

EXPECTED_NUMBERS = {
    "prose": "LAY-A1",
    "keyvalue": "LAY-B1",
    "grid": "LAY-C1",
    "narrative": "LAY-D1",
    "keyvalue_units": "LAY-E1",
    "grid_rows": "LAY-F1",
    "mixed_fa_en": "LAY-G1",
}


def test_expanded_corpus_classifies_and_extracts_ground_truth(workspace, tmp_path):

    from drilling_intelligence.operations.ddr_candidates import build_ddr_candidates

    base = tmp_path / "corpus2"
    base.mkdir()
    files = []
    for name, text in {**LAYOUTS, **EXPANDED_LAYOUTS}.items():
        fname = f"ddr_{name}_syn.pdf"
        builder = _pdf_bytes_multiline if name in EXPANDED_LAYOUTS else _pdf_bytes
        (base / fname).write_bytes(builder(text))
        files.append({"path": fname})
    for name, text in NON_DDR.items():
        fname = f"nonddr_{name}_syn.pdf"
        (base / fname).write_bytes(_pdf_bytes(text))
        files.append({"path": fname})
    manifest = base / "manifest.json"
    manifest.write_text(json.dumps({"format": MANIFEST_FORMAT, "files": files}))
    with workspace.database.unit_of_work() as session:
        registry = DocumentRegistry(
            DocumentRepository(session),
            router=build_default_router(workspace.settings),
            settings=workspace.settings,
        )
        from drilling_intelligence.cli.app import _workspace_row_id

        summary = import_ddr_batch(
            registry,
            manifest_path=manifest,
            base_dir=base,
            workspace_root=workspace.root,
            workspace_id=_workspace_row_id(workspace),
        )
    assert summary.imported == len(files), [(e.filename, e.error) for e in summary.entries]
    ddr_entries = [e for e in summary.entries if e.classification == "DDR"]
    other = [e for e in summary.entries if e.classification != "DDR"]
    assert len(ddr_entries) == len(EXPECTED_NUMBERS)
    assert len(other) == len(NON_DDR)
    # every DDR layout's ground-truth report number must be extracted as a candidate
    from sqlalchemy import select

    from drilling_intelligence.database.models import Extraction

    all_layouts = {**LAYOUTS, **EXPANDED_LAYOUTS}
    found = {}
    with workspace.database.read_only() as session:
        repo = DocumentRepository(session)
        for entry in ddr_entries:
            name = entry.filename.removeprefix("ddr_").removesuffix("_syn.pdf")
            version = repo.version(entry.document_version_id)
            rows = (
                session.execute(
                    select(Extraction).where(
                        Extraction.document_version_id == entry.document_version_id
                    )
                )
                .scalars()
                .all()
            )
            text = " ".join(r.text_blob or "" for r in rows)
            cands = {c.field: c for c in build_ddr_candidates(version, text)}
            if "report_number" in cands and name in all_layouts:
                found[name] = cands["report_number"].extracted_value
    for layout_key, expected in EXPECTED_NUMBERS.items():
        assert found.get(layout_key) == expected, (layout_key, expected, found)
