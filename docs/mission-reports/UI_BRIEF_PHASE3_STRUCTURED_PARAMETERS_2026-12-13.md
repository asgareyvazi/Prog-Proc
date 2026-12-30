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
| Signal wiring guard (all `ui/*.py`) | `tests/unit/test_authoring_signal_wiring.py` | red before fix, green after |
| Qt widget and `tests/ui/test_authoring_pages.py` | CI only | **NOT RUN locally**: the sandbox has no Mesa/libGL and no apt mirror. A test-only stub library did not get Qt to load (ld.so version check). |
| Screenshots at 1280×800, 1366×768, 1920×1080 | — | **NOT RUN** (no Qt in sandbox; CI does not capture screenshots) |

## CI finding on the first push (c138f66) and its fix

- `CI Windows Installer` failed on c138f66 in both attempts (`installed app --smoke-test` exit 1, then exit -1073741819).
- Control: the same workflow re-run on the previous SHA a0c297b passed on the current runner image, so the runner was not the cause.
- Root cause: `clicked.connect(self._add_parameter_row)` named a method that did not exist (the method was `_append_parameter_row`). It raised AttributeError while `MainWindow` was built, which the smoke test runs. ruff and mypy did not catch it because the `__init__` is unannotated.
- Fix: two explicit wrapper slots (`_on_add_parameter_clicked`, `_on_remove_parameter_clicked`). They keep the bool that `clicked()` passes out of the row argument.
- Guard: `tests/unit/test_authoring_signal_wiring.py` checks, without Qt, that every `connect(self.<name>)` in every `ui/*.py` module names a defined member. Before the fix it failed with `(984, '_add_parameter_row')`; after the fix it passes.

## Second CI finding on ccda625 and its fix

- `CI` failed on `test_the_inventory_on_disk_matches_the_tree` (`tests/unit/test_exception_policy.py`): the generated `docs/exception_inventory.md` still had the old line numbers for `ui/authoring_pages.py`, because the new parameter code moved them. No handler was added or removed.
- Fix: regenerated the inventory with the official `tools/exception_review.py --markdown`. Only 31 `authoring_pages.py` rows changed (line numbers). `--check` reports 184 broad handlers, every suppression documented. The exception-policy tests pass locally.

## Second form: execution evidence (same pattern)

- The execution page's **Evidence references** is a table (Source reference, Document ID, Version ID, Locator as `key=value; ...`), not a JSON text box.
- Pure conversion: `src/drilling_intelligence/ui/structured_evidence.py`. Blank table rows are ignored. A row without any identifier is rejected with its row number. Unknown keys and an unchanged locator are carried through.
- Tests: `tests/unit/test_structured_evidence.py` (8 cases, passed locally).
- The domain validator (`_validate_execution_evidence`) still runs on save, so the rules are not weakened.
- `docs/exception_inventory.md` was regenerated with the official tool (only `authoring_pages.py` line numbers changed).

## Screenshot evidence (UI brief requirement)

- `tools/capture_ui_screenshots.py` captures the focused shell at 1280×800, 1366×768 and 1920×1080. It writes PNGs and a `manifest.json` with the real size, the minimum size hint, a colour check and a SHA-256 for each file.
- `.github/workflows/ci-screenshots.yml` runs it on push to this branch (and on demand) and uploads the `ui-screenshots` artifact. The workflow is evidence only, not a qualification gate.
- Tests: `tests/unit/test_screenshot_plan.py` (sizes and workflow wiring).
- Limit: this captures the shell only. Per-page screenshots, and a check that the layout fits without clipping, are not done yet.

## Not done (remaining UI brief work)

- Phase 0.2 installer status unification: not started.
- Phase 1 design system, responsive shell, QSettings, SmartTable: not started (no SmartTable or QSettings in the repo).
- Phase 2 lazy pages, worker runner: not started.
- Phase 3 remaining: display-only JSON is still used in the execution list tooltip and in the source-mapping text. The export format choice (`json` in the export dialog) is a file format, not a UI input, and was kept.
- Phase 4 typed DTOs and pagination: not started.
- Phase 5 operator profile, shortcuts, accessibility: not started.
- Phase 6 page-by-page UX: not started.
- Phase 7 migration, installer, qualification: not started. Physical Windows, clean-machine RC, PostgreSQL,
  MinerU/OCR, owner decisions, company templates and field use remain **NOT RUN / NOT QUALIFIED / OWNER-GATED**.

## Known UX note

The status label is transient. A later intake refresh can overwrite a success message (seen in CI
for the demo workspace). This is a Phase 2 item (status/worker), not fixed here.
