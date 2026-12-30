"""Application/controller boundary for the optional desktop Review Workbench.

This module contains no Qt imports.  It opens the existing :class:`Workspace`, resolves wells through
``WellRepository``, and delegates every review read to ``DomainReviewService``.  The small
``WellChoice`` value is presentation metadata for a selector, not a second domain read model.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..config.settings import Settings
from ..core.enums import KNOWN_OPERATION_TYPES
from ..core.errors import ValidationError, WorkspaceError
from ..engineering.service import EngineeringService
from ..operations.ddr import DdrAuthoringService
from ..review import (
    DomainReview,
    DomainReviewRequest,
    DomainReviewService,
    ReviewAction,
    ReviewActionRequest,
    ReviewActionResult,
    ReviewActionService,
    ReviewConflict,
    ReviewRecord,
)
from ..review.intake import IntakeItem, IntakePreview, IntakeQueueService, IntakeRegistration
from ..wells.repository import WellRepository
from ..wells.workspace import Workspace


@dataclass(frozen=True)
class WellChoice:
    """The minimum hierarchy context needed to identify a well in a selector."""

    well_id: str
    name: str
    field_name: str = ""
    project_name: str = ""
    company_name: str = ""
    lifecycle_status: str = ""

    @property
    def label(self) -> str:
        hierarchy = " / ".join(
            value for value in (self.company_name, self.project_name, self.field_name) if value
        )
        return f"{self.name} — {hierarchy}" if hierarchy else self.name


@dataclass(frozen=True)
class NptRollupResult:
    """Plain result returned across the UI worker boundary after an explicit NPT execution."""

    calculation_id: str
    created: bool
    method_id: str
    method_version: str
    well_id: str
    value: float | None
    unit: str
    validation: dict[str, Any]
    revision: int
    supersedes_id: str
    created_by: str


class ReviewController:
    """Own workspace lifetime and delegate review reads without embedding domain rules."""

    def __init__(self) -> None:
        self._workspace: Workspace | None = None
        self._settings: Settings | None = None

    @property
    def workspace(self) -> Workspace | None:
        return self._workspace

    @property
    def settings(self) -> Settings | None:
        return self._settings

    def open_workspace(
        self,
        root: str | Path,
        *,
        config_path: str | Path | None = None,
    ) -> dict[str, Any]:
        """Open an existing workspace and expose its existing schema status.

        ``Workspace.database`` is deliberately touched here because that is the repository's existing
        schema/migration gate.  No UI-specific database or settings file is created.
        """
        path = Path(root).expanduser().resolve()
        settings = Settings.load(config_path)
        workspace = Workspace.open(path, settings, create=False)
        try:
            # Existing Workspace semantics perform the authoritative schema check here.
            _ = workspace.database
            info = self.workspace_info(workspace)
        except Exception:
            workspace.close()
            raise

        previous = self._workspace
        self._workspace = workspace
        self._settings = settings
        if previous is not None and previous is not workspace:
            previous.close()
        return info

    @staticmethod
    def workspace_info(workspace: Workspace) -> dict[str, Any]:
        migration = workspace.migration.to_dict() if workspace.migration is not None else None
        return {
            "root": str(workspace.root),
            "name": workspace.config.name,
            "database_path": str(workspace.database_path),
            "schema": migration,
        }

    def list_wells(self) -> list[WellChoice]:
        workspace = self._require_workspace()
        with workspace.database.read_only() as session:
            rows = WellRepository(session).list_wells()
            return [
                WellChoice(
                    well_id=str(row.id),
                    name=str(row.name),
                    field_name=str(row.field.name) if row.field is not None else "",
                    project_name=str(row.project.name) if row.project is not None else "",
                    company_name=(
                        str(row.project.company.name)
                        if row.project is not None and row.project.company is not None
                        else ""
                    ),
                    lifecycle_status=str(row.lifecycle_status or ""),
                )
                for row in rows
            ]

    def module_connections(self, well_id: str = "") -> dict[str, Any]:
        """The cross-module relationship map for one well (Phase 13).

        Each entry names source module, target module, the relation and its status,
        all read from registry rows - nothing is inferred. Used by the Well
        Workspace 'Module connections' panel.
        """
        workspace = self._require_workspace()
        wells = self.list_wells()
        active = self.resolve_well(well_id) if well_id else (wells[0].well_id if wells else "")
        out: dict[str, Any] = {"active_well_id": active, "connections": []}
        if not active:
            return out
        conns: list[dict[str, Any]] = []
        summary = self.dashboard_summary(active)
        ops_view = self.operations_overview(active)
        with workspace.database.read_only() as session:
            from ..engineering.authoring import EngineeringAuthoringService

            eng = EngineeringAuthoringService(session)
            programs = eng.repository.list_programs(
                well_id=active, include_superseded=True, limit=100
            )
            for prog in programs:
                conns.append(
                    {
                        "from": "well",
                        "to": "program",
                        "relation": f"well has program {prog.code or prog.id} rev {prog.revision}",
                        "status": str(prog.status),
                    }
                )
                linked = eng.program_linked_procedures(prog.id)
                for entry in linked.get("linked_procedures", []):
                    conns.append(
                        {
                            "from": "program",
                            "to": "procedure",
                            "relation": f"program rev {prog.revision} <- procedure {entry['code'] or entry['procedure_id'][:12]} rev {entry['revision']}",
                            "status": entry["link_status"],
                        }
                    )
                for entry in linked.get("stale_links", []):
                    conns.append(
                        {
                            "from": "program",
                            "to": "procedure",
                            "relation": f"stale link: procedure {entry['code'] or entry['procedure_id'][:12]} rev {entry['revision']}",
                            "status": entry["link_status"],
                        }
                    )
            for sec in summary.get("sections", []):
                conns.append(
                    {
                        "from": "well",
                        "to": "section",
                        "relation": f"well has section {sec.get('name')}",
                        "status": "AS-DRILLED-OR-PLANNED-AS-STORED",
                    }
                )
        ddr = summary.get("latest_ddr")
        if ddr:
            conns.append(
                {
                    "from": "ddr",
                    "to": "well",
                    "relation": f"latest DDR {ddr.get('report_number')} on well",
                    "status": str(ddr.get("status")),
                }
            )
        for row in ops_view.get("operations", [])[:50]:
            conns.append(
                {
                    "from": "ddr/operations",
                    "to": "well",
                    "relation": f"operation {row.get('operation_type')} ({row.get('label') or row.get('id', '')[:12]})",
                    "status": row.get("record_state") or "—",
                }
            )
        if ops_view.get("npt"):
            conns.append(
                {
                    "from": "npt",
                    "to": "well",
                    "relation": f"{len(ops_view['npt'])} NPT rows",
                    "status": "AS-STORED",
                }
            )
        rollup = ops_view.get("npt_rollup")
        if rollup:
            conns.append(
                {
                    "from": "npt",
                    "to": "calculation",
                    "relation": f"npt.hours_rollup v{rollup['method_version']} = {rollup['value']} {rollup['unit']}",
                    "status": rollup["status"],
                }
            )
        docs = self.documents_overview(active)
        if docs.get("documents"):
            conns.append(
                {
                    "from": "documents",
                    "to": "well",
                    "relation": f"{len(docs['documents'])} registered documents",
                    "status": "REGISTERED",
                }
            )
        out["connections"] = conns
        return out

    def create_demo_workspace(self, root: str) -> dict[str, Any]:
        """Create a clearly-labelled SYNTHETIC demo project for trying the app.

        Two SYNTHETIC wells (one vertical, one deviated with survey stations), hole
        sections, a structure-only 17-section program, a generated linked procedure,
        DRAFT DDRs, NPT, BHA/bit/mud/casing/cement/well-control/HSE records, and a
        persisted minimum-curvature trajectory calculation. Every record is labelled
        synthetic; no real engineering values are supplied beyond internally
        consistent demo geometry.
        """
        from datetime import UTC, datetime, timedelta

        from ..config import Settings
        from ..core.ids import new_id
        from ..wells.workspace import Workspace

        root_path = Path(root)
        root_path.mkdir(parents=True, exist_ok=True)
        config_path = root_path / "settings.toml"
        if not config_path.exists():
            config_path.write_text(
                '[workspace]\nname = "SYNTHETIC DEMO WORKSPACE (not real data)"\n',
                encoding="utf-8",
            )
        settings = Settings.load(config_path)
        ws = Workspace.create(
            root_path / "workspace", settings, name="SYNTHETIC DEMO (not real data)"
        )
        base = datetime(2026, 1, 5, 6, 0, tzinfo=UTC)
        syn = {"synthetic": True, "note": "SYNTHETIC demo record - not real data"}

        with ws.database.unit_of_work() as session:
            from ..database.models import (
                BhaComponent,
                BhaReport,
                BitRecord,
                CasingRun,
                CementJob,
                HseIncident,
                MudReport,
                SurveyRun,
                SurveyStation,
                WellControlEvent,
            )
            from ..engineering.authoring import EngineeringAuthoringService
            from ..engineering.templates import create_from_template
            from ..operations.repository import OperationsRepository
            from ..wells.repository import WellRepository

            repo = WellRepository(session)
            company = repo.get_or_create_company("SYNTHETIC Demo Co", code="SYN-DEMO")
            project = repo.get_or_create_project("SYNTHETIC Demo Project", company=company)
            field = repo.get_or_create_field("SYNTHETIC Demo Field", project=project)

            # -- two synthetic wells: vertical + deviated -----------------------
            well_v = repo.create_well(
                "SYNTHETIC-DEMO-VERT-1",
                project_id=project.id,
                field_id=field.id,
                notes="SYNTHETIC DEMO WELL (vertical) - not real data",
                attributes={**syn},
            )
            well_d = repo.create_well(
                "SYNTHETIC-DEMO-DEV-1",
                project_id=project.id,
                field_id=field.id,
                well_type="directional",
                trajectory_type="build-and-hold",
                notes="SYNTHETIC DEMO WELL (deviated) - not real data",
                attributes={**syn},
            )
            for well, sizes in (
                (
                    well_v,
                    [
                        ("SYNTHETIC 17 1/2 in", 17.5),
                        ("SYNTHETIC 12 1/4 in", 12.25),
                        ("SYNTHETIC 8 1/2 in", 8.5),
                    ],
                ),
                (
                    well_d,
                    [
                        ("SYNTHETIC 17 1/2 in", 17.5),
                        ("SYNTHETIC 12 1/4 in", 12.25),
                        ("SYNTHETIC 8 1/2 in", 8.5),
                    ],
                ),
            ):
                for seq, (name, hole) in enumerate(sizes, start=1):
                    repo.get_or_create_section(
                        well, name, sequence=seq, hole_size_in=hole, attributes={**syn}
                    )

            # -- program + generated linked procedure ---------------------------
            svc = EngineeringAuthoringService(session)
            program = create_from_template(
                svc,
                "program",
                "professional_drilling_program_17",
                content={
                    "title": "SYNTHETIC demo program (not real data)",
                    "code": "SYN-DEMO-DRP",
                    "author": "synthetic-demo",
                    "well_id": well_d.id,
                },
            )
            procedure = svc.generate_procedure_from_program(
                program.id,
                title="SYNTHETIC demo procedure (not real data)",
                code="SYN-DEMO-PROC",
                created_by="synthetic-demo",
            )

            ops_repo = OperationsRepository(session)
            # -- DDR-adjacent operations + NPT ----------------------------------
            for i, (label, _hours) in enumerate(
                (("SYNTHETIC drill 12 1/4 in section", None), ("SYNTHETIC wait on weather", 2.5)),
                start=1,
            ):
                ops_repo.record_operation(
                    well_id=well_d.id,
                    operation_type="DRILLING" if i == 1 else "NPT",
                    label=label,
                    started_at=base + timedelta(hours=2 * i),
                    ended_at=base + timedelta(hours=2 * i + 1),
                    provenance=[{**syn}],
                )
            ops_repo.record_npt(
                well_id=well_d.id,
                category="WEATHER",
                description="SYNTHETIC demo NPT entry - not real data",
                started_at=base + timedelta(hours=4),
                duration_hours=2.5,
                duration_basis="STATED",
                provenance=[{**syn}],
            )

            # -- survey run + stations on the deviated well (consistent geometry)
            run = SurveyRun(
                id=new_id("sur"),
                well_id=well_d.id,
                run_label="SYNTHETIC survey run 1",
                survey_tool="SYNTHETIC MWD",
                survey_date=base.date(),
                station_count=5,
                md_unit="m",
                is_current=True,
                provenance=[{**syn}],
            )
            session.add(run)
            session.flush()
            stations = [
                (0.0, 0.0, 0.0),
                (500.0, 0.0, 0.0),
                (1000.0, 15.0, 90.0),
                (1500.0, 30.0, 90.0),
                (2000.0, 30.0, 90.0),
            ]
            station_rows: list[tuple[str, float, float, float]] = []
            for seq, (md, inc, az) in enumerate(stations, start=1):
                station_id = new_id("stn")
                station_rows.append((station_id, md, inc, az))
                session.add(
                    SurveyStation(
                        id=station_id,
                        survey_run_id=run.id,
                        well_id=well_d.id,
                        sequence=seq,
                        md_value=md,
                        md_unit="m",
                        inclination_value=inc,
                        inclination_unit="deg",
                        azimuth_value=az,
                        azimuth_unit="deg",
                        is_current=True,
                        provenance=[{**syn}],
                    )
                )
            session.flush()

            # -- hardware / fluids / integrity records (synthetic) --------------
            bha = BhaReport(
                id=new_id("bha"),
                well_id=well_d.id,
                bha_number=1,
                report_date=base.date(),
                assembly_description="SYNTHETIC demo BHA - not real data",
                component_count=2,
                is_current=True,
                provenance=[{**syn}],
            )
            session.add(bha)
            session.flush()
            for seq, (ctype, od) in enumerate(
                (("drill_collar", 8.0), ("stabilizer", 12.0)), start=1
            ):
                session.add(
                    BhaComponent(
                        id=new_id("cmp"),
                        bha_report_id=bha.id,
                        well_id=well_d.id,
                        sequence=seq,
                        component_type=ctype,
                        od_value=od,
                        od_unit="in",
                        length_value=9.0,
                        length_unit="m",
                        is_current=True,
                        provenance=[{**syn}],
                    )
                )
            session.add(
                BitRecord(
                    id=new_id("bit"),
                    well_id=well_d.id,
                    bha_report_id=bha.id,
                    bit_number=1,
                    run_number=1,
                    manufacturer="SYNTHETIC",
                    model="DEMO-PDC",
                    bit_type="PDC",
                    iadc_code="S123",
                    size_value=12.25,
                    size_unit="in",
                    is_current=True,
                    provenance=[{**syn}],
                )
            )
            session.add(
                MudReport(
                    id=new_id("mud"),
                    well_id=well_d.id,
                    report_date=base.date(),
                    report_number="SYN-MUD-001",
                    depth_md_value=1000.0,
                    depth_md_unit="m",
                    is_current=True,
                    provenance=[{**syn}],
                )
            )
            casing = CasingRun(
                id=new_id("csg"),
                well_id=well_d.id,
                string_label="SYNTHETIC 13 3/8 in surface",
                string_type="surface",
                size_value=13.375,
                size_unit="in",
                weight_value=68.0,
                weight_unit="lb/ft",
                grade="SYNTHETIC-J55",
                connection="SYNTHETIC-BTC",
                run_date=base.date(),
                is_current=True,
                provenance=[{**syn}],
            )
            session.add(casing)
            session.flush()
            session.add(
                CementJob(
                    id=new_id("cem"),
                    well_id=well_d.id,
                    casing_run_id=casing.id,
                    job_label="SYNTHETIC surface cement job",
                    job_type="primary",
                    job_date=base.date(),
                    lead_slurry="SYNTHETIC lead 1.9 sg",
                    tail_slurry="SYNTHETIC tail 1.9 sg",
                    is_current=True,
                    provenance=[{**syn}],
                )
            )
            session.add(
                WellControlEvent(
                    id=new_id("wc"),
                    well_id=well_d.id,
                    event_label="SYNTHETIC BOP function test",
                    event_type="TEST",
                    description="SYNTHETIC demo well-control record - not real data",
                    occurred_at=base,
                    severity="NONE",
                    is_current=True,
                    provenance=[{**syn}],
                )
            )
            session.add(
                HseIncident(
                    id=new_id("hse"),
                    well_id=well_d.id,
                    incident_reference="SYN-HSE-001",
                    incident_type="OBSERVATION",
                    description="SYNTHETIC demo HSE observation - not real data",
                    occurred_at=base,
                    severity="LOW",
                    is_current=True,
                    provenance=[{**syn}],
                )
            )

        # DDR drafts (own unit of work, after the seed commits)
        from ..operations.ddr import DdrAuthoringService

        ddr = DdrAuthoringService(ws.database)
        for well, num in ((well_v, "SYN-DEMO-001"), (well_d, "SYN-DEMO-002")):
            ddr.create_draft(
                well_id=well.id,
                report_date="2026-01-05",
                report_number=num,
                shift="day",
                summary="SYNTHETIC demo daily report - not real data.",
                activities=[],
                actor="synthetic-demo",
                reason="seed synthetic demo workspace",
            )

        # persisted trajectory calculation on the deviated well's stations
        from ..engineering.service import EngineeringService

        svc2 = EngineeringService.for_workspace(ws)
        svc2.record_trajectory_calculation(
            well_id=well_d.id,
            stations=[
                {
                    "station_id": station_id,
                    "md": md,
                    "md_unit": "m",
                    "inclination_deg": inc,
                    "azimuth_deg": az,
                    "source_reference": f"survey_run:{run.id}",
                }
                for station_id, md, inc, az in station_rows
            ],
            north_reference="grid",
            datum="SYNTHETIC-DATUM",
            survey_run_id=run.id,
            created_by="synthetic-demo",
        )
        return {
            "root": str(root_path),
            "workspace": str(root_path / "workspace"),
            "wells": [well_v.id, well_d.id],
            "well_id": well_d.id,
            "program_id": program.id,
            "procedure_id": procedure.id,
            "survey_run_id": run.id,
            "synthetic": True,
            "label": "SYNTHETIC DEMO WORKSPACE - not real data",
        }

    def export_workspace_summary(self, path: str, well_id: str = "") -> dict[str, Any]:
        """Write a JSON snapshot of the read-only workspace views for one well.

        Contains only registry-backed views (dashboard, operations/NPT, planning,
        engineering modules, calculation gates). Marked as an export, never as a
        verified engineering record.
        """
        import json
        from datetime import UTC, datetime
        from pathlib import Path as _Path

        active = self.resolve_well(well_id) if well_id else ""
        payload = {
            "export_kind": "workspace_summary_export",
            "exported_at": datetime.now(UTC).isoformat(),
            "not_an_engineering_record": True,
            "well_id": active,
            "dashboard": self.dashboard_summary(active),
            "operations": self.operations_overview(active),
            "planning": self.planning_overview(active),
            "engineering_modules": self.engineering_modules_overview(active),
            "calculations": self.calculations_overview(active),
        }
        target = _Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
        return {"path": str(target), "well_id": active, "sections": sorted(payload.keys())}

    def ai_copilot(self, question: str, well_id: str = "") -> dict[str, Any]:
        """Grounded copilot answer: retrieved workspace records as context only.

        The provider is probed first; if it is not reachable the answer is a status,
        never a guess. When it answers, the prompt contains only search hits with
        citations and instructs the model to answer strictly from them, to say when
        the records do not answer, and never to invent engineering values. The
        completion is flagged non-authoritative by contract.
        """
        from ..integrations.ai.contract import ProviderState
        from ..integrations.ai.ollama import OllamaAdapter

        workspace = self._require_workspace()
        wells = self.list_wells()
        active = self.resolve_well(well_id) if well_id else (wells[0].well_id if wells else "")
        question = str(question or "").strip()
        base: dict[str, Any] = {
            "question": question,
            "active_well_id": active,
            "status": "",
            "text": "",
            "citations": [],
            "authoritative": False,
        }
        if not question:
            base["status"] = "EMPTY QUESTION"
            return base
        settings = getattr(workspace, "settings", None)
        ai = getattr(settings, "ai", None) if settings is not None else None
        provider = str(getattr(ai, "provider", "none") or "none").lower() if ai else "none"
        if ai is None or provider == "none":
            base["status"] = "NOT CONFIGURED (ai.provider=none)"
            return base
        adapter = OllamaAdapter(ai)
        status = adapter.probe()
        if status.state is not ProviderState.SUCCESSFUL:
            base["status"] = f"PROVIDER {status.state.value.upper()}"
            base["text"] = str(getattr(status, "reason", "") or "")
            return base
        hits = self.search_workspace(question, active)
        base["citations"] = [r.get("citation") for r in hits.get("results", [])][:10]
        context = "\n".join(
            f"[{r.get('citation')}] {r.get('snippet', '')}" for r in hits.get("results", [])[:10]
        )
        prompt = (
            "You are answering from retrieved workspace records only. Use ONLY the cited "
            "records below. If they do not answer the question, say so explicitly. Never "
            "invent engineering values, formulas, units, thresholds, standards or operational "
            "instructions. Cite the bracketed citation for every claim.\n\n"
            f"RECORDS:\n{context or '(no records retrieved)'}\n\nQUESTION: {question}"
        )
        completion = adapter.complete(prompt)
        base["status"] = f"ANSWERED ({completion.state.value}, model={completion.model})"
        base["text"] = completion.text
        base["authoritative"] = False
        return base

    def documents_overview(self, well_id: str = "") -> dict[str, Any]:
        """Registered documents (and per-well filter) exactly as stored in the registry."""
        from ..documents.repository import DocumentRepository

        workspace = self._require_workspace()
        wells = self.list_wells()
        active = self.resolve_well(well_id) if well_id else (wells[0].well_id if wells else "")
        out: dict[str, Any] = {
            "active_well_id": active,
            "wells": [w.__dict__ for w in wells],
            "documents": [],
            "counts": {},
        }
        with workspace.database.read_only() as session:
            repo = DocumentRepository(session)
            out["counts"] = repo.counts()
            docs = repo.list_documents(well_id=active or None, limit=500)
        out["documents"] = [
            {
                "id": d.id,
                "filename": d.filename,
                "classification": str(getattr(d, "classification", "") or ""),
                "processing_status": str(getattr(d, "processing_status", "") or ""),
                "well_id": d.well_id,
                "sha256": str(getattr(d, "sha256", "") or "")[:16],
            }
            for d in docs
        ]
        return out

    def search_workspace(self, query: str, well_id: str = "") -> dict[str, Any]:
        """Cross-module search via SearchService; results carry their citations."""
        from ..search.service import SearchService

        workspace = self._require_workspace()
        wells = self.list_wells()
        active = self.resolve_well(well_id) if well_id else (wells[0].well_id if wells else "")
        query = str(query or "").strip()
        if not query:
            return {"query": "", "results": [], "total": 0, "mode": "", "fts_used": False}
        service = SearchService.for_workspace(workspace)
        response = service.search(query, well_id=active or None, limit=50)
        return {
            "query": response.query,
            "mode": response.mode,
            "fts_used": response.fts_used,
            "truncated": response.truncated,
            "total": len(response.results),
            "results": [
                {
                    "kind": r.kind,
                    "score": round(float(r.score), 4),
                    "snippet": (r.snippet or r.text or "")[:300],
                    "citation": r.citation,
                    "document_id": r.document_id,
                    "version_id": r.version_id,
                }
                for r in response.results
            ],
        }

    def transition_npt_lifecycle(
        self,
        npt_record_id: str,
        new_status: str,
        *,
        expected_status: str,
        actor: str,
        reason: str,
    ) -> dict[str, Any]:
        from ..operations.service import OperationalService

        return OperationalService.for_workspace(self._require_workspace()).transition_npt_lifecycle(
            npt_record_id,
            new_status,
            expected_status=expected_status,
            actor=actor,
            reason=reason,
        )

    def npt_lifecycle_history(self, npt_record_id: str) -> list[dict[str, Any]]:
        from ..operations.service import OperationalService

        return OperationalService.for_workspace(self._require_workspace()).npt_lifecycle_history(
            npt_record_id
        )

    def calculations_overview(self, well_id: str = "") -> dict[str, Any]:
        """Calculation records for one well with their execution gate.

        The method gate is based on the actual dispatch registry: NPT roll-up and minimum
        curvature are executable; unrelated method IDs remain owner-gated.
        """
        from ..engineering.repository import EngineeringRepository
        from ..engineering.service import APPROVED_CALCULATION_METHODS, NPT_ROLLUP_METHOD_ID
        from ..engineering.trajectory import TRAJECTORY_METHOD_ID

        workspace = self._require_workspace()
        wells = self.list_wells()
        active = self.resolve_well(well_id) if well_id else (wells[0].well_id if wells else "")
        out: dict[str, Any] = {
            "active_well_id": active,
            "wells": [w.__dict__ for w in wells],
            "methods": [],
            "records": [],
        }
        if not active:
            return out
        with workspace.database.read_only() as session:
            calcs = EngineeringRepository(session).calculations_for(well_id=active, limit=500)
        by_method: dict[str, dict[str, Any]] = {}
        for c in calcs:
            mid = str(c.method_id)
            entry = by_method.setdefault(
                mid,
                {
                    "method_id": mid,
                    "versions": set(),
                    "records": 0,
                    "gate": (
                        "EXECUTABLE (V1)" if mid in APPROVED_CALCULATION_METHODS else "OWNER-GATED"
                    ),
                },
            )
            entry["versions"].add(str(c.method_version))
            entry["records"] += 1
            outputs = c.outputs or {}
            out["records"].append(
                {
                    "id": c.id,
                    "method_id": mid,
                    "method_version": str(c.method_version),
                    "status": str(c.status),
                    "outputs": str(outputs)[:200],
                }
            )
        out["methods"] = [
            {
                "method_id": k,
                "versions": sorted(v["versions"]),
                "records": v["records"],
                "gate": v["gate"],
            }
            for k, v in sorted(by_method.items())
        ]
        out["available_methods"] = [NPT_ROLLUP_METHOD_ID, TRAJECTORY_METHOD_ID]
        return out

    def planning_overview(self, well_id: str = "") -> dict[str, Any]:
        """Plan-vs-actual rows plus offset wells (same field) for one well.

        Plan-vs-actual comes from EngineeringRepository.plan_actual_summary (arithmetic
        on stored planned/actual columns, never imputed); offsets are the other wells
        in the same field, read from the well registry. All source-backed.
        """
        from ..engineering.repository import EngineeringRepository
        from ..wells.repository import WellRepository

        workspace = self._require_workspace()
        wells = self.list_wells()
        active = self.resolve_well(well_id) if well_id else (wells[0].well_id if wells else "")
        out: dict[str, Any] = {
            "active_well_id": active,
            "wells": [w.__dict__ for w in wells],
            "plan_actual": [],
            "offsets": [],
        }
        if not active:
            return out
        with workspace.database.read_only() as session:
            repo = EngineeringRepository(session)
            out["plan_actual"] = repo.plan_actual_summary(well_id=active)
            well_repo = WellRepository(session)
            well = well_repo.get_well(active)
            field_id = str(well.field_id) if well is not None and well.field_id else ""
            if field_id:
                for row in well_repo.list_wells():
                    if str(getattr(row, "field_id", "") or "") != field_id:
                        continue
                    if str(row.id) == active:
                        continue
                    sections = (
                        well_repo.list_sections(str(row.id))
                        if hasattr(well_repo, "list_sections")
                        else []
                    )
                    out["offsets"].append(
                        {
                            "well_id": str(row.id),
                            "name": str(row.name),
                            "section_count": len(sections),
                        }
                    )
        return out

    def engineering_modules_overview(self, well_id: str = "") -> dict[str, Any]:
        """Per-well rows for every engineering module, exactly as stored.

        BHA reports/components, bit runs, mud reports, casing runs, cement jobs,
        survey runs/stations, well-control events, HSE incidents and rigs (assets).
        Read-only views over registry rows; nothing here computes or infers values.
        """
        from ..operations.service import OperationalService

        workspace = self._require_workspace()
        wells = self.list_wells()
        active = self.resolve_well(well_id) if well_id else (wells[0].well_id if wells else "")
        ops = OperationalService.for_workspace(workspace)
        out: dict[str, Any] = {"active_well_id": active, "wells": [w.__dict__ for w in wells]}
        if not active:
            for key in (
                "bha_reports",
                "bha_components",
                "bit_records",
                "mud_reports",
                "casing_runs",
                "cement_jobs",
                "survey_runs",
                "survey_stations",
                "well_control_events",
                "hse_incidents",
                "rigs",
            ):
                out[key] = []
            return out

        def _rows(items, fields):
            rows = []
            for item in items:
                row = {}
                for f in fields:
                    value = getattr(item, f, None)
                    row[f] = value.isoformat() if hasattr(value, "isoformat") else value
                rows.append(row)
            return rows

        out["bha_reports"] = _rows(
            ops.list_bha_reports(well_id=active, limit=300),
            ("bha_number", "report_date", "assembly_description", "record_state", "status"),
        )
        out["bha_components"] = _rows(
            ops.list_bha_components(well_id=active, limit=500),
            (
                "sequence",
                "component_type",
                "manufacturer",
                "model",
                "od_text",
                "length_value",
                "length_unit",
            ),
        )
        out["bit_records"] = _rows(
            ops.list_bit_records(well_id=active, limit=300),
            (
                "bit_number",
                "run_number",
                "manufacturer",
                "model",
                "bit_type",
                "iadc_code",
                "size_text",
            ),
        )
        out["mud_reports"] = _rows(
            ops.list_mud_reports(well_id=active, limit=300),
            ("report_number", "report_date", "depth_md_value", "depth_md_unit", "status"),
        )
        out["casing_runs"] = _rows(
            ops.list_casing_runs(well_id=active, limit=300),
            ("string_label", "string_type", "size_text", "weight_text", "grade", "connection"),
        )
        out["cement_jobs"] = _rows(
            ops.list_cement_jobs(well_id=active, limit=300),
            ("job_label", "stage_text", "job_type", "job_date", "lead_slurry", "tail_slurry"),
        )
        out["survey_runs"] = _rows(
            ops.list_survey_runs(well_id=active, limit=300),
            ("run_label", "survey_tool", "survey_date", "station_count", "md_unit"),
        )
        out["survey_stations"] = _rows(
            ops.list_survey_stations(well_id=active, limit=500),
            ("sequence", "md_value", "md_unit", "inclination_value", "azimuth_value", "tvd_value"),
        )
        out["well_control_events"] = _rows(
            ops.list_well_control_events(well_id=active, limit=300),
            ("event_label", "event_type", "occurred_at", "severity", "sidpp_text"),
        )
        out["hse_incidents"] = _rows(
            ops.list_hse_incidents(well_id=active, limit=300),
            ("incident_reference", "incident_type", "occurred_at", "severity", "consequence"),
        )
        with workspace.database.read_only() as session:
            from ..operations.assets import AssetRepository

            out["rigs"] = _rows(
                AssetRepository(session).list_rigs(limit=200),
                ("name", "model", "status", "horsepower"),
            )
        return out

    def operations_overview(self, well_id: str = "") -> dict[str, Any]:
        """Operations, NPT events and the latest npt.hours_rollup for one well.

        All rows are read back from the registry as stored; the only computed number is
        the V1 ``npt.hours_rollup`` calculation record, read from the calculation table
        (never recomputed here). Missing data is ``None``/empty, never invented.
        """
        from ..engineering.repository import EngineeringRepository
        from ..engineering.service import NPT_ROLLUP_METHOD_ID
        from ..operations.service import OperationalService

        workspace = self._require_workspace()
        wells = self.list_wells()
        active = self.resolve_well(well_id) if well_id else (wells[0].well_id if wells else "")
        ops = OperationalService.for_workspace(workspace)
        out: dict[str, Any] = {
            "active_well_id": active,
            "operations": [],
            "npt": [],
            "open_npt": [],
            "awaiting_review_npt": [],
            "npt_lifecycle_counts": {"OPEN": 0, "CLOSED": 0, "UNKNOWN": 0},
            "problems_count": 0,
            "npt_rollup": None,
        }
        if not active:
            return out
        operations = ops.list_operations(well_id=active, limit=500)
        out["operations"] = [
            {
                "id": o.id,
                "operation_type": o.operation_type,
                "label": o.label,
                "started_at": o.started_at.isoformat() if o.started_at else None,
                "ended_at": o.ended_at.isoformat() if o.ended_at else None,
                "report_id": o.report_id,
                "record_state": str(getattr(o, "record_state", "") or ""),
            }
            for o in operations
        ]
        npt = ops.list_npt(well_id=active, limit=500)
        out["npt"] = [
            {
                "id": n.id,
                "category": n.category,
                "description": n.description,
                "started_at": n.started_at.isoformat() if n.started_at else n.started_at_text,
                "duration_hours": n.duration_hours,
                "duration_basis": n.duration_basis,
                "lifecycle_status": str(getattr(n, "lifecycle_status", "UNKNOWN") or "UNKNOWN"),
                "report_id": n.report_id,
                "status": str(getattr(n, "status", "") or ""),
            }
            for n in npt
        ]
        out["open_npt"] = [row for row in out["npt"] if row["lifecycle_status"] == "OPEN"]
        out["awaiting_review_npt"] = [row for row in out["npt"] if row["status"] == "CANDIDATE"]
        for state in ("OPEN", "CLOSED", "UNKNOWN"):
            out["npt_lifecycle_counts"][state] = sum(
                row["lifecycle_status"] == state for row in out["npt"]
            )
        out["problems_count"] = len(ops.list_problems(well_id=active, limit=500))
        with workspace.database.read_only() as session:
            calcs = EngineeringRepository(session).calculations_for(well_id=active, limit=200)
        rollups = [
            c for c in calcs if c.method_id == NPT_ROLLUP_METHOD_ID and str(c.status) == "COMPUTED"
        ]
        if rollups:
            latest = rollups[0]
            outputs = latest.outputs or {}
            prop = outputs.get("npt_hours") or {}
            out["npt_rollup"] = {
                "method_id": latest.method_id,
                "method_version": latest.method_version,
                "value": prop.get("value"),
                "unit": prop.get("unit"),
                "records": (outputs.get("records")),
                "status": str(latest.status),
            }
        return out

    def dashboard_summary(self, well_id: str = "") -> dict[str, Any]:
        """Operational dashboard data for the active workspace.

        Every field is source-backed; missing data is reported as ``None`` (rendered
        as "—"/"unavailable") — the dashboard never invents values.
        """
        from ..engineering.authoring import EngineeringAuthoringService
        from ..engineering.repository import EngineeringRepository
        from ..operations.service import OperationalService
        from ..wells.repository import WellRepository

        workspace = self._require_workspace()
        wells = self.list_wells()
        active = ""
        if well_id:
            active = self.resolve_well(well_id)
        elif wells:
            active = wells[0].well_id
        summary: dict[str, Any] = {
            "workspace_name": workspace.config.name,
            "well_count": len(wells),
            "wells": [w.__dict__ for w in wells],
            "active_well_id": active,
            "latest_ddr": None,
            "open_npt_count": 0,
            "closed_npt_count": 0,
            "unknown_npt_lifecycle_count": 0,
            "awaiting_review_npt_count": 0,
            "sections": [],
            "programs": [],
            "procedures": [],
            "survey_runs": [],
            "intake_pending": 0,
        }
        with workspace.database.read_only() as session:
            repo = WellRepository(session)
            if active:
                well = repo.get_well(active)
                summary["active_well_name"] = str(well.name) if well else ""
                summary["sections"] = [
                    {
                        "name": sec.name,
                        "sequence": sec.sequence,
                        "hole_size_in": sec.hole_size_in,
                        "top": (
                            [sec.top_depth_value, sec.top_depth_unit]
                            if sec.top_depth_value is not None
                            else None
                        ),
                        "bottom": (
                            [sec.bottom_depth_value, sec.bottom_depth_unit]
                            if sec.bottom_depth_value is not None
                            else None
                        ),
                        "casing_program": sec.casing_program,
                    }
                    for sec in repo.list_sections(active)
                ]
            # latest DDR across the workspace (or active well)
            from ..operations.ddr import DdrAuthoringService

            ddr = DdrAuthoringService(workspace.database)
            reports = ddr.list_reports(active, include_history=False) if active else []
            summary["latest_ddr"] = reports[-1] if reports else None
            summary["ddr_count"] = len(reports)
            ops = OperationalService.for_workspace(workspace)
            npts = ops.list_npt(well_id=active, limit=500) if active else []
            summary["open_npt_count"] = sum(
                str(getattr(n, "lifecycle_status", "UNKNOWN") or "UNKNOWN") == "OPEN" for n in npts
            )
            summary["closed_npt_count"] = sum(
                str(getattr(n, "lifecycle_status", "UNKNOWN") or "UNKNOWN") == "CLOSED"
                for n in npts
            )
            summary["unknown_npt_lifecycle_count"] = sum(
                str(getattr(n, "lifecycle_status", "UNKNOWN") or "UNKNOWN") == "UNKNOWN"
                for n in npts
            )
            summary["awaiting_review_npt_count"] = sum(
                str(getattr(n, "status", "") or "") == "CANDIDATE" for n in npts
            )
            summary["npt_events"] = [
                {
                    "id": n.id,
                    "category": n.category,
                    "started_at": str(n.started_at) if n.started_at else None,
                    "duration_hours": n.duration_hours,
                    "lifecycle_status": str(getattr(n, "lifecycle_status", "UNKNOWN") or "UNKNOWN"),
                    "status": n.status,
                }
                for n in npts[:20]
            ]
            # programs / procedures (current revisions)
            eng_repo = EngineeringRepository(session)
            eng = EngineeringAuthoringService(session)
            programs = [
                pr
                for pr in eng_repo.list_programs()
                if active == "" or pr.well_id in (None, "", active)
            ]
            summary["programs"] = [
                {
                    "id": pr.id,
                    "title": pr.title,
                    "revision": pr.revision,
                    "status": pr.status,
                    "well_id": pr.well_id,
                }
                for pr in programs[:20]
            ]
            procedures = eng_repo.list_procedures()
            summary["procedures"] = [
                {
                    "id": pr.id,
                    "title": pr.title,
                    "revision": pr.revision,
                    "status": pr.status,
                    "link": eng.procedure_program_link(pr.id)["link_status"],
                }
                for pr in procedures[:20]
            ]
            # survey runs
            from ..operations.repository import OperationsRepository

            ops_repo = OperationsRepository(session)
            runs = (
                ops_repo.list_survey_runs(well_id=active) if active else ops_repo.list_survey_runs()
            )
            summary["survey_runs"] = [
                {
                    "id": r.id,
                    "well_id": r.well_id,
                    "run_label": getattr(r, "run_label", ""),
                    "survey_date": str(getattr(r, "survey_date", "") or ""),
                    "station_count": getattr(r, "station_count", None),
                    "source_version": getattr(r, "document_version_id", "") or "",
                    "created_at": str(r.created_at),
                }
                for r in runs[:20]
            ]
        return summary

    def resolve_well(self, reference: str) -> str:
        """Resolve an id or name using the existing well repository path."""
        workspace = self._require_workspace()
        wanted = str(reference or "").strip()
        if not wanted:
            raise ValidationError("a well selection is required", hint="choose a well")
        with workspace.database.read_only() as session:
            repository = WellRepository(session)
            row = repository.get_well(wanted) or repository.find_well(wanted)
            if row is not None:
                return str(row.id)
            known = [item.name for item in repository.list_wells(limit=50)]
        raise ValidationError(
            f"no well matches {wanted!r} in this workspace",
            reference=wanted,
            known_wells=known,
        )

    def load_review(
        self,
        well_id: str,
        *,
        lifecycle: str = "current",
        verify_citations: bool = False,
        limit: int = 0,
    ) -> DomainReview:
        """Load exactly one existing DomainReview result."""
        workspace = self._require_workspace()
        request = DomainReviewRequest(
            well_id=str(well_id),
            lifecycle=lifecycle,
            verify_citations=verify_citations,
            limit=limit,
        )
        return DomainReviewService.for_workspace(workspace).review(request)

    def _intake_service(self) -> IntakeQueueService:
        workspace = self._require_workspace()
        return IntakeQueueService(
            workspace.database,
            workspace_root=workspace.root,
            settings=self._settings,
        )

    def intake_items(self, *, status: str = "") -> tuple[IntakeItem, ...]:
        return self._intake_service().list_items(status=status)

    def enqueue_intake(self, paths: list[str | Path], *, actor: str) -> tuple[IntakeItem, ...]:
        return self._intake_service().enqueue(paths, actor=actor)

    def preview_intake(self, item_id: str) -> IntakePreview:
        return self._intake_service().preview(item_id)

    def decide_intake(self, item_id: str, *, decision: str, actor: str, reason: str) -> IntakeItem:
        return self._intake_service().decide(item_id, decision=decision, actor=actor, reason=reason)

    def register_intake(
        self, item_id: str, *, actor: str, reason: str, well_id: str = ""
    ) -> IntakeRegistration:
        return self._intake_service().register(item_id, actor=actor, reason=reason, well_id=well_id)

    @staticmethod
    def ddr_operation_types() -> tuple[str, ...]:
        return tuple(sorted(KNOWN_OPERATION_TYPES))

    def ddr_reports(
        self, well_id: str, *, include_history: bool = True
    ) -> tuple[dict[str, Any], ...]:
        return DdrAuthoringService(self._require_workspace().database).list_reports(
            well_id, include_history=include_history
        )

    def ddr_report(self, report_id: str) -> dict[str, Any]:
        return DdrAuthoringService(self._require_workspace().database).get(report_id)

    def ddr_create_draft(self, **payload: Any) -> dict[str, Any]:
        return DdrAuthoringService(self._require_workspace().database).create_draft(**payload)

    def ddr_save_draft(self, report_id: str, **payload: Any) -> dict[str, Any]:
        return DdrAuthoringService(self._require_workspace().database).save_draft(
            report_id, **payload
        )

    def ddr_submit(self, report_id: str, **payload: Any) -> dict[str, Any]:
        return DdrAuthoringService(self._require_workspace().database).submit(report_id, **payload)

    def ddr_create_revision(self, report_id: str, **payload: Any) -> dict[str, Any]:
        return DdrAuthoringService(self._require_workspace().database).create_revision(
            report_id, **payload
        )

    def decision(self, well_id: str) -> dict[str, Any]:
        """The decision pack for one well as plain values - a read, never a write.

        The pack is built by :class:`~drilling_intelligence.intelligence.decision.DecisionIntelligence`
        through the same service boundary every other controller read uses, so the workbench shows
        exactly what ``drillintel fields decision --json`` prints and nothing of its own.
        """
        workspace = self._require_workspace()
        from ..intelligence.service import IntelligenceService

        return IntelligenceService.for_workspace(workspace).pack(well_id=str(well_id)).to_dict()

    def compare(self, well_ids: Sequence[str]) -> dict[str, Any]:
        """The comparison pack for two or more wells as plain values - a read, never a write.

        The pack is built by
        :class:`~drilling_intelligence.intelligence.comparison.ComparisonIntelligence` through
        the same service boundary every other controller read uses, so the workbench shows
        exactly what ``drillintel fields compare --json`` prints and nothing of its own.
        Two or more wells are required; the refusal is the service's, not the widget's.
        """
        workspace = self._require_workspace()
        from ..intelligence.service import IntelligenceService

        return (
            IntelligenceService.for_workspace(workspace)
            .compare(well_ids=[str(value) for value in well_ids])
            .to_dict()
        )

    def report(
        self,
        *,
        well_ids: Sequence[str] = (),
        anchor: str = "",
        offsets: Sequence[str] = (),
    ) -> dict[str, Any]:
        """The engineering report as plain values. The view does not choose the fold."""
        workspace = self._require_workspace()
        from ..intelligence.service import IntelligenceService

        return (
            IntelligenceService.for_workspace(workspace)
            .report(
                well_ids=[str(value) for value in well_ids],
                anchor=str(anchor or ""),
                offsets=[str(value) for value in offsets],
            )
            .to_dict()
        )

    def audit_report(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Verify citations on an already-built report. Does not recompose the pack."""
        workspace = self._require_workspace()
        from ..reporting.audit import verify_report_citations

        return verify_report_citations(workspace, dict(payload)).to_dict()

    def run_npt_rollup(
        self,
        well_id: str,
        *,
        created_by: str,
        supersedes_id: str = "",
    ) -> NptRollupResult:
        """Execute the registered NPT V1 method through the application-service boundary.

        The controller owns no arithmetic and returns a plain result so a worker never hands an ORM
        object to a widget.  This is the only UI path that executes a calculation; review loading
        remains read-only and never calls it.
        """
        workspace = self._require_workspace()
        actor = str(created_by or "").strip()
        if not actor:
            raise ValidationError(
                "an NPT roll-up needs an explicit actor", hint="enter your name or user id"
            )
        calculation, created = EngineeringService.for_workspace(workspace).record_npt_rollup(
            well_id=str(well_id),
            created_by=actor,
            supersedes_id=str(supersedes_id or ""),
        )
        metric = (calculation.outputs or {}).get("npt_hours") or {}
        return NptRollupResult(
            calculation_id=str(calculation.id),
            created=bool(created),
            method_id=str(calculation.method_id),
            method_version=str(calculation.method_version),
            well_id=str(calculation.well_id or ""),
            value=metric.get("value"),
            unit=str(metric.get("unit") or ""),
            validation=dict(calculation.validation or {}),
            revision=int(calculation.revision or 1),
            supersedes_id=str(calculation.supersedes_id or ""),
            created_by=str(calculation.created_by or ""),
        )

    def available_actions(self, record: ReviewRecord | ReviewConflict) -> tuple[ReviewAction, ...]:
        """Return domain-derived capabilities without opening a write transaction."""
        workspace = self._require_workspace()
        return ReviewActionService.for_workspace(workspace).available_actions(record)

    def execute_action(self, request: ReviewActionRequest | dict[str, Any]) -> ReviewActionResult:
        """Execute one already-confirmed action through the headless action boundary."""
        workspace = self._require_workspace()
        return ReviewActionService.for_workspace(workspace).execute(request)

    def close(self) -> None:
        workspace, self._workspace = self._workspace, None
        self._settings = None
        if workspace is not None:
            workspace.close()

    def _require_workspace(self) -> Workspace:
        if self._workspace is None:
            raise WorkspaceError(
                "no workspace is open",
                hint="open an existing workspace before selecting a well",
            )
        return self._workspace


__all__ = ["NptRollupResult", "ReviewController", "WellChoice"]
