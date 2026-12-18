# Engineering Program and Procedure Capability Plan

> **2026-12-13 bounded Windows-installer update:** the B-007 / PR #11 row's
> buildable portion now exists: `packaging/` holds the PyInstaller one-folder
> spec, frozen entry, LICENSE copy, pinned build script, NSIS per-user installer
> (Start Menu shortcut, README + license, silent install/uninstall) and an
> install smoke driven by the launcher's `--smoke-test` self-check; an additive
> `CI Windows Installer` workflow builds and smokes it on windows-2022 with
> Python 3.11 and uploads the installer artifact. What remains open under
> B-007 is exactly the physical part — Windows 10/11 and clean-machine
> acceptance — plus first-run automatic default-workspace creation, as written
> in the audit. See `docs/mission-reports/PHASE8_WINDOWS_INSTALLER_2026-12-13.md`.

> **2026-12-18 bounded first-run/runtime update:** the acceptance-matrix "Installer / first run"
> clause of B-007 gains its non-physical half: a bare `prog-proc-ui` launch creates the default
> workspace under the local app data directory, stamps the schema and opens it, degrading to the
> empty shell on failure; `--workspace` overrides it. B-008 is closed by **ADR-64** (release
> runtime CPython 3.11, matching the installer pin; floor `>=3.11` unchanged) plus the corrected
> pyproject comment and an identity-test lock. Physical Windows 10/11 and clean-machine
> acceptance, whole-B-007 acceptance and content gates remain open. See
> `docs/mission-reports/PHASE9_FIRST_RUN_WORKSPACE_2026-12-18.md`.

> **2026-12-13 bounded export-layout update:** the acceptance-matrix "Export" row's
> remaining PR #10 layout keys are now implemented for Program exports: the required
> table of contents over lettered sections A–Q with explicit stored placeholder state,
> page breaks before sections A/D/J/Q in DOCX/PDF (HTML gains a linked TOC), and the
> appendices block — source register, real stored revision history via a read-only
> repository query, declared-attribution approval blocks, and outstanding owner
> decisions derived only from stored fields. This does not close final DOCX/PDF content
> acceptance, company templates, whole-product B-006 acceptance, installer or physical
> acceptance. See `docs/mission-reports/PHASE7_EXPORT_LAYOUT_2026-12-13.md`.

> **2026-12-13 bounded export-acceptance update:** the acceptance-matrix
> "Export" row now has a bounded approved-path implementation: an acceptance
> suite exports an APPROVED sample Program and an approved linked Procedure
> through JSON/HTML/DOCX/PDF in a temporary workspace with declared
> approver/reviewer attribution, no draft watermark and no-clobber publication;
> `export.py` renders a redaction-aware source-register appendix in all four
> formats plus a DOCX cover page with a revision/approval control table and a
> PDF cover page. An additive Windows CI `export-smoke` job stages and uploads
> the eight approved artifacts for inspection. The `table_of_contents` and
> lettered A–Q `section_page_breaks` layout keys remain unimplemented, and this
> does not close final DOCX/PDF content acceptance, company templates,
> whole-product B-006 acceptance, installer or physical acceptance. See
> `docs/mission-reports/PHASE6_EXPORT_ACCEPTANCE_2026-12-13.md`.

> **2026-12-13 bounded guided-import update:** the acceptance-matrix "Import/provenance" row
> now has a bounded native local-file implementation for text/markdown/log, CSV/TSV, text-layer
> PDF, DOCX and XLSX/XLSM/XLTX/XLTM. The Qt Source Extraction page creates
> `EXTRACTED_UNVERIFIED` Program/Procedure DRAFT items with SHA-256-verified local-file
> provenance and routes accept/edit/reject through a local-file decision path. This is not
> MinerU/OCR, a network service, a registered document version, an inferred engineering value
> or controlled operating content. The legacy registered-document path remains intact; company
> templates, full MVP-3/4/6 content, calculations, export qualification and physical acceptance
> remain open. See `docs/mission-reports/PHASE5_GUIDED_SOURCE_IMPORT_2026-12-13.md`.

> **2026-12-13 bounded template update:** the acceptance-matrix "Templates" row now has a
> versioned, content-only implementation for the professional Program and operational
> Procedure skeletons. v1 definitions remain immutable/readable; v2 adds explicit
> placeholders, controlled-source requirements, approval blocks and export-layout
> metadata without adding engineering values or controlled operating instructions.
> Creating from either version still copies structure only and leaves DRAFT validation
> incomplete. This does not close MVP-3/4/6 content, calculation or export qualification.
> See `docs/mission-reports/PHASE4_TEMPLATE_HARDENING_2026-12-13.md`.

**Baseline for this mission:** authorized branch `arena/5957b76d-prog-proc` is based on remote SHA `d11b12510017274adf0cf5488ccfff3bf075211b`. Historical exact-SHA Linux run `47489098931` and Windows run `47489098985` succeeded on that baseline (Linux: 15 jobs succeeded, optional replay skipped; Windows: 14 jobs succeeded). Linux CPython 3.11/3.14 each reported 3,134 collected / 3,043 passed / 91 skipped; Ubuntu 26.04 CPython 3.14 reported 3,134 / 3,133 / 1; Windows CPython 3.11/3.14 each reported 3,134 / 3,037 / 97. These historical runs establish baseline only and do not qualify mission changes. Qt-enabled CI validates only the tested UI/workbench suites; local UI tests that skip for missing `libGL.so.1` are not a pass, and neither is physical desktop acceptance. Final qualification must identify the exact code SHA and fresh Linux/Windows run IDs.

The baseline contains NPT lifecycle migration `0032` with append-only attributed events and SQLite transition/audit guards, plus `survey.minimum_curvature` V1 with persisted inputs/outputs, source lineage, and explicit `NOT_QUALIFIED` status. It does not implement ISCWSA survey uncertainty, anti-collision, toolface, or approved field-design qualification. The current mission adds audit events for exact Program-link changes, makes stale-link reads projection-only, and includes explicit MISSING entries for absent canonical Program sections in generated source maps. These changes are not yet CI-qualified; historical baseline runs do not qualify them. Qualification must be reported against the exact SHA.

**Authority:** this file is the engineering Program/Procedure capability plan; `docs/PRODUCT_CAPABILITY.md` is the single whole-product inventory. Historical reports remain historical evidence. Product state remains local-first, SQLite-qualified, single-user, Pre-Alpha; PostgreSQL, authentication, and physical-desktop acceptance are not claimed.

## 1. Existing engineering capabilities from the project's beginning

Status vocabulary: **usable** = public workflow and persistence exist; **service-only** = repository/service has behavior but no ordinary user mutation surface; **extract-only** = source parsing/promotion boundary only; **read-only** = projection; **partial** = a narrower subset exists; **owner-gated** = no authority to decide the engineering rule; **not qualified** = no acceptance evidence. UI/CLI entries describe public user paths, not merely Python APIs.

### Capability inventory

1. **Well, project, field, and section hierarchy** — scope/identity records and planned-vs-actual separated values. Sources: `database/models.py` (`Project`, `Field`, `Well`, `WellSection`), `wells/repository.py`, `wells/workspace.py`; CLI `drillintel wells`; UI well selector, Overview, Sections. Tests: `tests/unit/test_cli.py`, `tests/integration/test_well_section_contract.py`, `test_section_population.py`, `test_plan_actual_forensics.py`. Workflow: register a well, inspect its sections, and record actuals through the operational/workbench flows. **Usable for registry/operational data; not a trajectory or full well-design editor.**
2. **Drilling Program identity/revisions/status/scope** — `DrillingProgram` has identity, scope, author/reviewer/approver strings, schedule dates, provenance, lifecycle and supersession. Sources: `database/models.py`, `engineering/repository.py`; CLI: no Program authoring group at the baseline; UI: Review Workbench is read-only for Program records. Tests: `tests/integration/test_engineering_lessons.py`, `test_program_promotion.py`, `test_plan_actual_forensics.py`, `test_domain_review.py`. **Service-only** before this mission slice. Approval attribution is not authentication; repository approval itself does not prove engineering adequacy.
3. **Program targets and plan-versus-actual** — `ProgramTarget` stores named planned section targets, selected hole/casing/depth/duration/mud/NPT/cost values, explicit units, provenance and attributes; `EngineeringRepository.plan_actual_summary` compares supported metrics while preserving absent-side and unit mismatch semantics. Sources: `database/models.py`, `engineering/repository.py`, `operations/program.py`; no baseline Program mutation CLI/UI. Tests: `test_well_section_contract.py`, `test_section_population.py`, `test_program_promotion.py`, `test_plan_actual_forensics.py`, `test_engineering_lessons.py`. **Service plus extraction/read projection; not a complete Program document.**
4. **Program document extraction/promotion** — typed extraction fields with quality, units, provenance/locators; only valid unambiguous supported fields become targets, otherwise skipped with reason. Sources: `operations/program.py`, `operations/promote.py`, `extraction/{pdf_text,fields,normalized}.py`; public user path is ingest/intake plus promotion, not a structured editor. Tests: `tests/integration/test_program_promotion.py`, extractor suites. **Extract-only/narrow promotion; never auto-approval.**
5. **Procedure records/revisions/lifecycle/references** — `ProcedureRecord` stores title/type/scope/description/source/revision/approval attribution and knowledge relationships to Program, standard/document version, lessons, calculations, risks, etc. Sources: `database/models.py`, `engineering/repository.py`; no baseline public mutation CLI/UI; read-only domain review only. Tests: `tests/integration/test_engineering_lessons.py`, `test_domain_review.py`, knowledge integrity tests. **Service-only; generic description is not an operational procedure.**
6. **Operational activities, events, and manual DDR** — versioned manual DDR authoring, activities, review, revisions and read-only comparison; current public CLI/UI exposes DDR workflows. Sources: `operations/ddr.py`, `operations/repository.py`, `operations/ddr_comparison.py`, `ui/main_window.py`, `cli/app.py`, migration `0026`; tests: `tests/integration/test_ddr_authoring.py`, `test_ddr_cli.py`, `tests/unit/test_ddr_comparison.py`, `tests/ui/test_workbench.py`. **Usable, not an engineering program/procedure builder; narrative values are not inferred.**
7. **NPT and problem records** — source-backed NPT/problem occurrences and definitions with lifecycle/status/provenance; operational promotion and reporting. Sources: `database/models.py`, `operations/repository.py`, `operations/promote.py`; CLI records/timeline and review/report surfaces; tests include `test_engineering_lessons.py`, promotion and reporting suites. **Usable for supported records; cause/status remain source-led.**
8. **Mud reports and measurements** — extracted/persisted mud observations and summary facts. Sources: `database/models.py`, `operations/mud.py`, `operations/promote.py`; public workflow is ingestion and review, not a Mud Program design editor. Tests: `tests/integration/test_mineru_boundary.py`, promotion suites, golden corpus. **Extracted/actual evidence; planned mud design remains limited to ProgramTarget.**
9. **BHA and bit records** — `BhaReport`, `BhaComponent`, `BitRecord` preserve source records and references. Sources: `database/models.py`, `operations/promote.py`, BHA/bit modules; tests: promotion/golden corpus and domain integration. **Evidence/recording only; no full BHA or bit design/assembly validator.**
10. **Directional survey and trajectory calculation** — `SurveyRun`/`SurveyStation` preserve source-stated stations; the current worktree also computes/persists `survey.minimum_curvature` V1 from explicit station snapshots and optionally a declared tie-in. Sources: `database/models.py`, `operations/survey.py`, `engineering/trajectory.py`, `engineering/service.py`, `ui/trajectory_page.py`; tests include minimum-curvature unit vectors and source-lineage integration. **Implemented with limited coverage; always marked `NOT_QUALIFIED`.** The method needs owner-approved controlled reference and independent qualification before field-design use; no uncertainty or anti-collision calculation is implemented. Qt UI runtime is not tested locally. See current mission report.
11. **Casing runs and cement jobs** — first-class operational records and extraction/promotion. Sources: `database/models.py`, operations promotion/contracts; tests: migration/promotion/golden corpus suites. **Operational records only; not casing design or cement-volume engines.**
12. **Well-control events and HSE incidents** — evidence records and source promotion. Sources: `database/models.py`, `operations/well_control.py`, `operations/hse.py`, `operations/promote.py`; tests: high-risk extraction/promotion cases. **Recorded evidence only; no invented well-control settings or emergency sequences.**
13. **Risks** — source-preserving `RiskRecord` fields with bounded source-supplied probability/impact and severity; no automatic score. Sources: `database/models.py`, `engineering/risk.py`; no complete user Program risk editor. Tests: `tests/integration/test_engineering_lessons.py`, migration and risk tests. **Service/record capability; scoring methodology owner-gated.**
14. **Costs** — `CostItem` and `CostRepository` preserve amounts/currency/WBS/CBS and scope. Sources: `database/models.py`, `engineering/costs.py`; no AFE or financial estimation workflow. Tests: engineering/CLI/report suites. **Source-value records only; FX, inflation, AFE and thresholds owner-gated.**
15. **Lessons, best practices, recommendations** — revision/lifecycle/evidence relationships, promotion and UI/CLI lesson workflows. Sources: `lessons/repository.py`, `operations/lesson_learned.py`, `operations/promote.py`, `review/actions.py`, `cli/app.py`; tests `tests/integration/test_lesson_*`, `test_engineering_lessons.py`, `tests/unit/test_review_actions.py`. **Usable with explicit policy boundaries; deletion/rename of source lesson codes owner-gated.**
16. **Engineering calculation records and dependency provenance** — generic `Calculation` and `CalculationInput` store methods, versions, inputs/outputs, assumptions, dependencies and validation results. Sources: `database/models.py`, `engineering/repository.py`, `engineering/service.py`; UI/CLI reads are exposed in workbench/report surfaces. Tests: `tests/integration/test_calculation_forensics.py`, dependency and report suites. **Record storage is not an arbitrary formula engine.**
17. **Executable calculation** — `npt.hours_rollup` V1 only, addition of qualified NPT durations with source inputs. Sources: `engineering/service.py`; tests: calculation forensic/engineering suites. **Only currently permitted executable calculation.**
18. **Knowledge, provenance, evidence and conflicts** — source/version-linked facts/relations, conflict resolution and audit event append-only policy. Sources: `knowledge/`, `database/audit.py`, `database/integrity.py`, `evidence/`; CLI evidence/knowledge and UI Review Workbench; tests: knowledge, provenance, integrity, audit tests. **Usable as traceability substrate; not a technical approver.**
19. **Reporting, comparison, field patterns** — decision/comparison/report packs, HTML report output, plan-vs-actual, timelines/patterns with bounded evidence and freshness semantics. Sources: `reporting/`, `intelligence/`, `cli/app.py`, `ui/main_window.py`; tests: reporting/comparison/pattern/field intelligence suites. **Read-only/analytical projections; cannot substitute for engineering review.**
20. **Document intake, registry, versioning and extraction** — file inventory/registration, immutable versions, supported PDF/XLSX/DOCX/text/CSV extraction, bounded provenance. Sources: `documents/`, `ingestion/`, `extraction/`, `review/intake.py`; CLI ingest/intake, UI Intake; tests `tests/integration/test_intake*`, ingestion, extraction and golden corpus. **Usable; imported content stays evidence/candidate until explicit disposition.**
21. **MinerU/OCR** — optional local adapter/qualification harness and synthetic fixtures. Sources: `integrations/mineru/`, `tests/fixtures/mineru_ocr/`; tests are boundary/synthetic, no physical-company corpus. **Runtime/inference and real accuracy `NOT RUN / NOT QUALIFIED` unless separately exercised with valid ground truth.**
22. **Review/approval infrastructure and UI** — lifecycle transitions, `ReviewActionService` for governed supported record types, audit/provenance, Qt workbench and CLI for supported operations. Sources: `review/`, `ui/`, `core/lifecycle.py`; tests: review, Qt workbench, Qt lifetime/stability suites. Separate declared actor attribution from authenticated identity.

### Current public engineering authoring capability (baseline behavior plus source-mapping extension)

23. **Structured Program Builder** — revision-owned `ProgramSection` and `ProgramTarget`; strict CLI and Qt authoring pages; stale-write tokens; explicit units; structural completeness; submit/review/revise/compare and controlled export. Relevant files: `database/models.py`, migration `0027`, `engineering/authoring.py`, `engineering/repository.py`, `engineering/authoring_cli.py`, `engineering/templates.py`, `engineering/export.py`, `ui/authoring_pages.py`. **Usable first slice, not a complete technical Program**: source-backed design sections, data from engineering modules, and technical adequacy review remain partial.
24. **Procedure Builder and exact Program linkage** — ordered structured steps, exact revision links (migration `0028`), stale-link visibility, CLI/Qt editing, validation, revisions and export. Current continuation adds `procedures generate-from-program` and Program Builder's explicit `attributes.program_section_key` association for targets. The generator preserves an explicit disposition for all 17 canonical Program sections, including explicit MISSING entries when a sparse Program lacks one, source text and lineage, and only transfers supported target fields when their Program-section key/ID is explicitly linked. Generated operational steps carry field-specific AUTHOR INPUT REQUIRED prompts and remain OWNER_DECISION_REQUIRED; non-operational sections are not fabricated into steps. Exact Program-link changes append audit events; stale status is calculated on read without mutating the Procedure. This is **partial authoring assistance**, not a complete/safe operating Procedure generator: it does not supply controlled operating instructions, role assignments, acceptance limits, calculation/dependency impact refresh, or technical approval. Exact-SHA CI is still required after the final code changes; local UI skips on hosts missing Qt libraries are not acceptance.

## 2. Current implementation state and public workflow gaps

- Program/Procedure schema, revision-aware service, bounded JSON CLI, templates, export, Qt Builder pages and exact-revision linkage exist. Structured authoring is user-facing, but not a populated, technically complete drilling Program or controlled Procedure product.
- Program sections/targets remain manually entered or extracted; no full Mud Program, Hydraulics, BHA/Bit design, casing/cement design, or well-control engine currently feeds them. Exact target-to-Program-section association is opt-in through `attributes.program_section_key` or a section ID in the same exact Program revision. No label/sequence guessing is performed.
- Procedure generation now accounts for all canonical 17 Program section keys. Only declared operational families become steps. Source-only and non-operational sections remain in the persisted mapping with reasons. Generated steps do not get accepted instructions: they carry tailored required-input records and remain DRAFT/OWNER_DECISION_REQUIRED until an author fills the controlled instruction, role and acceptance criteria.
- Existing `approve_program` / `approve_procedure` repository APIs remain legacy service methods. The public workflow requires submission, separately attributed review, a reasoned decision, and a structural checklist; declared actor strings are **not authentication** and do not prove independent identity.
- Program completeness is structural, not technical or safety review. Procedure validation exposes explicit outstanding author inputs but does not assess operating safety or engineering adequacy. Neither a populated field nor successful validation establishes approval or field qualification.

## 3. Implemented calculations and existing engineering records

`npt.hours_rollup` V1 and `survey.minimum_curvature` V1 are executable in this worktree. Trajectory results carry persisted inputs/outputs/provenance and `NOT_QUALIFIED`; this does not authorize field design. Generic calculation rows remain audit/storage for other methods. Program targets compare supported planned values to actual section/DDR/NPT values with missingness and unit identity surfaced. Hydraulics, casing, cement volumes, torque/drag, cost/AFE/FX and pressure-window methods do not execute.

Existing record families: hierarchy/sections; Programs/targets; Procedures; DDR/activity; operations/events/NPT/problems; mud; BHA/components/bits; surveys; casing/cement; well control/HSE; risks/costs; lessons/practices/recommendations; calculations/inputs; documents/versions/extractions; knowledge/evidence/conflicts/audit; reports/comparisons/patterns.

## 4. Engineering gaps and planned modules

Priority 1 **Program Builder** — editable structured cover, design basis, prognosis, hole/casing/mud/bit/BHA/survey/cement/well-control/risk/time-cost/logistics/references, target editor, completeness, exact revision and controlled exports. **Ready for iterative implementation** of authoring surface; engineering defaults require source or owner-approved template, and technical values need qualified inputs.

Priority 2 **Procedure Builder** — structured scope, roles, preconditions, equipment, steps, hold points, acceptance, contingency, completion state, revisions and export exist. Generator maps every canonical Program section, carries exact section context and explicitly associated target values, and emits actionable missing-input prompts without fabricated operating rules. **Partially implemented**; controlled family content, section/target/calculation-specific traceability, stale impact workflow and meaningful field-reviewed instructions remain.

Priority 3 **Program/Procedure linkage** — **partially implemented (migration `0028`, CLI and Qt)**: a DRAFT Procedure links to one exact Program revision; newer Program revisions mark the link `STALE` and require review, with no auto-relink. Target association to Program sections is explicit through target attributes and travels into generated step parameters with source lineage. Still missing: calculation-revision linkage, full impact/review UI, operational/DDR/NPT execution evidence, and a safe refresh/re-generation review process.


Priority 4 **Engineering calculation workspace** — NPT roll-up and minimum-curvature trajectory calculation execute with persisted inputs/results. Trajectory has source linkage, explicit assumptions, coordinate mode, and hard `NOT_QUALIFIED` marking. Owner-approved method reference, independent calculation verification, uncertainties/anti-collision, full UI acceptance and exact-SHA CI remain outstanding; do not use it as a field-design approval.

Priority 5 **Technical review/approval** — completeness and consistency, role attribution, review history, decision reasons and exact-content revision control. Current slice supplies structural checks and a technical-review audit note; no authentication/authorization. **Requires product owner policy** for authority, segregation, approval states, and access model.

Priority 6 **Professional documents** — controlled DOCX/PDF, draft watermark/status, citations, revision/approval history, atomic no-clobber export. Existing report HTML is not a Program/Procedure document generator. **Requires design** and DOCX/PDF fixtures; no approval badge until exact revision is approved.

Priority 7 **Engineering intelligence** — revision-aware plan/actual across Program/Procedure/DDR/NPT, stale links, risks/lessons, historical comparison. Existing reports provide a narrower projection. **Requires technical design and field data validation**; no inferred recommendations.

## 5. Owner-gated decisions

- PostgreSQL service-backed migration and full integration matrix: **NOT QUALIFIED**.
- Directional/trajectory method: **AVAILABLE AS UNQUALIFIED GEOMETRY ONLY**. Before field-design use, obtain owner-approved controlled method/reference, independent verification, coordinate/north/datum policy and operational acceptance. Survey uncertainty/ISCWSA and anti-collision remain **NOT IMPLEMENTED**.
- Hydraulics, casing design, cement volume, BHA/bit, torque/drag, mud/pressure window and other engineering methods: **OWNER-GATED** until formula, standard, units/datum, tests, boundaries, independent verification and approval are recorded.
- Risk matrix/scoring/residual risk; AFE/currency/inflation/financial thresholds: **OWNER-GATED**.
- Source lesson removal/rename and migration policy: **OWNER-GATED**.
- Authentication, multi-user, digital signatures, approval authority, enterprise/production/DR: **NOT IMPLEMENTED / NOT CLAIMED**.
- M2–M5, O-02/O-03 and other existing product decisions remain owner-gated.

## 6. Technical acceptance and evidence matrix

| Feature | Acceptance evidence required |
| --- | --- |
| Program structured authoring | Public CLI and Qt workflow creates/edits/saves/reopens sections/targets; explicit units; stale writes fail; draft validation lists gaps; source evidence remains attached. |
| Procedure step authoring | Add/edit/reorder steps; removal remains unavailable pending an explicit lifecycle policy; required fields; save/reopen; only current DRAFT editable; exact procedure revisions compare; all child content copied to a new unapproved revision. |
| Review and approval | Submit after checklist; author/reviewer attribution distinct; append-only notes; reject returns to editable DRAFT and clears the old reviewer; approve only after review; no approval inheritance. Actor strings explicitly unauthenticated. |
| Program/Procedure integrity | Exact-revision relation, well/scope checks, old revision readable, cross-well/cross-revision links refused, stale references surfaced. |
| Templates | Versioned content-only templates; no engineering defaults; old approved documents do not change after template update. |
| Calculation governance | Unapproved method cannot execute; approved method has reviewed contract and reference vectors, boundary/refusal tests, independent verification evidence. |
| Export | DOCX/PDF/JSON output from populated and sparse records; DRAFT visibly labeled; exact revision/provenance; atomic/no-clobber; no canonical provenance mutation. |
| UI | Real Qt visible controls and persisted public workflow; worker/thread/lifetime behavior; screenshot review with synthetic populated records; Qt offscreen and human Windows display acceptance kept distinct. |
| Release | SQLite migration online/offline, one Alembic head, upgrade and safe downgrade, CPython 3.11/3.14 Linux/Windows exact final SHA, no skipped job treated as pass. |

## 7. Directional calculation approval packet

Before the currently available unqualified trajectory geometry is used for field design, the owner must record: (1) algorithm and controlled reference/version; (2) MD/TVD/inclination/azimuth conventions and units; (3) north reference, coordinate system and datum; (4) station spacing, invalid, repeated and zero-length behavior; (5) dogleg limits and refusal conditions; (6) uncertainty/toolface scope; (7) independently checked reference vectors, tolerances, edge cases and reviewer. Until that packet is accepted, calculations remain `NOT_QUALIFIED`, do not establish design fitness, and must not be represented as approved trajectory/TVD/DLS outputs.

## 8. Release sequence

1. **MVP-1 — implemented first slice:** migration `0027`, revision-owned Program sections/targets and Procedure steps, service lifecycle, CLI and Qt Builder pages, templates, exports and structural review gates.
2. **MVP-2 — current continuation:** versioned 17-section disposition map; source-content preservation; explicit Program target-to-section links; no-inference parameter transfer; generated-step author-input prompts; exact Program revision linkage. Local service/CLI tests pass; Qt tests skip on this host because `libGL.so.1` is absent. Exact-SHA CI is required after the final code change.
3. **MVP-3 — remaining linkage work:** calculation and source-document references per step; stale dependency impact report; human review of affected procedures; never auto-refresh an approved Procedure.
4. **MVP-4 — content completion:** controlled instruction content and required input/acceptance matrices per procedure family, with owner-approved references. Keep family templates as non-operational prompts until content is controlled.
5. **MVP-5 — professional Program completion:** populate structured Program sections from real Mud, Hydraulics, BHA/Bit, casing/cementing, well-control and HSE workflows as those modules become usable.
6. **MVP-6 — review and export closure:** controlled DOCX/PDF/JSON, full citations, revision comparison, DRAFT/approval state fidelity and audit/provenance verification.
7. **Qualification:** exact-SHA Linux/Windows CI and real owner/operator acceptance where required; product remains Pre-Alpha until owner-defined criteria are met.
