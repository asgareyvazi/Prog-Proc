# Prog-Proc Development Status

> **Phase 1 addendum — 2026-12-13:** This session runs on `arena/7d0bc413-prog-proc`, branched from `d601b016423481ca4be77a284eaa550cce5d790e` of `arena/5957b76d-prog-proc`. The handoff text names the parent branch; the user confirmed the active session branch and no branch switch was made. The baseline worktree was clean and `out/performance.json` was preserved unchanged. Exact-SHA CI for `d601b016...` was red for two independently evidenced reasons: a Qt launcher test selecting the wrong top-level widget, and upstream dependency-pin drift. The historical Windows `0xC0000005` failure on `317c553...` is bounded, not hidden. See [`docs/mission-reports/PHASE1_BASELINE_2026-12-13.md`](docs/mission-reports/PHASE1_BASELINE_2026-12-13.md). At the baseline, Phase 1 is **INCOMPLETE**; qualification on the final pushed SHA must be recorded separately. Phase 2 has not started.

Last updated: 2026-12-13 (Phase 1 baseline addendum; the historical body below is retained as written).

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
2. Phase 1 product identity and launcher — active on the session branch
   `arena/7d0bc413-prog-proc`, branched from `d601b016...` of `arena/5957b76d-prog-proc`;
   final verification and exact-SHA CI evidence remain pending until recorded on the final
   pushed SHA. The historical branch named below was the parent branch, not the active one.
3. Focused desktop shell for approved Program/Procedure workflows.
4. Program authoring, Procedure authoring, generic templates, and controlled DOCX/PDF export
   milestones, each with separate acceptance evidence.
5. Windows 10/11 64-bit EXE installer and clean-machine release-candidate acceptance.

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
