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

## Phase 2 — focused desktop shell (this PR)

Branch: `feat/phase2-focused-shell` (stacked on `feat/phase1-product-identity`)

Delivered:

- `src/drilling_intelligence/ui/scope.py`: the single Prog-Proc page allow-list (`IN_SCOPE_NAVIGATION`) plus `apply_default_focused_shell(window)`.
- `src/drilling_intelligence/ui/app.py`: the launcher applies the focused shell after the window is constructed and before `show()`.
- `tests/ui/test_focused_shell.py`: five offscreen contracts — allow-list visibility, no deletion and preserved row/page index mapping, a visible row is selected on startup, the legacy flag restores every page, and the allow-list titles still exist in `MainWindow._NAVIGATION`.

Default-visible navigation (9 of 33 entries): Overview, Well Workspace, Intake, Program Builder, Procedure Builder, Template Library, Source Extraction, Document Center, Import & Export.

Hidden by default (24 entries, still constructed, nothing deleted): Batch DDR Import, DDR Candidates, Survey Import, Trajectory, Mud Engineering, Mud Program & Hydraulics, Daily DDR, Operations & NPT, Engineering Modules, Planning & Offsets, Analytics, Search, AI Copilot, Decision, Comparison, Report, Sections, Plan vs Actual, Records, Evidence, Conflicts, Relations, Calculations, History.

Design decisions:

- `main_window.py` (209 KB) is not edited. The filter lives in its own module and is applied from the launcher. This keeps the blast radius of Phase 2 to two small files plus a test.
- Rows are hidden with `QListWidgetItem.setHidden(True)` instead of removing entries from `_NAVIGATION`. Removing or reordering entries would break the `navigation row == pages index` invariant asserted by `tests/ui/test_authoring_pages.py`, `tests/ui/test_workbench.py` and `tests/ui/test_ddr_comparison_ui.py`.
- `PROGPROC_SHOW_ALL_PAGES=1` restores the full legacy navigation for regression work.
- No page widget is destroyed, no signal is disconnected, no engineering code path is removed.

Known follow-up: `MainWindow.setWindowTitle("Prog-Proc — Review Workbench")` and the class docstring ("read-only desktop consumer") are still hardcoded inside `main_window.py`. The launcher already overrides the title with `PRODUCT_DISPLAY_NAME`; the in-file text is corrected in a later targeted PR that edits `main_window.py` directly.

## Active delivery chain

1. Done — focused Windows CI lane (PR #3).
2. Done — baseline and production-readiness audit (PR #4).
3. In review — Phase 1 product identity and launcher (PR #6).
4. In review — Phase 2 focused desktop shell (this PR).
5. Next — Phase 3 Program authoring lifecycle hardening.
6. Next — Phase 4 Procedure authoring lifecycle hardening.
7. Next — Phase 5 standard generic English templates and import workflow.
8. Next — Phase 6 DOCX/PDF export hardening.
9. Next — Phase 7 program-only engineering module boundary.
10. Next — Phase 8 Windows 10/11 x64 EXE installer.
11. Next — Phase 9 release candidate on a clean Windows machine.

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

Branch: `feat/phase3-program-authoring`

Required changes:

- Program Builder: block submit/approve when a required section is `OWNER_DECISION_REQUIRED` and surface the exact blocking list in the UI.
- Program Builder: show revision, status and approval attribution in a persistent header, not only in the transient status label.
- Offscreen tests for the refusal path (incomplete program cannot be submitted) and for the attribution header.
