# Program and Procedure Authoring CLI (partial engineering authoring)

> **Qualification notice — verified CLI/UI baseline:** the authorized branch baseline is `5b7786e4b2f0626a80c8a43610cb0edc98852237`, with exact-SHA Linux run `46670557388` and Windows run `46670557042` successful. The CLI and write-capable Qt Program/Procedure Builders are user-facing, but they do not constitute a complete engineering-design suite. The source-mapping extension adds `procedures generate-from-program`; qualification must be established on the exact implementation SHA and cannot be inferred from the baseline runs. Local offscreen Qt tests skip when `libGL.so.1` is unavailable; a skip is not a pass. Examples below are syntax examples only, not drilling instructions or operational defaults.

The current CLI persists `DRAFT` Programs, Program sections/targets, `DRAFT` Procedures and structured Procedure steps. Content files are strict UTF-8 JSON objects (maximum 1 MiB); duplicate keys, unknown keys and invalid root types are refused. Every edit requires the latest exact `updated_at` token from `show`. Use the latest token returned after each mutation. These are optimistic-concurrency guards, not multi-user authentication.

## Program authoring

Create a draft from an operator-entered JSON file. The `well_id` must resolve to a registered well; project/field/well scopes are checked against the hierarchy.

```json
{
  "title": "<operator-entered program title>",
  "code": "<controlled program identifier>",
  "author": "<declared author attribution>",
  "well_id": "<registered well id>",
  "summary": "<source-backed purpose/summary>"
}
```

```sh
drillintel programs create --content program.json --workspace /path/to/workspace --json
drillintel programs show <PROGRAM_ID> --workspace /path/to/workspace --json
```

Use `programs update` or `procedures update` to change only descriptive top-level DRAFT fields (not identity or scope); the command also requires the exact latest token. Add a section and target. Section keys are stable identifiers; values and source references are user-entered. Numeric depth, mud-weight and cost values require an explicit corresponding unit/currency. No unit conversion is performed.

```json
{"section_key":"design_basis","title":"Design basis","content":"<recorded text and references>"}
```

```json
{"name":"<source-named section>","planned_depth_md_value":null}
```

For a target with a depth value, replace `null` with the explicit source-backed JSON number and add `"planned_depth_md_unit":"<explicit unit>"`. The command refuses a non-null value without its explicit unit. To make a ProgramTarget available to generated procedure steps, set an explicit exact association, for example `"attributes":{"program_section_key":"e_mud"}`. A section ID in `attributes.program_section_id` is also accepted only when it belongs to this exact Program revision. No target is matched by label, sequence, or approximate name.

```sh
drillintel programs section-add <PROGRAM_ID> --content section.json \
  --expected-updated-at <LATEST_UPDATED_AT> --workspace /path/to/workspace --json
drillintel programs target-add <PROGRAM_ID> --content target.json \
  --expected-updated-at <LATEST_UPDATED_AT> --workspace /path/to/workspace --json
drillintel programs validate <PROGRAM_ID> --workspace /path/to/workspace --json
```

`update`, `section-update`, `target-update`, `sections-reorder` and `targets-reorder` update only the current DRAFT. Reorder JSON is an array that must include every child ID exactly once.

## Procedure authoring

A Procedure draft contains scope and a purpose/description, then individually addressable ordered steps. A step has instruction text, responsible-role attribution, acceptance criteria, and optional equipment, preconditions, explicit parameters/units, evidence, hold point, safety controls, contingency and source reference.

```json
{
  "title": "<operator-entered procedure title>",
  "code": "<controlled procedure identifier>",
  "procedure_type": "<configured procedure category>",
  "description": "<purpose and scope entered from approved sources>",
  "created_by": "<declared author attribution>",
  "well_id": "<registered well id>"
}
```

```json
{
  "title": "<step title>",
  "instructions": "<reviewable source-backed instruction text>",
  "responsible_role": "<role>",
  "acceptance_criteria": "<explicit criteria from the controlled source>",
  "hold_point": false,
  "source_reference": "<exact source reference>"
}
```

```sh
drillintel procedures create --content procedure.json --workspace /path/to/workspace --json
drillintel procedures step-add <PROCEDURE_ID> --content step.json \
  --expected-updated-at <LATEST_UPDATED_AT> --workspace /path/to/workspace --json
drillintel procedures step-update <PROCEDURE_ID> <STEP_ID> --content step-change.json \
  --expected-updated-at <LATEST_UPDATED_AT> --workspace /path/to/workspace --json
drillintel procedures steps-reorder <PROCEDURE_ID> --order step-order.json \
  --expected-updated-at <LATEST_UPDATED_AT> --workspace /path/to/workspace --json
drillintel procedures validate <PROCEDURE_ID> --workspace /path/to/workspace --json
```

### Generate a source-mapped Procedure draft from a Program revision

The generator classifies each of the 17 canonical A–Q Program sections as an operational-family source, source-reference context, or non-operational planning content. Only explicit operational-family sections create steps. Each step has exact Program-section provenance and source text; target values are transferred only when an exact `attributes.program_section_key` or `program_section_id` association exists and only for fields supported by that family. The result is linked to the exact Program revision. Unassociated targets are reported, not guessed into a step.

Generated instructions are never presented as completed operating instructions. Every generated family step contains tailored `AUTHOR INPUT REQUIRED` text plus required fields, reasons, expected input types and authority/source expectations; it remains `OWNER_DECISION_REQUIRED`, and validation blocks submission while those fields are unresolved. Generation does not calculate engineering parameters or approve a Procedure.

```json
{"title":"<draft title>","code":"<controlled identifier>","created_by":"<declared author attribution>"}
```

```sh
drillintel procedures generate-from-program --program <EXACT_PROGRAM_REVISION_ID> \
  --content generated-procedure.json \
  --note "<reason for this exact-revision link>" \
  --workspace /path/to/workspace --json
drillintel procedures show <GENERATED_PROCEDURE_ID> --workspace /path/to/workspace --json
drillintel procedures validate <GENERATED_PROCEDURE_ID> --workspace /path/to/workspace --json
```

The Procedure `show` payload exposes the persisted section disposition/source map, exact Program revision, step parameters, source references and `required_author_inputs` validation. The persisted map includes all 17 canonical A–Q sections even when a sparse Program has no corresponding `ProgramSection`: absent entries are explicitly marked `completion_state: MISSING`, `is_present: false`, have no invented section ID, and do not generate steps. The Qt Procedure Builder labels these missing sections. This is a draft-preparation aid, not a controlled procedure library or field-authorized instruction generator.

The validation result is structural completeness only. It is not an engineering safety assessment, calculation, approval, or assurance claim.

## Review, decision, revision, comparison

A Program needs a structured section and planned target before the current structural checklist allows submission. A Procedure needs purpose/scope and at least one step with instructions, responsible role and acceptance criteria. Submission, review and decision operate on the exact current revision. A declared author cannot submit as the reviewer; approval requires the recorded distinct reviewer attribution and a reasoned note. A rejection returns the exact revision to DRAFT and clears its active reviewer attribution. Revisions create a new DRAFT and copy children; approval is not inherited.

```sh
drillintel programs submit <ID> --expected-updated-at <LATEST> --by <AUTHOR> --workspace <WORKSPACE> --json
drillintel programs review <ID> --expected-updated-at <LATEST> --by <REVIEWER> --note "<review note>" --workspace <WORKSPACE> --json
drillintel programs approve <ID> --expected-updated-at <LATEST> --by <REVIEWER> --note "<decision reason>" --workspace <WORKSPACE> --json
drillintel programs revise <ID> --expected-updated-at <LATEST> --by <AUTHOR> --workspace <WORKSPACE> --json
drillintel programs compare <OLD_ID> <NEW_ID> --workspace <WORKSPACE> --json
```

Use the analogous `procedures` command group for Procedure revisions. `show` includes append-only technical-review history. Actor strings are not authenticated identities; the current local-first product has no authentication or digital-signature claim. Review attribution cannot qualify an engineering method or certify a design.

## Exact Program revision linkage

Migration `0028` adds `program_revision_id` / `program_link_status` to `procedure_record`. A current DRAFT Procedure can be linked to one exact Program revision by record ID — never inferred from names or titles. Cross-well links are refused. Each link change appends `engineering.procedure_program_link_changed` to the append-only audit trail with the declared actor, previous/new exact revision IDs and note. When a new Program revision becomes current, the existing link is projected as `STALE` and flagged `review_needed`; reads do not mutate the Procedure or its cached status, and nothing is relinked automatically. The actor is attribution only, not authentication.

```sh
drillintel procedures link-program <PROCEDURE_ID> --program <PROGRAM_ID> \
  --expected-updated-at <LATEST> --by <AUTHOR> --note "<reason>" --workspace <WORKSPACE> --json
drillintel procedures program-link <PROCEDURE_ID> --workspace <WORKSPACE> --json
drillintel programs linked-procedures <PROGRAM_ID> --workspace <WORKSPACE> --json
```

## Templates and source-document-to-draft

Controlled templates supply structure only - ordered sections/steps with empty content and an explicit `OWNER_DECISION_REQUIRED` state or `PLACEHOLDER` instruction. No engineering value is ever inferred from a template. `draft-from-document` anchors a DRAFT to a registered source document: the record stores `document_id`/`document_version_id` and every section/step is marked `EXTRACTED_UNVERIFIED` with provenance pointing at the exact document version.

```sh
drillintel programs templates --workspace <WORKSPACE> --json
drillintel programs create-from-template --template standard_drilling_program --content identity.json --workspace <WORKSPACE> --json
drillintel procedures draft-from-document --document <DOC_ID> [--document-version <VER_ID>] --content identity.json --workspace <WORKSPACE> --json
```

## Controlled export

`export` writes one exact revision to JSON, HTML, DOCX or PDF. The export is read-only against the workspace, atomic, and refuses to overwrite an existing file. A DRAFT revision is watermarked `DRAFT - NOT APPROVED`; actor strings are labelled as declared attribution, not authentication.

```sh
drillintel programs export <ID> --format docx --out program-rev1.docx --workspace <WORKSPACE> --json
drillintel procedures export <ID> --format pdf --out procedure-rev1.pdf --workspace <WORKSPACE> --json
```

## Not yet provided

No writable Qt Program/Procedure editor, section/step removal policy, full conflict impact analysis, or operational applicability view is included in this headless slice. The database has no arbitrary calculation engine; only `npt.hours_rollup` V1 executes. See [`ENGINEERING_PROGRAM_PROCEDURE_MASTER_PLAN.md`](ENGINEERING_PROGRAM_PROCEDURE_MASTER_PLAN.md) for capability status, required evidence and release sequence.
