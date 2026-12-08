# Prog-Proc Development Status

Last updated: 2026-12-08

## Product direction

Prog-Proc is an independent, local-first desktop product for authoring drilling programs and operational procedures. Its system of record is local SQLite. The retained foundations are document/version records, provenance, audit trail, document extraction, and the existing program/procedure data model.

Work on DDR, NPT cycles, real-time monitoring, AI assistance, and engineering calculations not required to author a drilling program is paused. Existing code in those areas has not been removed.

## Current delivery sequence

1. Add a focused Windows CI lane using `windows-latest`, Python 3.11, and real PySide6 running with the `offscreen` Qt platform plugin.
2. Run that lane and record the pre-existing failing-test baseline without treating failures introduced by later work as baseline failures.
3. Audit production readiness for program/procedure authoring, with file paths and line numbers.
4. Build the Qt program editor on the existing data model.
5. Add configurable templates.
6. Add DOCX export, followed by PDF export.

## Active change

Branch: `ci/windows-py311-offscreen`

This change adds `.github/workflows/prog-proc-windows.yml`, a single-purpose pull-request workflow that:

- runs on `windows-latest`;
- installs Python 3.11 without changing the project's supported Python range;
- installs the existing `dev` and `ui` extras through the repository's existing constraint files;
- requires `QT_QPA_PLATFORM=offscreen` and verifies that Qt loaded that platform;
- runs the full existing test suite;
- preserves pytest output, JUnit XML, exit status, run state, and totals as CI artifacts even when tests fail.

## Baseline status

The test-failure baseline is not yet recorded because the new workflow must first run on this pull request. Its first completed run will be the evidence source for the next step. No currently failing test is silently ignored or marked as allowed by this change.

## Scope controls

- No product code was changed.
- No existing code was deleted.
- No Python version or dependency declaration was changed.
- No DDR, NPT, AI, or unrelated engineering capability was extended.
- No commit was made directly to `main` or `arena/5957b76d-prog-proc`.
