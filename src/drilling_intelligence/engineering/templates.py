"""Controlled authoring templates for Programs and Procedures.

A template only supplies *structure*: the ordered list of sections (Program) or the step
skeleton (Procedure) with empty content and an explicit ``OWNER_DECISION_REQUIRED`` /
``MISSING`` completion state. It never supplies engineering values, units, depths, mud
weights, durations, costs or safety wording - those must come from a controlled source or an
owner decision, entered per section/step by the author. Creating from a template therefore
produces a DRAFT with no inferred engineering content.
"""

from __future__ import annotations

from typing import Any

from ..core.errors import ValidationError

#: Explicit placeholder written into template steps. It is structure, not content: the author
#: must replace it with controlled source-backed text before submission, and validation still
#: reports the step incomplete until a real responsible role and acceptance criteria exist.
STEP_PLACEHOLDER = "PLACEHOLDER - enter controlled source-backed instruction text before submission"

PROGRAM_TEMPLATES: dict[str, dict[str, Any]] = {
    "standard_drilling_program": {
        "description": (
            "Standard vertical-well drilling program skeleton. Structure only; every "
            "engineering value must be entered from a controlled source."
        ),
        "sections": [
            ("cover", "Cover and document control"),
            ("design_basis", "Design basis and references"),
            ("well_profile", "Well profile and prognosis"),
            ("hole_and_casing", "Hole and casing program"),
            ("mud_program", "Mud program"),
            ("bit_and_bha", "Bit and BHA selection"),
            ("survey_program", "Survey program"),
            ("cementing", "Cementing program"),
            ("well_control", "Well control and HSE"),
            ("risks", "Risk register summary"),
            ("time_and_cost", "Time and cost estimate"),
            ("logistics", "Logistics and contingencies"),
        ],
    },
}

PROCEDURE_TEMPLATES: dict[str, dict[str, Any]] = {
    "standard_operational_procedure": {
        "description": (
            "Standard operational procedure skeleton: scope, roles, preconditions, ordered "
            "steps with hold points, acceptance criteria, contingency and records. Instruction "
            "and safety text must come from a controlled source."
        ),
        "steps": [
            {"title": "Scope and applicability", "hold_point": False},
            {"title": "Roles and responsibilities", "hold_point": False},
            {"title": "Preconditions and permits", "hold_point": True},
            {"title": "Equipment and materials", "hold_point": False},
            {"title": "Execution steps", "hold_point": True},
            {"title": "Acceptance criteria and verification", "hold_point": True},
            {"title": "Contingency and stop-work", "hold_point": True},
            {"title": "Records and close-out", "hold_point": False},
        ],
    },
}


#: Controlled, versioned operational procedure families (structure only - step titles and
#: hold points; instruction text and parameters are NEVER supplied, they come from a
#: controlled source or an explicit owner decision). Used by generate-from-Program to map
#: populated Program sections onto meaningful procedure skeletons instead of one generic
#: placeholder per section.
PROCEDURE_FAMILIES: dict[str, dict[str, Any]] = {
    "rig_up_rig_down": {
        "version": 1,
        "description": "Rig-up / rig-down operations.",
        "steps": [
            {"title": "Pre-job safety meeting and permits", "hold_point": True},
            {"title": "Equipment inspection and certification check", "hold_point": True},
            {"title": "Rig-up sequence execution", "hold_point": False},
            {"title": "Pressure test of surface equipment", "hold_point": True},
            {"title": "Rig-down sequence and laydown", "hold_point": False},
            {"title": "Close-out records", "hold_point": False},
        ],
    },
    "spud_surface_hole": {
        "version": 1,
        "description": "Spud and surface-hole drilling.",
        "steps": [
            {"title": "Pre-spud verification (well control equipment, mud)", "hold_point": True},
            {"title": "Spud and drill surface hole", "hold_point": False},
            {"title": "Survey and hole-direction check", "hold_point": False},
            {"title": "Run and cement surface casing", "hold_point": True},
            {"title": "Pressure test and BOP function test", "hold_point": True},
        ],
    },
    "intermediate_production_drilling": {
        "version": 1,
        "description": "Intermediate / production-hole drilling.",
        "steps": [
            {"title": "Drill-out and shoe track verification", "hold_point": True},
            {"title": "Drill ahead per section plan", "hold_point": False},
            {"title": "Connection and directional survey", "hold_point": False},
            {"title": "Mud property monitoring", "hold_point": False},
            {"title": "Section TD criteria and trip decision", "hold_point": True},
        ],
    },
    "bha_run_pull": {
        "version": 1,
        "description": "BHA running and pulling.",
        "steps": [
            {"title": "BHA tally and component inspection", "hold_point": True},
            {"title": "Make up BHA per assembly sheet", "hold_point": False},
            {"title": "Run in hole with strap/torque monitoring", "hold_point": False},
            {"title": "Pull out of hole and lay down BHA", "hold_point": False},
            {"title": "Post-run BHA inspection and report", "hold_point": True},
        ],
    },
    "bit_handling": {
        "version": 1,
        "description": "Bit handling and replacement.",
        "steps": [
            {"title": "Bit selection verification against program", "hold_point": True},
            {"title": "Bit make-up and break-out", "hold_point": False},
            {"title": "Dull grading and bit record update", "hold_point": True},
        ],
    },
    "directional_drilling": {
        "version": 1,
        "description": "Directional drilling operations.",
        "steps": [
            {"title": "Trajectory plan verification against program", "hold_point": True},
            {"title": "Slide/rotate execution per directional plan", "hold_point": False},
            {"title": "Survey acquisition and quality check", "hold_point": True},
            {"title": "Anti-collision check (if qualified method configured)", "hold_point": True},
        ],
    },
    "mud_preparation_treatment": {
        "version": 1,
        "description": "Mud preparation and treatment.",
        "steps": [
            {"title": "Mud program verification for the section", "hold_point": True},
            {"title": "Mix/condition mud to specification", "hold_point": False},
            {"title": "Mud property testing and treatment", "hold_point": False},
            {"title": "Volume and material balance update", "hold_point": False},
        ],
    },
    "survey_mwd": {
        "version": 1,
        "description": "Survey and MWD operations.",
        "steps": [
            {"title": "MWD tool preparation and surface test", "hold_point": True},
            {"title": "Survey acquisition per interval plan", "hold_point": False},
            {"title": "Station quality and validation checks", "hold_point": True},
            {"title": "Survey data handover and record", "hold_point": False},
        ],
    },
    "casing_running": {
        "version": 1,
        "description": "Casing running.",
        "steps": [
            {"title": "Casing tally, drift and inspection", "hold_point": True},
            {"title": "Run casing per running procedure", "hold_point": False},
            {"title": "Circulate and condition mud", "hold_point": True},
            {"title": "Land casing and set slips", "hold_point": True},
        ],
    },
    "cementing": {
        "version": 1,
        "description": "Cementing operations.",
        "steps": [
            {"title": "Cementing plan verification (volumes, rates)", "hold_point": True},
            {"title": "Mix and pump lead/tail slurry per schedule", "hold_point": False},
            {"title": "Displace and bump plug", "hold_point": True},
            {"title": "Wait on cement and pressure test", "hold_point": True},
            {"title": "Cement job record and TOC verification", "hold_point": False},
        ],
    },
    "wiper_trip_hole_cleaning": {
        "version": 1,
        "description": "Wiper trips and hole cleaning.",
        "steps": [
            {"title": "Hole-cleaning plan verification", "hold_point": True},
            {"title": "Wiper trip / circulation per plan", "hold_point": False},
            {"title": "Monitor returns and parameters", "hold_point": False},
        ],
    },
    "lost_circulation_response": {
        "version": 1,
        "description": "Lost circulation response (structure only - response actions from controlled source).",
        "steps": [
            {"title": "Recognize and record losses", "hold_point": True},
            {"title": "Apply controlled-source response actions", "hold_point": True},
            {"title": "Monitor and document recovery", "hold_point": False},
        ],
    },
    "well_control_response": {
        "version": 1,
        "description": "Well control response (structure only - NO operating instructions are generated).",
        "steps": [
            {"title": "Kick detection and shut-in per approved procedure", "hold_point": True},
            {"title": "Record shut-in pressures", "hold_point": True},
            {"title": "Kill operation per approved method only", "hold_point": True},
            {"title": "Post-kill verification and report", "hold_point": True},
        ],
    },
    "tripping": {
        "version": 1,
        "description": "Tripping operations.",
        "steps": [
            {"title": "Trip plan and hole-condition check", "hold_point": True},
            {"title": "Trip out / trip in per plan", "hold_point": False},
            {"title": "Monitor fill/swab and returns", "hold_point": False},
        ],
    },
    "fishing_stuck_pipe": {
        "version": 1,
        "description": "Fishing and stuck-pipe operations (structure only).",
        "steps": [
            {"title": "Assess stuck/fish situation and well control status", "hold_point": True},
            {"title": "Select fishing tool per controlled source", "hold_point": True},
            {"title": "Fishing operation and monitoring", "hold_point": False},
            {"title": "Recovery verification and report", "hold_point": True},
        ],
    },
    "completion_handover": {
        "version": 1,
        "description": "Completion-interface and handover activities.",
        "steps": [
            {"title": "Verify completion interface requirements", "hold_point": True},
            {"title": "Execute handover checklist", "hold_point": False},
            {"title": "Transfer records and outstanding actions", "hold_point": True},
        ],
    },
}

#: Every canonical section in the professional Program template has an explicit
#: downstream disposition. A Procedure family is used only for operational subject matter;
#: design-basis/document-control sections remain cited context and cost/schedule sections are
#: deliberately not turned into operating instructions. This is a mapping contract, not a claim
#: that the associated engineering method is qualified.
PROGRAM_SECTION_PROCEDURE_DISPOSITION: dict[str, dict[str, str]] = {
    "a_cover": {
        "disposition": "SOURCE_REFERENCES",
        "reason": "Document identity and revision context.",
    },
    "b_design_basis": {
        "disposition": "SOURCE_REFERENCES",
        "reason": "Controlled design-basis references inform review, not operating steps.",
    },
    "c_well_profile": {
        "disposition": "SOURCE_REFERENCES",
        "reason": "Well profile and prognosis remain design context until a controlled operational target is linked.",
    },
    "d_hole_casing": {
        "disposition": "PROCEDURE_FAMILY",
        "family": "casing_running",
        "reason": "Casing-running workflow; design values must be explicitly linked.",
    },
    "e_mud": {
        "disposition": "PROCEDURE_FAMILY",
        "family": "mud_preparation_treatment",
        "reason": "Mud preparation and treatment workflow; targets must be explicitly linked.",
    },
    "f_bit_bha": {
        "disposition": "PROCEDURE_FAMILY",
        "family": "bha_run_pull",
        "reason": "BHA assembly/run/pull workflow; bit handling remains a separately authored procedure.",
    },
    "g_hydraulics": {
        "disposition": "SOURCE_REFERENCES",
        "reason": "Hydraulics content is retained as source context; no hydraulics calculation or operating envelope is currently generated.",
    },
    "h_survey": {
        "disposition": "PROCEDURE_FAMILY",
        "family": "survey_mwd",
        "reason": "Survey acquisition and handover workflow; trajectory remains NOT_QUALIFIED for field design.",
    },
    "i_cementing": {
        "disposition": "PROCEDURE_FAMILY",
        "family": "cementing",
        "reason": "Cementing execution workflow; no cement-volume design is inferred.",
    },
    "j_well_control": {
        "disposition": "PROCEDURE_FAMILY",
        "family": "well_control_response",
        "reason": "Reference-only emergency workflow; no kill instructions are generated.",
    },
    "k_hse": {
        "disposition": "SOURCE_REFERENCES",
        "reason": "HSE controls and source references inform review; no risk score or barrier status is inferred.",
    },
    "l_risks": {
        "disposition": "SOURCE_REFERENCES",
        "reason": "Risk/contingency sources are cited; response actions require controlled source and human selection.",
    },
    "m_time_cost": {
        "disposition": "NON_OPERATIONAL",
        "reason": "Schedule and cost estimates are planning information, not procedure steps.",
    },
    "n_logistics": {
        "disposition": "SOURCE_REFERENCES",
        "reason": "Logistics and contingency references are preserved for human review; no response action is inferred.",
    },
    "o_ddr": {
        "disposition": "SOURCE_REFERENCES",
        "reason": "DDR reporting requirements are retained as source context, not converted into drilling instructions.",
    },
    "p_roles": {
        "disposition": "SOURCE_REFERENCES",
        "reason": "Role/communication content is retained; no step responsibility is assigned without explicit author input.",
    },
    "q_records": {
        "disposition": "PROCEDURE_FAMILY",
        "family": "completion_handover",
        "reason": "Records, closeout, and handover workflow.",
    },
}

PROGRAM_SECTION_TO_PROCEDURE_FAMILY: dict[str, str] = {
    key: item["family"]
    for key, item in PROGRAM_SECTION_PROCEDURE_DISPOSITION.items()
    if item["disposition"] == "PROCEDURE_FAMILY"
}


#: Versioned template families. Each family holds immutable version records; the highest
#: version with status CURRENT is the default. Superseded versions stay readable and are
#: never mutated or deleted - creating from one marks the record provenance explicitly.
TEMPLATE_FAMILIES: dict[str, dict[str, Any]] = {
    "drilling_program": {
        "family": "drilling_program",
        "description": "Drilling program structure families (vertical-well skeleton).",
        "versions": [
            {
                "version": 1,
                "status": "SUPERSEDED",
                "template": "standard_drilling_program",
                "note": "Original 12-section skeleton; superseded by v2 which adds DDR reconciliation.",
            },
            {
                "version": 2,
                "status": "CURRENT",
                "template": "standard_drilling_program_v2",
                "note": "Adds a daily-drilling-report reconciliation section.",
            },
        ],
    },
    "operational_procedure": {
        "family": "operational_procedure",
        "description": "Operational procedure structure families.",
        "versions": [
            {
                "version": 1,
                "status": "CURRENT",
                "template": "standard_operational_procedure",
                "note": "8-step skeleton with hold points.",
            },
        ],
    },
    "professional_drilling_program": {
        "family": "professional_drilling_program",
        "description": (
            "Professional 17-section (A-Q) drilling program structure. Structure only; "
            "no engineering values are supplied by the template."
        ),
        "versions": [
            {
                "version": 1,
                "status": "CURRENT",
                "template": "professional_drilling_program_17",
                "note": "First release of the 17-section A-Q professional program skeleton.",
            },
        ],
    },
}

#: Professional 17-section (A-R) program skeleton (structure only, no engineering values).
PROGRAM_TEMPLATES["professional_drilling_program_17"] = {
    "description": (
        "Professional drilling program skeleton with 17 lettered sections A-Q. Structure "
        "only; every engineering value must be entered from a controlled source or an "
        "explicit owner decision, per section."
    ),
    "sections": [
        ("a_cover", "A - Cover and document control"),
        ("b_design_basis", "B - Design basis and references"),
        ("c_well_profile", "C - Well profile and prognosis"),
        ("d_hole_casing", "D - Hole and casing program"),
        ("e_mud", "E - Mud program"),
        ("f_bit_bha", "F - Bit and BHA selection"),
        ("g_hydraulics", "G - Hydraulics plan (structure only; values owner-gated)"),
        ("h_survey", "H - Survey program"),
        ("i_cementing", "I - Cementing program"),
        ("j_well_control", "J - Well control"),
        ("k_hse", "K - HSE plan"),
        ("l_risks", "L - Risk register"),
        ("m_time_cost", "M - Time and cost estimate"),
        ("n_logistics", "N - Logistics and contingencies"),
        ("o_ddr", "O - DDR reconciliation and reporting"),
        ("p_roles", "P - Roles, responsibilities and communications"),
        ("q_records", "Q - Records, closeout, revision history and approvals"),
    ],
}

#: Families that belong to each normalized record kind.
_FAMILIES_BY_KIND: dict[str, tuple[str, ...]] = {
    "program": ("drilling_program", "professional_drilling_program"),
    "procedure": ("operational_procedure",),
}


def _families_for_kind(singular: str) -> dict[str, Any]:
    return {name: TEMPLATE_FAMILIES[name] for name in _FAMILIES_BY_KIND[singular]}


#: v2 program template body (structure only).
PROGRAM_TEMPLATES["standard_drilling_program_v2"] = {
    "description": (
        "Standard vertical-well drilling program skeleton, v2: adds a DDR reconciliation "
        "section. Structure only; no engineering values are supplied."
    ),
    "sections": PROGRAM_TEMPLATES["standard_drilling_program"]["sections"]
    + [("ddr_reconciliation", "Daily drilling report reconciliation")],
}


def list_template_families(kind: str | None = None) -> dict[str, Any]:
    """List template families with their immutable version history."""
    families = TEMPLATE_FAMILIES
    if kind is not None:
        families = _families_for_kind(normalize_kind(kind))
    out: dict[str, Any] = {}
    for name, fam in families.items():
        current = max(
            (v["version"] for v in fam["versions"] if v["status"] == "CURRENT"), default=None
        )
        out[name] = {
            "family": name,
            "description": fam["description"],
            "current_version": current,
            "versions": [
                {
                    "version": v["version"],
                    "status": v["status"],
                    "template": v["template"],
                    "note": v["note"],
                    "immutable": True,
                }
                for v in fam["versions"]
            ],
        }
    return out


def resolve_template_version(family: str, version: int | None = None) -> dict[str, Any]:
    """Resolve one immutable template version; default is the CURRENT version.

    Resolving a SUPERSEDED version is allowed (old documents stay creatable/readable) but
    the result is flagged ``superseded=True`` so callers can mark provenance honestly.
    """
    if family not in TEMPLATE_FAMILIES:
        raise ValidationError("unknown template family", available=sorted(TEMPLATE_FAMILIES))
    versions = TEMPLATE_FAMILIES[family]["versions"]
    if version is None:
        current = [v for v in versions if v["status"] == "CURRENT"]
        if not current:
            raise ValidationError(f"template family {family!r} has no CURRENT version")
        chosen = max(current, key=lambda v: v["version"])
    else:
        matches = [v for v in versions if v["version"] == int(version)]
        if not matches:
            raise ValidationError(
                f"template family {family!r} has no version {version}",
                available=sorted(v["version"] for v in versions),
            )
        chosen = matches[0]
    return {**chosen, "superseded": chosen["status"] != "CURRENT", "immutable": True}


_KIND_ALIASES = {
    "program": "program",
    "programs": "program",
    "procedure": "procedure",
    "procedures": "procedure",
}


def normalize_kind(kind: Any) -> str:
    """Strictly normalize a record kind; unknown values are rejected, never defaulted."""
    if not isinstance(kind, str):
        raise ValidationError("kind must be a string", got=repr(kind))
    normalized = _KIND_ALIASES.get(kind.strip().lower())
    if normalized is None:
        raise ValidationError(
            "kind must be one of 'program', 'programs', 'procedure', 'procedures'",
            got=repr(kind),
            allowed=sorted(_KIND_ALIASES),
        )
    return normalized


def template_definition_hash(spec: dict[str, Any]) -> str:
    """Stable content hash of an immutable template definition."""
    import hashlib
    import json

    return hashlib.sha256(
        json.dumps(spec, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
    ).hexdigest()


def resolve_template_for_create(
    kind: str, template_name: str, template_version: int | None = None
) -> dict[str, Any]:
    """Resolve and cross-check family/version/template for creation.

    The resolved family version must map to exactly the selected template name; arbitrary
    mismatched combinations are refused. Returns the version record plus the definition
    hash for provenance.
    """
    singular = normalize_kind(kind)
    catalog = PROGRAM_TEMPLATES if singular == "program" else PROCEDURE_TEMPLATES
    if template_name not in catalog:
        raise ValidationError(
            f"unknown {singular} template", available=sorted(catalog), got=template_name
        )
    families = _families_for_kind(singular)
    family = next(
        (
            name
            for name, fam in families.items()
            if any(v["template"] == template_name for v in fam["versions"])
        ),
        None,
    )
    if template_version is None:
        # An explicit template name selects the version that actually contains it; when the
        # name is the CURRENT template this is the current version, and when it is a
        # superseded name it is that superseded version (explicit selection only).
        matches = [v for v in families[family]["versions"] if v["template"] == template_name]
        if family is None or not matches:
            raise ValidationError(
                "template name does not belong to any version of this family",
                requested_template=template_name,
            )
        version = max(matches, key=lambda v: v["version"])
        if version["status"] != "CURRENT" and any(
            v["status"] == "CURRENT" and v["template"] == template_name
            for v in families[family]["versions"]
        ):
            version = next(
                v
                for v in families[family]["versions"]
                if v["template"] == template_name and v["status"] == "CURRENT"
            )
    else:
        version = resolve_template_version(family, template_version)
        if version["template"] != template_name:
            raise ValidationError(
                "template name does not belong to the resolved family version",
                family=family,
                version=version["version"],
                resolved_template=version["template"],
                requested_template=template_name,
            )
    spec = (PROGRAM_TEMPLATES if singular == "program" else PROCEDURE_TEMPLATES)[template_name]
    return {
        **version,
        "family": family,
        "definition_hash": template_definition_hash(spec),
        "spec": spec,
    }


def list_templates(kind: str) -> dict[str, Any]:
    kind = normalize_kind(kind)
    if kind == "program":
        return {
            name: {
                "sections": [s[1] for s in spec["sections"]],
                **{k: v for k, v in spec.items() if k != "sections"},
            }
            for name, spec in PROGRAM_TEMPLATES.items()
        }
    return dict(PROCEDURE_TEMPLATES)


def create_from_template(
    service: Any,
    kind: str,
    template_name: str,
    *,
    content: dict[str, Any],
    template_version: int | None = None,
) -> Any:
    """Create a DRAFT record populated only with the template's structure.

    ``content`` supplies the operator-entered identity fields (title, code, well, author).
    No template field is ever written as engineering content: sections are created with
    ``completion_state=OWNER_DECISION_REQUIRED`` and empty content, steps with empty
    instructions and no acceptance criteria.
    """
    singular = normalize_kind(kind)
    resolved = resolve_template_for_create(singular, template_name, template_version)
    spec = resolved["spec"]
    family = resolved["family"]
    author_key = "author" if singular == "program" else "created_by"
    title = content.get("title")
    author = content.get(author_key)
    if not isinstance(title, str) or not title.strip():
        raise ValidationError("template create requires a non-empty title")
    if not isinstance(author, str) or not author.strip():
        raise ValidationError(f"template create requires non-empty {author_key!r} attribution")

    provenance = [
        {
            "template": template_name,
            "template_family": family,
            "template_version": resolved["version"],
            "template_status": resolved["status"],
            "template_definition_hash": resolved["definition_hash"],
            "kind": "structure_only",
        }
    ]
    if singular == "program":
        record = service.repository.create_program(
            title=title.strip(),
            code=str(content.get("code") or ""),
            summary=str(content.get("summary") or ""),
            well_id=content.get("well_id"),
            field_id=content.get("field_id"),
            project_id=content.get("project_id"),
            author=author,
            created_by=author,
            origin="TEMPLATE",
            provenance=provenance,
        )
        token = service._token(record)
        for sequence, (_key, section_title) in enumerate(spec["sections"], start=1):
            service.add_program_section(
                record.id,
                expected_updated_at=token,
                sequence=sequence,
                section_key=_key,
                title=section_title,
                content="",
                completion_state="OWNER_DECISION_REQUIRED",
                origin="TEMPLATE",
                provenance=[{"template": template_name, "section_key": _key}],
            )
            token = service._token(record)
    else:
        record = service.repository.create_procedure(
            title=title.strip(),
            code=str(content.get("code") or ""),
            procedure_type=str(content.get("procedure_type") or "general"),
            description=str(content.get("description") or ""),
            well_id=content.get("well_id"),
            field_id=content.get("field_id"),
            project_id=content.get("project_id"),
            source_reference=content.get("source_reference"),
            created_by=author,
            origin="TEMPLATE",
            provenance=provenance,
        )
        token = service._token(record)
        for sequence, step_spec in enumerate(spec["steps"], start=1):
            service.add_procedure_step(
                record.id,
                expected_updated_at=token,
                sequence=sequence,
                title=step_spec["title"],
                instructions=STEP_PLACEHOLDER,
                hold_point=bool(step_spec.get("hold_point", False)),
                provenance=[{"template": template_name, "step": step_spec["title"]}],
            )
            token = service._token(record)
    service.session.flush()
    return record
