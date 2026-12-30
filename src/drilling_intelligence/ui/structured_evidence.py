"""Structured execution-evidence rows (UI brief Phase 3, second form).

The execution page records evidence as a table instead of a JSON text box. This module is the
pure, Qt-free conversion between those rows and the reference objects the authoring service
stores. The domain validator (``_validate_execution_evidence``) still runs on save; this module
only mirrors its shape rules so the user gets a row-numbered message first.

Locator text uses ``key=value; key=value``. Values that parse as numbers are stored as numbers.
A value cannot contain ``;``. Keys that the table does not show (for example ``extra_field``)
and an unchanged locator are carried through as they were stored.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

_ID_FIELDS = (
    "source_reference",
    "evidence_id",
    "document_id",
    "document_version_id",
    "source_id",
    "artifact_id",
)
_NOTHING: Any = object()


@dataclass(frozen=True)
class EvidenceRow:
    source_reference: str
    document_id: str
    document_version_id: str
    locator_text: str
    raw_locator: Any = field(default=_NOTHING, compare=False, repr=False)
    extra: tuple[tuple[str, Any], ...] = field(default=(), compare=False, repr=False)


def _format_locator(locator: dict[str, Any]) -> str:
    return "; ".join(f"{key}={value}" for key, value in locator.items())


def rows_from_evidence(evidence: Sequence[dict[str, Any]]) -> list[EvidenceRow]:
    rows: list[EvidenceRow] = []
    for item in evidence:
        locator = item.get("locator")
        known = {"source_reference", "document_id", "document_version_id", "locator"}
        rows.append(
            EvidenceRow(
                source_reference=str(item.get("source_reference") or ""),
                document_id=str(item.get("document_id") or ""),
                document_version_id=str(item.get("document_version_id") or ""),
                locator_text=_format_locator(locator) if isinstance(locator, dict) else "",
                raw_locator=locator if isinstance(locator, dict) else _NOTHING,
                extra=tuple((k, v) for k, v in item.items() if k not in known),
            )
        )
    return rows


def _parse_value(text: str) -> Any:
    stripped = text.strip()
    try:
        return int(stripped)
    except ValueError:
        pass
    try:
        number = float(stripped)
    except ValueError:
        return stripped
    return number if math.isfinite(number) else stripped


def _parse_locator(text: str, row_number: int) -> dict[str, Any]:
    locator: dict[str, Any] = {}
    for part in text.split(";"):
        if not part.strip():
            continue
        if "=" not in part:
            raise ValueError(
                f"Evidence row {row_number}: locator entry {part.strip()!r} must be key=value"
            )
        key, _, value = part.partition("=")
        if not key.strip() or not value.strip():
            raise ValueError(
                f"Evidence row {row_number}: locator entry {part.strip()!r} needs a key and a value"
            )
        locator[key.strip()] = _parse_value(value)
    return locator


def evidence_from_rows(rows: Sequence[EvidenceRow]) -> list[dict[str, Any]]:
    evidence: list[dict[str, Any]] = []
    for index, row in enumerate(rows, start=1):
        source = row.source_reference.strip()
        document_id = row.document_id.strip()
        version_id = row.document_version_id.strip()
        has_locator = bool(row.locator_text.strip())
        if not (source or document_id or version_id or has_locator or row.extra):
            continue  # a blank table row is not evidence
        if not any((source, document_id, version_id)):
            raise ValueError(
                f"Evidence row {index}: give a source reference, a document ID, or a version ID"
            )
        item: dict[str, Any] = {}
        if source:
            item["source_reference"] = source
        if document_id:
            item["document_id"] = document_id
        if version_id:
            item["document_version_id"] = version_id
        if has_locator:
            unchanged = row.raw_locator is not _NOTHING and row.locator_text == _format_locator(
                row.raw_locator
            )
            item["locator"] = (
                row.raw_locator if unchanged else _parse_locator(row.locator_text, index)
            )
        for key, value in row.extra:
            item.setdefault(key, value)
        evidence.append(item)
    return evidence
