# Prog-Proc Development Status

> **Phase 8 addendum — 2026-12-13:** following «cont.», a bounded B-007 / PR #11 slice adds the **Windows EXE installer pipeline** on the same GitHub branch. A new `packaging/` directory holds the PyInstaller one-folder spec (windowed `Prog-Proc.exe` with README + LICENSE inside the bundle under PyInstaller 6's `_internal/` layout and placed beside the executable by the installer, installed-wheel contract: no `migrations/` directory), the thin frozen entry that defers to the public `prog-proc-ui` launcher, a `LICENSE.txt` that reproduces the README "Licensing" section verbatim, and three PowerShell/NSIS assets: pinned build script (`pyinstaller==6.22.3` + `pyinstaller-hooks-contrib==2026.11` — packaging tools only, no `pyproject.toml`/`constraints/*` change), installer script (per-user install under `$LOCALAPPDATA\Programs\Prog-Proc`, Start Menu shortcut, README + LICENSE, silent `/S` install and uninstall), and an install smoke that verifies the installed files and shortcut, runs the bundled app's new **`--smoke-test`** self-check offscreen from a neutral directory, then uninstalls and verifies removal. The launcher's `--smoke-test` constructs the real shell, creates and opens a throwaway workspace under the local app data directory (schema ensure on both the metadata and alembic contracts), and converts every failure into an exit code with a temp log — a windowed bundle must never raise into a blocking dialog. An **additive** `.github/workflows/ci-installer.yml` (windows-2022, Python 3.11 per B-008, existing action SHAs, `git diff --check` + porcelain guard) builds, installs, smokes and uploads `windows-installer-a1`; no existing workflow, gate, threshold or required check was touched. Local evidence: a Linux PyInstaller build of the exact spec ran the frozen `--smoke-test` with **exit 0 from both a neutral cwd (installed-copy contract: `schema stamped at 0033`) and the repository cwd (alembic env path)** — this required environment-only repairs (a locally built `libpython3.11.so.1.0` from the CPython 3.11.2 source tarball and the Debian-static extension set supplied via `PROG_PROC_PYEXT_DIR`), none of which change the repository. Fifteen packaging-asset unit tests plus a real offscreen launcher smoke test were added; `docs/exception_inventory.md` was regenerated with the official tool after the new handler. Still **NOT RUN / NOT QUALIFIED / OWNER-GATED**: the actual Windows build/install evidence (recorded on GitHub after push), physical Windows 10/11 and clean-machine acceptance, first-run automatic default-workspace creation, whole-B-007 acceptance, final DOCX/PDF content acceptance, company templates, PostgreSQL, MinerU/OCR, owner decisions and field use. Exact-SHA Linux/Windows/installer CI on the final pushed Phase 8 commit is recorded separately on GitHub after push; this addendum does not claim it. See [`docs/mission-reports/PHASE8_WINDOWS_INSTALLER_2026-12-13.md`](docs/mission-reports/PHASE8_WINDOWS_INSTALLER_2026-12-13.md).

> **Phase 7 addendum — 2026-12-13:** following «تمام کن ادامه بده», a bounded slice finishes the deferred PR #10 "Export hardening" layout items on the same GitHub branch. Program exports now carry the contract-required **table of contents** over the lettered sections A–Q with each section's stored `completion_state` shown verbatim (DOCX and PDF get a dedicated TOC page; HTML gets a linked TOC with anchors into the section list), **section page breaks at A, D, J and Q** in DOCX and PDF (`PROFESSIONAL_PROGRAM_EXPORT_LAYOUT.section_page_breaks`, applied only when the letter is derivable from stored structure), and the **appendices** block — source register, a real **revision history** (new read-only `EngineeringRepository.list_program_revisions(code)`; no invented timeline), approval blocks with declared attribution only, and **outstanding owner decisions** derived strictly from stored fields (non-APPROVED status and `OWNER_DECISION_REQUIRED` sections). Two new tests prove the contract (6+ DOCX page breaks, distinct PDF body pages for A/D/J/Q, TOC anchors, appendices strings) plus approved-record appendices. The only other changes are the official regeneration of `constraints/audit.txt` after upstream drift (`pyparsing` 3.3.3→3.3.4, date normalized; no range/policy change) and the dated Phase 7 docs. No schema, migration, CI workflow, coverage threshold or package identity changed; no test was weakened. Whole B-006 acceptance, final DOCX/PDF content acceptance, company templates, installer, physical Windows, PostgreSQL, MinerU/OCR, owner decisions and field use remain **NOT RUN / NOT QUALIFIED / OWNER-GATED**. Exact-SHA Linux/Windows CI on the final pushed Phase 7 commit is recorded separately on GitHub after push; this addendum does not claim it. See [`docs/mission-reports/PHASE7_EXPORT_LAYOUT_2026-12-13.md`](docs/mission-reports/PHASE7_EXPORT_LAYOUT_2026-12-13.md).

> **Phase 6 addendum — 2026-12-13:** following «اوکی ادامه بده», a bounded B-006 / PR #10 "Export hardening" slice proves the **approved-document export path** on the same GitHub branch. A new acceptance suite (`tests/integration/test_export_approved_acceptance.py`, 6 tests) exports an APPROVED sample Program and an approved linked Procedure through all four formats (JSON/HTML/DOCX/PDF) in a temporary workspace, asserting declared approver/reviewer attribution, absence of the `DRAFT - NOT APPROVED` watermark on approved artifacts, no-clobber publication, and inspection staging through `PROG_PROC_EXPORT_SMOKE_DIR`. `export.py` gained approved-path attribution fields (`approver`/`approved_at`/`reviewer`/`provenance`, plus `author` for Procedures), a redaction-aware `source_register` appendix collected before `_redact_paths` and rendered in all four formats, a DOCX cover page break with a revision/approval control table, and a PDF cover page — fulfilling the audit's cover/revision/approval/source-register row with declared values only. The only CI change is an **additive** `export-smoke` job in `ci-windows.yml` (windows-2022) that stages the eight approved artifacts and uploads them with the repo's pinned `upload-artifact`; no existing gate, threshold or job was touched. Deferred and not claimed: the `table_of_contents` and lettered A–Q `section_page_breaks` layout keys from the Phase 4 `PROFESSIONAL_*_EXPORT_LAYOUT` metadata remain unimplemented. Whole-product B-006 acceptance, company templates, final content acceptance, PR #9 (a scope label with no pull request object on GitHub), installer, physical Windows, PostgreSQL, MinerU/OCR, owner decisions and field use remain **NOT RUN / NOT QUALIFIED / OWNER-GATED**. Exact-SHA Linux/Windows CI on the final pushed Phase 6 commit is recorded separately on GitHub after push; this addendum does not claim it. See [`docs/mission-reports/PHASE6_EXPORT_ACCEPTANCE_2026-12-13.md`](docs/mission-reports/PHASE6_EXPORT_ACCEPTANCE_2026-12-13.md).

> **Phase 5 addendum — 2026-12-13:** following «ادامه بده تکمیل کن», a bounded continuation of B-005 / PR #9 adds guided **native local-file** source import on the same GitHub branch. `Source Extraction` can browse/import `.txt`, `.md`, `.markdown`, `.log`, `.csv`, `.tsv`, text-layer `.pdf`, `.docx`, and `.xlsx/.xlsm/.xltx/.xltm` using the repository's existing non-MinerU, non-OCR extractors. Each candidate carries an explicit `source_type="local_file"` locator, physical SHA-256, parser identity and `registered_document_version=False`; the registered-document version id stays empty. Program/Procedure DRAFT items remain `EXTRACTED_UNVERIFIED` until a Qt accept/edit/reject decision, and the source pane refuses changed or unavailable bytes. This is an import/review slice only: no registered version is fabricated, no engineering value or controlled operating instruction is inferred, no schema/migration/CI/coverage/package policy or dependency range is changed, and the legacy registered-document path remains intact. The generated `constraints/audit.txt` pins were renewed with the official tool (`filelock` 4.5.3→4.6.1, `platformdirs` 4.14.10→4.15.1, then `urllib3` 2.8.0→2.8.1) because the fresh CI-equivalent pin check otherwise failed on upstream drift. The first Phase 5 SHA `23ed3b2...` was red in exact-SHA CI for the later `urllib3` drift and is superseded by a corrective pin-only commit; this is a pin renewal, not a policy change. Exact-SHA Linux/Windows CI on the final pushed Phase 5 commit is recorded separately on GitHub after push; this addendum does not claim it. The rest of PR #9, company templates, controlled content, calculations, final DOCX/PDF acceptance, installer, physical Windows, PostgreSQL, MinerU/OCR and field use remain **NOT RUN / NOT QUALIFIED / OWNER-GATED**. See [`docs/mission-reports/PHASE5_GUIDED_SOURCE_IMPORT_2026-12-13.md`](docs/mission-reports/PHASE5_GUIDED_SOURCE_IMPORT_2026-12-13.md).

> **Phase 4 addendum — 2026-12-13:** following «ادامه بده با قدرت», a bounded B-005 / PR #9 slice hardens the generic template library on the same GitHub branch. Version 2 of the professional 17-section Program template and the 8-step operational Procedure template adds explicit `AUTHOR INPUT REQUIRED` placeholders, controlled-source requirements, approval blocks, and DOCX/PDF export-layout metadata; v1 definitions remain immutable and readable. The Qt Template Library browser now displays a read-only, version-specific metadata summary, and creation copies requirements into section/step provenance while leaving content empty and DRAFT validation incomplete. No engineering values, operating instructions, schema, migration, dependency pin, CI policy, owner decision or out-of-scope page was changed. See [`docs/mission-reports/PHASE4_TEMPLATE_HARDENING_2026-12-13.md`](docs/mission-reports/PHASE4_TEMPLATE_HARDENING_2026-12-13.md). Exact-SHA Linux/Windows CI on the final pushed Phase 4 commit is recorded separately on GitHub after push; this addendum does not claim it. Physical Windows acceptance, installer, PostgreSQL, MinerU/OCR and field use remain **NOT RUN / NOT QUALIFIED / OWNER-GATED**.

> **Phase 2 addendum — 2026-12-13:** The owner explicitly started Phase 2 and delegated approval to this agent ("فاز دو رو شروع کن / من تایید رو بخودت سپردم / باید تایید شده بهم بدی"). Phase 2 implements the focused Prog-Proc v1 desktop shell from B-003 / PR #6: the launcher opens `MainWindow(navigation_mode="focused")`, which exposes only workspace, source/document, Program/Procedure Builder, template, export and provenance/audit navigation. Every legacy page is still constructed and importable, but DDR, mud, trajectory, review/intelligence, engineering-design and analytics rows are hidden from the default shell. Direct `MainWindow` construction keeps the historical full workbench for existing tests. The generated exception inventory was refreshed with the project tool because line numbers moved. See [`docs/mission-reports/PHASE2_FOCUSED_SHELL_2026-12-13.md`](docs/mission-reports/PHASE2_FOCUSED_SHELL_2026-12-13.md). Implementation and local checks are complete; exact-SHA Linux/Windows CI on the final pushed Phase 2 commit is recorded separately after push. Physical Windows 10/11 acceptance and the installer remain **NOT RUN / Phase 5**.

> **Phase 3 addendum — 2026-12-13:** The owner said «نیازی ب گوگل درایو نیست همه کارها رو در گیت هابم انجام بده / ادامه بده», so the Phase 2 final CI report was delivered in a docs-only commit on this branch (no external storage) and a bounded Phase 3 slice was started from `docs/PHASE0_PRODUCTION_READINESS_AUDIT.md` B-004 / PR #7. It adds readable, bounded refusals for incomplete/stale/DRAFT-only authoring actions, a real Qt "Purpose & scope" editor for Procedure records (previously service-only), and focused-shell lifecycle smoke tests that drive the real `MainWindow(navigation_mode="focused")` through create → validate → submit → independent review → approve → revise → compare → export, plus exact Program-revision linking. No service rule, schema, migration, dependency pin, CI policy, owner decision or out-of-scope page was changed. See [`docs/mission-reports/PHASE3_PROGRAM_AUTHORING_2026-12-13.md`](docs/mission-reports/PHASE3_PROGRAM_AUTHORING_2026-12-13.md). Exact-SHA Linux/Windows CI on the final pushed Phase 3 commit is recorded separately on GitHub after push; this addendum does not claim it. Physical Windows 10/11 acceptance, installer, PostgreSQL, MinerU/OCR and field use remain **NOT RUN / NOT QUALIFIED / OWNER-GATED**.

> **Phase 1 addendum — 2026-12-13:** This session runs on `arena/7d0bc413-prog-proc`, branched from `d601b016423481ca4be77a284eaa550cce5d790e` of `arena/5957b76d-prog-proc`. The handoff text names the parent branch; the user confirmed the active session branch and no branch switch was made. The baseline worktree was clean and `out/performance.json` was preserved unchanged. Exact-SHA CI for `d601b016...` was red for two independently evidenced reasons: a Qt launcher test selecting the wrong top-level widget, and upstream dependency-pin drift. The historical Windows `0xC0000005` failure on `317c553...` is bounded, not hidden. See [`docs/mission-reports/PHASE1_BASELINE_2026-12-13.md`](docs/mission-reports/PHASE1_BASELINE_2026-12-13.md). Phase 1 was qualified on final pushed SHA `2784beb88c131fb400f6ca28b864337a60591211` by Linux run `49123444332` and Windows run `49123444388`; see [`docs/mission-reports/PHASE1_FINAL_CI_2026-12-13.md`](docs/mission-reports/PHASE1_FINAL_CI_2026-12-13.md).

Last updated: 2026-12-13 (Phase 8 Windows-installer addendum; earlier dated addenda and the historical body are retained as written).

## Product direction

Prog-Proc is an independent, local-first product intended for authoring drilling programs and
operational procedures. Its system of record is local SQLite. The Python package and distribution
retain the historical `drilling-intelligence` name for compatibility.

Intended V1 includes Program/Procedure authoring, source import and review, generic starting
templates, controlled export, and provenance/audit visibility. This statement describes direction,
not a claim that every workflow is implemented or qualified. Windows 10/11 64-bit EXE installation
is a future milestone; no installer is claimed as shipped or accepted.

Work outside this product scope may remain in the repository. The existence of a page, service,
record type or calculation does not mean it belongs in the intended default V1 shell or is qualified
for field use. See `docs/PRODUCT_OVERVIEW.md` and `docs/PRODUCT_CAPABILITY.md` for the distinction.

## Phase 0 baseline

The Phase 0 identity/readiness audit and focused Windows workflow are historical baseline material;
their results do not qualify later changes. A Windows Qt workflow is one test lane, not physical
Windows workstation acceptance. Any Qt coverage or CI result must be reported with its exact tested
SHA and actual collected/passed/failed/error/skipped/xfail/xpass totals.

## Active delivery chain

1. Phase 0 Windows Qt CI and readiness baseline — historical work; see the audit and its
   SHA-specific evidence.
2. Phase 1 product identity and launcher — **QUALIFIED** on final pushed SHA
   `2784beb88c131fb400f6ca28b864337a60591211`; exact-SHA Linux/Windows CI passed. The historical
   branch named below was the parent branch, not the active one.
3. Phase 2 focused desktop shell for approved Program/Procedure workflows — **QUALIFIED** on
   final pushed SHA `7d8738faedd89cbb21c77415fe6271a3d538852a`; exact-SHA Linux/Windows CI is in
   [`PHASE2_FINAL_CI_2026-12-13.md`](docs/mission-reports/PHASE2_FINAL_CI_2026-12-13.md), which
   is now tracked on GitHub. Default launcher navigation is limited to the approved scope while
   legacy pages remain importable.
4. Phase 3 Program/Procedure authoring hardening — bounded B-004 slice **QUALIFIED** on final
   pushed SHA `9706554d36c43eafb08bd3d4d98d68ee997c012a`; exact-SHA Linux/Windows CI is recorded
   in the commit comment on GitHub. Readable refusals, Qt purpose/scope editor and focused-shell
   lifecycle smoke tests are delivered; the broader PR #7 scope remains partial.
5. Phase 4 generic template hardening — bounded B-005 / PR #9 slice **QUALIFIED** on final
   pushed SHA `cff6ee8...`; exact-SHA Linux/Windows CI and the final GitHub commit comment are
   the authoritative evidence. It delivered versioned professional Program/Procedure template
   metadata, a read-only Qt browser, requirement provenance and immutability tests.
6. Phase 5 guided source import — another bounded B-005 / PR #9 slice, implemented on the active
   branch with native local-file extraction, hash-verified provenance, a Qt import/review path and
   regression tests. Exact-SHA CI on the final pushed Phase 5 commit is recorded separately after
   push; the rest of PR #9 and final DOCX/PDF acceptance still require separate evidence.
7. Windows 10/11 64-bit EXE installer and clean-machine release-candidate acceptance.

## Phase 1 scope

- Public product and Qt identity: `Prog-Proc`; Qt organization: `Prog-Proc`.
- Primary desktop command: `prog-proc-ui`; compatibility aliases: `prog-proc` and
  `drillintel-ui`. Each routes to the same lazy launcher and parser identity is always
  `prog-proc-ui`.
- Preserve the historical Python package/distribution, lazy Qt imports, workspace/well/config
  arguments, and production Qt shutdown lifecycle. Missing Qt must give a usable installation hint,
  exit 2, and no traceback.
- Verify installed wheel and sdist entry points and actual command behavior. Report tests, CI,
  skips, failures, and exact SHAs without treating skips as passes.
- Present public product direction and separate intended, implemented/verified, unqualified, and
  future capabilities. Installer remains future work.

## Scope and delivery controls

- This mission is authorized on the active session branch `arena/7d0bc413-prog-proc`; the handoff
  text names the parent branch `arena/5957b76d-prog-proc`. Do not switch branches, create
  a replacement feature branch, change `main`, or force-push.
- Preserve inherited and untracked work. Review diffs before editing/staging; stage only mission
  files. Do not reset, clean, stash, relocate, or discard existing changes.
- Preserve package/distribution identity and dependency policy absent explicit approval. Do not
  weaken dependency ranges, CI policy, or coverage thresholds. Do not fabricate evidence or hide
  failures with skips/suppression.
- `out/performance.json` is protected: do not create, restore, delete, stage, or commit it.
- PR #6 is read-only reference; do not alter or close it, push to its head, or create a duplicate PR.
- Before pushing, verify remote ancestry. Push only a fast-forward to the authorized branch and
  report the remote SHA; never claim delivery or CI qualification without remote evidence.
