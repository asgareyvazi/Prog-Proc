"""The service face of the operational layer: promote, look, confirm.

Three jobs, and the boundary between them is the point:

*   **promote** — turn stored artefacts into operational rows (this is the only writer, and it lives
    in :mod:`drilling_intelligence.operations.promote`);
*   **look** — read the history back through the repositories, scoped to a well, a field or a
    project, with the ordering rules the timeline depends on;
*   **confirm** — move a promoted row along the confirmation lifecycle, which is how a candidate
    produced by a script becomes a record a person has vouched for.

Like the knowledge service it wraps, this class holds a *database*, not a session: every method takes
``session=None`` and either borrows the caller's transaction (a test, or a caller composing several
writes) or opens and commits its own.  What it never does is compute an answer twice - "how many
hours did this field lose" is the aggregation service's question, and the numbers here are the rows
that question reads.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.enums import ConfirmationStatus
from ..database.models import (
    BhaComponent,
    BhaReport,
    BitRecord,
    DdrReport,
    Document,
    Extraction,
    MudReport,
    NptRecord,
    ProblemOccurrence,
    SurveyRun,
    SurveyStation,
    Well,
    WellEvent,
    WellOperation,
)
from .assets import AssetRepository
from .contracts import PromotionOutcome, promotion_contract
from .promote import PromotionResult, VersionPromoter
from .repository import OperationsRepository

__all__ = ["OperationalService"]

#: The record tables ``status()`` counts, in dependency order (the same order a delete needs).
RECORD_TABLES: tuple[tuple[str, type], ...] = (
    ("reports", DdrReport),
    ("operations", WellOperation),
    ("events", WellEvent),
    ("npt", NptRecord),
    ("problems", ProblemOccurrence),
    ("mud_reports", MudReport),
    ("bha_reports", BhaReport),
    ("bha_components", BhaComponent),
    ("bit_records", BitRecord),
    ("survey_runs", SurveyRun),
    ("survey_stations", SurveyStation),
)


class OperationalService:
    """Operations, events, NPT and problems for one workspace: promoted, queried, confirmed."""

    def __init__(self, *, database: Any, settings: Any = None) -> None:
        if database is None:
            raise ValueError(
                "the operational service needs the registry database; there is no fallback to files"
            )
        self.database = database
        self.settings = settings

    @classmethod
    def for_workspace(cls, workspace: Any) -> OperationalService:
        """Wire the service to an opened workspace (the CLI and the UI both use this)."""
        return cls(database=workspace.database, settings=getattr(workspace, "settings", None))

    # -- sessions -------------------------------------------------------------
    @contextmanager
    def _session(self, session: Session | None) -> Iterator[Session]:
        """Borrow the caller's session, or own the transaction.  The knowledge service's rule, kept
        identical here so a caller composing a knowledge sync and a promotion in one transaction gets
        one atomic unit rather than a surprise commit in the middle."""
        if session is not None:
            yield session
            return
        with self.database.session() as own:
            yield own
            own.commit()

    # -- promotion ------------------------------------------------------------
    def promote(
        self,
        *,
        document_id: str,
        version_id: str = "",
        replace: bool = True,
        session: Session | None = None,
    ) -> PromotionResult:
        """Promote one document's current version (or an explicit one) into operational records."""
        with self._session(session) as active:
            return VersionPromoter(active).promote(
                document_id=document_id, version_id=version_id, replace=replace
            )

    def promote_workspace(
        self,
        *,
        well_id: str = "",
        field_id: str = "",
        project_id: str = "",
        limit: int = 0,
        replace: bool = True,
        include_unsupported: bool = False,
        session: Session | None = None,
    ) -> dict[str, Any]:
        """Promote current versions with a registered contract and report what changed.

        The default visits only explicit domain handlers.  ``include_unsupported``
        is an opt-in forensic mode that also visits evidence-only classes so the
        caller can see their explicit ``UNSUPPORTED`` outcomes; it never makes
        them promotable.
        """
        results: list[PromotionResult] = []
        with self._session(session) as active:
            pairs = self._candidate_versions(
                active,
                well_id=well_id,
                field_id=field_id,
                project_id=project_id,
                limit=limit,
                include_unsupported=include_unsupported,
            )
            promoter = VersionPromoter(active)
            for document_id, version_id in pairs:
                results.append(
                    promoter.promote(
                        document_id=document_id, version_id=version_id, replace=replace
                    )
                )
        return combine_promotion_results(results, versions=len(pairs))

    def _candidate_versions(
        self,
        session: Session,
        *,
        well_id: str = "",
        field_id: str = "",
        project_id: str = "",
        limit: int = 0,
        include_unsupported: bool = False,
    ) -> list[tuple[str, str]]:
        """Current versions worth visiting, in a stable order (document path, then version).

        The default is the safe domain batch (only registered handlers).  The
        explicit ``include_unsupported`` mode is a forensic audit: it visits
        every extracted current version and reports the static denial instead of
        silently treating it as absent.
        """
        latest_extraction = (
            select(Extraction.id)
            .where(Extraction.document_version_id == Document.current_version_id)
            .correlate(Document)
            .order_by(Extraction.created_at.desc(), Extraction.id.desc())
            .limit(1)
            .scalar_subquery()
        )
        statement = (
            select(Document.id, Document.current_version_id, Document.classification)
            .join(Extraction, Extraction.document_version_id == Document.current_version_id)
            .where(
                Document.current_version_id.is_not(None),
                Extraction.id == latest_extraction,
            )
        )
        if well_id:
            statement = statement.where(Document.well_id == well_id)
        if project_id:
            statement = statement.where(Document.project_id == project_id)
        if field_id:
            # A document is scoped to a field through its well.  Note which id is being matched: an
            # ``in_`` over ``select(Well.id)`` would compare document ids against well ids, find nothing,
            # and report a successful promotion of zero documents.
            statement = statement.where(
                Document.id.in_(
                    select(Document.id)
                    .join(Well, Document.well_id == Well.id)
                    .where(Well.field_id == field_id)
                )
            )
        statement = statement.order_by(Document.identity_path, Document.current_version_id)
        if limit:
            statement = statement.limit(max(0, int(limit)))
        pairs: list[tuple[str, str]] = []
        for document_id, version_id, classification in session.execute(statement).all():
            contract = promotion_contract(str(classification or ""))
            if include_unsupported or (contract is not None and contract.domain_promotable):
                pairs.append((str(document_id), str(version_id)))
        return pairs

    # -- reading --------------------------------------------------------------
    def report(
        self,
        *,
        well_id: str = "",
        field_id: str = "",
        project_id: str = "",
        session: Session | None = None,
    ) -> dict[str, Any]:
        """What the operational history in scope adds up to, gaps included.

        A pass-through to :meth:`~drilling_intelligence.operations.repository.OperationsRepository.record_summary`
        rather than a second implementation: the counting lives with the queries, so the CLI, a future
        screen and a test all read the same numbers.
        """
        with self._session(session) as active:
            return OperationsRepository(active).record_summary(
                well_id=well_id, field_id=field_id, project_id=project_id
            )

    def list_npt(
        self,
        *,
        well_id: str = "",
        field_id: str = "",
        project_id: str = "",
        category: str = "",
        since: Any = None,
        until: Any = None,
        status: str = "",
        lifecycle_status: str = "",
        limit: int = 200,
        session: Session | None = None,
    ) -> list[NptRecord]:
        with self._session(session) as active:
            return OperationsRepository(active).list_npt(
                well_id=well_id,
                field_id=field_id,
                project_id=project_id,
                category=category,
                since=since,
                until=until,
                status=status,
                lifecycle_status=lifecycle_status,
                limit=limit,
            )

    def transition_npt_lifecycle(
        self,
        npt_record_id: str,
        new_status: str,
        *,
        expected_status: str,
        actor: str,
        reason: str,
        session: Session | None = None,
    ) -> dict[str, Any]:
        """Transition the operational overlay, leaving source confirmation untouched."""
        with self._session(session) as active:
            row, event_row = OperationsRepository(active).transition_npt_lifecycle(
                npt_record_id,
                new_status,
                expected_status=expected_status,
                actor=actor,
                reason=reason,
            )
            return {
                "npt_record_id": row.id,
                "status": row.status,
                "lifecycle_status": row.lifecycle_status,
                "event_id": event_row.id,
                "from_status": event_row.from_status,
                "to_status": event_row.to_status,
                "actor": event_row.actor,
                "reason": event_row.reason,
                "created_at": event_row.created_at.isoformat() if event_row.created_at else None,
            }

    def npt_lifecycle_history(
        self, npt_record_id: str, *, session: Session | None = None
    ) -> list[dict[str, Any]]:
        with self._session(session) as active:
            rows = OperationsRepository(active).npt_lifecycle_history(npt_record_id)
            return [
                {
                    "id": row.id,
                    "from_status": row.from_status,
                    "to_status": row.to_status,
                    "actor": row.actor,
                    "reason": row.reason,
                    "created_at": row.created_at.isoformat() if row.created_at else None,
                }
                for row in rows
            ]

    def list_events(
        self,
        *,
        well_id: str = "",
        field_id: str = "",
        project_id: str = "",
        category: str = "",
        event_type: str = "",
        since: Any = None,
        until: Any = None,
        limit: int = 200,
        session: Session | None = None,
    ) -> list[WellEvent]:
        with self._session(session) as active:
            return OperationsRepository(active).list_events(
                well_id=well_id,
                field_id=field_id,
                project_id=project_id,
                category=category,
                event_type=event_type,
                since=since,
                until=until,
                limit=limit,
            )

    def list_problems(
        self,
        *,
        well_id: str = "",
        field_id: str = "",
        project_id: str = "",
        problem_type: str = "",
        root_cause_status: str = "",
        limit: int = 200,
        session: Session | None = None,
    ) -> list[ProblemOccurrence]:
        with self._session(session) as active:
            return OperationsRepository(active).list_problems(
                well_id=well_id,
                field_id=field_id,
                project_id=project_id,
                problem_type=problem_type,
                root_cause_status=root_cause_status,
                limit=limit,
            )

    def list_mud_reports(
        self,
        *,
        well_id: str = "",
        field_id: str = "",
        project_id: str = "",
        since: Any = None,
        until: Any = None,
        status: str = "",
        current_only: bool = False,
        limit: int = 200,
        session: Session | None = None,
    ) -> list[MudReport]:
        with self._session(session) as active:
            return OperationsRepository(active).list_mud_reports(
                well_id=well_id,
                field_id=field_id,
                project_id=project_id,
                since=since,
                until=until,
                status=status,
                current_only=current_only,
                limit=limit,
            )

    def list_bha_reports(
        self,
        *,
        well_id: str = "",
        field_id: str = "",
        project_id: str = "",
        since: Any = None,
        until: Any = None,
        status: str = "",
        current_only: bool = False,
        limit: int = 200,
        session: Session | None = None,
    ) -> list[BhaReport]:
        with self._session(session) as active:
            return OperationsRepository(active).list_bha_reports(
                well_id=well_id,
                field_id=field_id,
                project_id=project_id,
                since=since,
                until=until,
                status=status,
                current_only=current_only,
                limit=limit,
            )

    def list_bha_components(
        self,
        *,
        bha_report_id: str = "",
        well_id: str = "",
        component_type: str = "",
        limit: int = 1000,
        session: Session | None = None,
    ) -> list[BhaComponent]:
        with self._session(session) as active:
            return OperationsRepository(active).list_bha_components(
                bha_report_id=bha_report_id,
                well_id=well_id,
                component_type=component_type,
                limit=limit,
            )

    def list_bit_records(
        self,
        *,
        well_id: str = "",
        field_id: str = "",
        project_id: str = "",
        since: Any = None,
        until: Any = None,
        status: str = "",
        current_only: bool = False,
        limit: int = 200,
        session: Session | None = None,
    ) -> list[BitRecord]:
        with self._session(session) as active:
            return OperationsRepository(active).list_bit_records(
                well_id=well_id,
                field_id=field_id,
                project_id=project_id,
                since=since,
                until=until,
                status=status,
                current_only=current_only,
                limit=limit,
            )

    def list_casing_runs(
        self,
        *,
        well_id: str = "",
        field_id: str = "",
        project_id: str = "",
        since: Any = None,
        until: Any = None,
        status: str = "",
        current_only: bool = False,
        limit: int = 200,
        session: Session | None = None,
    ) -> list[Any]:
        with self._session(session) as active:
            return OperationsRepository(active).list_casing_runs(
                well_id=well_id,
                field_id=field_id,
                project_id=project_id,
                since=since,
                until=until,
                status=status,
                current_only=current_only,
                limit=limit,
            )

    def list_cement_jobs(
        self,
        *,
        well_id: str = "",
        field_id: str = "",
        project_id: str = "",
        since: Any = None,
        until: Any = None,
        status: str = "",
        current_only: bool = False,
        limit: int = 200,
        session: Session | None = None,
    ) -> list[Any]:
        with self._session(session) as active:
            return OperationsRepository(active).list_cement_jobs(
                well_id=well_id,
                field_id=field_id,
                project_id=project_id,
                since=since,
                until=until,
                status=status,
                current_only=current_only,
                limit=limit,
            )

    def list_well_control_events(
        self,
        *,
        well_id: str = "",
        field_id: str = "",
        project_id: str = "",
        since: Any = None,
        until: Any = None,
        status: str = "",
        current_only: bool = False,
        limit: int = 200,
        session: Session | None = None,
    ) -> list[Any]:
        with self._session(session) as active:
            return OperationsRepository(active).list_well_control_events(
                well_id=well_id,
                field_id=field_id,
                project_id=project_id,
                since=since,
                until=until,
                status=status,
                current_only=current_only,
                limit=limit,
            )

    def list_hse_incidents(
        self,
        *,
        well_id: str = "",
        field_id: str = "",
        project_id: str = "",
        since: Any = None,
        until: Any = None,
        status: str = "",
        current_only: bool = False,
        limit: int = 200,
        session: Session | None = None,
    ) -> list[Any]:
        with self._session(session) as active:
            return OperationsRepository(active).list_hse_incidents(
                well_id=well_id,
                field_id=field_id,
                project_id=project_id,
                since=since,
                until=until,
                status=status,
                current_only=current_only,
                limit=limit,
            )

    def list_survey_runs(
        self,
        *,
        well_id: str = "",
        field_id: str = "",
        project_id: str = "",
        since: Any = None,
        until: Any = None,
        status: str = "",
        current_only: bool = False,
        limit: int = 200,
        session: Session | None = None,
    ) -> list[SurveyRun]:
        with self._session(session) as active:
            return OperationsRepository(active).list_survey_runs(
                well_id=well_id,
                field_id=field_id,
                project_id=project_id,
                since=since,
                until=until,
                status=status,
                current_only=current_only,
                limit=limit,
            )

    def list_survey_stations(
        self,
        *,
        survey_run_id: str = "",
        well_id: str = "",
        limit: int = 2000,
        session: Session | None = None,
    ) -> list[SurveyStation]:
        with self._session(session) as active:
            return OperationsRepository(active).list_survey_stations(
                survey_run_id=survey_run_id, well_id=well_id, limit=limit
            )

    def list_operations(
        self,
        *,
        well_id: str = "",
        report_id: str = "",
        section_id: str = "",
        operation_type: str = "",
        record_state: str = "",
        limit: int = 200,
        session: Session | None = None,
    ) -> list[WellOperation]:
        with self._session(session) as active:
            return OperationsRepository(active).list_operations(
                well_id=well_id,
                report_id=report_id,
                section_id=section_id,
                operation_type=operation_type,
                record_state=record_state,
                limit=limit,
            )

    def list_reports(
        self,
        *,
        well_id: str = "",
        field_id: str = "",
        project_id: str = "",
        since: Any = None,
        until: Any = None,
        limit: int = 200,
        session: Session | None = None,
    ) -> list[DdrReport]:
        with self._session(session) as active:
            return OperationsRepository(active).list_reports(
                well_id=well_id,
                field_id=field_id,
                project_id=project_id,
                since=since,
                until=until,
                limit=limit,
            )

    # -- confirmation ---------------------------------------------------------
    def set_status(
        self,
        table: str,
        row_id: str,
        new_status: ConfirmationStatus | str,
        *,
        by: str = "",
        reason: str = "",
        session: Session | None = None,
    ) -> dict[str, Any]:
        """Move one record along the confirmation lifecycle and report the new state.

        The only way a promoted row becomes something a person vouched for.  An illegal move is
        refused by the lifecycle with the states that *are* available, so a caller learns the machine
        from the error instead of from the source.
        """
        with self._session(session) as active:
            records = OperationsRepository(active)
            row = records.get_row(table, row_id)
            moved = records.set_status(row, new_status, by=by, reason=reason)
            return {
                "table": type(row).__tablename__,
                "id": row.id,
                "status": moved,
                "by": by or "",
            }

    # -- assets ---------------------------------------------------------------
    @contextmanager
    def assets(self, session: Session | None = None) -> Iterator[AssetRepository]:
        """Yield the rig/vendor repository, inside a transaction this service owns when needed.

        A context manager rather than a returned object because the repository writes: handing back a
        repository holding a session nobody owns is how an asset row silently never gets committed.
        """
        if session is not None:
            yield AssetRepository(session)
            return
        with self.database.session() as own:
            yield AssetRepository(own)
            own.commit()


def combine_promotion_results(
    results: Sequence[PromotionResult], *, versions: int
) -> dict[str, Any]:
    """Fold a batch of promotion results into one reportable summary.

    Kept a free function because the CLI, a future UI and the tests all need the same arithmetic, and
    "what did promoting this folder do" must not have three answers of different shapes.
    """
    kinds = (
        "report",
        "operation",
        "event",
        "npt",
        "problem",
        "program",
        "target",
        "mud_report",
        "mud_measurement",
        "bha_report",
        "bha_component",
        "bit_record",
        "survey_run",
        "survey_station",
        "removed",
    )
    counts = {kind: {"created": 0, "unchanged": 0, "conflict": 0} for kind in kinds}
    skipped: dict[str, int] = {}
    details: list[dict[str, str]] = []
    touched = 0
    outcome_counts = {outcome.value.lower(): 0 for outcome in PromotionOutcome}
    eligible_versions = 0
    ineligible_versions = 0
    for result in results:
        if result.counts:
            touched += 1
        if result.contract_id and result.outcome not in {
            PromotionOutcome.UNSUPPORTED.value,
            PromotionOutcome.MISSING_ARTEFACT.value,
            PromotionOutcome.MISSING_WELL.value,
            PromotionOutcome.MISSING_PROVENANCE.value,
            PromotionOutcome.INVALID_FIELDS.value,
            PromotionOutcome.AMBIGUOUS.value,
            PromotionOutcome.ERROR.value,
        }:
            eligible_versions += 1
        else:
            ineligible_versions += 1
        outcome_counts[result.outcome.lower()] = outcome_counts.get(result.outcome.lower(), 0) + 1
        for kind, values in result.counts.items():
            bucket = counts.setdefault(kind, {"created": 0, "unchanged": 0, "conflict": 0})
            for outcome in ("created", "unchanged", "conflict"):
                bucket[outcome] += int(values.get(outcome, 0))
        for entry in result.skipped:
            reason = str(entry.get("reason") or "UNKNOWN")
            skipped[reason] = skipped.get(reason, 0) + 1
            details.append({**entry, "version_id": result.version_id})
    return {
        "versions": int(versions),
        "versions_with_records": touched,
        "eligibility": {"eligible": eligible_versions, "ineligible": ineligible_versions},
        "outcomes": outcome_counts,
        "counts": counts,
        "totals": {
            outcome: sum(bucket[outcome] for bucket in counts.values())
            for outcome in ("created", "unchanged", "conflict")
        },
        "skipped": skipped,
        "skipped_details": details,
    }
