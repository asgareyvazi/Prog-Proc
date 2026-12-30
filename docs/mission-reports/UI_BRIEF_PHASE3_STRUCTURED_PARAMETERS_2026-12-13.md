# UI Brief — Phase 3 (slice): structured procedure-step parameters

Status: **PARTIAL / CI-PENDING**. This is one slice of the UI brief. It is not a phase qualification.

## Scope delivered in this commit

- The procedure-step editor no longer uses a JSON text box for **Parameters**. It is a table with
  Name, Value, Unit and Source reference columns, plus Add and Remove buttons.
- Conversion lives in `src/drilling_intelligence/ui/structured_parameters.py` (pure Python, no Qt).
  - Numbers are stored as numbers (`25` → `25`, `1500.5` → `1500.5`). Non-numeric text stays text.
  - Empty name, unit or value, and non-finite numbers (`nan`, `inf`) are rejected with the row number.
  - A structured value (for example the generated `author_input_required:*` rows) and its
    provenance are kept unchanged unless the user edits that cell. No value is invented.
- Existing Qt test `tests/ui/test_authoring_pages.py` was moved to the table API. The assertion
  that the `author_input_required:instructions` row exists is now checked in the Name column
  instead of in a JSON string. The check is equivalent, not weakened.

## Evidence

| Check | Where | Result |
|---|---|---|
| Failing test first (module missing) | `tests/unit/test_structured_parameters.py` | collection error before implementation (red) |
| Pure conversion tests | same file, 11 cases | **11 passed** locally |
| Domain validator accepts the output | `EngineeringAuthoringService._require_parameters` | covered by one of the 11 cases |
| ruff check / format | `src`, `tests` | passed |
| mypy `structured_parameters.py` | local | no issues |
| mypy `authoring_pages.py` | local | 7 errors, all pre-existing (`Function is missing`, `well_id` type). None fall inside the edited hunks. |
| Unit selection `-k "authoring or parameter or structured or template or procedure"` | local | passed |
| Qt widget and `tests/ui/test_authoring_pages.py` | CI only | **NOT RUN locally**: `libGL.so.1` missing in the sandbox and apt has no mirror |
| Screenshots at 1280×800, 1366×768, 1920×1080 | — | **NOT RUN** (no Qt in sandbox; CI does not capture screenshots) |

## Not done (remaining UI brief work)

- Phase 0.2 installer status unification: not started.
- Phase 1 design system, responsive shell, QSettings, SmartTable: not started (no SmartTable or QSettings in the repo).
- Phase 2 lazy pages, worker runner: not started.
- Phase 3 remaining: `Evidence (JSON)` in the execution page (`exec_evidence_input`) is still JSON. The
  export format choice (`json` in the export dialog) is a file format, not a UI input, and was kept.
- Phase 4 typed DTOs and pagination: not started.
- Phase 5 operator profile, shortcuts, accessibility: not started.
- Phase 6 page-by-page UX: not started.
- Phase 7 migration, installer, qualification: not started. Physical Windows, clean-machine RC, PostgreSQL,
  MinerU/OCR, owner decisions, company templates and field use remain **NOT RUN / NOT QUALIFIED / OWNER-GATED**.

## Known UX note

The status label is transient. A later intake refresh can overwrite a success message (seen in CI
for the demo workspace). This is a Phase 2 item (status/worker), not fixed here.
