"""``drillintel``: the command-line face of the same services the desktop UI will use.

The CLI exists for three reasons and does nothing outside them:

1.  **Run and verify the core without a GUI.**  Every subcommand calls straight into the same
    :class:`~drilling_intelligence.wells.workspace.Workspace`,
    :class:`~drilling_intelligence.ingestion.pipeline.IngestionPipeline` and
    :class:`~drilling_intelligence.search.service.SearchService` the UI will use.  There is no
    CLI-only logic here and no second implementation of anything: a rule that can only be
    reached from a terminal is a rule nobody tests.
2.  **Operations that must be possible headless.**  Rebuilding a disposable index, checking the
    registry invariants after an interrupted run, or asking "what does the platform hold about
    well A-3" must not require a desktop session.
3.  **Machine-readable output.**  ``--json`` on every command, so a script or a smoke test
    asserts on the same numbers a human reads.

``argparse`` (stdlib) with explicit subcommands and nothing else. Exit codes: ``0`` conclusive
success, ``1`` a domain error or ingestion failure, ``2`` a usage error (argparse's own), and ``3``
a DDR comparison that ran but is malformed or ambiguous. Code 3 still carries the comparison JSON.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import __version__
from ..config.settings import Settings
from ..core.enums import WellLifecycleStatus
from ..core.errors import DrillingIntelligenceError
from ..database.backup import BackupError, create_workspace_backup, restore_workspace_backup
from ..database.integrity import (
    check_current_version_invariants,
    check_extraction_cache,
    check_knowledge_relations,
    check_operational_integrity,
    check_workspace_identity,
)
from ..database.models import Document, DocumentVersion
from ..database.sqlite_health import inspect_sqlite_database
from ..database.workspace_archive import (
    create_workspace_archive,
    restore_workspace_archive,
)
from ..documents.repository import DocumentRepository
from ..engineering.authoring_cli import add_program_procedure_commands
from ..engineering.repository import PLAN_ACTUAL_METRICS
from ..ingestion.pipeline import IngestionPipeline
from ..search.service import SearchService, build_index
from ..wells.repository import WellRepository
from ..wells.workspace import Workspace

__all__ = ["build_parser", "main"]


# --------------------------------------------------------------------------- shared helpers
def _settings_for(args: argparse.Namespace) -> Settings:
    return Settings.load(args.config) if args.config else Settings.load()


def _open_workspace(args: argparse.Namespace, *, create: bool = False) -> Workspace:
    """Open (or initialise) the workspace a command operates on.

    The default is the current folder, which is what makes ``cd`` into a project and asking
    questions about it work without flags - and what makes a mistake loud rather than silent:
    :class:`~drilling_intelligence.wells.workspace.Workspace` refuses a folder without the
    workspace marker.
    """
    root = Path(args.workspace).expanduser() if args.workspace else Path.cwd()
    root = root.resolve()
    if not root.exists():
        if not create:
            raise DrillingIntelligenceError(
                f"workspace path does not exist: {root}",
                hint="create it with `drillintel workspace create <path>`",
            )
        return Workspace.create(root, _settings_for(args))
    workspace = Workspace.open(root, _settings_for(args), create=create)
    workspace.configure_logging()
    return workspace


#: The stdout that was in force when a ``--json`` command started.  ``main`` sets it, ``_emit``
#: writes to it, and nothing else touches it: the CLI is single-threaded by construction, and a
#: test that swaps ``sys.stdout`` keeps receiving the payload because "the stream in force" is
#: exactly the one it swapped in.
_DATA_STREAM: Any = None


def _data_stream(as_json: bool):
    """Where the payload goes: the stdout of the *caller*, not of a chatty parser.

    ``--json`` makes stdout a data channel - one JSON document, nothing else - which means
    third-party noise (PyMuPDF prints a layout-engine suggestion while importing, and other
    parsers will find their own ways to talk) must not land in it.  ``main`` redirects
    ``sys.stdout`` to stderr for the duration of a ``--json`` command, and the payload is
    written to the stream that was there before the redirect.  When nobody redirected anything -
    a library calling ``_emit`` directly - that is simply stdout.
    """
    if as_json and _DATA_STREAM is not None:
        return _DATA_STREAM
    return sys.stdout


def _emit(payload: Any, *, as_json: bool, lines: list[str]) -> None:
    """One result: JSON for machines, aligned text for people.  Same data, two renderings."""
    stream = _data_stream(as_json)
    if as_json:
        print(json.dumps(payload, indent=2, sort_keys=True, default=str), file=stream)
        stream.flush()
        return
    for line in lines:
        print(line)


def _calculation_source_navigation(workspace: Workspace, calculation: Any) -> list[dict[str, Any]]:
    """Project existing calculation provenance into CLI-friendly source navigation.

    This is deliberately a read-only enrichment.  It never opens a source file, invokes an
    executor, or repairs a missing citation; the version/document rows remain authoritative.
    """
    provenance = calculation.provenance if isinstance(calculation.provenance, list) else []
    version_ids = {
        str(entry.get("document_version_id"))
        for entry in provenance
        if isinstance(entry, Mapping) and entry.get("document_version_id")
    }
    document_ids = {
        str(entry.get("document_id"))
        for entry in provenance
        if isinstance(entry, Mapping) and entry.get("document_id")
    }
    if not version_ids and not document_ids:
        return []
    with workspace.database.read_only() as session:
        versions = {
            str(row.id): row
            for row in session.scalars(
                select(DocumentVersion).where(DocumentVersion.id.in_(sorted(version_ids)))
            )
        }
        document_ids.update(str(row.document_id) for row in versions.values())
        documents = {
            str(row.id): row
            for row in session.scalars(
                select(Document).where(Document.id.in_(sorted(document_ids)))
            )
        }
    navigation: list[dict[str, Any]] = []
    for entry in provenance:
        if not isinstance(entry, Mapping):
            continue
        version_id = str(entry.get("document_version_id") or "")
        version = versions.get(version_id)
        document_id = str(entry.get("document_id") or (version.document_id if version else ""))
        document = documents.get(document_id)
        if version is None and not document:
            navigation.append(
                {
                    "document_id": document_id,
                    "document_version_id": version_id,
                    "source_path": "",
                    "source_available": False,
                    "locator": entry.get("locator") or entry.get("source_locator") or "",
                }
            )
            continue
        source_path = (
            (str(version.source_relative_path or "") if version is not None else "")
            or (str(version.source_path) if version is not None else "")
            or (str(document.identity_path) if document is not None else "")
        )
        navigation.append(
            {
                "document_id": document_id,
                "document_version_id": version_id,
                "document_filename": str(document.filename) if document is not None else "",
                "version_number": int(version.version_number) if version is not None else None,
                "is_current": bool(version.is_current) if version is not None else False,
                "source_path": source_path,
                "source_available": bool(source_path),
                "sha256": str(version.sha256) if version is not None else "",
                "locator": entry.get("locator") or entry.get("source_locator") or "",
            }
        )
    return navigation


def _resolve_well_id(workspace: Workspace, ref: str | None) -> str | None:
    """Accept a well id *or* a well name: nobody remembers UUIDs at a terminal.

    An unknown reference is an error that lists the alternatives rather than a filter that
    quietly matches nothing - a silently empty result set is the worst thing a search tool can
    do to a person looking for a document.
    """
    if not ref:
        return None
    with workspace.database.session() as session:
        repository = WellRepository(session)
        well = repository.get_well(ref) or repository.find_well(ref)
        if well is not None:
            return str(well.id)
        known = [item.name for item in repository.list_wells(limit=50)]
    raise DrillingIntelligenceError(
        f"no well matches {ref!r} in this workspace",
        # Two different situations, two different next actions.  The old empty-workspace hint
        # pointed at ``ingest --well``, which is the command the reader had just run: it resolves
        # a well, it does not register one, so the advice was a loop with no way out.
        hint=("known wells: " + ", ".join(known))
        if known
        else f"no wells are registered yet: `drillintel wells create --name {ref}`",
    )


def _record_counts(session: Session) -> dict[str, int]:
    """How many operational and engineering rows exist, which is what ``doctor`` prints.

    One ``COUNT`` per reported number rather than loading rows, because a workspace with forty thousand NPT
    records must still answer this in a second - and because the only honest definition of "empty field" is
    the one that does not depend on how much data the check is willing to read.

    Every authoritative record table has a line here. That is not decoration: ``doctor`` is what a person
    runs to ask "what does this workspace hold", and a domain missing from this list reads as an empty
    domain even when it is full - which is how V7.1 and V7.2 looked here until now.
    """
    from sqlalchemy import func

    from ..database.models import (
        BhaReport,
        BitRecord,
        CasingRun,
        CementJob,
        DdrReport,
        DrillingProgram,
        HseIncident,
        LessonLearned,
        MudReport,
        NptRecord,
        ProblemOccurrence,
        ProgramTarget,
        SurveyRun,
        WellControlEvent,
        WellEvent,
        WellOperation,
        WellSection,
    )

    def count(model: Any, *conditions: Any) -> int:
        statement = select(func.count()).select_from(model)
        for condition in conditions:
            statement = statement.where(condition)
        return int(session.scalar(statement) or 0)

    return {
        "reports": count(DdrReport),
        "operations": count(WellOperation),
        "events": count(WellEvent),
        "npt": count(NptRecord),
        "problems": count(ProblemOccurrence),
        "lessons": count(LessonLearned),
        "lessons_approved": count(LessonLearned, LessonLearned.status == "APPROVED"),
        # The planned half of the record.  ``doctor`` is where a person asks "what does this
        # workspace hold", and a programme and the hole section it plans are rows the platform now
        # writes from real documents - counting only what was drilled reported half the answer.
        "sections": count(WellSection),
        "programs": count(DrillingProgram),
        "programs_current": count(DrillingProgram, DrillingProgram.is_current.is_(True)),
        "targets": count(ProgramTarget),
        # Hardware and geometry (V4/V6), engineering deliverables (V7.1), operational safety (V7.2).
        "mud_reports": count(MudReport),
        "bha_reports": count(BhaReport),
        "bit_records": count(BitRecord),
        "survey_runs": count(SurveyRun),
        "casing_runs": count(CasingRun),
        "cement_jobs": count(CementJob),
        # The two domains this release taught the field aggregate about. Well-control counts are
        # current-only: a superseded reading is history, and printing it as a live event would be the
        # same mistake the aggregate itself refuses to make.
        "well_control_events": count(WellControlEvent, WellControlEvent.is_current.is_(True)),
        "hse_incidents": count(HseIncident, HseIncident.is_current.is_(True)),
        "hse_site_scoped": count(
            HseIncident,
            HseIncident.is_current.is_(True),
            HseIncident.well_id.is_(None),
        ),
    }


def _table(rows: Sequence[Mapping[str, Any]], columns: Sequence[tuple[str, int]]) -> list[str]:
    """A fixed-width rendering of the same dictionaries ``--json`` prints.

    One helper for every list command, so the way an absent value is written ("-") does not differ between
    them: a person comparing two tables should not have to learn two vocabularies for "nobody recorded
    this".
    """
    if not rows:
        return []
    lines = ["  ".join(key.ljust(width) for key, width in columns)]
    for row in rows:
        cells: list[str] = []
        for key, width in columns:
            value = row.get(key)
            if isinstance(value, float):
                rendered = f"{value:g}"
            elif value is None or value == "":
                rendered = "-"
            else:
                rendered = str(value)
            cells.append(rendered[: width - 1].ljust(width))
        lines.append("  ".join(cells).rstrip())
    return lines


def _workspace_row_id(workspace: Workspace) -> str:
    """The registry ``workspace`` row for this folder, created on first use.

    The on-disk workspace - its marker file, folders and SQLite files - and the registry row
    named ``workspace`` are different things, and the row is the scope every document identity is
    keyed on.  Registration happens here rather than only when a well appears, because otherwise
    the first ingest files everything under ``workspace_id IS NULL`` and the moment a well is
    created a second, disconnected set of rows appears for the same files; per-workspace queries
    and "no longer on disk" detection both read through that id and would quietly miss half the
    folder.

    The resolution itself is ``WellRepository.resolve_workspace_id`` - the same call ingestion
    makes - so the CLI and the pipeline cannot disagree about which row owns a folder.  This
    wrapper only adds what the CLI uniquely knows: the configured name and data directory.
    """
    with workspace.database.session() as session:
        repository = WellRepository(session)
        row_id = repository.resolve_workspace_id(
            workspace.root,
            name=workspace.config.name,
            data_dir=str(workspace.data_dir),
            database_path=str(workspace.database_path),
        )
        session.commit()
        return row_id


# --------------------------------------------------------------------------- commands
def command_version(args: argparse.Namespace) -> int:
    _emit(
        {"version": __version__, "python": sys.version.split()[0], "platform": sys.platform},
        as_json=args.json,
        lines=[f"drillintel {__version__} (python {sys.version.split()[0]}, {sys.platform})"],
    )
    return 0


def command_wells(args: argparse.Namespace) -> int:
    """``drillintel wells``: register the well a document is about, and list what is registered.

    Every scoped read in this platform - ``records summary``, ``timeline``, ``records rollup`` -
    starts from a well, and ``ingest --well`` *resolves* one rather than inventing it: a well is a
    durable domain identity, and creating it from a filename or a line of document prose is exactly
    the kind of guess this repository refuses to make (the same reasoning that keeps a section out
    of a DDR).  That left the identity with no production writer at all - it could only be created
    from Python - so an operator working from the terminal could ingest documents and then find the
    whole scoped half of the CLI unreachable.  This is that writer, and nothing more: it delegates
    to :meth:`~drilling_intelligence.wells.repository.WellRepository.create_well`, which owns the
    validation, the lifecycle enum and the identity.
    """
    workspace = _open_workspace(args)
    try:
        with workspace.database.session() as session:
            repository = WellRepository(session)
            if args.action == "list":
                project = repository.get_or_create_project(args.project) if args.project else None
                rows = repository.list_wells(
                    project_id=str(project.id) if project is not None else "",
                    status=args.status or "",
                )
                payload = [
                    {
                        "id": row.id,
                        "name": row.name,
                        "project_id": row.project_id,
                        "field_id": row.field_id,
                        "lifecycle_status": row.lifecycle_status,
                        "well_identifier": row.well_identifier,
                    }
                    for row in rows
                ]
                _emit(
                    {"count": len(payload), "wells": payload},
                    as_json=args.json,
                    lines=[
                        f"{len(payload)} well(s)",
                        *(
                            _table(payload, [("name", 20), ("lifecycle_status", 16), ("id", 40)])
                            or ["no wells registered yet: `drillintel wells create --name <well>`"]
                        ),
                    ],
                )
                return 0

            # -- create ------------------------------------------------------
            # A project is the scope the uniqueness constraint uses
            # (``uq_well_project_name``), so it is resolved first and reused rather than
            # invented per call.  Both stay optional because the column is nullable: a
            # single-well workspace should not have to describe a portfolio.
            project = repository.get_or_create_project(args.project) if args.project else None
            field = (
                repository.get_or_create_field(args.field, project=project) if args.field else None
            )
            existing = repository.find_well(
                args.name, project_id=str(project.id) if project is not None else None
            )
            if existing is not None:
                # Reported, never silently re-created: two wells of one name in one project are
                # refused by the database, and quietly returning the old row would hide the fact
                # that the operator's new details (a field, an identifier) were not applied.
                raise DrillingIntelligenceError(
                    f"a well named {args.name!r} is already registered",
                    hint=f"use it directly: --well {existing.name!r} (id {existing.id})",
                )
            well = repository.create_well(
                args.name,
                project_id=str(project.id) if project is not None else None,
                field_id=str(field.id) if field is not None else None,
                well_identifier=args.identifier or None,
                lifecycle_status=args.status or WellLifecycleStatus.PLANNED,
            )
            session.commit()
            payload = {
                "created": True,
                "id": well.id,
                "name": well.name,
                "project_id": well.project_id,
                "field_id": well.field_id,
                "lifecycle_status": well.lifecycle_status,
                "well_identifier": well.well_identifier,
            }
        _emit(
            payload,
            as_json=args.json,
            lines=[
                f"well {payload['name']} registered",
                f"  id:        {payload['id']}",
                f"  status:    {payload['lifecycle_status']}",
                f"  project:   {payload['project_id'] or '(none)'}",
                f"  field:     {payload['field_id'] or '(none)'}",
                f"next: `drillintel ingest <folder> --well {payload['name']}`",
            ],
        )
        return 0
    finally:
        workspace.close()


def command_config_validate(args: argparse.Namespace) -> int:
    """Validate settings without opening a workspace/database or probing services."""
    settings = Settings.load(args.config) if getattr(args, "config", None) else Settings.load()
    unknown = list(settings.unknown_keys)
    if getattr(args, "strict", False) and unknown:
        from ..core.errors import ConfigurationError

        raise ConfigurationError(
            "configuration contains unknown key(s)",
            problems=[f"unknown configuration key: {key}" for key in unknown],
            config_path=settings.source_path or "(defaults and environment)",
        )
    payload = {
        "ok": True,
        "valid": True,
        "source_path": settings.source_path or "(defaults only)",
        "applied_overrides": list(settings.applied_overrides),
        "unknown_keys": unknown,
        "warnings": [f"unknown key: {key}" for key in unknown],
        "services_probed": False,
        "workspace_opened": False,
        "database_opened": False,
    }
    _emit(
        payload,
        as_json=args.json,
        lines=[
            f"configuration valid: {payload['source_path']}",
            f"overrides: {len(payload['applied_overrides'])}; unknown keys: {len(unknown)}",
            "services and workspace database were not opened or probed",
            *(payload["warnings"]),
        ],
    )
    return 0


def command_mineru_validate(args: argparse.Namespace) -> int:
    """Validate local MinerU CLI readiness, optionally on a bundled synthetic image."""
    from ..integrations.mineru.qualification import validate_local_mineru

    result, exit_code = validate_local_mineru(
        _settings_for(args), run_synthetic_ocr=bool(args.run_synthetic_ocr)
    )
    lines = [
        f"local MinerU runtime: {result['runtime_readiness']['status']}",
        f"OCR fixture: {result['ocr_qualification']['status']}",
        f"model readiness: {result['model_readiness']['status']}",
        str(result["transport_scope"]),
        str(result["ocr_qualification"].get("note") or ""),
    ]
    _emit(result, as_json=args.json, lines=lines)
    return exit_code


def command_workspace_create(args: argparse.Namespace) -> int:
    workspace = Workspace.create(
        args.path,
        _settings_for(args),
        name=args.name or "",
        corpus_dirs=list(args.corpus_dir or []),
    )
    payload = {"created": str(workspace.root), **workspace.summary()}
    _emit(
        payload,
        as_json=args.json,
        lines=[
            f"workspace created at {workspace.root}",
            f"  registry: {workspace.database_path}",
            f"  index:    {workspace.index_database_path}",
            f"  corpora:  {', '.join(workspace.config.corpus_dirs) or '(none)'}",
        ],
    )
    workspace.close()
    return 0


def command_workspace_backup(args: argparse.Namespace) -> int:
    """Snapshot a workspace's system-of-record database without migrating it."""
    workspace = _open_workspace(args)
    try:
        result = create_workspace_backup(workspace, args.output)
        payload = result.to_dict() | {"ok": result.storage_health.get("status") == "healthy"}
        lines = [
            f"database snapshot {'verified' if payload['ok'] else 'preserved but NOT VERIFIED'}: {result.path}",
            "  scope:     database-only; this is NOT a full workspace/source backup",
            f"  workspace: {result.workspace_name}",
            f"  database:  {result.database_bytes} bytes, SHA-256 {result.database_sha256}",
            f"  archive:   SHA-256 {result.archive_sha256}",
            f"  schema:    {result.schema_revision}",
            f"  storage:   {result.storage_health.get('status')}",
            "  included:  workspace.toml and SQLite snapshot",
            "  omitted:   configured corpus/source files and rebuildable search index",
            "  security:  unencrypted archive; protect it as sensitive data",
        ]
        _emit(payload, as_json=args.json, lines=lines)
        return 0 if payload["ok"] else 1
    finally:
        workspace.close()


def command_workspace_restore(args: argparse.Namespace) -> int:
    """Restore a verified snapshot into a new workspace directory."""
    settings = _settings_for(args)
    configured_data_dir = settings.app.data_dir or ".drillintel"
    if Path(configured_data_dir).as_posix() != ".drillintel":
        raise BackupError(
            "restore requires the default relative workspace data directory",
            data_directory=configured_data_dir,
        )
    result = restore_workspace_backup(args.archive, args.destination)
    payload = result.to_dict() | {"ok": result.storage_health.get("status") == "healthy"}
    _emit(
        payload,
        as_json=args.json,
        lines=[
            f"database snapshot restored and verified at {result.path}",
            "  scope:     database-only; source files were not restored",
            f"  workspace: {result.workspace_name}",
            f"  database:  {result.database_bytes} bytes, SHA-256 {result.database_sha256}",
            f"  schema:    {result.schema_revision}",
            "  configured corpus/source files and the rebuildable search index were not included",
        ],
    )
    return 0 if payload["ok"] else 1


def command_workspace_archive(args: argparse.Namespace) -> int:
    """Archive workspace-owned files plus a consistent SQLite snapshot."""
    workspace = _open_workspace(args)
    try:
        result = create_workspace_archive(workspace, args.output)
        payload = result.to_dict() | {"ok": True}
        lines = [
            f"workspace archive created: {result.path}",
            f"  scope:       {result.backup_scope}; workspace-owned regular files",
            f"  workspace:   {result.workspace_name} ({result.workspace_root})",
            f"  entries:     {result.included_files} files, {result.included_directories} directories, {result.included_bytes} bytes",
            f"  database:    schema {result.schema_revision}; SHA-256 {result.database_sha256}",
            f"  archive:     SHA-256 {result.archive_sha256}",
            "  excluded:    rebuildable index, cache/logs, transient and credential files",
            f"  external:    {len(result.unarchived_source_references)} source reference(s) listed but not copied",
            "  security:    unencrypted archive; protect it as sensitive data",
        ]
        for item in result.unarchived_source_references[:20]:
            lines.append(f"    not archived: {item['recorded_path']} ({item['reason']})")
        if len(result.unarchived_source_references) > 20:
            lines.append(
                "    additional source references are recorded in the archive manifest and --json result"
            )
        _emit(payload, as_json=args.json, lines=lines)
        return 0
    finally:
        workspace.close()


def command_workspace_restore_archive(args: argparse.Namespace) -> int:
    """Restore a verified full workspace archive to its recorded root, atomically."""
    settings = _settings_for(args)
    configured_data_dir = settings.app.data_dir or ".drillintel"
    if Path(configured_data_dir).as_posix() != ".drillintel":
        raise BackupError(
            "full workspace archive restore requires the default workspace storage directory (.drillintel)",
            data_directory=configured_data_dir,
        )
    result = restore_workspace_archive(args.archive, args.destination)
    payload = result.to_dict() | {"ok": True}
    lines = [
        f"workspace archive verified and atomically restored: {result.path}",
        f"  scope:       {result.backup_scope}; workspace-owned files",
        f"  workspace:   {result.workspace_name} ({result.workspace_root})",
        f"  restored:    {result.included_files} files, {result.included_directories} directories, {result.included_bytes} bytes",
        f"  database:    schema {result.schema_revision}; SHA-256 {result.database_sha256}",
        f"  archive:     SHA-256 {result.archive_sha256}",
        f"  exclusions:  {len(result.excluded_items)} documented exclusion(s)",
        f"  external:    {len(result.unarchived_source_references)} source reference(s) remain outside the archive",
    ]
    for item in result.unarchived_source_references[:20]:
        lines.append(f"    not restored: {item['recorded_path']} ({item['reason']})")
    if len(result.unarchived_source_references) > 20:
        lines.append(
            "    additional source references are recorded in the archive manifest and --json result"
        )
    _emit(payload, as_json=args.json, lines=lines)
    return 0


def command_ingest(args: argparse.Namespace) -> int:
    workspace = _open_workspace(args)
    try:
        root = Path(args.root).expanduser().resolve()
        if not root.exists():
            raise DrillingIntelligenceError(
                f"nothing to ingest: {root} does not exist",
                hint="pass the folder that holds the documents",
            )
        well_id = _resolve_well_id(workspace, args.well)
        # The same optional seam the UI uses: ingestion works without an index, and with one it
        # also makes what it extracted searchable in the same pass.  `build_index` chooses the
        # in-memory backend if the sidecar cannot be written, so a read-only folder ingests
        # rather than failing.
        pipeline = IngestionPipeline(
            settings=workspace.settings,
            workspace_root=workspace.root,
            database=workspace.database,
            index=build_index(workspace.index_database),
        )
        result = pipeline.run(
            root=root,
            workspace_id=_workspace_row_id(workspace),
            well_id=well_id,
            force=args.force,
            limit=args.limit,
        )
        payload = result.to_dict()
        if not args.full:
            payload.pop("results", None)
        lines = [
            f"scanned {result.files_found} file(s) under {root}",
            f"  registered {result.files_registered}, extracted {result.files_extracted}, from cache {result.from_cache}, failures {result.failures}",
            f"  counts: {', '.join(f'{key}={value}' for key, value in sorted(result.counts.items()))}",
            f"  indexed {result.indexed} version(s) / {result.indexed_chunks} chunk(s); {result.index_removed} obsolete version(s) left the index",
        ]
        if result.removed:
            names = ", ".join(str(item.get("filename", "")) for item in result.removed[:5])
            lines.append(
                f"  no longer on disk: {names}{' …' if len(result.removed) > 5 else ''} (still in the registry)"
            )
        for warning in result.warnings[:20]:
            lines.append(f"  warning: {warning}")
        for problem in result.invariant_problems[:10]:
            lines.append(
                f"  invariant: {problem['problem']} on {problem['table']}({problem['row_id']})"
            )
        failures = result.failures
        if getattr(args, "promote", False):
            # Promotion on request, never by default (ADR-0010).  A file has to be *read* before its
            # tables can become records, which is what ingestion just did - but a version that changed
            # mid-project should not silently rewrite what a person has been confirming.  The scope is
            # the one the user asked to ingest, so `--well A-3 --promote` cannot touch B-11's rows.
            from ..operations.service import OperationalService

            with workspace.database.session() as session:
                summary = OperationalService.for_workspace(workspace).promote_workspace(
                    session=session, well_id=well_id or ""
                )
                session.commit()
            totals = summary.get("totals") or {}
            payload["promotion"] = summary
            lines.append(
                f"  promoted {summary.get('versions', 0)} version(s): "
                f"{totals.get('created', 0)} row(s) new, {totals.get('unchanged', 0)} already there"
                + (f", {totals['conflict']} conflicting" if totals.get("conflict") else "")
            )
            if summary.get("outcomes"):
                lines.append(
                    "  promotion outcomes: "
                    + ", ".join(
                        f"{key} {value}"
                        for key, value in sorted(summary["outcomes"].items())
                        if value
                    )
                )
            skipped = summary.get("skipped") or {}
            if skipped:
                lines.append(
                    "  promotion skipped: "
                    + ", ".join(f"{key} {value}" for key, value in sorted(skipped.items()))
                )
            failures += int(totals.get("conflict", 0))
        _emit(payload, as_json=args.json, lines=lines)
        return 1 if failures else 0
    finally:
        workspace.close()


def command_intake(args: argparse.Namespace) -> int:
    """Queue, inspect, disposition, and explicitly register one locally selected source."""
    from dataclasses import asdict

    from ..review.intake import IntakeQueueService

    workspace = _open_workspace(args)
    try:
        service = IntakeQueueService(
            workspace.database,
            workspace_root=workspace.root,
            settings=workspace.settings,
        )
        if args.action == "add":
            result = service.enqueue(args.paths, actor=args.by)
            payload: Any = {"count": len(result), "items": [asdict(item) for item in result]}
            lines = [
                f"queued or matched {len(result)} file reference(s); source bytes were not copied"
            ]
        elif args.action == "list":
            result = service.list_items(status=args.status or "")
            payload = {"count": len(result), "items": [asdict(item) for item in result]}
            lines = [
                f"{item.status}: {item.filename} · {item.sha256[:12]} · {item.id}"
                for item in result
            ] or ["intake queue is empty"]
        elif args.action == "preview":
            result = service.preview(args.item)
            payload = asdict(result)
            lines = [
                f"{result.item.filename}: {result.classification} · {result.contract_level}",
                f"extractor: {result.extractor}; preview is transient and writes no registry or domain rows",
                result.text_excerpt[:240],
            ]
        elif args.action == "decide":
            result = service.decide(
                args.item, decision=args.decision, actor=args.by, reason=args.reason
            )
            payload = asdict(result)
            lines = [
                f"intake disposition recorded: {result.status}; registration is still explicit"
            ]
        elif args.action == "register":
            well_id = _resolve_well_id(workspace, args.well) if args.well else ""
            result = service.register(args.item, actor=args.by, reason=args.reason, well_id=well_id)
            payload = result.to_dict()
            lines = [
                f"registered {result.item.filename}: document {result.item.document_id}, "
                f"version {result.item.document_version_id}, classification {result.classification}",
                "no promotion was run; use `drillintel records promote` as a separate action",
            ]
        else:
            raise DrillingIntelligenceError(f"unsupported intake action: {args.action}")
        _emit(payload, as_json=args.json, lines=lines)
        return 0
    finally:
        workspace.close()


_DDR_CONTENT_MAX_BYTES = 1_048_576
_DDR_CONTENT_KEYS = frozenset({"report_date", "report_number", "shift", "summary", "activities"})
_DDR_ACTIVITY_KEYS = frozenset({"operation_type", "label", "description", "period_text"})


def _read_ddr_content(path: str, *, require_complete: bool) -> dict[str, Any]:
    """Read one bounded, explicit DDR snapshot; never infer omitted save fields.

    Create accepts optional metadata fields, while save requires the whole mutable snapshot so an
    omitted CLI/JSON field cannot accidentally clear a value the operator did not mean to replace.
    Duplicate JSON keys and unknown properties are rejected rather than resolved by parser order.
    """
    from ..core.errors import ValidationError

    source = Path(path).expanduser()
    try:
        with source.open("rb") as handle:
            raw = handle.read(_DDR_CONTENT_MAX_BYTES + 1)
    except OSError as exc:
        raise ValidationError(
            f"could not read DDR content file {source.name!r}: {type(exc).__name__}"
        ) from exc
    if len(raw) > _DDR_CONTENT_MAX_BYTES:
        raise ValidationError("DDR content file exceeds the 1 MiB input limit", size_bytes=len(raw))
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValidationError("DDR content file must be UTF-8 JSON") from exc

    def object_without_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"duplicate JSON key {key!r}")
            result[key] = value
        return result

    def reject_non_json_constant(value: str) -> None:
        raise ValueError(f"non-JSON numeric constant {value!r}")

    try:
        payload = json.loads(
            text,
            object_pairs_hook=object_without_duplicates,
            parse_constant=reject_non_json_constant,
        )
    except (json.JSONDecodeError, ValueError) as exc:
        detail = exc.msg if isinstance(exc, json.JSONDecodeError) else str(exc)
        raise ValidationError(f"DDR content file is not unambiguous JSON: {detail}") from exc
    if not isinstance(payload, dict):
        raise ValidationError("DDR content JSON must be one object")
    unknown = set(payload) - _DDR_CONTENT_KEYS
    if unknown:
        raise ValidationError("DDR content has unknown field(s)", fields=sorted(unknown))
    required = {"report_date", "report_number", "shift", "summary", "activities"}
    missing = required - set(payload) if require_complete else {"report_date"} - set(payload)
    if missing:
        raise ValidationError("DDR content is missing required field(s)", fields=sorted(missing))

    normalized: dict[str, Any] = {}
    for field in ("report_date", "report_number", "shift", "summary"):
        value = payload.get(field, "")
        if not isinstance(value, str):
            raise ValidationError(f"DDR content field {field!r} must be a string")
        normalized[field] = value
    activities = payload.get("activities", [])
    if not isinstance(activities, list):
        raise ValidationError("DDR content field 'activities' must be a JSON array")
    if len(activities) > 200:
        raise ValidationError("DDR content may contain at most 200 activities")
    parsed_activities: list[dict[str, str]] = []
    for index, activity in enumerate(activities):
        if not isinstance(activity, dict):
            raise ValidationError(f"DDR activity {index + 1} must be a JSON object")
        extra = set(activity) - _DDR_ACTIVITY_KEYS
        missing_activity = {"operation_type", "label"} - set(activity)
        if extra or missing_activity:
            raise ValidationError(
                f"DDR activity {index + 1} has an invalid shape",
                unknown_fields=sorted(extra),
                missing_fields=sorted(missing_activity),
            )
        normalized_activity: dict[str, str] = {}
        for field in _DDR_ACTIVITY_KEYS:
            value = activity.get(field, "")
            if not isinstance(value, str):
                raise ValidationError(f"DDR activity {index + 1} field {field!r} must be a string")
            normalized_activity[field] = value
        parsed_activities.append(normalized_activity)
    normalized["activities"] = parsed_activities
    return normalized


def _ddr_display_lines(record: Mapping[str, Any]) -> list[str]:
    report_id = str(record.get("report_id") or "")
    current = "current" if record.get("is_current") else "historical"
    lines = [
        f"DDR {report_id}: {record.get('report_date_text') or 'undated'} · "
        f"revision {record.get('revision_number')} · {current}",
        f"authoring: {record.get('authoring_state')} · review status: {record.get('status')}",
    ]
    if record.get("report_number"):
        lines.append(f"number: {record['report_number']}")
    if record.get("shift"):
        lines.append(f"shift: {record['shift']}")
    if record.get("summary"):
        lines.append(f"summary: {record['summary']}")
    for activity in record.get("activities") or ():
        lines.append(
            f"activity {activity.get('sequence')}: [{activity.get('operation_type')}] "
            f"{activity.get('label')}"
        )
        if activity.get("period_text"):
            lines.append(f"  period (operator text): {activity['period_text']}")
        if activity.get("description"):
            lines.append(f"  {activity['description']}")
    return lines


def command_ddr(args: argparse.Namespace) -> int:
    """CLI surface for the existing DDR authoring and governed review services."""
    from ..operations.ddr import DdrAuthoringService
    from ..review.actions import ReviewActionRequest, ReviewActionService

    action = args.action
    content: dict[str, Any] | None = None
    if action == "create":
        content = _read_ddr_content(args.content, require_complete=False)
    elif action == "save":
        content = _read_ddr_content(args.content, require_complete=True)

    # Reject malformed/oversized JSON before opening the lazy workspace database; an invalid
    # snapshot must not trigger schema bootstrap or any write-side database initialization.
    workspace = _open_workspace(args)
    try:
        authoring = DdrAuthoringService(workspace.database)
        if action == "create":
            if content is None:
                raise DrillingIntelligenceError("DDR create content was not validated")
            well_id = _resolve_well_id(workspace, args.well)
            record = authoring.create_draft(
                well_id=str(well_id or ""),
                **content,
                actor=args.by,
                reason=args.reason,
            )
            payload: Any = record
            lines = ["DDR draft created; no operational rows exist until explicit submission."]
            lines.extend(_ddr_display_lines(record))
        elif action == "list":
            well_id = _resolve_well_id(workspace, args.well)
            records = authoring.list_reports(str(well_id or ""), include_history=args.history)
            payload = {
                "well_id": well_id,
                "history_included": bool(args.history),
                "count": len(records),
                "reports": list(records),
            }
            lines = [
                f"{record['report_date_text']} · rev {record['revision_number']} · "
                f"{record['authoring_state']} / {record['status']} · {record['report_id']}"
                for record in records
            ] or ["no manually authored DDRs for this well"]
        elif action == "compare":
            from ..operations.ddr_comparison import (
                compare_ddr_revisions,
                ddr_comparison_export_payload,
                redact_ddr_comparison_source_paths,
                render_ddr_comparison_json,
                render_ddr_comparison_markdown,
                write_ddr_comparison_export,
            )

            predecessor = authoring.get(args.predecessor_report_id)
            successor = authoring.get(args.successor_report_id)
            if predecessor["well_id"] != successor["well_id"]:
                raise DrillingIntelligenceError(
                    "DDR revisions belong to different wells; comparison was not run"
                )
            if successor.get("supersedes_report_id") != predecessor.get("report_id"):
                raise DrillingIntelligenceError(
                    "the requested successor does not name the requested predecessor"
                )
            comparison = compare_ddr_revisions(predecessor, successor)
            payload = {"ok": comparison["status"] == "OK", "comparison": comparison}
            export_payload = ddr_comparison_export_payload(predecessor, successor, comparison)
            redact_source_paths = bool(getattr(args, "redact_source_paths", False))
            requested_format = getattr(args, "format", None)
            output_path = getattr(args, "output", None)
            if redact_source_paths and requested_format is None and output_path is None:
                raise DrillingIntelligenceError(
                    "--redact-source-paths requires --format or --output; no export was written"
                )
            if redact_source_paths:
                export_payload = redact_ddr_comparison_source_paths(export_payload)
            lines = [
                "Read-only DDR revision comparison; no review decision or state change was made.",
                f"{predecessor['report_id']} (rev {predecessor['revision_number']}) → "
                f"{successor['report_id']} (rev {successor['revision_number']})",
                f"comparison status: {comparison['status']}; "
                f"conclusive: {str(comparison['conclusive']).lower()}",
                f"activity classifications: {comparison['activities'].get('counts', {})}",
            ]
            overwrite = bool(getattr(args, "overwrite", False))
            if overwrite and output_path is None:
                raise DrillingIntelligenceError(
                    "--overwrite requires --output; no comparison file was written"
                )
            if output_path is not None:
                output_format = requested_format or "json"
                written = write_ddr_comparison_export(
                    export_payload,
                    output_path,
                    output_format=output_format,
                    overwrite=overwrite,
                )
                _emit(
                    {
                        "ok": payload["ok"],
                        "output": str(written),
                        "format": output_format,
                        "read_only": True,
                        "approval_evaluated": False,
                        "source_path_redaction_applied": redact_source_paths,
                    },
                    as_json=args.json,
                    lines=[f"Wrote read-only DDR comparison {output_format} export to {written}"],
                )
            elif requested_format == "json":
                print(render_ddr_comparison_json(export_payload), end="", file=_data_stream(True))
            elif requested_format == "markdown":
                print(
                    render_ddr_comparison_markdown(export_payload), end="", file=_data_stream(False)
                )
            else:
                _emit(payload, as_json=args.json, lines=lines)
            return 0 if comparison["status"] == "OK" else 3
        elif action in {"show", "actions"}:
            record = authoring.get(args.report_id)
            if action == "show":
                payload = record
                lines = _ddr_display_lines(record)
            else:
                review = ReviewActionService.for_workspace(workspace)
                review_record = {
                    "record_type": "ddr_report",
                    "status": record["status"],
                    "current": record["is_current"],
                    "data": {"authoring_state": record["authoring_state"]},
                    "provenance": record["provenance"],
                }
                available = [item.to_dict() for item in review.available_actions(review_record)]
                payload = {
                    "report_id": record["report_id"],
                    "status": record["status"],
                    "authoring_state": record["authoring_state"],
                    "is_current": record["is_current"],
                    "actions": available,
                }
                lines = [
                    f"available review actions for {record['report_id']}: "
                    + (", ".join(item["action_id"] for item in available) or "none")
                ]
        elif action == "save":
            if content is None:
                raise DrillingIntelligenceError("DDR save content was not validated")
            record = authoring.save_draft(
                args.report_id,
                expected_updated_at=args.expected_updated_at,
                **content,
                actor=args.by,
                reason=args.reason,
            )
            payload = record
            lines = [
                "DDR draft saved with optimistic freshness protection.",
                *_ddr_display_lines(record),
            ]
        elif action == "submit":
            record = authoring.submit(
                args.report_id,
                expected_updated_at=args.expected_updated_at,
                actor=args.by,
                reason=args.reason,
            )
            payload = record
            lines = [
                "DDR submitted; resulting operational rows remain CANDIDATE for independent review.",
                *_ddr_display_lines(record),
            ]
        elif action == "revise":
            record = authoring.create_revision(
                args.report_id,
                expected_updated_at=args.expected_updated_at,
                actor=args.by,
                reason=args.reason,
            )
            payload = record
            lines = [
                "new DRAFT revision created; its predecessor remains historical and its review is not inherited.",
                *_ddr_display_lines(record),
            ]
        elif action == "decide":
            well_id = _resolve_well_id(workspace, args.well)
            request = ReviewActionRequest(
                record_type="ddr_report",
                record_id=args.report_id,
                action=args.review_action,
                actor=args.by,
                expected_status=args.expected_status,
                reason=args.reason,
                well_id=str(well_id or ""),
                expected_revision=args.expected_revision,
                expected_current=True,
                expected_scope={"well_id": str(well_id or "")},
                expected_updated_at=args.expected_updated_at,
            )
            result = ReviewActionService.for_workspace(workspace).execute(request)
            record = authoring.get(args.report_id)
            payload = {"action": result.to_dict(), "report": record}
            lines = [
                f"{result.action} recorded: {result.previous_status} → {result.status}; "
                "actor identity is a declared value, not authenticated by this single-user application."
            ]
        else:
            raise DrillingIntelligenceError(f"unsupported DDR action: {action}")
        _emit(payload, as_json=args.json, lines=lines)
        return 0
    finally:
        workspace.close()


def command_search(args: argparse.Namespace) -> int:
    workspace = _open_workspace(args)
    try:
        service = SearchService.for_workspace(workspace)
        if args.rebuild:
            service.rebuild()
        well_id = _resolve_well_id(workspace, args.well)
        response = service.search(
            args.query,
            well_id=well_id,
            document_type=args.type.upper() if args.type else None,
            revision=args.revision,
            date_from=args.since,
            date_to=args.until,
            include_superseded=args.include_superseded,
            limit=args.limit,
            verify=args.verify,
        )
        header = f"{len(response.results)} result(s) for {args.query!r}"
        if response.broadened:
            header += "  [no chunk matched every term; these match any of them]"
        if response.candidate_capped:
            header += (
                "  [candidate cap reached: not every matching row was examined, so absence here"
                " is not proof of absence]"
            )
        if response.results_capped:
            header += "  [result cap reached: more rows matched than were returned]"
        if response.truncated and not (response.candidate_capped or response.results_capped):
            # Only reachable if a backend reports the OR without naming a bound; kept so the
            # sentence can never be silently dropped by an incomplete metadata set.
            header += "  [candidate cap reached: more matched than were scored]"
        lines = [header]
        for number, hit in enumerate(response.results, start=1):
            if hit.source_type == "structured":
                lines.append(
                    f"{number:>3}. {hit.metadata.get('title') or hit.metadata.get('record_id')}  "
                    f"({hit.metadata.get('record_type')}, score {hit.score:.3f})"
                )
                for row in _wrapped(hit.snippet, 96):
                    lines.append(f"     {row}")
                where = hit.locator_ref or "structured record"
                label = f"{hit.metadata.get('record_type', '')}"
                if hit.metadata.get("well_name"):
                    label += f", well {hit.metadata['well_name']}"
                if hit.metadata.get("record_date"):
                    label += f", dated {hit.metadata['record_date'][:10]}"
                lines.append(f"     at {where}   [{label}]")
                continue
            lines.append(
                f"{number:>3}. {hit.metadata['filename']}  ({hit.kind}, score {hit.score:.3f}, revision {hit.version_number})"
            )
            for row in _wrapped(hit.snippet, 96):
                lines.append(f"     {row}")
            where = hit.locator_ref or "document level (no location recorded)"
            label = f"{hit.metadata['document_type']}"
            if hit.metadata["well_name"]:
                label += f", well {hit.metadata['well_name']}"
            if hit.metadata["document_date"]:
                label += f", dated {hit.metadata['document_date'][:10]}"
            lines.append(f"     at {where}   [{label}]")
            if hit.verification:
                state = (
                    "citation verified"
                    if hit.verification.get("ok")
                    else f"citation {hit.verification['status'].lower()}"
                )
                detail = (
                    hit.verification.get("detail") or Path(hit.verification.get("source", "")).name
                )
                lines.append(f"     {state}: {detail}")
        if not response.results:
            lines.append(
                "nothing found; `drillintel index status` shows whether the index is current"
            )
        _emit(response.to_dict(), as_json=args.json, lines=lines)
        return 0
    finally:
        workspace.close()


def command_evidence(args: argparse.Namespace) -> int:
    """``drillintel evidence``: the verified evidence for a set of topics, addressed by content.

    Each topic is answered through retrieval - the search candidates re-read from the authoritative
    database - so what is printed has been verified, not merely located.  The package's identity is
    its content address: the same database state and the same question earn the same address, and
    ``evidence query --expect <identity>`` re-asks the question and reports whether the evidence
    still holds (FRESH) or has moved (STALE, exit 1).
    """
    workspace = _open_workspace(args)
    try:
        from ..evidence.contract import EvidenceQuery
        from ..evidence.service import EvidenceQueryService

        scope = _scope(args, workspace, required=False)
        try:
            query = EvidenceQuery(
                topics=tuple(args.topic),
                well_id=scope.get("well_id", ""),
                field_id=scope.get("field_id", ""),
                project_id=scope.get("project_id", ""),
                source_types=tuple(args.source or ()),
                lifecycle=args.lifecycle,
                limit=args.limit,
                date_from=args.since,
                date_to=args.until,
            )
        except ValueError as exc:
            raise DrillingIntelligenceError(
                str(exc),
                hint="check the topics, scope, --source types, --lifecycle, --limit and date bounds",
            ) from exc
        service = EvidenceQueryService.for_workspace(workspace)
        package = service.query(query)
        if args.expect:
            fresh = package.identity == args.expect
            payload = {
                "expected": args.expect,
                "current": package.identity,
                "fresh": fresh,
                "package": package.to_dict(),
            }
            lines = [
                f"expected  {args.expect}",
                f"current   {package.identity}",
                "fresh: the package still matches the authoritative database"
                if fresh
                else "STALE: the evidence moved - the package no longer matches",
            ]
            _emit(payload, as_json=args.json, lines=lines)
            return 0 if fresh else 1
        payload = package.to_dict()
        lines = [
            f"evidence package {package.identity[:16]}…  "
            f"({package.count} item(s), {len(package.coverage)} topic(s), {package.policy})"
        ]
        for entry in package.coverage:
            # Both notes are honesty about how the answer was obtained, and both can apply at once.
            # Without the second, "260 returned, 0 dropped" reads as a complete answer when the
            # topic actually stopped looking - the JSON already said so; the text output must too.
            notes = ""
            if entry.broadened:
                notes += " [broadened: no record matched every term]"
            if entry.discovery_capped:
                notes += " [capped: discovery stopped before the whole population]"
            lines.append(
                f"  topic {entry.topic!r}: {entry.returned} returned, {entry.dropped} dropped{notes}"
            )
            for reason in entry.drop_reasons:
                lines.append(f"    dropped {reason['identity']}: {reason['reason']}")
        for number, entry in enumerate(package.items, start=1):
            item = entry.item
            state = "" if item.current else " [not current]"
            lines.append(
                f"{number:>3}. {item.title or item.identity}  "
                f"({item.source_type}/{item.record_type}{state}; found by: {', '.join(entry.found_by)})"
            )
            where = item.locator_ref or item.well_name or "structured record"
            label = item.status or "no status recorded"
            lines.append(f"     at {where}   [{label}]")
            for row in _wrapped(item.text, 96)[:2]:
                lines.append(f"     {row}")
        if not package.items:
            lines.append("no verified evidence answered; see the topic coverage above")
        if args.verify:
            from ..evidence.verify import CitationAuditor

            audit = CitationAuditor.for_workspace(workspace).audit(package)
            payload["audit"] = audit.to_dict()
            lines.append("  citations:")
            for check in audit.checks:
                mark = f"{check.citation or '(no file citation)'}"
                note = f"  [{check.check}]" if check.check else ""
                detail = f"  - {check.detail}" if check.detail else ""
                lines.append(f"    {check.status:<13} {mark}{note}{detail}")
            tally = audit.counts
            lines.append(
                f"  {len(audit.checks)} citation check(s): "
                f"{tally['MATCH']} verified, {tally['MISMATCH']} broken, "
                f"{tally['UNREADABLE']} unreadable, {tally['NOT_CHECKABLE']} not checkable"
            )
        _emit(payload, as_json=args.json, lines=lines)
        return 0
    finally:
        workspace.close()


def _wrapped(text: str, width: int) -> list[str]:
    """Snippets are one paragraph of a document: keep them readable, never lose the numbers."""
    out: list[str] = []
    for block in str(text).splitlines() or [""]:
        words, current = block.split(), ""
        for word in words:
            candidate = f"{current} {word}".strip()
            if len(candidate) > width and current:
                out.append(current)
                current = word
            else:
                current = candidate
        out.append(current)
    return out[:6] or [""]


def command_index(args: argparse.Namespace) -> int:
    workspace = _open_workspace(args)
    try:
        service = SearchService.for_workspace(workspace)
        if args.action == "rebuild":
            stats = service.rebuild()
            payload: dict[str, Any] = {"action": "rebuild", "stats": stats}
            lines = [
                f"rebuilt from the registry: {stats['documents']} document(s), {stats['versions']} version(s), {stats['chunks']} chunk(s)"
            ]
            lines.append(f"  written to {workspace.index_database_path}")
            return_code = 0
        elif args.action == "prune":
            removed = service.prune()
            stats = service.stats()
            payload = {"action": "prune", "versions_removed": removed, "stats": stats}
            lines = [
                f"removed {removed} obsolete version(s) from the searchable index",
                f"  now: {stats['documents']} document(s), {stats['chunks']} chunk(s)",
            ]
            return_code = 0
        else:
            stats = service.stats()
            payload = {"action": "status", "stats": stats, "needs_rebuild": service.needs_rebuild()}
            lines = [
                f"index file: {workspace.index_database_path}",
                f"  documents {stats['documents']}, versions {stats['versions']}, chunks {stats['chunks']}",
                f"  schema {stats['schema_version']}, built {stats['built_at'] or '(never rebuilt; maintained incrementally)'}",
                f"  registry revision at build: {stats['registry_revision'] or 'unknown'}",
                f"  fts5: {'available (candidate acceleration only)' if stats['fts_available'] else 'unavailable (scan path; same results)'}",
                f"  drift: {stats['stale_versions']} stale, {stats['orphaned']} orphaned, {stats['missing_versions']} not yet indexed",
                # The structured half of the same question.  A promoted lesson or problem is
                # searchable the moment it is written, so a row the index has not seen yet is
                # invisible to `search` - the document counters above cannot express that, and
                # printing only them reported a clean index over an unsearchable row.
                f"  structured drift: {stats['structured_missing']} not yet indexed, "
                f"{stats['structured_stale']} no longer searchable, "
                f"{stats['structured_orphaned']} orphaned "
                f"(of {stats['structured_records']} indexed)",
                f"  rebuild recommended: {'yes' if service.needs_rebuild() else 'no'}",
            ]
            return_code = 1 if service.needs_rebuild() else 0
        _emit(payload, as_json=args.json, lines=lines)
        return return_code
    finally:
        workspace.close()


def command_doctor(args: argparse.Namespace) -> int:
    """One command that checks SQLite storage before its cross-row structures.

    It is the recovery path after a crash, a hand-edited database or a move between machines:
    the registry's invariants, the cache's uniqueness promise, the knowledge edges and the
    search index are all checked, and each finding names the command that fixes it.
    """
    workspace = _open_workspace(args)
    try:
        # Check an existing file before Workspace.database can invoke Alembic. A damaged SQLite
        # file is evidence to preserve, not a migration target; fail closed without creating,
        # repairing, or rewriting it. A not-yet-created database keeps the historical bootstrap
        # behavior and is checked immediately after its first open below.
        storage_health = inspect_sqlite_database(workspace.database_path)
        if storage_health.status == "not_run":
            # First-open bootstrap is allowed for a genuinely absent database, but it is a
            # separate step from claiming integrity. Materialise the database, then run the
            # physical/FK preflight before any domain or search-index query.
            _ = workspace.database
            storage_health = inspect_sqlite_database(workspace.database_path)
        if storage_health.status != "healthy":
            finding = (
                "SQLite storage integrity/foreign-key check failed; domain checks were not run"
            )
            payload = {
                "version": __version__,
                "python": sys.version.split()[0],
                "workspace": workspace.summary(),
                "storage": storage_health.to_dict(),
                "integrity_problems": [],
                "findings": [finding],
                "checks_not_run": ["schema migrations", "domain integrity", "search index"],
            }
            _emit(
                payload,
                as_json=args.json,
                lines=[
                    f"workspace {workspace.root}",
                    "storage  FAILED",
                    f"  {storage_health.detail or '; '.join(storage_health.integrity_messages)}",
                    "  schema, domain, and index checks were not run to preserve the damaged file",
                ],
            )
            return 1

        with workspace.database.session() as session:
            repository = DocumentRepository(session)
            counts = repository.counts()
            problems = [problem.to_dict() for problem in check_current_version_invariants(session)]
            problems += [problem.to_dict() for problem in check_extraction_cache(session)]
            problems += [problem.to_dict() for problem in check_knowledge_relations(session)]
            # The operational tables are read too.  A promoted row that links a problem on one well to an
            # event on another, or a revision chain with a loop in it, satisfies every constraint in the
            # schema - which is precisely why it needs a checker, and why `doctor` is where a person finds
            # it before quoting the number it produced.
            problems += [problem.to_dict() for problem in check_operational_integrity(session)]
            # Identity first among equals: every other counter on this page is workspace-scoped, so a
            # database holding two workspace populations makes all of them quietly wrong at once.
            problems = [
                problem.to_dict() for problem in check_workspace_identity(session)
            ] + problems
            records = _record_counts(session)
            from ..knowledge.repository import KnowledgeRepository

            knowledge = KnowledgeRepository(session).counts()
            open_conflicts = len(KnowledgeRepository(session).conflicts())
        service = SearchService.for_workspace(workspace)
        stats = service.stats()
        findings: list[str] = [
            f"{item['problem']} on {item['table']}({item['row_id']})" for item in problems
        ]
        if storage_health.status != "healthy":
            findings.append(
                "SQLite storage health could not be qualified: "
                + (storage_health.detail or "; ".join(storage_health.integrity_messages))
            )
        # What the operational tables hold, as its own line.  Deliberately not a *finding*: findings
        # change the exit code, which is how a script decides whether to trust this workspace, and "the
        # field has 5 NPT records" is context rather than something to fix.  "5,000 documents and no
        # operational records" is a workspace nobody has promoted into yet, and telling that apart from an
        # empty field is worth a line of output - but not worth a false alarm.
        notes = [
            "records    "
            + ", ".join(f"{key}={value}" for key, value in sorted(records.items()) if value)
            or "records    nothing promoted yet"
        ]
        if records["lessons"] and not records["lessons_approved"]:
            notes.append(
                f"lessons    {records['lessons']} recorded, none approved: "
                "`drillintel lessons list --unapproved`"
            )
        # Workspace identity, as its own line and deliberately *not* a finding.  A document with no
        # ``workspace_id`` is invisible to every workspace-scoped query, which is worth saying out
        # loud - but the column is nullable by design (``ondelete="SET NULL"``), so an orphan whose
        # workspace row was deleted is a legitimate state and not corruption.  Findings change the
        # exit code, and a doctor that fails on a state the schema permits is a doctor nobody runs.
        # Ingestion resolves identity itself now, so a fresh workspace reports healthy here.
        unscoped = int(counts.get("unscoped_documents") or 0)
        notes.append(
            "identity   "
            + (
                "healthy - every document names its workspace"
                if not unscoped
                else f"{unscoped} document(s) with no workspace id: invisible to every "
                "workspace-scoped query; either orphans of a deleted workspace row or ingested "
                "before identity was resolved at the pipeline"
            )
        )
        if open_conflicts:
            # A workspace where two sources disagree and nobody has decided is not corrupt, but it is
            # not sound either, and `doctor` is what a person runs before trusting an answer.  A
            # disputed engineering value belongs in its findings even though every row is valid.
            findings.append(
                f"{open_conflicts} unresolved knowledge conflict(s): `drillintel knowledge conflicts`"
            )
        if stats.get("stale_versions") or stats.get("orphaned") or stats.get("missing_versions"):
            findings.append(
                "the search index disagrees with the registry: `drillintel index rebuild`"
            )
        if (
            stats.get("structured_missing")
            or stats.get("structured_stale")
            or stats.get("structured_orphaned")
        ):
            # Named separately from the document drift above because the diagnosis differs: these
            # are promoted rows (a lesson, a problem, an NPT record) that the index has not seen,
            # and until it does they are missing from `search` while every document looks healthy.
            findings.append(
                f"{stats['structured_missing']} structured row(s) not yet indexed, "
                f"{stats['structured_stale']} no longer searchable, "
                f"{stats['structured_orphaned']} orphaned: `drillintel index rebuild`"
            )
        if not stats.get("fts_available"):
            findings.append(
                "this SQLite build has no FTS5: search uses the scan path (same answers, more CPU)"
            )
        migration = workspace.migration
        if migration is not None and not migration.up_to_date:
            findings.append(
                f"schema is at {migration.current!r} while head is {migration.head!r} (mode {migration.mode!r}): run `alembic upgrade head`"
            )
        summary = workspace.settings.summary()
        payload = {
            "version": __version__,
            "python": sys.version.split()[0],
            "workspace": workspace.summary(),
            "settings": summary,
            "registry": counts,
            "knowledge": {
                "facts": knowledge.get("facts", 0),
                "open_conflicts": open_conflicts,
                "by_status": knowledge.get("by_status", {}),
            },
            "schema": migration.to_dict() if migration is not None else None,
            "storage": storage_health.to_dict(),
            "index": stats,
            "integrity_problems": problems,
            "operational": records,
            "notes": notes,
            "findings": findings,
        }
        lines = [
            f"drillintel {__version__} (python {sys.version.split()[0]})",
            f"workspace {workspace.root}",
            f"  registry {workspace.database_path}",
            f"  index    {workspace.index_database_path}",
            f"storage  {storage_health.status} - SQLite integrity check, "
            f"{storage_health.foreign_key_violation_count} foreign-key violation(s)",
            f"schema {migration.current or '(none)'} at head {migration.head or '(unknown)'} - {migration.mode if migration else 'not opened'}",
            f"config  {workspace.settings.summary()['source_path']}",
            # Configuration is not availability.  ``doctor`` does not probe.  The note says so,
            # including when an adapter exists, so a configured model is not reported as reachable.
            f"ai      {summary['ai']['provider']} / model {summary['ai']['model'] or '(none)'}, "
            f"required={summary['ai']['require_ai']} - {summary['ai'].get('note', 'not probed')}",
            f"registry {counts['documents']} document(s), {counts['versions']} version(s), {counts['extractions']} artefact(s)",
            f"search   {stats['documents']} document(s), {stats['chunks']} chunk(s), fts5={'yes' if stats['fts_available'] else 'no'}",
            f"types    {', '.join(f'{key}={value}' for key, value in sorted(counts['by_classification'].items())) or 'nothing registered yet'}",
            f"knowledge {knowledge.get('facts', 0)} fact(s), {open_conflicts} unresolved conflict(s)",
            *notes,
            "findings " + ("none" if not findings else ""),
        ]
        lines.extend(f"  - {item}" for item in findings)
        _emit(payload, as_json=args.json, lines=lines)
        return 1 if findings else 0
    finally:
        workspace.close()


def command_ai_status(args: argparse.Namespace) -> int:
    """Probe the configured provider. ``drillintel ai status`` does not write a record.

    ``provider = none`` and a disabled capability probe send no request. A successful
    probe means the configured model is listed. It does not mean the model may write
    an engineering record, a citation, or a promoted row.
    """
    workspace = _open_workspace(args)
    try:
        from ..integrations.ai.ollama import probe_provider

        status = probe_provider(workspace.settings.ai)
        payload = status.to_dict()
        identity = status.identity
        lines = [
            f"ai {identity.provider} state {status.state.value}",
            f"  endpoint {identity.endpoint or '(none)'}",
            f"  model {identity.model or '(none)'} present={status.model_present}",
            f"  available {status.available}",
            f"  {status.reason}",
            "  output is not an engineering record",
        ]
        _emit(payload, as_json=args.json, lines=lines)
        if status.available:
            return 0
        if (
            status.state.value in {"unconfigured", "not_probed"}
            and not workspace.settings.ai.require_ai
        ):
            return 0
        return 1
    finally:
        workspace.close()


def command_knowledge(args: argparse.Namespace) -> int:
    """Ask what the platform *knows*, rebuild that knowledge, or settle an argument about it.

    ``status``, ``rebuild``, ``conflicts``, ``facts`` and ``resolve`` map one-to-one onto
    :class:`~drilling_intelligence.knowledge.service.KnowledgeExtractionService`; there is no
    command-line-only behaviour, and every number printed here is the number the database holds.
    """
    workspace = _open_workspace(args)
    try:
        from ..knowledge.service import KnowledgeExtractionService

        service = KnowledgeExtractionService.for_workspace(workspace)
        if args.action == "rebuild":
            try:
                well_id = _resolve_well_id(workspace, args.well)
            except DrillingIntelligenceError as exc:
                # Naming a well that is not there is a mistake in the command line, not something
                # wrong with the workspace, so it gets the usage exit code ``argparse`` uses rather
                # than the generic failure one.  The message still lists what does exist.
                print(f"error: {exc}", file=sys.stderr)
                if exc.hint:
                    print(f"hint: {exc.hint}", file=sys.stderr)
                return 2
            if args.dry_run:
                payload = service.plan_rebuild(
                    workspace_id=_workspace_row_id(workspace),
                    well_id=well_id,
                    workspace_label=str(workspace.root),
                    well_label=args.well or "",
                )
                plan = payload["plan"]
                facts = plan["facts"]
                repair = payload["semantic_repair"]
                conflicts = payload["conflicts"]
                recovery = payload["recovery"]
                index = payload["index"]
                lines = [
                    "knowledge rebuild dry-run - nothing below was written",
                    "scope",
                    f"  workspace {payload['scope']['workspace'] or '(all)'}",
                    f"  well      {payload['scope']['well'] or '(all)'}",
                    "plan",
                    f"  versions  {plan['versions']} ({plan['documents']} document(s))",
                    f"  facts     create {facts['create']}, update {facts['update']}, "
                    f"unchanged {facts['unchanged']}, remove {facts['remove']}",
                    f"  relations {plan['relations']}, fields skipped {plan['skipped_fields']}",
                    "semantic repair",
                    f"  deterministic {repair['deterministic']}, "
                    f"requires context {repair['requires_context']}, "
                    f"requires source re-extraction {repair['requires_source_reextraction']}, "
                    f"no change {repair['no_change']} (of {repair['scanned']} stored field(s))",
                    "conflicts",
                    f"  before {conflicts['before']}, predicted {conflicts['predicted']}",
                ]
                if conflicts["ambiguous_predicted"]:
                    lines.append(
                        f"  ambiguous within one source: {conflicts['ambiguous_predicted']} "
                        "(extraction decides those, not a rebuild)"
                    )
                lines.extend(
                    [
                        "index",
                        f"  {index['state']}" + (f": {index['action']}" if index["action"] else ""),
                        "  a knowledge rebuild refreshes "
                        f"{index['refreshed_by_knowledge_rebuild']}; structured rows: "
                        f"{'yes' if index['structured_rows_refreshed'] else 'no'}",
                        f"manual facts  preserved: "
                        f"{'yes' if payload['manual_facts']['preserved'] else 'NO'} "
                        f"({payload['manual_facts']['count']})",
                        f"recovery state  {recovery['state']}",
                    ]
                )
                lines.extend(f"  because {reason}" for reason in recovery["explanation"])
                if recovery["recommended"]:
                    lines.append("recommended, in order")
                    lines.extend(
                        f"  {step['step']}. {step['command']}  - {step['reason']}"
                        for step in recovery["recommended"]
                    )
                if recovery["not_performed"]:
                    lines.append("not performed automatically")
                    lines.extend(
                        f"  - {item['item']}: {item['reason']} ({item['command']})"
                        for item in recovery["not_performed"]
                    )
                for warning in payload["warnings"][:10]:
                    lines.append(f"  warning: {warning}")
                lines.append("mutations  none - dry-run")
                lines.append(f"result     {payload['result']}")
                _emit(payload, as_json=args.json, lines=lines)
                # A dry run that predicts two genuine engineering conflicts is a successful dry
                # run.  Only a workspace whose registry is actually broken fails here, and it gets
                # its own code because the remedy is not "run it anyway".
                return 3 if recovery["corrupt"] else 0
            payload = service.rebuild(
                workspace_id=_workspace_row_id(workspace),
                well_id=well_id,
            )
            facts = payload["facts"]
            lines = [
                f"re-derived knowledge for {payload['versions']} version(s) from the stored artefacts",
                f"  facts created {facts['created']}, updated {facts['updated']}, unchanged {facts['unchanged']}",
                f"  relations written {payload['relations']}, fields skipped {payload['skipped_fields']}",
                f"  derived rows removed first: {payload['removed']} (manual notes are kept)",
                f"  conflicts open afterwards: {payload['conflicts']['conflicts']}",
            ]
            # A key where one source states several values is not a conflict - ``detect_conflicts``
            # counts it separately on purpose, because the knowledge layer cannot adjudicate what a
            # table meant.  It was counted and then never printed, so the reader of a terminal saw
            # "conflicts: 2" and had no way to learn that six more keys are internally ambiguous.
            # The fix belongs to the extraction, which is exactly why the number has to be visible.
            ambiguous = int(payload["conflicts"].get("ambiguous_within_source") or 0)
            if ambiguous:
                lines.append(
                    f"  ambiguous within one source: {ambiguous} "
                    "(one file stating several values for one property; --json lists them)"
                )
            for warning in payload["warnings"][:10]:
                lines.append(f"  warning: {warning}")
            return_code = 0
        elif args.action == "conflicts":
            well_id = _resolve_well_id(workspace, args.well) or ""
            payload = service.conflicts(well_id=well_id, status=args.status, limit=args.limit)
            lines = [f"{payload['count']} conflict(s) with status {payload['status_filter']}"]
            for entry in payload["conflicts"]:
                lines.append(
                    f"  {entry['id']}  {entry['property']} [{entry['record_state']}] in {entry['compare_unit'] or 'no unit'}"
                )
                if entry.get("note"):
                    lines.append(f"    {entry['note']}")
                for candidate in entry["candidates"]:
                    stated = (
                        candidate.get("text")
                        or f"{candidate.get('value') if candidate.get('value') is not None else '?'} {candidate.get('unit') or ''}".strip()
                    )
                    preferred = (
                        " <- ranked first by authority, then date"
                        if candidate.get("authority_rank") == 0
                        else ""
                    )
                    lines.append(
                        f"      {stated}  ({candidate['item_id']})"
                        f" [{candidate.get('source') or 'unknown source'}, rev {candidate.get('revision') or '?'}, {candidate.get('document_date') or 'undated'}, {candidate.get('authority_tier') or 'no tier'}]"
                    )
                    lines.append(
                        f"        at {candidate.get('locator_ref') or 'no location recorded'}{preferred}"
                    )
                lines.append(
                    '    settle it: drillintel knowledge resolve {} --choose <item id above> --note "why"'.format(
                        entry["id"]
                    )
                )
            if not payload["conflicts"]:
                lines.append("  nothing is currently disputed")
            return_code = 0
        elif args.action == "resolve":
            payload = service.resolve(
                args.conflict_id,
                chosen_item_id=args.choose,
                note=args.note or "",
                by=args.by or "",
            )
            recheck = payload["recheck"]
            lines = [
                f"conflict {payload['conflict_id']} is {payload['status']}: kept {payload['chosen_item_id']}",
                f"  re-checked the key: {recheck['conflicts']} conflict(s), {recheck['cleared']} cleared, {recheck['items_marked']} still marked",
            ]
            if payload["resolution"].get("note"):
                lines.append(f"  note: {payload['resolution']['note']}")
            return_code = 0
        elif args.action == "facts":
            payload = service.facts(
                well=args.well or "",
                entity=args.entity or "",
                document_id=args.document_id or "",
                predicate=args.predicate or "",
                limit=args.limit,
                include_superseded=args.include_superseded,
            )
            lines = [f"{payload['count']} fact(s) for {payload['scope']}"]
            for entry in payload["facts"]:
                rendered = f"{entry['original_value']} {entry.get('original_unit') or ''}".strip()
                normalised = entry.get("normalized_value")
                # The normalised value is worth printing when it *adds* something - a unit
                # conversion, or a number parsed out of wording the source wrote by hand - and is
                # noise when it merely repeats what was already on the page.
                detail = ""
                if normalised not in (None, ""):
                    converted = f"{normalised} {entry.get('normalized_unit') or ''}".strip()
                    if converted != rendered.replace(",", ""):
                        detail = f"  (as measured: {converted})"
                flag = "" if entry.get("status") == "ACTIVE" else f" [{entry.get('status')}]"
                lines.append(f"  {entry['predicate']} = {rendered}{detail}{flag}")
                lines.append(f"    source: {entry['citation']}")
            if not payload["facts"]:
                lines.append(
                    "  nothing derived yet; run `drillintel knowledge rebuild` after ingesting"
                )
            return_code = 0
        else:
            payload = service.status(workspace_id=_workspace_row_id(workspace))

            def tally(key: str) -> str:
                entries = payload.get(key) or {}
                return (
                    ", ".join(f"{name} {count}" for name, count in sorted(entries.items()))
                    or "none"
                )

            lines = [
                f"knowledge items: {payload.get('facts', 0)} by origin: {tally('by_origin')} (by value type: {tally('by_value_type')})",
                f"by status: {', '.join(f'{key} {value}' for key, value in sorted((payload.get('by_status') or {}).items())) or 'none'}",
                f"by subject: {', '.join(f'{key} {value}' for key, value in sorted((payload.get('by_entity_type') or {}).items())) or 'none'}",
                f"relations {payload.get('relations', 0)}, open conflicts {payload.get('open_conflicts', 0)}",
                f"registry vs knowledge: {payload.get('versions_without_knowledge', 0)} of {payload.get('versions_with_artefacts', 0)} current version(s) have no facts, {payload.get('detached_facts', 0)} fact(s) citing a superseded version",
            ]
            index = payload.get("index") or {}
            if index:
                lines.append(
                    "search index: "
                    + (
                        f"{index.get('knowledge_chunks', 0)} fact chunk(s) of {index.get('chunks', 0)}"
                        if "error" not in index
                        else f"unavailable ({index['error']})"
                    )
                )
            stale = bool(payload.get("needs_rebuild"))
            lines.append(
                f"rebuild recommended: {'yes - drillintel knowledge rebuild' if stale else 'no'}"
            )
            return_code = 1 if stale else 0
        _emit(payload, as_json=args.json, lines=lines)
        return return_code
    finally:
        workspace.close()


# --------------------------------------------------------------------------- scope
def _scope(
    args: argparse.Namespace,
    workspace: Workspace,
    *,
    allow_well: bool = True,
    required: bool = True,
    session: Any = None,
) -> dict[str, str]:
    """Resolve ``--well``/``--field``/``--project`` into ids, or explain why none of them matched.

    A name is accepted as well as an id, because a person at a terminal has the name in their head and a
    script has the id.  An unknown reference is an error that lists the alternatives rather than a filter
    that quietly matches nothing - the same rule :func:`_resolve_well_id` applies to documents.
    """
    from ..database.models import Project

    scope: dict[str, str] = {}
    if allow_well and getattr(args, "well", None):
        scope["well_id"] = _resolve_well_id(workspace, args.well) or ""
    if getattr(args, "field", None):
        from ..intelligence.service import IntelligenceService

        if session is not None:
            scope["field_id"] = IntelligenceService.for_workspace(workspace).resolve_field(
                args.field, session=session
            )
        else:
            with workspace.database.session() as own:
                scope["field_id"] = IntelligenceService.for_workspace(workspace).resolve_field(
                    args.field, session=own
                )
    if getattr(args, "project", None):
        wanted = str(args.project)
        with workspace.database.session() as own:
            row = own.get(Project, wanted) or own.scalar(
                select(Project).where(Project.name == wanted)
            )
            if row is None:
                known = [item.name for item in own.execute(select(Project)).scalars()]
                raise DrillingIntelligenceError(
                    f"no project matches {wanted!r}",
                    hint=("known projects: " + ", ".join(known))
                    if known
                    else "none registered yet",
                )
            scope["project_id"] = str(row.id)
    for key in list(scope):
        if not scope[key]:
            del scope[key]
    if not scope and required:
        raise DrillingIntelligenceError(
            "this command needs a scope",
            hint="pass --well, --field or --project (a name works as well as an id)",
        )
    return scope


def _picked(row: Any, keys: Sequence[tuple[str, int]] = ()) -> dict[str, Any]:
    """The named columns of a stored row - the projection a text table needs, and nothing more.

    No keys means the whole record: a command that prints one row in full (``patterns confirm``) should
    not have to repeat every column name to say "everything".
    """
    from ..database.serialize import record_to_dict

    full = record_to_dict(row)
    return {key: full.get(key) for key, _width in keys} if keys else dict(full)


# --------------------------------------------------------------------------- domain commands


def _records_review(args: argparse.Namespace, workspace: Workspace) -> int:
    """The ``records review`` action."""
    from ..review import DomainReviewRequest, DomainReviewService

    scope = _scope(args, workspace, required=True)
    well_id = str(scope.get("well_id") or "")
    if not well_id:
        raise DrillingIntelligenceError(
            "a domain review is about one well",
            hint="pass --well (a name works as well as an id)",
        )
    review = DomainReviewService.for_workspace(workspace).review(
        DomainReviewRequest(
            well_id=well_id,
            lifecycle=args.lifecycle,
            verify_citations=bool(args.verify_citations),
            limit=args.limit,
        )
    )
    payload = review.to_dict()
    audit = payload.get("citation_audit") or {}
    _emit(
        payload,
        as_json=args.json,
        lines=[
            f"well: {review.subject['well'].get('name', well_id)} ({well_id})",
            f"records: {review.record_count}, sections: {len(review.sections)}, "
            f"conflicts: {len(review.conflicts)}",
            "observations: "
            + ", ".join(
                f"{key} {value}"
                for key, value in sorted(review.observations.items())
                if key
                in {
                    "candidate_records",
                    "pending_review_records",
                    "explicitly_reviewed_records",
                    "records_without_recorded_provenance",
                    "open_conflicts",
                }
            ),
            (
                "citation audit: "
                + ", ".join(
                    f"{key} {value}" for key, value in sorted((audit.get("counts") or {}).items())
                )
                if audit
                else "citation audit: not run (use --verify-citations to re-read source files)"
            ),
            "search sidecar: not used; records came from authoritative scope reads",
        ],
    )
    return 0


def _records_promote(args: argparse.Namespace, workspace: Workspace) -> int:
    """The ``records promote`` action."""
    from ..operations.service import OperationalService

    scope = _scope(args, workspace, required=False)
    service = OperationalService.for_workspace(workspace)
    if args.document:
        outcome = service.promote(document_id=args.document, version_id=args.version or "")
        payload = outcome.to_dict()
        _emit(
            payload,
            as_json=args.json,
            lines=[
                f"promotion outcome: {payload.get('outcome', 'UNKNOWN')} "
                f"({'eligible' if payload.get('eligible') else 'not eligible'})",
                f"promoted {args.document}: "
                + ", ".join(
                    f"{key} {value}" for key, value in sorted((payload.get("counts") or {}).items())
                ),
                "skipped: "
                + (
                    ", ".join(
                        f"{key} {value}"
                        for key, value in sorted((payload.get("skipped") or {}).items())
                    )
                    or "nothing"
                ),
            ],
        )
        return 1 if (payload.get("totals") or {}).get("conflict") else 0
    with workspace.database.session() as session:
        summary = service.promote_workspace(
            session=session,
            include_unsupported=bool(getattr(args, "include_unsupported", False)),
            **scope,
        )
        session.commit()
    totals = summary.get("totals") or {}
    _emit(
        summary,
        as_json=args.json,
        lines=[
            "scope: "
            + (", ".join(f"{key}={value}" for key, value in sorted(scope.items())) or "all"),
            # Said out loud because "0 new, 0 already there" has two readings - everything was
            # already promoted, or this scope holds no report-shaped version at all - and only one
            # of them is a job that is done.
            f"{summary.get('versions', 0)} version(s) visited in scope"
            + (
                f" ({summary.get('versions_with_records', 0)} with records to write)"
                if summary.get("versions")
                else ""
            ),
            "rows written: "
            f"{totals.get('created', 0)} new, {totals.get('unchanged', 0)} already there, "
            f"{totals.get('conflict', 0)} conflicting",
            "version outcomes: "
            + (
                ", ".join(
                    f"{key} {value}"
                    for key, value in sorted((summary.get("outcomes") or {}).items())
                    if value
                )
                or "none"
            ),
            "eligibility: "
            + ", ".join(
                f"{key} {value}"
                for key, value in sorted((summary.get("eligibility") or {}).items())
            ),
            ", ".join(
                f"{key} {value['created']} new/{value['unchanged']} unchanged"
                for key, value in sorted((summary.get("counts") or {}).items())
            ),
            "skipped: "
            + (
                ", ".join(
                    f"{key} {value}"
                    for key, value in sorted((summary.get("skipped") or {}).items())
                )
                or "nothing"
            ),
            "a conflict is reported, never resolved by force: `drillintel knowledge conflicts`",
        ],
    )
    return 1 if totals.get("conflict") else 0


def _records_rollup(args: argparse.Namespace, workspace: Workspace) -> int:
    """The ``records rollup`` action."""
    # The production path for engineering calculations: promoted rows in, one cited record out.
    # It computes nothing the database does not already state - the total is addition over
    # `npt_record.duration_hours` - and it never decides that an existing record is obsolete,
    # which is why --supersedes is a flag a person passes rather than something inferred here.
    from ..engineering.service import EngineeringService

    scope = _scope(args, workspace, required=True)
    well_id = str(scope.get("well_id") or "")
    if not well_id:
        # A field or a project is a scope, but it is not a subject: a lost-time total belongs
        # to one well, and rolling several into one number would file it under a subject key
        # that does not describe it.
        raise DrillingIntelligenceError(
            "a lost-time roll-up is about one well",
            hint="pass --well (a name works as well as an id)",
        )
    service = EngineeringService.for_workspace(workspace)
    calculation, created = service.record_npt_rollup(
        well_id=well_id,
        supersedes_id=str(getattr(args, "supersedes", "") or ""),
        created_by=str(getattr(args, "by", "") or "cli"),
    )
    total = (calculation.outputs or {}).get("npt_hours") or {}
    validation = calculation.validation or {}
    payload = {
        "calculation_id": calculation.id,
        "created": created,
        "method_id": calculation.method_id,
        "method_version": calculation.method_version,
        "calculation_type": calculation.calculation_type,
        "origin": calculation.origin,
        "status": calculation.status,
        "well_id": calculation.well_id,
        "scope": {
            "well_id": calculation.well_id,
            "section_id": calculation.section_id,
            "project_id": calculation.project_id,
            "source_id": calculation.source_id,
        },
        "subject": service.npt_rollup_subject(calculation.well_id),
        "value": total.get("value"),
        "unit": total.get("unit"),
        "records_summed": validation.get("records_summed"),
        "records_without_duration": validation.get("records_without_duration"),
        "records_without_evidence": validation.get("records_without_evidence"),
        "validation": validation,
        "inputs": calculation.inputs,
        "outputs": calculation.outputs,
        "assumptions": calculation.assumptions,
        "uncertainty": calculation.uncertainty,
        "confidence": calculation.confidence,
        "created_by": calculation.created_by,
        "triggered_by": calculation.triggered_by,
        "revision": int(calculation.revision or 1),
        "supersedes_id": calculation.supersedes_id or "",
        "provenance": calculation.provenance,
        "document_versions": [
            entry.get("document_version_id") for entry in (calculation.provenance or [])
        ],
        "source_navigation": _calculation_source_navigation(workspace, calculation),
    }
    unquantified = int(validation.get("records_without_duration") or 0)
    _emit(
        payload,
        as_json=args.json,
        lines=[
            f"{total.get('value')} {total.get('unit')} lost, "
            f"from {validation.get('records_summed')} NPT record(s)",
            (
                f"stored as {calculation.id} (revision {calculation.revision})"
                if created
                else f"already recorded as {calculation.id}; nothing was written"
            ),
            f"cited document versions: {len(calculation.provenance or [])}",
            # Said out loud, because a total is only as complete as what it could count.
            (
                f"{unquantified} row(s) state no duration and were counted, not summed"
                if unquantified
                else "every row in scope stated a duration"
            ),
            f"subject: {payload['subject']}",
            "re-running is safe: the same rows and method return this record, not a copy",
        ],
    )
    return 0


def _records_plan_actual(args: argparse.Namespace, workspace: Workspace) -> int:
    """The ``records plan-actual`` action."""
    # The read half of the planned domain.  Every number printed here is already stored -
    # the programme's targets and the section's own columns - so this command computes
    # nothing and stores nothing; it is the terminal's view of
    # ``EngineeringRepository.plan_actual_summary``, which is the single implementation of
    # the comparison (a second one here is how a screen and a report come to disagree).
    from ..engineering.repository import EngineeringRepository

    scope = _scope(args, workspace, allow_well=True, required=False)
    well_id = str(scope.get("well_id") or "")
    program_id = str(getattr(args, "program", "") or "")
    section_id = str(getattr(args, "section", "") or "")
    if not (well_id or program_id or section_id):
        # The repository refuses an unscoped comparison because it would compare every
        # section in the workspace; the message says so here rather than surfacing a
        # validation error whose hint names arguments this command does not have.
        raise DrillingIntelligenceError(
            "plan-versus-actual is about one well, programme or section",
            hint="pass --well (a name works as well as an id), --program or --section",
        )
    wanted = str(getattr(args, "metric", "") or "").strip()
    known = {metric.label for metric in PLAN_ACTUAL_METRICS}
    if wanted and wanted not in known:
        raise DrillingIntelligenceError(
            f"no plan-versus-actual metric named {wanted!r}",
            hint=f"one of: {', '.join(sorted(known))}",
        )
    with workspace.database.read_only() as session:
        rows = EngineeringRepository(session).plan_actual_summary(
            well_id=well_id, section_id=section_id, program_id=program_id
        )
    if wanted:
        rows = [row for row in rows if row["metric"] == wanted]
    payload = {
        "scope": {
            "well_id": well_id or None,
            "program_id": program_id or None,
            "section_id": section_id or None,
            "metric": wanted or None,
        },
        "count": len(rows),
        "rows": rows,
    }
    statuses: dict[str, int] = {}
    for row in rows:
        statuses[str(row["status"])] = statuses.get(str(row["status"]), 0) + 1
    payload["by_status"] = dict(sorted(statuses.items()))
    _emit(
        payload,
        as_json=args.json,
        lines=[
            "scope: "
            + (
                ", ".join(
                    f"{key}={value}" for key, value in sorted(payload["scope"].items()) if value
                )
                or "none"
            ),
            f"{len(rows)} comparison row(s)",
            *(
                _table(
                    [
                        {
                            "section": row["section"],
                            "metric": row["metric"],
                            "planned": row["planned"],
                            "actual": row["actual"],
                            "unit": row["unit"],
                            "variance": row["variance"],
                            "status": row["status"],
                        }
                        for row in rows
                    ],
                    _PLAN_ACTUAL_COLUMNS,
                )
                or [
                    # An empty answer has two readings and they are not the same job:
                    # nothing is planned here, or the scope names nothing at all.
                    "no section in this scope has a plan or an actual to compare"
                ]
            ),
            "status: "
            + (
                ", ".join(f"{key} {value}" for key, value in payload["by_status"].items())
                or "nothing to compare"
            ),
            "NO_ACTUAL is a plan nobody has drilled against yet, not a variance of zero",
        ],
    )
    return 0


def _records_impact(args: argparse.Namespace, workspace: Workspace) -> int:
    """The ``records impact`` action."""
    # Read-only, and deliberately narrow: it answers "what consumed this subject, and is
    # any of it computed from a superseded source" and does nothing about the answer.
    # Re-running a calculation is an engineering act with a method and a reviewer
    # (ADR-0012), so this command never recomputes and never invalidates.
    from ..engineering.repository import EngineeringRepository

    scope = _scope(args, workspace, required=False)
    with workspace.database.session() as session:
        payload = EngineeringRepository(session).calculation_impact(
            args.subject,
            current_only=args.current_only,
            well_id=str(scope.get("well_id") or ""),
            project_id=str(scope.get("project_id") or ""),
        )
    counts = payload["counts"]
    header = (
        f"{payload['calculations']} calculation(s) depend on {payload['subject']!r}"
        if payload["resolved"]
        else f"subject not recognised: {payload['subject']!r}"
    )
    lines = [header]
    if payload["resolved"]:
        lines.append(
            f"resolved to {payload['subject_kind']}:{payload['subject_id']}  "
            f"[{payload['subject_key']}]"
        )
    else:
        # The distinction the whole command exists for: "nothing depends on this" and "I
        # cannot resolve this" are different answers and must never print the same way.
        lines.append(
            "this is not a canonical subject key, so it matches only its exact text; "
            "any dependency on the thing it describes cannot be found from it"
        )
    lines.append(
        "dependencies: "
        + ", ".join(f"{key} {counts[key]}" for key in sorted(counts))
        + ("" if payload["entries"] else "  (nothing recorded)")
    )
    lines.extend(
        _table(
            payload["entries"],
            (
                ("calculation_id", 38),
                ("method_id", 24),
                ("input_name", 18),
                ("status", 12),
                ("dependency", 12),
                ("document_version_id", 38),
            ),
        )
    )
    if counts["STALE"]:
        lines.append(
            "a STALE row cites a superseded document version: nothing is re-run here, "
            "and which revision replaces it is an engineering decision"
        )
    _emit(payload, as_json=args.json, lines=lines)
    # Non-zero for anything a script must not read as a clean bill of health: a stale
    # dependency, an input whose subject cannot be resolved, or - the case a bare count
    # would hide - a *question* that could not be resolved, where an empty result means
    # "I could not look" rather than "nothing depends on this".
    if not payload["resolved"] or counts["STALE"] or counts["UNRESOLVED"]:
        return 1
    return 0


def _records_summary(args: argparse.Namespace, workspace: Workspace) -> int:
    """The ``records summary`` action."""
    from ..operations.repository import OperationsRepository

    # A well scope is accepted here because ``record_summary`` answers it: the flag exists on the
    # parser, so refusing it after parsing would be a CLI that argues with itself.
    scope = _scope(args, workspace)
    with workspace.database.session() as session:
        payload = OperationsRepository(session).record_summary(**scope)
    npt = payload.get("npt") or {}
    planned = payload.get("planned") or {}
    _emit(
        payload,
        as_json=args.json,
        lines=[
            "scope: "
            + (", ".join(f"{key}={value}" for key, value in sorted(scope.items())) or "all"),
            "counts   "
            + ", ".join(
                f"{key} {payload[key]}"
                for key in ("reports", "operations", "events", "problems")
                if payload.get(key) is not None
            ),
            "npt      "
            + (
                f"{npt.get('rows', 0)} row(s), {npt.get('promoted', 0)} promoted, "
                f"{npt.get('with_duration', 0)} with a duration "
                f"({npt.get('unknown_duration', 0)} without), {npt.get('undated', 0)} undated, "
                # ``total_hours`` is None when the scope holds no NPT row at all, and that is
                # the honest value: "nothing was recorded" is not "0 h were lost".  Formatting
                # it with :g raised TypeError and took the whole summary down, so a scope with
                # a programme and no history could not be printed.
                + (
                    f"{npt['total_hours']:g} h total"
                    if npt.get("total_hours") is not None
                    else "no hours recorded"
                )
                if npt
                else "nothing recorded"
            ),
            "planned  "
            + (
                f"{planned.get('sections', 0)} section(s) "
                f"({planned.get('sections_with_actual_depth', 0)} with a drilled depth), "
                f"{planned.get('programs', 0)} programme(s) "
                f"({planned.get('programs_current', 0)} current), "
                f"{planned.get('targets', 0)} target(s)"
                if planned
                else "no plan promoted"
            ),
            "status   "
            + (
                ", ".join(
                    f"{key} {value}"
                    for key, value in sorted((payload.get("npt_by_status") or {}).items())
                )
                or "no rows to attribute"
            ),
            "by category "
            + (
                ", ".join(
                    f"{row.get('category')} {row.get('rows', row.get('records', 0))} row(s)"
                    f" {row.get('hours', 0):g} h"
                    for row in (payload.get("npt_by_category") or [])
                )
                or "none"
            ),
            "a duration without a basis is counted, never zeroed: `drillintel records list "
            "--table npt` shows the rows",
        ],
    )
    return 0


def _records_npt_lifecycle(args: argparse.Namespace, workspace: Workspace) -> int:
    """Explicitly change an NPT event's operational lifecycle, without changing review state."""
    from ..operations.service import OperationalService

    service = OperationalService.for_workspace(workspace)
    result = service.transition_npt_lifecycle(
        args.id,
        args.status,
        expected_status=args.expected_status,
        actor=args.by,
        reason=args.reason,
    )
    _emit(
        result,
        as_json=args.json,
        lines=[
            f"NPT {result['npt_record_id']} lifecycle: {result['from_status']} -> "
            f"{result['to_status']} (by {result['actor']})",
            f"confirmation/review status unchanged: {result['status']}",
            f"reason: {result['reason']}",
        ],
    )
    return 0


def _records_npt_lifecycle_history(args: argparse.Namespace, workspace: Workspace) -> int:
    """Read the append-only NPT event lifecycle transition history."""
    from ..operations.service import OperationalService

    rows = OperationalService.for_workspace(workspace).npt_lifecycle_history(args.id)
    _emit(
        {"npt_record_id": args.id, "count": len(rows), "events": rows},
        as_json=args.json,
        lines=[
            f"{len(rows)} lifecycle transition(s) for NPT {args.id}",
            *(
                [
                    f"{row['created_at']} {row['from_status']} -> {row['to_status']} "
                    f"by {row['actor']}: {row['reason']}"
                    for row in rows
                ]
                or ["no explicit lifecycle transitions recorded"]
            ),
        ],
    )
    return 0


def _records_list(args: argparse.Namespace, workspace: Workspace) -> int:
    """The ``records list`` action - the default when no action is given."""
    from ..operations.repository import OperationsRepository

    # ``records list`` (the default): one query, one table, the filters that table understands.
    if getattr(args, "lifecycle_status", "") and args.table != "npt":
        raise DrillingIntelligenceError("--lifecycle-status is only valid for --table npt")
    scope = _scope(args, workspace)
    with workspace.database.session() as session:
        repository = OperationsRepository(session)
        rows = _list_records(repository, args, scope)
    columns = _LIST_COLUMNS.get(args.table or "npt", _LIST_COLUMNS["npt"])
    payload = [_picked(row, columns) for row in rows]
    _emit(
        {"table": args.table or "npt", "scope": scope, "count": len(payload), "rows": payload},
        as_json=args.json,
        lines=[
            f"{len(payload)} {args.table or 'npt'} row(s)",
            *(_table(payload, columns) or ["nothing recorded"]),
        ],
    )
    return 0


def command_records(args: argparse.Namespace) -> int:
    """``drillintel records``: the operational tables, read, promoted and corrected from a terminal.

    Three verbs because those are the three things a person does with a promoted daily report before
    trusting a number: look at the rows it wrote, ask what the workspace holds in total, and mark the rows
    a human has checked.  Promotion is explicit and never implicit - ``ingest`` indexes files, ``records
    promote`` turns a version's tables into operations, events, NPT and problems, and a row that is
    already there is reported as unchanged rather than overwritten.

    The one exception to "nothing here computes" is ``rollup``, and it is deliberate: it stores a well's
    lost-time total *as an engineering record* with every row it summed cited as an input, which is a
    different act from ``fields summary`` printing the same hours.  One is a report that is recomputed
    every time it is asked for; the other is a number somebody can be shown six months later together
    with the evidence it rests on.  The arithmetic itself lives in one place either way
    (:class:`~drilling_intelligence.engineering.service.EngineeringService`), so the two cannot drift.
    """
    workspace = _open_workspace(args)
    try:
        action = str(getattr(args, "action", "") or "")
        if action == "review":
            return _records_review(args, workspace)
        if action == "lifecycle":
            return _records_npt_lifecycle(args, workspace)
        if action == "lifecycle-history":
            return _records_npt_lifecycle_history(args, workspace)
        if action == "promote":
            return _records_promote(args, workspace)
        if action == "rollup":
            return _records_rollup(args, workspace)
        if action == "plan-actual":
            return _records_plan_actual(args, workspace)
        if action == "impact":
            return _records_impact(args, workspace)
        if action == "summary":
            return _records_summary(args, workspace)
        return _records_list(args, workspace)
    finally:
        workspace.close()


#: The columns ``records plan-actual`` prints.  Section and metric name the comparison, the two numbers
#: sit next to each other with the unit that makes them comparable, and ``status`` is last because it is
#: the reading of the row: a blank actual with ``NO_ACTUAL`` is a plan nobody has drilled against, which
#: a bare "-" would otherwise leave the reader to guess at.
_PLAN_ACTUAL_COLUMNS: list[tuple[str, int]] = [
    ("section", 22),
    ("metric", 14),
    ("planned", 12),
    ("actual", 12),
    ("unit", 6),
    ("variance", 12),
    ("status", 11),
]

#: Which columns each operational table is listed with.  A screen cannot show forty, and the ones chosen
#: here are the ones that decide whether a row is trustworthy: what it is, when, how much, and whether a
#: person has confirmed it or explained its cause.
_LIST_COLUMNS: dict[str, list[tuple[str, int]]] = {
    "report": [
        ("id", 30),
        ("report_number", 12),
        ("report_date", 12),
        ("report_date_text", 18),
        ("status", 12),
    ],
    "operation": [
        ("id", 30),
        ("operation_type", 16),
        ("started_at", 17),
        ("ended_at", 17),
        ("depth_md_value", 12),
        ("status", 12),
    ],
    "event": [
        ("id", 30),
        ("event_type", 18),
        ("category", 12),
        ("occurred_at", 17),
        ("severity_level", 12),
        ("status", 12),
    ],
    "npt": [
        ("id", 30),
        ("category", 16),
        ("started_at", 17),
        ("duration_hours", 12),
        ("duration_basis", 10),
        ("root_cause_status", 14),
        ("lifecycle_status", 16),
        ("status", 12),
    ],
    "problem": [
        ("id", 30),
        ("problem_type", 18),
        ("occurred_at", 17),
        ("immediate_cause_status", 14),
        ("root_cause_status", 14),
        ("status", 12),
    ],
    "mud": [
        ("id", 30),
        ("report_date", 12),
        ("revision", 10),
        ("depth_md_value", 12),
        ("depth_md_unit", 10),
        ("section_id", 30),
        ("is_current", 10),
        ("status", 12),
    ],
    "bha": [
        ("id", 30),
        ("bha_number", 12),
        ("report_date", 12),
        ("component_count", 10),
        ("top_depth_value", 12),
        ("bottom_depth_value", 12),
        ("section_resolution", 14),
        ("is_current", 10),
        ("status", 12),
    ],
    "bit": [
        ("id", 30),
        ("bit_number", 10),
        ("run_number", 8),
        ("iadc_code", 12),
        ("size_value", 10),
        ("depth_in_value", 12),
        ("depth_out_value", 12),
        ("footage_value", 12),
        ("pull_reason", 20),
        ("is_current", 10),
        ("status", 12),
    ],
    "survey": [
        ("id", 30),
        ("run_label", 14),
        ("survey_date", 12),
        ("station_count", 10),
        ("min_md_value", 12),
        ("max_md_value", 12),
        ("station_identity", 14),
        ("is_current", 10),
        ("status", 12),
    ],
}


def _list_records(repository: Any, args: argparse.Namespace, scope: dict[str, str]) -> list[Any]:
    """The one call that lists any of the five tables, with only the filters that table supports."""
    table = args.table or "npt"
    common: dict[str, Any] = {"limit": args.limit, "status": args.status or ""}
    if table == "report":
        return repository.list_reports(since=args.since, until=args.until, **common, **scope)
    if table == "mud":
        return repository.list_mud_reports(
            since=args.since,
            until=args.until,
            current_only=not bool(getattr(args, "include_history", False)),
            **common,
            **scope,
        )
    # The source-versioned hardware/geometry domains read through the same operational repository the
    # promotion wrote with, so the CLI cannot disagree with the review surface about what a row says.
    if table in {"bha", "bit", "survey"}:
        lister = {
            "bha": repository.list_bha_reports,
            "bit": repository.list_bit_records,
            "survey": repository.list_survey_runs,
        }[table]
        return lister(
            since=args.since,
            until=args.until,
            current_only=not bool(getattr(args, "include_history", False)),
            **common,
            **scope,
        )
    if table == "operation":
        # Operations are filed per well, so a field or project scope is read as "each well in that scope"
        # - and the wells come from the field view, which is the one place in this codebase that decides
        # what "the wells of a field" means.  Re-deriving it here would be a second answer.
        if scope.get("well_id"):
            return repository.list_operations(well_id=scope["well_id"], **common)
        from ..intelligence.field import FieldIntelligence

        numbers = FieldIntelligence(repository.session).wells(**scope)
        return [
            item
            for row in numbers["wells"]
            for item in repository.list_operations(well_id=str(row["id"]), **common)
        ]
    if table == "event":
        return repository.list_events(
            since=args.since,
            until=args.until,
            category=args.category or "",
            **common,
            **scope,
        )
    if table == "npt":
        return repository.list_npt(
            since=args.since,
            until=args.until,
            category=args.category or "",
            root_cause_status=args.cause or "",
            lifecycle_status=getattr(args, "lifecycle_status", "") or "",
            **common,
            **scope,
        )
    return repository.list_problems(
        problem_type=args.category or "", root_cause_status=args.cause or "", **common, **scope
    )


def command_timeline(args: argparse.Namespace) -> int:
    """``drillintel timeline``: one well's history, in the order the records state it.

    Derived on every call and never stored, which is the only way it stays true after the next ingest.  A
    record with no date is listed at the end with the wording its source used: a missing date is a fact
    about the data, and reporting it as one is more useful than inventing a day for it.  ``--since``/
    ``--until`` answer with what can be placed inside them, and ``--include-undated`` brings the rest back
    when the question is "what is missing" rather than "what happened".
    """
    workspace = _open_workspace(args)
    try:
        from ..intelligence.service import IntelligenceService

        scope = _scope(args, workspace)
        service = IntelligenceService.for_workspace(workspace)
        entries = service.timeline(
            well_id=scope.get("well_id", ""),
            field_id=scope.get("field_id", ""),
            project_id=scope.get("project_id", ""),
            kinds=tuple(args.kind or ()),
            since=args.since,
            until=args.until,
            include_undated=args.include_undated,
            limit=args.limit,
        )
        payload = [entry.to_dict() for entry in entries]
        lines = [
            (entry.at.isoformat(sep=" ", timespec="minutes") if entry.at else "(undated)").ljust(17)
            + f" {entry.kind:<10} {entry.title}"
            + (f" - {entry.detail}" if entry.detail else "")
            for entry in entries
        ]
        _emit(
            {"scope": scope, "count": len(payload), "entries": payload},
            as_json=args.json,
            lines=[f"{len(payload)} record(s)", *(lines or ["nothing recorded for this scope"])],
        )
        return 0
    finally:
        workspace.close()


def command_fields(args: argparse.Namespace) -> int:
    """``drillintel fields``: the field's numbers, and what it resembles elsewhere.

    ``list`` is the index of what the workspace knows; ``summary`` is the answer to "how did this field
    go" (hours, records, occurrences, affected wells); ``offsets`` ranks other wells by the attributes
    their records actually share - problem types and hole sizes, not a similarity score out of a model.
    The numbers are grouped in SQL over the rows the timeline reads, so there is no running total here to
    go stale.
    """
    from ..intelligence.service import IntelligenceService

    if args.action == "list":
        workspace = _open_workspace(args)
        try:
            with workspace.database.session() as session:
                rows = _field_rows(session)
            _emit(
                {"count": len(rows), "fields": rows},
                as_json=args.json,
                lines=[
                    f"{len(rows)} field(s) in this workspace",
                    *(
                        _table(
                            rows,
                            [("name", 24), ("wells", 6), ("id", 38)],
                        )
                        or ["none yet: `drillintel ingest` associates documents with a well"]
                    ),
                ],
            )
            return 0
        finally:
            workspace.close()

    workspace = _open_workspace(args)
    try:
        service = IntelligenceService.for_workspace(workspace)
        with workspace.database.session() as session:
            if args.action == "offsets":
                well = _resolve_well_id(workspace, args.well or "")
                if not well:
                    raise DrillingIntelligenceError(
                        f"no well matches {args.well!r}", hint="pass --well <name or id>"
                    )
                rows = service.offsets(
                    well, same_field_only=not args.everywhere, limit=args.limit, session=session
                )
                _emit(
                    {"well_id": well, "count": len(rows), "offsets": rows},
                    as_json=args.json,
                    lines=[
                        f"{len(rows)} offset candidate(s) for {args.well}",
                        *(
                            _table(
                                rows,
                                [
                                    ("name", 16),
                                    ("problems", 9),
                                    ("npt_hours", 10),
                                    ("shared_problem_types", 30),
                                ],
                            )
                            or ["no other well shares a recorded problem or hole size with it"]
                        ),
                        "ranked on recorded attributes; the rows behind each one are the argument",
                    ],
                )
                return 0
            if args.action == "decision":
                # The decision pack takes exactly one scope, so all three flags are offered and
                # the service refuses a caller who names two - an explicit error beats an
                # arbitrary precedence rule.
                scope = _scope(args, workspace, allow_well=True, session=session)
                pack = service.pack(
                    well_id=scope.get("well_id", ""),
                    field_id=scope.get("field_id", ""),
                    project_id=scope.get("project_id", ""),
                    since=args.since,
                    until=args.until,
                    detail=int(getattr(args, "detail", 1)),
                    evidence_limit=int(getattr(args, "evidence_limit", 10)),
                    session=session,
                )
                _emit(pack.to_dict(), as_json=args.json, lines=_decision_lines(pack))
                return 0
            if args.action == "report":
                # Names resolve here. Mode, folds, exhibits and identity live in the
                # report service. HTML export uses the same renderer as the workbench.
                from ..reporting.html import write_report_html

                well_refs = [ref for ref in (args.well or []) if ref is not None]
                anchor_ref = str(args.anchor or "").strip()
                offset_refs = [ref for ref in (args.offsets or []) if ref is not None]
                pack = service.report(
                    well_ids=[_resolve_well_id(workspace, ref) or "" for ref in well_refs],
                    anchor=(_resolve_well_id(workspace, anchor_ref) or "" if anchor_ref else ""),
                    offsets=[_resolve_well_id(workspace, ref) or "" for ref in offset_refs],
                    since=args.since,
                    until=args.until,
                    detail=int(getattr(args, "detail", 1)),
                    evidence_limit=int(getattr(args, "evidence_limit", 10)),
                    offset_limit=int(getattr(args, "offset_limit", 10)),
                    session=session,
                )
                output = str(getattr(args, "output", "") or "").strip()
                payload = pack.to_dict()
                if getattr(args, "verify_citations", False):
                    from ..reporting.audit import (
                        audit_exit_code,
                        audited_payload,
                        verify_report_citations,
                    )
                    from ..reporting.lineage import traceability_manifest

                    audit = verify_report_citations(workspace, payload)
                    if output:
                        write_report_html(output, payload, audit=audit.to_dict())
                        print(f"wrote {output}", file=sys.stderr)
                    envelope = audited_payload(
                        payload, traceability_manifest(payload).to_dict(), audit.to_dict()
                    )
                    _emit(envelope, as_json=args.json, lines=_report_audit_lines(audit))
                    return audit_exit_code(audit.overall)
                if output:
                    write_report_html(output, payload)
                    print(f"wrote {output}", file=sys.stderr)
                _emit(payload, as_json=args.json, lines=_report_lines(pack))
                return 0
            if args.action == "compare":
                # Selection only in the CLI: names are resolved to ids here and every
                # validation, fold and limitation lives in the service (no business logic).
                well_refs = [ref for ref in (args.well or []) if ref is not None]
                anchor_ref = str(args.anchor or "").strip()
                offset_refs = [ref for ref in (args.offsets or []) if ref is not None]
                pack = service.compare(
                    well_ids=[_resolve_well_id(workspace, ref) or "" for ref in well_refs],
                    anchor=(_resolve_well_id(workspace, anchor_ref) or "" if anchor_ref else ""),
                    offsets=[_resolve_well_id(workspace, ref) or "" for ref in offset_refs],
                    since=args.since,
                    until=args.until,
                    detail=int(getattr(args, "detail", 1)),
                    evidence_limit=int(getattr(args, "evidence_limit", 10)),
                    offset_limit=int(getattr(args, "offset_limit", 10)),
                    session=session,
                )
                _emit(pack.to_dict(), as_json=args.json, lines=_compare_lines(pack))
                return 0
            scope = _scope(args, workspace, allow_well=False, session=session)
            payload = service.summary(
                field_id=scope.get("field_id", ""),
                project_id=scope.get("project_id", ""),
                since=args.since,
                until=args.until,
                session=session,
            )
        categories = payload.get("npt_by_category") or {}
        problems = payload.get("problem_types") or {}
        _emit(
            payload,
            as_json=args.json,
            lines=[
                f"field: {payload.get('field') or '-'} ({payload.get('wells', 0)} well(s))",
                f"non-productive time: {payload.get('npt_hours', 0):g} h over {payload.get('npt_rows', 0)} "
                f"record(s); {payload.get('npt_undated', 0)} undated, "
                f"{payload.get('npt_unknown_duration', 0)} without a duration",
                "by category: "
                + (
                    ", ".join(
                        f"{key} {value['hours']:g} h in {value['records']} row(s) on {value['wells']} well(s)"
                        for key, value in sorted(categories.items())
                    )
                    or "none"
                ),
                f"problems: {payload.get('problems', 0)} occurrence(s) of "
                + ", ".join(
                    f"{key} x{value['occurrences']} ({value['wells']} well(s))"
                    for key, value in sorted(problems.items())
                )
                or "none",
                f"events: {payload.get('events', 0)}, lessons: {payload.get('lessons', 0)}, "
                f"reports: {payload.get('reports', 0)}",
                f"mud: {payload.get('mud_reports', 0)} current report(s), "
                f"{payload.get('mud_measurements', 0)} source measurement(s)",
                "hours are summed per record: if two files describe one event, both are counted, and the "
                "record that says so is `drillintel records list --table npt`",
            ],
        )
        return 0
    finally:
        workspace.close()


def _field_rows(session: Session) -> list[dict[str, Any]]:
    """Every field with its well count: the list a ``--field`` flag is chosen from."""
    from sqlalchemy import func

    from ..database.models import Field
    from ..database.models import Well as WellModel

    counts = dict(
        session.execute(select(WellModel.field_id, func.count()).group_by(WellModel.field_id)).all()
    )
    return [
        {
            "id": row.id,
            "name": row.name,
            "project_id": row.project_id,
            "wells": int(counts.get(row.id, 0)),
            "created_at": row.created_at,
        }
        for row in session.execute(select(Field).order_by(Field.name, Field.id)).scalars()
    ]


def _compare_lines(pack: Any) -> list[str]:
    """The human view of a comparison pack: the matrix, the states, then the observations.

    Values are rendered from the pack's own cells - a missing value prints as "-", never as
    a zero, so the terminal cannot claim what the JSON does not.
    """
    payload = pack.to_dict()
    basis = payload["basis"]
    subjects = basis["subjects"]
    names = [str(subject["name"]) for subject in subjects]
    lines = [
        f"comparison pack: {payload['schema']}",
        f"basis: {basis['kind']} ({len(subjects)} wells: {', '.join(names)})",
    ]
    window = basis["window"]
    if window["applied"]:
        lines.append(
            f"window: {window['since'] or '...'} to {window['until'] or '...'} "
            f"(applies to {', '.join(window['windowed_domains'])}; undated rows reported separately)"
        )
    else:
        lines.append("window: none (current state)")
    lines.append("")
    columns = [
        ("metric", 30),
        *((name, 14) for name in names),
        ("state", 15),
    ]
    header = ["metric", *names, "state"]
    rows: list[dict[str, Any]] = []
    for section in payload["sections"]:
        for row in section["metrics"]:
            cells: list[Any] = []
            for subject in subjects:
                cell = row["values"][subject["well_id"]]
                value = cell.get("value")
                if value is None:
                    cells.append(None)  # "-" from _table: absent, not zero
                elif cell.get("unit"):
                    cells.append(
                        f"{value:g} {cell['unit']}"
                        if isinstance(value, float)
                        else f"{value} {cell['unit']}"
                    )
                else:
                    cells.append(value)
            rows.append(
                dict(
                    zip(
                        header,
                        [row["metric"], *cells, row["comparability"]],
                        strict=False,
                    )
                )
            )
    lines += _table(rows, columns)
    lines.append("")
    for observation in payload["observations"]:
        lines.append(f"- {observation}")
    if payload["limitations"]:
        lines.append("limitations: " + ", ".join(payload["limitations"]))
    lines.append(f"identity: {payload['identity']}")
    return lines


def _report_lines(pack: Any) -> list[str]:
    """A contents list for a report. Values come from the pack; null stays \"-\"."""
    payload = pack.to_dict()
    lines = [
        f"engineering report: {payload['schema']}",
        f"mode: {payload['mode']}",
        f"title: {payload['title']}",
        f"identity: {payload['identity']}",
        "",
    ]
    for section in payload["sections"]:
        lines.append(f"section {section['section_id']}: {section['state']}  {section['title']}")
    lines.append("")
    for exhibit in payload["exhibits"]:
        lines.append(f"exhibit {exhibit['exhibit_id']}: {exhibit['state']}  {exhibit['title']}")
    if payload["limitations"]:
        lines.append("limitations: " + ", ".join(payload["limitations"]))
    for item in payload["source_packs"]:
        lines.append(f"source: {item.get('schema')} {item.get('identity')}")
    return lines


def _report_audit_lines(audit: Any) -> list[str]:
    """Human view of a citation audit. It is not the report."""
    payload = audit.to_dict() if hasattr(audit, "to_dict") else dict(audit)
    lines = [
        f"citation audit: {payload.get('schema')}",
        f"overall: {payload.get('overall')}",
        (
            f"eligible {payload.get('eligible')}  attempted {payload.get('attempted')}  "
            f"completed {payload.get('completed')}  omitted {payload.get('omitted')}"
        ),
        "A citation match is not scope, freshness, or complete coverage.",
        "Exit 1 means FAILED or INCOMPLETE. PARTIALLY_VERIFIED is a finished incomplete audit.",
    ]
    return lines


def _analyze_lines(answer: Any) -> list[str]:
    """The human view of an analyst answer: question, observations, limitations, identity."""
    payload = answer.to_dict()
    lines = [
        f"analyst answer: {payload['schema']}",
        f"question: {payload['question_id']}",
        "",
    ]
    for observation in payload["observations"]:
        lines.append(f"- {observation}")
    if payload["limitations"]:
        lines.append("limitations: " + ", ".join(payload["limitations"]))
    lines.append(f"identity: {payload['identity']}")
    return lines


def command_analyze(args: argparse.Namespace) -> int:
    """``drillintel analyze``: one typed answer from the fixed analyst question catalog.

    The CLI resolves names to ids and prints; every rule about what a question means, which
    scope it needs and how it fails lives in ``intelligence.analyst``.  ``--list-questions``
    prints the catalog itself, so the machine-readable contract is one command away.
    """
    from ..intelligence.analyst import QUESTION_CATALOG, QUESTION_IDS

    if getattr(args, "list_questions", False):
        catalog = [dict(QUESTION_CATALOG[question_id]) for question_id in QUESTION_IDS]
        _emit(
            {"count": len(catalog), "questions": catalog},
            as_json=args.json,
            lines=[
                f"analyst question catalog ({len(catalog)} questions):",
                *[f"  {entry['question_id']}: {str(entry['output'])[:90]}" for entry in catalog],
            ],
        )
        return 0
    question = str(getattr(args, "question", "") or "").strip()
    if not question:
        raise DrillingIntelligenceError(
            "a question id is required",
            hint="pass --question <id>, or --list-questions to see the catalog",
        )

    from ..intelligence.service import IntelligenceService

    workspace = _open_workspace(args)
    try:
        service = IntelligenceService.for_workspace(workspace)
        with workspace.database.session() as session:
            well_refs = [ref for ref in (args.well or []) if ref is not None]
            resolved = [_resolve_well_id(workspace, ref) or "" for ref in well_refs]
            well_id = resolved[0] if len(resolved) == 1 else ""
            well_ids = resolved if len(resolved) >= 2 else []
            anchor_ref = str(args.anchor or "").strip()
            anchor = _resolve_well_id(workspace, anchor_ref) or "" if anchor_ref else ""
            offsets = [
                _resolve_well_id(workspace, ref) or ""
                for ref in (args.offsets or [])
                if ref is not None
            ]
            field_id = (
                service.resolve_field(args.field, session=session)
                if getattr(args, "field", None)
                else ""
            )
            project_id = ""
            if getattr(args, "project", None):
                from ..database.models import Project

                wanted = str(args.project)
                row = session.get(Project, wanted) or session.scalar(
                    select(Project).where(Project.name == wanted)
                )
                if row is None:
                    known = [item.name for item in session.execute(select(Project)).scalars()]
                    raise DrillingIntelligenceError(
                        f"no project matches {wanted!r}",
                        hint=(
                            f"known projects: {', '.join(known)}"
                            if known
                            else "none registered yet"
                        ),
                    )
                project_id = str(row.id)
            answer = service.analyze(
                question,
                well_id=well_id,
                field_id=field_id,
                project_id=project_id,
                well_ids=well_ids,
                anchor=anchor,
                offsets=offsets,
                since=args.since,
                until=args.until,
                detail=int(getattr(args, "detail", 1)),
                evidence_limit=int(getattr(args, "evidence_limit", 10)),
                offset_limit=int(getattr(args, "offset_limit", 10)),
                session=session,
            )
        _emit(answer.to_dict(), as_json=args.json, lines=_analyze_lines(answer))
        return 0
    finally:
        workspace.close()


def _decision_lines(pack: Any) -> list[str]:
    """The human view of a decision pack: concise, scoped, and never a combined money figure.

    Every number here is a section value - this renderer does no arithmetic of its own beyond
    formatting, so the terminal and the JSON can never disagree.
    """
    payload = pack.to_dict()
    subject = payload["subject"]
    scope_label = f"{subject['name']} ({subject['kind']}"
    if subject.get("well_count") is not None:
        scope_label += f", {subject['well_count']} well(s)"
    scope_label += ")"

    execution = payload["execution"]
    matched = ", ".join(f"{k} x{v}" for k, v in execution["by_matched_by"].items()) or "none"
    money = payload["economics"]["summary"]
    lines = [
        f"decision pack: {payload['schema']}",
        f"scope: {scope_label}",
        "",
        "Execution",
        f"  sections: {execution['sections']} ({execution['rows']} comparison rows)",
        f"  on-plan: {execution['by_status'].get('ON_PLAN', 0)}   "
        f"variance: {execution['by_status'].get('VARIANCE', 0)}   "
        f"no-plan: {execution['by_status'].get('NO_PLAN', 0) + execution['by_status'].get('NO_TARGET', 0)}   "
        f"no-actual: {execution['by_status'].get('NO_ACTUAL', 0)}",
        f"  plan matched by: {matched}",
    ]
    if execution["by_status"].get("INCOMPARABLE_UNITS", 0):
        lines.append(
            f"  incomparable units: {execution['by_status']['INCOMPARABLE_UNITS']} "
            "(no variance reported for them)"
        )
    operations = payload["operations"]
    npt = operations["npt"]
    hse = operations["hse"]
    lines += [
        "",
        "Operations",
        f"  NPT: {npt['total_hours'] if npt['total_hours'] is not None else '-'} h over "
        f"{npt['rows']} record(s); {npt['unknown_duration']} without duration, {npt['undated']} undated",
        f"  problems: {operations['problems']['occurrences']}   "
        f"well-control: {operations['well_control']['events']}   "
        f"HSE: {hse['incidents']} ({hse['well_scoped_incidents']} well-scoped, "
        f"{hse['site_scoped_incidents']} site-scoped)",
        "",
        "Economics",
    ]
    currencies = money.get("by_currency") or {}
    if not currencies:
        lines.append("  no cost lines in scope")
    for currency, entry in sorted(currencies.items()):
        planned = f"{entry['planned']:g}" if entry["planned_lines"] else "-"
        actual = f"{entry['actual']:g}" if entry["actual_lines"] else "-"
        variance = entry["variance"]
        lines.append(
            f"  {currency} planned: {planned}   actual: {actual}   "
            f"(lines {entry['planned_lines']}/{entry['actual_lines']}"
            + (f", variance {variance:g}" if variance is not None else "")
            + ")"
        )
    if money.get("mixed_currency"):
        lines.append("  mixed currencies: yes - no combined monetary total is reported")
    lines.append(f"  current lines: {money['items']} ({money['unpriced']} unpriced)")

    risk = payload["risk"]
    lines += [
        "",
        "Risk",
        f"  current: {risk['current']}   superseded: {risk['superseded']}",
        "  by status: " + (", ".join(f"{k} x{v}" for k, v in risk["by_status"].items()) or "none"),
        f"  severity: {risk['stated']['severity_stated']} stated, "
        f"{risk['stated']['severity_unassessed']} unassessed (unassessed is not zero)",
    ]
    if risk["relations"]:
        lines.append(
            "  explicit relations: "
            + ", ".join(f"{k} x{v}" for k, v in sorted(risk["relations"].items()))
        )

    learning = payload["learning"]
    recommendations = payload["recommendations"]
    lines += [
        "",
        "Learning",
        f"  approved lessons: {learning['lessons']['approved']}   "
        f"adopted practices: {learning['practices']['adopted']}",
        "  recommendations: "
        + (", ".join(f"{v} {k.lower()}" for k, v in recommendations["by_status"].items()) or "none")
        + (
            f" ({recommendations['with_evidence']} with evidence)"
            if recommendations["total"]
            else ""
        ),
    ]
    patterns = payload["patterns"]
    lines += [
        "",
        "Patterns",
        f"  total: {patterns['total']}   stale: {patterns['stale']}"
        + (
            "   (" + ", ".join(f"{k} x{v['count']}" for k, v in patterns["by_status"].items()) + ")"
            if patterns["by_status"]
            else ""
        ),
    ]
    calculations = payload["calculations"]
    if calculations["total"]:
        dependency = (
            ", ".join(f"{v} {k.lower()}" for k, v in calculations["dependency"].items()) or "-"
        )
        lines += [
            "",
            "Calculations",
            f"  total: {calculations['total']} ({calculations['current']} current, "
            f"{calculations['history']} history); inputs: {calculations['inputs']}",
            f"  dependency: {dependency}",
        ]
    lines += ["", f"Limitations ({len(payload['limitations'])})"]
    lines += [f"  - {name}" for name in payload["limitations"]] or ["  none"]
    fresh = ", ".join(
        f"{key} {value}" for key, value in payload["freshness"].items() if value != "CURRENT"
    )
    if fresh:
        lines += ["", "Freshness (non-current only)", f"  {fresh}"]
    if payload["observations"]:
        lines += ["", "Observations"]
        lines += [f"  - {text}" for text in payload["observations"]]
    lines += [
        "",
        f"evidence: {len(payload['evidence'])} reference(s); "
        f"identity {payload['identity'][:16]}... (--json for ids)",
    ]
    return lines


def command_patterns(args: argparse.Namespace) -> int:
    """``drillintel patterns``: what recurs, and the snapshot a person can review.

    ``find`` answers from the rows, every time, and reports nothing as stable.  ``snapshot`` is the only
    write in this package: it stores the grouping *with the query that produced it*, so ``stale`` can
    re-run that query and report what moved instead of quietly re-deriving a figure somebody accepted.  A
    pattern needs at least two wells to be a pattern at all - one well had one bad day - and that threshold
    is a flag rather than a hidden default because the right number depends on how many wells a field has.
    """
    workspace = _open_workspace(args)
    try:
        from ..intelligence.service import IntelligenceService

        service = IntelligenceService.for_workspace(workspace)
        with workspace.database.session() as session:
            if args.action in {"stale", "mark-stale", "confirm", "recommend"}:
                if args.action in {"stale", "mark-stale"}:
                    report = (
                        service.mark_pattern_stale(args.pattern, session=session)
                        if args.action == "mark-stale"
                        else service.pattern_staleness(args.pattern, session=session)
                    )
                    if args.action == "mark-stale":
                        session.commit()
                    differences = report.get("differences") or {}
                    _emit(
                        report,
                        as_json=args.json,
                        lines=[
                            (
                                "the numbers moved: "
                                + ", ".join(
                                    f"{key} {value['stored']} -> {value['now']}"
                                    for key, value in sorted(differences.items())
                                )
                                if report.get("stale")
                                else "the snapshot still matches the records"
                            ),
                            (
                                "stale state was marked explicitly"
                                if args.action == "mark-stale"
                                else "read-only check; use `patterns mark-stale` to persist the observation"
                            ),
                        ],
                    )
                    return 1 if report.get("stale") else 0
                if args.action == "confirm":
                    if not args.by:
                        raise DrillingIntelligenceError(
                            "a decision on a pattern has to be attributed",
                            hint="pass --by <who reviewed it>",
                        )
                    row = service.confirm_pattern(
                        args.pattern,
                        args.status,
                        by=args.by,
                        reason=args.reason or "",
                        session=session,
                    )
                    session.commit()
                    _emit(
                        _picked(row),
                        as_json=args.json,
                        lines=[f"pattern {row.id} -> {row.status}"],
                    )
                    return 0
                if not args.statement:
                    raise DrillingIntelligenceError(
                        "a recommendation needs its wording",
                        hint="pass --statement <what to do differently>",
                    )
                payload = service.recommend(
                    args.pattern,
                    statement=args.statement,
                    reason=args.reason or "",
                    session=session,
                )
                session.commit()
                _emit(
                    payload,
                    as_json=args.json,
                    lines=[
                        f"proposed {payload.get('id')}: {payload.get('statement')}",
                        "it stays PROPOSED until a person decides it on the record",
                    ],
                )
                return 0

            if args.action == "snapshot":
                outcome = service.snapshot_patterns(
                    min_occurrences=args.min_occurrences,
                    min_wells=args.min_wells,
                    detected_by=args.by or "cli",
                    **_scope(args, workspace, allow_well=False, session=session),
                )
                session.commit()
                _emit(
                    outcome,
                    as_json=args.json,
                    lines=[
                        f"{outcome['created']} snapshot(s) taken, {outcome['refreshed']} refreshed, from "
                        f"{outcome['candidates']} grouping(s)",
                        "read them with `drillintel patterns list`",
                    ],
                )
                return 0

            scope = _scope(args, workspace, allow_well=False, session=session)
            if args.action == "find":
                rows = service.patterns(
                    min_occurrences=args.min_occurrences,
                    min_wells=args.min_wells,
                    since=args.since,
                    until=args.until,
                    limit=args.limit,
                    session=session,
                    **scope,
                )
                columns = [
                    ("problem_type", 20),
                    ("occurrence_count", 12),
                    ("well_count", 10),
                    ("total_npt_hours", 14),
                    ("last_seen_at", 20),
                ]
            else:
                rows = [
                    _picked(row, [])
                    for row in service.list_patterns(
                        status=args.status or "",
                        stale_only=args.stale_only,
                        limit=args.limit,
                        session=session,
                        **scope,
                    )
                ]
                columns = [
                    ("id", 38),
                    ("problem_type", 18),
                    ("occurrence_count", 12),
                    ("status", 12),
                    ("stale_at", 20),
                ]
            _emit(
                {"scope": scope, "count": len(rows), "patterns": rows},
                as_json=args.json,
                lines=[
                    f"{len(rows)} grouping(s)"
                    + ("" if args.action == "find" else f" for {scope.get('field_id') or scope}"),
                    *(_table(rows, columns) or ["nothing meets the threshold"]),
                    "counts of stored rows, not predictions; the query that made them is stored with them",
                ],
            )
            return 0
    finally:
        workspace.close()


def command_lessons(args: argparse.Namespace) -> int:
    """``drillintel lessons``: what the field has learned, and who said so.

    Reading is free, and approval is not offered as a flag on this command: a lesson becomes quotable only
    when a person has reviewed its evidence, and that review is worth recording as a dated event with a
    name on it - which the repository does, and a terminal shortcut would only make it easier to do
    without.  ``show`` prints the evidence pointers and the provenance count, so the reason a lesson is
    still a candidate is visible from the same command that lists it.
    """
    from ..lessons.repository import LessonRepository

    workspace = _open_workspace(args)
    try:
        with workspace.database.session() as session:
            repository = LessonRepository(session)
            if args.action == "counts":
                payload = repository.counts(
                    **_scope(args, workspace, allow_well=False, session=session)
                )
                _emit(
                    payload,
                    as_json=args.json,
                    lines=[
                        f"{key}: "
                        + ", ".join(f"{name} {value}" for name, value in sorted(group.items()))
                        for key, group in sorted(payload.items())
                        if isinstance(group, dict)
                    ]
                    or ["nothing recorded"],
                )
                return 0
            if args.action == "show":
                row = repository.get_lesson(args.lesson)
                evidence = repository.evidence(row.id)
                payload = _picked(row) | {"evidence": evidence}
                _emit(
                    payload,
                    as_json=args.json,
                    lines=[
                        f"{row.code or row.id}: {row.title or '(untitled)'} [{row.status}]",
                        f"lesson: {row.lesson or '-'}",
                        f"observation: {row.observation or '-'}",
                        f"conditions: {row.conditions or '-'}",
                        "evidence: "
                        + (
                            ", ".join(
                                f"{key} {len(value)}"
                                for key, value in sorted(evidence.items())
                                if value
                            )
                            or "none - which is why this cannot be approved"
                        ),
                        f"provenance entries: {len(row.provenance or [])}",
                    ],
                )
                return 0
            if args.action == "practices":
                rows = repository.list_practices(
                    status=args.status or "",
                    include_superseded=args.include_superseded,
                    limit=args.limit,
                    **_scope(args, workspace, allow_well=False, session=session),
                )
                columns = [
                    ("id", 30),
                    ("code", 12),
                    ("title", 34),
                    ("practice_type", 14),
                    ("status", 12),
                ]
            else:
                rows = repository.list_lessons(
                    status=args.status or "",
                    approved_only=bool(args.approved_only and not args.unapproved),
                    include_superseded=args.include_superseded,
                    search=args.search or "",
                    limit=args.limit,
                    **_scope(args, workspace, session=session),
                )
                columns = [
                    ("id", 30),
                    ("code", 12),
                    ("title", 34),
                    ("status", 12),
                    ("problem_type", 18),
                    ("revision", 9),
                ]
            payload = [_picked(row, columns) for row in rows]
        _emit(
            {"count": len(payload), "rows": payload},
            as_json=args.json,
            lines=[f"{len(payload)} row(s)", *(_table(payload, columns) or ["nothing recorded"])],
        )
        return 0
    finally:
        workspace.close()


# --------------------------------------------------------------------------- parser
def _common() -> argparse.ArgumentParser:
    """Options every subcommand accepts, so ``drillintel search x --json`` works as written.

    Every default here is ``argparse.SUPPRESS``, and that is load-bearing.  These options are
    attached to the top-level parser *and* to every subparser through ``parents=``, and argparse
    applies a subparser's defaults **over** the namespace the parent already filled.  With ordinary
    defaults, ``drillintel --workspace W wells list`` parsed ``--workspace W`` at the top level and
    then had it silently overwritten by the subparser's ``None`` - the command ran against the
    current folder instead, and ``--json``/``--debug``/``--config`` were lost the same way.
    ``SUPPRESS`` makes a subparser write the attribute only when its own flag is actually present,
    so the more specific placement still wins and the global one survives.
    """
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--config",
        default=argparse.SUPPRESS,
        help="TOML config file (default: $DRILLINTEL_CONFIG, then ./configs/development.toml)",
    )
    common.add_argument(
        "--workspace",
        default=argparse.SUPPRESS,
        help="workspace folder (default: the current folder)",
    )
    common.add_argument(
        "--json",
        action="store_true",
        default=argparse.SUPPRESS,
        help="machine-readable output",
    )
    common.add_argument(
        "--debug",
        action="store_true",
        default=argparse.SUPPRESS,
        help="raise instead of printing an error message",
    )
    return common


def _add_mineru_command(sub: Any, common: list[argparse.ArgumentParser]) -> None:
    mineru = sub.add_parser(
        "mineru", help="validate the optional local MinerU runtime without uploading documents"
    )
    actions = mineru.add_subparsers(dest="action", required=True)
    validate = actions.add_parser(
        "validate",
        help="check local CLI readiness; OCR is not run unless explicitly requested",
        parents=[common],
    )
    validate.add_argument(
        "--run-synthetic-ocr",
        action="store_true",
        help="run the bundled synthetic image through local MinerU using local-only model settings",
    )
    validate.set_defaults(handler=command_mineru_validate)


def _add_config_command(sub: Any, common: list[argparse.ArgumentParser]) -> None:
    config = sub.add_parser(
        "config", help="inspect application configuration without opening a workspace"
    )
    actions = config.add_subparsers(dest="action", required=True)
    validate = actions.add_parser(
        "validate",
        help="validate TOML and environment settings without service probes",
        parents=[common],
    )
    validate.add_argument(
        "--strict", action="store_true", help="treat unknown configuration keys as an error"
    )
    validate.set_defaults(handler=command_config_validate)


def _add_version_command(sub: Any, common: list[argparse.ArgumentParser]) -> None:
    """Register the "version" command and its options."""
    version = sub.add_parser(
        "version", help="print the platform and Python versions", parents=[common]
    )
    version.set_defaults(handler=command_version)


def _add_workspace_command(sub: Any, common: list[argparse.ArgumentParser]) -> None:
    """Register the "workspace" command and its options."""
    workspace_parser = sub.add_parser(
        "workspace", help="create or inspect a workspace folder", parents=[common]
    )
    workspace_sub = workspace_parser.add_subparsers(dest="action", required=True)
    create = workspace_sub.add_parser(
        "create", help="initialise a workspace (folders, marker, databases)", parents=[common]
    )
    create.add_argument("path", help="folder to initialise")
    create.add_argument("--name", default="", help="display name (default: the folder name)")
    create.add_argument(
        "--corpus-dir", action="append", help="relative folder to scan by default (repeatable)"
    )
    create.set_defaults(handler=command_workspace_create)

    backup = workspace_sub.add_parser(
        "backup",
        help="write an integrity-checked SQLite snapshot without overwriting an existing file",
        parents=[common],
    )
    backup.add_argument("--output", required=True, help="new backup archive path (must not exist)")
    backup.set_defaults(handler=command_workspace_backup)

    restore = workspace_sub.add_parser(
        "restore",
        help="restore a verified archive into a new workspace directory (never in place)",
        parents=[common],
    )
    restore.add_argument("archive", help="workspace backup archive")
    restore.add_argument("destination", help="new workspace directory (must not exist)")
    restore.set_defaults(handler=command_workspace_restore)

    archive = workspace_sub.add_parser(
        "archive",
        help="archive workspace-owned files with a consistent SQLite snapshot",
        parents=[common],
    )
    archive.add_argument(
        "--output", required=True, help="new archive path outside the workspace (must not exist)"
    )
    archive.set_defaults(handler=command_workspace_archive)

    restore_archive = workspace_sub.add_parser(
        "restore-archive",
        help="verify and atomically restore a full workspace archive to its recorded root",
        parents=[common],
    )
    restore_archive.add_argument("archive", help="full workspace archive")
    restore_archive.add_argument("destination", help="the original workspace root (must not exist)")
    restore_archive.set_defaults(handler=command_workspace_restore_archive)


def command_ddr_candidates(args: argparse.Namespace) -> int:
    """``drillintel ddr-candidates``: list/dispose/authorize source-to-DDR candidates (Phase G).

    All three actions go through the same :class:`DdrWorkflowService` the Qt page
    uses, so terminal, desktop and tests see identical append-only state.
    """
    from ..operations.ddr_workflow import DdrWorkflowService

    workspace = _open_workspace(args)
    service = DdrWorkflowService.for_workspace(workspace)
    if args.action == "list":
        payload = service.list_candidates(args.version_id)
        _emit(
            {"count": len(payload), "candidates": payload},
            as_json=args.json,
            lines=[
                f"{len(payload)} candidate(s) for version {args.version_id}",
                *(
                    _table(
                        payload,
                        [
                            ("field", 16),
                            ("extracted_value", 16),
                            ("unit", 6),
                            ("status", 12),
                            ("candidate_id", 40),
                        ],
                    )
                    or ["no candidates: the version has no mappable fields"]
                ),
            ],
        )
        return 0
    if args.action == "dispose":
        event = service.dispose(
            args.version_id,
            args.candidate_id,
            args.decision,
            actor=args.actor,
            edited_value=args.edited_value,
        )
        _emit(
            {"ok": True, "event": event},
            as_json=args.json,
            lines=[f"disposition appended: {event['decision']} on {event['candidate_id']}"],
        )
        return 0
    if args.action == "authorize":
        report = service.authorize(args.version_id, well_id=args.well_id, actor=args.actor)
        _emit(
            {
                "ok": True,
                "report_id": report.id,
                "status": report.status,
                "report_number": report.report_number,
            },
            as_json=args.json,
            lines=[
                f"CANDIDATE report {report.report_number} authorized from version {args.version_id} "
                f"(stays CANDIDATE until the review lifecycle approves it)"
            ],
        )
        return 0
    return 2


def _add_ddr_candidates_command(sub: Any, common: list[argparse.ArgumentParser]) -> None:
    """Register the 'ddr-candidates' command (Phase G public CLI surface)."""
    cmd = sub.add_parser(
        "ddr-candidates",
        help="source-to-DDR candidates: list, dispose (append-only), authorize a CANDIDATE report",
        parents=[common],
    )
    cmd_sub = cmd.add_subparsers(dest="action", required=True)
    list_p = cmd_sub.add_parser(
        "list", help="list candidates with page locators and state", parents=[common]
    )
    list_p.add_argument("--version-id", required=True)
    list_p.set_defaults(handler=command_ddr_candidates)
    dispose_p = cmd_sub.add_parser("dispose", help="append one disposition", parents=[common])
    dispose_p.add_argument("--version-id", required=True)
    dispose_p.add_argument("--candidate-id", required=True)
    dispose_p.add_argument("--decision", required=True, choices=["ACCEPTED", "EDITED", "REJECTED"])
    dispose_p.add_argument("--actor", default="cli")
    dispose_p.add_argument("--edited-value", default="")
    dispose_p.set_defaults(handler=command_ddr_candidates)
    auth_p = cmd_sub.add_parser(
        "authorize", help="authorize a CANDIDATE report from accepted fields", parents=[common]
    )
    auth_p.add_argument("--version-id", required=True)
    auth_p.add_argument("--well-id", required=True)
    auth_p.add_argument("--actor", default="cli")
    auth_p.set_defaults(handler=command_ddr_candidates)


def _add_wells_command(sub: Any, common: list[argparse.ArgumentParser]) -> None:
    """Register the "wells" command and its options."""
    wells = sub.add_parser(
        "wells",
        help="the wells this workspace knows: register one, or list what is registered",
        parents=[common],
    )
    wells_sub = wells.add_subparsers(dest="action", required=True)
    wells_create = wells_sub.add_parser(
        "create",
        help="register a well so documents and records can be scoped to it",
        parents=[common],
    )
    wells_create.add_argument("--name", required=True, help="the well's name, e.g. A-3")
    wells_create.add_argument(
        "--project", default="", help="the project it belongs to (created if new)"
    )
    wells_create.add_argument("--field", default="", help="the field it sits in (created if new)")
    wells_create.add_argument("--identifier", default="", help="the operator's own well identifier")
    wells_create.add_argument(
        "--status",
        default="",
        choices=sorted(item.value for item in WellLifecycleStatus),
        help=f"lifecycle state (default: {WellLifecycleStatus.PLANNED.value})",
    )
    wells_create.set_defaults(handler=command_wells)
    wells_list = wells_sub.add_parser(
        "list", help="the wells registered in this workspace", parents=[common]
    )
    wells_list.add_argument("--project", default="", help="restrict to this project")
    wells_list.add_argument("--status", default="", help="restrict to this lifecycle state")
    wells_list.set_defaults(handler=command_wells)


def _add_ingest_command(sub: Any, common: list[argparse.ArgumentParser]) -> None:
    """Register the "ingest" command and its options."""
    ingest = sub.add_parser(
        "ingest",
        help="scan a folder: register what changed, extract, classify, index",
        parents=[common],
    )
    ingest.add_argument("root", help="folder of documents to ingest")
    ingest.add_argument("--well", help="associate the documents with this well (id or name)")
    ingest.add_argument(
        "--limit", type=int, default=0, help="process at most N files (0 = no limit)"
    )
    ingest.add_argument(
        "--force", action="store_true", help="reprocess files that the cache says are unchanged"
    )
    ingest.add_argument(
        "--full", action="store_true", help="include per-file results in --json output"
    )
    ingest.add_argument(
        "--promote",
        action="store_true",
        help="after ingesting, promote report-like versions into operations, events, NPT and problems",
    )
    ingest.set_defaults(handler=command_ingest)


def _add_intake_command(sub: Any, common: list[argparse.ArgumentParser]) -> None:
    """Register the local intake queue and explicit registration boundary."""
    intake = sub.add_parser(
        "intake",
        help="queue, preview, disposition, and explicitly register local source files",
        parents=[common],
    )
    actions = intake.add_subparsers(dest="action", required=True)
    add = actions.add_parser(
        "add", help="queue file references and measure their SHA-256", parents=[common]
    )
    add.add_argument("paths", nargs="+", help="supported PDF/XLSX/XLSM/DOCX/CSV/TXT sources")
    add.add_argument("--by", required=True, help="actor recorded for the enqueue action")
    add.set_defaults(handler=command_intake)
    listing = actions.add_parser(
        "list", help="list queued, reviewed, rejected, or registered items", parents=[common]
    )
    listing.add_argument(
        "--status", choices=("QUEUED", "REVIEWED", "REJECTED", "REGISTERED"), default=""
    )
    listing.set_defaults(handler=command_intake)
    preview = actions.add_parser(
        "preview", help="preview local extraction and static eligibility", parents=[common]
    )
    preview.add_argument("item", help="intake item id")
    preview.set_defaults(handler=command_intake)
    decide = actions.add_parser(
        "decide", help="record a human REVIEWED or REJECTED disposition", parents=[common]
    )
    decide.add_argument("item", help="intake item id")
    decide.add_argument("--decision", required=True, choices=("REVIEWED", "REJECTED"))
    decide.add_argument("--by", required=True, help="reviewer identity")
    decide.add_argument("--reason", required=True, help="required disposition reason")
    decide.set_defaults(handler=command_intake)
    register = actions.add_parser(
        "register",
        help="register reviewed bytes with DocumentRegistry; never auto-promotes",
        parents=[common],
    )
    register.add_argument("item", help="reviewed intake item id")
    register.add_argument("--by", required=True, help="actor identity")
    register.add_argument("--reason", required=True, help="why this source is being registered")
    register.add_argument("--well", default="", help="registered well id or exact name (optional)")
    register.set_defaults(handler=command_intake)


def _add_ddr_command(sub: Any, common: list[argparse.ArgumentParser]) -> None:
    """Expose manual DDR authoring and governed review without duplicating domain rules."""
    ddr = sub.add_parser(
        "ddr",
        help="author, inspect, submit, revise and independently review manual DDRs",
        parents=[common],
    )
    actions = ddr.add_subparsers(dest="action", required=True)

    create = actions.add_parser(
        "create", help="create an explicit DRAFT from a JSON snapshot", parents=[common]
    )
    create.add_argument("--well", required=True, help="registered well id or exact name")
    create.add_argument("--content", required=True, help="UTF-8 JSON snapshot file (max 1 MiB)")
    create.add_argument("--by", required=True, help="declared author recorded in provenance")
    create.add_argument("--reason", required=True, help="why this draft is being created")
    create.set_defaults(handler=command_ddr)

    listing = actions.add_parser("list", help="list current DDRs for a well", parents=[common])
    listing.add_argument("--well", required=True, help="registered well id or exact name")
    listing.add_argument("--history", action="store_true", help="include preserved prior revisions")
    listing.set_defaults(handler=command_ddr)

    for name, help_text in (
        ("show", "show one authored DDR and its source-entered activities"),
        ("actions", "show governed review actions currently allowed for one DDR"),
    ):
        view = actions.add_parser(name, help=help_text, parents=[common])
        view.add_argument("report_id", help="DDR report id")
        view.set_defaults(handler=command_ddr)

    compare = actions.add_parser(
        "compare",
        help="compare an explicitly named predecessor and its direct successor (read-only)",
        parents=[common],
    )
    compare.add_argument("predecessor_report_id", help="exact predecessor DDR report id")
    compare.add_argument("successor_report_id", help="exact successor DDR report id")
    compare.add_argument(
        "--format",
        choices=("json", "markdown"),
        help="render an operator-facing export (default output remains the concise comparison)",
    )
    compare.add_argument(
        "--output", type=Path, help="write an atomic export without replacing an existing file"
    )
    compare.add_argument(
        "--overwrite",
        action="store_true",
        help="explicitly replace an existing --output file after the complete export is prepared",
    )
    compare.add_argument(
        "--redact-source-paths",
        action="store_true",
        help=(
            "opt in to a shareable export copy with documented local source-path provenance "
            "redacted; requires --format or --output"
        ),
    )
    compare.set_defaults(handler=command_ddr)

    save = actions.add_parser(
        "save", help="replace a current DRAFT from a complete JSON snapshot", parents=[common]
    )
    save.add_argument("report_id", help="DDR report id")
    save.add_argument(
        "--content", required=True, help="complete UTF-8 JSON snapshot file (max 1 MiB)"
    )
    save.add_argument(
        "--expected-updated-at", required=True, help="timestamp from the last `ddr show`"
    )
    save.add_argument("--by", required=True, help="declared author recorded in provenance")
    save.add_argument(
        "--reason", required=True, help="why this complete draft snapshot is replacing the old one"
    )
    save.set_defaults(handler=command_ddr)

    for name, help_text in (
        ("submit", "submit a DRAFT; operations remain CANDIDATE until independent review"),
        ("revise", "start a new DRAFT revision of a submitted manual report"),
    ):
        operation = actions.add_parser(name, help=help_text, parents=[common])
        operation.add_argument("report_id", help="DDR report id")
        operation.add_argument(
            "--expected-updated-at", required=True, help="timestamp from the last `ddr show`"
        )
        operation.add_argument("--by", required=True, help="declared actor recorded in provenance")
        operation.add_argument(
            "--reason", required=True, help="why this lifecycle action is being taken"
        )
        operation.set_defaults(handler=command_ddr)

    decide = actions.add_parser(
        "decide", help="apply an existing governed review action", parents=[common]
    )
    decide.add_argument("report_id", help="DDR report id")
    decide.add_argument("--well", required=True, help="well scope shown by `ddr show`")
    decide.add_argument(
        "--action", dest="review_action", required=True, help="one action listed by `ddr actions`"
    )
    decide.add_argument("--expected-status", required=True, help="status shown by `ddr show`")
    decide.add_argument(
        "--expected-revision", required=True, type=int, help="revision number shown by `ddr show`"
    )
    decide.add_argument(
        "--expected-updated-at", required=True, help="timestamp shown by `ddr show`"
    )
    decide.add_argument("--by", required=True, help="declared reviewer id; not authenticated")
    decide.add_argument("--reason", required=True, help="required decision reason")
    decide.set_defaults(handler=command_ddr)


def _add_search_command(sub: Any, common: list[argparse.ArgumentParser]) -> None:
    """Register the "search" command and its options."""
    search = sub.add_parser(
        "search", help="search indexed text; every result cites its location", parents=[common]
    )
    search.add_argument(
        "query", help='words or "quoted phrases"; measurements keep their units (10.2 ppg)'
    )
    search.add_argument("--well", help="restrict to one well (id or name)")
    search.add_argument("--type", help="document type, e.g. MUD_REPORT, DDR, DRILLING_PROGRAM")
    search.add_argument("--revision", help="restrict to a revision label")
    search.add_argument("--since", help="documents dated on or after this ISO date")
    search.add_argument("--until", help="documents dated on or before this ISO date")
    search.add_argument("--limit", type=int, default=20, help="maximum results (default 20)")
    search.add_argument(
        "--include-superseded", action="store_true", help="search history, not only what is current"
    )
    search.add_argument(
        "--verify",
        action="store_true",
        help="re-read each hit's source file and report whether the citation still holds",
    )
    search.add_argument(
        "--rebuild", action="store_true", help="rebuild the index from the registry first"
    )
    search.set_defaults(handler=command_search)


def _add_evidence_command(sub: Any, common: list[argparse.ArgumentParser]) -> None:
    """Register the "evidence" command and its options."""
    evidence = sub.add_parser(
        "evidence",
        help="verified evidence for a set of topics, addressed by content",
        parents=[common],
    )
    ev_sub = evidence.add_subparsers(dest="evidence_command", required=True)
    for name, help_text in (
        (
            "query",
            "compose the deterministic evidence package (with --expect: report whether it still holds)",
        ),
    ):
        action = ev_sub.add_parser(name, help=help_text, parents=[common])
        action.add_argument(
            "--topic",
            action="append",
            required=True,
            help="a question (repeatable): each is answered through retrieval",
        )
        action.add_argument("--well", help="this well (id or name); beats --field/--project")
        action.add_argument("--field", help="every well in this field (id or name)")
        action.add_argument("--project", help="every well in this project (id or name)")
        action.add_argument(
            "--source",
            action="append",
            choices=("structured", "document", "knowledge"),
            help="only these source kinds (repeatable)",
        )
        action.add_argument(
            "--lifecycle",
            choices=("current", "history"),
            default="current",
            help="current answers with what is now; history adds the superseded rows",
        )
        action.add_argument("--since", help="records dated on or after this ISO date")
        action.add_argument("--until", help="records dated on or before this ISO date")
        action.add_argument(
            "--limit", type=int, default=0, help="per topic, at most N (0 = no limit)"
        )
        action.add_argument(
            "--expect",
            metavar="IDENTITY",
            help="the identity a stored package carries; re-ask and report FRESH (exit 0) or STALE (exit 1)",
        )
        action.add_argument(
            "--verify",
            action="store_true",
            help="re-read each item's source file and report whether its citation still holds",
        )
        action.set_defaults(handler=command_evidence)


def _add_index_command(sub: Any, common: list[argparse.ArgumentParser]) -> None:
    """Register the "index" command and its options."""
    index = sub.add_parser(
        "index", help="inspect, rebuild or prune the derived search index", parents=[common]
    )
    index_sub = index.add_subparsers(dest="action", required=True)
    for name, help_text in (
        ("status", "report what the index holds and whether it agrees with the registry"),
        ("rebuild", "recompute the whole index from the registry"),
        ("prune", "drop searchable state for superseded versions"),
    ):
        action = index_sub.add_parser(name, help=help_text, parents=[common])
        action.set_defaults(handler=command_index)


def _add_knowledge_command(sub: Any, common: list[argparse.ArgumentParser]) -> None:
    """Register the "knowledge" command and its options."""
    knowledge = sub.add_parser(
        "knowledge",
        help="the facts the corpus asserts: status, rebuild, conflicts, listing, resolution",
        parents=[common],
    )
    knowledge_sub = knowledge.add_subparsers(dest="action", required=True)
    status = knowledge_sub.add_parser(
        "status", help="what is known, and whether it is behind the registry", parents=[common]
    )
    status.set_defaults(handler=command_knowledge)
    rebuild = knowledge_sub.add_parser(
        "rebuild",
        help="re-derive every fact from the stored artefacts (manual notes survive)",
        parents=[common],
    )
    rebuild.add_argument("--well", help="limit the rebuild to documents of this well (id or name)")
    rebuild.add_argument(
        "--dry-run",
        action="store_true",
        help="plan the rebuild and change nothing: what it would write, repair and leave disputed",
    )
    rebuild.set_defaults(handler=command_knowledge)
    conflicts = knowledge_sub.add_parser(
        "conflicts",
        help="values that disagree, with both sides and their sources",
        parents=[common],
    )
    conflicts.add_argument("--well", help="restrict to one well (id or name)")
    conflicts.add_argument("--status", help="conflict status to list (default: open)", default=None)
    conflicts.add_argument(
        "--limit", type=int, default=50, help="maximum conflicts to list (default 50)"
    )
    conflicts.set_defaults(handler=command_knowledge)
    facts = knowledge_sub.add_parser(
        "facts", help="list derived facts for a well, an entity or a document", parents=[common]
    )
    facts.add_argument("--well", help="well this fact belongs to (id or name)")
    facts.add_argument("--entity", help="subject as type:id, e.g. bit:ki-1f4a or formation:frm-2")
    facts.add_argument("--document", dest="document_id", help="facts read from this document id")
    facts.add_argument("--predicate", help="only this property, e.g. mud_weight")
    facts.add_argument("--limit", type=int, default=50, help="maximum facts to list (default 50)")
    facts.add_argument(
        "--include-superseded", action="store_true", help="show what older revisions said too"
    )
    facts.set_defaults(handler=command_knowledge)
    resolve = knowledge_sub.add_parser(
        "resolve",
        help="settle a conflict: keep one value, retire the other (both stay stored)",
        parents=[common],
    )
    resolve.add_argument(
        "conflict_id", help="conflict id, as printed by `drillintel knowledge conflicts`"
    )
    resolve.add_argument("--choose", required=True, help="the knowledge_item id that wins")
    resolve.add_argument(
        "--note", help="why this side was chosen (recorded in the conflict and the audit trail)"
    )
    resolve.add_argument("--by", help="who decided (required; no implicit operator identity)")
    resolve.set_defaults(handler=command_knowledge)


def _add_doctor_command(sub: Any, common: list[argparse.ArgumentParser]) -> None:
    """Register the "doctor" command and its options."""
    doctor = sub.add_parser(
        "doctor",
        help="check SQLite storage before the workspace schema, registry invariants and index",
        parents=[common],
    )
    doctor.set_defaults(handler=command_doctor)


def _add_ai_command(sub: Any, common: list[argparse.ArgumentParser]) -> None:
    """Register the "ai" command and its options."""
    ai = sub.add_parser(
        "ai",
        help="probe the configured model provider; this does not write records",
        parents=[common],
    )
    ai_sub = ai.add_subparsers(dest="action", required=True)
    ai_status = ai_sub.add_parser(
        "status",
        help="probe availability; configuration alone is not success",
        parents=[common],
    )
    ai_status.set_defaults(handler=command_ai_status)


def _add_timeline_command(sub: Any, common: list[argparse.ArgumentParser]) -> None:
    """Register the "timeline" command and its options."""
    timeline = sub.add_parser(
        "timeline",
        help="one well's history, derived from the records and never stored",
        parents=[common],
    )
    timeline.add_argument("--well", help="this well (id or name)")
    timeline.add_argument("--field", help="every well in this field (id or name)")
    timeline.add_argument("--project", help="every well in this project (id or name)")
    timeline.add_argument(
        "--kind",
        action="append",
        help="only these records (repeatable): well, program, procedure, report, operation, event, "
        "npt, problem, lesson",
    )
    timeline.add_argument("--since", help="records dated on or after this ISO date")
    timeline.add_argument("--until", help="records dated on or before this ISO date")
    timeline.add_argument(
        "--include-undated",
        dest="include_undated",
        action="store_const",
        const=True,
        default=None,
        help="with --since/--until, also list the records that carry no date",
    )
    timeline.add_argument(
        "--dated-only",
        dest="include_undated",
        action="store_const",
        const=False,
        help="even without a window, leave out the records that carry no date",
    )
    timeline.add_argument("--limit", type=int, default=0, help="at most N entries (0 = no limit)")
    timeline.set_defaults(handler=command_timeline)


def _add_records_command(sub: Any, common: list[argparse.ArgumentParser]) -> None:
    """Register the "records" command and its options."""
    records = sub.add_parser(
        "records",
        help="the operational tables: list rows, summarise a scope, promote a version",
        parents=[common],
    )
    records_sub = records.add_subparsers(dest="action", required=True)
    for name, help_text in (
        ("list", "the rows a promotion wrote, one table at a time"),
        ("summary", "how many rows of each kind a scope holds, and how many are promoted"),
        ("review", "inspect one well's authoritative records and evidence without writing"),
        ("promote", "turn a document version's tables into operations, events, NPT and problems"),
        (
            "impact",
            "which engineering records consumed a subject, and whether their source is current",
        ),
        (
            "rollup",
            "sum a well's promoted NPT hours into a stored, cited engineering record",
        ),
        (
            "plan-actual",
            "each section's planned numbers beside the ones it achieved, and which side is missing",
        ),
        ("lifecycle", "make an attributed, audited NPT OPEN/CLOSED transition"),
        ("lifecycle-history", "inspect an NPT event's append-only lifecycle history"),
    ):
        action = records_sub.add_parser(name, help=help_text, parents=[common])
        if name == "lifecycle":
            action.add_argument("--id", required=True, help="NPT record id")
            action.add_argument("--status", required=True, choices=("OPEN", "CLOSED"))
            action.add_argument(
                "--expected-status",
                required=True,
                choices=("OPEN", "CLOSED", "UNKNOWN"),
                help="state you observed; protects against a stale transition",
            )
            action.add_argument("--by", required=True, help="actor making the operational decision")
            action.add_argument("--reason", required=True, help="reason for the lifecycle change")
            action.set_defaults(handler=command_records)
            continue
        if name == "lifecycle-history":
            action.add_argument("--id", required=True, help="NPT record id")
            action.set_defaults(handler=command_records)
            continue
        if name == "review":
            action.add_argument("--well", required=True, help="the well to inspect (id or name)")
            action.add_argument(
                "--lifecycle",
                choices=("current", "history"),
                default="current",
                help="current records, or current plus preserved history",
            )
            action.add_argument(
                "--verify-citations",
                action="store_true",
                help="re-read recorded source-file citations through the existing citation auditor",
            )
            action.add_argument(
                "--limit",
                type=int,
                default=0,
                help="at most N returned records (0 = no application-level cap)",
            )
            action.set_defaults(handler=command_records)
            continue
        if name not in (
            "promote",
            "impact",
            "rollup",
            "plan-actual",
            "lifecycle",
            "lifecycle-history",
        ):
            action.add_argument(
                "--table",
                choices=sorted(_LIST_COLUMNS),
                default="npt",
                help="which operational table to read (default: npt)",
            )
        action.add_argument("--well", help="restrict to this well (id or name)")
        action.add_argument("--field", help="restrict to this field (id or name)")
        action.add_argument("--project", help="restrict to this project (id or name)")
        if name == "impact":
            # A read-only inspection: a subject to look up, and one flag to ignore superseded
            # records.  No mutation, no recomputation, no re-index (ADR-0016).
            action.add_argument(
                "subject",
                help='the subject key, e.g. "well:<id>|property:mud_weight|state:ACTUAL"',
            )
            action.add_argument(
                "--current-only",
                action="store_true",
                help="only records nobody has superseded",
            )
            action.set_defaults(handler=command_records)
            continue
        if name == "rollup":
            # A write, and the only one in this group that produces an engineering number.  It takes
            # no inputs of its own: the total is the promoted rows', and --supersedes is how a person
            # says a stored result is being replaced, because nothing here decides that on its own.
            action.add_argument(
                "--supersedes",
                default="",
                help="the calculation id this run replaces (marks it SUPERSEDED, keeps it readable)",
            )
            action.add_argument(
                "--by",
                default="cli",
                help="actor identity recorded on a newly stored calculation (default: cli)",
            )
            action.set_defaults(handler=command_records)
            continue
        if name == "plan-actual":
            # A read, and a scoped one: the comparison is always about a well's sections, so the
            # scope flags above are the whole input.  ``--program`` and ``--section`` narrow it
            # further for a reviewer reopening one revision or one hole.
            action.add_argument(
                "--program", default="", help="compare against this programme id, current or not"
            )
            action.add_argument("--section", default="", help="only this section id")
            action.add_argument(
                "--metric",
                default="",
                help=f"only this metric ({', '.join(m.label for m in PLAN_ACTUAL_METRICS)})",
            )
            action.set_defaults(handler=command_records)
            continue
        if name != "summary":
            action.add_argument("--since", help="records dated on or after this ISO date")
            action.add_argument("--until", help="records dated on or before this ISO date")
            action.add_argument("--status", help="only rows in this confirmation state")
            action.add_argument("--category", help="the category or type token, e.g. stuck_pipe")
            action.add_argument(
                "--cause", help="root-cause state: KNOWN, INFERRED, UNKNOWN, CONFLICTED"
            )
            action.add_argument("--limit", type=int, default=50, help="at most N rows (default 50)")
        if name == "list":
            action.add_argument(
                "--lifecycle-status",
                choices=("OPEN", "CLOSED", "UNKNOWN"),
                default="",
                help="filter NPT event lifecycle independently of confirmation status",
            )
            action.add_argument(
                "--include-history",
                action="store_true",
                help="include superseded mud source versions (current mud reports are shown by default)",
            )
        if name == "promote":
            action.add_argument(
                "--document", help="promote one document id instead of a whole scope"
            )
            action.add_argument(
                "--version", help="the version of that document (default: the current one)"
            )
            action.add_argument(
                "--include-unsupported",
                action="store_true",
                help="visit evidence-only classifications and report UNSUPPORTED instead of omitting them",
            )
        action.set_defaults(handler=command_records)


def _add_fields_command(sub: Any, common: list[argparse.ArgumentParser]) -> None:
    """Register the "fields" command and its options."""
    fields = sub.add_parser(
        "fields",
        help="the field's numbers: hours, occurrences, affected wells, offset candidates",
        parents=[common],
    )
    fields_sub = fields.add_subparsers(dest="action", required=True)
    fields_list = fields_sub.add_parser(
        "list", help="the fields this workspace knows", parents=[common]
    )
    fields_list.set_defaults(handler=command_fields)
    for name, help_text in (
        ("summary", "hours, records and occurrences for one field or project"),
        ("offsets", "other wells whose records say the same kind of thing happened"),
        (
            "decision",
            "the deterministic decision pack: execution, economics, risk, learning, "
            "patterns, calculations, evidence and limitations for one scope",
        ),
        (
            "compare",
            "the deterministic cross-well comparison pack: per-metric values with "
            "comparability, basis, evidence and limitations for two or more wells",
        ),
    ):
        action = fields_sub.add_parser(name, help=help_text, parents=[common])
        if name == "decision":
            action.add_argument("--well", help="this well (id or name)")
            action.add_argument("--field", help="this field (id or name)")
            action.add_argument("--project", help="every field in this project (id or name)")
            action.add_argument("--since", help="count records dated on or after this ISO date")
            action.add_argument("--until", help="count records dated on or before this ISO date")
            action.add_argument(
                "--detail",
                type=int,
                default=1,
                help="0 = headline sections only; 1 = include bounded rollups (default 1)",
            )
            action.add_argument(
                "--evidence-limit",
                type=int,
                default=10,
                help="at most N sampled row ids per evidence reference (default 10)",
            )
        elif name == "compare":
            action.add_argument(
                "--well",
                action="append",
                default=[],
                help="a subject well (id or name); repeat for at least two",
            )
            action.add_argument(
                "--anchor",
                help="anchor well (id or name): with no --offsets, candidates are "
                "discovered through the recorded overlap of offset_candidates",
            )
            action.add_argument(
                "--offsets",
                action="append",
                default=[],
                help="an offset well (id or name); repeat as often as needed",
            )
            action.add_argument("--since", help="count records dated on or after this ISO date")
            action.add_argument("--until", help="count records dated on or before this ISO date")
            action.add_argument(
                "--detail",
                type=int,
                default=1,
                help="0 = headline sections only; 1 = include bounded rollups (default 1)",
            )
            action.add_argument(
                "--evidence-limit",
                type=int,
                default=10,
                help="at most N sampled row ids per evidence reference (default 10)",
            )
            action.add_argument(
                "--offset-limit",
                type=int,
                default=10,
                help="at most N discovered offset candidates (default 10)",
            )
        elif name == "offsets":
            action.add_argument(
                "--well", required=True, help="the well to find offsets for (id or name)"
            )
            action.add_argument(
                "--everywhere",
                action="store_true",
                help="look beyond this field: an offset that learned something elsewhere still counts",
            )
            action.add_argument(
                "--limit", type=int, default=10, help="at most N candidates (default 10)"
            )
        else:
            action.add_argument("--field", help="this field (id or name)")
            action.add_argument("--project", help="every field in this project (id or name)")
            action.add_argument("--since", help="count records dated on or after this ISO date")
            action.add_argument("--until", help="count records dated on or before this ISO date")
        action.set_defaults(handler=command_fields)

    report = fields_sub.add_parser(
        "report",
        help="a deterministic engineering report (HTML export and JSON) from the "
        "decision pack or the comparison pack",
        parents=[common],
    )
    report.add_argument(
        "--well",
        action="append",
        default=[],
        help="a subject well (id or name); one well is a decision report, two or more a comparison",
    )
    report.add_argument(
        "--anchor",
        help="anchor well (id or name); with no --offsets, candidates are discovered",
    )
    report.add_argument(
        "--offsets",
        action="append",
        default=[],
        help="an offset well (id or name); requires --anchor",
    )
    report.add_argument("--since", help="count records dated on or after this ISO date")
    report.add_argument("--until", help="count records dated on or before this ISO date")
    report.add_argument(
        "--detail",
        type=int,
        default=1,
        help="0 = headline sections only; 1 = include bounded rollups (default 1)",
    )
    report.add_argument(
        "--evidence-limit",
        type=int,
        default=10,
        help="at most N sampled row ids per evidence reference (default 10)",
    )
    report.add_argument(
        "--offset-limit",
        type=int,
        default=10,
        help="at most N discovered offset candidates (default 10)",
    )
    report.add_argument(
        "--output",
        help="write a standalone HTML report to this path; does not change report identity",
    )
    report.add_argument(
        "--verify-citations",
        action="store_true",
        help="re-read retrieval-eligible sample citations; omitted from the default JSON report",
    )
    report.set_defaults(handler=command_fields)


def _add_analyze_command(sub: Any, common: list[argparse.ArgumentParser]) -> None:
    """Register the "analyze" command and its options."""
    analyze = sub.add_parser(
        "analyze",
        help="one typed answer from the fixed analyst question catalog "
        "(well_profile, npt_summary, ..., well_comparison)",
        parents=[common],
    )
    analyze.add_argument(
        "--question",
        help="the catalog question id to answer; use --list-questions to see them all",
    )
    analyze.add_argument(
        "--list-questions",
        action="store_true",
        help="print the question catalog (params, scope, output, evidence, lifecycle, missing) and exit",
    )
    analyze.add_argument(
        "--well",
        action="append",
        default=[],
        help="a well (id or name); repeat twice or more for well_comparison",
    )
    analyze.add_argument("--field", help="this field (id or name)")
    analyze.add_argument("--project", help="this project (id or name)")
    analyze.add_argument(
        "--anchor", help="anchor well (id or name), required for offset_comparison"
    )
    analyze.add_argument(
        "--offsets",
        action="append",
        default=[],
        help="an offset well (id or name); repeat as often as needed",
    )
    analyze.add_argument("--since", help="count records dated on or after this ISO date")
    analyze.add_argument("--until", help="count records dated on or before this ISO date")
    analyze.add_argument(
        "--detail",
        type=int,
        default=1,
        help="0 = headline sections only; 1 = include bounded rollups (default 1)",
    )
    analyze.add_argument(
        "--evidence-limit",
        type=int,
        default=10,
        help="at most N sampled row ids per evidence reference (default 10)",
    )
    analyze.add_argument(
        "--offset-limit",
        type=int,
        default=10,
        help="at most N discovered offset candidates (default 10)",
    )
    analyze.set_defaults(handler=command_analyze)


def _add_patterns_command(sub: Any, common: list[argparse.ArgumentParser]) -> None:
    """Register the "patterns" command and its options."""
    patterns = sub.add_parser(
        "patterns",
        help="recurring problems: find them, snapshot them, re-check a snapshot",
        parents=[common],
    )
    patterns_sub = patterns.add_subparsers(dest="action", required=True)
    for name, help_text in (
        ("find", "the groupings the records support right now"),
        ("snapshot", "store those groupings as reviewable records"),
        ("list", "the snapshots already stored"),
    ):
        action = patterns_sub.add_parser(name, help=help_text, parents=[common])
        action.add_argument("--field", help="this field (id or name)")
        action.add_argument("--project", help="every field in this project (id or name)")
        if name != "list":
            action.add_argument(
                "--min-occurrences",
                type=int,
                default=2,
                help="how many rows make a pattern (default 2)",
            )
            action.add_argument(
                "--min-wells", type=int, default=2, help="how many wells must share it (default 2)"
            )
            action.add_argument("--since", help="count records dated on or after this ISO date")
            action.add_argument("--until", help="count records dated on or before this ISO date")
            action.add_argument(
                "--limit", type=int, default=50, help="at most N groupings (default 50)"
            )
        if name == "snapshot":
            action.add_argument("--by", help="who asked for the snapshot (recorded as detected_by)")
        if name == "list":
            action.add_argument(
                "--status", help="only snapshots in this state (CANDIDATE, CONFIRMED...)"
            )
            action.add_argument(
                "--stale-only", action="store_true", help="only snapshots the records moved"
            )
            action.add_argument(
                "--limit", type=int, default=50, help="at most N snapshots (default 50)"
            )
        action.set_defaults(handler=command_patterns)
    for name, help_text in (
        ("stale", "read-only re-check of a snapshot's own query"),
        ("mark-stale", "explicitly record the first observed stale state"),
        ("confirm", "record that a person reviewed a snapshot"),
        ("recommend", "propose advice from a snapshot, for a person to decide"),
    ):
        action = patterns_sub.add_parser(name, help=help_text, parents=[common])
        action.add_argument("pattern", help="the pattern id, as `patterns list` prints it")
        if name == "confirm":
            action.add_argument(
                "--status", default="CONFIRMED", help="the state to record (default: CONFIRMED)"
            )
            action.add_argument("--by", help="who decided (required)")
            action.add_argument("--reason", help="why, when rejecting")
        if name == "recommend":
            action.add_argument("--statement", help="what to do differently (required)")
            action.add_argument("--reason", help="why, from the records that support it")
        action.set_defaults(handler=command_patterns)


def _add_lessons_command(sub: Any, common: list[argparse.ArgumentParser]) -> None:
    """Register the "lessons" command and its options."""
    lessons = sub.add_parser(
        "lessons",
        help="lessons learned, best practices and the evidence under them",
        parents=[common],
    )
    lessons_sub = lessons.add_subparsers(dest="action", required=True)
    for name, help_text in (
        ("list", "the lessons this workspace holds, with their state"),
        ("practices", "the best practices promoted out of them"),
        ("counts", "how many lessons, practices and recommendations are in each state"),
    ):
        action = lessons_sub.add_parser(name, help=help_text, parents=[common])
        action.add_argument("--field", help="this field (id or name)")
        action.add_argument("--project", help="every field in this project (id or name)")
        if name != "counts":
            action.add_argument("--well", help="restrict to this well (id or name)")
            action.add_argument("--status", help="only rows in this lifecycle state")
            action.add_argument("--limit", type=int, default=50, help="at most N rows (default 50)")
            action.add_argument(
                "--include-superseded", action="store_true", help="show what earlier revisions said"
            )
        if name == "list":
            action.add_argument(
                "--approved-only", action="store_true", help="only lessons somebody has approved"
            )
            action.add_argument(
                "--unapproved", action="store_true", help="only the ones still waiting on a review"
            )
            action.add_argument("--search", help="substrings of the title, lesson or observation")
        action.set_defaults(handler=command_lessons)
    show = lessons_sub.add_parser(
        "show", help="one lesson, with the records behind it", parents=[common]
    )
    show.add_argument("lesson", help="the lesson id, as `lessons list` prints it")
    show.set_defaults(handler=command_lessons)


def build_parser() -> argparse.ArgumentParser:
    # The top-level parser gets its *own* instance of the shared options.  ``set_defaults`` does
    # not merely record a namespace default - it rewrites ``action.default`` on any matching action
    # object, and ``parents=`` shares those very objects with every parser built from the same
    # parent.  Reusing one instance here would therefore push the real defaults straight back into
    # the subparsers and silently undo the ``SUPPRESS`` that keeps them from clobbering a value
    # given before the subcommand.
    parser = argparse.ArgumentParser(
        prog="drillintel",
        description="Drilling Intelligence - document registry, search and diagnostics (local-first).",
        parents=[_common()],
    )
    # The real defaults live here, not in ``_common()`` - see its docstring for why a default there
    # would be discarded by whichever subparser runs next.
    parser.set_defaults(config=None, workspace=None, json=False, debug=False)
    common = _common()
    parser.add_argument("--version", action="store_true", help="print the version and exit")
    sub = parser.add_subparsers(dest="command")
    _add_config_command(sub, common)
    _add_mineru_command(sub, common)
    _add_version_command(sub, common)
    _add_workspace_command(sub, common)
    _add_wells_command(sub, common)
    _add_ingest_command(sub, common)
    _add_intake_command(sub, common)
    _add_ddr_command(sub, common)
    _add_ddr_candidates_command(sub, common)
    _add_search_command(sub, common)
    _add_evidence_command(sub, common)
    _add_index_command(sub, common)
    _add_knowledge_command(sub, common)
    _add_doctor_command(sub, common)
    _add_ai_command(sub, common)
    _add_timeline_command(sub, common)
    _add_records_command(sub, common)
    _add_fields_command(sub, common)
    _add_analyze_command(sub, common)
    _add_patterns_command(sub, common)
    _add_lessons_command(sub, common)
    add_program_procedure_commands(sub, common)

    return parser


def main(argv: list[str] | None = None) -> int:
    """Entry point: parse, run one command, turn domain errors into a message and an exit code."""
    parser = build_parser()
    args = parser.parse_args(argv)
    if getattr(args, "version", False) and not getattr(args, "command", None):
        return command_version(args)
    handler = getattr(args, "handler", None)
    if handler is None:
        parser.print_help()
        return 2
    global _DATA_STREAM  # noqa: PLW0603 - see _data_stream(): one command, one stream
    if getattr(args, "json", False):
        # stdout carries the document; everything else a command or a library prints goes to
        # stderr, where it belongs and where a pipeline will not try to parse it.
        _DATA_STREAM = sys.stdout
        try:
            with contextlib.redirect_stdout(sys.stderr):
                return int(handler(args))
        except DrillingIntelligenceError as exc:
            # A caller that asked for a document gets a document even when the answer is "no": the
            # message and the hint the text path prints, on stdout, with a non-zero exit code.  A
            # traceback on the stream a script is parsing is the one thing --json promises to avoid.
            _emit(exc.to_dict() | {"ok": False}, as_json=True, lines=[f"error: {exc}"])
            return 1
        except KeyboardInterrupt:  # pragma: no cover - interactive only
            print("interrupted", file=sys.stderr)
            return 130
        except Exception as exc:
            if getattr(args, "debug", False):
                raise
            # The same rule as the text path, including the same concession: an unexpected failure
            # is named in one line and ``--debug`` is how a developer gets the stack.
            _emit(
                {"ok": False, "error": type(exc).__name__, "message": str(exc)},
                as_json=True,
                lines=[],
            )
            return 1
        finally:
            _DATA_STREAM = None
    try:
        return int(handler(args))
    except DrillingIntelligenceError as exc:
        print(f"error: {exc}", file=sys.stderr)
        if exc.hint:
            print(f"hint: {exc.hint}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:  # pragma: no cover - interactive only
        print("interrupted", file=sys.stderr)
        return 130
    except Exception as exc:
        if getattr(args, "debug", False):
            raise
        print(f"error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":  # pragma: no cover - the module is run through the entry point
    raise SystemExit(main())
