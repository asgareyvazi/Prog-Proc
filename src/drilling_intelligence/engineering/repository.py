"""Procedures, programs and the plan the well was drilled against.

Three tables that all answer the same question in a different tense.  A **program** is what the
operator intends (a persistent versioned record rather than a PDF's properties, because "which
revision are we drilling" has to be answerable without opening a file); a **procedure** is how a
piece of that plan is done, with its own revision chain and its own approvals; a **target** is the
number the program committed to for one section, which is what makes plan-versus-actual a join over
columns that already exist instead of a comparison somebody has to remember to do.

The rules that matter here are the boring ones:

*   **A revision is a new row, never an edit.**  Superseding writes the old row's ``is_current`` to
    false and its status to ``SUPERSEDED``, and copies every field the caller did not mention - so a
    revision that only changes the mud target still carries the title, the scope and the references of
    the thing it replaced.  An in-place edit would leave no answer to "what did we believe before".
*   **One current revision per code, enforced by the database.**  The partial unique index added by
    migration 0004 makes two current revisions impossible to write;
    :func:`~drilling_intelligence.database.integrity.check_revision_chains` checks what a constraint
    cannot (a superseded row still claiming to be current, a chain that points at itself).
*   **Approval is attributed or it has not happened.**  ``by=`` is required, and a record cannot
    approve itself into existence: the transition goes through the lifecycle, which refuses every
    illegal jump with the list of what *is* allowed.
*   **A plan without an actual is reported as missing, not as a variance of zero.**  This is the one
    place where a nil number would be read as a fact ("we drilled to plan"), so every comparison row
    carries a ``status`` saying which side was missing
    (:meth:`EngineeringRepository.plan_actual_summary`).
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any, NamedTuple

from sqlalchemy import and_ as sa_and
from sqlalchemy import case, func, or_, select
from sqlalchemy import delete as sa_delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..core.enums import (
    CalculationStatus,
    ConfirmationStatus,
    KnowledgeOrigin,
    KnowledgeRelationType,
    ProcedureLifecycle,
    ProgramLifecycle,
    RecordState,
)
from ..core.errors import UnitError, ValidationError
from ..core.hashing import sha256_obj
from ..core.ids import (
    LEGACY_KIND,
    MAX_RENDERED_LENGTH,
    SubjectKey,
    is_canonical_subject,
    new_id,
)
from ..core.lifecycle import PROCEDURE_LIFECYCLE, PROGRAM_LIFECYCLE
from ..core.units import Quantity, resolve_unit
from ..core.vocabulary import snake_token
from ..database.integrity import create_knowledge_relation
from ..database.models import (
    Calculation,
    CalculationInput,
    DdrReport,
    Document,
    DocumentVersion,
    DrillingProgram,
    Field,
    LessonLearned,
    NptRecord,
    ProcedureRecord,
    ProcedureStep,
    ProgramSection,
    ProgramTarget,
    Project,
    RiskRecord,
    Well,
    WellOperation,
    WellSection,
)
from ..operations.repository import set_record_status

__all__ = [
    "PLAN_ACTUAL_METRICS",
    "PROCEDURE_FIELDS",
    "PROGRAM_FIELDS",
    "TARGET_FIELDS",
    "EngineeringRepository",
]


def _unit_comparability(
    planned_unit: Any,
    actual_unit: Any,
    *,
    has_actual: bool,
    expects_actual_unit: bool = True,
) -> str:
    """Whether a planned figure and an actual one may be subtracted at all.

    ``COMPARABLE`` - both sides state the same unit, or the metric carries a unit by definition
    (``expects_actual_unit=False``: days, hours) so there is no axis for them to disagree on.

    ``INCOMPARABLE_UNITS`` - both sides stated a unit and the units differ.  The subtraction is
    refused rather than performed: this platform holds no conversion rule, and inventing one would
    turn a plan-versus-actual report into fiction.

    ``ACTUAL_UNIT_UNSTATED`` - the actual side carries a number but no unit, so agreement cannot be
    *proved*.  The variance is still given, because a section almost certainly records the unit its
    plan was written in, but the reader is told the check was unavailable instead of being handed a
    certainty that was never made.

    ``NOT_APPLICABLE`` - there is no actual to compare.
    """
    if not has_actual:
        return "NOT_APPLICABLE"
    if not expects_actual_unit:
        # One unit by definition - the metric *is* days or *is* hours; there is no second
        # unit column that could contradict it, so no check can fail and none is reported.
        return "COMPARABLE"
    planned = str(planned_unit or "").strip().upper()
    actual = str(actual_unit or "").strip().upper()
    if not planned and not actual:
        # Neither side states a unit, so there is no disagreement to detect.
        return "COMPARABLE"
    if planned and actual:
        return "COMPARABLE" if planned == actual else "INCOMPARABLE_UNITS"
    if not actual:
        return "ACTUAL_UNIT_UNSTATED"
    # The actual states a unit and the plan does not: same unprovable agreement, from the other side.
    return "ACTUAL_UNIT_UNSTATED"


class Metric(NamedTuple):
    """One row of the plan-versus-actual comparison: where the plan lives, where the fact lives."""

    label: str
    planned_column: str
    planned_unit_column: str
    actual_key: str
    default_unit: str | None
    #: Where the *actual* side states its own unit.  Empty means the metric has one unit by
    #: definition (days, hours), so there is nothing to disagree about.
    actual_unit_column: str = ""


#: The plan-versus-actual pairs, in the order a report lists them.  ``actual_key`` names the entry in
#: :meth:`EngineeringRepository._section_actuals`; the depth pair is deliberate - a section stores one
#: bottom depth (the as-drilled one) and the program stores the planned one, which is exactly the
#: comparison a post-well review opens with.
PLAN_ACTUAL_METRICS: tuple[Metric, ...] = (
    Metric(
        "depth_md",
        "planned_depth_md_value",
        "planned_depth_md_unit",
        "depth_md",
        "m",
        "bottom_depth_unit",
    ),
    Metric("duration_days", "planned_duration_days", "", "duration_days", "d"),
    Metric(
        "mud_weight",
        "planned_mud_weight_value",
        "planned_mud_weight_unit",
        "mud_weight",
        None,
        "actual_mud_weight_unit",
    ),
    Metric("npt_hours", "planned_npt_hours", "", "npt_hours", "h"),
)

#: The fields a caller may change through a revision.  ``revision``, ``supersedes_id`` and
#: ``is_current`` are the chain's own and belong to :meth:`EngineeringRepository.revise_procedure`;
#: the approval columns are written only by the methods that also validate the transition, and
#: ``origin``/``created_by`` describe who made the record rather than what it says.
PROCEDURE_FIELDS: frozenset[str] = frozenset(
    {
        "title",
        "procedure_type",
        "description",
        "revision_label",
        "project_id",
        "field_id",
        "well_id",
        "section_id",
        "source_reference",
        "effective_from",
        "document_id",
        "document_version_id",
        "provenance",
        "attributes",
    }
)
PROGRAM_FIELDS: frozenset[str] = frozenset(
    {
        "title",
        "summary",
        "revision_label",
        "project_id",
        "field_id",
        "well_id",
        "author",
        "planned_spud_date",
        "planned_completion_date",
        "document_id",
        "document_version_id",
        "provenance",
        "attributes",
    }
)
#: The numbers a program commits a section to - the left-hand side of plan-versus-actual.
TARGET_FIELDS: frozenset[str] = frozenset(
    {
        "sequence",
        "name",
        "hole_size_in",
        "casing_program",
        "formation_top",
        "planned_depth_md_value",
        "planned_depth_md_unit",
        "planned_duration_days",
        "planned_mud_weight_value",
        "planned_mud_weight_unit",
        "planned_npt_hours",
        "planned_cost_value",
        "planned_cost_unit",
        "provenance",
        "attributes",
    }
)


def _bounded(limit: int) -> int | None:
    """A ``LIMIT`` value, with ``0`` meaning "do not limit".

    A list is paginated for a screen and unpaginated for a summary, from the same query.  Reading
    ``limit=0`` as ``LIMIT 0`` would report an empty field, which is a wrong answer to a question that
    has a right one.
    """
    return None if int(limit) <= 0 else int(limit)


def _token(value: object, fallback: str = "general") -> str:
    """A stable snake_case token for an open-vocabulary column, with a documented fallback."""
    token = snake_token(value)
    return token or fallback


#: The dependency states :meth:`EngineeringRepository.calculation_impact` reports, and the
#: vocabulary ``doctor`` prints.  They are deliberately three, not two: an input the platform
#: cannot resolve is a different answer from one whose source is still current, and collapsing
#: the two is how "nothing is affected" comes to mean "I could not tell" (ADR-0016).
DEPENDENCY_CURRENT = "CURRENT"
DEPENDENCY_STALE = "STALE"
DEPENDENCY_UNRESOLVED = "UNRESOLVED"


def resolve_input_subject(raw: str) -> tuple[str | None, str | None, str | None]:
    """Turn a caller's subject string into ``(stored key, subject kind, subject id)``.

    Three outcomes, and the difference between them is the whole point of ADR-0016:

    *   **nothing** - an empty or whitespace-only subject is not a dependency at all, and all
        three come back ``None`` (the same behaviour this method has always had);
    *   **canonical** - a string that round-trips through :class:`~drilling_intelligence.core.ids.SubjectKey`
        and names a durable anchor is normalised (``property:MUD_WEIGHT`` and
        ``property:mud weight`` become one key), stored in that canonical form, and resolved into
        its ``(kind, id)`` pair, so the change-impact query is a lookup on columns;
    *   **legacy** - anything else (``well:A-3|mud_weight`` with no ``property:`` component, a
        spreadsheet cell reference, a bare token) is preserved *verbatim* and labelled
        ``legacy`` with no id.  Guessing an identity for it would be a fabricated dependency,
        which is worse than an honest "I cannot resolve this".

    A canonical key too long for the column is stored as its deterministic digest rather than
    truncated, because a truncated write followed by an exact-match read loses the row to the
    caller who wrote it.  A *legacy* value that is too long is refused outright: silently cutting
    free text produces a string that means something different from what was passed.
    """
    text = str(raw or "").strip()
    if not text:
        return (None, None, None)
    if is_canonical_subject(text):
        subject = SubjectKey.parse(text)
        kind, identifier = subject.anchor()
        return (subject.storage_key(), kind, identifier[:64] or None)
    if len(text) > MAX_RENDERED_LENGTH:
        raise ValidationError(
            "this input's subject is too long to store and is not a canonical subject key",
            hint=(
                "build it with core.ids.SubjectKey so it can be stored as a digest, or shorten it"
            ),
            length=len(text),
            limit=MAX_RENDERED_LENGTH,
        )
    return (text, LEGACY_KIND, None)


def _input_provenance(entry: Mapping[str, Any], row: Calculation) -> dict[str, Any] | None:
    """The evidence for one input: what the caller supplied, else what the record itself cites.

    An input that names a subject but carries no provenance used to store ``NULL``, which left the
    dependency edge without the citation the rest of this platform requires of a derived value.
    Inheriting the *record's own* citation is not an invention - it is the document version the
    calculation already declares, recorded on the input so the edge can be audited on its own -
    and it happens only when the caller gave none and the record actually has one.  A record that
    cites nothing still yields ``None``: nothing is manufactured here.
    """
    supplied = dict(entry.get("provenance") or {})
    if supplied:
        return supplied
    inherited: dict[str, Any] = {}
    if row.document_version_id:
        inherited["document_version_id"] = str(row.document_version_id)
    if row.document_id:
        inherited["document_id"] = str(row.document_id)
    if inherited:
        inherited["inherited_from"] = "calculation"
    return inherited or None


class EngineeringRepository:
    """Versioned, scoped, evidence-carrying procedures and programs.

    One repository for both because they share the machinery that makes a versioned record safe - the
    revision chain, the lifecycle, the scope columns and the reference edges - and a caller linking a
    procedure to the program it belongs to is doing one thing, not two.
    """

    def __init__(self, session: Session) -> None:
        self.session = session

    # -- scope ----------------------------------------------------------------
    def _check_scope(self, **scope: str) -> None:
        """Refuse a record whose scope contradicts the hierarchy it was copied from.

        The scope columns are denormalised for querying, which means they *can* disagree with the well
        they point at.  A disagreement caught at write time is a two-second error; the same
        disagreement sitting in a table is a field report that quietly excludes a well.
        """
        well_id = str(scope.get("well_id") or "")
        field_id = str(scope.get("field_id") or "")
        project_id = str(scope.get("project_id") or "")
        section_id = str(scope.get("section_id") or "")
        if section_id:
            if not well_id:
                raise ValidationError(
                    "a section-scoped record needs well_id too",
                    hint="the section is inside a well; without it the scope cannot be checked",
                )
            section = self.session.get(WellSection, section_id)
            if section is None:
                raise ValidationError(f"no section {section_id!r}")
            if str(section.well_id) != well_id:
                raise ValidationError(
                    "the section belongs to another well",
                    section_well_id=str(section.well_id),
                )
        if well_id:
            well = self.session.get(Well, well_id)
            if well is None:
                raise ValidationError(f"no well {well_id!r}")
            for label, wanted in (("field_id", field_id), ("project_id", project_id)):
                stored = str(getattr(well, label, "") or "")
                if wanted and stored and stored != wanted:
                    raise ValidationError(
                        f"well {well.name} is not in {label} {wanted!r}",
                        actual=stored,
                    )
        field = self.session.get(Field, field_id) if field_id else None
        if field_id and field is None:
            raise ValidationError(f"no field {field_id!r}")
        if project_id and self.session.get(Project, project_id) is None:
            raise ValidationError(f"no project {project_id!r}")
        # A field and a project named together are a claim about each other, independent of any well:
        # the field row records the project it belongs to.  Both values being present and disagreeing
        # is a contradiction, not an unknown hierarchy, and it is the same denormalisation hazard the
        # well check above exists to stop - except that this one puts a field's records into another
        # project's report instead of excluding a well from its own.  As with the well check, a field
        # whose project is NULL is unknown rather than contradictory and stays acceptable.
        if field is not None and project_id:
            stored_project = str(field.project_id or "")
            if stored_project and stored_project != project_id:
                raise ValidationError(
                    f"field {field.name} is not in project {project_id!r}",
                    actual=stored_project,
                )

    # -- procedures -----------------------------------------------------------
    def create_procedure(
        self,
        *,
        title: str,
        code: str = "",
        procedure_type: str = "general",
        description: str = "",
        status: ProcedureLifecycle | str | None = None,
        created_by: str = "system",
        origin: str = KnowledgeOrigin.MANUAL.value,
        provenance: Sequence[Mapping[str, Any]] | None = None,
        attributes: Mapping[str, Any] | None = None,
        **scope: str,
    ) -> ProcedureRecord:
        """Write the first revision of a procedure.

        A procedure may legitimately have no code: a field's "how we clean a hole" note is a record
        whether or not anybody set up a numbering scheme.  With a code, "which revision is current" is
        what the database enforces; without one, ``revision`` still counts, but there is nothing to be
        current *among*.
        """
        if not str(title or "").strip():
            raise ValidationError("a procedure needs a title")
        self._check_scope(**scope)
        row = ProcedureRecord(
            id=new_id("proc"),
            code=str(code or "").strip() or None,
            title=str(title).strip()[:400],
            procedure_type=_token(procedure_type),
            revision=1,
            is_current=True,
            status=str(
                PROCEDURE_LIFECYCLE.parse(status)
                if status is not None
                else PROCEDURE_LIFECYCLE.initial
            ),
            description=str(description or ""),
            project_id=str(scope.get("project_id") or "") or None,
            field_id=str(scope.get("field_id") or "") or None,
            well_id=str(scope.get("well_id") or "") or None,
            section_id=str(scope.get("section_id") or "") or None,
            created_by=str(created_by or "") or "system",
            origin=str(getattr(origin, "value", origin)),
            provenance=[dict(item) for item in provenance or ()],
            attributes=dict(attributes or {}),
        )
        self.session.add(row)
        self.session.flush()
        return row

    def get_procedure(self, procedure_id: str) -> ProcedureRecord:
        row = self.session.get(ProcedureRecord, str(procedure_id))
        if row is None:
            raise ValidationError(f"no procedure {procedure_id!r}")
        return row

    def current_procedure(self, code: str) -> ProcedureRecord | None:
        """The current revision of ``code``, or ``None`` when the field has no such procedure."""
        key = str(code or "").strip()
        if not key:
            return None
        return self.session.execute(
            select(ProcedureRecord)
            .where(ProcedureRecord.code == key, ProcedureRecord.is_current.is_(True))
            .order_by(ProcedureRecord.revision.desc(), ProcedureRecord.id)
        ).scalar_one_or_none()

    def revision_chain(self, procedure_id: str) -> list[ProcedureRecord]:
        """Every revision of this procedure's code, oldest first.

        Walked by ``supersedes_id`` rather than by revision number, because a chain that was assembled
        by hand can have gaps or duplicates in its numbering and the caller still deserves the true
        order - and because a reused code must not merge two unrelated chains.
        """
        row = self.get_procedure(procedure_id)
        if not row.code:
            return [row]
        # Start from the head so the walk is one-directional even when the caller names a superseded
        # revision.
        head = self.current_procedure(str(row.code)) or row
        chain: list[ProcedureRecord] = []
        seen: set[str] = set()
        cursor: ProcedureRecord | None = head
        while cursor is not None and cursor.id not in seen:
            seen.add(cursor.id)
            chain.append(cursor)
            cursor = (
                self.session.get(ProcedureRecord, str(cursor.supersedes_id))
                if cursor.supersedes_id
                else None
            )
        return list(reversed(chain))

    def revise_procedure(
        self,
        procedure_id: str,
        *,
        by: str,
        changes: Mapping[str, Any] | None = None,
        revision_label: str = "",
    ) -> ProcedureRecord:
        """Supersede ``procedure_id`` with a new revision carrying ``changes``.

        Unmentioned fields are copied from the superseded row: a revision that fixes one paragraph is
        still the same procedure in every other respect, and requiring a caller to restate everything
        is how a revision quietly loses a reference.  The new row starts back at ``DRAFT`` - an
        approved document that changes has to be approved again, and no amount of copying can transfer
        a person's judgement about different text.
        """
        source = self.get_procedure(procedure_id)
        if not source.is_current:
            raise ValidationError(
                "only the current revision of a procedure can be superseded",
                hint=f"revision {source.revision} is marked superseded; revise the current one",
                current_revision=source.revision,
            )
        if not str(by or "").strip():
            raise ValidationError("a revision needs an author", hint="pass by=<who revised it>")
        payload = dict(changes or {})
        unknown = sorted(set(payload) - PROCEDURE_FIELDS)
        if unknown:
            raise ValidationError(
                f"procedure has no updatable field named {', '.join(unknown)}",
                allowed=sorted(PROCEDURE_FIELDS),
            )
        scope = {
            key: str(payload.get(key) or "")
            for key in ("well_id", "field_id", "project_id", "section_id")
        }
        self._check_scope(**scope)
        row = ProcedureRecord(
            id=new_id("proc"),
            code=source.code,
            title=str(payload.get("title") or source.title)[:400],
            procedure_type=_token(payload.get("procedure_type") or source.procedure_type),
            revision=int(source.revision or 1) + 1,
            revision_label=str(revision_label or payload.get("revision_label") or "") or None,
            is_current=True,
            supersedes_id=source.id,
            status=str(ProcedureLifecycle.DRAFT),
            description=str(payload.get("description", source.description) or ""),
            project_id=scope["project_id"] or source.project_id or None,
            field_id=scope["field_id"] or source.field_id or None,
            well_id=scope["well_id"] or source.well_id or None,
            section_id=scope["section_id"] or source.section_id or None,
            source_reference=str(payload.get("source_reference") or source.source_reference or "")
            or None,
            effective_from=payload.get("effective_from") or source.effective_from,
            document_id=str(payload.get("document_id") or source.document_id or "") or None,
            document_version_id=(
                str(payload.get("document_version_id") or source.document_version_id or "") or None
            ),
            provenance=(
                [dict(item) for item in payload["provenance"]]
                if payload.get("provenance") is not None
                else list(source.provenance or [])
            ),
            origin=str(source.origin),
            created_by=by,
            attributes=dict(payload.get("attributes") or source.attributes or {}),
        )
        source.is_current = False
        # Superseding is a mechanical consequence of a new revision, not a review decision, so the old
        # row's status is written directly: ``SUPERSEDED`` says "this is no longer the row to follow",
        # which is as true of a draft that was rewritten as of an approved document that was.
        source.status = str(ProcedureLifecycle.SUPERSEDED)
        self.session.add(row)
        self.session.flush()
        for step in self.list_procedure_steps(source.id):
            self.session.add(
                ProcedureStep(
                    id=new_id("step"),
                    procedure_id=row.id,
                    sequence=step.sequence,
                    title=step.title,
                    instructions=step.instructions,
                    responsible_role=step.responsible_role,
                    equipment=step.equipment,
                    preconditions=step.preconditions,
                    parameters=list(step.parameters or []),
                    expected_result=step.expected_result,
                    acceptance_criteria=step.acceptance_criteria,
                    evidence_required=step.evidence_required,
                    hold_point=step.hold_point,
                    safety_controls=step.safety_controls,
                    contingency=step.contingency,
                    source_reference=step.source_reference,
                    provenance=list(step.provenance or []),
                )
            )
        self.session.flush()
        return row

    def set_procedure_status(
        self,
        procedure_id: str,
        new_status: ProcedureLifecycle | str,
        *,
        by: str = "",
        reason: str = "",
    ) -> ProcedureRecord:
        """Move a procedure along its lifecycle, recording who decided and why."""
        row = self.get_procedure(procedure_id)
        set_record_status(
            self.session,
            row,
            new_status,
            by=by,
            reason=reason,
            lifecycle=PROCEDURE_LIFECYCLE,
        )
        return row

    def approve_procedure(
        self,
        procedure_id: str,
        *,
        by: str,
        note: str = "",
        effective_from: object = None,
    ) -> ProcedureRecord:
        """Approve the current revision; the lifecycle decides whether that is possible.

        The approval is deliberately not copied to earlier or later revisions.  "Rev 3 was approved,
        then rev 4 was written" is the fact a reader needs, and a field that silently followed the
        chain would read as though somebody had approved revision 4's text too.
        """
        row = self.get_procedure(procedure_id)
        if not str(by or "").strip():  # pragma: no cover - the lifecycle already refused
            raise ValidationError("an approval needs an approver")
        # ``set_record_status`` deliberately treats a same-state transition as a safe no-op.  Do
        # not turn that no-op into a second approval by rewriting the attribution or its timestamp:
        # retrying a confirmed UI action must preserve the decision that is already on the row.
        if str(row.status) == str(ProcedureLifecycle.APPROVED):
            return row
        row = self.set_procedure_status(
            procedure_id, ProcedureLifecycle.APPROVED, by=by, reason=note
        )
        row.approved_by = by
        row.approved_at = datetime.now(UTC)
        row.reviewer = by
        row.reviewed_at = row.approved_at
        if effective_from is not None:
            row.effective_from = effective_from  # type: ignore[assignment]
        self.session.flush()
        return row

    def reference_procedure(
        self,
        procedure_id: str,
        *,
        program_id: str = "",
        standard_document_ids: Sequence[str] = (),
        document_ids: Sequence[str] = (),
        offset_well_ids: Sequence[str] = (),
        lesson_ids: Sequence[str] = (),
        calculation_ids: Sequence[str] = (),
        risk_ids: Sequence[str] = (),
        provenance: Sequence[Mapping[str, Any]] | None = None,
    ) -> dict[str, int]:
        """Attach the things a procedure is based on, as edges in the one knowledge graph.

        Returns the counts per relation, because "this procedure references three documents" is worth
        asserting in a test and worth showing on a screen - and a silently missing link would otherwise
        only be noticed by somebody who already suspected it.
        """
        row = self.get_procedure(procedure_id)
        targets: list[tuple[str, str, str]] = []
        if program_id:
            self.get_program(program_id)
            targets.append(
                (KnowledgeRelationType.PROCEDURE_BASED_ON_PROGRAM.value, "program", str(program_id))
            )
        for document_id in standard_document_ids:
            targets.append(
                (
                    KnowledgeRelationType.PROCEDURE_CITES_STANDARD.value,
                    "document_version",
                    self._current_version_of_document(str(document_id)),
                )
            )
        for document_id in document_ids:
            targets.append(
                (
                    KnowledgeRelationType.PROCEDURE_CITES_DOCUMENT.value,
                    "document_version",
                    self._current_version_of_document(str(document_id)),
                )
            )
        for well_id in offset_well_ids:
            if self.session.get(Well, str(well_id)) is None:
                raise ValidationError(f"no well {well_id!r}")
            targets.append(
                (KnowledgeRelationType.PROCEDURE_OBSERVES_WELL.value, "well", str(well_id))
            )
        for lesson_id in lesson_ids:
            if self.session.get(LessonLearned, str(lesson_id)) is None:
                raise ValidationError(f"no lesson {lesson_id!r}")
            targets.append(
                (KnowledgeRelationType.PROCEDURE_ADDRESSES_LESSON.value, "lesson", str(lesson_id))
            )
        for calculation_id in calculation_ids:
            if self.session.get(Calculation, str(calculation_id)) is None:
                raise ValidationError(f"no calculation {calculation_id!r}")
            targets.append(
                (
                    KnowledgeRelationType.PROCEDURE_USES_CALCULATION.value,
                    "calculation",
                    str(calculation_id),
                )
            )
        for risk_id in risk_ids:
            if self.session.get(RiskRecord, str(risk_id)) is None:
                raise ValidationError(f"no risk {risk_id!r}")
            targets.append(
                (KnowledgeRelationType.PROCEDURE_ADDRESSES_RISK.value, "risk", str(risk_id))
            )
        counts: dict[str, int] = {}
        for relation, target_type, target_id in targets:
            create_knowledge_relation(
                self.session,
                source_type="procedure",
                source_id=row.id,
                relation=relation,
                target_type=target_type,
                target_id=target_id,
                provenance=[dict(item) for item in provenance or ()],
                note="procedure reference",
            )
            counts[relation] = counts.get(relation, 0) + 1
        return counts

    def _current_version_of_document(self, document_id: str) -> str:
        """The document's current version id.

        An edge points at a *version*, never at a document, because "the procedure cites API RP 59" is
        only checkable against the revision that was actually read.  A document with no version row is
        a bug in the ingest path, so it is refused here rather than papered over with the document id.
        """
        document = self.session.get(Document, str(document_id))
        if document is None:
            raise ValidationError(f"no document {document_id!r}")
        version_id = str(getattr(document, "current_version_id", "") or "")
        if not version_id or self.session.get(DocumentVersion, version_id) is None:
            raise ValidationError(
                f"document {document_id!r} has no current version",
                hint="a procedure cites a version; re-ingest the file first",
            )
        return version_id

    def list_procedures(
        self,
        *,
        well_id: str = "",
        field_id: str = "",
        project_id: str = "",
        section_id: str = "",
        procedure_type: str = "",
        status: str = "",
        include_superseded: bool = False,
        limit: int = 200,
    ) -> list[ProcedureRecord]:
        statement = select(ProcedureRecord)
        if well_id:
            statement = statement.where(ProcedureRecord.well_id == well_id)
        if section_id:
            statement = statement.where(ProcedureRecord.section_id == section_id)
        if field_id or project_id:
            scoped_wells = select(Well.id).where(
                *([Well.field_id == field_id] if field_id else [Well.project_id == project_id])
            )
            direct = (
                ProcedureRecord.field_id == field_id
                if field_id
                else ProcedureRecord.project_id == project_id
            )
            statement = statement.where(or_(direct, ProcedureRecord.well_id.in_(scoped_wells)))
        if procedure_type:
            statement = statement.where(ProcedureRecord.procedure_type == _token(procedure_type))
        if status:
            statement = statement.where(
                ProcedureRecord.status == str(PROCEDURE_LIFECYCLE.parse(status))
            )
        if not include_superseded:
            statement = statement.where(ProcedureRecord.is_current.is_(True))
        return list(
            self.session.execute(
                statement.order_by(ProcedureRecord.code, ProcedureRecord.revision.desc()).limit(
                    _bounded(limit)
                )
            ).scalars()
        )

    def procedures_for_well(
        self,
        well_id: str,
        *,
        include_field: bool = True,
        include_project: bool = True,
        include_superseded: bool = False,
        limit: int = 0,
    ) -> list[ProcedureRecord]:
        """The procedures that apply to a well: its own, plus its field's when that is asked for.

        ``include_field`` is an argument rather than a rule because the two questions are different:
        "what was written for this well" (a compliance answer) and "what governs this well" (an
        engineering one).  A screen that flattened them would let a field-wide template look like a
        well-specific instruction.
        """
        well = self.session.get(Well, str(well_id))
        if well is None:
            raise ValidationError(f"no well {well_id!r}")
        scopes = [ProcedureRecord.well_id == well.id]
        if include_field and well.field_id:
            scopes.append(
                sa_and(
                    ProcedureRecord.field_id == well.field_id,
                    ProcedureRecord.well_id.is_(None),
                )
            )
        if include_project and well.project_id:
            scopes.append(
                sa_and(
                    ProcedureRecord.project_id == well.project_id,
                    ProcedureRecord.well_id.is_(None),
                    ProcedureRecord.field_id.is_(None),
                )
            )
        statement = select(ProcedureRecord).where(or_(*scopes))
        if not include_superseded:
            statement = statement.where(ProcedureRecord.is_current.is_(True))
        scope_rank = case(
            (ProcedureRecord.well_id == well.id, 0),
            *(
                [(ProcedureRecord.field_id == well.field_id, 1)]
                if include_field and well.field_id
                else []
            ),
            else_=2,
        )
        return list(
            self.session.execute(
                statement.order_by(
                    scope_rank,
                    ProcedureRecord.code,
                    ProcedureRecord.revision.desc(),
                    ProcedureRecord.id,
                ).limit(_bounded(limit))
            ).scalars()
        )

    # -- programs -------------------------------------------------------------
    def create_program(
        self,
        *,
        title: str,
        code: str = "",
        summary: str = "",
        status: ProgramLifecycle | str | None = None,
        author: str = "",
        created_by: str = "system",
        origin: str = KnowledgeOrigin.MANUAL.value,
        provenance: Sequence[Mapping[str, Any]] | None = None,
        attributes: Mapping[str, Any] | None = None,
        revision: int = 1,
        supersedes_id: str = "",
        **scope: str,
    ) -> DrillingProgram:
        """Create a program.

        ``revision`` and ``supersedes_id`` exist for the caller that already knows this plan replaces
        an earlier one - promotion, when a new version of the same document arrives.  They are set on
        the row being inserted rather than patched afterwards because ``(code, revision)`` is unique
        and ``uq_program_one_current`` is a partial unique index: a second current revision of the
        same code is refused by the database, correctly, even momentarily.  A caller revising a plan
        it already holds should use :meth:`revise_program`, which also copies the targets forward.
        """
        if not str(title or "").strip():
            raise ValidationError("a program needs a title")
        self._check_scope(**{key: value for key, value in scope.items() if key != "section_id"})
        if supersedes_id and self.session.get(DrillingProgram, str(supersedes_id)) is None:
            raise ValidationError(f"no program {supersedes_id!r} to supersede")
        row = DrillingProgram(
            id=new_id("prog"),
            code=str(code or "").strip() or None,
            title=str(title).strip()[:400],
            revision=max(1, int(revision or 1)),
            supersedes_id=str(supersedes_id or "") or None,
            is_current=True,
            status=str(
                PROGRAM_LIFECYCLE.parse(status) if status is not None else PROGRAM_LIFECYCLE.initial
            ),
            summary=str(summary or ""),
            author=str(author or "") or None,
            project_id=str(scope.get("project_id") or "") or None,
            field_id=str(scope.get("field_id") or "") or None,
            well_id=str(scope.get("well_id") or "") or None,
            created_by=str(created_by or "") or "system",
            origin=str(getattr(origin, "value", origin)),
            provenance=[dict(item) for item in provenance or ()],
            attributes=dict(attributes or {}),
        )
        self.session.add(row)
        self.session.flush()
        return row

    def get_program(self, program_id: str) -> DrillingProgram:
        row = self.session.get(DrillingProgram, str(program_id))
        if row is None:
            raise ValidationError(f"no program {program_id!r}")
        return row

    def revise_program(
        self,
        program_id: str,
        *,
        by: str,
        changes: Mapping[str, Any] | None = None,
        revision_label: str = "",
    ) -> DrillingProgram:
        """Supersede a program with a new revision, carrying its targets across.

        The targets are *copied*, not shared: a revision that changes the 8½ in section's mud weight
        must not silently change what revision 3 said, because revision 3 is the document somebody
        approved.  Copying is what keeps "what did we plan at the time" answerable forever.
        """
        source = self.get_program(program_id)
        if not source.is_current:
            raise ValidationError(
                "only the current revision of a program can be superseded",
                current_revision=source.revision,
            )
        if not str(by or "").strip():
            raise ValidationError("a revision needs an author", hint="pass by=<who revised it>")
        payload = dict(changes or {})
        unknown = sorted(set(payload) - PROGRAM_FIELDS)
        if unknown:
            raise ValidationError(
                f"program has no updatable field named {', '.join(unknown)}",
                allowed=sorted(PROGRAM_FIELDS),
            )
        row = DrillingProgram(
            id=new_id("prog"),
            code=source.code,
            title=str(payload.get("title") or source.title)[:400],
            revision=int(source.revision or 1) + 1,
            revision_label=str(revision_label or payload.get("revision_label") or "") or None,
            is_current=True,
            supersedes_id=source.id,
            status=str(ProgramLifecycle.DRAFT),
            summary=str(payload.get("summary", source.summary) or ""),
            author=str(payload.get("author") or source.author or "") or None,
            project_id=str(payload.get("project_id") or source.project_id or "") or None,
            field_id=str(payload.get("field_id") or source.field_id or "") or None,
            well_id=str(payload.get("well_id") or source.well_id or "") or None,
            planned_spud_date=payload.get("planned_spud_date") or source.planned_spud_date,
            planned_completion_date=(
                payload.get("planned_completion_date") or source.planned_completion_date
            ),
            document_id=str(payload.get("document_id") or source.document_id or "") or None,
            document_version_id=(
                str(payload.get("document_version_id") or source.document_version_id or "") or None
            ),
            provenance=(
                [dict(item) for item in payload["provenance"]]
                if payload.get("provenance") is not None
                else list(source.provenance or [])
            ),
            origin=str(source.origin),
            created_by=by,
            attributes=dict(payload.get("attributes") or source.attributes or {}),
        )
        source.is_current = False
        # The old revision stops being the one to follow whether or not anybody approved it; see
        # :meth:`revise_procedure` for why this is not a lifecycle transition.
        source.status = str(ProgramLifecycle.SUPERSEDED)
        self.session.add(row)
        self.session.flush()
        for target in self.list_targets(source.id):
            self.session.add(
                ProgramTarget(
                    id=new_id("targ"),
                    program_id=row.id,
                    section_id=target.section_id,
                    sequence=target.sequence,
                    name=target.name,
                    hole_size_in=target.hole_size_in,
                    casing_program=target.casing_program,
                    formation_top=target.formation_top,
                    planned_depth_md_value=target.planned_depth_md_value,
                    planned_depth_md_unit=target.planned_depth_md_unit,
                    planned_duration_days=target.planned_duration_days,
                    planned_mud_weight_value=target.planned_mud_weight_value,
                    planned_mud_weight_unit=target.planned_mud_weight_unit,
                    planned_npt_hours=target.planned_npt_hours,
                    planned_cost_value=target.planned_cost_value,
                    planned_cost_unit=target.planned_cost_unit,
                    provenance=list(target.provenance or []),
                    origin=str(target.origin),
                    attributes=dict(target.attributes or {}),
                )
            )
        for section in self.list_program_sections(source.id):
            self.session.add(
                ProgramSection(
                    id=new_id("psec"),
                    program_id=row.id,
                    sequence=section.sequence,
                    section_key=section.section_key,
                    title=section.title,
                    content=section.content,
                    completion_state=section.completion_state,
                    source_reference=section.source_reference,
                    provenance=list(section.provenance or []),
                    origin=str(section.origin),
                )
            )
        self.session.flush()
        return row

    def set_program_status(
        self,
        program_id: str,
        new_status: ProgramLifecycle | str,
        *,
        by: str = "",
        reason: str = "",
    ) -> DrillingProgram:
        row = self.get_program(program_id)
        before = str(row.status)
        target = set_record_status(
            self.session,
            row,
            new_status,
            by=by,
            reason=reason,
            lifecycle=PROGRAM_LIFECYCLE,
        )
        # ``submitted_at`` records the moment the program went into review, which is the timestamp an
        # approver is implicitly commenting on; the shared status helper does not know this column.
        # Only a real edge gets a new lifecycle timestamp.  Same-state retries are read-only.
        if (
            before != str(target)
            and str(target) == str(ProgramLifecycle.IN_REVIEW)
            and row.submitted_at is None
        ):
            row.submitted_at = datetime.now(UTC)
            self.session.flush()
        return row

    def approve_program(
        self, program_id: str, *, by: str, note: str = "", at: object = None
    ) -> DrillingProgram:
        row = self.get_program(program_id)
        if not str(by or "").strip():  # pragma: no cover - the lifecycle already refused
            raise ValidationError("an approval needs an approver")
        # Approval metadata is part of the authoritative decision, not a request log.  A retry of
        # an already-approved program is a no-op and must not replace who approved it or when.
        if str(row.status) == str(ProgramLifecycle.APPROVED):
            return row
        row = self.set_program_status(program_id, ProgramLifecycle.APPROVED, by=by, reason=note)
        row.approver = by
        row.approved_at = at or datetime.now(UTC)  # type: ignore[assignment]
        self.session.flush()
        return row

    def list_programs(
        self,
        *,
        well_id: str = "",
        field_id: str = "",
        project_id: str = "",
        status: str = "",
        include_superseded: bool = False,
        limit: int = 200,
    ) -> list[DrillingProgram]:
        statement = select(DrillingProgram)
        if well_id:
            statement = statement.where(DrillingProgram.well_id == well_id)
        for label, value in (("field_id", field_id), ("project_id", project_id)):
            if not value:
                continue
            scoped_wells = select(Well.id).where(getattr(Well, label) == value)
            statement = statement.where(
                or_(
                    getattr(DrillingProgram, label) == value,
                    DrillingProgram.well_id.in_(scoped_wells),
                )
            )
        if status:
            statement = statement.where(
                DrillingProgram.status == str(PROGRAM_LIFECYCLE.parse(status))
            )
        if not include_superseded:
            statement = statement.where(DrillingProgram.is_current.is_(True))
        return list(
            self.session.execute(
                statement.order_by(DrillingProgram.code, DrillingProgram.revision.desc()).limit(
                    _bounded(limit)
                )
            ).scalars()
        )

    def list_program_revisions(self, code: str) -> list[DrillingProgram]:
        """Every revision stored under one program code, newest first.

        Read-only: used by the export appendices to show the real revision history
        rows that exist in this workspace, never an inferred or fabricated timeline.
        """
        statement = (
            select(DrillingProgram)
            .where(DrillingProgram.code == str(code))
            .order_by(DrillingProgram.revision.desc())
        )
        return list(self.session.execute(statement).scalars())

    def add_target(
        self,
        program_id: str,
        *,
        name: str = "",
        section_id: str = "",
        sequence: int = 0,
        provenance: Sequence[Mapping[str, Any]] | None = None,
        origin: str = KnowledgeOrigin.MANUAL.value,
        attributes: Mapping[str, Any] | None = None,
        **values: Any,
    ) -> ProgramTarget:
        """One section's plan, in the same column pairs the section itself uses.

        ``section_id`` may be empty: a program is written before the hole exists, and a plan for "the
        8½ in section" is real even when no section row has been created yet.  When it *is* given it
        is validated, because a target attached to another well's section would be compared against the
        wrong actuals and never say so.
        """
        program = self.get_program(program_id)
        unknown = sorted(set(values) - TARGET_FIELDS)
        if unknown:
            raise ValidationError(
                f"program target has no field named {', '.join(unknown)}",
                allowed=sorted(TARGET_FIELDS),
            )
        section: WellSection | None = None
        if section_id:
            section = self.session.get(WellSection, str(section_id))
            if section is None:
                raise ValidationError(f"no section {section_id!r}")
            if program.well_id and str(section.well_id) != str(program.well_id):
                raise ValidationError(
                    "the section belongs to another well than the program's",
                    program_well_id=str(program.well_id),
                    section_well_id=str(section.well_id),
                )
        row = ProgramTarget(
            id=new_id("targ"),
            program_id=program.id,
            section_id=section.id if section is not None else None,
            sequence=int(sequence or 0),
            name=str(name or "")[:200] or None,
            provenance=[dict(item) for item in provenance or ()],
            origin=str(getattr(origin, "value", origin)),
            attributes=dict(attributes or {}),
        )
        for field in TARGET_FIELDS - {"sequence"}:
            if values.get(field) is not None:
                setattr(row, field, values[field])
        self.session.add(row)
        self.session.flush()
        return row

    def update_target(self, target_id: str, **values: Any) -> tuple[ProgramTarget, dict[str, Any]]:
        """Change one planned number in place, and say which ones moved.

        A target is not itself versioned: the versioning lives on the program, so a change to an
        approved plan goes through :meth:`revise_program` (which copies the targets).  This method is
        for drafting a revision that has not been approved yet, which is why it reports what it
        changed instead of pretending to be the whole history.
        """
        row = self.session.get(ProgramTarget, str(target_id))
        if row is None:
            raise ValidationError(f"no program target {target_id!r}")
        unknown = sorted(set(values) - TARGET_FIELDS)
        if unknown:
            raise ValidationError(
                f"program target has no field named {', '.join(unknown)}",
                allowed=sorted(TARGET_FIELDS),
            )
        applied: dict[str, Any] = {}
        for field, value in values.items():
            setattr(row, field, value)
            applied[field] = value
        self.session.flush()
        return row, applied

    def list_targets(self, program_id: str) -> list[ProgramTarget]:
        return list(
            self.session.execute(
                select(ProgramTarget)
                .where(ProgramTarget.program_id == str(program_id))
                .order_by(ProgramTarget.sequence, ProgramTarget.name, ProgramTarget.id)
            ).scalars()
        )

    def add_program_section(
        self,
        program_id: str,
        *,
        sequence: int,
        section_key: str,
        title: str,
        content: str = "",
        completion_state: str = "DRAFT",
        source_reference: str = "",
        provenance: Sequence[Mapping[str, Any]] | None = None,
        origin: str = KnowledgeOrigin.MANUAL.value,
    ) -> ProgramSection:
        program = self.get_program(program_id)
        if not program.is_current or str(program.status) != str(ProgramLifecycle.DRAFT):
            raise ValidationError("Program sections can only be added to a current DRAFT revision")
        key = snake_token(section_key)
        if not key or not str(title or "").strip():
            raise ValidationError("a Program section needs a key and a title")
        allowed_states = {
            "MISSING",
            "DRAFT",
            "SOURCE_PROVIDED",
            "EXTRACTED_UNVERIFIED",
            "NOT_APPLICABLE",
            "OWNER_DECISION_REQUIRED",
        }
        state = str(completion_state or "DRAFT").strip().upper()
        if state not in allowed_states:
            raise ValidationError(
                "unknown Program section completion state", allowed=sorted(allowed_states)
            )
        row = ProgramSection(
            id=new_id("psec"),
            program_id=program.id,
            sequence=int(sequence),
            section_key=key,
            title=str(title).strip()[:240],
            content=str(content or ""),
            completion_state=state,
            source_reference=str(source_reference or "").strip() or None,
            provenance=[dict(item) for item in provenance or ()],
            origin=str(getattr(origin, "value", origin)),
        )
        self.session.add(row)
        self.session.flush()
        return row

    def list_program_sections(self, program_id: str) -> list[ProgramSection]:
        self.get_program(program_id)
        return list(
            self.session.scalars(
                select(ProgramSection)
                .where(ProgramSection.program_id == str(program_id))
                .order_by(ProgramSection.sequence, ProgramSection.id)
            )
        )

    def add_procedure_step(
        self,
        procedure_id: str,
        *,
        sequence: int,
        title: str,
        instructions: str,
        responsible_role: str = "",
        equipment: str = "",
        preconditions: str = "",
        parameters: Sequence[Mapping[str, Any]] | None = None,
        expected_result: str = "",
        acceptance_criteria: str = "",
        evidence_required: str = "",
        hold_point: bool = False,
        safety_controls: str = "",
        contingency: str = "",
        source_reference: str = "",
        completion_state: str = "DRAFT",
        provenance: Sequence[Mapping[str, Any]] | None = None,
    ) -> ProcedureStep:
        procedure = self.get_procedure(procedure_id)
        if not procedure.is_current or str(procedure.status) != str(ProcedureLifecycle.DRAFT):
            raise ValidationError("Procedure steps can only be added to a current DRAFT revision")
        if not str(title or "").strip():
            raise ValidationError("a Procedure step needs a title")
        row = ProcedureStep(
            id=new_id("step"),
            procedure_id=procedure.id,
            sequence=int(sequence),
            title=str(title).strip()[:240],
            instructions=str(instructions or ""),
            responsible_role=str(responsible_role or "").strip() or None,
            equipment=str(equipment or "").strip() or None,
            preconditions=str(preconditions or "").strip() or None,
            parameters=[dict(item) for item in parameters or ()],
            expected_result=str(expected_result or "").strip() or None,
            acceptance_criteria=str(acceptance_criteria or "").strip() or None,
            evidence_required=str(evidence_required or "").strip() or None,
            hold_point=bool(hold_point),
            safety_controls=str(safety_controls or "").strip() or None,
            contingency=str(contingency or "").strip() or None,
            source_reference=str(source_reference or "").strip() or None,
            completion_state=str(completion_state or "DRAFT"),
            provenance=[dict(item) for item in provenance or ()],
        )
        self.session.add(row)
        self.session.flush()
        return row

    def list_procedure_steps(self, procedure_id: str) -> list[ProcedureStep]:
        self.get_procedure(procedure_id)
        return list(
            self.session.scalars(
                select(ProcedureStep)
                .where(ProcedureStep.procedure_id == str(procedure_id))
                .order_by(ProcedureStep.sequence, ProcedureStep.id)
            )
        )

    def programs_for_well(
        self, well_id: str, *, include_superseded: bool = False, limit: int = 0
    ) -> list[DrillingProgram]:
        """The programs that govern a well: its own, then its field's and project's.

        Ordered most specific first, and *not* merged into a single "the program": a well drilled to a
        field template with a well-specific addendum has two documents in play, and an answer that
        flattened them would hide which one a number came from.  ``include_superseded`` keeps the
        same scope semantics for a historical review without widening the answer to every programme
        filed in the well's field or project.
        """
        well = self.session.get(Well, str(well_id))
        if well is None:
            raise ValidationError(f"no well {well_id!r}")
        scopes = [DrillingProgram.well_id == well.id]
        if well.field_id:
            scopes.append(
                sa_and(
                    DrillingProgram.field_id == well.field_id,
                    DrillingProgram.well_id.is_(None),
                )
            )
        if well.project_id:
            scopes.append(
                sa_and(
                    DrillingProgram.project_id == well.project_id,
                    DrillingProgram.well_id.is_(None),
                    DrillingProgram.field_id.is_(None),
                )
            )
        statement = select(DrillingProgram).where(or_(*scopes))
        if not include_superseded:
            statement = statement.where(DrillingProgram.is_current.is_(True))
        scope_rank = case(
            (DrillingProgram.well_id == well.id, 0),
            *([(DrillingProgram.field_id == well.field_id, 1)] if well.field_id else []),
            else_=2,
        )
        rows = list(
            self.session.execute(
                statement.order_by(
                    scope_rank, DrillingProgram.revision.desc(), DrillingProgram.id
                ).limit(_bounded(limit))
            ).scalars()
        )
        rows.sort(key=lambda row: 0 if row.well_id == well.id else (1 if row.field_id else 2))
        return rows

    # -- plan versus actual ---------------------------------------------------
    def plan_actual_summary(
        self,
        *,
        well_id: str = "",
        section_id: str = "",
        program_id: str = "",
        field_id: str = "",
        project_id: str = "",
    ) -> list[dict[str, Any]]:
        """Compare each section's planned numbers with its actual ones, where both exist.

        The comparison is arithmetic on columns the platform already holds - the program's targets and
        the section's planned/actual pairs - and it never imputes: a missing plan or a missing actual is
        a row whose ``status`` says which, so a screen can show "no actual recorded" instead of a zero
        that reads as "on plan".

        Every scope is a *constraint*, and supplying one never disables another: the answer is the
        intersection of everything the caller asked for.  A programme belongs to a well and a section
        belongs to a well, so naming a programme confines the section side to that programme's well
        whether or not a well or a section was named too.  This matters because the fallback in
        :meth:`_match_target` matches on the section *name*, and hole sections are named after the
        hole - "12 1/4 in" exists on most wells in a field - so an unconfined section side reports one
        well's drilled depth against another well's plan.

        Scopes that contradict each other intersect to nothing and return ``[]``.  That is deliberate:
        a caller who names A-3's well and B-11's programme has described no well, and answering with
        *either* of them would be picking one of the caller's two statements to ignore.  An id nobody
        wrote returns ``[]`` for the same reason, never a workspace-wide query.

        ``field_id`` and ``project_id`` extend the same rule to a whole field or project: they are
        filters on the section side (a section belongs to a well, the well to the field/project), so a
        field comparison covers every section in the field in the *same* constant number of queries a
        single well uses - never one query per well, which is the loop this method refuses to become.
        The governing-programme resolution below already derives its well/field/project boundary from
        the sections actually fetched, so it narrows itself to whatever scope was asked for.
        """
        if not (well_id or section_id or program_id or field_id or project_id):
            raise ValidationError(
                "plan-vs-actual needs a scope",
                hint="pass well_id, section_id, program_id, field_id or project_id",
            )
        section_statement = select(WellSection)
        if well_id:
            section_statement = section_statement.where(WellSection.well_id == well_id)
        if section_id:
            section_statement = section_statement.where(WellSection.id == section_id)
        if field_id or project_id:
            # One join for both filters: joining Well twice would still work but would make the
            # statement's shape depend on how many scope keys the caller happened to pass.
            section_statement = section_statement.join(Well, Well.id == WellSection.well_id)
        if field_id:
            section_statement = section_statement.where(Well.field_id == field_id)
        if project_id:
            section_statement = section_statement.where(Well.project_id == project_id)
        if program_id:
            program = self.session.get(DrillingProgram, str(program_id))
            if program is None:
                # The same answer an unknown well_id already gives: nothing matched, so nothing is
                # compared.  Falling through would leave the section side scoped by whatever *else*
                # the caller passed, which is how an unknown id came to mean "everything".
                return []
            if program.well_id:
                # Unconditional: the programme's well constrains the section side even when the
                # caller also named a well or a section.  If those name a different well the two
                # predicates cannot both hold and the result is empty - the correct answer to a
                # self-contradicting scope, and the one thing that must never happen is answering
                # with one well's actuals beside another well's plan.
                section_statement = section_statement.where(WellSection.well_id == program.well_id)
            elif well_id or section_id:
                # The caller has already anchored the section side to a well or to one section, so
                # that anchor *is* the boundary and the programme's own targets must not narrow it
                # again.  Without this, naming a field template explicitly returned nothing while
                # not naming it returned the template's plan - the same documented template found
                # in one call mode and invisible in another, which reads as "this plan does not
                # apply" when it does.  The unbound targets stay eligible to match by name exactly
                # as they are when no programme is named.
                pass
            else:
                # A programme filed against a field or a template names no well, and the caller
                # named no well or section either, so "its" sections are only the ones its targets
                # point at explicitly.  Falling back to every section in the workspace is what
                # produced the cross-well match in the first place.
                section_statement = section_statement.where(
                    WellSection.id.in_(
                        select(ProgramTarget.section_id).where(
                            ProgramTarget.program_id == str(program_id),
                            ProgramTarget.section_id.is_not(None),
                        )
                    )
                )
        sections = list(
            self.session.execute(
                section_statement.order_by(WellSection.sequence, WellSection.id)
            ).scalars()
        )
        if not sections:
            return []
        # A comparison is against the program a well is being drilled on - the *current* revision -
        # not against every revision anybody ever wrote.  Naming a program is the one explicit
        # exception: asking for ``program_id`` asks for that program, current or not, because a
        # reviewer reopening an old revision wants its numbers, not the latest ones.
        target_statement = select(ProgramTarget).where(
            or_(
                ProgramTarget.section_id.is_(None),
                ProgramTarget.section_id.in_([section.id for section in sections]),
            )
        )
        if program_id:
            target_statement = target_statement.where(ProgramTarget.program_id == program_id)
            target_order = (ProgramTarget.sequence, ProgramTarget.id)
        else:
            # A well's governing program may be filed at the well, its field or its project.  Keep
            # the same inheritance boundary as ``programs_for_well``: a well-owned row wins over an
            # unscoped field row, which wins over an unscoped project row.  The section ids above
            # provide the hard subject boundary; an unbound target is still allowed to match by name
            # because that is the existing template contract, but only inside a governing program.
            subject_well_ids = {str(section.well_id) for section in sections}
            subject_field_ids = select(Well.field_id).where(Well.id.in_(subject_well_ids))
            subject_project_ids = select(Well.project_id).where(Well.id.in_(subject_well_ids))
            program_scope = select(DrillingProgram.id).where(
                DrillingProgram.is_current.is_(True),
                or_(
                    DrillingProgram.well_id.in_(subject_well_ids),
                    sa_and(
                        DrillingProgram.well_id.is_(None),
                        DrillingProgram.field_id.in_(subject_field_ids),
                    ),
                    sa_and(
                        DrillingProgram.well_id.is_(None),
                        DrillingProgram.field_id.is_(None),
                        DrillingProgram.project_id.in_(subject_project_ids),
                    ),
                ),
            )
            target_statement = target_statement.where(ProgramTarget.program_id.in_(program_scope))
            target_statement = target_statement.join(
                DrillingProgram, DrillingProgram.id == ProgramTarget.program_id
            )
            target_order = (
                case(
                    (DrillingProgram.well_id.in_(subject_well_ids), 0),
                    (
                        sa_and(
                            DrillingProgram.well_id.is_(None),
                            DrillingProgram.field_id.in_(subject_field_ids),
                        ),
                        1,
                    ),
                    else_=2,
                ),
                ProgramTarget.sequence,
                ProgramTarget.id,
            )
        targets = list(self.session.execute(target_statement.order_by(*target_order)).scalars())
        # NPT hours are summed once per section, not once per section inside the loop: a ten-section
        # well must not become eleven round trips.
        npt_hours = self._npt_hours_by_section([section.id for section in sections])
        payload: list[dict[str, Any]] = []
        for section in sections:
            match, matched_by = self._match_target(section, targets)
            actuals = self._section_actuals(section, npt_hours=npt_hours.get(section.id))
            for metric in PLAN_ACTUAL_METRICS:
                planned = None if match is None else getattr(match, metric.planned_column, None)
                actual = actuals.get(metric.actual_key)
                unit = metric.default_unit
                if metric.planned_unit_column and match is not None:
                    unit = getattr(match, metric.planned_unit_column, None) or unit
                actual_unit = (
                    actuals.get(f"{metric.actual_key}_unit") if metric.actual_unit_column else None
                )
                # The plan states a unit and the section states one too.  When the two disagree the
                # subtraction is not a variance, it is metres minus feet, so it is refused rather than
                # reported - and it is refused *visibly*, because a blank variance and an uncomparable
                # one are different things for a reader to act on.
                comparable = _unit_comparability(
                    unit,
                    actual_unit,
                    has_actual=actual is not None,
                    expects_actual_unit=bool(metric.actual_unit_column),
                )
                payload.append(
                    {
                        "well_id": section.well_id,
                        "section_id": section.id,
                        "section": section.name,
                        "metric": metric.label,
                        "planned": None if planned is None else float(planned),
                        "actual": None if actual is None else float(actual),
                        "unit": unit,
                        "actual_unit": actual_unit,
                        "variance_state": comparable,
                        "variance": (
                            round(float(actual) - float(planned), 6)
                            if planned is not None
                            and actual is not None
                            and comparable != "INCOMPARABLE_UNITS"
                            else None
                        ),
                        "status": self._plan_actual_status(
                            match, planned, actual, comparability=comparable
                        ),
                        "program_id": None if match is None else match.program_id,
                        "target_id": None if match is None else match.id,
                        # How the plan was found.  A name match is a guess and more than one name
                        # match is a disagreement; neither should be readable as an exact join.
                        "matched_by": matched_by,
                    }
                )
        return payload

    @staticmethod
    def _match_target(
        section: WellSection, targets: Sequence[ProgramTarget]
    ) -> tuple[ProgramTarget | None, str]:
        """The target that describes this section, by id first and by name only as a fallback.

        Returns the target *and* how it was found, because the two are not equally trustworthy and a
        reader has to be able to tell them apart.  ``SECTION_ID`` is an exact join to one target.
        ``SECTION_ID_AMBIGUOUS`` is an exact join that several governing programmes made to the same
        section with different numbers - the strongest kind of disagreement, because neither side is
        guessing.  ``NAME`` is the
        fallback a programme written before the well was spudded has to use - a guess that the
        section named "12 1/4 in" is the one the plan meant.  ``NAME_AMBIGUOUS`` is that guess with
        more than one candidate: two governing programmes both carrying a target of the same name is
        two plans claiming the same section, and the precedence order picks one of them without the
        source ever having said which.  Reporting the chosen number as though it were *the* plan
        would hide a disagreement the reviewer needs to see.
        """
        by_id = [
            target
            for target in targets
            if target.section_id and str(target.section_id) == str(section.id)
        ]
        if by_id:
            # An exact id match is exact about *which section* the target names, not about how many
            # programmes named it.  Two current governing programmes can both carry a target on the
            # same section with different planned values, and that is a disagreement between two
            # plans - a stronger one than a name collision, because neither side is guessing.  The
            # precedence order still picks one so the answer stays deterministic, but it has to say
            # that it picked.
            return by_id[0], "SECTION_ID_AMBIGUOUS" if len(by_id) > 1 else "SECTION_ID"
        wanted = str(section.name or "").strip().lower()
        if not wanted:
            return None, ""
        by_name = [target for target in targets if str(target.name or "").strip().lower() == wanted]
        if not by_name:
            return None, ""
        return by_name[0], "NAME_AMBIGUOUS" if len(by_name) > 1 else "NAME"

    @staticmethod
    def _plan_actual_status(
        target: ProgramTarget | None,
        planned: Any,
        actual: Any,
        *,
        comparability: str = "COMPARABLE",
    ) -> str:
        if target is None:
            return "NO_TARGET"
        if planned is None:
            return "NO_PLAN"
        if actual is None:
            return "NO_ACTUAL"
        if comparability == "INCOMPARABLE_UNITS":
            # Both numbers exist and neither is wrong; the pair just cannot be subtracted.  Calling
            # this ON_PLAN or VARIANCE would be a claim about the world the units do not support.
            return "INCOMPARABLE_UNITS"
        return "ON_PLAN" if float(planned) == float(actual) else "VARIANCE"

    def _section_actuals(self, section: WellSection, *, npt_hours: float | None) -> dict[str, Any]:
        """The numbers a section actually achieved, including the one only the records know.

        Depth is the section's bottom depth, duration its actual days, mud weight its actual column -
        and NPT hours are the sum of the NPT rows dated in the section, because there is no "actual
        NPT" column on a section and the events are the honest definition of one.  ``npt_hours`` is
        precomputed once for the whole scope by :meth:`_npt_hours_by_section`; a section with no dated
        rows carries ``None``, not 0: "nothing was recorded" and "nothing was lost" are different
        claims about the world.
        """
        depth = getattr(section, "bottom_depth_value", None)
        return {
            "depth_md": None if depth is None else float(depth),
            "duration_days": getattr(section, "actual_duration_days", None),
            "mud_weight": getattr(section, "actual_mud_weight_value", None),
            "npt_hours": npt_hours,
            # Units ride along with the values they belong to.  Without them the comparison below can
            # only assume the actual side agrees with the plan, and an assumption is not a proof.
            "depth_md_unit": getattr(section, "bottom_depth_unit", None),
            "mud_weight_unit": getattr(section, "actual_mud_weight_unit", None),
        }

    def _npt_hours_by_section(self, section_ids: Sequence[str]) -> dict[str, float | None]:
        """NPT hours per section in one grouped query, ``None`` where a section has no dated rows.

        The per-section alternative would issue one ``SUM`` per section - an N+1 that turns a
        ten-section well into eleven round trips - so the whole scope is summed in a single
        ``GROUP BY`` and looked up here.  A section with no dated NPT rows is simply absent from the
        result and reads back as ``None``, the same "nothing was recorded" the per-section query gave.
        """
        if not section_ids:
            return {}
        rows = self.session.execute(
            select(NptRecord.section_id, func.sum(NptRecord.duration_hours))
            .where(
                NptRecord.section_id.in_(list(section_ids)),
                NptRecord.duration_hours.is_not(None),
            )
            .group_by(NptRecord.section_id)
        ).all()
        return {
            str(section_id): (None if hours is None else round(float(hours), 4))
            for section_id, hours in rows
        }

    def record_calculation(
        self,
        *,
        method_id: str,
        method_version: str = "",
        calculation_type: str = "",
        record_state: RecordState | str = RecordState.CURRENT,
        well_id: str = "",
        section_id: str = "",
        project_id: str = "",
        source_id: str = "",
        inputs: Mapping[str, Any] | None = None,
        outputs: Mapping[str, Any] | None = None,
        assumptions: Sequence[Any] | None = None,
        validation: Mapping[str, Any] | None = None,
        uncertainty: Mapping[str, Any] | None = None,
        confidence: float | None = None,
        status: CalculationStatus | str = CalculationStatus.COMPUTED,
        error: str = "",
        provenance: Sequence[Mapping[str, Any]] | None = None,
        origin: str = KnowledgeOrigin.MANUAL.value,
        document_id: str = "",
        document_version_id: str = "",
        triggered_by: str = "cli",
        reviewer: str = "",
        approval_note: str = "",
        supersedes_id: str = "",
        identity_key: str = "",
        created_by: str = "system",
        attributes: Mapping[str, Any] | None = None,
    ) -> tuple[Calculation, bool]:
        """Store an engineering number with the method that produced it - and compute nothing.

        ``calculation`` and ``calculation_input`` have been in the schema since 0001 and had a read path and
        no write path, so the honest answer to "what backs this number" was a table nobody could fill.  This
        is persistence only, exactly as the phase boundary requires: the arithmetic happened elsewhere (a
        hydraulics sheet, a torque-and-drag model, an adapter), and what is recorded here is the claim - the
        method and its version, the inputs with their units, the outputs, and the evidence the inputs came
        from.

        Four rules make the row worth trusting:

        *   ``method_id`` is required, because a number with no named method cannot be re-run, reviewed or
            superseded; an empty ``method_version`` says the version is unknown rather than implying one;
        *   a row that is not hand-entered (``origin`` EXTRACTED or DERIVED) has to cite provenance - the
            same storage invariant ``put_fact`` and every promoted operational record obey, enforced here
            rather than in a caller;
        *   identity is content-addressed, so re-recording the same claim returns the stored row
            (``created`` false) instead of appending a twin: a batch that runs twice must not double-count a
            casing check, and the database's unique index is what makes that promise hold under a race;
        *   different content is a *new* row, never an update - an engineering result stays what a decision
            was made on, and ``supersedes_id`` is how the newer one points back, marking the older one
            ``SUPERSEDED`` rather than deleting it.

        ``inputs`` are also indexed one row per entry into ``calculation_input``, which is what turns
        "which calculations used this document field?" into :meth:`calculations_using` instead of a scan.
        """
        method = str(method_id or "").strip()
        if not method:
            raise ValidationError(
                "an engineering record has to name its method",
                hint="pass method_id=<what computed this> (and method_version if it has one)",
            )
        if len(method) > 80:
            raise ValidationError(
                "an engineering method id is too long", limit=80, method_id=method
            )
        version = str(method_version or "").strip()
        if len(version) > 48:
            raise ValidationError("an engineering method version is too long", limit=48)
        state = RecordState(str(getattr(record_state, "value", record_state)))
        if inputs is not None and not isinstance(inputs, Mapping):
            raise ValidationError(
                "an engineering calculation payload must use mapping objects",
                hint="inputs must be a JSON object",
                method_id=method,
            )
        if outputs is not None and not isinstance(outputs, Mapping):
            raise ValidationError(
                "an engineering calculation payload must use mapping objects",
                hint="outputs must be a JSON object",
                method_id=method,
            )
        if validation is not None and not isinstance(validation, Mapping):
            raise ValidationError(
                "an engineering calculation payload must use mapping objects",
                hint="validation must be a JSON object",
                method_id=method,
            )
        if uncertainty is not None and not isinstance(uncertainty, Mapping):
            raise ValidationError(
                "an engineering calculation payload must use mapping objects",
                hint="uncertainty must be a JSON object",
                method_id=method,
            )
        input_payload = dict(inputs or {})
        output_payload = dict(outputs) if outputs is not None else None
        validation_payload = dict(validation or {})
        uncertainty_payload = dict(uncertainty) if uncertainty is not None else None
        provenance_list = []
        for item in provenance or ():
            if not isinstance(item, Mapping):
                raise ValidationError(
                    "calculation provenance entries must be mappings",
                    hint="preserve each source citation as a JSON object",
                    method_id=method,
                )
            provenance_list.append(dict(item))
        origin_value = str(getattr(origin, "value", origin) or KnowledgeOrigin.MANUAL.value).strip()
        if origin_value != KnowledgeOrigin.MANUAL.value and not provenance_list:
            raise ValidationError(
                f"an engineering record with origin {origin_value} has to cite its evidence",
                hint="pass provenance=[...] naming the document version or knowledge item",
                method_id=method,
            )
        actor = str(created_by or "").strip()
        if not actor:
            raise ValidationError(
                "an engineering calculation needs an actor identity",
                hint="pass created_by=<person, service or run identity>",
                method_id=method,
            )
        if len(actor) > 80:
            raise ValidationError("an engineering actor identity is too long", limit=80)
        trigger = str(triggered_by or "").strip()
        if not trigger:
            raise ValidationError(
                "an engineering calculation needs a trigger identity",
                hint="pass triggered_by=<cli, ui or service boundary>",
                method_id=method,
            )
        if len(trigger) > 40:
            raise ValidationError("an engineering trigger identity is too long", limit=40)
        try:
            confidence_value = None if confidence is None else float(confidence)
        except (TypeError, ValueError, OverflowError) as error:
            raise ValidationError(
                "calculation confidence must be numeric", confidence=confidence
            ) from error
        if confidence_value is not None and not math.isfinite(confidence_value):
            raise ValidationError("calculation confidence must be finite", confidence=confidence)
        superseded_by = str(supersedes_id or "").strip()
        # The scope columns are denormalised copies of the hierarchy, so nothing stops a caller from
        # writing a calculation that names well A beside well B's section.  Every other engineering
        # writer routes its scope through :meth:`_check_scope`; this one did not, which meant the same
        # contradiction was rejected for a programme and silently stored for a calculation - and a
        # calculation is the row a later reader is most likely to treat as an authoritative number.
        self._check_scope(
            well_id=str(well_id or ""),
            section_id=str(section_id or ""),
            project_id=str(project_id or ""),
        )
        content = {
            "method_id": method,
            "method_version": version,
            "calculation_type": _token(calculation_type, ""),
            "record_state": state.value,
            "well_id": well_id or None,
            "section_id": section_id or None,
            "project_id": project_id or None,
            "source_id": source_id or None,
            "document_id": document_id or None,
            "document_version_id": document_version_id or None,
            "origin": origin_value,
            "inputs": input_payload,
            "outputs": output_payload,
            "assumptions": list(assumptions or []),
            "validation": validation_payload,
            # Result quality is semantic calculation content.  ``triggered_by`` and ``created_by`` are
            # audit metadata, not result content, so retries from a different worker or actor resolve to
            # the same calculation identity rather than creating an invisible duplicate.
            "uncertainty": uncertainty_payload,
            "confidence": confidence_value,
            "provenance": provenance_list,
        }
        if superseded_by:
            # An explicit supersession is a deliberate new stored revision even when the arithmetic is
            # byte-for-byte equal.  It is included only as the revision context; ordinary retries without
            # --supersedes remain content-idempotent.
            content["supersedes_id"] = superseded_by
        key = str(identity_key or "").strip() or "calc:" + sha256_obj(content)[:32]
        if len(key) > 160:
            raise ValidationError(
                "an engineering calculation identity is too long",
                hint="use the generated content identity or a key of at most 160 characters",
                limit=160,
            )
        existing = self.session.scalar(
            select(Calculation).where(Calculation.identity_key == key).limit(1)
        )
        if existing is not None:
            return existing, False

        parent: Calculation | None = None
        if superseded_by:
            parent = self.get_calculation(superseded_by)
            if parent.status == str(CalculationStatus.SUPERSEDED):
                raise ValidationError(
                    "a superseded calculation cannot be superseded again",
                    hint="supersede the current leaf of the calculation chain",
                    supersedes_id=superseded_by,
                )
            child_exists = self.session.scalar(
                select(Calculation.id).where(Calculation.supersedes_id == parent.id).limit(1)
            )
            if child_exists is not None:
                raise ValidationError(
                    "a calculation already has a superseding revision",
                    hint="the calculation chain must have one current leaf",
                    supersedes_id=superseded_by,
                )
            requested_scope = (well_id or None, section_id or None, project_id or None)
            parent_scope = (parent.well_id, parent.section_id, parent.project_id)
            if requested_scope != parent_scope:
                raise ValidationError(
                    "a superseding calculation must keep the parent's scope",
                    hint="a changed well or section is a new calculation, not a revision of this one",
                    supersedes_id=superseded_by,
                )

        row = Calculation(
            id=new_id("calc"),
            method_id=method,
            method_version=version,
            calculation_type=str(content["calculation_type"]),
            record_state=state.value,
            well_id=well_id or None,
            section_id=section_id or None,
            project_id=project_id or None,
            source_id=source_id or None,
            inputs=content["inputs"],
            outputs=content["outputs"],
            assumptions=content["assumptions"],
            validation=content["validation"],
            uncertainty=uncertainty_payload,
            confidence=confidence_value,
            provenance=provenance_list,
            status=str(getattr(status, "value", status)),
            revision=(int(parent.revision or 1) + 1) if parent is not None else 1,
            supersedes_id=superseded_by or None,
            reviewer=reviewer or None,
            approval_note=approval_note or None,
            triggered_by=trigger,
            error=error or None,
            origin=origin_value,
            created_by=actor,
            identity_key=key,
            document_id=document_id or None,
            document_version_id=document_version_id or None,
            attributes=dict(attributes or {}),
        )

        # A nested transaction is only atomic relative to an already-open *database* transaction.  A
        # fresh SQLite session may have a SQLAlchemy transaction object after a read while the DBAPI
        # connection is still outside ``BEGIN``; releasing its first savepoint would then be a real commit,
        # violating the service contract that a borrowed caller transaction owns the rollback.
        self._ensure_database_transaction()
        # The unique identity index is the concurrency boundary.  The savepoint lets a losing duplicate
        # writer recover its session and return the winner instead of leaking an IntegrityError; the input
        # rows and parent status change are in the same atomic unit as the calculation row.
        try:
            with self.session.begin_nested():
                self.session.add(row)
                self.session.flush()
                self._index_calculation_inputs(row)
                if parent is not None:
                    parent.status = str(CalculationStatus.SUPERSEDED)
                    self.session.flush()
        except IntegrityError:
            self.session.expire_all()
            winner = self.session.scalar(
                select(Calculation).where(Calculation.identity_key == key).limit(1)
            )
            if winner is None:
                raise
            return winner, False
        return row, True

    def _ensure_database_transaction(self) -> None:
        """Make the borrowed-session rollback boundary real on SQLite's deferred transactions."""
        connection = self.session.connection()
        if connection.dialect.name != "sqlite":
            return
        raw = getattr(connection.connection, "driver_connection", connection.connection)
        if not bool(getattr(raw, "in_transaction", False)):
            connection.exec_driver_sql("BEGIN")

    def _index_calculation_inputs(self, row: Calculation) -> int:
        """One ``calculation_input`` row per input, derived from the payload on every write.

        The index is rebuilt from ``inputs`` rather than edited on its own, so it cannot disagree with the
        JSON it summarises.  A bare number is still listed (it is what the record was computed from); an
        input that names a subject is the one that makes change-impact analysis possible.
        """
        self.session.execute(
            sa_delete(CalculationInput).where(CalculationInput.calculation_id == row.id)
        )
        added = 0
        stored_names: set[str] = set()
        for name, value in (row.inputs or {}).items():
            input_name = str(name or "").strip()
            if not input_name:
                raise ValidationError(
                    "a calculation input needs a name",
                    hint="name each input so its dependency can be inspected",
                    calculation_id=row.id,
                )
            if len(input_name) > 80:
                raise ValidationError(
                    "a calculation input name is too long",
                    hint="use at most 80 characters; do not rely on silent truncation",
                    calculation_id=row.id,
                    input_name=input_name,
                )
            if input_name in stored_names:
                raise ValidationError(
                    "a calculation contains duplicate input names",
                    hint="each indexed input needs one stable name",
                    calculation_id=row.id,
                    input_name=input_name,
                )
            stored_names.add(input_name)
            if value is not None and not isinstance(value, Mapping):
                entry = {"value": value}
            else:
                entry = value or {}
            raw = entry.get("value")
            number = None
            parsed: Quantity | None = None
            if isinstance(raw, int | float) and not isinstance(raw, bool):
                number = float(raw)
            elif isinstance(raw, str):
                try:
                    parsed = Quantity.parse(raw)
                    number = float(parsed.value)
                except (UnitError, ValueError):
                    number = None
            if number is not None and not math.isfinite(number):
                raise ValidationError(
                    "a calculation input value must be finite",
                    hint="do not store NaN or infinity in a calculation dependency",
                    calculation_id=row.id,
                    input_name=input_name,
                )
            # A unit stated only inside the value ("10.2 ppg") still counts as stated, and the registry
            # says what it means: the dimension column exists so a later query compares like with like
            # rather than trusting two callers to spell `ppg` and `MUD_WEIGHT` the same way.  A symbol the
            # registry does not know leaves the column empty - an unknown unit is not a licence to guess.
            unit_text = str(entry.get("unit") or (parsed.unit.symbol if parsed is not None else ""))
            if len(unit_text) > 24:
                raise ValidationError(
                    "a calculation input unit is too long",
                    hint="preserve a canonical unit token rather than truncating it",
                    calculation_id=row.id,
                    input_name=input_name,
                )
            dimension_text = str(entry.get("dimension") or "")
            if len(dimension_text) > 32:
                raise ValidationError(
                    "a calculation input dimension is too long",
                    hint="preserve a canonical dimension token rather than truncating it",
                    calculation_id=row.id,
                    input_name=input_name,
                )
            if not dimension_text and unit_text:
                try:
                    dimension_text = resolve_unit(unit_text).dimension.value
                except (UnitError, ValueError, KeyError):
                    dimension_text = ""
            raw_subject = str(entry.get("subject_key") or entry.get("source") or "").strip()
            stored_subject, subject_kind, subject_id = resolve_input_subject(raw_subject)
            source_kind = str(entry.get("source_kind") or ("knowledge" if raw_subject else "user"))
            if len(source_kind) > 24:
                raise ValidationError(
                    "a calculation input source kind is too long",
                    hint="preserve a stable source category rather than truncating it",
                    calculation_id=row.id,
                    input_name=input_name,
                )
            input_provenance = entry.get("provenance")
            if input_provenance is not None and not isinstance(input_provenance, Mapping):
                raise ValidationError(
                    "a calculation input provenance must be a mapping",
                    hint="store one JSON citation object per input",
                    calculation_id=row.id,
                    input_name=input_name,
                )
            self.session.add(
                CalculationInput(
                    id=new_id("cain"),
                    calculation_id=row.id,
                    name=input_name,
                    value=number,
                    unit=unit_text,
                    dimension=dimension_text,
                    source_kind=source_kind,
                    subject_key=stored_subject,
                    subject_kind=subject_kind,
                    subject_id=subject_id,
                    provenance=_input_provenance(entry, row),
                )
            )
            added += 1
        self.session.flush()
        return added

    def get_calculation(self, calculation_id: str) -> Calculation:
        row = self.session.get(Calculation, str(calculation_id))
        if row is None:
            raise ValidationError("no such engineering record", calculation_id=calculation_id)
        return row

    def calculation_inputs(self, calculation_id: str) -> list[CalculationInput]:
        return list(
            self.session.execute(
                select(CalculationInput)
                .where(CalculationInput.calculation_id == str(calculation_id))
                .order_by(CalculationInput.name)
            ).scalars()
        )

    def calculations_using(
        self,
        subject_key: str,
        *,
        current_only: bool = False,
        well_id: str = "",
        section_id: str = "",
        project_id: str = "",
    ) -> list[Calculation]:
        """Every record that consumed this input - the change-impact question, answered by index.

        A subject key is a document field, a knowledge item or a well attribute.  When that source
        changes, this is how a person finds the numbers that have to be re-run, without a scan of
        every payload in the workspace.

        Since ADR-0016 the match is on the *resolved* subject (``subject_kind`` + ``subject_id``)
        plus the canonical rendering, not on the caller's spelling, so ``property:MUD_WEIGHT`` and
        ``property:mud_weight`` find the same records and a key too long for the column is found by
        its digest.  A subject the platform cannot resolve is still matched literally - a legacy
        row remains reachable by the exact string it was written with.

        Each calculation appears **once**, however many of its inputs named the subject.
        ``current_only`` and the scope arguments narrow the answer the same way
        :meth:`calculations_for` does.  Use :meth:`calculation_impact` when the caller needs to
        distinguish "nothing depends on this" from "this subject is not one I recognise".
        """
        wanted = str(subject_key or "").strip()
        if not wanted:
            raise ValidationError(
                "no input subject was named", hint="pass the subject key to look up"
            )
        statement = (
            select(Calculation)
            .join(CalculationInput, CalculationInput.calculation_id == Calculation.id)
            .where(self._subject_predicate(wanted))
        )
        if well_id:
            statement = statement.where(Calculation.well_id == well_id)
        if section_id:
            statement = statement.where(Calculation.section_id == section_id)
        if project_id:
            statement = statement.where(Calculation.project_id == project_id)
        if current_only:
            # "Nobody has superseded it", read off the chain rather than the status column - the
            # same rule ``calculations_for`` uses, so the two cannot disagree.
            superseded = select(Calculation.supersedes_id).where(
                Calculation.supersedes_id.is_not(None)
            )
            statement = statement.where(Calculation.id.not_in(superseded))
        # DISTINCT, because a calculation whose two inputs name one subject is one affected
        # calculation, not two.  The ordering columns are in the select list so the distinct is
        # well-defined on every backend.
        statement = statement.distinct().order_by(
            Calculation.created_at.desc(), Calculation.id.desc()
        )
        return list(self.session.execute(statement).scalars())

    def _subject_predicate(self, wanted: str) -> Any:
        """How a caller's subject string is matched against stored inputs.

        A canonical subject is matched by its resolved ``(kind, id)`` *and* a rendering, which is
        what makes two spellings of one subject the same query.  Anything else is matched
        literally, so a legacy row stays reachable by exactly the text it holds.

        The set of acceptable renderings is resolved against the data rather than assumed.  Rows
        written before 0008 hold the text exactly as the caller passed it, so a migrated
        workspace can hold ``property:MUD_WEIGHT`` where a row written today holds
        ``property:mud_weight``; both name one subject.  Rather than re-encode the normalization
        rule in SQL - the duplication that let the migration and the write path disagree in the
        first place - the distinct spellings already recorded against this anchor are read back
        and canonicalised through :meth:`SubjectKey.canonical_key`, the one implementation of the
        rule.  That set is bounded by the number of distinct subjects on the anchor, not by the
        number of inputs, and it is why history does not have to be rewritten to be found.
        """
        stored_key, kind, identifier = resolve_input_subject(wanted)
        if not (kind and kind != LEGACY_KIND and identifier):
            return CalculationInput.subject_key == (stored_key or wanted)

        target = SubjectKey.parse(wanted).canonical_key()
        renderings = {value for value in (stored_key, wanted) if value}
        for (candidate,) in self.session.execute(
            select(CalculationInput.subject_key)
            .where(
                CalculationInput.subject_kind == kind,
                CalculationInput.subject_id == identifier,
                CalculationInput.subject_key.is_not(None),
            )
            .distinct()
        ).all():
            text = str(candidate or "")
            if (
                text
                and is_canonical_subject(text)
                and SubjectKey.parse(text).canonical_key() == target
            ):
                renderings.add(text)
        return or_(
            sa_and(
                CalculationInput.subject_kind == kind,
                CalculationInput.subject_id == identifier,
                CalculationInput.subject_key.in_(sorted(renderings)),
            ),
            # A pre-0008 row the backfill deliberately left as ``legacy`` - an escaped component
            # it would have had to parse approximately - is still a dependency of this subject.
            # Its text is exact, so matching it exactly invents nothing.
            sa_and(
                CalculationInput.subject_kind == LEGACY_KIND,
                CalculationInput.subject_key == wanted,
            ),
        )

    def calculation_impact(
        self,
        subject_key: str,
        *,
        current_only: bool = False,
        well_id: str = "",
        section_id: str = "",
        project_id: str = "",
    ) -> dict[str, Any]:
        """The change-impact answer as data: what depends on this subject, and how current it is.

        The report distinguishes the three outcomes a bare list cannot (ADR-0016):

        *   ``resolved`` false - the subject is not a canonical key the platform recognises.  The
            answer is *"I cannot resolve this"*, not *"nothing depends on it"*, and the caller is
            told which it is;
        *   an input whose cited document version is no longer the current one is ``STALE``;
        *   everything else is ``CURRENT``.

        Read-only and deterministic: nothing is recomputed, nothing is invalidated, no row is
        written, and no guess is made about which new version should replace an old one - that is
        an engineering decision, and this method exists to put it in front of a person.
        """
        wanted = str(subject_key or "").strip()
        if not wanted:
            raise ValidationError(
                "no input subject was named", hint="pass the subject key to look up"
            )
        stored_key, kind, identifier = resolve_input_subject(wanted)
        # ``resolved`` preserves the public grammar answer (the key has a recognised durable anchor),
        # while the per-input state below also checks that the anchored row still exists.  A canonical
        # key can therefore be structurally understood yet still be an UNRESOLVED dependency after a
        # dangling or hand-authored id, rather than being reported as having no impact.
        resolved = bool(kind and kind != LEGACY_KIND and identifier)
        subject_exists = self._subject_exists(kind, identifier)
        calculations = self.calculations_using(
            wanted,
            current_only=current_only,
            well_id=well_id,
            section_id=section_id,
            project_id=project_id,
        )
        by_id = {row.id: row for row in calculations}
        inputs = (
            list(
                self.session.execute(
                    select(CalculationInput)
                    .where(
                        CalculationInput.calculation_id.in_(sorted(by_id)),
                        self._subject_predicate(wanted),
                    )
                    .order_by(CalculationInput.calculation_id, CalculationInput.name)
                ).scalars()
            )
            if by_id
            else []
        )
        cited_versions = {
            str(
                (item.provenance or {}).get("document_version_id")
                if isinstance(item.provenance, dict)
                else ""
            )
            or str(by_id[item.calculation_id].document_version_id or "")
            for item in inputs
        }
        cited_versions.update(
            str(row.document_version_id or "") for row in calculations if row.document_version_id
        )
        version_rows = (
            {
                str(version.id): version
                for version in self.session.execute(
                    select(DocumentVersion).where(
                        DocumentVersion.id.in_(sorted(value for value in cited_versions if value))
                    )
                ).scalars()
            }
            if cited_versions
            else {}
        )
        entries: list[dict[str, Any]] = []
        for item in inputs:
            row = by_id[item.calculation_id]
            cited = str(
                (item.provenance or {}).get("document_version_id")
                if isinstance(item.provenance, dict)
                else ""
            ) or str(row.document_version_id or "")
            item_subject_resolved = self._subject_exists(item.subject_kind, item.subject_id)
            version = version_rows.get(cited) if cited else None
            row_requires_evidence = str(row.origin or "") != KnowledgeOrigin.MANUAL.value
            input_declares_evidence = bool(item.provenance)
            missing_evidence = not cited and (row_requires_evidence or input_declares_evidence)
            if (
                not resolved
                or not subject_exists
                or not item_subject_resolved
                or missing_evidence
                or (cited and version is None)
            ):
                state = DEPENDENCY_UNRESOLVED
            elif cited and not bool(version.is_current):
                state = DEPENDENCY_STALE
            else:
                state = DEPENDENCY_CURRENT
            entries.append(
                {
                    "calculation_id": row.id,
                    "method_id": row.method_id,
                    "method_version": row.method_version,
                    "status": row.status,
                    "revision": int(row.revision or 1),
                    "well_id": str(row.well_id or ""),
                    "input_name": item.name,
                    "subject_key": item.subject_key or "",
                    "subject_kind": item.subject_kind or "",
                    "subject_id": item.subject_id or "",
                    "document_version_id": cited,
                    "dependency": state,
                }
            )
        entries.sort(key=lambda entry: (entry["calculation_id"], entry["input_name"]))
        counts = {
            DEPENDENCY_CURRENT: 0,
            DEPENDENCY_STALE: 0,
            DEPENDENCY_UNRESOLVED: 0,
        }
        for entry in entries:
            counts[entry["dependency"]] += 1
        return {
            "subject": wanted,
            "resolved": resolved,
            "subject_key": stored_key or wanted,
            "subject_kind": kind or "",
            "subject_id": identifier or "",
            "calculations": len(by_id),
            "counts": counts,
            "entries": entries,
        }

    def _subject_exists(self, kind: str | None, identifier: str | None) -> bool:
        """Whether a resolved dependency still names a durable authoritative row.

        Parsing a canonical key only proves that its shape is known.  A deleted or fabricated id must stay
        ``UNRESOLVED`` rather than looking like a current dependency with no impact, so the impact report
        checks the existing domain table without creating a second identity system.
        """
        models = {
            "well": Well,
            "section": WellSection,
            "document_version": DocumentVersion,
            "document": Document,
            "project": Project,
        }
        model = models.get(str(kind or ""))
        return bool(
            model is not None
            and str(identifier or "").strip()
            and self.session.get(model, identifier)
        )

    def _current_version_ids(self, version_ids: set[str]) -> set[str]:
        """Which of these document versions the registry still calls current - in one query."""
        wanted = {value for value in version_ids if value}
        if not wanted:
            return set()
        return {
            str(row_id)
            for (row_id,) in self.session.execute(
                select(DocumentVersion.id).where(
                    DocumentVersion.id.in_(sorted(wanted)),
                    DocumentVersion.is_current.is_(True),
                )
            ).all()
        }

    # -- calculations ---------------------------------------------------------
    def calculations_for(
        self,
        *,
        well_id: str = "",
        section_id: str = "",
        project_id: str = "",
        status: str = "",
        current_only: bool = False,
        limit: int = 200,
        scope_wide_only: bool = False,
    ) -> list[Calculation]:
        """The calculation records in scope, newest first.

        The ``calculation`` and ``calculation_input`` tables are the record an engineering number is
        stored in - method and version, inputs with units, outputs, assumptions, a validation status and
        a provenance - and nothing in this build computes them: a number gets here from an adapter or a
        tool that did the arithmetic elsewhere, never from a language model.  This method is the read
        path, so a procedure, a program or a well screen can show *which* calculation backs a number
        without the engineering layer keeping a second copy of it, and :meth:`record_calculation` is the
        write path that gets it in.

        ``current_only`` means "a record nobody has superseded", decided by the chain rather than by the
        ``status`` column, which is a statement about the row and can therefore be wrong about it.
        """
        statement = select(Calculation)
        if well_id:
            statement = statement.where(Calculation.well_id == well_id)
        if section_id:
            statement = statement.where(Calculation.section_id == section_id)
        if project_id:
            statement = statement.where(Calculation.project_id == project_id)
        if scope_wide_only:
            if project_id:
                statement = statement.where(Calculation.well_id.is_(None))
            if section_id:
                statement = statement.where(Calculation.well_id.is_(None))
        if status:
            statement = statement.where(Calculation.status == str(CalculationStatus.parse(status)))
        if current_only:
            # "Not superseded" is not the same as "did not supersede": the child in a chain is the current
            # one, and it is the one that points back.  Excluding the referenced ids is what makes the
            # second revision the answer, and it needs no extra column that could drift out of step.
            superseded = select(Calculation.supersedes_id).where(
                Calculation.supersedes_id.is_not(None)
            )
            statement = statement.where(Calculation.id.not_in(superseded))
        return list(
            self.session.execute(
                statement.order_by(Calculation.created_at.desc(), Calculation.id.desc()).limit(
                    _bounded(limit)
                )
            ).scalars()
        )

    # -- the operational records this layer has to talk to -------------------
    def set_operation_status(
        self,
        operation_id: str,
        new_status: ConfirmationStatus | str,
        *,
        by: str = "",
        reason: str = "",
    ) -> str:
        """Confirm or reject an operation row, on the same machine the operational layer uses."""
        row = self.session.get(WellOperation, str(operation_id))
        if row is None:
            raise ValidationError(f"no operation {operation_id!r}")
        return set_record_status(self.session, row, new_status, by=by, reason=reason)

    def link_procedure_to_report(
        self, procedure_id: str, report_id: str, *, note: str = ""
    ) -> None:
        """Say that the day's work was done under this procedure.

        The edge is the only honest place for it: a report row that carried a procedure id would be one
        more claim about intent that nobody wrote down, and a procedure that listed its own reports
        would drift the moment a report was re-promoted from its source file.
        """
        row = self.get_procedure(procedure_id)
        report = self.session.get(DdrReport, str(report_id))
        if report is None:
            raise ValidationError(f"no report {report_id!r}")
        create_knowledge_relation(
            self.session,
            source_type="procedure",
            source_id=row.id,
            relation=KnowledgeRelationType.PROCEDURE_REQUIRES_KNOWLEDGE.value,
            target_type="ddr_report",
            target_id=report.id,
            note=note or "procedure applied on this report",
        )
