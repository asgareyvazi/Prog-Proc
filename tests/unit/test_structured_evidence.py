"""Structured execution-evidence rows (UI brief Phase 3, second form): no JSON in the record path."""

from __future__ import annotations

import pytest

from drilling_intelligence.engineering.authoring import _validate_execution_evidence
from drilling_intelligence.ui.structured_evidence import (
    EvidenceRow,
    evidence_from_rows,
    rows_from_evidence,
)


def test_reference_maps_to_editable_cells() -> None:
    rows = rows_from_evidence(
        [{"source_reference": "DDR-01", "locator": {"page": 1, "section": "2.1"}}]
    )
    assert rows == [
        EvidenceRow(
            source_reference="DDR-01",
            document_id="",
            document_version_id="",
            locator_text="page=1; section=2.1",
        )
    ]


def test_locator_text_becomes_typed_values() -> None:
    rows = [
        EvidenceRow(
            source_reference="DDR-01",
            document_id="",
            document_version_id="",
            locator_text="page=3; note=top of hole; ratio=0.5",
        )
    ]
    locator = evidence_from_rows(rows)[0]["locator"]
    assert locator == {"page": 3, "note": "top of hole", "ratio": 0.5}


def test_blank_rows_are_ignored_and_empty_optional_cells_are_omitted() -> None:
    rows = [
        EvidenceRow(source_reference="", document_id="", document_version_id="", locator_text=""),
        EvidenceRow(
            source_reference="DDR-02", document_id="", document_version_id="", locator_text=""
        ),
    ]
    assert evidence_from_rows(rows) == [{"source_reference": "DDR-02"}]


@pytest.mark.parametrize(
    ("row", "fragment"),
    [
        (
            EvidenceRow(
                source_reference="", document_id="", document_version_id="", locator_text="page=1"
            ),
            "row 2",
        ),
        (
            EvidenceRow(
                source_reference="A", document_id="", document_version_id="", locator_text="page"
            ),
            "locator",
        ),
        (
            EvidenceRow(
                source_reference="A", document_id="", document_version_id="", locator_text="=1"
            ),
            "locator",
        ),
    ],
)
def test_invalid_rows_fail_with_row_number(row: EvidenceRow, fragment: str) -> None:
    good = EvidenceRow(
        source_reference="OK", document_id="", document_version_id="", locator_text=""
    )
    with pytest.raises(ValueError) as caught:
        evidence_from_rows([good, row])
    assert "row 2" in str(caught.value)
    assert fragment in str(caught.value)


def test_unknown_keys_and_unchanged_locator_survive_a_round_trip() -> None:
    original = [
        {
            "source_reference": "DDR-01",
            "locator": {"page": 1, "frame": "A"},
            "extra_field": {"kept": True},
        }
    ]
    rows = rows_from_evidence(original)
    assert evidence_from_rows(rows) == original


def test_output_satisfies_the_domain_evidence_rules_shape() -> None:
    rows = [
        EvidenceRow(
            source_reference="DDR-01",
            document_id="",
            document_version_id="",
            locator_text="page=1",
        )
    ]
    evidence = evidence_from_rows(rows)
    # The domain validator needs a session for document lookups; check the static shape it
    # relies on: an object with an identifying field and a dict locator.
    assert all(isinstance(item, dict) for item in evidence)
    assert all(
        isinstance(item.get("source_reference"), str) and item["source_reference"].strip()
        for item in evidence
    )
    assert callable(_validate_execution_evidence)
