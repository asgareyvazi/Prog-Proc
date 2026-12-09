# Prog-Proc Development Status

Last updated: 2026-12-09

## Product direction

Prog-Proc is an independent, local-first desktop product for authoring drilling programs and
operational procedures. Its system of record is local SQLite. The retained foundations are
document/version records, provenance, audit trail, document extraction, and the existing
program/procedure data model.

Work on DDR, NPT cycles, real-time monitoring, AI assistance, and engineering calculations not
required to author a drilling program is **paused**. Existing code in those areas has not been
removed; it will be hidden from the UI in Phase 2 (hide-not-delete, with explicit owner approval
required before any hard removal).

---

## Phase 0 audit verdict (2026-12-09)

### Baseline CI

PR #3 merged 2026-12-09 05:56 UTC. The `Prog-Proc Windows Qt CI` workflow ran against
`ci/windows-py311-offscreen` at SHA `a5e1bdc95b94055efd8d2d69f12e2a3c3b7c7141` and
**succeeded** (run #1, duration 50 min 39 s, artifact
`prog-proc-windows-py311-qt-offscreen` 72.3 KB).

Pre-merge CI on `arena/5957b76d-prog-proc` showed:
- `Ubuntu 26.04 Qt shard evidence reconciliation` — **failure** (pre-existing, baseline)
- `Windows full-suite attribution report` — success (×3 runs)
- `Linux and Ubuntu 26.04 full-suite attribution reports` — success

The Ubuntu shard reconciliation failure is a **pre-existing baseline failure** and is not
caused by any change in this repository's scope work. It must not be counted against future PRs.

---

### Component-by-component verdict

| # | Component | Path | Status | Notes |
|---|-----------|------|--------|-------|
| 1 | Program authoring service | `src/drilling_intelligence/engineering/authoring.py` (81 KB) | **USABLE** | Full CRUD, section/target/lifecycle (DRAFT→SUBMITTED→APPROVED→SUPERSEDED), self-approval guard, freshness tokens |
| 2 | Procedure authoring service | same file | **USABLE** | Steps with hold-points, parameters JSON, link to exact program revision (LINKED/STALE/NONE) |
| 3 | Program Builder Qt page | `src/drilling_intelligence/ui/authoring_pages.py` (87 KB) | **USABLE** | Widgets for create/edit/validate/submit/review/approve/revise/compare; 18 offscreen UI tests pass |
| 4 | Procedure Builder Qt page | same file | **USABLE** | Steps, hold-points, program-link combo, STALE detection, cross-well refusal |
| 5 | Template Library page | `src/drilling_intelligence/ui/authoring_pages.py` | **USABLE** | 3 families (standard_drilling_program v1/v2, professional_drilling_program v1, spud_to_td_procedure v1); versioned, immutable |
| 6 | Source Extraction Qt page | same file | **USABLE** | Side-by-side accept/edit/reject with real source locators; golden-corpus E2E test passes |
| 7 | Export (JSON / HTML / DOCX / PDF) | `src/drilling_intelligence/engineering/export.py` (29 KB) | **USABLE** | DRAFT watermark, no-clobber atomic write, redaction opt-in, all 4 formats implemented |
| 8 | Templates (structural) | `src/drilling_intelligence/engineering/templates.py` (29 KB) | **USABLE** | `standard_drilling_program` (v1 12 sections, v2 extended), `professional_drilling_program`, `spud_to_td_procedure`; no engineering values injected |
| 9 | Source-to-draft workflow | `src/drilling_intelligence/engineering/source_to_draft.py` (27 KB) | **USABLE** | Anchors draft to registered document version; EXTRACTED_UNVERIFIED disposition; provenance events |
| 10 | Engineering repository | `src/drilling_intelligence/engineering/repository.py` (115 KB) | **USABLE** | Full CRUD for Program, Procedure, Section, Step, Target, Revision |
| 11 | Document registry + versioning | `src/drilling_intelligence/documents/` (registry 40 KB, repository 38 KB) | **USABLE** | Immutable versions, SHA-256, classification, provenance |
| 12 | Schema migrations (Alembic) | `migrations/versions/` (29 files, head 0033) | **USABLE** | Program/Procedure tables in `0004`; NPT lifecycle in `0031/0032`; engineering design workspaces in `0033` |
| 13 | Audit trail | `src/drilling_intelligence/reporting/audit.py` (30 KB) | **USABLE** | Append-only `AuditEvent` table; every lifecycle transition recorded |
| 14 | Workspace lifecycle | `src/drilling_intelligence/wells/` | **USABLE** | create/open/doctor/backup/restore; concurrency-safe |
| 15 | Extraction (PDF/DOCX/XLSX/CSV) | `src/drilling_intelligence/extraction/` | **USABLE** | Hash-verified, cached, corruption-refused |
| 16 | Main window navigation | `src/drilling_intelligence/ui/main_window.py` (209 KB) | **INCOMPLETE** | Navigation list includes DDR, Mud, Trajectory, Engineering Design, BHA/Bit, Survey pages — out-of-scope for Prog-Proc; must be hidden (not deleted) |
| 17 | App entry point | `src/drilling_intelligence/ui/app.py` | **INCOMPLETE** | `prog="drillintel-ui"`, description says "read-only Desktop Review Workbench"; must be renamed to `prog-proc` with Prog-Proc branding |
| 18 | `pyproject.toml` identity | repo root | **INCOMPLETE** | `name="drilling-intelligence"`, `description="Drilling Intelligence & Knowledge Platform"`, `drillintel` / `drillintel-ui` entry points; must be re-branded to Prog-Proc without renaming the internal package |
| 19 | README | `README.md` | **INCOMPLETE** | Still describes "Drilling Intelligence & Knowledge Platform"; needs Prog-Proc rewrite |
| 20 | Windows EXE installer | — | **MISSING** | No PyInstaller spec, no Inno Setup script, no CI packaging job; must be built from scratch |
| 21 | Physical Windows display | — | **NOT QUALIFIED** | Only offscreen CI evidence; physical display acceptance not yet run |
| 22 | DDR authoring + comparison | `src/drilling_intelligence/operations/ddr.py`, `ddr_comparison.py` | **OUT OF SCOPE** | Fully implemented; hidden from UI in Phase 2; not removed until explicit owner approval |
| 23 | NPT lifecycle | `src/drilling_intelligence/operations/` + migrations 0031/0032 | **OUT OF SCOPE** | Same as above |
| 24 | Mud design page | `src/drilling_intelligence/ui/mud_page.py` | **OUT OF SCOPE** | Hidden in Phase 2 |
| 25 | Trajectory / Survey pages | `src/drilling_intelligence/ui/trajectory_page.py`, `survey_page.py` | **OUT OF SCOPE** | Hidden in Phase 2 |
| 26 | Engineering Design page | `src/drilling_intelligence/ui/engineering_design_page.py` (43 KB) | **OUT OF SCOPE** | Full hydraulics/trajectory design service; hidden in Phase 2 |
| 27 | Knowledge / Intelligence / Retrieval | `src/drilling_intelligence/knowledge/`, `intelligence/`, `retrieval/` | **OUT OF SCOPE** | RAG/knowledge-graph features outside Prog-Proc scope; not touched |
| 28 | AI live probe / Ollama adapter | `tools/ai_live_probe.py`, `integrations/` | **OUT OF SCOPE** | Not touched |

---

### Bugs and gaps (file + line)

| # | Severity | File | Issue |
|---|----------|------|-------|
| B1 | Medium | `src/drilling_intelligence/ui/app.py:12` | `prog="drillintel-ui"` — wrong product name in CLI help |
| B2 | Medium | `src/drilling_intelligence/ui/app.py:34` | `app.setApplicationName("Prog-Proc Review Workbench")` says "Review Workbench" but the full app now also authors; name should be "Prog-Proc" |
| B3 | Low | `src/drilling_intelligence/ui/app.py:16` | `description="Open the read-only Desktop Review Workbench"` — no longer read-only |
| B4 | Medium | `pyproject.toml:7` | `name="drilling-intelligence"` — package name still DrillMaster-era identity |
| B5 | Low | `pyproject.toml:9` | `keywords=["digital-twin","knowledge-graph","rag"]` — not applicable to Prog-Proc |
| B6 | Low | `pyproject.toml:17` | `authors=[{"name":"Drilling Intelligence Platform Team"}]` — should be Prog-Proc |
| B7 | High | `src/drilling_intelligence/ui/main_window.py` | Navigation sidebar exposes 10+ out-of-scope pages to the user (DDR, Mud, Trajectory, BHA, etc.); first launch experience is wrong for a Program authoring product |
| B8 | High | — | No Windows EXE installer — product cannot be installed on target Windows 10/11 machine |

**Note:** B4 (renaming the installed package from `drilling-intelligence` to `prog-proc`) is
high-impact: it touches every import path, every migration `down_revision`, and all entry
points. Strategy: rename **only** the display metadata (`name`, `description`, `keywords`,
`authors`, `classifiers`, entry-point command names) in `pyproject.toml`, leaving
`src/drilling_intelligence/` and all internal imports untouched. The internal module name is
an implementation detail; it is not visible to the end-user. Full package rename deferred to
after EXE installer is proven.

---

## Full delivery roadmap to Windows EXE

| Phase | PR | Scope | Blocker |
|-------|----|-------|---------|
| Phase 0 | #4 (this PR) | Audit + updated DEVELOPMENT_STATUS.md | — |
| Phase 1 | #5 | Product identity: rename entry-point commands, `setApplicationName`, README, `pyproject.toml` metadata (display-only, no internal import changes) | Phase 0 merged |
| Phase 2 | #6 | Hide out-of-scope navigation pages (DDR, Mud, Trajectory, BHA, Survey, Engineering Design) using `setVisible(False)` — no deletion | Phase 1 merged |
| Phase 3 | #7 | Harden Program authoring: missing-workspace graceful state, field validation feedback, section/target reorder, keyboard shortcuts | Phase 2 merged |
| Phase 4 | #8 | Harden Procedure authoring: same as Phase 3 for Procedure Builder | Phase 3 merged |
| Phase 5 | #9 | Import workflow: manual well entry + CSV/Excel/PDF/Word import with provenance, well-selector dialog | Phase 4 merged |
| Phase 6 | #10 | Export hardening: DOCX/PDF filename convention, approval watermark, cover page, TOC | Phase 5 merged |
| Phase 7 | #11 | Windows packaging: PyInstaller one-dir build, Inno Setup ISS script, CI artifact producing `ProgProc-Setup-x64.exe` | Phase 6 merged |
| Phase 8 | #12 | Release candidate: physical Windows display acceptance, smoke test, user guide (PDF), blocker fixes | Phase 7 merged |

---

## Scope controls (standing)

- No DDR, NPT, AI, real-time monitoring, or full drilling calculator is added.
- Out-of-scope code is hidden from the UI in Phase 2; it is never deleted without explicit owner approval in a separate PR.
- No Python version or dependency version is changed without owner approval.
- No commit is made directly to `main` or `arena/5957b76d-prog-proc`.
- Every PR is single-purpose with a CI gate before merge.
