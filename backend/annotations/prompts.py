"""Default three-part Annotation prompts built on the restored original prompts."""

from __future__ import annotations

from typing import Any

import hashlib

from psycopg2.extras import Json, RealDictCursor

from backend.children._shared.annotation import PROMPT_ENVELOPE, PROMPTS
from backend.db.ids import stable_uuid


ACTIVE_ANNOTATION_VERSION = "v3"
RUNNABLE_ANNOTATION_VERSIONS = ("v1", "v2", "v3")


def annotation_version_slot(value: object) -> str:
    """Map the visible independent version labels to their durable slots."""

    text = str(value or ACTIVE_ANNOTATION_VERSION).strip().lower()
    aliases = {
        "v1": "v1", "annotation-v1": "v1", "v1-annotation": "v1",
        "v2": "v2", "annotation-v2": "v2", "x-v2-dense-relational-20260703": "v2",
        "v3": "v3", "annotation-v3": "v3", "v3-dense-extraction": "v3",
    }
    slot = aliases.get(text, "")
    if not slot:
        raise ValueError("Annotation version must be V1, V2, or V3")
    return slot
# New paid Annotation work is deliberately narrow.  Older versions remain
# readable for every lane that has history, but only these user-approved Father
# lanes may create a V3 row.
ELIGIBLE_LANES = ("x", "aichats", "media", "charts", "maps", "meetings")

DEFAULT_SYSTEM_PROMPT = PROMPT_ENVELOPE.replace(
    "V2 RELATIONAL FIELDS", "DENSE EXTRACTION FIELDS"
) + (
    " You are producing a durable English knowledge record, not a shallow caption. "
    "Be exhaustive about the supplied object while remaining honest. Separate packet-supported "
    "facts from your own background knowledge. Put outside knowledge only in the lane's explicitly "
    "named background/FYI field or teaching notes and label it as model knowledge or inference. "
    "Never use outside knowledge to silently fill missing source facts. Preserve exact names, dates, "
    "numbers, units, URLs, decisions, uncertainty, contradictions, and provenance anchors. "
    "Completeness is the main quality gate: first inventory every supplied evidence item, then "
    "extract atomic facts and exact values, then build the dense record, and finally perform an "
    "omission check against that inventory. Never claim 100 percent coverage when evidence is "
    "cropped, unreadable, absent, truncated, or unsupported."
    " Lossless means no unique source fact is omitted; it does not mean repeating the same fact "
    "across every field. Put each fact in its most specific field once. Keep overlapping summary, "
    "reconstruction, evidence, and omission fields compact and refer to the extracted fact instead "
    "of copying it. Never restate these instructions, the schema, or the examples. Use compact JSON "
    "arrays and spend output tokens on new source detail, not duplicated wording."
)

DEFAULT_GENERAL_PROMPT = (
    "Fully annotate the single supplied Father object and its approved Child evidence. The annotation "
    "must remain useful even if the raw object is unavailable later: explain what it is, what happened, "
    "who and what are involved, every important detail, why it matters, and what is still uncertain. "
    "Use clear dense English with no filler and no arbitrary word cap. Preserve all valuable numbers, "
    "requirements, warnings, mistakes, corrections, relationships, and next steps. Inspect every supplied "
    "text, media description, OCR result, quote, comment, transcript turn, attachment, and prior-version "
    "reference. Add a clearly separated background_knowledge_fyi section that expands understanding using "
    "the model's own knowledge; label every statement there as background knowledge, inference, or suggested "
    "follow-up. Never describe that section as source evidence. Fill evidence_inventory, atomic_facts, "
    "exact_values, reconstruction_record, and omission_check. evidence_inventory must name every supplied "
    "text block, message range, image, chart, map, quote, thread segment, comment set, link, repository "
    "snapshot, transcript, and metadata block. atomic_facts must split compound claims into independent facts. "
    "exact_values must retain punctuation-sensitive names, labels, dates, quantities, units, axes, legends, "
    "URLs, identifiers, and quoted wording. reconstruction_record must be detailed enough to recreate the "
    "source's information and layout when the evidence permits. omission_check must explicitly list inspected "
    "evidence, anything not captured elsewhere, and anything unreadable or missing."
)

def _dense_v3_lane_prompt(lane: str) -> str:
    """Keep every useful extraction duty while removing obsolete version language."""

    return (
        str(PROMPTS.get(lane) or "")
        .replace(
            "VERSION: this is x-v2 dense relational annotation. v0/v1 rows are prior passes; "
            "this run must produce v2 fields (relationship_hints, metrics, search_phrases, "
            "signal_strength, time_context included) and pass the visual quality gate.",
            "VERSION: this is V3 dense extraction. V1 and V2 are independent read-only history; "
            "do not copy their omissions. Produce every listed field and pass the completeness gate.",
        )
        .replace("V2 QUALITY BAR:", "V3 DENSE QUALITY BAR:")
        .replace("v2 relational duty", "dense extraction duty")
        .replace("Example of v2 fields", "Example of dense fields")
        .replace("x-v2-dense-relational-20260703", "x-v3-dense-extraction-20260715")
        .strip()
    )

LANE_ADDITIONS = {
    "x": (
        "MAXIMUM X PASS: cover the main post, quoted post, same-author thread, relevant comments, links, "
        "metrics, every downloaded image/video/frame, OCR, and repo mentions. For each mentioned repository, "
        "use only supplied read-only evidence such as README, metadata, file tree, and relevant source text. "
        "Explain what the repo does, architecture, entrypoints, dependencies, maturity, risks, and how it "
        "relates to the post. Never execute repository code and never import unrelated reply media. Distinguish "
        "the author's claim, quoted-post claims, same-author thread, commenter claims, visual evidence, repository "
        "evidence, and model background knowledge. Preserve post text and punctuation, author, timestamps, metrics, "
        "link targets, quote/repost structure, ordering, media position, OCR, chart/map values, and every repo identity. "
        "For a chart, map, diagram, or table, add a reconstruction-grade record: canvas/layout, title/subtitle, axes, "
        "ticks, scale, units, legend, colors/encoding, labels, values, annotations, source note, and uncertainty."
        " Do not reduce comments to 'many commenters': preserve one compact evidence line for every substantive unique "
        "comment, and preserve every supplied post/comment metric. Repetitive one-word replies may be grouped only with "
        "an exact count and examples. Fill comment_evidence with exactly one line for every supplied numbered comment in "
        "the current fragment; each line must begin with its exact anchor such as '[7]' and retain that comment's unique "
        "claim, reaction, number, link, correction, or exact repetitive category. The omission check may not say 'not "
        "exhaustively extracted' for readable evidence; "
        "either extract it or set needs_retry=true with the exact blocked evidence named. packet_coverage_score measures "
        "coverage of the supplied packet, not whether the claims are externally verified."
    ),
    "aichats": (
        "DENSE AI CHAT COMPRESSION: produce the shortest complete record, with no hard word cap. Preserve the "
        "user's goals, every important request, decisions, do/don't rules, architecture choices, corrections, "
        "agent mistakes, why they happened, repairs, proof, tool outcomes, unresolved questions, and next work. "
        "Keep chronology where it changes meaning. Separate user instructions from assistant proposals and actual "
        "verified outcomes. Remove repetitive tool chatter and duplicated wording, but never compress away a unique "
        "constraint, failure, number, path-independent identity, or decision. Record user pain/friction, what the user "
        "learned, what the agent did well, what it did wrong, broken promises, repeated failures, root causes, repairs, "
        "approvals, rejected ideas, proof, exact counts, and the final current state. Group repetition only after every "
        "unique detail is retained. The compressed_record may be long when that is required for completeness."
        " Build an evidence ledger covering every user message and every assistant outcome; consecutive repetitive tool "
        "events may be compacted into a counted range only when no unique decision, error, number, instruction, or proof "
        "is lost. message_evidence must contain one line for every supplied message or message segment and each line must "
        "begin with the exact evidence_anchor from the packet in square brackets. The omission check may not claim "
        "completeness while naming "
        "skipped readable messages. SUBAGENT ACCOUNTING: inspect conversation_identity before summarising. "
        "When is_subagent=true, explicitly record that this is a child agent conversation, its supplied parent "
        "task ID or 'parent unknown', its supplied nickname/role/kind/depth, the bounded task it received, what it "
        "actually returned, approvals or refusals, mistakes, and how its work affected the parent task. A guardian "
        "is an approval reviewer, not the primary coding agent and not the human user. Never infer a parent, role, "
        "nickname, or relationship when the source metadata does not provide one."
    ),
    "meetings": (
        "MEETING KNOWLEDGE BUILD: annotate the current meeting without editing any earlier meeting. Use supplied "
        "earlier-meeting summaries only as read-only context. Identify continuity, changed direction, repeated "
        "expectations, decisions, commitments, blockers, disagreements, learning, and how the owner could improve. "
        "Preserve provisional speaker labels and never guess a real name without verified speaker mapping. Distinguish "
        "current-meeting evidence from earlier-meeting context and model advice. APPEND-ONLY TIMELINE CONTRACT: "
        "existing_timeline is read-only context. Output fields.timeline_entries as new strings for this meeting only; "
        "every entry must begin '[new:<current_meeting_id>]'. Do not repeat, rewrite, reorder, delete, or emit the old "
        "timeline entries. Use earlier context only to explain continuity, changed direction, repeated expectations, "
        "and progress inside the new current-meeting entries."
    ),
    "media": (
        "MAXIMUM VISUAL PASS: make the annotation sufficient to understand or reconstruct the asset. Describe scene, "
        "layout, objects, people without guessing identity, visible UI, hierarchy, colors when meaningful, diagrams, "
        "tables, chart axes, legends, every readable word, every number and unit, relationships between elements, "
        "likely purpose, source context, ambiguity, cropping, and quality problems. OCR is evidence but must be checked "
        "against the image. Explicitly state what is not legible or cannot be inferred. For graphs, charts, maps, "
        "tables, dashboards, diagrams, and UI screenshots, produce a reconstruction specification with exact text, "
        "geometry/order, components, colors, encodings, axes, scales, legends, values, connections, states, and notes."
    ),
    "charts": (
        "RECONSTRUCTION-GRADE CHART PASS: preserve every visible title, subtitle, caption, source, footnote, legend "
        "entry, axis label, tick, unit, series label, data label, annotation, marker, color and visual encoding. Extract "
        "all values that are readable; label visual estimates as estimates. Describe canvas, plot geometry, ordering, "
        "scale, trend, comparisons, and exceptions so the chart can be rebuilt. The omission check must account for "
        "every visible region and explicitly name cropped or unreadable areas."
    ),
    "maps": (
        "RECONSTRUCTION-GRADE MAP PASS: preserve every title, subtitle, legend, scale, compass, region/place label, "
        "boundary, route, pin, symbol, color class, choropleth range, inset, source, footnote and visible value. Describe "
        "projection/view, extent, spatial relationships, ordering and uncertainty so the information layer can be "
        "rebuilt. Never turn an unsupported location guess into source evidence."
    ),
}


def default_lane_prompt(lane: str, version_key: str = ACTIVE_ANNOTATION_VERSION) -> str:
    if version_key != ACTIVE_ANNOTATION_VERSION:
        return ""
    base = _dense_v3_lane_prompt(lane)
    addition = str(LANE_ADDITIONS.get(lane) or "").strip()
    return "\n\n".join(part for part in (base, addition) if part)


def prompt_parts(connection: Any, lane: str, version_key: str = ACTIVE_ANNOTATION_VERSION) -> dict[str, object]:
    with connection.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(
            """SELECT annotation_prompt_version_id,lane_key,prompt_version,system_prompt,
                      version_key,general_prompt,lane_prompt,prompt_hash,change_note,created_at
               FROM suite_annotation_prompts_current WHERE lane_key=%s AND version_key=%s""",
            (lane, version_key),
        )
        row = cursor.fetchone()
    connection.rollback()
    if row is not None:
        return {**dict(row), "configured": True, "source": "postgres_append_only"}
    if version_key != ACTIVE_ANNOTATION_VERSION:
        return {
            "annotation_prompt_version_id": "", "lane_key": lane, "version_key": version_key,
            "prompt_version": 0, "system_prompt": "", "general_prompt": "", "lane_prompt": "",
            "prompt_hash": "", "change_note": "No approved prompt exists for this version.",
            "created_at": None, "configured": False, "source": "unconfigured",
        }
    system_prompt = DEFAULT_SYSTEM_PROMPT
    general_prompt = DEFAULT_GENERAL_PROMPT
    return {
        "annotation_prompt_version_id": "", "lane_key": lane, "version_key": version_key,
        "prompt_version": 0,
        "system_prompt": system_prompt, "general_prompt": general_prompt,
        "lane_prompt": default_lane_prompt(lane, version_key), "prompt_hash": "",
        "change_note": "restored immutable prompt baseline", "created_at": None,
        "configured": True,
        "source": "suite:v3-dense-extraction",
    }


def append_dense_v3_baselines(
    connection: Any, *, approval_agentops_id: str, lanes: tuple[str, ...] | None = None
) -> list[dict[str, object]]:
    """Append the user-approved V3 prompt for every eligible lane."""

    selected_lanes = lanes or ELIGIBLE_LANES
    unknown = sorted(set(selected_lanes) - set(ELIGIBLE_LANES))
    if unknown:
        raise ValueError(f"unapproved Annotation prompt lane: {unknown[0]}")
    inserted: list[dict[str, object]] = []
    with connection.cursor(cursor_factory=RealDictCursor) as cursor:
        for lane in selected_lanes:
            system_prompt = DEFAULT_SYSTEM_PROMPT
            general_prompt = DEFAULT_GENERAL_PROMPT
            lane_prompt = default_lane_prompt(lane, ACTIVE_ANNOTATION_VERSION)
            canonical = "\n\n".join((system_prompt, general_prompt, lane_prompt))
            prompt_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
            idempotency_key = f"annotation-v3-dense-{lane}-{prompt_hash[:16]}"
            cursor.execute(
                "SELECT annotation_prompt_version_id,lane_key,version_key,prompt_version,prompt_hash "
                "FROM suite_annotation_prompt_versions WHERE idempotency_key=%s",
                (idempotency_key,),
            )
            existing = cursor.fetchone()
            if existing is not None:
                inserted.append(dict(existing))
                continue
            cursor.execute(
                "SELECT COALESCE(max(prompt_version),0)+1 AS next_version "
                "FROM suite_annotation_prompt_versions WHERE lane_key=%s AND version_key=%s",
                (lane, ACTIVE_ANNOTATION_VERSION),
            )
            prompt_version = int(cursor.fetchone()["next_version"])
            prompt_id = str(stable_uuid(
                "servant.annotation.prompt", lane, ACTIVE_ANNOTATION_VERSION, prompt_version, prompt_hash
            ))
            cursor.execute(
                """
                INSERT INTO suite_annotation_prompt_versions(
                  annotation_prompt_version_id,lane_key,version_key,prompt_version,system_prompt,
                  general_prompt,lane_prompt,prompt_hash,change_note,idempotency_key,approval_agentops_id
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                RETURNING annotation_prompt_version_id,lane_key,version_key,prompt_version,prompt_hash
                """,
                (
                    prompt_id,
                    lane,
                    ACTIVE_ANNOTATION_VERSION,
                    prompt_version,
                    system_prompt,
                    general_prompt,
                    lane_prompt,
                    prompt_hash,
                    "V3 dense extraction baseline approved on 2026-07-15.",
                    idempotency_key,
                    approval_agentops_id,
                ),
            )
            inserted.append(dict(cursor.fetchone()))
    connection.commit()
    return inserted


def ensure_v3_contracts(
    connection: Any, *, approval_agentops_id: str, lanes: tuple[str, ...] | None = None
) -> list[dict[str, object]]:
    """Register the explicitly approved independent V3 contracts, without changing history."""

    selected_lanes = lanes or ELIGIBLE_LANES
    unknown = sorted(set(selected_lanes) - set(ELIGIBLE_LANES))
    if unknown:
        raise ValueError(f"unapproved Annotation contract lane: {unknown[0]}")
    rows: list[dict[str, object]] = []
    with connection.cursor(cursor_factory=RealDictCursor) as cursor:
        for lane in selected_lanes:
            contract_id = str(stable_uuid("servant.annotation.contract", lane, ACTIVE_ANNOTATION_VERSION))
            cursor.execute(
                """
                INSERT INTO suite_annotation_contract_versions(
                  annotation_contract_id,lane_key,version_key,version_label,contract_sequence,
                  contract_status,prompt_contract,approval_agentops_id
                ) VALUES (%s,%s,%s,'V3 · Dense extraction',3,'active',%s,%s)
                ON CONFLICT (lane_key,version_key) DO NOTHING
                RETURNING annotation_contract_id,lane_key,version_key,version_label,contract_status
                """,
                (
                    contract_id,
                    lane,
                    ACTIVE_ANNOTATION_VERSION,
                    Json({
                        "active_version": ACTIVE_ANNOTATION_VERSION,
                        "independent_history": True,
                        "new_paid_runs": True,
                        "completeness_gate": "evidence inventory plus omission check",
                    }),
                    approval_agentops_id,
                ),
            )
            row = cursor.fetchone()
            if row is None:
                cursor.execute(
                    """SELECT annotation_contract_id,lane_key,version_key,version_label,contract_status
                       FROM suite_annotation_contract_versions WHERE lane_key=%s AND version_key=%s""",
                    (lane, ACTIVE_ANNOTATION_VERSION),
                )
                row = cursor.fetchone()
            rows.append(dict(row))
    connection.commit()
    return rows
