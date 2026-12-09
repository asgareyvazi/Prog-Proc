# Prog-Proc Development Status

Last updated: 2026-12-09

## Product direction

Prog-Proc is an independent, local-first Windows desktop product for authoring drilling programs and operational procedures. Its system of record is local SQLite. The retained foundations are document/version records, provenance, audit trail, document extraction, and the existing Program/Procedure data model.

Work on DDR, NPT cycles, real-time monitoring, AI assistance, and engineering calculations not required to author a drilling program is paused. Existing code in those areas has not been removed.

Confirmed v1 decisions:

- User interface language: English.
- Output document language: English.
- Delivery format: Windows 10/11 64-bit EXE installer.
- Initial template source: standard generic drilling program/procedure templates. Company examples will be added later.

## Current baseline

Base branch: `arena/5957b76d-prog-proc`
Phase 0 merge SHA (PR #4): `29ff61b27f391a64b09e44047e55535fade837cc`

Phase 0 CI lane from PR #3 added `.github/workflows/prog-proc-windows.yml`, a focused Windows CI job using `windows-latest`, Python 3.11, real PySide6 with `QT_QPA_PLATFORM=offscreen`, the existing `dev` and `ui` extras with repository constraints, the repository test runner and artifact upload.

Baseline debt: a pre-existing Ubuntu 26.04 Qt shard-evidence reconciliation failure. It is never a reason to stop a phase, and it must not mask new failures introduced by later PRs.

## Phase 0 audit result

The detailed audit is recorded in `docs/PHASE0_PRODUCTION_READINESS_AUDIT.md` (PR #4). PR #5 was a duplicate audit of the same file and is superseded by PR #4.

## Phase 1 — product identity (PR #6, in review)

Branch: `feat/phase1-product-identity`

Delivered:

- `src/drilling_intelligence/ui/product_identity.py`: single source of truth for the public name, display name, description and desktop command.
- `src/drilling_intelligence/ui/app.py`: launcher prog `prog-proc`, Prog-Proc description, Prog-Proc error text, Qt application/display/organization name and main window title.
- `pyproject.toml`: new `prog-proc` console script; `drillintel-ui` kept as a compatibility alias pointing at the same function; description, authors and keywords now describe Prog-Proc (removed `digital-twin`, `knowledge-graph`, `rag`).
- `docs/PRODUCT_OVERVIEW.md`: v1 product boundary and compatibility policy.
- `tests/unit/test_prog_proc_product_identity.py`: launcher parser, Qt-free import, entry-point alias and metadata contract.

Deliberately not changed in Phase 1:

- Distribution name `drilling-intelligence` and import package `drilling_intelligence` (renaming touches every import, constraint file, migration lookup and CI script; deferred to a dedicated PR with owner approval).
- Headless `drillintel` CLI and its snapshot `tests/snapshots/cli_surface.txt`.
- Dependencies and Python version policy.
- No code deleted.

## Phase 2 — focused desktop shell (PR #7, in review)

Branch: `feat/phase2-focused-shell` (stacked on `feat/phase1-product-identity`)

Delivered:

- `src/drilling_intelligence/ui/scope.py`: the single Prog-Proc page allow-list (`IN_SCOPE_NAVIGATION`) plus `apply_default_focused_shell(window)`.
- `src/drilling_intelligence/ui/app.py`: the launcher applies the focused shell after the window is constructed and before `show()`.
- `tests/ui/test_focused_shell.py`: five offscreen contracts.

Default-visible navigation (9 of 33 entries): Overview, Well Workspace, Intake, Program Builder, Procedure Builder, Template Library, Source Extraction, Document Center, Import & Export.

Hidden by default (24 entries, still constructed, nothing deleted): Batch DDR Import, DDR Candidates, Survey Import, Trajectory, Mud Engineering, Mud Program & Hydraulics, Daily DDR, Operations & NPT, Engineering Modules, Planning & Offsets, Analytics, Search, AI Copilot, Decision, Comparison, Report, Sections, Plan vs Actual, Records, Evidence, Conflicts, Relations, Calculations, History.

Design decisions:

- `main_window.py` (209 KB) is not edited. The filter lives in its own module and is applied from the launcher.
- Rows are hidden with `QListWidgetItem.setHidden(True)` instead of removing entries, so the `navigation row == pages index` invariant used by existing UI tests holds.
- `PROGPROC_SHOW_ALL_PAGES=1` restores the full legacy navigation for regression work.

Known follow-up: `MainWindow.setWindowTitle("Prog-Proc — Review Workbench")` and the class docstring ("read-only desktop consumer") are still hardcoded inside `main_window.py`. The launcher overrides the title; the in-file text is corrected in a later targeted PR.

## Phase 3 — Program readiness gate and revision header (this PR)

Branch: `feat/phase3-program-authoring` (stacked on `feat/phase2-focused-shell`)

Delivered:

- `src/drilling_intelligence/engineering/program_readiness.py`: Qt-free evaluator over the sections of one exact Program revision. `MISSING`, `OWNER_DECISION_REQUIRED`, `EXTRACTED_UNVERIFIED`, any unknown state, and an empty revision block approval; `DRAFT` is a warning only.
- `src/drilling_intelligence/ui/program_guard.py`: reversible class-level guard on `ProgramBuilderPage` adding a persistent revision header (code, title, revision, status, current flag, declared attribution, readiness) and refusing approval with the exact blocking list. Rejection, review, revise and compare are untouched.
- `src/drilling_intelligence/ui/app.py`: the launcher installs the guard before `MainWindow` is built.
- `tests/unit/test_program_readiness.py` (7 tests) and `tests/ui/test_program_guard.py` (6 tests, with an autouse fixture that uninstalls the guard so other UI suites never see it).

Honest limits of this PR:

- It is a UI-level gate. The headless `drillintel` CLI and any direct `EngineeringAuthoringService.decide` call are not yet refused. A service-level gate is the next PR and edits `engineering/authoring.py`.
- Header attribution fields (`created_by`, `reviewed_by`, `approved_by`, `approved_at`) are read with `getattr` and fall back to "none recorded"; they have not been verified against the `DrillingProgram` model column names. If a column is named differently, the header shows "none recorded" instead of the real value. To verify with a test against a real workspace row.
- The tests use stubbed readiness for the page-level behaviour; there is no test yet that opens a real SQLite workspace and approves a program end to end.
- `authoring_pages.py` and `main_window.py` were not edited. The guard is not installed when `MainWindow` is built outside `app.main()` (for example by existing tests), which is intentional.
- CI for this branch has not run yet; nothing here has been executed.

## Active delivery chain

1. Done — focused Windows CI lane (PR #3).
2. Done — baseline and production-readiness audit (PR #4).
3. In review — Phase 1 product identity and launcher (PR #6).
4. In review — Phase 2 focused desktop shell (PR #7).
5. In review — Phase 3 Program readiness gate and revision header (this PR).
6. Next — Phase 3b service-level readiness gate and real-workspace end-to-end test.
7. Next — Phase 4 Procedure authoring lifecycle hardening.
8. Next — Phase 5 standard generic English templates and import workflow.
9. Next — Phase 6 DOCX/PDF export hardening.
10. Next — Phase 7 program-only engineering module boundary.
11. Next — Phase 8 Windows 10/11 x64 EXE installer.
12. Next — Phase 9 release candidate on a clean Windows machine.

## Scope controls

Global rules for every PR:

- Do not commit directly to `main` or `arena/5957b76d-prog-proc`.
- Use a new branch and a small single-purpose PR.
- Do not delete existing code without explicit owner approval.
- Do not merge unrelated open PRs into this chain.
- Do not change Python version policy or dependencies without explicit owner approval.
- Update this file after every PR.

Current out-of-scope areas:

- Daily Drilling Report entry and comparison.
- NPT lifecycle workflows.
- Real-time monitoring.
- AI assistant / RAG / chat features.
- Full drilling engineering calculator workflows beyond values required to author a program.
- Mud design, hydraulics, trajectory, DDR candidate and engineering-design pages as default UI features.

## Next PR target

Branch: `feat/phase3b-service-readiness-gate`

Required changes:

- Move the readiness refusal into `EngineeringAuthoringService.decide` so the CLI and any other caller are refused too; the UI guard then becomes a pre-check of the same evaluator.
- Verify the attribution column names on `DrillingProgram` and fix the header if they differ.
- Add an end-to-end test on a real temporary workspace: create a Program with an `OWNER_DECISION_REQUIRED` section, assert approval is refused and the row stays unapproved, then resolve the section and assert approval succeeds.
