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

Latest audited branch: `arena/5957b76d-prog-proc`
Latest audited SHA: `8db5e2b8eeaeba080d19db52a7ec6f5662888431`

Phase 0 CI lane from PR #3 added `.github/workflows/prog-proc-windows.yml`, a focused Windows CI job using:

- `windows-latest`;
- Python 3.11;
- real PySide6 with `QT_QPA_PLATFORM=offscreen`;
- the existing `dev` and `ui` extras with repository constraints;
- the repository test runner and artifact upload.

The new Windows Python 3.11 Qt offscreen lane succeeded on the PR #3 check surface. A broader historical check surface still showed a pre-existing Ubuntu 26.04 Qt shard-evidence reconciliation failure. That failure is recorded as baseline debt; it is not a reason to stop follow-up phases, and it is not allowed to mask new failures introduced by future PRs.

## Phase 0 audit result

The detailed audit is recorded in `docs/PHASE0_PRODUCTION_READINESS_AUDIT.md`.

Summary:

- Usable foundations exist for SQLite persistence, Program/Procedure records, provenance, templates, authoring pages and export.
- The product is not release-ready because identity, launcher, default UI shell, end-to-end authoring workflow, export acceptance, and Windows installer packaging are incomplete.
- DDR/NPT/mud/trajectory/full engineering-design functionality must remain frozen and hidden from the default Prog-Proc v1 shell until the owner explicitly approves separate work.

## Active delivery chain

1. Done — add focused Windows CI lane using `windows-latest`, Python 3.11, and real PySide6 running with the `offscreen` Qt platform plugin.
2. Done — record baseline CI status and audit current production readiness.
3. Next — product identity and launcher: add user-facing Prog-Proc identity without renaming the internal package.
4. Next — focused desktop shell: expose only Program/Procedure authoring, source import, templates, export, audit/provenance.
5. Next — harden Program authoring lifecycle.
6. Next — harden Procedure authoring lifecycle.
7. Next — expand standard generic templates and import workflow.
8. Next — harden DOCX/PDF export.
9. Next — build Windows 10/11 64-bit EXE installer.
10. Next — release-candidate smoke testing on a clean Windows machine.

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

Next branch: `identity/prog-proc-launcher`

Goal: make the user-facing product clearly Prog-Proc while keeping the internal Python package name stable for now.

Required changes:

- add a `prog-proc-ui` launcher;
- update app title, help text, error messages and README to Prog-Proc;
- keep `drillintel-ui` only as compatibility if tests still require it;
- do not rename `src/drilling_intelligence` in this PR;
- add tests for launcher parser and identity strings.