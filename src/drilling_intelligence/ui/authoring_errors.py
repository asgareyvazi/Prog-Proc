"""Bounded, readable refusal text for the Program/Procedure authoring pages.

``EngineeringAuthoringService`` refuses incomplete submissions, stale writes,
same-actor reviews and DRAFT-only violations with ``ValidationError`` objects
carrying structured ``context``.  ``str(exc)`` renders that context with
``repr``, which puts an unreadable (and potentially very long) dictionary into a
one-line Qt status label.  This module converts the structured refusal into a
short deterministic sentence so an operator can act on it.

It is deliberately Qt-free: the presentation helper can be unit-tested in a
headless environment.  It changes no service rule, hides no failure, converts no
skip into a pass and never claims technical approval.
"""

from __future__ import annotations

from typing import Any

from ..core.errors import DrillingIntelligenceError

_MAX_DETAIL_ITEMS = 4
_MAX_MESSAGE_LENGTH = 360


def _as_strings(value: Any) -> list[str]:
    if not isinstance(value, (list, tuple)):
        return []
    return [str(item).strip() for item in value if str(item).strip()]


def _joined(label: str, values: list[str]) -> str | None:
    if not values:
        return None
    shown = values[:_MAX_DETAIL_ITEMS]
    extra = len(values) - len(shown)
    suffix = f" (+{extra} more)" if extra else ""
    return f"{label}: {', '.join(shown)}{suffix}"


def _checklist_details(checklist: dict[str, Any]) -> list[str]:
    details: list[str] = []
    for key, label in (
        ("missing", "missing"),
        ("unresolved_sections", "unresolved sections"),
    ):
        part = _joined(label, _as_strings(checklist.get(key)))
        if part:
            details.append(part)

    incomplete = checklist.get("incomplete_steps")
    if isinstance(incomplete, list):
        step_parts: list[str] = []
        for item in incomplete[:_MAX_DETAIL_ITEMS]:
            if not isinstance(item, dict):
                continue
            gaps = _as_strings(item.get("missing"))
            step_parts.append(
                f"step {item.get('sequence', '?')}: {', '.join(gaps) or 'incomplete'}"
            )
        remaining = len(incomplete) - min(len(incomplete), _MAX_DETAIL_ITEMS)
        if remaining:
            step_parts.append(f"+{remaining} more")
        if step_parts:
            details.append("incomplete steps: " + "; ".join(step_parts))

    required = checklist.get("required_author_inputs")
    if isinstance(required, list) and required:
        fields = sorted(
            {
                str(item.get("field"))
                for item in required[:_MAX_DETAIL_ITEMS]
                if isinstance(item, dict) and item.get("field")
            }
        )
        part = _joined("author input required", fields)
        if part:
            details.append(f"{part} ({len(required)} prompt(s))")
    return details


def _scalar_details(context: dict[str, Any]) -> list[str]:
    details: list[str] = []
    for key in sorted(context):
        if key == "checklist":
            continue
        value = context[key]
        if isinstance(value, (str, int, float, bool)) and str(value):
            details.append(f"{key}: {value}")
        if len(details) >= _MAX_DETAIL_ITEMS:
            break
    return details


def describe_authoring_error(exc: BaseException) -> str:
    """Return a bounded ``Error: ...`` line describing a service refusal."""
    if isinstance(exc, DrillingIntelligenceError):
        message = exc.message or str(exc)
        context = exc.context if isinstance(exc.context, dict) else {}
        hint = exc.hint
    else:
        message = str(exc) or type(exc).__name__
        context = {}
        hint = ""

    checklist = context.get("checklist")
    details = _checklist_details(checklist) if isinstance(checklist, dict) else []
    details.extend(_scalar_details(context))

    text = f"Error: {message.strip()}"
    if details:
        text += " — " + "; ".join(details)
    if hint:
        text += f" | {hint}"
    if len(text) > _MAX_MESSAGE_LENGTH:
        text = text[: _MAX_MESSAGE_LENGTH - 3] + "..."
    return text
