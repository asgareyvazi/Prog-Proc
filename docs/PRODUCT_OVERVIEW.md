# Prog-Proc product overview

**Status:** local-first, single-user, Pre-Alpha. This page separates product direction from behavior
that exists in this checkout and from evidence that has actually been run. A feature described as
intended or implemented is not thereby release-qualified.

## Product identity and direction

Prog-Proc is intended to help drilling teams author, review, revise and control drilling programs
and operational procedures. The intended system of record is a local SQLite workspace. Source
versions, provenance and audit history are foundations for traceable authoring. The Python package
and distribution remain named `drilling-intelligence` for compatibility; the public desktop
application is named **Prog-Proc**.

The intended first-version authoring scope is Program and Procedure workflows, source import and
review, generic starting templates, controlled exports, and provenance/audit visibility. Intended
requirements are not a claim that each workflow is implemented, complete, safe for field use, or
qualified. In particular, the Windows installer is a future delivery milestone, not a shipped
artifact.

## Implemented behavior in this repository

The repository contains a broader engineering workbench than the intended default Prog-Proc v1
shell. Existing capabilities include the local workspace and SQLite persistence, document
registration/versioning and extraction, source-backed review, Program/Procedure domain and authoring
workflows, operational records, reports, and optional Qt desktop surfaces. Some engineering methods
also have bounded implementations. See [`PRODUCT_CAPABILITY.md`](PRODUCT_CAPABILITY.md), the
Program/Procedure operator documentation, and the feature-specific guides for their exact boundaries.

The desktop launcher identity contract is:

- Product and Qt application name: `Prog-Proc`.
- Qt organization name: `Prog-Proc`.
- Primary command and parser identity: `prog-proc-ui`.
- Compatibility commands: `prog-proc` and `drillintel-ui`; all invoke the same launcher and parser
  identity.
- Qt is optional and loaded only for an actual desktop launch. A missing Qt runtime is reported
  with an installation hint and exit status 2.

The desktop launcher opens a focused Prog-Proc v1 shell: navigation is limited to workspace,
source/document, Program Builder, Procedure Builder, Template Library, export, and provenance/audit
pages. Out-of-scope DDR, mud, trajectory, review/intelligence, engineering-design and analytics
pages remain in the codebase and importable, but their navigation rows are hidden by default;
direct `MainWindow` construction still exposes the historical full workbench for existing tests.
This is a navigation boundary, not a claim that the authoring workflow is complete, field-qualified,
or physically accepted on Windows. Package identity and the headless `drillintel` CLI remain
backward-compatible.

## Verification and qualification boundaries

Verification is evidence for a specific command, environment and source SHA. Unit or offscreen Qt
tests do not establish physical Windows acceptance. A wheel/sdist smoke test does not substitute for
full CI. A passing headless test does not establish Qt behavior when Qt was skipped. Engineering
calculations and generated operational content remain limited to their explicitly documented
methods and qualification status; do not infer safe field instructions, engineering approval, or
fitness for use from data persistence, UI availability, or a passing software test.

Current workflow/test outcomes for this Phase 1 change must be reported against the exact tested
commit; no CI result is implied by this overview. Ubuntu 26.04 compatibility evidence is a separate
lane and does not justify changing the release image or weakening dependency constraints, workflow
policy, or coverage thresholds.

## Not shipped / future milestones

- A Windows 10/11 64-bit EXE installer and clean-machine installation acceptance.
- Full Program/Procedure authoring, controlled export, field qualification and clean-machine
  installer acceptance; the focused default navigation is implemented, but those outcomes are not.
- Any feature or engineering method not explicitly listed as implemented and qualified in the
  capability inventory.
- Physical Windows workstation acceptance, production deployment certification, or field-use
  authorization.

The installer is an intended future milestone only. There is no claim here that an EXE installer has
been produced, distributed, or accepted.
