"""Structured rows for procedure-step parameters (UI brief Phase 3).

The step editor shows parameters as a table (name, value, unit, source) instead of a JSON
text box. This module is the pure, Qt-free conversion between those rows and the stored list of
parameter objects. It never invents engineering values: a value is kept as typed, and a
structured value (for example the generated ``author_input_required:*`` rows) is kept unchanged
unless the user edits its displayed text. Provenance, which only comes from generated rows, is
carried through untouched.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

_NOTHING: Any = object()


@dataclass(frozen=True)
class ParameterRow:
    name: str
    value_text: str
    unit: str
    source_reference: str
    raw_value: Any = field(default=_NOTHING, compare=False, repr=False)
    provenance: tuple[dict[str, Any], ...] | None = field(default=None, compare=False, repr=False)


def _display(value: Any) -> str:
    if isinstance(value, dict):
        return f"[structured: {len(value)} fields]"
    if isinstance(value, list):
        return f"[structured: {len(value)} items]"
    if isinstance(value, bool) or value is None:
        return "true" if value is True else "false" if value is False else "null"
    return str(value)


def _is_structured(value: Any) -> bool:
    return isinstance(value, (dict, list, bool)) or value is None


def rows_from_parameters(parameters: Sequence[dict[str, Any]]) -> list[ParameterRow]:
    rows: list[ParameterRow] = []
    for item in parameters:
        value = item.get("value")
        rows.append(
            ParameterRow(
                name=str(item.get("name", "")),
                value_text=_display(value),
                unit=str(item.get("unit", "")),
                source_reference=str(item.get("source_reference") or ""),
                raw_value=value if _is_structured(value) else _NOTHING,
                provenance=(
                    tuple(item["provenance"]) if item.get("provenance") is not None else None
                ),
            )
        )
    return rows


def _parse_value(text: str, row_number: int) -> Any:
    stripped = text.strip()
    if not stripped:
        raise ValueError(f"Parameter row {row_number}: value is required")
    try:
        return int(stripped)
    except ValueError:
        pass
    try:
        number = float(stripped)
    except ValueError:
        return stripped
    if not math.isfinite(number):
        raise ValueError(f"Parameter row {row_number}: value must be a finite number or text")
    return number


def parameters_from_rows(rows: Sequence[ParameterRow]) -> list[dict[str, Any]]:
    parameters: list[dict[str, Any]] = []
    for index, row in enumerate(rows, start=1):
        name = row.name.strip()
        unit = row.unit.strip()
        if not name:
            raise ValueError(f"Parameter row {index}: name is required")
        if not unit:
            raise ValueError(f"Parameter row {index}: unit is required")
        if row.raw_value is not _NOTHING and row.value_text == _display(row.raw_value):
            value: Any = row.raw_value
        else:
            value = _parse_value(row.value_text, index)
        item: dict[str, Any] = {
            "name": name,
            "value": value,
            "unit": unit,
            "source_reference": row.source_reference.strip() or None,
        }
        if row.provenance is not None:
            item["provenance"] = [dict(entry) for entry in row.provenance]
        parameters.append(item)
    return parameters
