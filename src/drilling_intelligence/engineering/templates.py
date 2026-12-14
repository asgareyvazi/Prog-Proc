"""Controlled authoring templates for Programs and Procedures.

A template only supplies *structure*: the ordered list of sections (Program) or the step
skeleton (Procedure) with empty content and an explicit ``OWNER_DECISION_REQUIRED`` /
``MISSING`` completion state. It never supplies engineering values, units, depths, mud
weights, durations, costs or safety wording - those must come from a controlled source or an
owner decision, entered per section/step by the author. Creating from a template therefore
produces a DRAFT with no inferred engineering content.
"""

from __future__ import annotations

import json
from copy import deepcopy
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
        "description": (
            "Operational procedure structure families. v2 adds explicit source requirements, "
            "approval blocks and export layout metadata without adding operating content."
        ),
        "versions": [
            {
                "version": 1,
                "status": "SUPERSEDED",
                "template": "standard_operational_procedure",
                "note": "Original 8-step skeleton with hold points; immutable.",
            },
            {
                "version": 2,
                "status": "CURRENT",
                "template": "standard_operational_procedure_v2",
                "note": (
                    "Professional 8-step skeleton with placeholders, source requirements, "
                    "approval blocks and export layout metadata."
                ),
            },
        ],
    },
    "professional_drilling_program": {
        "family": "professional_drilling_program",
        "description": (
            "Professional 17-section (A-Q) drilling program structure. Structure only; "
            "no engineering values are supplied by the template. v2 adds explicit "
            "source requirements, approval blocks and export layout metadata."
        ),
        "versions": [
            {
                "version": 1,
                "status": "SUPERSEDED",
                "template": "professional_drilling_program_17",
                "note": "First release of the 17-section A-Q professional program skeleton; immutable.",
            },
            {
                "version": 2,
                "status": "CURRENT",
                "template": "professional_drilling_program_17_v2",
                "note": (
                    "A-Q skeleton plus per-section placeholders, controlled-source "
                    "requirements, approval blocks and DOCX/PDF layout metadata."
                ),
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

#: B-005 / PR #9 bounded slice: professional template metadata. These are *requirements*
#: and layout instructions, never engineering values, operating instructions, units,
#: depths, durations, costs or safety wording. Actor strings remain unauthenticated.
PROFESSIONAL_PLACEHOLDER_POLICY = (
    "Every populated field must be entered by an author from a controlled source or an "
    "explicit owner decision. PLACEHOLDER / AUTHOR INPUT REQUIRED text is structure, not "
    "approved content, and must be replaced before review submission."
)

PROFESSIONAL_SOURCE_REQUIREMENTS: list[str] = [
    "CONTROLLED SOURCE REQUIRED: a locator-backed source or explicit owner decision for "
    "every populated engineering value, instruction, role, limit and acceptance criterion.",
    "NO INFERRED VALUES: the template supplies no depths, units, mud properties, durations, "
    "costs, pressures, volumes, safety wording or operating limits.",
    "ATTRIBUTION IS NOT AUTHENTICATION: prepared/checked/approved actor strings are "
    "declarations; approval authority and segregation remain owner-gated.",
]

PROFESSIONAL_APPROVAL_BLOCKS: list[dict[str, str]] = [
    {
        "role": "Prepared by",
        "requirement": "AUTHOR INPUT REQUIRED: recorded author attribution (not authentication).",
    },
    {
        "role": "Checked by",
        "requirement": "OWNER DECISION REQUIRED: independent reviewer policy and identity.",
    },
    {
        "role": "Approved by",
        "requirement": "OWNER DECISION REQUIRED: approval authority, reason and exact revision.",
    },
]

PROFESSIONAL_PROGRAM_EXPORT_LAYOUT: dict[str, Any] = {
    "cover_page": (
        "REQUIRED: controlled title, code, revision, lifecycle status, well/field identity "
        "and DRAFT watermark until approved; author input only."
    ),
    "revision_table": "REQUIRED: revision, date, author, reviewer and decision reason; author input only.",
    "approval_table": "REQUIRED: prepared/checked/approved blocks; no name or signature inferred.",
    "source_register": "REQUIRED: controlled source per populated section; no inferred citations.",
    "table_of_contents": "REQUIRED: lettered sections A-Q with explicit placeholder state.",
    "section_page_breaks": "A, D, J and Q start a new page in DOCX/PDF when available.",
    "appendices": "Source register, revision history, approval blocks and outstanding owner decisions.",
    "draft_watermark_until_approved": True,
    "no_inferred_engineering_values": True,
}

PROFESSIONAL_PROCEDURE_EXPORT_LAYOUT: dict[str, Any] = {
    "cover_page": (
        "REQUIRED: controlled title, code, revision, linked exact Program revision, status "
        "and DRAFT watermark until approved; author input only."
    ),
    "revision_table": "REQUIRED: revision, date, author, reviewer and decision reason; author input only.",
    "approval_table": "REQUIRED: prepared/checked/approved blocks; no name or signature inferred.",
    "source_register": "REQUIRED: controlled source per step and per transferred Program value.",
    "hold_point_marker": "REQUIRED: explicit hold-point column in step table; no hold point inferred.",
    "step_table": "Sequence, title, responsible role, instructions, acceptance, records, source.",
    "draft_watermark_until_approved": True,
    "no_inferred_operating_instructions": True,
}

PROFESSIONAL_PROGRAM_SECTION_REQUIREMENTS: dict[str, dict[str, Any]] = {
    "a_cover": {
        "placeholder": (
            "AUTHOR INPUT REQUIRED: document title, controlled code, revision, well/field "
            "identity, author and reviewer attribution."
        ),
        "source_requirements": [
            "CONTROLLED SOURCE REQUIRED: document-control register or owner-approved numbering policy.",
            "CONTROLLED SOURCE REQUIRED: well/field identity and revision history.",
        ],
        "approval_required": True,
    },
    "b_design_basis": {
        "placeholder": "AUTHOR INPUT REQUIRED: design-basis statement and controlled references.",
        "source_requirements": [
            "CONTROLLED SOURCE REQUIRED: owner-approved design basis and reference versions.",
            "CONTROLLED SOURCE REQUIRED: regulatory/company standard identifiers, if applicable.",
        ],
        "approval_required": True,
    },
    "c_well_profile": {
        "placeholder": "AUTHOR INPUT REQUIRED: well profile, prognosis and explicit units.",
        "source_requirements": [
            "CONTROLLED SOURCE REQUIRED: surveyed/approved well geometry and datum policy.",
            "CONTROLLED SOURCE REQUIRED: prognosis basis; no trajectory uncertainty inferred.",
        ],
        "approval_required": True,
    },
    "d_hole_casing": {
        "placeholder": "AUTHOR INPUT REQUIRED: hole and casing schedule with explicit units and sources.",
        "source_requirements": [
            "CONTROLLED SOURCE REQUIRED: casing design basis and setting-depth decision.",
            "CONTROLLED SOURCE REQUIRED: hole-size and casing-grade records.",
        ],
        "approval_required": True,
    },
    "e_mud": {
        "placeholder": "AUTHOR INPUT REQUIRED: mud program targets, ranges, units and sources.",
        "source_requirements": [
            "CONTROLLED SOURCE REQUIRED: approved mud program or laboratory basis.",
            "CONTROLLED SOURCE REQUIRED: pressure-window and environmental constraints.",
        ],
        "approval_required": True,
    },
    "f_bit_bha": {
        "placeholder": "AUTHOR INPUT REQUIRED: bit and BHA selection with exact component references.",
        "source_requirements": [
            "CONTROLLED SOURCE REQUIRED: BHA tally and component inspection records.",
            "CONTROLLED SOURCE REQUIRED: bit selection basis and offset records.",
        ],
        "approval_required": True,
    },
    "g_hydraulics": {
        "placeholder": (
            "AUTHOR INPUT REQUIRED: hydraulics plan and limits; calculation method remains "
            "OWNER-GATED / NOT QUALIFIED until separately approved."
        ),
        "source_requirements": [
            "CONTROLLED SOURCE REQUIRED: owner-approved hydraulics method and reference vectors.",
            "CONTROLLED SOURCE REQUIRED: pump, fluid and geometry inputs; no value inferred.",
        ],
        "approval_required": True,
    },
    "h_survey": {
        "placeholder": "AUTHOR INPUT REQUIRED: survey program, intervals and quality requirements.",
        "source_requirements": [
            "CONTROLLED SOURCE REQUIRED: survey plan and tool/error-model policy.",
            "CONTROLLED SOURCE REQUIRED: coordinate/north/datum policy; anti-collision NOT IMPLEMENTED.",
        ],
        "approval_required": True,
    },
    "i_cementing": {
        "placeholder": "AUTHOR INPUT REQUIRED: cementing program, volumes, rates and acceptance basis.",
        "source_requirements": [
            "CONTROLLED SOURCE REQUIRED: owner-approved cement-volume method and inputs.",
            "CONTROLLED SOURCE REQUIRED: slurry, spacer and displacement records.",
        ],
        "approval_required": True,
    },
    "j_well_control": {
        "placeholder": (
            "AUTHOR INPUT REQUIRED: well-control references and barriers; NO kill-sheet or "
            "operating instruction is generated by the template."
        ),
        "source_requirements": [
            "CONTROLLED SOURCE REQUIRED: approved well-control procedure and equipment test records.",
            "CONTROLLED SOURCE REQUIRED: pressure/limit basis; no kill method inferred.",
        ],
        "approval_required": True,
    },
    "k_hse": {
        "placeholder": "AUTHOR INPUT REQUIRED: HSE controls, permits and explicit source references.",
        "source_requirements": [
            "CONTROLLED SOURCE REQUIRED: HSE plan, permits and barrier references.",
            "CONTROLLED SOURCE REQUIRED: risk matrix policy remains OWNER-GATED.",
        ],
        "approval_required": True,
    },
    "l_risks": {
        "placeholder": "AUTHOR INPUT REQUIRED: risk register entries and controlled response references.",
        "source_requirements": [
            "CONTROLLED SOURCE REQUIRED: risk register and owner-approved scoring policy.",
            "CONTROLLED SOURCE REQUIRED: contingency references; no response action inferred.",
        ],
        "approval_required": True,
    },
    "m_time_cost": {
        "placeholder": "AUTHOR INPUT REQUIRED: time and cost estimate with explicit basis and currency.",
        "source_requirements": [
            "CONTROLLED SOURCE REQUIRED: AFE/cost basis and owner-approved financial policy.",
            "CONTROLLED SOURCE REQUIRED: schedule basis; no duration inferred.",
        ],
        "approval_required": True,
    },
    "n_logistics": {
        "placeholder": "AUTHOR INPUT REQUIRED: logistics, contingencies and responsible parties.",
        "source_requirements": [
            "CONTROLLED SOURCE REQUIRED: logistics plan and contingency references.",
            "CONTROLLED SOURCE REQUIRED: supplier/equipment readiness records.",
        ],
        "approval_required": True,
    },
    "o_ddr": {
        "placeholder": "AUTHOR INPUT REQUIRED: DDR reconciliation and reporting requirements.",
        "source_requirements": [
            "CONTROLLED SOURCE REQUIRED: DDR reporting standard and reconciliation policy.",
            "CONTROLLED SOURCE REQUIRED: plan-vs-actual basis; no automatic reconciliation inferred.",
        ],
        "approval_required": True,
    },
    "p_roles": {
        "placeholder": "AUTHOR INPUT REQUIRED: roles, responsibilities and communications matrix.",
        "source_requirements": [
            "CONTROLLED SOURCE REQUIRED: owner-approved responsibility matrix.",
            "CONTROLLED SOURCE REQUIRED: communication protocol; no role assigned by template.",
        ],
        "approval_required": True,
    },
    "q_records": {
        "placeholder": (
            "AUTHOR INPUT REQUIRED: records, closeout, revision history and approval blocks."
        ),
        "source_requirements": [
            "CONTROLLED SOURCE REQUIRED: record-retention and closeout policy.",
            "CONTROLLED SOURCE REQUIRED: revision history and approval authority policy.",
        ],
        "approval_required": True,
    },
}

PROFESSIONAL_PROCEDURE_STEP_REQUIREMENTS: list[dict[str, Any]] = [
    {
        "title": "Scope and applicability",
        "hold_point": False,
        "instructions_placeholder": (
            "PLACEHOLDER - AUTHOR INPUT REQUIRED: controlled scope, applicability and limits."
        ),
        "source_requirements": [
            "CONTROLLED SOURCE REQUIRED: approved scope statement and linked Program revision."
        ],
        "records_required": "AUTHOR INPUT REQUIRED: scope approval record.",
    },
    {
        "title": "Roles and responsibilities",
        "hold_point": False,
        "instructions_placeholder": (
            "PLACEHOLDER - AUTHOR INPUT REQUIRED: named roles and responsibilities from an "
            "owner-approved matrix; actor strings are not authentication."
        ),
        "source_requirements": [
            "CONTROLLED SOURCE REQUIRED: owner-approved responsibility matrix."
        ],
        "records_required": "AUTHOR INPUT REQUIRED: role assignment record.",
    },
    {
        "title": "Preconditions and permits",
        "hold_point": True,
        "instructions_placeholder": (
            "PLACEHOLDER - AUTHOR INPUT REQUIRED: preconditions, permits and verification "
            "evidence from controlled sources."
        ),
        "source_requirements": [
            "CONTROLLED SOURCE REQUIRED: permit-to-work and precondition checklist.",
            "CONTROLLED SOURCE REQUIRED: equipment/test status records.",
        ],
        "records_required": "AUTHOR INPUT REQUIRED: permit and precondition verification record.",
    },
    {
        "title": "Equipment and materials",
        "hold_point": False,
        "instructions_placeholder": (
            "PLACEHOLDER - AUTHOR INPUT REQUIRED: equipment, materials and inspection status "
            "from controlled records; no value inferred."
        ),
        "source_requirements": [
            "CONTROLLED SOURCE REQUIRED: equipment list, certification and inspection records."
        ],
        "records_required": "AUTHOR INPUT REQUIRED: equipment readiness record.",
    },
    {
        "title": "Execution steps",
        "hold_point": True,
        "instructions_placeholder": (
            "PLACEHOLDER - AUTHOR INPUT REQUIRED: controlled source-backed operating "
            "instructions; NO instruction is generated by the template."
        ),
        "source_requirements": [
            "CONTROLLED SOURCE REQUIRED: approved operating procedure or owner decision.",
            "CONTROLLED SOURCE REQUIRED: parameter/limit basis; no engineering value inferred.",
        ],
        "records_required": "AUTHOR INPUT REQUIRED: execution and hold-point sign-off record.",
    },
    {
        "title": "Acceptance criteria and verification",
        "hold_point": True,
        "instructions_placeholder": (
            "PLACEHOLDER - AUTHOR INPUT REQUIRED: acceptance criteria, limits and verification "
            "method from controlled sources."
        ),
        "source_requirements": [
            "CONTROLLED SOURCE REQUIRED: owner-approved acceptance limits and test method."
        ],
        "records_required": "AUTHOR INPUT REQUIRED: verification record and reviewer attribution.",
    },
    {
        "title": "Contingency and stop-work",
        "hold_point": True,
        "instructions_placeholder": (
            "PLACEHOLDER - AUTHOR INPUT REQUIRED: contingency and stop-work references from "
            "controlled sources; no response action inferred."
        ),
        "source_requirements": [
            "CONTROLLED SOURCE REQUIRED: approved contingency plan and stop-work authority."
        ],
        "records_required": "AUTHOR INPUT REQUIRED: contingency activation record.",
    },
    {
        "title": "Records and close-out",
        "hold_point": False,
        "instructions_placeholder": (
            "PLACEHOLDER - AUTHOR INPUT REQUIRED: close-out, record retention and handover "
            "requirements from controlled sources."
        ),
        "source_requirements": [
            "CONTROLLED SOURCE REQUIRED: record-retention and handover policy."
        ],
        "records_required": "AUTHOR INPUT REQUIRED: close-out and handover record.",
    },
]

#: B-005 v2: same immutable A-Q structure, enriched with explicit placeholders, source
#: requirements, approval blocks and export layout metadata. Section content remains empty.
PROGRAM_TEMPLATES["professional_drilling_program_17_v2"] = {
    "metadata_version": 2,
    "description": (
        "Professional drilling program skeleton, v2: 17 lettered sections A-Q with "
        "per-section placeholders, controlled-source requirements, approval blocks and "
        "export layout metadata. Structure only; no engineering values are supplied."
    ),
    "sections": list(PROGRAM_TEMPLATES["professional_drilling_program_17"]["sections"]),
    "section_metadata": deepcopy(PROFESSIONAL_PROGRAM_SECTION_REQUIREMENTS),
    "placeholder_policy": PROFESSIONAL_PLACEHOLDER_POLICY,
    "source_requirements": deepcopy(PROFESSIONAL_SOURCE_REQUIREMENTS),
    "approval_blocks": deepcopy(PROFESSIONAL_APPROVAL_BLOCKS),
    "export_layout": deepcopy(PROFESSIONAL_PROGRAM_EXPORT_LAYOUT),
}

#: B-005 v2: same 8-step operational skeleton with explicit required inputs and layout
#: metadata. Instructions remain placeholders; no operating content is generated.
PROCEDURE_TEMPLATES["standard_operational_procedure_v2"] = {
    "metadata_version": 2,
    "description": (
        "Standard operational procedure skeleton, v2: scope, roles, preconditions, ordered "
        "steps, hold points, acceptance, contingency and records with explicit source "
        "requirements, approval blocks and export layout metadata. Structure only."
    ),
    "steps": deepcopy(PROFESSIONAL_PROCEDURE_STEP_REQUIREMENTS),
    "placeholder_policy": PROFESSIONAL_PLACEHOLDER_POLICY,
    "source_requirements": deepcopy(PROFESSIONAL_SOURCE_REQUIREMENTS),
    "approval_blocks": deepcopy(PROFESSIONAL_APPROVAL_BLOCKS),
    "export_layout": deepcopy(PROFESSIONAL_PROCEDURE_EXPORT_LAYOUT),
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


def describe_template_version(family: str, version: int | None = None) -> dict[str, Any]:
    """Return a read-only description of one immutable template version.

    The returned ``spec`` is a deep copy: UI and CLI consumers may display it but cannot
    mutate the code-owned catalogue. ``metadata`` is a bounded projection of the B-005
    requirements (placeholders, source requirements, approval blocks, export layout).
    """
    resolved = resolve_template_version(family, version)
    template_name = str(resolved["template"])
    if template_name in PROGRAM_TEMPLATES:
        catalog = PROGRAM_TEMPLATES
    elif template_name in PROCEDURE_TEMPLATES:
        catalog = PROCEDURE_TEMPLATES
    else:
        raise ValidationError(
            "resolved template is missing from the catalogue",
            family=family,
            version=resolved["version"],
            template=template_name,
        )
    spec = deepcopy(catalog[template_name])
    section_metadata = spec.get("section_metadata", {})
    steps = spec.get("steps", [])
    metadata: dict[str, Any] = {
        "placeholder_policy": spec.get("placeholder_policy", ""),
        "source_requirements": deepcopy(spec.get("source_requirements", [])),
        "approval_blocks": deepcopy(spec.get("approval_blocks", [])),
        "export_layout": deepcopy(spec.get("export_layout", {})),
        "section_count": len(spec.get("sections", [])),
        "step_count": len(steps),
        "section_requirement_count": len(section_metadata),
        "step_requirement_count": sum(
            1 for step in steps if isinstance(step, dict) and step.get("source_requirements")
        ),
        "metadata_version": spec.get("metadata_version", 1),
    }
    return {
        **resolved,
        "family": family,
        "definition_hash": template_definition_hash(spec),
        "spec": spec,
        "metadata": metadata,
    }


def _format_metadata_value(value: Any, indent: str = "  ") -> list[str]:
    if isinstance(value, dict):
        return [
            f"{indent}- {key}: {json.dumps(item, ensure_ascii=False, sort_keys=True, default=str)}"
            for key, item in sorted(value.items())
        ]
    if isinstance(value, list):
        return [
            f"{indent}- {json.dumps(item, ensure_ascii=False, sort_keys=True, default=str) if isinstance(item, (dict, list)) else item}"
            for item in value
        ]
    return [f"{indent}{value}"]


def format_template_version_summary(family: str, version: int | None = None) -> str:
    """Plain-text, read-only summary for the Qt Template Library browser."""
    described = describe_template_version(family, version)
    spec = described["spec"]
    metadata = described["metadata"]
    lines = [
        f"Template: {described['template']}",
        f"Family: {described['family']} — v{described['version']} [{described['status']}]",
        f"Immutable: {described['immutable']}; superseded: {described['superseded']}",
        f"Definition SHA-256: {described['definition_hash']}",
        f"Metadata version: {metadata['metadata_version']}",
        "",
        f"Description: {spec.get('description', '(not recorded)')}",
        "",
        "Placeholder policy:",
        *_format_metadata_value(metadata["placeholder_policy"] or "(not recorded)"),
        "",
        "Source requirements:",
        *(
            _format_metadata_value(metadata["source_requirements"])
            if metadata["source_requirements"]
            else ["  - (not recorded for this version)"]
        ),
        "",
        "Approval blocks:",
        *(
            _format_metadata_value(metadata["approval_blocks"])
            if metadata["approval_blocks"]
            else ["  - (not recorded for this version)"]
        ),
        "",
        "Export layout:",
        *(
            _format_metadata_value(metadata["export_layout"])
            if metadata["export_layout"]
            else ["  - (not recorded for this version)"]
        ),
        "",
        f"Sections: {metadata['section_count']}; section requirements: "
        f"{metadata['section_requirement_count']}",
        f"Steps: {metadata['step_count']}; step requirements: {metadata['step_requirement_count']}",
    ]
    return "\n".join(lines)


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
    ``completion_state=OWNER_DECISION_REQUIRED`` and empty content, steps with placeholder
    instructions and no acceptance criteria. B-005 v2 templates additionally copy their
    *requirements* into section/step provenance; those requirements are not content.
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
        section_metadata = spec.get("section_metadata", {})
        for sequence, (_key, section_title) in enumerate(spec["sections"], start=1):
            section_provenance: dict[str, Any] = {
                "template": template_name,
                "section_key": _key,
            }
            requirements = section_metadata.get(_key)
            if requirements:
                section_provenance["template_requirements"] = deepcopy(requirements)
            service.add_program_section(
                record.id,
                expected_updated_at=token,
                sequence=sequence,
                section_key=_key,
                title=section_title,
                content="",
                completion_state="OWNER_DECISION_REQUIRED",
                origin="TEMPLATE",
                provenance=[section_provenance],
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
            instructions = str(step_spec.get("instructions_placeholder") or STEP_PLACEHOLDER)
            step_provenance: dict[str, Any] = {
                "template": template_name,
                "step": step_spec["title"],
            }
            if step_spec.get("source_requirements") or step_spec.get("records_required"):
                step_provenance["template_requirements"] = {
                    "placeholder": instructions,
                    "source_requirements": deepcopy(step_spec.get("source_requirements", [])),
                    "records_required": step_spec.get("records_required"),
                }
            service.add_procedure_step(
                record.id,
                expected_updated_at=token,
                sequence=sequence,
                title=step_spec["title"],
                instructions=instructions,
                hold_point=bool(step_spec.get("hold_point", False)),
                provenance=[step_provenance],
            )
            token = service._token(record)
    service.session.flush()
    return record
