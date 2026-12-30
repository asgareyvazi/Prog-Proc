"""Structured procedure-step parameter rows (UI brief Phase 3): no JSON in the editor path.

The table editor is a thin Qt shell over ``drilling_intelligence.ui.structured_parameters``.
These tests cover the pure conversion, which runs without Qt.
"""

from __future__ import annotations

import pytest

from drilling_intelligence.engineering.authoring import EngineeringAuthoringService
from drilling_intelligence.ui.structured_parameters import (
    ParameterRow,
    parameters_from_rows,
    rows_from_parameters,
)


def test_scalar_parameter_maps_to_editable_text_cells() -> None:
    rows = rows_from_parameters(
        [{"name": "WOB", "value": 25, "unit": "kN", "source_reference": "SRC-1"}]
    )
    assert rows == [ParameterRow(name="WOB", value_text="25", unit="kN", source_reference="SRC-1")]


def test_typed_text_becomes_number_or_text_without_inventing_values() -> None:
    rows = [
        ParameterRow(name="WOB", value_text="25", unit="kN", source_reference=""),
        ParameterRow(name="Flow", value_text="1500.5", unit="L/min", source_reference=""),
        ParameterRow(name="Mode", value_text="auto", unit="text", source_reference=""),
    ]
    values = [p["value"] for p in parameters_from_rows(rows)]
    assert values == [25, 1500.5, "auto"]
    assert isinstance(values[0], int)
    assert isinstance(values[1], float)


def test_empty_source_reference_is_stored_as_null() -> None:
    row = ParameterRow(name="WOB", value_text="25", unit="kN", source_reference="  ")
    assert parameters_from_rows([row])[0]["source_reference"] is None


@pytest.mark.parametrize(
    ("row", "expected_fragment"),
    [
        (ParameterRow(name="", value_text="25", unit="kN", source_reference=""), "row 2"),
        (ParameterRow(name="WOB", value_text="", unit="kN", source_reference=""), "value"),
        (ParameterRow(name="WOB", value_text="25", unit=" ", source_reference=""), "unit"),
        (ParameterRow(name="WOB", value_text="nan", unit="kN", source_reference=""), "finite"),
        (ParameterRow(name="WOB", value_text="inf", unit="kN", source_reference=""), "finite"),
    ],
)
def test_invalid_rows_fail_with_row_number_and_field(
    row: ParameterRow, expected_fragment: str
) -> None:
    good = ParameterRow(name="Flow", value_text="1", unit="L/min", source_reference="")
    # the bad row is the second one, so the message must say "row 2"
    with pytest.raises(ValueError) as caught:
        parameters_from_rows([good, row])
    assert "row 2" in str(caught.value)
    assert expected_fragment in str(caught.value)


def test_structured_value_and_provenance_survive_an_untouched_round_trip() -> None:
    # Generated "author input required" rows carry a dict value and provenance.
    original = [
        {
            "name": "author_input_required:instructions",
            "value": {"field": "instructions", "why": "x", "expected_input": "y"},
            "unit": "text",
            "source_reference": "SRC-9",
            "provenance": [{"program_revision_id": "rev-1", "procedure_family": "f"}],
        }
    ]
    rows = rows_from_parameters(original)
    assert rows[0].value_text == "[structured: 3 fields]"
    assert parameters_from_rows(rows) == original


def test_editing_a_structured_value_replaces_it_with_the_typed_text() -> None:
    original = [{"name": "P", "value": {"a": 1}, "unit": "text", "source_reference": None}]
    rows = rows_from_parameters(original)
    edited = [ParameterRow(**{**rows[0].__dict__, "value_text": "42"})]
    assert parameters_from_rows(edited)[0]["value"] == 42


def test_output_satisfies_the_domain_parameter_rules() -> None:
    rows = [
        ParameterRow(name="WOB", value_text="25", unit="kN", source_reference="SRC-1"),
        ParameterRow(name="Mode", value_text="auto", unit="text", source_reference=""),
    ]
    params = parameters_from_rows(rows)
    # Same validator the authoring service runs on save; it must accept what the table emits.
    EngineeringAuthoringService._require_parameters(params, "Procedure step parameters")
