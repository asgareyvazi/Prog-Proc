# Phase 0 production-readiness audit for Prog-Proc

> **2026-12-13 bounded Windows-installer continuation:** this note covers the
> buildable part of B-007 / PR #11. `packaging/` now carries the PyInstaller
> one-folder spec (windowed `Prog-Proc.exe`, README + LICENSE in the bundle, no
> `migrations/` — installed-wheel contract), the frozen entry, a `LICENSE.txt`
> reproducing the README "Licensing" section verbatim, a build script pinned to
> `pyinstaller==6.22.3` + `pyinstaller-hooks-contrib==2026.11` (packaging tools
> only; `pyproject.toml` and `constraints/*` untouched), the NSIS installer
> (per-user `$LOCALAPPDATA\Programs\Prog-Proc`, Start Menu shortcut, README +
> license, silent `/S` install and uninstall), and an install smoke that checks
> the installed files and shortcut, runs the new `--smoke-test` self-check
> (real shell + throwaway local-app-data workspace + schema ensure; failures
> become exit codes with a temp log, never a blocking dialog) from a neutral
> directory, then uninstalls and verifies removal. The additive
> `.github/workflows/ci-installer.yml` (windows-2022, Python 3.11 per B-008,
> existing action SHAs) builds, installs, smokes and uploads
> `windows-installer-a1`; no existing workflow, gate or threshold changed.
> Local validation built the exact spec on Linux and ran the frozen smoke with
> exit 0 on both schema contracts (environment-only repairs outside the
> repository). Still open under B-007, exactly as the row demands: physical
> Windows 10/11 and clean-machine installer acceptance (NOT RUN), and first-run
> automatic default-workspace creation (product behavior, not packaging).
> Whole-B-006 content acceptance, company templates, PostgreSQL, MinerU/OCR and
> owner decisions remain NOT RUN / NOT QUALIFIED / OWNER-GATED. Exact-SHA CI for
> the final Phase 8 commit is recorded separately on GitHub after push. See
> [`PHASE8_WINDOWS_INSTALLER_2026-12-13.md`](mission-reports/PHASE8_WINDOWS_INSTALLER_2026-12-13.md).

> **2026-12-13 bounded export-layout continuation:** this note closes the two PR #10
> items the previous slice explicitly deferred. Program exports now render the
> required `table_of_contents` (lettered sections A–Q with each section's stored
> completion state verbatim) and the `section_page_breaks` contract (A, D, J and Q
> start a new page in DOCX/PDF when the letter is derivable), plus the `appendices`
> block: source register, the real stored revision history (new read-only repository
> query — no invented timeline), approval blocks with declared attribution only, and
> outstanding owner decisions derived strictly from stored fields. HTML gains an
> anchored TOC. Two new tests prove the contract (≥6 DOCX page breaks, distinct PDF
> body pages for A/D/J/Q, TOC anchors, appendices strings) and the approved-record
> appendices. With this note the PR #10 row's listed items (cover page, revision and
> approval tables, sections/appendices polish, draft watermark, source register,
> CI artifact export) are all implemented; what remains open under B-006 is final
> content acceptance, company templates and physical Windows/installer qualification
> exactly as written below. `constraints/audit.txt` was renewed with the official
> tool after upstream `pyparsing` drift (pin renewal, not a policy change). Exact-SHA
> CI for the final Phase 7 commit is recorded separately on GitHub. See
> [`PHASE7_EXPORT_LAYOUT_2026-12-13.md`](mission-reports/PHASE7_EXPORT_LAYOUT_2026-12-13.md).

> **2026-12-13 bounded export-acceptance continuation:** this note supersedes
> only the open parts of the B-006 fix and the PR #10 "Export hardening" row
> that this slice actually covered. A bounded implementation now proves the
> approved-document export path: an acceptance suite exports an APPROVED sample
> Program and an approved linked Procedure through JSON/HTML/DOCX/PDF in a
> temporary workspace (declared approver/reviewer attribution, no
> `DRAFT - NOT APPROVED` watermark, no-clobber, inspection staging via
> `PROG_PROC_EXPORT_SMOKE_DIR`), and `export.py` gained the PR #10 cover page
> (DOCX page break, PDF cover), revision/approval control rows and a
> redaction-aware source-register appendix in all four formats — all declared
> values only, no inferred names. CI gained one additive `export-smoke` Windows
> job that stages and uploads the eight approved artifacts; no existing gate,
> threshold or job changed. Explicitly still open from PR #10: the
> `table_of_contents` and lettered A–Q `section_page_breaks` layout keys. The
> rest of B-006 (company templates, final content acceptance, physical Windows
> qualification) and B-007/B-008 remain open as written below. Exact-SHA CI for
> the final Phase 6 commit is recorded separately on GitHub. See
> [`PHASE6_EXPORT_ACCEPTANCE_2026-12-13.md`](mission-reports/PHASE6_EXPORT_ACCEPTANCE_2026-12-13.md).

> **Current implementation note — 2026-12-18:** Phase 9 closed the two remaining buildable
> clauses of this audit: B-007's first-run automatic default-workspace creation (bare launch
> builds the local-app-data workspace, stamps the schema, opens it, degrades to the empty shell
> on failure; explicit `--workspace` wins) and B-008's documentation/decision inconsistency
> (**ADR-64** release runtime CPython 3.11 per the installer pin, corrected pyproject comment,
> `requires-python` stays `>=3.11`, identity-test lock). What remains under B-007 is exactly the
> physical part — Windows 10/11 and clean-machine acceptance — plus whole-row acceptance, as
> written below. See
> [`PHASE9_FIRST_RUN_WORKSPACE_2026-12-18.md`](mission-reports/PHASE9_FIRST_RUN_WORKSPACE_2026-12-18.md).

> **Current implementation note — 2026-12-13:** B-003 / PR #6 was qualified on
> `7d8738faedd89cbb21c77415fe6271a3d538852a`; B-004 / PR #7 received a bounded
> authoring-hardening slice qualified on `9706554d36c43eafb08bd3d4d98d68ee997c012a`.
> A bounded B-005 / PR #9 slice now implements the "keep the no-fake-values rule"
> part of the template fix: version 2 of the professional 17-section Program and
> 8-step operational Procedure templates adds explicit placeholders, controlled-source
> requirements, approval blocks, export-layout metadata and a read-only Qt browser.
> Old template versions remain immutable; creation still produces empty-content DRAFTs
> with structural validation incomplete. Guided source import, final DOCX/PDF acceptance,
> installer and physical Windows acceptance remain open. Exact-SHA CI for the final
> Phase 4 commit is recorded separately on GitHub. See
> [`PHASE4_TEMPLATE_HARDENING_2026-12-13.md`](mission-reports/PHASE4_TEMPLATE_HARDENING_2026-12-13.md).
> The dated body below is historical and is not rewritten.

> **2026-12-13 bounded guided-import continuation:** this note supersedes only the preceding
> sentence that said guided source import was wholly open. A bounded native local-file path now
> imports text/markdown/log, CSV/TSV, text-layer PDF, DOCX and XLSX/XLSM/XLTX/XLTM into
> `EXTRACTED_UNVERIFIED` Program/Procedure DRAFT items, with a hash-verified local-file
> locator, Qt browse/template/import controls, a blocked-on-change source pane and explicit
> accept/edit/reject decisions. It does not use MinerU, OCR, a network service or a fabricated
> registered document version; the legacy registered-document path is unchanged. Only the
> generated audit pins were renewed with the official tool after upstream drift; no dependency
> range or policy changed. The broader simple-wizard row in the historical matrix remains
> **PARTIAL**, because company formats,
> controlled operating instructions, engineering values, final DOCX/PDF acceptance and
> field-use qualification are still owner-gated. Exact-SHA CI for the final Phase 5 commit is
> recorded separately on GitHub. See
> [`PHASE5_GUIDED_SOURCE_IMPORT_2026-12-13.md`](mission-reports/PHASE5_GUIDED_SOURCE_IMPORT_2026-12-13.md).

Last updated: 2026-12-09
Branch audited: `arena/5957b76d-prog-proc`
Head audited: `8db5e2b8eeaeba080d19db52a7ec6f5662888431`
Product target: standalone Windows desktop authoring app for Drilling Programs and operating Procedures

## Executive verdict

Prog-Proc has useful foundations, but it is not yet ready for use as the final Windows desktop product.

The current branch already contains real assets that should be retained: SQLite workspace/database foundations, document/version records, provenance and audit facilities, extraction support, revisioned Program/Procedure records, write-capable Qt authoring pages, controlled templates, and read-only export code for JSON/HTML/DOCX/PDF.

The blockers are not a total absence of functionality. The blockers are product focus, packaging, user workflow, and acceptance hardening:

1. The product still identifies itself as `drilling-intelligence`, with knowledge/RAG/digital-twin language in metadata and documentation.
2. The desktop launcher is still `drillintel-ui` and describes a read-only review workbench, not Prog-Proc authoring.
3. The UI surface is mixed with out-of-scope DrillMaster/DrillAI-era features such as DDR, mud, trajectory, engineering design, review workbench, and intelligence modules.
4. Program/Procedure authoring exists, but it needs a focused shell, new/open workspace workflow, Windows acceptance tests, and release-grade save/export smoke coverage.
5. DOCX/PDF export exists in code, but final Windows qualification and installer packaging are not present.
6. A Windows installer pipeline is missing.

The correct next move is not to delete existing code. Freeze out-of-scope features, hide them from the default Prog-Proc UI, and harden the authoring/export path through small PRs.

## Phase 0 CI baseline

The first baseline CI lane was merged into `arena/5957b76d-prog-proc` at `8db5e2b8eeaeba080d19db52a7ec6f5662888431`.

Observed PR #3 check runs showed the new `Windows / Python 3.11 / Qt offscreen` lane succeeded. The broader historical CI surface reported many green jobs, including Windows and Linux full-suite reports. One observed failure remained in `Ubuntu 26.04 Qt shard evidence reconciliation`; this is recorded as a pre-existing CI-surface concern, not a blocker introduced by Phase 0 documentation.

Baseline rule for all following PRs:

- A failure already present on the audited branch may be recorded as baseline debt.
- A new failure introduced by the current PR must be fixed in that PR.
- Baseline debt is never a valid reason to stop a phase; it is only a reason to avoid claiming that the phase is fully qualified.

## Production-readiness matrix

| Area | Verdict | Evidence | What is usable now | Gap before Windows use |
|---|---|---|---|---|
| SQLite system of record | Usable foundation | `src/drilling_intelligence/database/*`, migrations through 003x | Local persistence, migrations, audit/provenance foundations | Needs release smoke test on fresh user workspace |
| Program data model | Partially usable | `src/drilling_intelligence/engineering/authoring.py:1-120`, `repository.py`, Program models | Revisioned Program authoring service exists | Needs focused UI workflow, validation UX, acceptance tests |
| Procedure data model | Partially usable | `src/drilling_intelligence/engineering/authoring.py:1-120`, `authoring_pages.py:1-40` | Procedure authoring service and page exist | Needs guided create/edit/review workflow and procedure-from-program hardening |
| Qt desktop editor | Partially usable | `src/drilling_intelligence/ui/authoring_pages.py:1-40`, `tests/ui/test_authoring_pages.py` | Real write-capable authoring pages exist | Default shell is still mixed with review/out-of-scope pages |
| Templates | Partially usable | `src/drilling_intelligence/engineering/templates.py:1-55` | Standard skeleton templates exist and deliberately avoid fake engineering values | Needs richer generic program/procedure template and later company template import |
| Export | Partially usable | `src/drilling_intelligence/engineering/export.py:1-30` | JSON/HTML/DOCX/PDF export path is present and records lifecycle state/watermark | Needs Windows DOCX/PDF smoke tests and installer acceptance |
| Import/provenance | Partially usable | `src/drilling_intelligence/documents/*`, `extraction/*`, `ingestion/*`, provenance tests | The repo has document extraction and provenance foundations | Needs a simple Prog-Proc import wizard for Excel/CSV/PDF/Word inputs |
| Engineering calculations for program | Partially usable but overbroad | `src/drilling_intelligence/engineering/*`, `operations/cement.py`, `operations/casing.py` | Some deterministic engineering code exists | Must restrict exposed calculations to program-writing needs only |
| Windows packaging | Missing | no PyInstaller/Inno/installer workflow found in repo | none | Add build spec, installer script, artifact workflow, smoke test |
| Product identity | Failing | `pyproject.toml:5-24`, `README.md:1-20`, `src/drilling_intelligence/ui/app.py:1-30` | none | Rename user-facing identity to Prog-Proc without unsafe package rename in first step |

## Scope-control findings

### In-scope for Prog-Proc v1

These parts are useful and should be retained/hardened:

| Component | Status | Keep because |
|---|---|---|
| `src/drilling_intelligence/engineering/authoring.py` | Keep/harden | Service-level Program/Procedure authoring boundary already exists. |
| `src/drilling_intelligence/engineering/repository.py` | Keep/harden | Central repository for revisioned engineering records. |
| `src/drilling_intelligence/engineering/templates.py` | Keep/harden | Program/Procedure skeletons match the template-first product direction. |
| `src/drilling_intelligence/engineering/export.py` | Keep/harden | Controlled export to final document formats is core product scope. |
| `src/drilling_intelligence/ui/authoring_pages.py` | Keep/harden | Write-capable Qt Program/Procedure pages already exist. |
| `src/drilling_intelligence/documents/*` | Keep | Document/version foundations are explicitly in scope. |
| `src/drilling_intelligence/extraction/*` | Keep | PDF/Excel/Word extraction supports source-backed authoring. |
| `src/drilling_intelligence/evidence/*` | Keep | Provenance and evidence links are core product requirements. |
| `migrations/versions/*0027*` to later Program/Procedure migrations | Keep | Existing database evolution must remain stable. |

### Freeze or hide from default Prog-Proc UI

These areas are outside the current product mission and must not receive new feature work unless explicitly approved in a separate PR:

| Area | Files/modules | Reason |
|---|---|---|
| DDR authoring/import/comparison | `src/drilling_intelligence/operations/ddr.py`, `ddr_batch.py`, `ddr_candidates.py`, `ddr_comparison.py`, `ui/ddr_candidates_page.py` | Daily Drilling Report workflow belongs to DrillMaster, not Prog-Proc v1. |
| NPT and operational event cycles | `operations/*` lifecycle/event work not needed by program writing | Outside v1 authoring/export mission. |
| Mud design and hydraulics workflows | `ui/mud_page.py`, `engineering/hydraulics.py`, `engineering/mud_rheology.py`, `operations/mud.py` | Full drilling calculation workflows are outside Prog-Proc v1. |
| Trajectory/survey design UI | `ui/trajectory_page.py`, `engineering/trajectory.py`, `operations/survey.py` | Only source-backed program statements are needed now. |
| Engineering design workbench | `ui/engineering_design_page.py`, `engineering/design_service.py` | Too broad for v1 authoring shell. |
| AI/knowledge/RAG language and modules | `intelligence/*`, `knowledge/*`, `retrieval/*`, README identity | Belongs to DrillAI scope, not Prog-Proc user-facing product. |
| Cost/HSE/well-control standalone workflows | `operations/cost.py`, `operations/hse.py`, `operations/well_control.py` | Can be referenced in program sections, but standalone product workflows are out of scope. |

Freeze rule: do not delete these modules in the next PRs. Hide from navigation and stop expanding them. Removal, if desired later, requires a dedicated owner-approved PR.

## Blockers and required fixes

### B-001 — Product identity still says Drilling Intelligence

Evidence:

- `pyproject.toml:5-24` declares `name = "drilling-intelligence"`, description as "Drilling Intelligence & Knowledge Platform", and keywords including `digital-twin`, `knowledge-graph`, and `rag`.
- `README.md:1-20` starts as Drilling Intelligence and explains document intelligence/citation answering, not Program/Procedure authoring.

Impact: a Windows user will install the wrong product identity, and future PRs will keep mixing DrillAI scope back into Prog-Proc.

Fix: first change user-facing identity only: app name, launcher name, README, docs. Do not rename the internal Python package in the first identity PR because that would cause widespread import churn.

### B-002 — Desktop launcher is still `drillintel-ui`

Evidence:

- `src/drilling_intelligence/ui/app.py:1-30` documents an optional `drillintel-ui` entry point and describes a read-only Desktop Review Workbench.
- The error message in the same file tells users to install `drilling-intelligence[ui]`.

Impact: even if the authoring pages work, the first user-facing command and error path are wrong.

Fix: add a `prog-proc` / `prog-proc-ui` entry point that opens the focused authoring shell. Keep the old launcher only as compatibility if tests require it.

### B-003 — Main window is still mixed with the review workbench

Evidence:

- `src/drilling_intelligence/ui/main_window.py:1-8` describes "Desktop Review Workbench and Program/Procedure authoring window".
- The file imports and wires many pages that are not needed for Prog-Proc authoring.

Impact: user workflow is confusing and increases regression risk. It also makes out-of-scope features look supported.

Fix: create a focused Prog-Proc shell with navigation limited to workspace, documents/sources, Program Builder, Procedure Builder, templates, export, and audit/provenance. Hide all DDR/mud/trajectory/design workbench pages by default.

### B-004 — Authoring pages exist but are not yet release workflow

Evidence:

- `src/drilling_intelligence/ui/authoring_pages.py:1-10` states the pages are real write-capable editors backed by database services.
- `tests/ui/test_authoring_pages.py` exists and exercises offscreen Program/Procedure page behavior.

Impact: good foundation, but a user still needs a complete path: create/open workspace, enter well metadata, build program, revise, review, approve, export.

Fix: add smoke tests for a complete Program and Procedure lifecycle through the focused shell, not only page-level widgets.

### B-005 — Templates are intentionally structure-only

Evidence:

- `src/drilling_intelligence/engineering/templates.py:1-18` explicitly says templates supply only structure and no engineering values, safety wording, or operating instructions.
- `src/drilling_intelligence/engineering/templates.py:20-55` contains a generic drilling program skeleton with sections such as cover, design basis, well profile, hole/casing, mud, BHA, survey, cementing, HSE, risk, time/cost, logistics.

Impact: this is safe and correct for v1 without company examples, but not enough for a final polished company-style document.

Fix: keep the no-fake-values rule. Expand the generic template into a professional standard English document structure with placeholders, source requirements, approval blocks, and export layout metadata. Add company template later when supplied.

**2026-12-13 bounded implementation:** the professional 17-section Program template and the 8-step operational Procedure template now have immutable v1/v2 versions. v2 supplies the placeholders, controlled-source requirements, approval blocks and export-layout metadata described above; the Qt Template Library browser displays them read-only and creation copies them into section/step provenance. No engineering values or operating instructions are supplied. Guided source import and company-supplied templates remain outside this slice.

### B-006 — Export code exists but final document acceptance is not proven

Evidence:

- `src/drilling_intelligence/engineering/export.py:1-18` claims controlled export to JSON, HTML, DOCX and PDF with lifecycle status, draft watermark, approval attribution, race-safe publication, and redaction.

Impact: the functionality may be present but cannot be called release-ready until the Windows path proves DOCX/PDF creation through the UI and installer environment.

Fix: add Windows smoke tests that generate DOCX and PDF from an approved sample Program/Procedure in a temporary workspace. Save artifacts in CI for inspection.

### B-007 — Installer pipeline is absent

Evidence:

- Repository workflow list contains CI workflows but no dedicated Windows packaging workflow.
- No PyInstaller/Inno Setup/NSIS packaging files were found in the current tree.

Impact: the software cannot be delivered as the requested Windows 10/11 64-bit EXE installer.

Fix: add PyInstaller one-folder or one-file build, then wrap with an EXE installer. The installer must create Start Menu shortcut, local app data workspace defaults, and include license/README.

2026-12-18 implementation note (Phase 9; packaging half was Phase 8): the "local app data workspace defaults" clause is implemented in `src/drilling_intelligence/ui/app.py` — `_default_workspace_root()` resolves the `PROG_PROC_DEFAULT_WORKSPACE` override / `%LOCALAPPDATA%` / `$XDG_DATA_HOME` / `~/.local/share` chain and appends `Prog-Proc/workspace`; `_ensure_default_workspace()` creates it with marker + schema stamp on first run, reuses an existing workspace, refuses a foreign markerless directory, and on any failure prints a stderr note and returns `""` so the shell opens exactly as before (never a blocked launch). `main()` wires it only when `--workspace` is absent, and the `--workspace` help documents the default. Covered by `tests/unit/test_first_run_workspace.py` (11 tests) and a real-Qt subprocess test that asserts the default directory exists and the window's workspace label shows it. Still open from this row: physical Windows 10/11 and clean-machine acceptance, and whole-B-007 acceptance (content acceptance and company templates are owner-gated).

### B-008 — Python/runtime target is inconsistent with requested packaging

Evidence:

- `pyproject.toml:8-13` sets Python floor to 3.11 but comments say the target runtime is CPython 3.14.
- The requested user package is Windows 10/11 64-bit EXE installer, which should pin the embedded runtime used for packaging.

Impact: release reproducibility is unclear.

Fix: use Python 3.11 for the v1 Windows installer because the new baseline CI lane and user's requested target are aligned there. Leave broader Python compatibility tests as non-release evidence until explicitly changed.

2026-12-18 closure note (Phase 9): recorded as **ADR-64** in `docs/DECISIONS.md` — the v1 release runtime is CPython 3.11 (the `ci-installer.yml` pin), the cp3.14 lanes remain compatibility evidence, `requires-python` stays `>=3.11`, and changing the release runtime later requires a new ADR. The `pyproject.toml` comment that named 3.14 as the product target was rewritten to match, and `tests/unit/test_prog_proc_product_identity.py` locks the floor string, the ADR-64 citation and the installer's `python-version: "3.11"` together. Row closed; no dependency range or policy changed.

### B-009 — Existing open PR #2 is out of scope for this product mission

Evidence:

- Open PR #2 title is `Build revisioned mud design and laminar hydraulics workflow`.

Impact: merging it now would grow mud/hydraulics scope instead of finishing Program/Procedure authoring.

Fix: do not merge PR #2 into the Prog-Proc v1 chain unless the owner explicitly reclassifies it. Treat as parked/out-of-scope.

## Delivery chain after this audit

### PR #5 — Product identity and launcher

Goal: make the installed/user-facing app clearly Prog-Proc without risky internal package rename.

Scope:

- Add `prog-proc-ui` launcher.
- Update UI title and startup descriptions to Prog-Proc.
- Update README to explain Prog-Proc v1 only.
- Keep internal import path `drilling_intelligence` for now to avoid a huge unsafe rename.
- Add tests that verify the new launcher parser and identity strings.

Global stop conditions:

- Do not delete old code.
- Do not rename the internal package.
- Do not merge out-of-scope PR #2.
- Do not change Python/dependency policy.

### PR #6 — Focused desktop shell

Goal: make the default UI show only Prog-Proc authoring functions.

Scope:

- Add a focused navigation mode for Program/Procedure authoring.
- Hide DDR, mud, trajectory, review/intelligence and engineering-design pages from default navigation.
- Keep the code importable for existing tests, but do not expose it in the v1 shell.
- Add UI tests verifying only in-scope navigation labels are visible.

### PR #7 — Program authoring hardening

Goal: make Program authoring reliable enough for real use.

Scope:

- Create Program from generic template.
- Edit section content, source references, owner decisions, revision metadata.
- Submit/review/approve with distinct reviewer.
- Reject stale edits and incomplete required fields with readable UI errors.
- Add full lifecycle smoke test.

### PR #8 — Procedure authoring hardening

Goal: make Procedure creation and linkage reliable.

Scope:

- Create standalone procedure from generic template.
- Generate procedure skeleton from an approved Program where safe.
- Link Procedure to exact Program revision.
- Preserve source/provenance per step.
- Add review/approval and export smoke.

### PR #9 — Generic template and import workflow

Goal: support the user's current decision to start from a standard generic template.

Scope:

- Expand standard drilling program and operational procedure templates.
- Add guided source import for Excel/CSV/PDF/Word into the authoring workflow.
- Record source/provenance for imported values.
- Keep all placeholders explicit; no fake engineering content.

### PR #10 — Export hardening

Goal: make final English DOCX/PDF output usable.

Scope:

- Polish DOCX/PDF layout for cover page, revision table, approval, sections, appendices, source register.
- Include draft watermark until approval.
- Include source/provenance appendix.
- Add CI artifact export for sample Program and Procedure.

### PR #11 — Windows EXE installer

Goal: deliver the requested Windows 10/11 64-bit installer.

Scope:

- Add packaging script and pinned Windows build workflow.
- Build app executable with Qt included.
- Wrap into EXE installer.
- Add install/run smoke check.
- Publish CI artifact for manual installation.

## Immediate recommendation

Proceed to PR #5. The first code PR should not try to finish features. It should establish the Prog-Proc identity and a clean launcher so all following work is anchored to the correct product.