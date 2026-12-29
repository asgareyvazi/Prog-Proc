# Architecture decisions

Records of decisions that the code already depends on. Each entry exists because
something in the tree cites it — a comment, a dependency block, a migration — so the
rule is: no dependency, schema or runtime choice changes without an ADR here.

Numbering is stable; ADR-0001 is reserved for the founding decision (a local-first,
well-centric platform where every extracted number cites its source), which is what the
project description in `README.md` restates.

---

## ADR-0002 — Python floor 3.11, product target 3.14

**Status:** accepted (2026-09-05)

**Context.** The platform has to run on engineer laptops and CI images that do not all
ship the same interpreter, while the product is targeted at the current CPython release
for speed and `typing` features.

**Decision.** Ship a floor of CPython 3.11 and treat 3.14 as the target runtime. Code
must not use syntax or stdlib features newer than 3.11 — which in practice means
`StrEnum`, `tomllib`, `X | None` unions and `datetime.UTC` are in, and anything newer is
deferred until the floor moves. `parse_decimal`, not `float()` on a locale-dependent
string, is why the floor matters at all: numeric parsing is centralised precisely so it
behaves identically on every interpreter we support.

**Consequences.** Two runtimes are exercised in CI as the floor moves. `sqlite3.Cursor`
gained context-manager support in 3.12, so a `connect` event handler that uses one
breaks on the floor (it did, and `database/session.py` now closes the cursor by hand).

## ADR-0003 — SQLite is the system of record; the index is disposable

**Status:** accepted (2026-09-05)

**Context.** Everything must work offline on a rig laptop with a folder of PDFs, XLSX and
DOCX files, no server, and no installer for a database daemon. Retrieval needs ranked
full-text search (with vector search as a deferred, optional extension).

**Decision.** One SQLite file per workspace under `.drillintel/database/` is the source of
truth: documents, versions, extractions, provenance, knowledge, skills, calculations and
the audit trail. The search index is a **separate** SQLite file (`index/search_index.db`,
BM25-ranked, with FTS5 as an optional candidate-acceleration pass when the SQLite build
provides it; vector search via `sqlite-vec` is not part of the index) that is rebuilt from
the record database and therefore carries no migrations and no authority.

**Consequences.** Backing up a workspace is copying a directory. A corrupt or stale index
costs a rebuild, not data. WAL mode and `PRAGMA foreign_keys=ON` are set per connection.
Multi-writer concurrency is out of scope by design; `busy_timeout` covers the realistic
case of a UI and a pipeline touching the same file.

## ADR-0004 — Alembic owns the schema; identifiers are portable

**Status:** accepted (2026-09-05)

**Context.** The platform currently supports SQLite workspaces only. PostgreSQL is a future
possibility, not a supported or qualified backend. Silent `create_all()` in production is
how schemas drift apart from the code that reads them.

**Decision.** Alembic is the only writer of schema; `create_all()` exists for tests that
want a throwaway database, and `ensure_schema()` runs the migration chain when a
workspace is opened (idempotently — a second call reports `already-current`). A schema
change requires a revision *and* a note in this file. `alembic.ini` deliberately contains
no URL: the URL comes from settings, or from the engine handed to Alembic through
`config.attributes["engine"]`, so a migration always runs against the file the
application opens. Primary keys are application-generated strings (`core/ids.py`) rather
than dialect-specific serials, and offline mode (`upgrade --sql`) stays working so a DBA
can review a migration before running it.

**Support boundary.** PostgreSQL is **NOT QUALIFIED and not a currently supported backend**.
The portability choices below are design intent only; they do not establish compatibility.
There is no service-backed PostgreSQL workflow, and no PostgreSQL migration, data, concurrency,
Doctor, downgrade, or offline qualification is claimed. Do not point production data at a
PostgreSQL URL. Enabling it requires a dedicated disposable service job and the complete
migration/data qualification matrix.

**Consequences.** `migrations/env.py` is small and boring, which is the point. Drift is a
CI failure: `schema_diff()` compares live tables with ORM metadata, and a test asserts it
comes back empty. This guarantee currently applies to SQLite only.

## ADR-0005 — Own the AI seams; talk to Ollama over HTTP

**Status:** accepted (2026-09-05)

**Context.** Summarisation, clause extraction and embedding are useful, but they must be
strictly optional: the platform has to be fully functional with no model present, and a
model must never be able to invent an engineering number.

**Decision.** Define our own `LLMProvider`, `EmbeddingProvider` and `VectorStore`
protocols and implement them with `httpx` against a local Ollama. No heavyweight agent
or RAG framework is taken as a dependency; `chromadb` and `rank-bm25` were rejected
because SQLite already gives us both jobs with less to install and less to trust. AI
output is an *input to validation*, not a result: any proposed label or relation must
satisfy the same contracts the deterministic path does (e.g.
`DeterministicClassifier.validate` accepts only taxonomy members) and must carry
provenance or be discarded.

**Implementation status (corrected 2026-09-29).** This ADR records a decision, and the decision
stands; the protocols it names were never written. There is no `LLMProvider`, `EmbeddingProvider`
or `VectorStore` anywhere in `src/`, nothing reads `settings.ai`, and the startup capability probe
`[ai] capability_probe` describes is performed by no code. The seam is configuration and error
types only, so it stays a planned capability rather than an optional feature.

This paragraph also used to state that `[ai] provider = "none"` is the default in development
configuration. That was wrong and is corrected rather than left to mislead: the shipped
`configs/development.toml` and the `AiSettings` dataclass both default to `"ollama"`. The value is
inert - no adapter reads it - and the section is labelled NOT YET WIRED in the shipped file, but
the honest statement is that the default is a name no code resolves, not that AI is off.

**Consequences.** Model swaps are a config change. Tests never need a model: the suite
runs the deterministic path and asserts the AI-free result is usable. The cost is that we
maintain small amounts of plumbing (timeouts, retries, embedding dimension checks) that a
framework would own.

**Implementation status (2026-10-17).** The 2026-09-29 paragraph describes that date and
is not rewritten. ADR-51 is the later implementation. `LLMProvider` and `EmbeddingProvider`
now exist. An Ollama adapter reads `settings.ai`. `drillintel ai status` performs the
`/api/tags` probe when `capability_probe` is true. `VectorStore` exists as a protocol whose
only object reports that no vector store is implemented. The default provider name is still
`ollama`. That name is still not availability: `doctor` does not probe, and
`openai-compatible` still sends no request.

## ADR-0006 — Document intelligence: thin, inspectable engines; MinerU optional

**Status:** accepted (2026-09-05)

**Context.** The corpus is real drilling paperwork: text PDFs, scanned PDFs, workbooks
with hidden sheets and formulas, Word reports with headings, CSV logs. The platform must
explain any extracted number, and a scanned PDF must be reported as unread rather than
guessed at. A general-purpose layout model is attractive but heavy, GPU-leaning, and
produces confident nonsense on images it cannot read.

**Decision.** Four small engines behind a router — PyMuPDF (text PDFs), openpyxl with a
double pass so formulas and cached values coexist, python-docx for an ordered body walk,
and a line-cited reader for text/CSV — each producing the same normalized artefact with
per-element provenance (page/block/bbox, sheet/cell, heading/paragraph, line range). All
extraction is rule-driven where a number is involved: a limit is not a design value, EMW
is not MW, and both are asserted in tests. MinerU is an **optional** engine for scans
only, invoked as a subprocess or over HTTP with `pipeline` (CPU) as the honest default
profile, with its own timeout and a `ParserUnavailableError` when absent. Extraction
confidence and the missing-text diagnostic are surfaced in the UI rather than hidden
behind a label.

Phase-0 domain model, in one sentence: a workspace contains wells; a document is an
identity (workspace-relative path) with content-addressed versions, exactly one current
version, supersede/duplicate links, and an extraction artefact with its provenance; a
run and an audit row record what happened and why. Removal from a folder is a *state* of
a document, never a deletion of its record.

**Consequences.** Zero model downloads for the whole ingestion path: the default install
is the parser, persistence and transport libraries declared in `pyproject.toml` and nothing
that needs a GPU. Anything a reviewer questions maps to a location in a
file, which is what makes the platform usable for engineering decisions. MinerU's licence
is Apache-2.0 with additional terms (attribution if offered as an online service; a
separate commercial licence only past 100M MAU or $20M/month, neither of which applies
here) — recorded so the next reader does not have to re-litigate it.

**Current runtime/license addendum (reviewed 2026-11-08; initial audit 2026-10-20).** The optional MinerU 4.1.7
runtime was installed and exercised in an isolated environment during the
current mission; it is not a core dependency and CI does not install it. The
upstream [MinerU license](https://github.com/opendatalab/MinerU/blob/master/LICENSE.md)
contains Apache-2.0 terms plus additional conditions, including service and
commercial-use language. The older threshold note above is a transcription of
that source, **not** a legal determination that any condition does or does not
apply. Re-read the license version shipped with the exact runtime and obtain
appropriate review for the intended deployment.

**No-implicit-model-fetch policy (2026-10-20 engineering expansion).** Prog-Proc's
MinerU integration defaults `MINERU_MODEL_SOURCE=local`; missing local model files
cause the requested parse/qualification attempt to fail instead of downloading
models. An operator can opt into a remote model source in the `mineru.model_source`
setting; that is an explicit network-policy decision. `drillintel mineru validate`
checks the local runtime without inspecting/downloading models or uploading a
document. Its separate synthetic OCR option pins local CLI, Basic tier and ONNX;
metrics are emitted only after inference and remain fixture-scoped. This policy
does not qualify OCR accuracy or authorize any deployment.

---

## ADR-0007 — The document core's invariants live in the schema, the repository and the checker

**Status:** accepted (2026-09-05)

**Context.** Phase-0 review found four places where a correct-looking system could store a
wrong one: the extraction cache was consulted only *after* the full parse (so it saved
nothing and could serve an artefact produced by a different extractor); `reprocess()` hashed
`document.sha256` instead of the file (so a changed file was recorded as unchanged);
"exactly one current version" was a convention with nothing behind it, and version numbers
were allocated by `max(version_number) + 1`, which two writers can both pick; a
workbook over its cell budget returned a partial sheet that looked complete, and
`st_ctime` was stored under the name `file_created_at`, which it is not on any platform.

**Decision.** Each invariant goes to the layer that can actually hold it:

*   **Routing before the cache.** `registry.register` builds a context, asks the router to
    `route` (a bounded probe: `extraction.pdf_probe_pages` pages, never a full parse), and
    only then looks the key up - `content_sha256` + extractor id + extractor version +
    config hash over the *options that change the artefact*. A hit copies the stored
    artefact and never enters an extractor; the routing decision is stored with the version
    either way, so provenance does not depend on the cache being warm.
*   **The cache is its own table.** `extraction_cache` holds one row per key
    (`uq_extraction_cache_key`) pointing at the `extraction` row to reuse, with
    `document_version_id` deliberately outside the key so one artefact may serve many
    versions; the write is a savepoint upsert, so the loser of a concurrent insert reuses
    the winner instead of failing the run.
*   **Current version, three ways.** A partial unique index
    (`unique (document_id) where is_current`) makes two current versions impossible; a real
    `deferrable` foreign key from `document.current_version_id` (rebuilt through
    `batch_alter_table` on SQLite, added directly elsewhere) makes a dangling pointer
    impossible in the same transaction; and `database.integrity.check_current_version_invariants`
    reports the three-table statement the schema cannot express - exposed as
    `DocumentRepository.check_current_version_invariants()` and
    `require_current_version_invariants()`, which the ingestion path and the migration tests
    call. Nothing here is SQLite-specific, because the system of record moves.
*   **Version numbers are claimed, not computed.** `create_version` allocates under the
    existing `(document_id, version_number)` unique constraint and retries on
    `IntegrityError` within a savepoint, bounded by `MAX_VERSION_NUMBER_ATTEMPTS`. Sequential
    numbering is preserved; nothing is loosened to avoid the race, and the supersede
    back-link is written by the repository so a caller cannot forget it.
*   **Sources of truth on disk.** `reprocess`/`register` hash the *file*; a missing or
    unreadable file is an error with no version written. The durable reference is the
    canonical workspace-relative path (`document_version.source_relative_path`, `/`-separated,
    normalised), with the absolute path kept for convenience only, so a relocated workspace
    still resolves and still verifies. `st_ctime` is `fs_metadata_changed_at`, documented as
    "metadata change" and never used as a document revision date; a genuine creation time is
    stored only where the platform reports one.
*   **Limits are reported, not hidden.** The Excel reader keeps `max_sheets`/`max_cells` and
    emits `EXTRACTION_TRUNCATED: max_cells=N in sheet ...`, storing `truncated`,
    `cells_read`/`cells_skipped` per sheet in the artefact metadata, so a partial extraction
    can never be mistaken for a complete one; the two-pass read is bounded by
    `excel_max_bytes` because openpyxl cannot give values and formulas in one load.
    A PDF probe that samples says so in `DocumentComplexity.reasons`.

**Consequences.** `tests/integration/test_extraction_cache.py` can assert the *performance*
property in the same breath as correctness (parser call counts on the second run), and the
invariant tests deliberately break the rules with raw SQL to prove the checker names each
failure mode. Migration 0002 repairs data before constraining it - highest version number
wins, pointer follows, relative paths backfilled from the document identity, cache entries
backfilled from the artefacts that already exist - and is round-trip tested against a
populated 0001 database, downgrade included.


---

## ADR-0008 — Knowledge is derived facts that cite their source; a conflict is data, never a decision

**Status:** accepted (2026-09-06)

**Context.** Ingestion could already answer "what did the corpus say", and that turned out not to be
the question anyone asks first. The question is "what is the mud weight in this hole", and three
ways of answering it are all wrong in different ways: keep the number in a summary field (it detaches
from the evidence and from any later revision), let the newest write win (a safety-relevant
discrepancy becomes a stale row nobody can find), or let a model read the documents (an answer nobody
can argue with, because it has no source). The knowledge layer also has to survive being wrong: a
parser that mis-reads a sheet must be fixable by re-deriving from what was stored, without re-running
extraction and without touching what a person typed.

**Decision.**

*   **Facts, not documents, are the unit of knowledge.** One fact is a subject, a predicate, the
    value as written, the value normalised, a validity window, a status and provenance. It is stored
    in ``knowledge_item``, which migration 0003 widens with those columns rather than adding a table
    per entity type - a well, a hole section, a bit and a document version are addressed by the same
    ``(entity_type, entity_id)`` pair a ``knowledge_relation`` edge carries, so facts and edges are
    walked together.
*   **The payload is the fact, the columns are its index, and the registry owns the lifecycle.**
    ``payload`` holds what the source said and is rewritten only by a write of the fact itself;
    ``status``/``superseded_by``/``origin``/the id columns are what the repository decided and are
    therefore read back from the columns (:meth:`KnowledgeFact.from_item`'s ``column`` helper), with
    ``set_status`` appending its explanation to ``payload["status_note"]``. Reading the payload first
    - which is what this layer did until the read paths were tested - printed a disputed value as
    ``ACTIVE``, and offered the retired side of a settled argument as the answer.
*   **Identity is content-addressed, so a rebuild is a no-op.** ``fact_id_for(version, lookup_key,
    original_value)`` keys a row on ``(document_version_id, subject_type:subject_id|property:P|state:PLANNED|ACTUAL,
    wording)``, and a write reports ``CREATED``/``UPDATED``/``UNCHANGED``. ``PLANNED`` never collides
    with ``ACTUAL``: a plan that differs from the record is not a contradiction, and a conflict list
    full of them is a list nobody reads.
*   **Derivation reads the stored artefact, never the file.** ``KnowledgeExtractionService`` takes
    ``extraction.document_json`` and turns its ``extracted_fields`` into facts - so a rebuild a year
    later gives the same answer, an offline workspace needs no MinerU, and no model is anywhere in
    the path. ``facts_for_payload`` is a pure function for the same reason: "what would this document
    assert" needs no database.
*   **Provenance is a storage invariant.** ``put_fact`` refuses an ``EXTRACTED`` fact with no
    provenance; a field the extractor left uncited is reported in ``SyncResult.warnings`` and
    quarantined in the artefact instead of being stored or dropped. ``MANUAL`` facts are the one case
    with no provenance, are never ``is_source_derived``, and are the one rows ``knowledge rebuild``
    leaves alone - which is what makes a repair command not a data-loss command.
*   **A subject is looked up, never invented.** One document classification describes exactly one
    entity type, and that table is checked for uniqueness at import. A document filed under a well
    asserts things about that well; one that names a well in a field asserts them about the well it
    named, with a ``DOCUMENT_MENTIONS_WELL`` edge carrying that field's provenance so the inference
    stays traceable; one that names nothing asserts them about the entity its kind describes, keyed
    deterministically to the version. Types that have a table of their own - a well, a hole section,
    a document - are refused a placeholder, because inventing one would put a second source of truth
    in front of the same name.
*   **A conflict needs two sources and is then data.** Detection compares values in canonical units
    through ``core.units``: same unit, tolerance is float noise; different units, tolerance is the
    precision the coarser source wrote (half its last decimal place, ceiling 2%), because
    "1222 kg/m3" and "10.2 ppg" are one mud and a platform that reported that as a dispute would be
    reporting a unit conversion. Two values inside one revision are ``ambiguous_within_source``, and
    so is a property every source states as the same *set* of values (a table with a depth per row) -
    counted, named, and not put in front of a reviewer as an argument. Otherwise every side is stored,
    every side is marked ``CONFLICTED``, and the conflict row records the candidates, the compare
    unit and the ranking basis. Nothing is chosen.
*   **Deciding is a separate, recorded act.** ``resolve`` is the only path that picks a side: the
    chosen fact becomes ``ACTIVE``, the others ``RETIRED`` (kept, citable), the conflict keeps its
    candidates as it was at that moment, an audit event names who decided, and the key is re-compared
    so the marking catches up. ``clear_conflict`` deletes only rows still ``OPEN`` - a row carrying a
    human decision is the record of that decision, and detection re-runs for many reasons.
*   **Only the current revision answers.** Reads hold ``SUPERSEDED`` and ``RETIRED`` back until a
    caller asks for history (``include_superseded``), the fact's ``revision`` is stamped from the
    registry's version number rather than trusted from the payload, and superseding keeps the
    document's *current* version answering - re-deriving an old revision must not move the answer
    backwards. ``status`` reports the two drift numbers a workspace can act on: current versions with
    no facts, and facts citing a version that is no longer current; it recommends a rebuild only
    when a rebuild would fix what it found.
*   **The index carries claims, not state.** Fact chunks are written by the same pass from the same
    authoritative rows, outrank prose, and render their locator through the one ``SourceLocator.ref``
    the document chunks use, so a hit and a fact listing cite identically. Lifecycle status is
    deliberately absent from indexed text: a marking pass does not rewrite the sidecar, and text that
    disagrees with the registry is worse than text that says less.

**Consequences.** A dispute is visible wherever a person might look: ``knowledge conflicts`` lists it,
``knowledge status`` counts it, and ``doctor`` - which checks that the structures agree, and found no
reason to care about an argument until now - reports an unresolved conflict as a finding and exits 1,
because a workspace where two sources disagree about a mud weight is not corrupt but is not sound
either. ``check_knowledge_relations`` keeps reporting the dangling edges a bad write would leave. ``--json`` renders a domain error
as a document with ``"ok": false`` and exit 1, because a script that asked for machine-readable output
must be able to read a failure too; ``--debug`` still raises, and a bug is never dressed up as data.
The migration backfills every pre-existing ``knowledge_item`` row as ``MANUAL`` and adds no
interpretation - it does not read predicates out of payloads, because that is derivation, and a SQL
statement would be a second, dumber implementation of it.

**Rejected.** Newest-write-wins and authority-ranked auto-resolution (both turn a discrepancy into an
invisible row); a graph database for the edges (a table, a unique constraint and a checker hold the
invariants, and the system of record has to stay one file); storing the ranking's *outcome* anywhere
but the audit trail; running a model over the corpus to fill gaps (an engineering value either comes
from a cell or it does not exist); and rewriting the Excel extractor to emit facts directly (the
artefact is the contract between extraction and knowledge, and both sides are testable because of it).


---

## ADR-0009 — The engineering domain is tables in this database, not a second system next to it

**Status:** accepted (2026-09-06)

**Context.** Phase 1 asked for a persistent engineering core: reports, operations, NPT, problems,
programmes, procedures, lessons, risks, costs, rigs and service companies - queryable apart from the
document registry, and with the same evidence rule the knowledge layer already keeps. Three designs are
available and two of them are traps. Bolting columns onto `document` gives a table that is a spreadsheet
and a filing cabinet at once, and every engineering query becomes a query over files. Mirroring each
source format with its own model (`Well2`, `NptRow`, `ExcelDdr`) reproduces the duplication the platform
exists to remove. And building a second provenance mechanism - a `source_note` column on every table, or
a per-table citation format - means the same document supports a fact in one place and an occurrence in
another, with nothing forcing the two to agree.

**Decision.**

*   **One database, one metadata, one `Base`.** Migration 0004 adds sixteen tables to the same SQLite
    file: the operational spine (`ddr_report`, `well_operation`, `well_event`, `npt_record`,
    `problem_occurrence`), the versioned engineering record (`procedure_record`, `drilling_program`,
    `program_target`, `risk_record`), what was learnt (`lesson_learned`), what to do next
    (`best_practice`, `recommendation`, `field_pattern`), who and how much (`rig`, `service_company`,
    `cost_item`). There is no shadow model of anything: `Well` is the well, and `WellSection` is the hole
    section, and the new rows point at those ids. The generic engineering record is not among the sixteen -
    `calculation` and `calculation_input` arrived with 0001 - and migration 0005 brings it into this
    convention rather than inventing a second table beside it. **Amended (2026-09-06):** that amendment is
    ADR-0012.
*   **Evidence is inherited, not reimplemented.** Every record table carries
    `document_id`, `document_version_id`, a JSON `provenance` list, `origin` and `created_by`, and joins
    the existing graph through `knowledge_relation` rather than a parallel edge table - which is why
    `RELATION_ENDPOINT_MODELS` is the one registry of what an edge may point at, and why a table missing
    from it is a *rejected write* rather than a dangling edge. `check_promoted_evidence` closes the loop:
    a row that says it came from a document and cites nothing is reported. `Calculation` is registered in
    both places - it is a promoted-model endpoint of an edge, and its evidence columns are the ones 0005
    added - so the loop closes on engineering records with the same check and no extra machinery.
*   **The repository owns the write, the service owns the transaction, the CLI owns the argument
    parsing.** A repository method takes a `Session` and does not commit; a service method may commit
    because it owns the unit of work; a command is a thin wrapper over a service call and prints what that
    call returned. `records list` renders the same dictionaries `--json` prints, from the same
    repository query, so a number on a screen and a number in a pipe cannot disagree.
*   **The verbatim wording lives in the row, the interpretation in a column.** `report_date_text`,
    `npt_record.duration_text`, `cost_item.attributes["source_wording"]` and the vocabulary functions'
    `VocabMatch(raw=...)` exist so that "what did the file say" stays answerable after a classifier
    changes. A token nobody recognises is kept as `("rig_move", recognised=False)`, not discarded and not
    coerced to `other`.
*   **SQLite is current; PostgreSQL remains unqualified future work.** Partial unique indexes and common
    data types are portability-oriented design choices, not PostgreSQL support evidence. `PRAGMA
    foreign_keys=ON` is SQLite-specific; PostgreSQL behavior requires an isolated service-backed
    qualification before support can be claimed.
*   **Two documented deviations, stated rather than hidden.** `ddr_report.report_date` is nullable with
    `report_date_text` beside it: a daily report that writes "14 June 2025" in prose would otherwise have
    forced promotion to invent a date or fail, and inventing is the one thing this layer is not for. And
    `risk_record` preserves supplied scores with a default `MATRIX_5X5` scale rather than computing
    severity: no scoring methodology was agreed, so none was smuggled in (the earlier "severity is always
    computed" rule is reversed by the Phase 1 brief).

**Consequences.** The domain is queryable without touching a file, `schema_diff` still returns nothing
after the upgrade, and the knowledge layer's rebuild-and-rederive semantics carry over unchanged. Because
the tables are ordinary tables, the integrity checks that the schema cannot express live beside the
existing ones in `database/integrity.py` and run inside `doctor` (ADR-0007's pattern). Because the
provenance columns are per-row, a lesson can never be approved on a document that has since been
superseded without that being visible.

**Rejected.** A separate engineering database (two files, two backups, one question with two answers);
a `document_engineering_record` JSON blob (unqueryable, and it makes the index the authority); storing a
timeline table (ADR-0011); and giving each new table its own citation format.


---

## ADR-0010 — Promotion is a separate, idempotent, self-reporting act; stated time and computed time are different evidence

**Status:** accepted (2026-09-06)

**Context.** Once the tables exist, the tempting implementation is to fill them during ingestion: the
artefact is right there, and a folder that has been ingested "should" have its NPT rows. That is how a
platform ends up with numbers nobody can trace, because the mapping from a file to a record is the part
that is allowed to be wrong. It is also how a missing value becomes a zero. The two rules below exist to
keep both out.

**Decision.**

*   **Promotion is its own step, and ingestion never does it implicitly.** `drillintel ingest` leaves the
    operational tables alone unless `--promote` is passed; `records promote` takes a scope (`--document`
    and `--version`, or `--well`/`--field`/`--project`, or none, which is the whole workspace) and reports
    what it touched. The sweep is scoped through `_candidate_versions`, which counts the versions it
    matched *before* writing anything, because a scope built from a broken `IN` subselect returns "success,
    zero rows" - which is exactly the bug this counter exists to catch.
*   **Write once, then never again.** The generic record API is create-or-return: `record_operation`,
    `record_event`, `record_npt`, `record_problem` find the row whose `identity_key` matches and return it
    rather than updating it. A promoted row is `CANDIDATE`, `origin=DERIVED`, `created_by="promoter"`,
    with `root_cause_status=UNKNOWN`; a person moves it to `CONFIRMED` through `set_record_status`, which
    refuses to record a decision with no author. Nothing in the pipeline writes `CONFIRMED`.
    `record_calculation` obeys the same rule with a content-addressed identity, so re-running a batch of
    engineering records is a no-op instead of a second copy of the same claim (ADR-0012).
*   **Rows that cannot be placed are reported, not placed somewhere plausible.** A record naming an
    unknown well is skipped and counted; a zero-hour NPT line is skipped (it is a section header in most
    exports); a total line never becomes an activity; a duration that cannot be parsed is counted as an
    unknown duration rather than zeroed.
*   **A duration is a claim with a basis.** `duration_hours` sits beside `started_at`/`ended_at` with a
    `duration_basis` of `STATED` or `COMPUTED`, because a report that says "6.5 h" and a clock that says
    09:00→15:30 are not the same evidence and must not be averaged together. Times are nullable on purpose,
    and an unreadable duration stays `NULL` and is counted as an unknown duration rather than as zero. The
    row stores hours and not the sketch's minutes because hours are what an NPT sheet states and what every
    aggregate here adds up; a cell that states another unit - `90 min`, `1.5 days` - is converted through
    `core.units`, which is the unit authority, and its wording is kept verbatim in `duration_text`. The
    daily report's time-breakdown hours are kept in `duration_text` as written, and the field's 59.25 h is
    the sum of *records*, not of distinct incidents - which is why the number is printed with its row count
    beside it.
*   **A window filters dated rows; it does not invent dates.** `since`/`until` exclude undated rows unless
    `include_undated` asks for them, and then they are reported as undated. An aggregate with nothing to
    aggregate is `None`, never `0.0`.
*   **Re-running is the test.** Promotion is idempotent by content identity, and a second pass reports
    `unchanged`. Orphan removal is a sweep of `delete_orphans` by `identity_key` for the swept tables, with
    `DdrReport` deliberately never swept: a report row is a filing decision about a file, not a line
    someone might restate.
*   **Nothing is promoted by a model.** A cause, a severity or a root cause that the source did not state
    is absent, not inferred; `CauseStatus` is `{KNOWN, INFERRED, UNKNOWN, CONFLICTED}` and `INFERRED`
    means a *person* inferred it and said so.

**Consequences.** `records promote` is safe to put in a cron job and in a runbook, and the corpus test
enumerates the numbers: 22 rows created, a re-run that creates nothing, `ZERO_NPT` and
`TOTAL_ALREADY_COUNTED` reported as skips rather than as silence, and `conflict 0`. `doctor` prints the
counts as `notes` rather than `findings`, since findings flip the exit code and "nothing promoted yet" is
context, not an alarm. The cost layer follows the same shape: a line's only NPT link is `cost_item.npt_id`
(a column, not an edge), and a summary never filters cost lines by the state of the record they cite.

**Rejected.** Promoting inside ingestion (a mapping failure would corrupt the ingest path's guarantees);
LLM-assisted promotion behind a flag (there is no flag, because there is no version of this where a model
is the authority for a number); upsert-with-overwrite (a confirmed row must not be erased by a re-read of
a file); and filling unknown durations with zero to make the arithmetic run.


---

## ADR-0011 — An answer is computed on demand; only a reviewed snapshot is stored, and it stores its own query

**Status:** accepted (2026-09-06)

**Context.** "Which wells in this field lost time to stuck pipe, and how much" is a join over
`npt_record` and `problem_occurrence`, not a column. Caching it means the answer outlives the records that
produced it; not caching it means a person reviewing a pattern last month cannot tell the platform what
they reviewed. The domain also needs to link a pattern to its evidence and a risk to what it mitigates,
and if every aggregate gets its own edge table then the graph is only as reliable as the sum of its
copies.

**Decision.**

*   **Derived answers are not persisted.** `FieldIntelligence`, `build_timeline` and `record_summary`
    read rows and return dictionaries; nothing in `intelligence/` writes, except where the next bullet
    says otherwise. A timeline entry exists only because a record carries its own timestamp - the timeline
    is a projection over the tables, and a table called `well_timeline` would be a lie waiting to drift.
*   **One thing is stored: a reviewed `field_pattern` snapshot**, and it stores the `query` that produced
    it alongside the counts it found. `staleness()` re-runs that stored query and reports the difference
    (`{"occurrence_count": {"stored": 2, "now": 3}}`) rather than silently refreshing, because the
    question a reviewer asks is "has what I confirmed changed", not "what is the number now". Its status
    moves only with an author.
*   **Re-asserting a fact is not an insert.** The edges that say which wells and which evidence rows a
    pattern rests on are ordinary `knowledge_relation` edges, so `link_rows` is idempotent - a second pass
    adds nothing - and `snapshot()` with evidence linking disabled leaves the stored evidence alone. A
    graph that grows an edge every time someone asks the same question is a graph nobody can count.
*   **A recommendation is proposed by code and decided by a person.** `propose_recommendation` writes a
    `PROPOSED` row with the pattern's query and a reason built from the counts; `decide_recommendation`
    moves it, requires an author and a reason, and the signature deduplicates the same advice for the same
    scope. Best practices are derived only from `APPROVED` lessons, carry their evidence, and never list
    their own author as an approver. **Amended (2026-09-08):** the proposal itself is gated on the
    pattern's status - `propose_recommendation` refuses a pattern that is not `CONFIRMED`
    (`ValidationError`), because what a grouping of history licenses is a proposal to *someone who
    looked at the grouping*, and a pattern nobody confirmed is an opinion the platform would be
    circulating on its own authority. The gate is one check on the stored status; it changes no
    lifecycle, and a pattern confirmed and then rejected can no longer spawn advice.
*   **Numbers keep their units.** Costs are totalled per currency and never across currencies - no rate,
    no conversion, no inflation, no AFE. A variance is `None` unless both sides exist; planned-only and
    actual-only lines are counted separately so an absent side is visible as absent; unpriced and
    unattributed items are reported rather than dropped.
*   **The CLI covers what a terminal user verifies, not every table.** `records`, `timeline`, `fields`,
    `patterns` and `lessons` are commands; procedures, programmes, risks, costs and rigs/service
    companies are reached through repositories and services (and, for the versioned records, through the
    revision and approval methods). A lesson's approval is deliberately *not* a CLI verb: it is the one
    decision in this domain that a person should make while looking at the evidence, and a flag is not
    that.
*   **Recurrence is a query with thresholds, not a prediction.** `find_recurring` takes
    `min_occurrences`/`min_wells` and returns what the rows support, with `limit=0` meaning "everything";
    offset candidates compare a well against other wells that recorded the same problem types
    (`same_field_only` by default, off with a flag) - an inference about what to read, never about what
    will happen.

**Consequences.** Every number in `--json` output is reproducible from the rows in the same breath, and
`records summary`/`fields summary` disagree only when a row was edited between the two calls. A snapshot
that has drifted is an actionable report rather than a stale row, and the tests pin all of it: 21 timeline
entries for a well of which 11 are undated, five NPT rows totalling 59.25 h with two undated, `stuck_pipe`
across two wells at 28.75 h, and a pattern whose stored count is 2 while the records now say 3. The
boundaries are code-review boundaries too: there is no UI, no model call, no RAG and no predictor in
`intelligence/`, and `docs/DOMAIN.md` keeps that promise in writing.

**Rejected.** A materialised-view cache per aggregate; a `well_timeline` table; auto-refreshing a
snapshot on read (the reviewer's baseline would vanish); summing costs with a default exchange rate;
promoting a pattern to `CONFIRMED` when its counts grow; and a CLI verb for every table, which would put
an approval workflow in a place with no evidence viewer.

## ADR-0012 — The engineering record is a table that can say where its number came from

**Status:** accepted (2026-09-06)

**Context.** The Phase 1 brief asked for a generic foundation for engineering calculations: method,
version, inputs with units, outputs, assumptions, validation, uncertainty, confidence, provenance and
supersession, with arithmetic kept out of the platform. Auditing the layer against that clause found the
table already there - `calculation` and `calculation_input`, since migration 0001 - with
`EngineeringRepository.calculations_for` as a read path and **no writer anywhere in the tree**. The entity
was half-built, and the half that was missing is the half that makes a number accountable: the table had no
`origin`, no `created_by`, no `identity_key`, no `document_id`/`document_version_id` and no `attributes`, so
a record could state a result and could not state where it came from or what else had been computed with the
same inputs. Widening a table that already has rows in it is the part with choices in it.

**Decision.**

*   **Add a write path, not a calculation engine.** `EngineeringRepository.record_calculation` persists what
    someone or something else worked out: it requires a `method_id`, refuses a non-`MANUAL` `origin` unless
    the row cites its evidence, returns `(row, created)`, and writes one `calculation_input` per input so a
    value can be traced to the results that consumed it (`calculations_using`). Only numeric parsing happens
    here, through `core.units`, so `{"value": "10.2 ppg"}` indexes as `10.2` with unit `ppg` and a bare
    number stays bare. No formula in this repository evaluates a result; a client that has a calculator puts
    it behind an adapter.
*   **Identity is the content, so re-recording is idempotent.** `identity_key` is `sha256` over the
    canonical payload (method, version, type, scope, inputs, outputs, assumptions, validation, uncertainty,
    confidence) truncated to 32 hex characters, prefixed `calc:`; actor and trigger fields remain audit
    metadata and are deliberately excluded from semantic identity; a caller who already knows
    its own key may pass one. The same content returns the row it wrote; different content is a new row, and
    `supersedes_id` marks the parent `SUPERSEDED` at `revision + 1`, because a decision may have been made on
    the older number. A unique index enforces that across concurrent writers, and `NULL` identities coexist,
    so a row typed by hand without a payload hash is never blocked. `current_only` reads "nobody has
    superseded it" off the chain, not off `status`.
*   **The new citation columns carry no foreign keys.** SQLite cannot add a constraint to a filled table
    without rebuilding it, and a rebuild is not expressible in `alembic upgrade --sql` - the review path a
    DBA uses on a shared file - and would leave a fresh workspace and a migrated one structurally different.
    So 0005 adds plain columns, the ORM models declare exactly those (a model that believes in a constraint
    the database does not enforce is worse than either alone), and `check_promoted_evidence` plus the
    document-version checks police the promise where corruption can actually arrive. A PostgreSQL migration
    shape was considered theoretically, but PostgreSQL remains unqualified: do not infer that this migration
    or its constraints have been tested there.
*   **Existing rows are told the truth about.** `origin` is backfilled to `'MANUAL'` and `created_by` to
    `'system'`, with `NOT NULL` and server defaults so a raw insert that forgets the column cannot create an
    unattributable record. `'MANUAL'` is the only honest backfill: nobody has seen these rows' sources, and
    stamping them `DERIVED` would manufacture evidence, which is the failure this platform exists to prevent.

**Consequences.** `doctor` now reports an engineering record that cites a version which does not exist, and
`tests/integration/test_migration_0005.py` pins the parts of this that a reviewer cannot eyeball: the diff
against a fresh `create_all` is empty, a legacy row survives with the defaults above, a re-run is a no-op at
the payload level, the downgrade is the exact inverse in both offline and live mode, and the dangling
citations are found on a migrated file. The widening is additive: no column is renamed or dropped, and no
Knowledge Layer table is touched.

**Rejected.** A `batch_alter_table` rebuild to keep the foreign keys (it would break the offline review path
and change the fresh-install schema); a new `engineering_record` table beside the old one (two places for one
concept, and the old one stays readable either way); a `record_calculation` that recomputes and overwrites the
parent (a superseded number that no longer exists cannot be audited); and storing the timeline-style
"current" flag as a column on `calculation`, which every other versioned table needs an index to keep honest.

## ADR-0013 — Retrieval verifies what search locates; a stale sidecar row is not evidence

**Status:** accepted (2026-09-08)

**Context.** The platform answers questions with citations, and search already locates candidates:
BM25 over a disposable SQLite sidecar (ADR-0003), three source kinds (document chunks, knowledge facts
rendered as `knowledge_fact` chunks, and the six structured record types projected at build time). But
the sidecar is, by design, a projection that can be stale - a record rejected, superseded, revised or
deleted after the last rebuild is still in it, and a new row is not. Nothing above search was allowed
to trust that projection past the point of discovery: a future reader - human, UI, or an AI layer that
this repository deliberately does not build (ADR-0005, ADR-0012) - must be handed records that were
re-read from the authoritative database, with a lifecycle and a scope that hold, and with provenance
that the record actually carries. The gap was not a second search engine; it was the verification
boundary between "the index says this exists" and "this is authoritative evidence now".

**Decision.**

*   **One new layer, `drilling_intelligence.retrieval`, with three value objects.**
    `RetrievalRequest` (query, scope, `source_types`, `lifecycle`, `limit`, date bounds),
    `EvidenceItem` (a verified record) and `EvidenceBundle` (the answer). The layer's pipeline is
    *search discovers, retrieval verifies*: candidates come only from the existing
    `SearchService.search` - the same index, the same BM25 ranking, the same tie-breaks - and every
    candidate is re-read from the authoritative tables by its own identity before it may appear in the
    answer. There is no second search engine, no second ranking, and no embedding/vector path.
*   **Identities are the records' own, never retrieval inventions.** A structured row is
    `structured:<record_type>:<row id>` (the domain's primary key), a knowledge fact is
    `knowledge:<item id>`, a document citation is `document:<document>:<version>:<chunk>`. The same
    row retrieved with a different query, a different limit or a different insertion order carries the
    same identity, because the identity is built from the authoritative row, not from content, a
    timestamp or a position in a result list.
*   **Provenance is carried, never fabricated.** Every field a record does not hold is empty. A manual
    lesson has `document_id=""` and `locator_ref=""`; a diagnostic or page chunk - which has no recorded
    location - is dropped with the reason `not citable (no recorded location)` instead of being dressed
    up as a citation. A bundle in which every item resolves to a real row is asserted bundle-wide.
*   **Scope is a single level, decided by the platform's precedence, and re-checked against the
    authoritative row.** A named well is the whole scope; `well_id` beats `field_id` beats
    `project_id`. Only the winning level is passed to search (passing both well and field would make
    search AND them; OR-ing them is exactly the union the precedence forbids), and the re-check is
    applied to the row's own scope columns. A scope that names a row the database does not have is a
    caller error (`ValidationError`), not a silently empty answer.
*   **Current and history are explicit policies, per source type, using the domain's own lifecycle
    rules.** `current` returns only the rows the domain answers "now": a lesson only while
    `is_current`, an occurrence/NPT/event while not `REJECTED`, a recommendation while not
    `SUPERSEDED`, a knowledge item while not `SUPERSEDED`/`RETIRED`, a document version while
    `is_current`. `history` returns those plus the historical rows, each labelled with its state and
    `current=False`. Nothing is "latest by timestamp". A `CONFLICTED` knowledge item is still current
    evidence and is returned *with* its conflict status, never silently resolved to one value. The
    honest boundary is recorded rather than hidden: the search projection stores only the domain's
    current structured rows, and a clean rebuild prunes superseded document versions, so history
    surfaces exactly what the index still holds - retrieval verifies it, and never invents rows the
    index has pruned.
*   **Drops are reported, not absorbed.** A candidate the re-read rejects appears in
    `EvidenceBundle.dropped` with its identity and the reason - `no longer in the authoritative
    database` (deleted, or a fact the registry no longer holds), `outside the requested scope`,
    `not current (...)` or `not citable (...)`. The mandatory forensic is pinned by test: build the
    index, mutate or delete the authoritative row, do not rebuild, and a retrieval must not return the
    stale row as evidence.
*   **Read-only, caller's transaction is the caller's, reads are bounded.** A retrieval opens a
    read-only session (or borrows the caller's, in which case it reads inside the caller's
    transaction and still never commits it). A fingerprint over the authoritative rows is unchanged by
    any retrieval. Candidates are re-read in batches - one `id IN (...)` per structured type actually
    present, plus a few for versions, documents, knowledge items and scope names - so a result of one,
    ten or a hundred rows costs a handful of queries, asserted by counting the cursors.
*   **The bundle is a deterministic snapshot.** It is a frozen value object of strings, numbers,
    booleans and plain mappings (asserted JSON-serialisable, with no reprs, addresses or call
    timestamps), records the request that produced it (query, scope, policy), and orders its items by
    the discovery rank with an identity tie-break. It contains no ORM rows, sessions or detached
    objects. It also records *how* the question was discovered: retrieval never broadens a query on
    its own, but when the exact all-terms AND finds nothing the search layer's documented fallback
    answers any-of-the-terms, and the bundle carries that as `discovery_broadened` - a broadened
    answer is never mistaken for an exact one.

**Consequences.** `tests/integration/test_retrieval_forensics.py` (50 tests, real SQLite, real
repositories, real sidecar, no mocks) pins the whole boundary: identity and determinism; the
authoritative re-read (deleted rows, rejected/superseded/retired rows, deleted and demoted document
versions, deleted knowledge facts); the scope topology Project A { Field A { A1, A2 }, Field B { B1 } }
plus Project B { Field C { C1 } } with the same text in every well, so any leak is caught; all six
structured record types through the one mechanism; CURRENT/HISTORY per type; conflict preservation;
bundle-wide citation integrity; provenance per source class; read-only fingerprints; caller-transaction
safety (including a pending modification seen through a caller session but never committed); bounded
query counts; the broadened-discovery label, and the empty/malformed request
semantics (empty query, invalid lifecycle, negative limit, unknown source type, malformed
date bound). The layer adds no tables, no migrations (head stays
0007) and no dependencies, and it changes no existing search behaviour - `SearchService` answers
exactly what it answered before; retrieval is a new, higher, verifiable boundary above it.

**Rejected.** A retrieval service that trusts the sidecar past discovery (it would make a stale row
authoritative evidence, the exact failure the boundary exists to prevent); a direct database scan as
the discovery path (a second, unranked search engine beside the ranked one, and the two would drift);
OR-ing well and field into one scope (it would return a well's neighbours, which the precedence exists
to forbid); inventing a `latest by timestamp` "current" (the domain's lifecycle rules are the current);
and storing retrieval results (a snapshot of a read is not a new record, and the next read is cheap).

## ADR-0014 — An evidence package is an addressable, re-askable read: composed only from retrieval, stale only by a named diff

**Status:** accepted (2026-09-08)

**Context.** The P9 boundary (ADR-0013) proved the direction: search locates, retrieval verifies, and a
stale sidecar row is not evidence. But the layer that had to *consume* verified evidence - a person at
the terminal, a script, or the AI surface the platform deliberately does not build yet (ADR-0005) - had
nothing to point at. `RetrievalService` answers one question at a time, its bundles carry no stable
address, and the CLI that every other layer of this repository exposes had no way to ask for *the
evidence*. Every future consumer would otherwise re-invent composition, deduplication and
"does this still hold?" - and each reinvention is a chance to read the sidecar past discovery. The gap
was not another query; it was an *addressable answer*.

**Decision.**

*   **One new layer, `drilling_intelligence.evidence`, with one rule: evidence is only ever produced by
    retrieval.** `EvidenceQueryService` holds a `RetrievalService` and nothing else that can see the
    database; a service built without one raises rather than degrading to a raw search or a direct
    scan. Every topic of an `EvidenceQuery` becomes one `RetrievalRequest` - same scope precedence,
    same lifecycle policy, same authoritative re-read, same drop reasons.
*   **A package composes topics into one deduplicated answer, and says so per topic.** An item two
    topics find is one item carrying `found_by` in topic order; `TopicCoverage` records, for each
    topic, how many verified items it answered with, how many candidates the re-read rejected (with
    each reason), and whether discovery was broadened. An empty topic is a statement - `returned: 0` -
    not an error, and a broadened topic keeps its label end to end.
*   **The package's identity addresses the evidence, not its presentation.** `evpkg:` + sha256 over the
    canonical request (topics sorted, scope, source kinds, lifecycle, limit, date bounds) and each item's
    authoritative state (identity, source, status, current), plus per-topic coverage - never over scores
    or display order, because ranking belongs to the disposable index and the same evidence must earn the
    same address under any rendering of it. Topic order changes the display, not the address; inserting
    the same rows in a different order does not either.
*   **A package stores its own query, and staleness is a named diff, not a timestamp.**
    `check_freshness` re-runs the stored query against the live authoritative state and reports
    `added` / `removed` / `changed` identities. A package is either fresh (identity equal, no diff) or
    stale with the exact evidence that moved - including a status move on a row that is still indexed
    (`changed`), which an identity-only comparison would miss. This is ADR-0011's rule - "only a
    snapshot is stored, and it stores its own query" - applied to reads instead of patterns: nothing
    here is persisted, and nothing here trusts a `created_at`.
*   **The boundary the sidecar makes is pinned, not papered over.** A new authoritative row is not
    evidence until a rebuild puts it in the index, so a package stays *fresh* across an unindexed insert
    and goes stale - with the new identity in `added` - only once the rebuild has run. Retrieval
    verifies what discovery can see; the package says what discovery saw, and never the other way round.
*   **The terminal gets the same promise as every other command.** `drillintel evidence query --topic …`
    prints the package (aligned text, or one JSON document under `--json`), and
    `drillintel evidence query --topic … --expect <identity>` re-asks the question and exits 0 when the
    evidence still holds, 1 when it has moved - a freshness check a pipeline can branch on.

**Consequences.** `tests/integration/test_evidence_package_forensics.py` (25 tests, real SQLite, real
repositories, real sidecar, no mocks) pins the boundary: identity stability across service instances,
topic order, and insertion order; composition and per-topic coverage; the any-of label in coverage;
deterministic ordering under score ties; package-wide citation integrity; a CONFLICTED knowledge pair
carried, not resolved; the well/field/project scope topology with leak detection; superseded-lesson
current/history under a stale sidecar; freshness over unchanged data; the mandated
index→mutate→no-rebuild→check forensic with a named `removed` diff; rebuild-driven `added`/`removed`;
the unindexed-insert boundary; status-move `changed` detection; malformed-query rejection; the
refusal to run without retrieval; a whole-database read-only fingerprint; bounded authoritative query
counts across more rows; and the CLI's determinism plus its freshness exit codes. The layer adds no
tables, no migrations (head stays 0007) and no dependencies, writes nothing, and changes no existing
behaviour - retrieval and search answer exactly what they answered before; the package is a higher,
addressable boundary above them.

**Rejected.** Persisting packages (ADR-0013's "a snapshot of a read is not a new record" still holds -
the freshness check is a re-read, and storage would add a second thing that can go stale); hashing
scores or display order into the identity (ranking is the disposable index's property, and an address
that changes when the index is rebuilt is not an address); letting the package discover candidates
itself (a second discovery path beside search's is exactly the drift ADR-0003 exists to prevent);
reporting staleness as a timestamp (a package is stale because the answer moved, and the answer is
found by re-asking, not by the clock); and a free-text "ask" surface (the topics are questions a
person or a script states deliberately; parsing intent is the AI layer's job, and that layer will
consume these packages rather than replace them).

## ADR-0015 — A citation is verified by re-reading the file, not by trusting the row: the citation auditor

**Status:** accepted (2026-09-09)

**Context.** The certified chain proves two things at a time: retrieval (ADR-0013) re-reads each search
candidate from the authoritative database, so an item's *row* still exists and is current; the evidence
package (ADR-0014) re-asks its stored query, so the *answer* still holds. Neither proves the third
thing a reader actually relies on - that the item's *citation* still holds. A record can say "mud
weight 10.2 ppg, read from `mud_report.xlsx`, Sheet `Summary`, cell B9, excerpt '10.2', sha256 …", and
every row-level and package-level check can pass while that cell no longer contains 10.2, or the file
no longer exists, or the file has been re-saved and the bytes have moved. The core already had the
primitive for exactly this - `core.provenance.verify_provenance` (hash pre-check, then re-read the
recorded location and compare with the recorded excerpt, fuzzy ≥ 0.9) - but it was reachable only
through search's `--verify`, one hit at a time, and the evidence layer had never exposed it: "verified
evidence" verified row existence, not citation truth.

**Decision.**

*   **One new read-only object, `CitationAuditor`, on the evidence layer, that audits a package rather
    than a query.** It takes an `EvidencePackage` (already composed, already verified at the row level)
    and returns a `CitationAuditReport`: one `CitationCheck` per item, in item-identity order, with an
    explicit tally. It never writes, never reads the search sidecar, and never re-runs discovery - it
    re-reads what the *items* claim to cite, so the audit is a property of the evidence it was given,
    not of a fresh search that could drift.
*   **The states are explicit and are never collapsed into an empty success.** `MATCH` (the citation was
    re-read and the content still holds), `MISMATCH` (the source no longer contains what the citation
    claims), `UNREADABLE` (the file or the recorded location cannot be re-read), `NOT_CHECKABLE` (there
    is no file citation to check, or no recorded hash to fall back on). `all_verified` is true only when
    nothing is `MISMATCH` or `UNREADABLE`; `NOT_CHECKABLE` items are counted and labelled, not silently
    passed - a manually entered row that cites the row itself is `NOT_CHECKABLE`, and the report says so.
*   **The check kind follows what the citation honestly claims, using the same rule search's `--verify`
    uses.** A document or knowledge item that reads as a *quotation* of its region (`verbatim`, computed
    by search against the full chunk text and now carried on the `EvidenceItem`) is verified by re-reading
    the recorded location and comparing the excerpt (`check="excerpt"`). A *view* of a larger region has
    nothing at its location that reads as its text, so it is verified by the source file's hash alone
    (`check="source"`) - weaker, and labelled as such. A structured row's citation is the row itself
    (retrieval re-read it); each document it cites through its evidence list is re-read, and the row folds
    its citations to the worst of them.
*   **A verified file whose recorded excerpt is a rendering is not reported broken.** The audit's first
    run exposed a real subtlety: a table cited as a whole is excerpted as its *rendered* rows (a CSV's
    tab-joined cells, a docx table's `|`-joined cells), not a raw slice of the file, so a raw re-read of
    the unchanged file legitimately differs from the recorded excerpt. Where the source hash matches the
    extraction's hash, the file is byte-for-byte the extraction's file and cannot have lost its content -
    so the audit reports `MATCH` with `check="source"` and the explanation, rather than a false
    `MISMATCH`. The rendering is normalised away by the hash; the audit does not invent a stricter
    content claim than the citation makes.
*   **It composes, it does not duplicate.** The excerpt/hash comparison is the core's
    `verify_provenance`; the version-to-file resolution is the document repository's
    `resolve_source_path` (recorded absolute path, then workspace-relative - provenance survives a moved
    workspace). The audit adds the layer around them: batch the version ids the package cites, read them
    in one `IN` query, hash each cited file once, and interpret the outcome per the rule above.
*   **The terminal gets it as opt-in, not as a slow default.** `drillintel evidence query --topic …
    --verify` re-reads the sources and prints an `audit` section (one line per item: status, citation,
    check kind, and the hashes where relevant), because re-reading files is the expensive half. Without
    `--verify` the command is byte-for-byte what it was.

**Consequences.** `tests/integration/test_evidence_citation_forensics.py` (21 tests, real workspace, real
SQLite, real generated files, no mocks) pins the boundary: a clean corpus verifies, and the check kind
follows verbatimness; a *mutated* source is a `MISMATCH` while the row still verifies and the package
keeps its identity (the exact gap P11 closes); restoring the source restores verification; a *deleted*
source is `UNREADABLE` and localised to its citing items; a structured row citing documents verifies
through its evidence; a rendered excerpt of a hash-verified file is `MATCH`, not `MISMATCH`; a structured
row with no file citation is `NOT_CHECKABLE`, not passed; a broken second citation folds the row to the
worst; a citation at a version missing from the registry, and a malformed stored provenance, are
`NOT_CHECKABLE`, not crashes; the audit is byte-deterministic, order-independent, one batched
authoritative query, and read-only (whole-DB fingerprint and every workspace file byte-identical after).
The layer adds no tables, no migrations (head stays 0007) and no dependencies, writes nothing, and
changes no existing behaviour - retrieval and the package answer exactly what they answered before; the
auditor is a read that re-checks what they cite.

**Rejected.** Persisting the audit result (a re-read is the audit; storing its outcome would create a
second thing that can go stale - the same rule ADR-0014 applied to the package); making `--verify` the
default (it opens source files; on a large workspace that is a slow command nobody asked for); reporting
a rendering mismatch as `MISMATCH` (it would report a correct citation as broken every time a table was
cited as a whole); a free "check everything" sweep independent of a package (the audit is about *this*
evidence's citations, in identity order - a whole-workspace sweep is `doctor`'s job, and the two stay
separate); and re-reading the search sidecar to learn what to check (the citation rides on the verified
item, and the sidecar is the disposable projection the chain exists not to trust).

---

## ADR-0016 — A calculation input names the durable thing it consumed, or admits it cannot

**Status:** accepted (2026-09-09)

**Context.** The certified chain answers "where did this number come from?" - source file, document,
version, extraction, provenance, fact, record, search, retrieval, evidence, citation audit. The
engineering record answers the inverse question, and it answered it wrongly. `calculation_input.subject_key`
had been free text since 0001: `record_calculation` stored `subject_key or source`, stripped and cut to
300 characters, and `calculations_using` compared it with `=`. Auditing that pair against real repository
code reproduced six distinct false negatives on one physical quantity - a subject spelled
`property:MUD_WEIGHT` did not find `property:mud_weight`, a permuted component order found nothing, a
key longer than the column was truncated on the way in and so was unfindable by the key its own author
had used, and `SubjectKey.render()` escaped nothing, so a property name containing `|` collided with a
different subject. Worse than any single case: the query returned `[]`, which reads as *"nothing depends
on this"* and is indistinguishable from *"I could not resolve what you asked about"*. An engineering
platform whose premise is that a decision needs a source cannot answer "this source changed; which
decisions rest on it?" with a silent empty list.

The canonical mechanism already existed. `core.ids.SubjectKey` is the knowledge layer's grouping key -
`KnowledgeFact.lookup_key()` is built from it, and a fact's content-addressed id includes it - so this is
not a missing identity framework. It is an existing one that the single subsystem written for it (its own
docstring says *"which calculations used this mud weight?"*) did not call.

**Decision.**

*   **`core.ids.SubjectKey` is the one canonical subject identity, and it is now safe to be one.**
    Rendering is deterministic and component order is fixed, so a caller cannot change a key by changing
    the order it passed things in. `|`, `:` and `\` inside a component are escaped, so two distinct
    subjects can no longer render identically; `parse` reverses the escaping, so the round trip is exact.
    Escaping touches *only* components that contain those characters, which is why every key the
    knowledge layer has ever written - opaque hex ids, snake_case predicates - renders byte-for-byte as
    it always did, and no stored `lookup_key` or `knowledge_item.id` moves.
*   **The normalization rule for a property name is written down, not implied.** A property name is a
    token, not prose: lowercased, with spaces, hyphens, dots and tabs becoming underscores and runs of
    underscores collapsing to one (`normalize_property`). `Mud Weight`, `MUD_WEIGHT` and `mud-weight` are
    one property. A record state is the same rule in upper case (`normalize_state`), because
    `RecordState` is an enum of tokens. Ids keep their case: they are opaque, and `Well-A` is not
    `well-a`. Every predicate the extractors emit is already in this form, so normalising is a no-op on
    the data in existing workspaces.
*   **A subject resolves to an anchor, and the anchor is stored as columns.** Migration 0008 adds
    `calculation_input.subject_kind` and `subject_id` plus `ix_calc_input_subject_ref`, so change impact
    is a lookup on `(kind, id)` rather than string equality. The anchor kinds are the durable things this
    schema already has - `well`, `section`, `document_version`, `document`, `project`. No foreign key, and
    for a reason 0005 recorded for `calculation`'s citation columns and which applies twice as hard here:
    there is no single FK target, so a constraint would have to name one of five tables and forbid the
    rest. `check_calculation_dependencies` polices it instead, which is this repository's standing pattern
    for an invariant a constraint cannot state (ADR-0007).
*   **What cannot be recognised is labelled, never guessed.** A string that does not round-trip through
    `SubjectKey` and name an anchor is legacy free text (`mud_report.xlsx!Summary!B9`, or
    `well:A-3|mud_weight` with no `property:` component). It is stored *verbatim*, labelled
    `subject_kind='legacy'` with a NULL id, and stays reachable by its exact text. The backfill in 0008
    follows the same rule: it resolves only a leading `<known anchor>:<id>` where the id is non-empty and
    free of `:`, the string contains no escape character, and whatever follows the anchor is itself a
    recognised component (`well:`, `section:`, `property:`, `state:`, `document:`, `project:`) or nothing
    at all. Everything else is left alone. A fabricated dependency is worse than an admitted unknown,
    which is the same choice 0005 made when it backfilled `origin='MANUAL'` rather than inventing a
    source.
*   **The migration may be more conservative than the write path, never less.** The backfill expresses
    the resolution rule in SQL while `resolve_input_subject` expresses it in Python — one rule, two
    implementations, which is exactly the shape that drifts. The direction of any permitted difference is
    therefore fixed: under-resolving is recoverable (the row stays `legacy`, the query still finds it by
    its exact text, and `doctor` reports it as unresolved), whereas over-resolving silently indexes a row
    under an identity no query will ask for, making the calculation invisible to the question the columns
    exist to answer. Only one difference is permitted today — a key containing an escape character, which
    needs the unescaping grammar SQL cannot express — and
    `test_the_backfill_and_the_write_path_agree_on_every_shape` pins that list, so a new divergence fails
    the suite.
*   **Normalization lives on the read path, because history is not rewritten.** A workspace migrated from
    0007 legitimately holds `property:MUD_WEIGHT` where a row written today holds `property:mud_weight`.
    The migration preserves that text byte-for-byte, so the *query* carries the normalization: it reads
    back the distinct spellings already recorded against the resolved anchor and canonicalises them
    through `SubjectKey.canonical_key`, the single implementation of the rule. The candidate set is
    bounded by the number of distinct subjects on that anchor rather than by the number of inputs, so the
    query count does not grow with the data. Re-encoding the normalization rule in SQL was rejected for
    the same reason the backfill divergence was a defect: a rule written twice is a rule that disagrees
    with itself.
*   **A long subject is digested, never truncated.** A canonical rendering wider than the column is
    stored as `k256:` + sha256 of that rendering, computed identically on the write path and the read
    path, so a long subject is still found by the key its author used. A *legacy* value that is too long
    is refused with an error: free text has no canonical form to digest, and silently cutting it produces
    a string that means something else.
*   **Three answers, because there are three.** `calculation_impact` reports `CURRENT`, `STALE` (the
    input cites a document version the registry no longer calls current) and `UNRESOLVED` (the subject is
    not one the platform can resolve), and says separately whether the subject itself was `resolved`.
    "Nothing depends on this" and "I cannot tell" are different sentences and never print the same way.
    The query de-duplicates (a calculation whose two inputs name one subject is one affected calculation),
    orders deterministically by `(created_at desc, id desc)`, and takes the same `current_only` and scope
    arguments as `calculations_for`, read off the supersession chain rather than the `status` column.
*   **It reports; it never acts.** Nothing here re-runs a calculation, invalidates one, rewrites a
    historical input or guesses which new version replaces an old one. A superseded source makes a
    dependency *reportable as stale* - the number stays exactly what a decision was made on (ADR-0012),
    and re-running it is an engineering act with a method and a reviewer, not a side effect of a
    consistency check. `doctor` gains the two findings and no new command; `drillintel records impact` is
    a read-only inspection with a `--json` twin and a non-zero exit when anything is stale or unresolved.
*   **Identity is not touched.** `calculation.identity_key` hashes the payload the caller stored. 0008
    writes only to `calculation_input`, adds no column to `calculation` and rewrites no `inputs` JSON, so
    a historical record keeps the identity it was recorded under and re-recording it stays a no-op. Two
    different stored spellings therefore remain two records - the *index* resolves them to one
    dependency, which is the point, while rewriting either row's identity would break a reference
    somebody may already have quoted.

**Amendment (2026-09-10).** Re-auditing the shipped migration against the repository — rather than
against its own report — found four defects in the first cut, all now repaired under this ADR and pinned
by tests. (1) `parse` keyed anchors purely off the token, but `document` and `project` are *both* an
anchor kind and a trailing scope field; the anchor form therefore failed its round trip,
`is_canonical_subject` returned False, and a document- or project-anchored subject was permanently
misclassified as legacy. Position now disambiguates: leading means anchor, elsewhere means field. (2) The
SQL backfill resolved any string with a known prefix, so `well:A-3|mud_weight` — which has no `property:`
component and which the runtime resolver calls legacy — was labelled `well`/`A-3`; the tail must now be a
recognised component. (3) The same backfill accepted `:` inside an anchor id, resolving `well:a:b|…` to a
well named `a:b` that `core.ids` would have escaped. (4) A row the backfill deliberately left `legacy`,
and any row holding a pre-0008 spelling, was unreachable from the canonical key; the read path now
resolves both. Defects 2 and 3 are the serious ones — they are the fabricated identities this ADR
promises never to create — and they existed because the resolution rule was implemented twice.

**Consequences.** `tests/integration/test_change_impact_forensics.py` (47 tests) pins the five cases the
audit reproduced - canonical lookup, equivalent representations, delimiter collisions and distinct
subjects, over-long subjects, and the full revision/supersession forensic (source version → input →
re-ingest → supersede → currency check) - plus de-duplication, deterministic ordering, lifecycle and
scope filtering, unresolved-versus-not-affected, input-level provenance, idempotent re-recording,
identity-key stability, a read-only whole-table fingerprint and a bounded query count.
`tests/integration/test_migration_0008.py` pins the additive upgrade, the exact downgrade, the
byte-identical preservation of every pre-existing value, the deterministic backfill against twelve real
subject shapes, and the offline `--sql` rendering with no table rebuild. Migration head becomes 0008 and
`schema_diff` against a fresh `create_all` stays empty. An input that names a subject now also carries
evidence: where the caller supplied none and the record itself cites a document version, the input
inherits that citation (labelled `inherited_from`), which closes the case where a realistic derived
calculation left its dependency edge with NULL provenance - and a record that cites nothing still yields
nothing, because nothing is manufactured.

**Rejected.** A second identity framework beside `SubjectKey` (the bug was that the existing one was
bypassed, and a parallel convention is how one question gets two answers); a foreign key on
`subject_id` (there is no single target, and a constraint naming one table would forbid four legitimate
kinds); rewriting legacy strings into canonical keys during the migration (that is guessing an
identity, and the rows it would silently re-point are exactly the ones a person needs to review);
normalising `calculation.inputs` JSON or re-keying `identity_key` (it changes what a historical record
*is*); making the impact query re-run or invalidate anything (ADR-0012 keeps arithmetic out of this
layer, and an automatic invalidation is a decision the platform is not entitled to make); truncating a
long key as before (a write the reader cannot reproduce is the defect, not the mitigation); and
admitting `calculation` into the structured search projection to make it retrievable (a real question,
but a different one - the chain's six record types are ADR-0013's scope, and widening it to fix a
dependency bug would broaden search for the wrong reason).

## ADR-0017 — A drilling program is promoted like a report, into the planned half of the domain

**Status.** Accepted.

**Context.** Promotion admitted three of twenty-six classifications (`DDR`, `NPT`, `TIME_BREAKDOWN`),
so `drilling_program`, `program_target` and `procedure_record` had no production writer at all. A
correctly classified `DRILLING_PROGRAM` document could be ingested, extracted, indexed and searched and
still leave every plan-versus-actual comparison answering `NO_TARGET`: `plan_actual_summary` is
arithmetic over two sides, and only the actual one was ever written. The planned side was reachable
only from tests, which is not a production path.

**Decision.** A program is promoted through the same explicit act as a report - `records promote`, the
same `OperationalService`, the same `VersionPromoter`, the same session - and writes the engineering
tables that already model a plan. It leaves the report path entirely: `_promote_program` returns
before `_promote_report`, because a program states an intention and filing it as a day's work would put
next month's plan into this well's history.

The reader (`operations/program.py`) does no parsing. The PDF was read once at ingestion by the
existing extractor, and the typed `extracted_fields` - value, unit, `VALID` verdict, page/bbox locator -
are its only input. A second parser over the same bytes is a second opinion, and the two disagree the
first time either changes.

The contract is deliberately narrow, because a wrong planned number is worse than a missing one: it
becomes a variance somebody schedules work against. A field is used only when the extractor marked it
`VALID`; a section is planned only when the artefact names exactly one hole size (two sizes means
deciding which paragraph's depth belongs to which section, which is reading a layout, not a number, and
is refused as `AMBIGUOUS_SECTIONS`); a depth or mud weight with no unit is refused rather than allowed
to take the column's default; and the section's TD is the *deepest* stated measured depth, an
order-independent rule so two extractions that found the same numbers in a different order still
produce the same plan. Everything the program did not state stays `NULL` - a plan with no NPT allowance
is not an allowance of zero.

Identity is the document version, as it is for a report. Re-promoting re-finds the program instead of
adding a second, so the pass is idempotent. A new version of the same file is a new revision: the older
program is stood down (`is_current=False`, `SUPERSEDED`) *before* the new row is inserted, because
`uq_program_one_current` is a partial unique index and `(code, revision)` is unique - two current
revisions of one code are refused by the database even momentarily, which is why `create_program` now
accepts `revision` and `supersedes_id` on the insert rather than patching them afterwards. The old plan
keeps its row, its target and its provenance: "what did we plan at the time" stays answerable, and
nothing is recomputed.

A promoted plan arrives as `DRAFT` with `origin=DERIVED`, even though the page says "Status: APPROVED".
A machine reading a file has not approved anything; that is a person's act, recorded by the method that
validates the transition - the same standing every other derived row gets.

**Rejected.** A second PDF parser or a fixture-specific adapter (the extractor already produces typed,
located, unit-carrying fields; a program-shaped parser beside it is the duplication ADR-0006 exists to
prevent); creating `WellSection` rows from a program (a plan is written before the hole exists -
`ProgramTarget.section_id` is nullable for exactly this reason, and `_match_target` already falls back
to the section *name*, so inventing a drilled interval from an intention would fabricate the thing the
comparison is supposed to check); promoting procedures at the same time (the corpus program states no
procedure content the `procedure_record` model represents, and "promote everything in the PDF" is not a
contract); renumbering `DrillingProgram.revision` from the document's own "Rev 12" (the column counts
supersessions in this database and starts at 1; conflating the two would claim eleven revisions nobody
has, so the document's wording is kept verbatim in `attributes["document_revision"]`); trusting the
page's own approval status; widening the structured search projection to include `drilling_program` or
`program_target` (ADR-0013's six record types are a separate decision, and a new writer is not a reason
to broaden retrieval); and automatic recomputation when a plan is superseded (ADR-0016's rule - a
superseded plan makes dependent reports stale, it does not silently rewrite them).

## ADR-0018 — A section's depth is what the hole reached; the plan lives on the program target

**Status.** Accepted.

**Context.** `WellSection` is the context anchor for most drilling questions, and it holds paired
planned/actual columns for duration and mud weight. Depth is not such a pair: a section has one
interval, `top_depth_value`/`bottom_depth_value`, and `_section_actuals` reports it as the depth the
section *achieved*, while `PLAN_ACTUAL_METRICS` reads the planned depth from
`program_target.planned_depth_md_value`. `WellRepository.update_section` nevertheless accepted
`top_depth`/`bottom_depth` under `state=PLANNED` and wrote them to those same columns. The result was
measurable and wrong: writing a planned bottom depth of 10,450 ft and nothing else produced
`planned=10450, actual=10450, variance=0.0, status=ON_PLAN` for a hole nobody had drilled. Missing
actual data had become agreement with the plan, which is the one thing a plan-versus-actual comparison
must never say.

`well_section` was also the only table a document can describe that could not say where it came from -
no `origin`, no `provenance`, no citation - so `check_promoted_evidence` could not hold it to the
promise every other promoted row keeps. Both gaps had to close *before* anything populates sections,
because once rows exist the ambiguity is baked into stored data.

**Decision.** Three things, and deliberately no more.

*Depth is as-drilled, and a planned depth is refused.* `update_section` rejects `top_depth` and
`bottom_depth` under `PLANNED` with a message naming `planned_depth_md_value` as the place the plan
belongs. No column is added: the planned depth of a section is already modelled on the target that
governs it, and a second home for it would be two answers to one question. Duration and mud weight keep
their real pairs and are untouched.

*A section can say why it exists.* Migration 0009 adds `origin`, `provenance`, `document_id` and
`document_version_id` - the same four the rest of the domain carries, the same `KnowledgeOrigin`
vocabulary, the same nullable-citation shape 0005 gave `calculation` - plus `ix_section_version`.
`get_or_create_section` refuses a non-`MANUAL` origin with no evidence, `WellSection` joins
`_PROMOTED_MODELS`, and every pre-existing row is labelled `MANUAL`: no promoter has ever written a
section, so that is a statement rather than a guess. Provenance is set only at creation - a section is a
durable fact about the well, and the second document to mention it does not get to restate its source.

*Identity stays `(well_id, name)`.* The database already says so, and nothing here changes it. The
honest limit is recorded rather than papered over: two sections of one nominal hole size are distinct
only if the source names them apart, so a sidetrack needs a distinct name, and `sequence` remains
insertion order rather than a claim about physical order.

**Rejected.** `planned_top_depth`/`planned_bottom_depth` columns (the program target already owns the
planned interval; adding a second location for it would let the two disagree, and would be a schema
change made to avoid stating a rule); silently dropping a `PLANNED` depth instead of refusing it (a
caller that believes it stored a number, and did not, is worse off than one that got an error naming the
right column); backfilling historical `bottom_depth_value` into a new "actual" column (the value is
already the as-drilled one - moving it would be reinterpreting data this revision has no evidence
about); giving `WellSection` a lifecycle or an `identity_key` (the *plan* is revised and superseded, the
hole is not, and an identity key beside `(well_id, name)` would be a second identity framework);
normalising section names into a canonical grammar (the corpus has exactly two spellings and no
mechanism exists - inventing one now would be guessing which spellings mean the same hole, the decision
C2 has to make with real evidence in front of it); and populating any section from any source, which is
C2's work and is deliberately still absent - promotion creates no sections, and `ProgramTarget.section_id`
is still NULL on the real corpus.

## ADR-0019 — The drilling program creates the hole section it plans, and only the planned half of it

**Status.** Accepted.

**Context.** After C1 the platform held a promoted `drilling_program` and its `program_target`, and
`well_section` was still empty on the real corpus. `ProgramTarget.section_id` was NULL, so
`plan_actual_summary` - which iterates sections and reads the plan off the target - had nothing to
iterate. The planned side existed and was unreachable.

**Decision.** Promotion creates the section the program is a plan for, through the existing
`WellRepository.get_or_create_section`, inside the existing promoter and the existing transaction, and
passes its id to the existing `add_target(section_id=...)`. No new table, no new repository, no new
identity scheme, and no migration: every field this needs was added by 0009.

A program states that a 12 1/4 in hole *will be* drilled. That is a durable fact about the well - it is
what makes the section addressable before anyone spuds it - so the section is created with its name,
its nominal hole size, `origin=DERIVED` and the document provenance C1 already carries. It is emphatically
not a statement about what happened, so `top_depth`/`bottom_depth`, both durations and the actual mud
weight stay NULL; the planned depth stays on the target, where `PLAN_ACTUAL_METRICS` reads it from.
Copying it onto the section would be the exact substitution ADR-0018 refuses.

Identity is `(well_id, name)`, so revision 13 of the same program finds the section revision 12 created
instead of adding a second one: one hole, two plans, the superseded one keeping its own number.
Provenance is written only at creation, so the later revision does not restate where the hole came
from, and a section that already existed - drilled before its program was filed - is adopted with its
actuals and its `MANUAL` origin intact.

**Nothing else is attached.** The corpus's daily report names its section only in prose
(`Section: 12 1/4 in intermediate`); the one structured section-shaped field the extractor produces
from it is a `hole_size_in` of 12.25 whose excerpt is `12 1/4 in bit` - a bit size. Matching NPT hours
to the well's only section on that basis would look complete and be a guess, and the guess would become
silently wrong the day a second section exists. So `npt_record`, `well_operation`, `well_event`,
`problem_occurrence`, `knowledge_item` and the lesson/risk/recommendation family keep `section_id` NULL,
and a test asserts the evidence for that refusal rather than the refusal alone.

**Rejected.** Normalising `12 1/4 in intermediate` onto `12 1/4 in` (no canonical section grammar
exists, and inventing one here would be guessing which spellings mean one hole - the decision needs a
corpus with real variants in front of it); attaching actual records by hole size, by "the well's only
section", or by first-section fallback (§26's latent corruption, invisible until the second section
arrives); writing the program's planned depth into the section so the comparison "has an actual"
(fabrication); creating a section per program *revision* (the plan is revised, the hole is not);
giving the promoter its own section-name parser (C1's `SectionPlan.name` is already the document's own
wording, deterministically derived, and a second reader would be a second answer); and adding
`well_section` to structured search or retrieval, which stays the six record types ADR-0013 defines.

## ADR-0020 — A programme-scoped comparison is confined to the programme's own well

`EngineeringRepository.plan_actual_summary` narrowed its *target* side to the named programme but
left its *section* side selecting every section in the workspace. `_match_target` falls back to
matching a target to a section by **name** when no `section_id` links them, and hole sections are
named after the hole, so `12 1/4 in` exists on most wells in a field. The two together reported one
well's drilled depth as another well's actual, under the other programme's `target_id`:

```
plan_actual_summary(program_id=<A-3's programme>)
  well=A-3   '12 1/4 in'  planned=10450.0  actual=None    NO_ACTUAL   (correct)
  well=B-11  '12 1/4 in'  planned=10450.0  actual=7777.0  VARIANCE    (false)
  well=B-11  '17 1/2 in'  planned=None     actual=None    NO_TARGET   (leaked)
```

The `well_id` and `section_id` scopes were always confined; only `program_id` was not. The write path
was never at fault - `add_target` already refuses a section belonging to another well, and
`_check_scope` refuses a contradictory scope - so nothing in the database was wrong. The defect was a
missing `WHERE` on a read, which is why the fix adds no column, no migration and no row.

The flaw predates C1 and C2 and was latent for a structural reason: nothing created sections
automatically, so two wells rarely carried the same section name. ADR-0019's promoter now names a
section after its hole on every well that has a programme, which makes the collision the normal case
rather than a freak one. A latent defect that becomes reachable is a defect.

A programme that names no well - a field template - has no well to be confined to, so it compares
only the sections its own targets point at explicitly. An unknown `program_id` returns `[]`, the same
answer an unknown `well_id` already gave. Both fail closed: the fallback that produced the wrong
answer is removed rather than replaced with a cleverer guess.

**Rejected.** Deleting `_match_target`'s name fallback (a programme written before the well was
spudded legitimately has no `section_id`, and removing it would silently stop comparing real plans);
normalising or namespacing section names to make cross-well collisions impossible (identity stays
`(well_id, name)` - the names are not the problem, the missing scope was); and reporting the foreign
section with a warning instead of excluding it (a comparison row is a claim, and this one is false).

## ADR-0021 — The planned half of the record is readable from a terminal

Since ADR-0017 the drilling programme is promoted, since ADR-0019 it creates the hole section it
plans, and `EngineeringRepository.plan_actual_summary` has compared the two all along.  None of it
was reachable from the CLI: `records summary` counted five operational tables and stopped, `doctor`
printed the same five, and the comparison had no reader at all.  A Digital Well Record that answers
only "what was drilled" - and only from Python - is half a record.

Three changes, one theme, no new domain logic:

*   **`records summary` gained a `planned` block** - sections, sections with a drilled depth,
    programmes, current programmes and targets - counted through the same `_scope_statement` the
    operational counts use.  Targets are scoped through their programme rather than through a well
    column they do not have, which is the same rule the comparison itself applies.
*   **`doctor` counts the same four objects**, so "what does this workspace hold" stops omitting the
    plan.
*   **`records plan-actual`** prints `plan_actual_summary` with `--well`, `--program`, `--section`
    and `--metric`.  It computes nothing: the repository remains the single implementation, because
    a second one in the CLI is how a screen and a report come to disagree.

`sections_with_actual_depth` is counted rather than assumed.  The promoter writes the planned half
only, so a workspace where that number is 0 while `sections` is 1 is the normal, correct state - and
printing it is what makes the evidence boundary visible instead of merely documented.

A pre-existing crash was found by the empty-state test and fixed: `total_hours` is `None` when a scope
holds no NPT row ("nothing recorded" is not "0 h lost"), and formatting it with `:g` raised
`TypeError`, so `records summary` died on exactly the case this work makes interesting - a well that
is programmed but not yet drilled.

**Rejected.** Adding a `well_section` / `drilling_program` table to `records list` (the list verb
prints operational rows a promotion wrote, and a planned row is not one - `plan-actual` is the right
shape for the planned side); making `plan-actual` accept no scope and compare the whole workspace
(that is the defect ADR-0020 removed, reintroduced through a different door); computing variance
percentages or a pass/fail verdict in the CLI (a judgement, not a number the database states); and
attaching actual depths to sections so the new command would have something to compare - the corpus
still states no machine-readable section identity, and inventing one to make a screen look populated
is the failure mode this platform exists to avoid.

## ADR-0022 — Every plan-versus-actual scope is a constraint, never a precedence

ADR-0020 said the cross-well fallback "is removed rather than replaced with a cleverer guess". That
was **stronger than the code proved**. The confinement it added was written as

```python
if program_id and not (well_id or section_id):
```

so it applied only to a *bare* programme scope. Naming a programme **together with** a well or a
section skipped it, and `_match_target`'s name fallback reported one well's drilled depth against
another well's plan again — the same defect, reached through a different door:

```
plan_actual_summary(section_id=<B-11's section>, program_id=<A-3's programme>)
  well=B-11  '12 1/4 in'  planned=10450.0  actual=7777.0  VARIANCE    (false)

plan_actual_summary(well_id=<A-3>, program_id=<B-11's programme>)
  well=A-3   '12 1/4 in'  planned=8000.0   actual=None    NO_ACTUAL   (false)
```

The flaw was latent while `plan_actual_summary` had no production caller. ADR-0021 gave it one and
exposed `--well`, `--program` and `--section` as freely combinable flags, which made every
combination reachable from a terminal. A latent defect that becomes reachable is a defect — the same
reasoning ADR-0020 itself used.

**The rule, stated once:** a programme belongs to a well and a section belongs to a well, so every
supplied scope is a *constraint on the same intersection*, and supplying one never disables another.
The programme's well now confines the section side unconditionally. Scopes that contradict each other
therefore intersect to nothing and return `[]`.

That empty answer is the point. A caller naming A-3's well and B-11's programme has described no
well, and answering with *either* of them would be choosing which of the caller's two statements to
ignore. An id nobody wrote returns `[]` for the same reason and never falls back to a wider query —
previously an unknown `program_id` beside a valid `section_id` left the section side scoped only by
the section, so an unknown id quietly meant "skip this constraint".

No schema change, no migration, no new identity rule: the fix is one `WHERE` that now always applies.
Identity stays exact `(well_id, name)` relational matching — no normalisation, no aliasing, no fuzzy
or nearest-match inference was added or needed.

**Rejected.** Forbidding combined scopes at the CLI so the bug becomes unreachable (that hides a
repository defect behind an argument parser, and the combinations are legitimate — "this programme,
this section" is exactly what a reviewer asks); letting the most specific scope win (precedence is
what produced the contamination); and raising an error on a contradictory scope instead of returning
`[]` (an empty intersection is a correct answer to a well-formed question, not a usage mistake).

## ADR-0023 — Desktop Review Workbench is an optional read-only consumer

The first desktop consumer is a Qt Review Workbench, but the headless package remains the default.
`PySide6-Essentials` is therefore an optional `ui` extra and the `drillintel-ui` entry point imports Qt
lazily. A host without Qt's native runtime libraries receives an actionable launcher error; importing
`drilling_intelligence.ui` itself remains safe for the CLI and library.

The UI has one application boundary: `ReviewController` opens an existing `Workspace`, resolves wells
through `WellRepository`, builds the existing `DomainReviewRequest`, and delegates to
`DomainReviewService`. A single `QThread` worker performs the potentially slow review read and opt-in
citation audit. `MainWindow` and its Qt models only format the returned `DomainReview`, `ReviewRecord`,
`ReviewConflict` and `ReviewVerification` values. They do not use SQL, ORM sessions, search-sidecar
discovery, source-file hashing, a second query language, or a UI persistence store.

Current/history is a lifecycle request to the service, not a client-side row toggle. Citation verification
is an explicit button and remains the existing `CitationAuditor` path. Plan/actual rows, missing-side
states (`NO_PLAN`, `NO_ACTUAL`), calculation capability (`EXECUTABLE`, `STORED_ONLY`, `INCOMPLETE`,
`STALE`, `UNRESOLVED`), evidence states, provenance, scope, conflicts and truncation are displayed as
returned. Filters are ordinary Qt proxy-model presentation filters over the already loaded record set.

The workbench has explicit empty, truncation, audit-not-run, audit-result and worker error states. It has
no approval, edit, resolve, retire, supersede, delete, recalculate or persistence action. Closing the
window waits for the read-only worker and closes the existing workspace. Offscreen UI tests use the real
fixture and real `DomainReviewService`; they skip only when the host cannot load `QtWidgets`, preserving
the loader reason rather than treating a missing system library as a missing Python dependency.

**Rejected.** A UI-specific domain read model (it would duplicate lifecycle and evidence semantics),
search-sidecar discovery (it is not authoritative), a GUI-owned citation verifier or calculation engine,
local UI state tables, hidden truncation, automatic citation verification, and a dashboard with invented
scores or readiness/quality judgments.

## ADR-0024 — NPT roll-up is the only executable calculation capability in V1

**Status:** accepted (2026-09-19)

The calculation tables and generic `record_calculation` writer are deliberately broader than the
methods this repository can execute. Treating every stored row as executable, or treating every row as
`NOT_EXECUTABLE_IN_REPOSITORY`, loses two different truths: a stored result can be complete without a
local executor, while the NPT roll-up can be re-run from authoritative promoted evidence. V1 therefore
uses one narrow capability contract rather than a computation framework.

**Decision.** `EngineeringService.record_npt_rollup` is the only registered executable method:
`method_id = npt.hours_rollup`, `method_version = 1`, property `npt_hours`, unit `h`, one registered well as
scope, and deterministic four-decimal rounding with Python's existing `round(total, 4)` reporting policy after summing finite duration hours.
Only promoted, non-rejected NPT rows with complete evidence and resolvable current document versions are
eligible. Rows without duration are reported in validation and excluded from the total; malformed,
non-finite, rejected, cross-well, mixed-version, incomplete, or unsafe evidence fails closed before the
calculation is persisted. The executor re-reads authoritative NPT rows, does not trust the search
sidecar, and delegates the durable write to `EngineeringRepository`.

The method writes the existing `calculation` and `calculation_input` rows with content identity,
method/version, scope, validation, indexed inputs, outputs, source/provenance references, actor and
trigger metadata. Actor names and volatile timestamps are not calculation identity. Repeating the same
evidence is an idempotent no-op, concurrent duplicate writes resolve to one row, changed evidence is a
new historical row, and explicit `supersedes_id` preserves a revision chain rather than overwriting it.
SQLite borrowed sessions issue a physical `BEGIN` only when required; the repository does not commit a
borrowed session, and calculation plus input indexing remain one atomic transaction.

Domain Review, `records review`, the optional UI, stale detection, dependency impact and indexing are
read-only. They never invoke the executor. Review classifies stored rows as `EXECUTABLE` only when the
registered NPT V1 contract and current evidence are complete; as `STORED_ONLY` for a complete unknown
method; as `INCOMPLETE` for malformed contract/evidence; as `STALE` for an otherwise valid old source
version; and as `UNRESOLVED` for an otherwise valid missing dependency. Source navigation is projected
from existing provenance, document-version and locator metadata. No second evidence, audit, workflow or
execution-history system is introduced.

The CLI exposes the same boundary: `records rollup` is an explicit execution command, while
`records review` and `records impact` are read-only. JSON includes the stored calculation identity,
method/version, scope, validation, actor metadata and dependency/source observations without silently
recomputing a value. The UI exposes the stored execution/dependency labels and an opt-in open-source
navigation affordance; it does not calculate or mutate.

**Rejected.** A plugin marketplace or generic solver registry; recalculation while loading review,
indexing or detecting stale evidence; deleting or overwriting historical calculations; a second evidence
or audit table; relying on search results as calculation inputs; broadening the roll-up to field/project
scope; and using actor/time/UI metadata in semantic identity.

---

## ADR-0020 — Static document/domain promotion contracts (V2)

**Status:** accepted (2026-09-20)

**Context.** The repository has a broad document taxonomy and a broad knowledge/entity vocabulary,
but those are not evidence that a safe domain writer exists for every class. Treating every table,
folder item, search hit, or filename as a promotion candidate would fabricate operations, costs,
procedures, surveys, or invoices and would make unsupported coverage impossible to inspect.

**Decision.** `operations/contracts.py` is the single static registry for document-to-domain promotion.
It has one entry for every `DocumentClassification`, but only the existing `program` and `report`
handlers are allowed to write domain rows for `DRILLING_PROGRAM`, `DDR`, `NPT`, and `TIME_BREAKDOWN`.
The promoter resolves the contract before entering a writer. Every other class returns an explicit
`UNSUPPORTED` result (or remains extract/knowledge evidence) and is never routed through an arbitrary
NPT/table fallback. The registry names destination models and evidence requirements; adding a handler
requires a visible contract, a concrete writer and a certification test.

Promotion eligibility is checked against stored artefacts: classification, handler, recognised table or
field shape, quality/unit/linkage and provenance. Missing or ambiguous evidence is not normalized into
a value. Promotion result output distinguishes eligible, promoted, unchanged, unsupported, ambiguous,
missing artefact/well/provenance, invalid fields, conflict and error. A conflict does not overwrite a
row that a person may have confirmed. Planned program targets remain planned; actual section values
are not populated from them. Search is never authoritative.

**Consequences.** The coverage matrix is reviewable without reading implementation details, the CLI can
run an explicit unsupported audit, and a new taxonomy enum member fails at import until a contract is
chosen. Some classes remain evidence-only by design. This is preferable to a generic writer whose
output looks complete but cannot be defended.

## ADR-0025 — Workspace identity is attached at the persistence boundary, and scoped means scoped

**Status:** accepted (2026-09-26)

**Context.** A workspace-scoped `knowledge rebuild` exited 0 while reporting zero work over a
workspace that held fourteen documents. Every one of those documents had
`document.workspace_id IS NULL`. The documents existed; the column that joins them to the workspace
was empty; and every scoped query filters on that column.

The cause was that workspace resolution lived in the CLI, in a helper called `_workspace_row_id`.
The CLI was correct. Every other caller of `IngestionPipeline` — the desktop UI, the API, a test
fixture — passed no `workspace_id`, and the pipeline forwarded the `None` straight into
`IngestionRun` and `Document`. One caller out of several owned the only safety mechanism.

Three further defects were in the same family, each a scoped-looking call that quietly acted on a
wider population than its caller believed:

*   `DocumentRepository.by_identity(workspace_id, path)` dropped the workspace filter whenever
    `workspace_id` was falsey, turning a scoped lookup into a search of every workspace in the file.
*   Moving a workspace folder created a *second* `workspace` row, because `root_path` is the
    identity and the path changed — while ADR-0003 makes one SQLite file the system of record for
    one workspace.
*   A caller could pass a `well_id` and a `project_id` that contradict each other, and the mismatch
    was written through into the document and everything derived from it.

**Decision.**

*Identity is attached where documents are written, not where commands are parsed.*
`WellRepository.resolve_workspace_id(root)` is the single authoritative answer to "which registry row
owns this folder". `IngestionPipeline` calls it when the caller supplies no id, and the CLI delegates
to it instead of keeping its own copy.

An explicit `workspace_id` does **not** override the resolved identity — it is checked against it.
The first version of this rule only asked whether the id existed in this database, which was not
enough: with a second workspace row in the same file, a caller could take A's root, A's database and
B's id, and the persistence layer would file A's corpus under B. Physical source location and
persistent ownership would disagree, which is the exact failure the whole model exists to prevent.
So the explicit id is an assertion the caller can make, not an override it can exercise: if it
matches the resolved identity the ingest proceeds, and if it does not, it is refused.

Relocation is decided by evidence rather than by inference. A workspace is a folder you can carry
and ADR-0003 makes its SQLite file the system of record, so a genuine move carries the database with
it. `resolve_workspace_id` therefore only treats a path mismatch as a move when the new root
actually contains the database file this pipeline is connected to; otherwise it refuses, because
the alternative readings were both wrong — repointing the registered workspace at an unrelated
folder, or registering a second workspace inside a database that ADR-0003 says holds one.

The consequences of that one rule were measured rather than assumed, and four of them are worth
stating because a reader would otherwise guess:

*   **A copy is indistinguishable from a move, and inherits the identity.** A folder copied *with*
    its `.drillintel` contains the database, so it satisfies the evidence test exactly as a move
    does: the row is reused, `root_path` is refreshed, and the copy carries the original's
    workspace id. There is no honest filesystem signal that separates the two, so the system does
    not pretend to find one. The copy is **not** an isolated workspace. It diverges only because
    each folder now has its own database file, and each is its own system of record from then on.
    A copy made *without* `.drillintel` has no database to carry, is refused by the same rule, and
    an empty folder opened as a workspace simply registers itself.
*   **A move requires reopening the workspace at the new path.** Carrying the folder and calling
    `Workspace.open(new_path)` preserves the identity, refreshes `root_path` and leaves every
    document's ownership intact. Keeping the *old* connection and pointing a pipeline at the new
    folder is refused — deliberately. That connection still names the pre-move path, and SQLite
    would create a fresh empty file there on the next write, so the dangerous outcome is not a
    wrong row but a second database appearing where the first used to be.
*   **Paths are canonicalized with `expanduser().resolve()`, so aliases are the same folder.** A
    symlinked root, a trailing slash, a `.` segment and an unnormalized `corpus/..` all resolve to
    the row that already owns the folder and never register a second one; the stored `root_path`
    stays the canonical spelling rather than being replaced by whatever alias arrived. No
    case-folding is applied — the application does not promise case-insensitive paths.
*   **`run(root=...)` says where to read, never where to file.** A pipeline attached to workspace A
    may ingest a corpus staged anywhere, and those documents belong to A. The scan root plays no
    part in identity resolution, so a corpus from elsewhere cannot drag the workspace row with it.

Relocation is also **atomic in effect**: the evidence is checked before `root_path` is touched, so a
refused relocation leaves the registry rows, the documents, their ownership and the ingestion-run
audit trail exactly as they were. A rule that mutated first and validated afterwards would be worse
than no rule, because it would leave the registry describing a folder the workspace never lived in.

*Document identity is `(workspace_id, identity_path)`*, which is what
`uq_document_workspace_identity` already enforced. `by_identity` therefore requires a workspace and
raises without one; the genuinely global question is real, so it has its own name,
`any_by_identity`, and returns a list because the honest answer can be more than one.

*Creating a document requires a workspace.* `create_document` raises on a missing one unless the
caller passes `unscoped=True`, which is what the knowledge fixtures do. The column stays nullable in
the schema: the foreign key is `ondelete="SET NULL"`, so deleting a workspace row orphans its
documents on purpose, and that NULL has a meaning. What changed is that no production path can
*produce* one by forgetting an argument.

*A moved workspace is the same workspace.* ADR-0003 makes one SQLite file per workspace the system
of record, and a workspace is a folder you can pick up and carry. So a registry holding exactly one
row whose path no longer matches is that workspace after a move: the row is reused and `root_path`
refreshed. A registry holding *several* rows, none matching, is ambiguous and is refused rather than
guessed — a guess there files a corpus under the wrong workspace.

*Contradictory hierarchy is rejected.* A well belongs to one project; passing a well and a project
that disagree is an error, not something to repair, because repairing means choosing which of the
two the caller meant.

*Doctor is the authority for the contract.* Nothing in the schema can state "one workspace per
file", so `check_workspace_identity` does: two workspace populations in one database is a finding
(not a note, because every counter on the page is workspace-scoped and all of them become wrong at
once), and a document pointing at a workspace row that does not exist is a finding too. A NULL is
*not* a finding — it is counted as a note, because the cascade produces it legitimately.

**Consequences.** Ingestion resolves identity once per run, not per document. Relocation preserves
the row id and therefore every document's attachment. `""` in the search index means *unknown*, not
*all*: a document with no known workspace satisfies no workspace filter, and an unscoped query is the
caller asking a different question.

No migration. The column was already there and already nullable for a reason; the fix is that the
application stopped leaving it empty. Adding `NOT NULL` would be wrong while the schema's own
cascade produces NULLs on purpose.

## ADR-0026 — An actual casing run and a cement job get their own tables; the plan does not stand in for them

**Status:** accepted (2026-09-30)

**Context.** V7.1 admitted two more classifications to end-to-end promotion. Both had an obvious
place to go that would have been wrong.

For casing, `well_section.casing_program` and `program_target.casing_program` already existed. A
casing report names a string, a size, a grade, a weight, a connection and a shoe depth, and those
columns are a near match — so the tempting writer stores the run by updating the section it
"belongs" to. That would have overwritten design intent with field outcome, in the one place the
two are supposed to stay distinguishable. A plan that says 9 5/8 in at 9 200 ft and a report that
says 9 5/8 in ran to 9 350 ft are two statements by two different people at two different times,
and a single column can only hold one of them.

For cement there was no table at all, so the temptation ran the other way: put the numbers in
`attributes` on a document, or fold a two-stage job into one volume.

**Decision.** `casing_run` (migration 0014) and `cement_job` (migration 0015) are new tables,
version-owned like every other promoted domain. The casing writer never writes `well_section`,
`drilling_program` or `program_target`, and passes an empty hole size to section resolution because
a casing size is not a hole size.

Three consequences are load-bearing rather than incidental:

*A string's type is never inferred from its size.* A 9 5/8 in string is commonly intermediate and
commonly production; which one it is here is a fact about this well, not about the diameter. Only
an explicit type column counts, matched whole against a closed set, and a sheet without one stores
the string with no type.

*The source's own representation is the value.* `9 5/8` is stored as text with no numeric value.
Writing 9.625 instead would be a unit change nobody asked for, and it would be indistinguishable
from a source that had genuinely stated 9.625.

*Lead and tail are two quantities and top of cement is not shoe depth.* A two-stage job summed into
one volume is a number no source ever stated, and it destroys the only thing that made the record
useful. A source that states a total and no split records the total and leaves both stages unset.

A table that states both a planned and an actual shoe depth is refused outright rather than read
from whichever column looks authoritative.

**What this does not add.** No casing design and no burst, collapse or tension calculation; no
cement design and no annular volume, excess, hydrostatic, displacement, wait-on-cement or pressure
calculation. ADR-0024 stands: the NPT roll-up is still the only executable engineering calculation.
Every number in these two tables was stated by a source.

**Consequences.** Twenty-six classifications, eleven end-to-end certified, nine handlers. Both new
domains are projected into the structured index (ADR-0003's disposable half) under their own record
types. `CEMENT_REPORT`'s casing association is resolved only on an exact, unambiguous match against
the well's current runs; anything else leaves the link NULL with a diagnostic, because guessing
which string a cement job went behind is the kind of inference that turns a provenance chain into a
narrative.

## ADR-27 — Well control is its own record type, not a `WellEvent`

`WellEvent` carries exactly one measured quantity: `depth_md_value` + `depth_md_unit`. It has no
pressure column and no volume column at all. A well-control row states SIDPP, SICP, pit gain and a
depth, each with its own unit; routing it through `WellEvent` would push three of those four into
`attributes`, outside the schema's unit discipline, and a value with no stated unit would become
indistinguishable from one that had one. `well_control_event` therefore exists as its own
`origin=DERIVED`, version-owned table, and a well-control row is never written as a `WellEvent`.

## ADR-28 — HSE is its own record type, not `WellEvent(category="safety")`

`WellEvent.well_id` is `NOT NULL` with `ON DELETE CASCADE`. An incident at a camp, a warehouse or an
access road has no well, so the only ways to file it as a `WellEvent` are to invent a well or to make
the column nullable — and making it nullable would silently change the meaning of every existing
event row. `hse_incident` therefore carries a nullable `well_id` plus `project_id`/`field_id`/
`location_text`. A site incident keeps `well_id` NULL; `NULL` is not read as "no scope", it is read as
"not well-scoped", and the row remains findable by incident, location, project and field.

## ADR-29 — Spill volume and NPT hours are parsed but not stored, and that is an open decision

`HseIncidentEntry` parses `spill_volume_text/value/unit` and `npt_hours_text/value`, but
`hse_incident` has no `spill_volume_*` or `npt_hours_*` column, so both parsed values are currently
dropped on the way to the database. This is a **half-typed shape** and it is recorded here rather
than left implicit. It is *not* certified behaviour. The safe half holds today and is tested: a
`Lost Time (hr) = 6.5` cell never creates an `NptRecord`, and `npt_id` stays NULL on every row. The
two legitimate resolutions are (A) model the columns in a migration, or (B) stop parsing them and
keep only source text. Neither has been chosen; the decision is deferred, and no migration has been
written for either.

## ADR-30 — Known open gaps in the HSE well-scope rule

`_promote_well_control` refuses a row whose stated well contradicts its document
(`WELL_SCOPE_CONFLICT`). `_promote_hse` has no such check, because `HseIncidentEntry` has no
`well_name` field — the HSE table contract does not read a "Well" column at all. A row that names a
contradicting well is therefore not detected; it inherits the document's well. This is asserted as
the current truth in `tests/integration/test_hse_promotion_v72.py`, with a comment saying which
assertion to flip when the gap is closed. It is not certified.

## ADR-31 — Dates are parsed only from ISO-8601 dates, and unparseable wording is preserved

`_iso` deliberately accepts date-only ISO-8601 and nothing else, so that a timeline's holes are
visible instead of silent. Two consequences were found and fixed this session:

* `Date / Time` — the standard spelling on a real well-control log — was missing from both alias
  contracts (`normalise_label` keeps the slash, so `date/time` does not match `date / time`). Until
  it was added, **every** well-control and HSE row had `occurred_at = NULL` and `occurred_at_text =
  ''`. The spaced spelling is now an explicit alias in both modules.
* When `_mud_date` cannot parse, it returned empty wording and threw away the only evidence of *when*
  the source said something happened. Both V7.2 writers now keep the source's own wording verbatim
  in `occurred_at_text` and leave `occurred_at` NULL.

Fixtures state dates as date-only ISO accordingly. A clock time such as `08:20` is not parsed; it
survives as source text. That is a real limitation of the shared contract, not a defect in these
domains, and widening `_iso` would silently change every domain's behaviour.

## ADR-32 — V7.2 closure: what is a fact, what is wording, and who owns the scope

This resolves the two gaps ADR-29 and ADR-30 recorded as open. Those ADRs stand as the historical
record of what was found; this one is the decision.

**Spill volume is a first-class typed quantity.** `hse_incident` carries `spill_volume_text`,
`spill_volume_value` and `spill_volume_unit` (migration `0019`). The value is populated only where the
header also stated a unit, so `Spill Volume = 3` under a unitless header stays text with an empty
unit - guessing bbl for an environmental quantity is the guess that gets reported downstream in m3.
No conversion is applied. The value had previously been copied into a JSON `attributes`
side-channel, which made it look authoritative without being queryable; that copy is gone.

**Lost time is wording, not a quantity.** Both parsers keep `npt_hours_text` and neither has an
`npt_hours_value` any more. `NPT Hours = 6.5` states a duration; it does not authorise an
`NptRecord` - NPT is a classified record with its own contract, code and problem definition - and it
does not identify one either, because nothing in the cell names a row. `npt_id` stays NULL unless the
source named an actual NPT row. Storing a bare number with no unit discipline and no relationship to
keep would only invite someone to read it as one.

**HSE well scope is a row-level contract.** `HseIncidentEntry` carries `well_name`, so "the row said
nothing about a well" and "the row named a different well" are distinguishable. Six cases, all
exercised:

| document | row states | outcome |
| --- | --- | --- |
| site | nothing | promoted, `well_id` NULL |
| A-3 | nothing | promoted, inherits A-3 (the document's scope is authoritative) |
| A-3 | A-3 | promoted |
| A-3 | B-11 | `WELL_SCOPE_CONFLICT`, row not promoted |
| A-3 | ZZ-99 (no such well) | `WELL_SCOPE_CONFLICT`, row not promoted |
| site | A-3 | `UNRESOLVED_WELL_REFERENCE`, row not promoted |

An unknown name is refused by the same rule rather than resolved: matching a free-text well name
across a workspace is a guess, and a wrong guess files one well's spill in another well's history.
The well aliases are exact-match only, so `Wellness` or `Wellbeing` can never name a well.

**Date aliases are explicit, and source wording is evidence.** `Date`, `Time`, `Date/Time`,
`Date / Time`, `Date-Time`, `Date & Time`, `Event Date` and `Incident Date` are listed per domain
rather than handled by a normalisation rule that would let arbitrary headers collide -
`normalise_label` deliberately keeps the slash, which is why the spaced and dashed spellings had to
be listed on their own. A date that parses populates `occurred_at` and keeps the source wording in
`occurred_at_text`; a date that does not parse leaves `occurred_at` NULL and keeps the wording
verbatim. No timestamp is ever taken from a filename, an mtime, a report title or a neighbouring row.

**No inference anywhere in this.** No AI, RAG, embeddings, vector search or LLM is involved in any
V7.2 decision. Every field is either the source's own text, a number the source stated under a unit
the source stated, or NULL.

---

## ADR-33 — V7.3A: the field aggregate learns the operational domain

**Status:** accepted (2026-10-04)

V7.2 made well-control events and HSE incidents first-class citizens — schema, contract, promotion,
review, timeline and search. The field intelligence layer never learned about them. `FieldIntelligence`
could aggregate NPT, mud, problems, generic events and lessons, so a project summary could state a
total NPT figure while saying nothing about five recorded kicks, and the offset comparison could call
two wells alike without mentioning that one of them took a kick. That is not a missing dashboard; it is
an aggregate that is blind to a domain that already exists and is already indexed.

**Two new first-class aggregates.** `FieldIntelligence.well_control()` and `.hse()`, both also exposed
on `IntelligenceService`. `events()` is deliberately unchanged and remains the `WellEvent` aggregation:
a kick is not a generic event (ADR-27), and folding it in would have destroyed the distinction this
release exists to preserve.

**Every number is a grouped query.** Each method issues a fixed set of `SELECT`/`GROUP BY` statements —
one combined totals-and-presence aggregate, one group-by per breakdown, one undated count. Measured on
the real corpus: seven queries for `well_control`, eight for `hse`, independent of row count. No method
loads rows into Python in order to count them.

**Scope rules are inherited, not restated.** A well scope matches on `well_id` alone, so a site-only
incident can never be attached to a hole it never happened at. A field or project scope reports
`well_scoped_incidents` and `site_scoped_incidents` separately, and a site row keeps an *empty* well key
rather than borrowing one.

**Presence, never inference.** `with_pit_gain` counts rows carrying a pit gain — five of them — while
`by_event_type["kick"]` stays at one, because the contract refuses to infer a kick from a pit gain.
`with_lost_time_wording` counts wordings and is never summed into hours (ADR-32). There is deliberately
no total-pressure or total-volume key that could have added psi to a unitless number.

**Offset matching stays problem-driven.** `offset_candidates()` gains a descriptive `profile` of
well-control and HSE counts per candidate, but the equivalence key and the ranking are unchanged: shared
problem types, then shared hole sizes. A profile is never a safety ranking, and no "safer" claim is made
from a count of recorded incidents.

**Two registry gaps were closed, not just extended.** `retrieval.service._STRUCTURED_MODELS` mapped ten
of the fourteen structured record types; a type missing from that map is skipped silently, so a search
for `SIDPP` returned a hit that retrieval then could not resolve to its row. `well_control_event`,
`hse_incident`, `casing_run` and `cement_job` were all unreachable — including two types that predate
this release. Separately, `database.integrity.RELATION_ENDPOINT_MODELS` decided which record tables a
knowledge relation may name as an endpoint, and by that map's own contract a record table missing from
it is *not* an unsupported relationship but a **rejected write**: an edge pointing at a real,
provenance-carrying well-control row was being refused in exactly the way a typo in an endpoint name is,
making a genuine row indistinguishable from a caller bug. All four tables are registered in both maps
now. `test_integrity_and_golden_v73.py` pins the relationship between the six registries so a fifth
table cannot be added to one and forgotten in another.

**`doctor` was reporting full domains as empty.** `_record_counts` — the function behind
``doctor``'s "what does this workspace hold" answer — counted reports, operations, events, NPT, problems,
lessons, sections, programmes and targets, and nothing else. Every authoritative record table now has a
line, including well-control and HSE, both counted current-only so a superseded reading is not printed as
a live event. A domain missing from that list does not read as "not counted"; it reads as empty, which is
worse than not printing it at all.

**Consequences.** A project summary now carries both operational domains alongside the existing ones, and
every legacy key is untouched. Four record types that were silently unreachable through retrieval are
reachable again. Adding two aggregations to `summary()` moved the offset query constant from five to
seven; the invariant that mattered was scale-invariance, and it is now asserted at twenty-one *and*
forty-one candidates rather than by pinning a number.

## ADR-34 — V7.4: LOGGING and SERVICE_REPORT stay non-promotable, and why that is the decision

**Status:** accepted (2026-10-05)

Both classifications were carried as `KNOWLEDGE_SUPPORTED` with no domain writer, and the question for
this wave was whether either had finally earned one. Both were audited against the source shapes the
repository actually holds, and both answers are no. This records the reasoning, because "no writer yet"
is only defensible if the missing input is named.

**`SERVICE_REPORT` — `NOT READY`, insufficient deterministic source shape.** The repository's own golden
corpus contains `service_report_well-a3.txt`. Its entire content is two sentences: *"Service report."* and
*"Service provided: mud logging support; equipment used and personnel engineer crew."* Against the shape a
service record needs, it carries no job or report identity, **no company name at all**, no date or
reporting period, no named equipment, no named personnel, no result, no status and no revision semantics.
The only other company names anywhere in the fixtures are `Baker Hughes`, `Schlumberger` and `Halliburton`
appearing as *equipment manufacturers inside a BHA tally* - which is precisely the confusion to avoid, not
evidence of a job. Writing a `service_job` table now would mean inventing every field the domain needs and
then populating it from prose. `ServiceCompany` remains what it always was: an identity, not an activity.

**`LOGGING` — `NOT READY`, insufficient deterministic source shape.** The schema has no log table of any
kind, and no existing table can hold a log measurement without being misused. `mud_measurement` is a
property/value/unit table with **no depth axis**; `survey_station` has a depth axis but only fixed
trajectory channels (inclination, azimuth, toolface, TVD, northing, easting, DLS), so a curve would have to
be smuggled into a column that means something else. What is missing is not a table but the *inputs* a
deterministic contract would key on: there is no run-identity signal anywhere in the classification path,
no channel/curve identity column, and no logging source in the corpus at all. The architecture does contain
the right precedent - `survey_run` groups by `(table_id, run_label)`, records `station_identity` as
`NUMBERED`/`AMBIGUOUS`/`UNNUMBERED`, and refuses a section rather than guessing one via `AMBIGUOUS_SECTIONS`
- so a future log contract should follow that shape and require an explicit run key. It should not be
written before a real source exists to write it against.

**One real defect was fixed.** The LOGGING signature weighted `\bporosity\b|\bSW\b|\bVSH\b`, which are
*interpreted* petrophysical conclusions - the values this platform refuses to derive. A formation-evaluation
report therefore outscored a genuine acquisition report: measured, 0.94 versus 0.98 confidence, with a bare
vocabulary appendix at 0.96. Those patterns are gone, as is the bare `\bGR\b` alternative, which matched any
two-letter "GR" rather than a curve. The same interpretation report now scores 0.47 and a genuine acquisition
report still scores 0.98.

**The determination is executable, not prose.** `tests/integration/test_domain_boundary_v74.py` pins that
both contracts keep `level == KNOWLEDGE_SUPPORTED` with no `handler` and no `target_models`, and that the
vocabulary-only logging candidate, the interpretation report, the golden-corpus service fixture and a bare
company-name-with-a-date document each pass through the real ingestion and promotion pipeline writing **zero**
rows into any of the 48 tables. Refused promotion is not rejection: the documents are still ingested,
classified and citable with full provenance.

**Consequences.** No new table, no migration, no coverage-count increase. What changed is that the boundary
is now enforced by a test rather than by the absence of a writer, so a future wave cannot add one silently -
and the classifier no longer files an interpretation as an acquisition record.

## ADR-35 — V7.5: the decision pack is a read model, and a variance must prove its units

**Status:** accepted (2026-10-05)

The repository already held every decision-relevant truth - NPT, problems, plan/actual, costs, risks,
lessons, practices, recommendations, patterns, calculations - but each answer lived behind its own
read surface, so a reviewer had to assemble the picture by hand and could not see the *limitations*
as one object. V7.5 adds `DecisionPack`: a deterministic, plain-value, re-runnable read model for
exactly one scope (well XOR field XOR project), composed from the authoritative services rather than
re-querying them. It is deliberately **not** a table: a snapshot of yesterday's numbers would be the
staleness this layer exists to expose, so the pack carries a content identity over its own payload
instead of a row id, and `DecisionIntelligence` *is-a* `FieldIntelligence` so the pack's operational
numbers equal `fields summary`'s by construction. The one-scope rule is explicit: naming two scopes
is an error, because precedence between a well and a field would silently decide which caller
statement to ignore.

Auditing the execution section surfaced a real defect in `plan_actual_summary`: the row's `unit` came
from the plan side only, while the actual side's unit column was never read - yet `variance =
actual - planned` was computed regardless. Both unit columns are `NOT NULL` with defaults in today's
schema, so the bug was latent rather than live, but nothing in the contract *proved* agreement. The
comparison now states both units (`unit`, `actual_unit`) and refuses the subtraction when they
differ: `status=INCOMPARABLE_UNITS`, `variance=None`, `variance_state=INCOMPARABLE_UNITS`, surfaced
as the `incomparable_units` limitation. `ACTUAL_UNIT_UNSTATED` remains in the vocabulary for any
future metric whose actual unit is optional (days/hours are definitional and pass through as
`COMPARABLE` via `expects_actual_unit=False`). No conversion rule was added - this platform holds
none, and inventing metres-to-feet would turn a plan-versus-actual report into fiction.

Evidence honesty is part of the contract: searchable domains (NPT, problems, well control, HSE,
lessons, recommendations) carry `structured:<type>:<row-id>` identities that retrieval can resolve;
non-searchable domains (cost, risk, patterns, calculations, sections) carry sampled row ids or an
exact re-executable method+scope reference - minting a `structured:` id for a row the index cannot
resolve would be a dangling evidence link, which is the very failure the identity vocabulary exists
to prevent. Limitations and freshness are derived from real state only, observations are
count-derived sentences, and the claim-kind labels (`FACT` / `DERIVED` / `NOT_CHECKABLE`) are what a
future AI layer may branch on - this wave adds no model, no embedding and no prompt.

**Consequences.** No new table, no migration, no promotion contract, no search index change. The
pack adds one service (`IntelligenceService.pack`), one CLI command (`fields decision`, `--json`
stable), one workbench tab fed through `ReviewController.decision()` + `DecisionWorker`, and a query
budget measured at **41 SELECTs at both 8/4 and 40/20 cost/risk corpora** - scale-invariance is
pinned by test, so a future per-row aggregate fails the suite instead of shipping. `summary()` keys
are untouched; existing consumers keep working.

## ADR-36 — V7.6: comparison is a matrix of stated facts, never an inference

**Status:** accepted (2026-10-06)

The decision pack answers one scope; the question it cannot answer is the one engineers ask next -
"how does A-3 compare with B-11 and C-17 on the same basis, and what is actually comparable between
them?" V7.6 adds `ComparisonPack` (schema `well-comparison/1`) as a *matrix of per-subject values*,
not a score: each metric row carries one cell per well with its own value state
(`STATED`/`COUNTED`/`PARTIAL`/`UNASSESSED`/`NO_RECORDS`) and an overall verdict from `COMPARABLE`,
`INCOMPARABLE`, `MISSING`, `NOT_APPLICABLE`, `UNRESOLVED`, `STALE`. The hard rule is that comparison
is not inference: the pack may say "A-3 recorded 28.75 h and B-11 12.0 h" or "A-3 has 7 well-control
rows, B-11 has none", and may never say better/safer/cheaper/best-offset/lower-risk. A test sweeps the
observations and metric notes for that vocabulary; the candidate rows that `offset_candidates`
produces keep their recorded field names (`shared_problem_types`, `npt_hours`), because renaming a
count of shared attributes to a "score" would smuggle in exactly the judgement the method's own
docstring refuses.

Design decisions worth keeping:

*   **Units and scales are facts, not obstacles.** No conversion exists anywhere in the platform, so a
    row whose cells state different units (USD/NOK, psi/bar, m/ft, d/h, ppg/sg) becomes
    `INCOMPARABLE` with every source value and unit still visible and a machine-readable `units` map -
    the numeric comparison is refused, the data is not hidden. A stated value without a unit beside a
    stated value with one is `UNRESOLVED` (agreement provable neither way), and a single stated value
    is `MISSING` - one number cannot compare. Severity bands are additionally gated on the recorded
    `RiskRecord.scale` identity: identical single scale on every risk-carrying subject, else
    `UNRESOLVED`; differing known scales, else `INCOMPARABLE`; counts stay on screen in every case.
*   **Missing is not zero, and a counted zero is not missing.** Value states distinguish "no records"
    (`NO_RECORDS`: C-17 has no NPT rows, so its hours are not 0.0) from "records exist, source never
    stated a value" (`UNASSESSED`), from a genuine recorded zero (a count of rows in scope is 0 when
    there are none - `COUNTED`). Cells that are absent render as the workbench's em dash, never as 0.
*   **Reuse over re-implementation.** Per subject the pack calls the certified decision sections - the
    same folds `fields decision` runs - so a number cannot drift between the two read models, and
    evidence/limitations/freshness vocabularies are literally the same code. Candidate discovery is
    `offset_candidates` itself. New SQL exists only where comparison needs facts no pack carries:
    risk scale identity (one grouped query reusing the risk fold's membership and its current rule)
    and bounded structured row-id samples for the operational domains (one windowed query for all
    subjects). Shared hole sizes come from `ProblemOccurrence.hole_size_in` - the very column
    `offset_candidates` counts - so an explicit selection and a discovered one cannot use the same
    word for different things.
*   **Bounds are declared.** Discovery is bounded by `--offset-limit` (and an anchor with no recorded
    overlap is an error, never a broadened search); detail profiles are capped with
    `truncated_detail`; evidence samples cap at `--evidence-limit`. Query cost was measured before it
    was pinned: **6 + 39 SELECTs per subject**, identical at 2, 5 and 10 wells, with the 40-candidate
    world at 1612 SELECTs - a linear, fixed per-subject cost, never per metric.
*   **The analyst catalog is a contract, not a chatbot.** Sixteen fixed question ids, each declaring
    params, scope, output, evidence, lifecycle and missing-value semantics (`--list-questions`), each
    answered by composing the certified methods - including the full decision and comparison packs for
    the three pack-shaped questions. An unknown id fails with the list of real ids; a sentence is not
    a question; a date window on a current-state question is an error rather than a silently ignored
    flag. The output is AI-*ready* typed JSON (schema `analyst-answer/1`, content identity over its
    own payload) with no AI in it: no prompts, no models, no confidence, no embeddings.

Auditing the evidence chain surfaced one real defect inherited from V7.5: bounded row-id samples were
built with `str(row)` over one-column `Result` rows, producing stringified tuples (`"('cost-1',)"`)
instead of ids. Fixed at the source with `.scalars()` so every sample is the identity it claims to be.

**Consequences.** Read-side only: no table, no migration, no promotion contract, no cache, no search
index change; registry counts are untouched. New surface: `intelligence/comparison.py`,
`intelligence/analyst.py`, `IntelligenceService.compare()` / `.analyze()`, CLI `fields compare` and
`analyze`, a Comparison tab in the workbench (matrix table remains authoritative). The graphical view
deferred here is delivered in V7.7 (ADR-37) as inline SVG and a native painter over the same exhibit
contract, not as a second comparison. Tests pin semantics, negatives A-L, scale, fingerprint and CLI parity.

## ADR-37 — V7.7: an engineering report is a rendering of certified packs, not a new calculation

**Status:** accepted (2026-10-10)

The decision pack and the comparison pack answer the engineering question. They do not hand an engineer
a document they can file. V7.7 adds `ReportPack` (schema `engineering-report/1`) as a presentation
contract composed from those packs, plus a standalone HTML export and chart exhibits that plot only
values the source pack already states.

Design decisions worth keeping:

*   **Composition is not a second fold.** A single well calls `DecisionIntelligence.pack`. Every other
    mode calls `ComparisonIntelligence.compare`, including named offsets and discovered offsets, so
    selection, units, risk-scale identity, site-scoped HSE and truncation stay where V7.6 certified
    them. The report copies cells. It does not re-sum NPT, convert currency, score risk, or execute a
    stored calculation.
*   **The matrix stays authoritative.** Comparative HTML renders the comparison matrix before any chart.
    A chart is an exhibit specification (`horizontal_bar`, `grouped_bar`, or `state`) shared by the SVG
    renderer and the workbench painter. `INCOMPARABLE` and `UNRESOLVED` rows are not drawn on one axis.
    A null value is not a zero bar. Subject order is the selection order.
*   **Depth and logging stay unsupported.** Figure records carry caption, page, bbox and recovered text,
    not portable image bytes or curve samples. The report emits an explicit `UNSUPPORTED` depth exhibit
    rather than a log drawn from endpoints. `LOGGING` and `SERVICE_REPORT` remain `NOT READY`. The
    report does not issue a second timeline query.
*   **The file is offline and deterministic.** HTML inlines its CSS and SVG. No script, no event
    handler, no remote asset. Identity is `sha256_obj` of the report body; the output path and the
    clock are not inputs. The same pack renders to the same bytes. Export from the CLI and the
    workbench uses one renderer.
*   **Nothing is stored.** No report table, no cache, no migration, no new runtime dependency. Rendering
    adds no SQL on top of the pack it wraps.

**Consequences.** New surface: `reporting/`, `IntelligenceService.report()`, CLI `fields report`
(`--json` and `--output`), a Report page, and a chart strip on the Comparison page that does not hide
the matrix. PDF is not in this release. A true depth plot waits on point-level data the packs do not have.

## ADR-38 — V7.8: source lineage is a reading of the pack, and citation verification is optional

**Status:** accepted (2026-10-10)

An engineering report already carries the certified pack's evidence references. V7.8 makes those
references addressable from each section, table and metric, and adds an explicit check that a
retrieval-eligible sample still resolves and that a recorded file citation still matches. It does not
add a second retrieval engine, a second report model, or a stored audit.

Design decisions worth keeping:

*   **The report identity is unchanged.** Schema stays `engineering-report/1`. Traceability
    (`report-traceability/1`) is derived from a built pack and is not mixed into that hash. Default
    `fields report --json` remains `IntelligenceService.report(...).to_dict()`. Citation outcomes are
    not an input to the report identity.
*   **A link is a domain, not a number.** A metric links to an evidence reference only when the
    metric's domain is the reference's domain. A shared value, label, unit or position is not a link.
    Aggregate references keep their method and scope. A truncated sample says so. A reference that
    matches no engineering target stays in an unlinked ledger.
*   **Verification is opt-in and bounded.** `--verify-citations` resolves `structured:<type>:<id>`
    samples through `RetrievalService.resolve_structured` (the same authoritative batch read retrieval
    already uses) and re-reads file citations through `CitationAuditor.audit_items`. It does not build
    a fake `EvidencePackage`. The check cap is 40 identities, applied before the read. Omitted ids are
    counted. The JSON envelope is `engineering-report-audited/1`.
*   **No mismatch is not full verification.** `FULLY_VERIFIED` requires every attempted citation to
    match, with nothing unresolved, omitted, aggregate-only or not checkable. A missing file stays
    `UNREADABLE` and the overall status is `FAILED`. An operational error is `INCOMPLETE`. An aggregate
    method is not a claim that every row was opened.
*   **HTML states what was not done.** Without the flag, the appendix says citation verification was
    not requested. With it, the appendix names the overall status in text. Paths are not written into
    the HTML. A failed write leaves no partial file. Rendering and traceability issue no SQL.

**Consequences.** `fields report --verify-citations`, a workbench Verify citations action on the loaded
report, and an evidence-lineage appendix. No new table, migration, cache, dependency, or daemon.
`METADATA_REVISION` stays `0019`. PDF, embeddings and natural-language source matching are not in this
release.

## ADR-39 — V7.9: a citation match is not scope, freshness, or complete coverage

**Status:** accepted (2026-10-10)

V7.8 could treat a resolved row as support when its well id was empty, could follow a
`structured:` token whose embedded domain disagreed with the evidence reference, and could
reach `FULLY_VERIFIED` from citation status alone. V7.9 keeps those facts separate.

*   **Status precedence is fixed.** `FAILED` outranks `INCOMPLETE` when a mismatch or unreadable
    citation was completed. `INCOMPLETE` is an operational failure with no such finding, and it
    keeps the outcomes already known. `PARTIALLY_VERIFIED` is a finished audit with a coverage,
    scope, lifecycle, or checkability gap. `FULLY_VERIFIED` requires an in-scope, domain-agreed,
    current-or-explicitly-historical, checkable match of a complete enumeration. An empty audit
    is not that.
*   **Identity is validated before retrieval.** A structured sample is resolved only when its
    embedded domain is the evidence reference's domain and that domain is on the retrieval path.
    The returned item must still be that identity. A cross-domain token is not a lookup.
*   **Scope is the report's selected wells.** A single-well report uses `subject.id`. An empty
    well id is site-level evidence, not support for every selected well. A date window licenses
    a non-current row only for the windowed operational domains, and it does not call that row
    current.
*   **Coverage follows `EvidenceRef`.** `truncated` means the sample is not the count. One
    untruncated id is a direct record. Several untruncated ids are a complete enumeration, not
    one record. An aggregate remains method and scope. Duplicate target ids are not merged.
*   **The cap is unique identities, before the read.** Citation checks are not started for an
    identity that was not resolved. Repeating an identity does not spend the cap twice.

**Consequences.** `report-evidence-audit/1` gains scope, lifecycle, and domain fields. The report
schema and identity are unchanged. No migration. The workbench ignores an audit whose generation
or report identity is no longer the one on screen. CI runs the real offscreen Qt tests in a
separate job; a skip there is a failure of that job.

## ADR-40 — V8.0: a missing coverage field is not complete, and exit 134 is not a retry

**Status:** accepted (2026-10-11)

V7.9 left two holes. An audit entry with no `coverage` or no `relationship` could still be
treated as a complete enumeration, and the workbench job retried every process that exited 134
without keeping the first attempt or checking that the abort was the known runner signature.

*   **Coverage and relationship are explicit.** `FULLY_VERIFIED` requires `coverage=COMPLETE` and
    a direct or enumerated relationship. A missing field is a gap. An explicit `window.applied:
    false` is the report's window; a request date does not override it. A date window still does
    not make a cost, risk, or lesson row historical.
*   **Operational failures stay visible and path-free.** An unexpected exception during resolve or
    citation checking becomes `INCOMPLETE` with a redacted `operational_error`, unless a completed
    mismatch or unreadable citation already exists — that stays `FAILED`. A per-item citation
    error is isolated inside the existing batched read so an earlier conclusive check is not
    discarded. The audit does not write, and the report fingerprint is not rewritten.
*   **The Qt retry is a recorded policy.** `tools/qt_workbench.py` collects the real `tests/ui`
    nodes and fails if that set is empty, short, or does not match the declared tests. A node is
    retried only when its exit code is 134 and its log contains the known abort signature and
    does not contain an assertion or collection failure. Both attempt logs are kept. A retry
    success is a pass only under that policy. A skip is still a failure of the job.

**Consequences.** `report-evidence-audit/1` gains `operational_error`. No new dependency, table,
or migration. Alembic head stays `0019`.

## ADR-41 — V8.1: selected scope, redacted diagnostics, and required Qt logs

**Status:** accepted (2026-10-11)

V8.0 closed the missing-coverage and bare-exit-134 holes. Three narrower gaps remained.

*   **Selected wells are the subject.** When the report subject names wells, `request.well_ids`
    cannot add more. A request-only payload still uses those ids, because that is the only scope
    the pack recorded. A date window still does not make a cost, risk, or lesson row historical.
    A zero count with no sample remains count-only: the evidence reference does not carry a
    separate "query ran" flag, and that state is not complete verification.
*   **Diagnostics stay useful and path-free.** `safe_detail` removes tracebacks, absolute and
    relative paths (including paths with spaces), URL userinfo, and assignment-shaped secrets.
    Every isolated citation failure is kept, in identity order, up to five redacted lines. The
    workbench status text passes through the same redaction. `operational_error` remains one
    string on `report-evidence-audit/1`; its contents may now name more than the last failure.
*   **Workbench evidence is accounted for.** Collection compares pytest node ids with an AST
    inventory, so class methods, async tests, and parametrized cases are expected rather than
    rejected. A missing, extra, or duplicate node fails the job. The attempt-log upload is
    required: a green workbench job cannot waive a missing artifact.

**Consequences.** No schema bump, dependency, table, or migration. Alembic head stays `0019`.
`PARTIALLY_VERIFIED` remains exit 0; `FAILED` and `INCOMPLETE` remain exit 1. Workbench error
text is redacted by `core.redact`, which does not import retrieval or the citation auditor.

## ADR-42 — V8.2: prefixed secrets stay redacted, and CI totals are required

**Status:** accepted (2026-10-11)

V8.1 redacted `password=` and URL userinfo, but a word boundary treated `_` as part of the
word. `OPENAI_API_KEY`, `GITHUB_TOKEN`, `CLIENT_SECRET`, `refresh_token`, and
`POSTGRES_PASSWORD` therefore survived. Path redaction then ate the host of a `scheme://`
URL after the password was removed.

*   **Credential names may be prefixed.** An assignment is redacted when its name is a
    credential term or ends in one with `_` or `-` (`API_KEY`, `SECRET`, `TOKEN`,
    `PASSWORD`, `ACCESS_KEY`), and the same rule covers `DATABASE_URL` and connection
    strings. A letter glued to the term, as in `notasecret`, is not an assignment.
    Bearer and Basic authorization values are redacted. A bare connection URL keeps its
    host after the userinfo is removed. Ordinary diagnostic text and filenames remain.
*   **Test totals are an artifact, not a quiet-log side effect.** `pytest -q` on top of
    `addopts = -q` was `-qq`, which suppresses the summary line. CI now runs one quiet
    level. A session-finish hook writes the terminal-reporter counts, including xpass,
    which JUnit does not label. JUnit is the cross-check. The job always records
    collected, passed, failed, errors, skipped, xfailed, xpassed, exit, and runtime.
    A missing file, a disagreement, a zero collection, or a failed suite fails the job.
    The pytest log, the stats file, and the JUnit file are required artifacts. That
    record is not a second retry and does not change the Qt abort policy.
*   **Actions majors match the Node 24 runner.** `checkout`, `setup-python`, and
    `upload-artifact` are v7. The inputs this workflow uses (`fetch-depth`,
    `python-version`, `name`, `path`, `if-no-files-found`) remain. `setup-python` v7
    removed `pip-install`; this workflow does not set it. The bump is not a retry and
    not a way to hide a warning while keeping an unsupported action.

**Consequences.** No schema bump, dependency, table, or migration. Alembic head stays
`0019`. The Qt retry remains exit 134 plus the recorded abort signature, once, with both
logs kept. A passing workbench job after the `core.redact` import move is not evidence
that the historic abort is solved.

## ADR-43 — V8.3: Qt shutdown ownership, required exit records, and quoted secrets

**Status:** accepted (2026-10-12)

V8.2 left three residual holes.

*   **A closed window is not a destroyed window.** The workbench job still saw
    `QObject: shared QObject was deleted directly` and then
    `malloc_consolidate(): unaligned fastbin chunk detected` on
    `test_real_fixture_workbench_current_history_evidence_plan_actual_and_detail`,
    exit 134, followed by the one allowed retry. That warning is Qt's shared-ownership
    destructor. PySide 6.12, released 2026-10-08 and allowed by `PySide6-Essentials>=6.6,<7`,
    aborts in `destroyQCoreApplication` when a top-level widget is still alive at
    interpreter shutdown. `close()` only hides the window. The application and the UI
    fixture now delete top-level widgets with `shiboken6.delete` while `QApplication`
    is alive. Button callbacks are methods, not self-capturing lambdas. `closeEvent`
    waits for the decision and comparison threads as well as the others. A separate
    15-iteration qualification runs that node with no retry. A warning, abort, skip,
    or assertion in any iteration fails the job. The regular runner still retries only
    exit 134 plus the recorded abort signature, once.
*   **A missing shell-exit file is not a pass.** When `--exit-file` is supplied, the
    file must exist and contain one integer. That integer is compared with the session
    exit. Session stats do not replace a missing file. An unexpected pass fails the
    record. A skip is expected only when a headless UI test cannot load Qt. Quoted
    credential values, including values with spaces, are redacted without consuming
    the following sentence.
*   **No schema change.** Alembic head stays `0019`. Audit precedence, scope, and the
    one-retry policy are unchanged.

**Consequences.** A stability pass is evidence, not a proof that a native fault cannot
recur. The publisher's standalone mode, with no exit file argument, remains available
to tests. CI always passes `--exit-file`.

## ADR-44 — V8.4: a refused close is not a finished shutdown

**Status:** accepted (2026-10-12)

V8.3 deleted a top-level widget after `close()` and then continued. `close()` can
return false while a worker still holds the window. Counting that call and then
`quit()` or returning from `main` leaves a valid widget for interpreter shutdown,
which is the abort path. It is not a lifecycle.

*   **Validity, not a count.** `release_top_level_widgets` returns the widgets that
    are still valid after the pass. An accepted close is deleted with
    `shiboken6.delete` while `QApplication` is alive. A refused close is left valid.
    Production `finish_qt_application` does not return while one remains: it re-enters
    the event loop so the worker can finish. A sticky quit that would otherwise spin
    stops at 120s with process exit 4. That exit is a failed shutdown. It does not
    delete the live widget, it does not call `QThread.terminate`, and it is not
    evidence that the abort cannot recur. The fixture uses the same helper with a
    bounded wait and exits 3 if a widget is still valid. It does not `quit()` on that
    path. The production worker join stays 10s; tests may lower it only on the
    instance they construct.
*   **Evidence.** The stability runner still does not use the one-retry policy. It
    writes a manifest of relative log names, byte sizes, and SHA-256 hashes, plus
    the Python, PySide, and Qt versions when the toolkit loads. The workbench probe
    also writes `qt-logs/versions.txt`. A hash in the manifest is not a downloaded
    artifact, and a green qualification is still not a proof.
*   **Records.** A real pytest process exit recorded by the shell is compared with
    the session exit. The publisher does not rewrite either file. JSON and JUnit
    cannot conceal a missing, empty, or malformed exit file. Redaction covers a
    JSON-shaped assignment and a connection-string field without consuming the next
    field or sentence. A module whose name contains "ui" is not an expected skip
    unless it is a `tests.ui` case that could not load Qt.
*   **No schema change.** Alembic head stays `0019`. No new runtime dependency.

**Consequences.** Ordinary teardown must not complete while an owned top-level
widget is still a valid Qt object. The historical abort is not claimed to be gone.

## ADR-45 — V8.5: one shutdown budget, and the loop must have started

**Status:** accepted (2026-10-12)

V8.4 could report an external quit that never entered `QApplication.exec()`.
Qt ignores `quit()` before the loop starts, so that case did not exercise the
route that returns from `exec()` and then releases windows. The production
finish path also waited on a local event loop and checked the 120s ceiling
only after that loop returned. A sticky quit, or a loop with no quit at all,
could make the deadline either useless or unreachable.

*   **The loop has to start.** The external-quit test arms a `QTimer` whose
    slot calls `quit()` only after `exec()` is pumping events. `QApplication`
    handles that quit by closing visible windows and ignoring it if one
    remains. A worker that refuses `close()` would then leave `exec()` running,
    so the budget would never start. `create_application` accepts the quit and
    calls `QCoreApplication.exit(0)` without closing windows inside the quit
    sequence. The same `application_shutdown` path releases them afterwards.
    A non-GUI quit is not used to force the loop: on this host it waits for a
    GUI flush that does not return while the first quit is stuck.
    The parent subprocess timeout is the watchdog. The child does not install a
    signal handler and cannot disarm it. After `exec()` returns, the test calls
    `application_shutdown`, the same function `drillintel-ui` calls. A quit
    issued before `exec()` is not evidence.
*   **One clock.** Close, worker join, poll, and `processEvents` share the
    deadline. The production ceiling stays 120s and the worker join stays 10s
    while that ceiling still covers the join. A later attempt cannot start a
    join longer than the time still left. Waiting is `QThread.msleep` of the
    remaining slice. There is no local `QEventLoop.exec()` on this path.
    Destruction uses `shiboken6.delete`, not `deleteLater`. A short injected
    deadline uses the same production terminal and changes only the duration.
    Exit 4 is a failed shutdown. It is not `QThread.terminate()`.
*   **What is not intercepted.** `aboutToQuit` runs inside the quit sequence.
    Joining a worker or deleting a window there can deadlock, so that signal
    does not release widgets. `quit()`, `exit()`, and last-window-closed are
    handled when they return from `exec()`. A library or platform path that
    destroys the process without returning is not intercepted.
*   **Stability.** Both historic workbench nodes are qualified with no retry,
    fifteen fresh attempts each. A failure at any ordinal, including after 9,
    fails the gate. A later pass does not erase it. The manifest records node,
    ordinal, exit, duration, reason, and a relative-path SHA-256. Fifteen
    passes are not proof the abort cannot recur.
*   **Records and image.** The publisher validates the JSON root and field
    types. A wrong shape fails closed without the file body, a traceback, or a
    secret sentinel. Required jobs pin `ubuntu-24.04`. `ubuntu-latest` moves
    to Ubuntu 26 on 2026-10-19; that image is not a release image until the
    Qt job has been run on it. Actions stay at v7.
*   **No schema change.** Alembic head stays `0019`. No new runtime dependency.

**Consequences.** A green external-quit case is evidence only when the log
shows the loop started before the quit request. The historical abort is still
not claimed to be gone.

## ADR-46 — V8.6: real QThread shutdown, one deadline, Ubuntu 26.04 lane

**Status:** accepted (2026-10-13)

V8.5 proved the quit filter with a synthetic worker. That is not a `QThread`
integration test. A callback queued into `processEvents` can also outrun the
slice the coordinator asked for, so that slice is not a hard process bound.

*   **Real workers.** The external-quit, queued-quit, several-worker, and
    finish-race proofs own a `QThread` on a shown window. The loop marker is
    printed only after `exec()` is pumping. A quit from another thread is
    `QMetaObject.invokeMethod` with a queued connection, not a cross-thread
    `QCoreApplication.quit()`. `exit(7)` stays 7. A quit before `exec()` is
    recorded and is not a live-loop proof. The synthetic `Busy` modes remain
    and are labeled as not QThread integration. The parent subprocess timeout
    is a failed test, not exit 4.
*   **One monotonic budget.** The production join stays 10s and the ceiling
    stays 120s. Tests inject only the duration. The coordinator still starts
    one `QElapsedTimer`. A daemon thread sleeping on `time.monotonic` is armed
    only for the fail-closed path. It calls `os._exit(4)` and does not call
    Qt, delete a widget, or `QThread.terminate()`. `disarm` runs before a
    successful return so a finished cleanup cannot be turned into exit 4.
    Exit 4 is a failed shutdown.
*   **What is still not intercepted.** A platform or library path that never
    returns from `exec()` is not intercepted. This change does not claim that
    every `exit()` route is caught, and it does not claim the native abort is
    gone.
*   **Records.** Counts are integers. A boolean, a float, a list, a string, or
    a missing key is an unreadable record, not a zero. Diagnostics, skip
    reasons, and the step summary go through `safe_detail`. The sentinel is
    absent and the category remains.
*   **Evidence.** `tools/qt_evidence.py` hashes every release file under
    `qt-logs/`, including both historic nodes and the stability manifest.
    `evidence.sha256` is separate. A success claim with a failed attempt or an
    abort signature fails the gate. The manifest is not rebuilt from an
    unverified summary. Stability still has no retry.
*   **Image.** The release baseline remains explicit `ubuntu-24.04`. Actions
    stay at v7. `ubuntu-26.04` is a required compatibility job: install, Qt
    probe, genuine-QThread shutdown, the deadline subprocess, workbench,
    no-retry stability, publisher negatives, clean-install smoke, and a
    distinct evidence artifact. A failure fails the workflow. CPython 3.14 on
    Ubuntu 26.04 is uncertified until a runner executes it. `ubuntu-latest`
    moving to 26 on 2026-10-19 does not move the release baseline.
*   **No schema change.** Alembic head stays `0019`. No new runtime dependency.

**Consequences.** A green real-thread case is evidence only for the routes the
child actually ran. Fifteen stability passes are still not proof the abort
cannot recur.

## ADR-47 — V8.7: deadline completion is not success after expiry

**Status:** accepted (2026-10-13)

V8.6 armed a monotonic monitor, but `disarm()` set a done flag without reading
the deadline. If cleanup crossed the deadline and the coordinator disarmed the
monitor before that thread woke, the process could return success after the
budget was spent. The nested stability checksum had the same shape of bug: a
checksum can match a JSON document whose file entries do not match the logs.

*   **One deadline.** The coordinator and the monitor share one absolute
    monotonic timestamp. `now < deadline` may accept a completed cleanup.
    `now >= deadline` is expired, even if every widget is already gone. The
    clock is read inside the same lock as the completion flag. A late `disarm`
    returns false and does not suppress exit 4. A repeated `disarm` keeps the
    first decision. The production join stays 10s and the ceiling stays 120s.
*   **What the monitor does not guarantee.** It does not call Qt, delete a
    widget, or `QThread.terminate()`. Its diagnostic write is non-blocking so
    a full pipe cannot postpone `os._exit(4)`. A callback that holds the GIL,
    or a native call that stops Python threads, can delay the monitor until
    that call returns. The process must still fail closed afterwards. This is
    not a hard real-time guarantee, and it does not intercept a platform path
    that never returns from `exec()`.
*   **Thread identity.** `request_quit` compares the C++ thread with
    `shiboken6.getCppPointer`. Python wrapper identity is not thread identity.
    A cross-thread caller still uses a queued `invokeMethod`. `exit(7)` stays 7.
*   **Evidence.** Verification does not rewrite a manifest. The nested
    stability manifest's entries are checked against the files they name, so a
    checksum that matches a false inventory still fails. Workbench summary
    rows must be unique and must match the collection inventory and the
    documented retry rule. Successful shutdown transcripts are structured,
    redacted with `safe_detail`, and hashed with the rest of the archive.
    Stability remains 15 attempts on each historic node, with no retry.
*   **Image and schema.** The release baseline remains explicit `ubuntu-24.04`.
    Ubuntu 26.04 remains a required CPython 3.11 compatibility lane. CPython
    3.14 on Ubuntu 26.04 is not certified. Alembic head stays `0019`.
*   **CPython 3.14 datetime warnings.** The 166 warnings in the V8.6 CPython
    3.14 run come from the stdlib sqlite3 default datetime adapter, which
    CPython deprecated in 3.12, when SQLAlchemy binds a datetime. They are not
    hidden by a warning filter. A follow-up may register an explicit ISO
    adapter on the SQLite connection after proving the stored text still
    round-trips; that is not part of this shutdown fix.

**Consequences.** A green shutdown is evidence only that completion was accepted
before the deadline in the routes that ran. Fifteen stability passes are still
not proof the native abort cannot recur.

## ADR-48 — V8.8: a matching checksum is not an attempt record

**Status:** accepted (2026-10-14)

V8.7 checked nested file hashes and workbench exit codes. It did not check that
each `nodes[].records` entry agreed with its attempt log, and it accepted
`RETRY_PASS` from the summary pair `134` then `0` without reading attempt 1.
A shutdown transcript could also exist without distinguishing the child-process
exit from the Qt code.

*   **Attempt records.** Every historic node has ordinals `1..15` once, in
    order. `exit` is an integer, not a boolean. `duration_s` is finite and
    non-negative. `log` is the safe relative attempt path, and `sha256` is the
    hash of that file. The header's exit and reason, and the summary
    `ATTEMPT` line, must match the record. Recomputing the checksum after
    changing a record does not make it true. `versions.python` is required.
    The file inventory check remains separate. A successful V8.7 archive that
    already has this shape stays valid; the verifier does not rewrite it.
*   **Retry.** Workbench `RETRY_PASS` is one eligible abort, using the same
    `qualifies_for_abort_retry()` policy on the attempt-1 log bytes, then one
    success. Exit codes alone are not enough. `FIRST_PASS` is attempt 1 only
    and exit 0. Stability has no retry. The evidence tool loads the workbench
    module by path and does not run tests on import.
*   **Transcripts.** Each required shutdown mode has a versioned contract.
    Missing `schema_version` means version 1, so a V8.7 transcript still
    passes. The child-process exit, the Qt code in the markers, and the
    scenario result stay distinct. A child exit 0 that observed Qt exit 4 is
    not a clean shutdown. If the workbench summary shows
    `tests/ui/test_qt_shutdown.py`, every required transcript must be present.
    Transcripts stay redacted through `safe_detail`.
*   **Verify-only.** Verification does not change archive bytes, timestamps,
    JSON, paths, or checksums. `--write` hashes the files that exist and then
    verifies. It does not invent attempts or repair nested records.
    `evidence.json` and `evidence.sha256` stay separate.
*   **SQLite datetimes.** On the SQLite engines built by `build_engine` and
    `Database.from_url`, a datetime that would otherwise reach sqlite3 is
    written with the historical `isoformat(" ")` text. This is not a
    process-global adapter and not a warning filter. SQLAlchemy's own DateTime
    text, `YYYY-MM-DD HH:MM:SS.ffffff`, is left unchanged, including the
    existing naive read-back of timezone-aware values. No migration. The
    V8.8 CPython 3.14 artifact reported 154 warnings, not 166. All 154 were
    this same adapter: 24 in `test_migration_0005.py` and 130 in
    `test_migration_0008.py`. The 166 figure is the earlier V8.6 note, not
    that artifact. Those suites used a bare `create_engine`, so the new bind
    did not cover the writes.
*   **Unchanged.** The release image stays `ubuntu-24.04`. Ubuntu 26.04 remains
    the required CPython 3.11 lane. CPython 3.14 on Ubuntu 26.04 is not
    certified. Actions stay at v7. Alembic head stays `0019`. No new runtime
    dependency. A stability pass is still not proof the native abort cannot
    recur.

**Consequences.** A green evidence check means the records, logs, and
transcripts agree. It does not mean a future native abort is impossible.

## ADR-49 — V8.9: the warning path and the node section

**Status:** accepted (2026-10-14)

V8.8 bound datetimes on `build_engine` and `Database.from_url`. The CPython
3.14 artifact for that commit still reported 154 deprecated sqlite3 datetime
adapter warnings. It did not report 166. The 154 warnings were 24 in
`tests/integration/test_migration_0005.py` and 130 in
`tests/integration/test_migration_0008.py`. Those tests insert Python
datetimes through `text()` on a bare `create_engine`, which never received
the engine-scoped bind. SQLAlchemy's own `DateTime` processor was not the
source.

*   **SQLite.** `open_sqlite()` is the migration-fixture engine: the datetime
    bind, and no desktop pragmas, so foreign keys stay at SQLite's default.
    `upgrade()` installs the same bind on any SQLite engine it is given.
    Alembic's own online engine does too. A non-SQLite dialect is not
    rewritten. There is no process-global `sqlite3.register_adapter` and no
    warning filter. An unbound datetime still becomes `isoformat(" ")`. A
    value SQLAlchemy has already rendered as `YYYY-MM-DD HH:MM:SS.ffffff`
    is left unchanged. A raw `create_engine` that does not call the helper
    remains outside the guarantee.
*   **Warning count.** The V8.8 artifact count was 154, all of that adapter.
    The CPython 3.14 job reads `pytest-output.txt` and fails if that warning
    remains. A green job means that file contains zero occurrences. Any other
    warning total is the notice published from the same file, not a claim
    that the suite is warning-free. A local CPython 3.11 run cannot emit the
    3.12 deprecation and is not that proof.
*   **Stability summary.** An `ATTEMPT` line counts only inside its own `NODE`
    section. Each historic node appears once, with ordinals `1..repeats` in
    order, and the node failure count, node result, and single terminal
    result must agree. A line copied into another section does not satisfy
    the source node. Recomputing checksums does not hide a false line.
    Stability stays no-retry. The CI contract is still 15 attempts per
    historic node.
*   **Transcripts and versions.** `schema_version` must be the integer 1.
    A boolean, float, or string does not pass because it compares equal to 1.
    A missing version remains version 1, which is the V8.7 transcript.
    A successful Qt run must record nonempty Python, PySide6, and Qt versions
    in both `versions.txt` and the stability manifest, and those toolkit
    versions must agree. `unavailable` is not a successful run. CPython 3.14
    on Ubuntu 26.04 remains uncertified.
*   **Unchanged.** Release image `ubuntu-24.04`. Ubuntu 26.04 is the required
    CPython 3.11 lane. Five required jobs. Alembic head `0019`. No new
    migration or runtime dependency. Verify-only still changes nothing.
    `--write` still does not invent attempts. A stability pass is not proof
    the native abort cannot recur.

**Consequences.** The migration fixtures and the application migration engine
now share the datetime bind. A green evidence check means each summary line
belongs to its node. It still does not mean a future native abort is
impossible.

## ADR-50 — V8.10: versions, headers, and record order

**Status:** accepted (2026-10-14)

V8.9 required PySide and Qt versions to agree, and it required a Python
version in the stability manifest. `versions.txt` did not record Python, and
the verifier did not compare that manifest value with the file. An attempt
log's `node=` token was not compared with the historic node that owned the
file. A reordered `records` array still passed if the set of ordinals was
complete.

*   **Versions.** The Qt probe writes `python`, `pyside`, and `qt` from the
    same interpreter that later writes the stability manifest:
    `platform.python_version()`, `PySide6.__version__`, and `qVersion()`.
    A successful archive must have all three as nonempty strings, not
    `unavailable`, in both `versions.txt` and the nested manifest, and the
    two sources must agree. A missing or contradictory value fails after the
    checksums are regenerated.
*   **Headers.** Each attempt log's `node=` must be the historic node that
    owns that directory and record. A header that names the other historic
    node fails even when the path, hash, ordinal, exit, duration, and reason
    still match.
*   **Order.** `records` must be exactly ordinals `1..repeats` in that order.
    A swapped array fails after its checksum is regenerated. Summary-line
    order remains a separate check. Stability stays 15 no-retry attempts per
    historic node in CI. That is evidence about the runs that finished, not
    proof a future native abort cannot occur.
*   **Unchanged.** No new migration, runtime dependency, or retry policy.
    Alembic head stays `0019`. The SQLite datetime bind is unchanged. The
    V8.8 artifact still reported 154 adapter warnings, not 166. CPython 3.14
    on Ubuntu 26.04 remains uncertified.

**Consequences.** A green evidence check means the version sources agree and
each attempt belongs to its node in order. It does not certify a platform
that was not run.

## ADR-51 — V8.11: an Ollama adapter that does not write records

**Status:** accepted (2026-10-17)

ADR-0005 reserved `LLMProvider`, `EmbeddingProvider`, and `VectorStore`, and it
chose `httpx` against a local Ollama. Until this change the names were
configuration only. A doctor line that printed `provider = ollama` could be
read as a reachable model.

*   **Probe.** `drillintel ai status` sends one `GET /api/tags` when the
    provider is `ollama`, the endpoint is an http(s) URL without userinfo, and
    `[ai].capability_probe` is true. Success means the configured model string
    is listed exactly. A live server that does not list that model is
    unsupported, not successful. `doctor` and `Settings.summary` do not open a
    socket. `provider = none` and `openai-compatible` send no request; the
    latter is unsupported because this build has no second adapter.
*   **Calls.** `complete` posts non-streaming `/api/generate`. `embed` posts
    `/api/embed`. Transport failures retry at most three times. HTTP errors,
    including 401 and 403, are not retried. Redirects are not followed. Error
    strings carry a state and a status, not the response body and not the
    exception text. A URL with userinfo is refused and not echoed.
*   **Boundary.** Every result has `authoritative: false`. Extraction,
    knowledge, operations, reporting, retrieval, search, engineering,
    intelligence, documents, review, and ingestion do not import the adapter.
    No vector is stored. Alembic head stays `0019`. No new runtime dependency.
*   **Not claimed.** A successful probe is not a model download, not retrieval,
    and not proof that a future native Qt abort cannot occur. CPython 3.14 on
    Ubuntu 26.04 remains uncertified. The V8.8 adapter-warning count remains
    154, not 166.

**Consequences.** An operator can see whether a configured local model is
listed. The engineering record is unchanged if Ollama is absent, unauthorized,
or wrong.

## ADR-52 — V8.12: embedding responses and endpoint origins

**Status:** accepted (2026-10-17)

ADR-51 accepted an embedding when the response contained numeric rows. That
predicate treated `NaN` and infinity as numbers, accepted a missing `model`,
and did not require one vector per input. Joining `/api/tags` onto a base
that already had a path, query, or fragment could also request a different
URL than the operator configured.

*   **Embeddings.** A successful `embed` result has one finite vector per
    input text, one shared dimension, and a `model` string equal to the
    requested model. A missing model is a rejection, not an assumption.
    `NaN`, infinities, booleans, overflow, a short or long vector list, and
    inconsistent widths discard every vector. The failure reason does not
    include the response body. `authoritative` stays false.
*   **Endpoints.** An Ollama request uses an http(s) origin only. Userinfo,
    whitespace, a path, a query, and a fragment are refused before any
    socket is opened, and they are not copied into the status document.
    The probe timeout remains capped at 5 seconds. A non-finite generation
    timeout sends no completion or embedding request. Settings load rejects
    a non-finite number in a numeric setting that already has a minimum or
    a range.
*   **Unchanged.** `provider = none` and `openai-compatible` still send no
    request. `doctor` still does not probe. No vector is stored. No
    engineering package imports the adapter. Alembic head stays `0019`.
    The V8.8 adapter-warning count remains 154, not 166. CPython 3.14 on
    Ubuntu 26.04 remains uncertified.

**Consequences.** A malformed embedding cannot be reported as a successful
vector. A configured URL cannot be rewritten into a different request by
appending an API path.

## ADR-53 — V8.13: Windows launchers, and the Ubuntu Qt gate stays

**Status:** accepted (2026-10-17)

An engineer asked to run the installed CLI and the optional workbench on a
Windows workstation. The Ubuntu workflow already pins `ubuntu-24.04` and
keeps a separate Ubuntu 26.04 lane. `windows-latest` is a moving label, so
it is not a qualification target.

*   **Runner.** The Windows workflow uses `windows-2022`. It does not replace
    the five Ubuntu jobs or the 15-attempt Linux Qt qualification.
    `tools/qt_workbench.py` still invokes `xvfb-run`. The Windows UI job does
    not call that script and does not claim the Linux stability gate ran.
*   **Launchers.** A virtualenv program is `Scripts/<name>.exe` on Windows and
    `bin/<name>` on POSIX. Release smoke passes that path as one argv element.
    A path with spaces is not handed to a shell.
*   **Scripts.** Windows cannot `CreateProcess` a shebang file. A configured
    MinerU path that ends in `.py` is started with the current interpreter.
    No `shell=True` is added.
*   **UI import.** `fcntl` is not imported when the UI module loads. The
    deadline notice still uses `O_NONBLOCK` on POSIX. On Windows the notice
    is attempted on a daemon thread and waited on for at most 50 ms.
*   **Skips.** A skip whose reason is `this platform does not support
    symlinks` is expected and is not a pass. Any other non-UI skip still
    fails the totals record. Headless Qt skips stay limited to the existing
    `QtWidgets unavailable` reason.
*   **SQLite URLs.** `str(engine.url)` percent-encodes a Windows drive colon.
    That string is stored in Alembic's ConfigParser only after `%` is
    doubled. A containment check uses the decoded database path, not the
    encoded URL text. The connected URL is unchanged.
*   **Open files.** Windows will not rename a database file that still has a
    connection. A test that needs that move skips with `this platform will
    not move an open database file`. That skip is expected and is not a pass.
    A separate test renames the open database file itself. A refused rename
    leaves the original file and does not create the destination.
    ``shutil.move`` of the parent folder is not that test: it can copy before
    it fails. Closing the workspace and then moving the folder remains the
    supported move.
*   **Handle count.** ``GetProcessHandleCount`` is not a file-descriptor
    count. Two Windows 3.11 runs grew by 3 and by 11 during the same extract
    loop, so the counter cannot prove that five archives were not left open.
    That test skips on Windows with that reason. The skip is not a pass.
    Linux still measures ``/proc/self/fd`` with an allowance of 2.
*   **Owner pilot.** `tools/windows_pilot.ps1` runs the console checks in a
    disposable directory. It does not open a user-visible window and does not
    mark the manual checklist as run. Package installation and a provider
    probe are separate opt-in switches.
*   **Acceptance.** A green offscreen Windows job is not manual acceptance
    of the owner's desktop. `docs/WINDOWS_TESTING.md` is the operator route.
    `doctor` still does not probe a provider.

**Consequences.** Windows CI can install the package and start the console
scripts. The Linux stability evidence remains the Linux stability evidence.

## ADR-54 — V8.14: the Windows deadline monitor does not use ExitProcess

**Status:** accepted (2026-10-18)

On `4029ece`, the Windows offscreen UI job failed
`test_synthetic_deadline_is_supplementary_not_the_qthread_proof`. The child
did not exit 4. `PYTHONFAULTHANDLER` printed a stack whose newest Python
frame was `finish_qt_application`, during the 400 ms synthetic deadline.
The log zip was not downloaded; the annotation is the evidence. The same
test passed on `f42a5f4` and `b187678`. This is not a pass, and it is not
hidden by a retry.

`os._exit` on Windows calls `ExitProcess`, which notifies libraries. The
deadline monitor can reach that call while the GUI thread is inside Qt,
because `processEvents` releases the GIL. The process can then fault with
a code other than 4. The monitor now calls `TerminateProcess` with code 4
before `os._exit`. It still does not call Qt, delete a widget, or
`QThread.terminate` a worker. `os._exit(4)` remains the fallback and the
POSIX path. A fault inside Qt that happens before the monitor runs is
still a failure.

On `69c4bd4` the same test failed again. The child exit was `3221225477`
(`0xC0000005`, an access violation), not 4. `TerminateProcess` did not
stop that fault. The coordinator was still calling `processEvents` while
it was only waiting for a live worker. That can deliver the close the
pass just refused. While a pass releases nothing because a worker is
running, it no longer pumps. No schema change. Alembic head stays `0019`.

**Consequences.** Exit 4 is still a failed shutdown. A green Windows UI job
after this change is not proof that a native fault inside Qt cannot recur.

## ADR-55 — V8.15: the access violation stays an open fault

**Status:** accepted (2026-10-18)

V8.15 re-read the Windows UI job on `69c4bd4`. The child exit was
`3221225477`, not 4. The newest Python frame was still
`finish_qt_application`. C frames were not in the annotation, and the log
zip was not downloaded. This host is Linux and did not execute the child.
The cause is unproven. `TerminateProcess` did not prevent the fault.
Stopping `processEvents` while a pass only waits for a worker removes one
hazard. It is not a fix certificate.

*   **No repeat loop in required CI.** The existing assertion already fails
    on `0xC0000005`. Repeating that child 15 times in the required Windows
    UI job would turn an unproven fault into an intermittent required
    failure. That is noise, not a tighter proof. The job stays one
    execution, with the raw return code.
*   **Exit 4 is exact.** `is_fail_closed_shutdown_exit` accepts only the
    integer 4. It does not accept the unsigned or signed access-violation
    forms, and it does not accept a boolean.
*   **Skips stay skips.** The open-file move and the Windows handle-count
    measurement remain named expected skips. They are not passes.
*   **No schema change.** Alembic head stays `0019`.

**Consequences.** A green Windows UI job after this decision is still not
proof the access violation cannot recur. The owner checklist stays
unexecuted.

## ADR-56 — V8.16: one owner ends the process, and the loser stands down

**Status:** accepted (2026-10-20)

> **Correction (V8.17, ADR-61).** The phrase "the Python finalizer" in this
> entry names a mechanism that does not exist. `os._exit` on Windows is the
> CRT `_exit` → `ExitProcess`, which notifies the loaded DLLs
> (`DLL_PROCESS_DETACH`) and runs the native Qt/PySide6/shiboken teardown —
> it does **not** run Python interpreter finalization. The double terminal
> end described here is a real defect and is fixed; the crash it was
> associated with is real and is not withdrawn. See ADR-61.

ADR-54 moved the Windows deadline monitor from `os._exit` to
`TerminateProcess`, because `os._exit` is `ExitProcess` on Windows and
`ExitProcess` notifies the loaded libraries, so the Python finalizer runs
while the `QApplication` and a live `QThread` still exist. ADR-55 recorded
that the fault was still unproven.

V8.16 re-read the failing job at `317c553` (check-run `117917753945`).
The child exited `3221225477` (`0xC0000005`) instead of the contracted `4`.
The stack was `finish_qt_application:426` -> `application_shutdown:507` ->
`qt_shutdown_child.py:443` in the `deadline` mode, which is the **real
`QThread`** mode, not the synthetic one. The transcript markers were
`REAL_QTHREAD, LOOP_STARTED, QUIT_REQUESTED, ABOUT_TO_QUIT_WINDOW_VALID,
EXEC_RETURNED`.

The cause is now stated, and it is not the Qt call itself.

*   Two threads reach the same shutdown expiry. The coordinator polls the
    release budget; the deadline monitor guarantees the ceiling. When both
    fire, both tried to end the process.
*   The coordinator used `os._exit`, so it ran `ExitProcess`, which notified
    the libraries, which ran the Python finalizer while the `QApplication`
    and the live `QThread` still existed.
*   The monitor used `TerminateProcess`, which does not notify the
    libraries. The monitor's Windows path waits up to 50 ms for the deadline
    notice, and that wait is the window in which the two overlapped.

The evidence for the double end is in the repository, not in this report.
The implementation at `317c553` was loaded and the coordinator and the
monitor were raced into the same expiry: **two** `exit(4)` calls were
recorded. The regression test in
`tests/unit/test_qt_lifetime_contract.py` asserts exactly one terminal exit
and fails against that implementation.

The decision:

*   **One owner.** A process-wide arbiter owns the terminal exit. The first
    thread to claim it ends the process. The other stands down: it does not
    terminate, and it does not return into Qt or into interpreter teardown.
    A stand-down waits for the owner, bounded at three seconds, and then
    uses the same end-of-process path as a backstop.
*   **The coordinator ends the process the way the monitor does.** The
    standard streams are flushed first, because a forced end does not flush
    them, and then the process is ended with `TerminateProcess` on Windows
    and `os._exit` elsewhere. The Python finalizer no longer runs while Qt
    objects are alive.
*   **`is_fail_closed_shutdown_exit` is unchanged.** It accepts only the
    integer `4`. It still rejects `3221225477`, `-1073741819`, `True` and
    `0`. No assertion was weakened and no test was skipped.
*   **The fault is not closed.** A native Windows reproduction was not
    achieved in this mission. The mechanism is established from the source
    and from the reproduction of the double end, and the fix removes it, but
    a green Windows UI job is still not proof that the fault cannot recur.
    The owner checklist stays unexecuted.
*   **No schema change.** Alembic head stays `0019`.

**Consequences.** The shutdown contract is unchanged and now has a single
owner. A shutdown that loses the race ends the process exactly once.

## ADR-57 — V8.16: the dependency set is pinned, audited, and every action is a commit

**Status:** accepted (2026-10-20)

The repository declared version ranges and installed without a record of what
it actually installed. The audit found no known vulnerability in the runtime
set, but that was a property of a moment, not a property of the repository.

The decision:

*   **Constraints, not a lock.** `constraints/runtime.txt`,
    `development.txt`, `ui.txt` and `build.txt` pin the versions the CI
    proves. `pyproject.toml` keeps its ranges, so an operator can install a
    newer patch release. The repository installs one product on two
    operating systems and two runtimes with an optional Qt extra, and a
    single universal lock would either carry a resolution this platform
    never installs or pin the platform-specific Qt wheel everywhere.
*   **The pins are regenerated by a tool.** `tools/constraints.py` resolves
    a set in a throw away environment and writes the file. There is no
    second list to keep in step, and `--check` fails when a file was edited
    by hand.
*   **The audit has three outcomes and one failure.** `clean` passes,
    `vulnerable` fails, and an advisory-service outage is a recorded warning
    and a pass. A third-party outage is not a defect in this repository, and
    it is still written to `dependency-audit.json` so a silent outage cannot
    be mistaken for a clean audit. An audit that cannot decide is a failure.
*   **Every action is a commit SHA.** `actions/checkout`,
    `actions/setup-python` and `actions/upload-artifact` are pinned to the
    v7 release commits, verified against the upstream tags on 2026-10-20.
    A tag is a name that can move; a commit cannot.

The outcome at the time of the decision: the pinned runtime and UI sets
audit clean, with no known vulnerability. Every pin has a wheel for CPython
3.11 and 3.14, on Linux and on Windows.

**Consequences.** A dependency change is a reviewed change with a CI run
behind it. The cost is that a pin has to be renewed by hand, on purpose.

## ADR-58 — V8.16: one package boundary is type-checked, and coverage is measured

**Status:** accepted (2026-10-20)

The repository had no type checker and no coverage measurement. A suite that
is never measured has no baseline, so a change that removes coverage cannot
be told apart from a change that adds a feature.

The decision:

*   **One boundary.** `drilling_intelligence.core` is type-checked in CI
    with a strict profile: untyped definitions are an error, an incomplete
    definition is an error, a returned `Any` is an error, and an unused
    `type: ignore` is an error. That layer decides what a number means, so
    an imprecise annotation there is a defect and not a style question. The
    remaining packages are not checked yet; widening the boundary is a
    separate, dated change.
*   **Four real defects came out of it.** The state enums were declared as
    `type[StrEnum]`, which has no `parse`, so the annotation described an
    API the enums do not have. `Quantity.from_dict` coerced an arbitrary
    object with `float()`, which raised `TypeError` for a value that is not a
    number. `VocabMatch.to_dict` declared `dict[str, str]` and returned a
    boolean. The structured logger forwarded `**fields` into a call that has
    named parameters, so a field called `duration_ms` or `exception` was a
    second argument rather than data.
*   **Coverage is measured, not gated.** The coverage baseline is recorded
    on the floor runtime and published as an artifact. No threshold is
    enforced, because no measured baseline existed to set one against.
    Inventing a threshold is not a measurement.
*   **The policy test follows the pin.** The workflow policy test now
    asserts that every action in every workflow is pinned to a commit SHA
    that is recorded against its v7 tag. That is a stronger statement than
    the tag it replaced.

**Consequences.** The core layer is now held to a strict type profile in
CI. The number is a recorded baseline to compare against, not a promise.

## ADR-59 — V8.16: the native access violation is reproduced, measured, and not gated

**Status:** accepted (2026-10-20)

ADR-56 recorded the single-owner terminal exit and said the fault was not
closed. This decision records what the measurement actually showed, and it
corrects the earlier statement in one place.

**The fault is reproducible.** The Windows offscreen UI job at
`32483ed89c06981d7e8fdfb85639ec6ab129ca31` ran the shutdown stress
experiment with 25 attempts in each of two modes. Four of the fifty attempts
ended in the native access violation:

| mode | attempts | native access violations |
| --- | --- | --- |
| `deadline` (real `QThread`) | 25 | 2 — attempts 21 and 25 |
| `deadline-synthetic` (`threading.Thread`) | 25 | 2 — attempts 5 and 23 |

That is a rate of about 8% per attempt. The UI suite in the same job
reported 22 collected, 22 passed, 0 failed, 0 skipped.

**What this corrects.** ADR-56 established, from the source and from a
direct reproduction, that the old implementation performed *two* terminal
exits in the race. That is a real defect and it is fixed. It is **not** the
whole cause: with the arbitration in place the fault still occurs in about
8% of attempts. The earlier reading — that the double end explained the
fault — was too strong, and the fault is now measured rather than argued
about.

**Why the two modes matter.** The `deadline` mode runs a real `QThread`; the
`deadline-synthetic` mode runs a plain `threading.Thread`. They fault at the
same rate, so the live `QThread` is not the cause. What the two modes share
is the shutdown path itself: the coordinator in `lifetime.py` and the
deadline monitor.

**What is known about the remaining fault.** The coordinator does not pump
events while a worker owns the window, so in these modes the GUI thread is
inside `QThread.msleep` when the deadline expires, and it never touches the
window. The `processEvents` pump that an earlier revision of the coordinator
ran at that point — the one the code comments already name as the place a
Windows child access-violated — is skipped in these modes. The fault is
therefore not the pump in this configuration, and no cause has been
established for it.

**The missing evidence.** The run that reproduced the fault did not publish
the transcript of a faulted child, so the stage the child reached when it
faulted is not known. `tools/qt_shutdown_stress.py` now records the stage
tokens and the shutdown transcript of every failed attempt, and reports them
at error level. The next Windows run therefore says where the fault happens,
not only that it happened.

**The measurement is not a gate.** The known native fault is measured and
published; it does not fail the required job. ADR-55 already decided that a
repeat loop does not belong in required CI, for the same reason: a fault
that fires in a few percent of attempts turns a required job into a coin
toss, and a job that fails at random stops meaning anything. Every native
fault is still reported at error level with the count and the rate, the
transcripts are in the artifact, and `--gate` exists for an operator who
wants the run to fail on it.

**What still fails the run.** An attempt that ends with any exit code other
than `4`, other than the known native access violation, still fails the
step. The shutdown contract itself is unchanged: `is_fail_closed_shutdown_exit`
accepts only the integer `4`, and the UI suite's single deadline child is
still required to exit `4`.

*   **No schema change.** Alembic head stays `0019`.
*   **No speculative Qt refactor.** The cause of the remaining fault is not
    established, so the shutdown path is not restructured on a guess.

**Consequences.** The fault has a name, a rate, and a reproduction. The
remaining work is to find the stage at which it happens, and the
instrumentation for that is now in place.

## ADR-60 — V8.16: the faulting thread is inside a Python callback while the interpreter finalizes

**Status:** accepted (2026-10-20); the fix is implemented and verified on the Windows runner

> **Correction (V8.17, ADR-61).** The title says "the interpreter
> finalizes"; that is the wrong mechanism. On Windows `os._exit` is the CRT
> `_exit` → `ExitProcess`, which notifies the loaded DLLs and runs the
> native Qt/PySide6/shiboken teardown while the GUI thread is inside a
> Python callback — and it does **not** run Python interpreter
> finalization. The frames, the faulting thread, the access violation and
> the measurements all stand; only the label is corrected.

ADR-59 published the reproduction of the native access violation and withdrew
the earlier claim that the cause was known. This decision records the first
evidence that says *where* the fault happens, and the change that follows
from it.

**The evidence.** The Windows offscreen UI job at
`eab9323324a1aade38ea547febe3ffe079dd187a` published the innermost frames of
the faulting thread for every faulted attempt of the stress experiment. The
frames are:

| role | innermost frames (innermost first) |
| --- | --- |
| the thread that ends the process | `lifetime.py:625` → `lifetime.py:386` → `lifetime.py:447` |
| the thread that stands down | `lifetime.py:423` → `lifetime.py:439` → `lifetime.py:508` |

Read against the source at that commit:

*   `lifetime.py:625` is `event.type() == QEvent.Type.Quit` inside
    `_AcceptQuit.eventFilter` — a **Python callback invoked from C++**.
*   `lifetime.py:386` is `os._exit(code)` in `_end_process`.
*   `lifetime.py:447` is the `_end_process(...)` call in the monitor's
    `_terminal`.
*   `lifetime.py:423` is `time.sleep(0.02)` in
    `_stand_down_for_terminal_exit`; `439` is that call; `508` is
    `self._terminal()` in `enforce`.

**What the frames say.** The faulting thread is the GUI thread, and it is
inside a Python callback that Qt invoked from C++. A Python callback cannot
run safely while the interpreter is finalizing. The only way the interpreter
finalizes is `os._exit` — on Windows `os._exit` is `ExitProcess`, which
*notifies the loaded libraries*, so the finalizer runs on the terminating
thread, destroys the `QApplication`, and the GUI thread is left standing
inside a callback that belongs to the object being destroyed.

That is a mechanism that explains every observation: the fault is rare
(about 8% of attempts) because it needs the finalizer to reach the Qt
objects while the GUI thread is inside the callback; it happens in both
stress modes because both end the process the same way; it happens in the
UI suite too (the `35b0552` failure had stages up to `SHUTDOWN_BEGIN` and no
terminal attempt at all, so the process was already finalizing); and it is
not a live `QThread` problem.

**What changed.** ADR-54 and `35b0552` already removed the `os._exit` that
followed an *accepted* `TerminateProcess`. The frames show the fault on a
path that still reached `os._exit`, so the whole `os._exit` path is now
closed on Windows:

*   `_end_process` on Windows ends the process with `TerminateProcess` and
    returns. It never calls `os._exit`. The POSIX path is unchanged.
*   The `TerminateProcess` call is typed explicitly
    (`HANDLE`/`UINT`/`BOOL`). An untyped call passes the 64-bit handle as a
    32-bit argument, and a refusal then falls through to the very
    `os._exit` this path exists to avoid. A refusal is now retried and then
    raised, not swallowed.
*   A refused termination is reported (`TERMINAL_REFUSED`) and the process
    waits; the watchdog that bounds the parent's wait ends it. Reaching the
    exit code through the finalizer is the fault, and a failed shutdown
    that the parent reports is worth more than a native fault.

**What is verified, and what is not.** The change is verified by the source
contract (the Windows branch of `_end_process` cannot reach `os._exit`, and
the contract test says so structurally), by the unit tests, and by the local
suite.

**The Windows runner confirms it.** The offscreen UI job at
`282707395553b0212684293dd787ddb6644e9aec` (run `39416773889`, job
`118608029122`) published the UI suite green (22 collected, 22 passed, 0
failed, 0 skipped, exit 0) and the stress step published **no native-fault
annotation at all**, where the previous run at `eab9323` published ten. The
stress step ran for 96 seconds, the same as the run that faulted, so the
same fifty attempts ran: **zero native access violations in fifty
attempts**, against at least ten in fifty before.

The summary notice was truncated — GitHub keeps ten annotations of one level
per step, and the summary was the eleventh notice — so the count in the
evidence is the absence of failure annotations, not the summary line. The
summary JSON is in the artifact.

The root cause is therefore **established**: the interpreter finalizer,
reached through the `os._exit` line of `_end_process` on Windows. What
remains unproven is the owner's workstation, and that is what the manual
checklist is for.

**Consequences.**

*   The exit-4 contract is unchanged: `is_fail_closed_shutdown_exit` accepts
    only the integer `4`.
*   A refused termination now fails loudly (a reported refusal and a
    watchdog kill) instead of faulting.
*   The shutdown path is not restructured beyond this: no speculative Qt
    refactor, no change to the coordinator, no change to the deadline
    monitor.

## ADR-61 — V8.17: `os._exit` on Windows is a DLL detach, not a Python finalization

**Status:** accepted (2026-10-24); this corrects the *name of the mechanism* in
ADR-56 and ADR-60, and it withdraws nothing that was observed

ADR-56 and ADR-60 named the mechanism of the Windows native access violation
as "the interpreter finalizer". That name is wrong, and the error matters,
because a wrong mechanism sends the next engineer to the wrong layer.

**What the two decisions said.** ADR-56: "`os._exit` is `ExitProcess` on
Windows and `ExitProcess` notifies the loaded libraries, so the Python
finalizer runs while the `QApplication` and a live `QThread` still exist."
ADR-60: "A Python callback cannot run safely while the interpreter is
finalizing. The only way the interpreter finalizes is `os._exit`."

**What is actually true.** Three different things were merged into one, and
only the third is real:

| candidate mechanism | what it is | does `os._exit` do it? |
| --- | --- | --- |
| Python interpreter finalization | `Py_FinalizeEx`: `atexit` handlers, module `__del__`, type cleanup | **no** |
| CRT `_exit` / `_Exit` | the C runtime's immediate exit; skips `atexit` handlers and does not flush the streams | **yes** |
| Win32 `ExitProcess` | the Win32 process-termination entry point; notifies every loaded DLL and kills the other threads | **yes** (the CRT `_exit` reaches it) |
| DLL `DLL_PROCESS_DETACH` | each DLL's `DllMain(DLL_PROCESS_DETACH)` runs on the terminating thread | **yes** |
| native C++ static destruction | `__cxa_atexit`/static destructors in those DLLs, which is where Qt, PySide6 and shiboken tear down | **yes** |
| Qt / PySide6 / shiboken teardown | the Qt object tree and the shiboken bindings released by the above | **yes** |
| a fault on a thread already inside a Python callback | the observed shape: the GUI thread was inside `_AcceptQuit.eventFilter`, a Python callback invoked from C++ | **yes** — this is what the frames show |
| a stack dump that merely shows another thread | a thread that appears in a faulthandler dump but was not the faulting one | **no** — it is not evidence of anything |

**The evidence for the correction.**

*   CPython `Modules/posixmodule.c` (tag `v3.11.9`): `os._exit` is
    `_exit(status)`. There is no Windows branch in it and no call into
    `Py_FinalizeEx`. On Windows the C runtime's `_exit` terminates the
    process through `ExitProcess`.
*   Microsoft, *ExitProcess*: the function "terminates all threads within
    the calling process" and notifies every loaded DLL with
    `DLL_PROCESS_DETACH`; the documentation explicitly warns that a DLL
    whose detach handler waits on a thread that is being killed can
    deadlock, and recommends `TerminateProcess` for a forced end.
*   Microsoft, *TerminateProcess*: "This function does not notify DLLs"; and
    "if the target process is the calling process, the function does not
    return".
*   Microsoft, CRT `exit`/`_exit`/`_Exit`: `_exit` and `_Exit` "do not invoke
    `atexit` handlers" and do not flush the streams.
*   A public instance of the same mechanism: Electron issue #53091 records
    a real `EXCEPTION_ACCESS_VIOLATION_READ` inside a DLL detach handler
    during CRT `exit()` teardown.

**What is not withdrawn.** The crash was real: a native
`0xC0000005` access violation, observed in the Windows offscreen job, on a
thread that was inside a Python callback invoked from C++
(`lifetime.py:625` → `lifetime.py:386` → `lifetime.py:447`). The
measurements (at least ten faults in fifty attempts at `eab9323`; zero in
fifty at `2827073`) stand. What is corrected is the label: the teardown
that faulted was the **native** teardown — `ExitProcess` → `DLL_PROCESS_DETACH`
→ Qt/PySide6/shiboken static destruction — and not Python interpreter
finalization.

**What is not claimed either.** No specific DLL is named as the faulting
one; a stack dump that shows other threads is not evidence about them; and
nothing here is a cross-platform guarantee. The POSIX path (`os._exit`
after `flush`) is a different mechanism with a different contract and is
unchanged.

**What the code does now.** The Windows terminal path never reaches any of
the above. It goes through the injectable `_KernelTermination` adapter
(`TerminateProcess`), which does not notify DLLs; a refusal is reported
(`TERMINAL_REFUSED`) with its error code and is never converted into a
success; `fixture_teardown` uses the same `_end_process` boundary. There is
no `os._exit` fallback on Windows, and there is no `ExitProcess` fallback
anywhere in the package.

**Consequences.**

*   The exit-4 contract is unchanged: `is_fail_closed_shutdown_exit` accepts
    only the integer `4`.
*   The wording in ADR-56, ADR-60, `docs/WINDOWS_TESTING.md` and the
    end-to-end reports carries an additive correction pointing here; the
    original sentences are left in place, because the report history is
    evidence and erasing it would hide what was believed and when.

## ADR-62 — V8.17: the flaky workbench test was a window that outlived its workspace

**Status:** accepted (2026-10-24); the fix is implemented, tested and pushed

**The symptom.** The `tests/ui` suite aborted at the *end* of a full run —
after the last test had reported — with `QObject: shared QObject was
deleted directly` and `malloc_consolidate(): unaligned fastbin chunk
detected`, exit code 134. The same file passed when it ran alone, and the
abortion never appeared in an isolated run. The failure therefore belonged
to the *suite*, not to the test that happened to be running.

**The cause.** The `qt_app` fixture in `tests/ui/test_workbench.py` is
declared `@pytest.fixture(scope="session")`, so one `QApplication` serves
every test in the file. Each test built its own `MainWindow`, and each
`finally:` block only called `window.close()`. A closed `MainWindow` is not
a destroyed one: it keeps its `ReviewController`, its open SQLite session
and its Qt children alive, because nothing releases the top-level widget.
Six tests did that, so six windows — each with a controller and a database
session — outlived the per-test `workspace` fixture, which deletes the
workspace directory. At the end of the session the application was torn
down and the surviving windows were destroyed against a workspace that no
longer existed: the shared `QObject` was deleted directly, and the
allocator found an inconsistent heap. That is why the fault appeared only
in a full `tests/ui` run and never in isolation, and why it pointed at the
last test instead of at the six that caused it.

**The fix.** The tests now use the product's own release path,
`release_top_level_widgets(qt_app)` (`src/drilling_intelligence/ui/lifetime.py`),
in every `finally:` block — six call sites — and the session fixture
asserts that no top-level widget survived its teardown. The assertion is
what turns this class of defect into an immediate, local failure instead of
a distant native abort.

**What was not done.** No sleep was added, no retry was added, no
assertion was weakened, and nothing was skipped or xfailed. The
`window.close()` call is gone from the file, and a policy test
(`tests/unit/test_qt_workbench_policy.py`) asserts that it stays gone, that
the six releases stay, that the fixture stays session-scoped, and that the
teardown assertion stays.

**The evidence.** The suite passes; the fresh-process repetition (25
consecutive runs of the whole `tests/ui` directory, each in a new process,
each recorded) is in the V8.17 mission report, and the Windows offscreen
job runs the same suite.

**Consequences.** The product's release path is now exercised by the tests
that use it, and the fixture fails loudly instead of leaving a native abort
for a later run to explain.

## ADR-63 — V9.0: a source-grounded lesson-learned writer

**Status:** accepted (2026-10-31); implemented, tested and shipped

**The gap.** `LESSON_LEARNED` was `KNOWLEDGE_SUPPORTED`: a narrative TXT lesson
(`lesson_learned_ll-2025-014.txt`) was citable as knowledge and as evidence,
but no static contract could write a `lesson_learned` row from a document. A
candidate that required a table shape had to be invented, not reused. The
lessons a project actually accumulates are therefore not a writer until a
contract says what a lesson tally is, and what it is not.

**The shape that was chosen.** An XLSX sheet with an explicit header row.
The header must contain a `lesson` column (`lesson`, `lesson learned`, …) plus
at least one identifier column (`lesson code` or `title`). Optional columns are
`observation`, `context`, `recommendation`, `root cause`, `problem type`,
`well`, `field`, `project`, `section`, `applicable operations`, `hole size`.
A TXT narrative, a table with only a `lesson` column, or a table with no
`lesson` column is refused with `NO_RECOGNISED_TABLE` and remains evidence.
A footnote row with a description but no sizing is not a component; here a
row with no `lesson` text or with neither code nor title is not a lesson.

**What is not inferred.** `root_cause` is stored when the column exists and
left absent otherwise; `root_cause_status` is `KNOWN` only when the source
states a cause, else `UNKNOWN` — never `INFERRED`. Problem type is a closed
vocabulary token matched whole; an unknown string keeps its own token. Hole
size is kept as text plus a parsed numeric when the header stated a unit;
otherwise it stays text. Lesson wording is kept verbatim.

**Identity, idempotence and revision.** One promotion identity per row:
`promotion_identity(version_id, "lesson-learned", table_id, row_index, well_id, code)`.
A second promotion of the same version is `UNCHANGED` via `_confirm_row`.
A changed source creates a new `DocumentVersion`; the old derived lessons are
stood down (`is_current=False`) by `_supersede_by_document`, and the new row
gets `revision = prior.revision + 1` with `supersedes_id` pointing at the old.
A duplicate code in the same artefact is refused as `CONFLICT`; a row naming
a well that is not the document's well is `WELL_SCOPE_CONFLICT`; a
site-scoped document that is asked for a well is `UNRESOLVED_WELL_REFERENCE`.
All are exclusive outcomes, not silent merges.

**Governance.** A promoted lesson starts `DRAFT` with `origin=DERIVED`,
`document_id`/`document_version_id`/`identity_key` and a provenance entry that
carries the sheet, table id, row index and file hash. It requires evidence
(`provenance` plus any edge) and a reviewer distinct from `created_by`
(`promotion`) for `APPROVED`. Stale `expected_status`/`revision`/`updated_at`
and independent-actor checks are the same `ReviewActionService` boundary the
workbench already uses; the UI derives its actions from `available_actions()`
and executes them outside the GUI thread.

**Migration.** `0020` adds nullable `document_id`, `document_version_id` and
`identity_key` to `lesson_learned` with `uq_lesson_identity` and
`ix_lesson_version`, via `batch_alter_table` for SQLite. Manual lessons keep
`NULL` there; promoted lessons fill them.

**Tests.** 12 forensic cases in `tests/integration/test_lesson_promotion.py`:
two valid rows, missing shape, incomplete row, cross-well, duplicate in file,
revision supersession, idempotence, unsupported unit/provenance, TXT refused,
provenance re-read, human approval (self-approval and evidence gates), and
`root_cause` not inferred. A duplicate code from a different document is
`CONFLICT`.

**Consequences.** `LESSON_LEARNED` moves to `END_TO_END_CERTIFIED` (`v8`);
the coverage matrix becomes 14/7/5 with 12 handlers and head `0020`. The
knowledge-only TXT corpus stays valid and is still the negative case that
proves promotion does not invent from prose.

**Lifecycle qualification follow-up (2026-11-06; implementation, not a new product policy).** On code/test SHA `b3163bfef511fc93bd0fb57972f0cd672ab6c66c`, a source supersession sets the predecessor to `SUPERSEDED`, preserves its previous lifecycle in `prior_status`, and creates the successor as `DRAFT` without inheriting `approved_by`/`approved_at`. Lesson code identity is globally unique after trim + Unicode casefold among current rows; repository create/update/revision, promotion, and the database partial unique index enforce the rule. Focused lesson and exception tests passed 95/95; full Linux/Ubuntu/Windows suites passed on that exact SHA (see the Persian closure report). This note documents tested lifecycle behavior and does not authorize a source-removal or code-rename policy.

**Owner-gated gap.** If a source revision removes or changes a lesson code without an explicit successor, disposition/linking semantics remain unspecified. An isolated audit showed the resulting chain is refused by the chain validator when no current or withdrawn disposition exists, but the product does not yet define a complete approved behavior for source removal/rename. Do not infer automatic deletion, withdrawal, code reuse, or linkage; see `docs/PRODUCT_DECISIONS_REQUIRED.md`.

---

## ADR-64 — The v1 release runtime is CPython 3.11; 3.14 stays compatibility evidence

**Status:** accepted (2026-12-16)

**Context.** The Phase 0 production-readiness audit row B-008 recorded an
inconsistency: `pyproject.toml` set the floor to 3.11 while its comment named
CPython 3.14 as the product target (ADR-0002), and the requested deliverable —
a Windows 10/11 64-bit EXE installer — needs one pinned runtime to build
against. The audit's fix is explicit: use Python 3.11 for the v1 Windows
installer because the baseline CI lane and the requested target align there,
and leave the broader Python compatibility tests as non-release evidence until
explicitly changed. The Phase 8 installer workflow (`.github/workflows/ci-installer.yml`)
already builds and smokes the installer on CPython 3.11; this ADR records the
decision that fact rests on.

**Decision.**

*   **Release runtime = CPython 3.11.** The v1 Windows installer, its install
    smoke, and the release baseline run on CPython 3.11. The `requires-python`
    floor stays `>=3.11`; no dependency range or policy changes with this
    decision.
*   **CPython 3.14 lanes are compatibility evidence, not release
    qualification.** The cp3.14 CI legs (Linux, Ubuntu 26.04, Windows) keep
    running and keep their existing gates; passing them does not qualify a
    release, and failing them does not by itself block one — they exist to keep
    the floor honest until the release runtime is explicitly changed.
*   **ADR-0002 stands, refined in part.** The floor (3.11) and the long-term
    target (3.14) are unchanged for development; ADR-64 only pins which runtime
    *ships* in v1. Changing the release runtime later requires a new ADR that
    names the new installer lane, exactly as this row demanded for 3.11.

## ADR-65 — Owner-delegated answers to the open product decisions: keep the fail-closed defaults for v1 (2026-12-29)

**Status:** Accepted for v1. Delegated by the owner, who asked for all open items to be answered in the optimal way and executed.

**Context.** `docs/PRODUCT_DECISIONS_REQUIRED.md` lists five open milestone decisions (OpenAI-compatible adapter, embedding sidecar, skills runtime, additional calculation method, additional document-class writer) and one open question on source-revision lesson disappearance. Each carries a safe default, and the register forbids implementing any of them before written acceptance evidence exists.

**Decision.**

* Each open item is answered with its safe default, recorded in the register under "Recorded answers — 2026-12-29". No new adapter, vector store, skill executor, calculation method, document writer or lesson-revision behaviour is added in v1.
* The fail-closed behaviour tested by `tests/unit/test_product_decisions.py` is the v1 behaviour and remains authoritative.
* Items that need physical hardware, a clean machine, content acceptance, company templates, PostgreSQL, MinerU/OCR or field use stay NOT RUN / NOT QUALIFIED / OWNER-GATED and are not closed by this ADR.

**Consequences.** v1 scope is closed on the product side. Reopening any item requires a new dated section in the register with written evidence, and a new ADR that replaces this one for that item.
