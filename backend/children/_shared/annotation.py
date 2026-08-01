"""Annotation controller for Suite — one thin module (no daemon, no bloat).

Owns four things and nothing else:
  1. The FIXED annotation envelope (same for every lane).
  2. The LANES config map (per-type label/icon/model/grain/prompt/fields/viewer) —
     the single place a data-type is defined. Overrides persist in the existing
     `suite_data_registry.metadata_json` (table-level row), NOT a new registry_level.
  3. The per-entity packet builder (the "max data dump" for one palimpsest_id).
  4. The on-demand annotator (OpenRouter real mode only) + the spend ledger
     with a configurable local safety cap.

It writes annotation output plus Palimpsest-local telemetry. Runtime JSONL ledgers
remain append-only audit files, but the row itself gets queryable events/metadata so
agents and UI do not depend on sidecar logs.
"""

from __future__ import annotations

import base64
import hashlib
import http.client
import json
import os
import re
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import urlparse

from backend.path_policy import PRATIKR_FRONTEND_ROOT

# ----------------------------------------------------------------------------- envelope
ENVELOPE_VERSION = 3
ENVELOPE_KEYS = ("v", "by", "model", "at", "confidence", "gist", "type",
                 "tags", "entities", "safety", "fields")
ENVELOPE_LIMITS = {
    "gist_chars": 280,
    "tags_max": 32,
    "entities_max": 48,
    "field_value_chars": 4000,
}
COMMON_ENRICHMENT_FIELDS = (
    "sentiment",
    "evidence",
    "source_anchors",
    "quality_notes",
    "eli15_explanation",
    "knowledge_gaps",
    "teaching_notes",
    # v2 relational/retrieval fields — every lane fills these
    "relationship_hints",
    "metrics",
    "search_phrases",
    "signal_strength",
    "time_context",
    # v2.1 english-compression fields — every lane fills these
    "compressed_record",
    "facet_candidates",
    "background_knowledge_fyi",
    "evidence_inventory",
    "atomic_facts",
    "exact_values",
    "reconstruction_record",
    "omission_check",
)
ANNOTATION_CONTRACT = {
    "stage_order": ["inserted", "metadata_checked", "annotated", "relationships_later"],
    "writes": [
        "palimpsest.annotation_json",
        "palimpsest.events_json",
        "palimpsest.metadata_json.annotation_telemetry",
        "runtime/annotation/spend-ledger.jsonl",
        "runtime/annotation/run-ledger.jsonl",
    ],
    "fixed_envelope": list(ENVELOPE_KEYS),
    "limits": ENVELOPE_LIMITS,
    "field_boundary": "lane_owned_fields_only",
    "relationship_boundary": "blocked_until_annotation_complete",
    "operator_review_gate": "review_prompt_input_output_before_runs",
    "loop_boundary": "select_and_log_targets_before_annotation_loop",
}

DEFAULT_SPEND_CAP_USD = 1.00
SPEND_CAP_USD = float(os.environ.get("SUITE_ANNOTATION_SPEND_CAP_USD", str(DEFAULT_SPEND_CAP_USD)) or DEFAULT_SPEND_CAP_USD)
RUN_STALE_AFTER = timedelta(hours=2)
ROOT = Path(__file__).resolve().parents[3]
RUNTIME_DIR = ROOT / "runtime" / "annotation"
CONFIG_PATH = RUNTIME_DIR / "config.json"
LEDGER_PATH = RUNTIME_DIR / "spend-ledger.jsonl"
RUN_LEDGER_PATH = RUNTIME_DIR / "run-ledger.jsonl"
SUMMARY_PATH = RUNTIME_DIR / "spend-summary.json"
OPENROUTER_SECRET_PATH = ROOT / "runtime" / "secrets" / "openrouter.json"
OPENROUTER_CHAT_URL = "https://openrouter.ai/api/v1/chat/completions"
# Direct Gemini/Google is policy-disabled for Suite.
GEMINI_SECRET_PATH = ROOT / "runtime" / "secrets" / "google-gemini.json"
GEMINI_API_HOST = "generativelanguage.googleapis.com"
GEMINI_DEFAULT_MODEL = "gemini-2.5-flash"
OPENROUTER_PRICE_SNAPSHOT = ROOT / "data" / "children" / "aichats" / "runtime" / "openrouter-model-prices.json"
MAX_MODEL_TEXT_CHARS = 180_000
MAX_MODEL_IMAGES = 8
MAX_IMAGE_BYTES = 2_500_000
MAX_OUTPUT_TOKENS = 12000
MAX_OUTPUT_TOKENS_BY_TYPE = {
    "x": 16000,
    "aichats": 24000,
    "meetings": 16000,
    "charts": 16000,
    "maps": 16000,
    "media": 16000,
    "youtube": 12000,
    "articles": 12000,
}
X_PROMPT_VERSION = "x-v3-dense-extraction-20260715"


class OpenRouterAnnotationResponseError(ValueError):
    """A paid provider response arrived, but its annotation body was unusable.

    Keep the provider usage beside the error so the append-only receipt remains
    truthful even when JSON validation fails after OpenRouter has answered.
    """

    def __init__(self, message: str, *, usage: Mapping[str, Any] | None = None) -> None:
        super().__init__(message)
        self.usage = dict(usage or {})
ANNOTATION_VERSION_OPTIONS = (
    {
        "id": X_PROMPT_VERSION,
        "label": "V3 dense extraction",
        "type": "x",
        "current": True,
    },
)

# ----------------------------------------------------------------------------- prompts
# Dynamic part per type. Fixed envelope instructions are shared (PROMPT_ENVELOPE).
PROMPT_ENVELOPE = (
    "You are a precise annotator running in JSON mode. Return ONLY one valid JSON object. "
    "Do not use markdown fences, prose, comments, trailing commas, single quotes, or Python literals. "
    "The JSON object MUST have exactly this shape: "
    "{\"confidence\":0.0,\"gist\":\"\",\"type\":\"\",\"tags\":[],"
    "\"entities\":[{\"kind\":\"\",\"value\":\"\"}],"
    "\"safety\":{\"privacy\":\"\",\"nsfw\":false,\"flags\":[]},\"fields\":{}}. "
    "Use dense but relevant tags, capped at 32. Keep fields to the lane schema. "
    "The `type` value is the controlled label. Every lane also supports common fields "
    "`sentiment`, `evidence`, `source_anchors`, `quality_notes`, `eli15_explanation`, "
    "`knowledge_gaps`, and `teaching_notes`; fill them from source_packet provenance, "
    "identity, timestamps, hashes, artifacts, lane_detail, raw evidence, and prior versions. "
    "Use source anchors such as palimpsest_id, child_id, source_record_id, timestamp, "
    "or artifact path so a reviewer can trace each important claim. "
    "`eli15_explanation` should explain the item in simple terms a 15-year-old can follow. "
    "`teaching_notes` should explain useful concepts, terms, workflows, and why the item matters. "
    "`knowledge_gaps` should name missing context, uncertain claims, and specific extra source data "
    "that would improve the annotation. You may add brief background context only when clearly marked "
    "as general context or inference; never present it as sourced fact unless the packet supports it. "
    "Never invent source facts; if unknown, leave empty. Base every value on the supplied data. "
    "Extract visible/OCR text and structured data whenever the source is visual; do not stop "
    "at a generic gist. "
    "V2 RELATIONAL FIELDS (fill in every lane): "
    "`relationship_hints` = array of strings, each 'kind :: target :: why' where kind is one of "
    "same_topic, same_entity, follow_up, cites, contradicts, part_of_series — target is an entity, "
    "repo, tag, or id already visible in the packet (prior versions, links, parents); these seed the "
    "later relationship stage, so only emit hints a reviewer could verify from the packet. "
    "`metrics` = array of strings, each 'name = value unit (timeframe) [anchor]' for EVERY number "
    "worth keeping: benchmarks, prices, percentages, counts, rankings, dates-as-data. Numbers are "
    "the highest-value extraction; never summarise them away. "
    "`search_phrases` = 5-10 natural-language queries the owner would type months later to refind "
    "this exact item (vary phrasing; include both jargon and plain-English forms). "
    "`signal_strength` = 0.0-1.0 how durably valuable this item is to the owner's knowledge base "
    "(1.0 = reference-grade evidence or rare data; 0.2 = passing chatter), judged from content, "
    "not popularity. "
    "`time_context` = one line: what period the CONTENT is about (not when captured), e.g. "
    "'benchmarks published 2026-06; compares models released 2025-2026'. "
    "ENGLISH-COMPRESSION FIELDS: "
    "`compressed_record` = ONE dense English paragraph that could REPLACE the raw record with "
    "minimal loss — who/what/when/where, every number, every name, the outcome, and why it "
    "matters, written so a later reader or model could reconstruct the substance without the "
    "raw data. Plain declarative sentences, no filler, no markdown. This is the compression "
    "artifact; treat it as the most important field after the label. "
    "`facet_candidates` = array of strings, each 'kind :: Name' for EVERY proper noun worth "
    "filing under its own dossier: person, place, org, product, animal, project, event, topic. "
    "Use the canonical name form (e.g. 'org :: Anthropic', 'place :: Bengaluru', "
    "'product :: Claude Code'). These build per-facet files, so be complete but never invent."
)
X_V1_EXAMPLES = r"""
V2 QUALITY BAR:
- Treat the canonical row as ONE full packet: post text + comments + thread + media + links/repos + metrics together.
- Inspect every attached image/video frame and every nested evidence block before writing the JSON.
- If media exists, `media_descriptions`, `media_ocr`, `extracted_text`, and `evidence_summary` must be non-empty.
- If an image has no readable text, write `media_ocr:["no legible text visible"]`, not an empty array.
- `confidence` is not a decoration. Use <0.85 when visual details are weak or uncertain.
- Set `needs_retry:true` only when the packet is insufficient; otherwise explain quality limits in `quality_flags`.
- v2 relational duty: EVERY number in the packet lands in `metrics` ("name = value unit (timeframe) [anchor]");
  every verifiable connection lands in `relationship_hints` ("kind :: target :: why"); `search_phrases` gets 5-10
  refind queries; `signal_strength` scores durable value 0.0-1.0; `time_context` states what period the content covers.
- Comment media is part of the packet: images attached to replies carry evidence too — OCR and describe them like post media.
- Example of v2 fields for EXAMPLE 2 below: "metrics":["without_graph_tokens = 125,022 tokens [image]","with_graph_tokens = 1,986 tokens [image]","token_reduction = 71.4x [image]","impact_recall = 100% [image]"],"relationship_hints":["same_entity :: Claude Code :: the tool targets Claude Code review workflows","cites :: tirth8205/code-review-graph :: repo linked in post"],"search_phrases":["code review graph token reduction","tree-sitter blast radius code review","reduce claude code review cost","structural graph minimal review set","71x fewer tokens code review tool"],"signal_strength":0.7,"time_context":"tool announced ~2026-06; benchmark numbers from its README".

EXAMPLE 1 - text-heavy tool screenshot:
Input pattern: tweet announces a GitHub tool; image is a README/page screenshot.
Output shape:
{"confidence":0.92,"gist":"Monty is a Pydantic/Rust Python interpreter for safely running LLM-generated code without Docker.","type":"tool","tags":["AI agents","Python","Rust","sandboxing","Pydantic","Docker alternative"],"entities":[{"kind":"product","value":"Monty"},{"kind":"organization","value":"Pydantic"},{"kind":"github_repo","value":"pydantic/monty"}],"safety":{"privacy":"none","nsfw":false,"flags":[]},"fields":{"annotation_version":"x-v2-dense-relational-20260703","content_type":"tool","key_points":["Runs LLM-generated Python in-process instead of in Docker containers.","Uses a small Rust interpreter to control filesystem, network and environment access.","Claims microsecond startup and snapshot/resume support."],"claim":"Pydantic's Monty offers a Docker-free local sandbox path for agent-written Python code.","extracted_text":["tweet: Docker for AI Agents is officially over...","image: Monty - A minimal, secure Python interpreter written in Rust for use by AI."],"media_descriptions":["README screenshot for Monty with project title, CI/status badges, Python/Rust positioning, and feature list."],"media_ocr":["Monty","A minimal, secure Python interpreter written in Rust for use by AI","CI passing"],"visual_data":{},"repos":["pydantic/monty"],"domains":["github.com"],"evidence_summary":"Post text introduces Monty; the image confirms README/project identity; comments discuss sandboxing and Docker tradeoffs.","visual_detail_score":0.90,"ocr_present":true,"packet_coverage_score":0.88,"quality_flags":[],"needs_retry":false,"retry_reason":""}}

EXAMPLE 2 - chart/diagram image inside an X post:
Input pattern: tweet includes a chart, sankey, architecture diagram, benchmark table, or paper figure.
Output shape:
{"confidence":0.88,"gist":"The image explains how a graph-based code-review tool reduces token use by narrowing review context.","type":"tool","tags":["developer tools","LLM coding","token optimization","code review","Tree-sitter","SQLite"],"entities":[{"kind":"github_repo","value":"tirth8205/code-review-graph"},{"kind":"product","value":"Claude Code"}],"safety":{"privacy":"none","nsfw":false,"flags":[]},"fields":{"annotation_version":"x-v2-dense-relational-20260703","content_type":"tool","key_points":["Without a graph the assistant reads the whole codebase.","With a structural graph it computes blast radius and reads a minimal review set.","The diagram claims 71.4x fewer tokens and 100% impact recall."],"claim":"A structural code graph can reduce review-token usage while preserving impact recall.","extracted_text":["tweet: how to reduce your bill by 38 times?","image title: The Token Problem","image: Without Graph -> Entire Codebase -> 125,022 tokens","image: With Graph -> Graph -> Minimal Review Set -> 1,986 tokens"],"media_descriptions":["Two-column diagram comparing full-codebase review against graph-guided review, with colored boxes and a bottom summary band."],"media_ocr":["The Token Problem","Without Graph","Entire Codebase","125,022 tokens","With Graph","Minimal Review Set","1,986 tokens","71.4x fewer tokens","100% impact recall"],"visual_data":{"kind":"diagram","values":[{"label":"without_graph_tokens","value":"125,022"},{"label":"with_graph_tokens","value":"1,986"},{"label":"reduction","value":"71.4x"},{"label":"impact_recall","value":"100%"}]},"repos":["tirth8205/code-review-graph"],"domains":["github.com"],"evidence_summary":"Post text gives the repo and mechanism; image supplies the before/after token numbers; comments are supporting context only.","visual_detail_score":0.94,"ocr_present":true,"packet_coverage_score":0.90,"quality_flags":[],"needs_retry":false,"retry_reason":""}}

EXAMPLE 3 - photo/video frame with little or no visible text:
Input pattern: tweet includes a real-world photo/video frame, product prototype, phone setup, robot scene, or 3D render.
Output shape:
{"confidence":0.82,"gist":"The post shows an old phone connected to a Raspberry Pi and describes using ADB to automate Instagram posting.","type":"tool","tags":["Raspberry Pi","Android automation","ADB","Instagram automation","Python","phone bot"],"entities":[{"kind":"product","value":"Raspberry Pi"},{"kind":"technology","value":"ADB"}],"safety":{"privacy":"low","nsfw":false,"flags":[]},"fields":{"annotation_version":"x-v2-dense-relational-20260703","content_type":"tool","key_points":["The setup uses an old Android phone connected by USB to a Raspberry Pi.","The author says ADB controls the phone UI programmatically.","A Telegram bot is mentioned as control/notification layer in the thread."],"claim":"The author built a phone-and-Raspberry-Pi automation rig to post images without relying on a paid API.","extracted_text":["tweet: I hooked up my old phone to a Raspberry Pi and turned it into a bot..."],"media_descriptions":["Photo of a smartphone connected by cable to a small board or hub with Ethernet and USB cables; the phone screen shows app icons."],"media_ocr":["no legible text visible"],"visual_data":{"objects":["smartphone","USB cable","Raspberry Pi or USB hub","Ethernet cable"]},"repos":[],"domains":[],"evidence_summary":"The photo verifies the physical phone/Raspberry Pi setup; the post/thread supplies the ADB automation details.","visual_detail_score":0.78,"ocr_present":false,"packet_coverage_score":0.84,"quality_flags":["visual scene supports hardware setup but not the software claim by itself"],"needs_retry":false,"retry_reason":""}}
"""
PROMPTS = {
    # X — one full post entity, evidence-grounded, taxonomy (arXiv 2402.13446 / 2510.26172).
    "x": "Annotate ONE full X post entity: the post text PLUS its comments, thread context, "
         "images, videos, linked GitHub repos, repo/page snapshots and metrics in the packet "
         "— never the bare post text alone.\n"
         "VERSION: this is x-v2 dense relational annotation. v0/v1 rows are prior passes; this "
         "run must produce v2 fields (relationship_hints, metrics, search_phrases, "
         "signal_strength, time_context included) and pass the visual quality gate.\n"
         "LABEL: set `type` to the post's content_type, exactly one of: "
         "news, tool, opinion, thread, promo, personal.\n"
         "TAGS: dense, evidence-grounded topic / tech / domain tags taken from the actual text "
         "and media.\n"
         "ENTITIES: {kind,value} for people, orgs, products, github repos, domains.\n"
         "FIELDS = {annotation_version, key_points[], content_type (= the label), extracted_text[] "
         "(tweet text + important quoted/OCR text), media_descriptions[] (what every attached "
         "media item shows), media_ocr[] (visible text in attached media, or 'no legible text "
         "visible'), visual_data (chart/table/diagram/object data extracted from the image), repos[] "
         "(github owner/name), domains[], claim (the single main verifiable claim, else empty), "
         "evidence_summary, visual_detail_score (0-1), ocr_present (boolean), "
         "packet_coverage_score (0-1), quality_flags[], needs_retry (boolean), retry_reason}.\n"
         "Quote from the supplied text; flag nsfw in safety if present; never invent facts.\n\n"
         + X_V1_EXAMPLES,
    # Charts — Charts-of-Thought: extract -> verify -> analyse (arXiv 2508.04842 / 2510.04514).
    # Label vocab is the live charts-annotations.json chartType set (see inventory doc).
    "charts": "Read this chart image: extract chart_type/axes/legend/ticks, verify them, then "
              "summarise.\n"
              "LABEL: set `type` to the chartType, exactly one of: "
              "screenshot, bar-chart, line-chart, photo-of-chart, diagram, scientific-figure, "
              "market-chart, map-like-chart, dashboard. If the shape is pie/scatter/bubble/radar/"
              "candlestick, pick the closest label and add a precise tag.\n"
              "TAGS: dense subject + geography + form tags grounded in the image.\n"
              "ENTITIES: {kind,value} for metric, org, place, asset, time_range.\n"
              "FIELDS = {chart_type (= the label), visible_text[] (OCR every title/axis/legend/"
              "caption/source label), visual_description (detailed description of the chart), "
              "axes (x/y/other axes), legend, units, data_points[] (series/value/time points "
              "or close visual approximations), key_finding, signal (one of: trend, comparison, "
              "reference, distribution, workflow), trend, source_text}.\n"
              "Extract the chart data in text as far as the image permits; if no real image is "
              "supplied, return low confidence.",
    # Maps — OCR + spatial context, then describe->classify (arXiv 2505.24340).
    # Label vocab is the live maps-annotations.json mapForm set (see inventory doc).
    "maps": "Read this map image: OCR the visible labels, use spatial context, then classify.\n"
            "LABEL: set `type` to the mapForm, exactly one of: map/visualization, "
            "thematic infographic map, physical/topographic map, route/planning map, "
            "satellite/screenshot map, historical map.\n"
            "TAGS: dense region + theme + subject tags grounded in the image.\n"
            "ENTITIES: {kind,value} for place, region, feature, metric.\n"
            "FIELDS = {visible_text[] (OCR every title/legend/label/source text), "
            "visual_description (detailed description of the map), legend, regions[], symbols[], "
            "inferred_place, map_form (= the label), subject (one of: general map interest, "
            "economics, demographics, water, terrain, resources, infrastructure, real estate, "
            "history, culture, cost of living, climate), features[] (legend, scale bar, "
            "choropleth, pins)}.\n"
            "Describe only what is visible; infer place only when supported by labels/context.",
    # AI chats (later, text-only) — topic threading + intent + action tags (arXiv 2308.15022 / 2511.17813).
    "aichats": "Annotate ONE AI chat/entity from the complete source_packet, not just a title. "
               "Use every supplied message sample, role, timestamp, model, tool call, token receipt, "
               "source lane/provider, source ids, file/path mentions, and prior annotation/version data. "
               "Treat the packet as private evidence; do not expose secrets beyond concise labels.\n"
               "LABEL: set `type` to the conversation intent, exactly one of: "
               "planning, debugging, research, decision, rant.\n"
               "TAGS: dense topic / tool / outcome / project tags grounded in the messages and source metadata.\n"
               "ENTITIES: {kind,value} for tools, people, projects, files.\n"
               "FIELDS = {key_points[], intent (= the label), decisions[], action_items[], "
               "tools_mentioned[], files_mentioned[], cost_summary, open_questions[], "
               "source_timeline[], message_evidence[], tool_events[], model_token_usage, confidence_notes[]}. "
               "Every important claim must have a source_anchors entry with row/message id or timestamp.",
    "meetings": "Annotate ONE meeting from its transcript/artifacts. Do NOT ask for raw video; "
                "use the Whisper/speaker transcript, meeting breakdown, screenshots and artifact "
                "metadata supplied in the canonical row. Use source_packet.lane_detail: transcript snippet, "
                "speaker engine/status, speaker turn samples with timestamps, screenshot timestamps/captions, "
                "manifest status/counts, artifact paths, and source ids. The transcription may be poor; "
                "lower confidence and quote evidence precisely instead of inventing certainty.\n"
                "LABEL: set `type` to exactly one of: planning, review, debugging, decision, "
                "demo, operations.\n"
                "TAGS: project, topic, system, person, and workflow tags grounded in transcript text.\n"
                "ENTITIES: {kind,value} for people, projects, repos, files, systems.\n"
                "FIELDS = {transcript_summary, topics[], decisions[], action_items[], "
                "participants[], notable_quotes[], artifacts[], risks[], timestamped_summary[], "
                "speaker_turns[], screenshot_observations[], source_artifacts[], confidence_notes[]}. "
                "Use transcript/speaker/screenshot evidence and source_anchors; never pretend to inspect full video.",
    "communications": "Annotate ONE communications message/thread unit from Matrix. Include "
                      "message text, sender/time, room context and attachments/media refs.\n"
                      "LABEL: set `type` to exactly one of: request, update, question, command, "
                      "reply, note.\n"
                      "TAGS: topic, data object, project, and urgency tags.\n"
                      "ENTITIES: {kind,value} for people, projects, files, links, data topics.\n"
                      "FIELDS = {conversation_summary, user_requests[], response_needed, "
                      "attachments[], referenced_items[], action_items[], sentiment}.",
    "finances": "Annotate ONE finance transaction. Preserve manual user tags exactly; do not "
                "overwrite or invent accounting truth.\n"
                "LABEL: set `type` to exactly one of: food, travel, housing, transfer, income, "
                "subscription, shopping, cash, fees, unknown.\n"
                "TAGS: merchant/category/context tags grounded in transaction metadata.\n"
                "ENTITIES: {kind,value} for merchant, bank, app, counterparty, location.\n"
                "FIELDS = {merchant, category, cashflow, manual_tags[], recurring_signal, "
                "notes, anomaly, related_people_orgs[]}.\n"
                "Use amount/date/source fields; do not group unrelated transactions.",
    "media": "Annotate ONE media asset. If image/screenshot: describe visual content and OCR "
             "visible text. If audio/video proxy: use available transcript/keyframe metadata; do "
             "not claim full video inspection unless frames/transcript are supplied.\n"
             "LABEL: set `type` to exactly one of: screenshot, photo, diagram, chart, map, "
             "document, audio, video, proof.\n"
             "TAGS: object/topic/source/context tags.\n"
             "ENTITIES: {kind,value} for people, products, places, files, UI apps.\n"
             "FIELDS = {visible_text[], visual_description, media_type, subjects[], objects[], "
             "location_hints[], source_context, quality_flags[]}.",
    "articles": "Annotate ONE article/card. Extract claims, source text, links and entities.\n"
                "LABEL: set `type` to exactly one of: essay, reference, news, profile, timeline, "
                "guide, note.\n"
                "TAGS: topic/domain/source tags grounded in the article.\n"
                "ENTITIES: {kind,value} for people, orgs, places, products, projects.\n"
                "FIELDS = {title, source_text, claims[], entities_mentioned[], topic, summary, "
                "links[], stance}.",
    "youtube": "Annotate ONE YouTube/video record using title, description, transcript/captions "
               "if present, thumbnail/keyframes and links.\n"
               "LABEL: set `type` to exactly one of: demo, tutorial, talk, news, reference, "
               "entertainment.\n"
               "TAGS: topic/tool/person/channel tags.\n"
               "ENTITIES: {kind,value} for people, channels, products, orgs, links.\n"
               "FIELDS = {transcript_summary, key_points[], topics[], people_orgs[], links[], "
               "visual_context, action_items[]}.",
    "switchboard": "Annotate ONE Switchboard task/ledger entry.\n"
                   "LABEL: set `type` to exactly one of: done, active, pending, blocked, decision, "
                   "follow_up.\n"
                   "TAGS: project/system/status tags.\n"
                   "ENTITIES: {kind,value} for files, repos, services, tasks.\n"
                   "FIELDS = {task_summary, status, decisions[], blockers[], dependencies[], "
                   "next_steps[], owner_context}.",
    "agentops": "Annotate ONE Agent Ops note/log/proof row.\n"
                "LABEL: set `type` to exactly one of: closeout, audit, plan, proof, bug, "
                "decision, feedback.\n"
                "TAGS: subsystem, lane, file, status, and operator-friction tags.\n"
                "ENTITIES: {kind,value} for files, services, commits, tasks, tools.\n"
                "FIELDS = {note_summary, decision, broken_edges[], tasks[], affected_files[], "
                "evidence_refs[], follow_up[]}.",
    "notes": "Annotate ONE note/OCR item when source rows exist.\n"
             "LABEL: set `type` to exactly one of: handwritten, typed, screenshot_note, document, "
             "unknown.\n"
             "TAGS: topic/context/source tags.\n"
             "ENTITIES: {kind,value} for people, projects, dates, files.\n"
             "FIELDS = {visible_text[], handwriting_confidence, visual_description, topics[], "
             "action_items[], source_context}.",
}

# ----------------------------------------------------------------------------- LANES config
def _lane(
    *,
    label: str,
    icon: str,
    kind: str,
    child_table: str,
    model: str,
    fields: list[str],
    label_field: str,
    label_vocab: list[str],
    grain: str,
    multimodal: bool = False,
    status: str = "ready",
    fallback_model: str = "",
    viewer_columns: list[str] | None = None,
) -> dict[str, Any]:
    """Common lane declaration. Adding a new annotatable data type should be one entry."""
    return {
        "label": label,
        "icon": icon,
        "kind": kind,
        "child_table": child_table,
        "model": model,
        "fallback_model": fallback_model or model,
        "multimodal": multimodal,
        "grain": grain,
        "status": status,
        "fields": _with_common_fields(fields),
        "label_field": label_field,
        "label_vocab": label_vocab,
        "viewer_columns": viewer_columns or ["gist", "type", "tags", "entities", "confidence"],
    }


def _with_common_fields(fields: list[str] | tuple[str, ...]) -> list[str]:
    out: list[str] = []
    for field in [*list(fields or []), *COMMON_ENRICHMENT_FIELDS]:
        text = str(field or "").strip()
        if text and text not in out:
            out.append(text)
    return out


TEXT_MODEL = "deepseek/deepseek-v4-pro"
MULTIMODAL_MODEL = "google/gemini-2.5-flash-lite"
MULTIMODAL_FALLBACK = "google/gemini-3.1-flash-lite"


# The one config map. Add a data-type = one entry here. status 'ready' = build now.
LANES: dict[str, dict[str, Any]] = {
    "x": {
        "label": "X posts", "icon": "𝕏", "kind": "tweet", "child_table": "x",
        "model": MULTIMODAL_MODEL, "fallback_model": MULTIMODAL_FALLBACK,
        "multimodal": True, "grain": "post", "status": "ready",
        "fields": ["annotation_version", "key_points", "content_type", "extracted_text",
                   "media_descriptions", "media_ocr", "visual_data", "repos", "domains",
                   "claim", "evidence_summary", "visual_detail_score", "ocr_present",
                   "packet_coverage_score", "quality_flags", "needs_retry", "retry_reason",
                   "comment_evidence"],
        "label_field": "content_type",
        "label_vocab": ["news", "tool", "opinion", "thread", "promo", "personal"],
        "viewer_columns": ["gist", "type", "fields.evidence_summary", "fields.media_descriptions",
                           "fields.media_ocr", "fields.extracted_text",
                           "fields.visual_detail_score", "confidence"],
    },
    "charts": {
        "label": "Charts", "icon": "📊", "kind": "chart", "child_table": "charts",
        "model": MULTIMODAL_MODEL, "fallback_model": MULTIMODAL_FALLBACK,
        "multimodal": True, "grain": "chart", "status": "ready",
        "fields": ["chart_type", "visible_text", "visual_description", "axes", "legend",
                   "units", "data_points", "key_finding", "signal", "trend", "source_text"],
        "label_field": "chart_type",
        "label_vocab": ["screenshot", "bar-chart", "line-chart", "photo-of-chart", "diagram",
                        "scientific-figure", "market-chart", "map-like-chart", "dashboard"],
        "viewer_columns": ["gist", "type", "tags", "confidence"],
    },
    "maps": {
        "label": "Maps", "icon": "🗺️", "kind": "map", "child_table": "maps",
        "model": MULTIMODAL_MODEL, "fallback_model": MULTIMODAL_FALLBACK,
        "multimodal": True, "grain": "map", "status": "ready",
        "fields": ["visible_text", "visual_description", "legend", "regions", "symbols",
                   "inferred_place", "map_form", "subject", "features"],
        "label_field": "map_form",
        "label_vocab": ["map/visualization", "thematic infographic map", "physical/topographic map",
                        "route/planning map", "satellite/screenshot map", "historical map"],
        "viewer_columns": ["gist", "type", "tags", "entities", "confidence"],
    },
    "aichats": {
        "label": "AI chats", "icon": "💬", "kind": "agent_session", "child_table": "aichats",
        "model": TEXT_MODEL, "fallback_model": "deepseek/deepseek-v3.2",
        "multimodal": False, "grain": "chat", "status": "ready",
        "fields": ["key_points", "intent", "decisions", "action_items", "tools_mentioned",
                   "files_mentioned", "cost_summary", "open_questions", "source_timeline",
                   "message_evidence", "tool_events", "model_token_usage", "confidence_notes"],
        "label_field": "intent",
        "label_vocab": ["planning", "debugging", "research", "decision", "rant"],
        "viewer_columns": ["gist", "type", "tags", "confidence"],
    },
    "meetings": _lane(
        label="Meetings", icon="🎬", kind="meeting", child_table="meetings",
        model=TEXT_MODEL, grain="meeting",
        fields=["transcript_summary", "topics", "decisions", "action_items",
                "participants", "notable_quotes", "artifacts", "risks",
                "timestamped_summary", "speaker_turns", "screenshot_observations",
                "source_artifacts", "confidence_notes", "timeline_entries"],
        label_field="meeting_type",
        label_vocab=["planning", "review", "debugging", "decision", "demo", "operations"],
    ),
    "communications": _lane(
        label="Communications", icon="✉️", kind="communication", child_table="communications",
        model=TEXT_MODEL, grain="message/thread",
        fields=["conversation_summary", "user_requests", "response_needed", "attachments",
                "referenced_items", "action_items", "sentiment"],
        label_field="communication_type",
        label_vocab=["request", "update", "question", "command", "reply", "note"],
    ),
    "finances": _lane(
        label="Finances", icon="💳", kind="finance", child_table="finances",
        model=TEXT_MODEL, grain="transaction",
        fields=["merchant", "category", "cashflow", "manual_tags", "recurring_signal",
                "notes", "anomaly", "related_people_orgs"],
        label_field="transaction_type",
        label_vocab=["food", "travel", "housing", "transfer", "income", "subscription",
                     "shopping", "cash", "fees", "unknown"],
    ),
    "media": _lane(
        label="Media", icon="🖼️", kind="media", child_table="media",
        model=MULTIMODAL_MODEL, fallback_model=MULTIMODAL_FALLBACK, multimodal=True, grain="asset",
        fields=["visible_text", "visual_description", "media_type", "subjects", "objects",
                "location_hints", "source_context", "quality_flags"],
        label_field="media_type",
        label_vocab=["screenshot", "photo", "diagram", "chart", "map", "document",
                     "audio", "video", "proof"],
    ),
    "articles": _lane(
        label="Articles", icon="📰", kind="article", child_table="articles",
        model=TEXT_MODEL, grain="article",
        fields=["title", "source_text", "claims", "entities_mentioned", "topic",
                "summary", "links", "stance"],
        label_field="article_type",
        label_vocab=["essay", "reference", "news", "profile", "timeline", "guide", "note"],
    ),
    "youtube": _lane(
        label="YouTube", icon="▶️", kind="youtube", child_table="youtube",
        model=TEXT_MODEL, grain="video",
        fields=["transcript_summary", "key_points", "topics", "people_orgs", "links",
                "visual_context", "action_items"],
        label_field="video_type",
        label_vocab=["demo", "tutorial", "talk", "news", "reference", "entertainment"],
    ),
    "switchboard": _lane(
        label="Switchboard", icon="🔀", kind="task", child_table="switchboard",
        model=TEXT_MODEL, grain="task",
        fields=["task_summary", "status", "decisions", "blockers", "dependencies",
                "next_steps", "owner_context"],
        label_field="task_type",
        label_vocab=["done", "active", "pending", "blocked", "decision", "follow_up"],
    ),
    "agentops": _lane(
        label="Agent Ops", icon="🛠️", kind="agentops_note", child_table="agentops",
        model=TEXT_MODEL, grain="ops note",
        fields=["note_summary", "decision", "broken_edges", "tasks", "affected_files",
                "evidence_refs", "follow_up"],
        label_field="ops_type",
        label_vocab=["closeout", "audit", "plan", "proof", "bug", "decision", "feedback"],
    ),
    "notes": _lane(
        label="Notes", icon="🖊️", kind="note", child_table="notes",
        model=MULTIMODAL_MODEL, fallback_model=MULTIMODAL_FALLBACK, multimodal=True,
        grain="note", status="later",
        fields=["visible_text", "handwriting_confidence", "visual_description",
                "topics", "action_items", "source_context"],
        label_field="note_type",
        label_vocab=["handwritten", "typed", "screenshot_note", "document", "unknown"],
    ),
}

for _lane_cfg in LANES.values():
    _lane_cfg["fields"] = _with_common_fields(_lane_cfg.get("fields", []))


# ----------------------------------------------------------------------------- profiles
def _registry_override(conn, child_table: str) -> dict[str, Any]:
    """Read the per-type annotation override stored in the table-level registry row."""
    try:
        row = conn.execute(
            "SELECT metadata_json FROM suite_data_registry "
            "WHERE registry_level='table' AND child_table=?",
            (child_table,),
        ).fetchone()
    except Exception:
        return {}
    if not row:
        return {}
    raw = row[0] if not isinstance(row, dict) else row.get("metadata_json")
    try:
        return (json.loads(raw or "{}") or {}).get("annotation_profile", {}) or {}
    except Exception:
        return {}


def effective_profile(conn, type_key: str) -> dict[str, Any]:
    base = dict(LANES[type_key])
    base["prompt"] = PROMPTS.get(type_key, "")
    base.update(_registry_override(conn, base["child_table"]))
    base["fields"] = _with_common_fields(base.get("fields", []))
    if type_key == "x" and X_PROMPT_VERSION not in str(base.get("prompt") or ""):
        base["prompt"] = PROMPTS["x"]
        base["fields"] = _with_common_fields(LANES["x"]["fields"])
    return base


def profile_set(conn, type_key: str, patch: dict[str, Any]) -> dict[str, Any]:
    """Persist an override (prompt/model/...) into the table-level registry metadata_json."""
    if type_key not in LANES:
        raise KeyError(type_key)
    child_table = LANES[type_key]["child_table"]
    row = conn.execute(
        "SELECT metadata_json FROM suite_data_registry "
        "WHERE registry_level='table' AND child_table=?",
        (child_table,),
    ).fetchone()
    raw = (row[0] if row and not isinstance(row, dict) else (row or {}).get("metadata_json")) if row else "{}"
    meta = {}
    try:
        meta = json.loads(raw or "{}") or {}
    except Exception:
        meta = {}
    prof = meta.get("annotation_profile", {}) or {}
    existing_models = prof.get("models") if isinstance(prof.get("models"), dict) else {}
    prof.update(_profile_patch(type_key, patch, existing_models=existing_models))
    meta["annotation_profile"] = prof
    conn.execute(
        "UPDATE suite_data_registry SET metadata_json=?, updated_at=? "
        "WHERE registry_level='table' AND child_table=?",
        (json.dumps(meta), _now(), child_table),
    )
    try:
        conn.commit()
    except Exception:
        pass
    return effective_profile(conn, type_key)


def _profile_patch(type_key: str, patch: dict[str, Any], *, existing_models: dict[str, str] | None = None) -> dict[str, Any]:
    """Keep profile edits inside the annotation contract: no ad-hoc field sprawl."""
    out: dict[str, Any] = {}
    if "prompt" in patch:
        out["prompt"] = str(patch.get("prompt") or "")[:6000]
    if "model" in patch:
        out["model"] = str(patch.get("model") or "").strip()
    if "models" in patch and isinstance(patch["models"], dict):
        merged = dict(existing_models or {})
        for gate_key, model_id in patch["models"].items():
            merged[str(gate_key)] = str(model_id or "").strip()
        for gate_key in patch.get("remove_model_gates") or []:
            merged.pop(str(gate_key), None)
        out["models"] = {k: v for k, v in merged.items() if v}
    elif patch.get("remove_model_gates") and existing_models:
        out["models"] = {k: v for k, v in existing_models.items() if k not in set(patch["remove_model_gates"])}
    if "fields" in patch and isinstance(patch["fields"], list):
        allowed = set(LANES[type_key]["fields"])
        out["fields"] = [str(field) for field in patch["fields"] if str(field) in allowed]
    if "viewer_columns" in patch and isinstance(patch["viewer_columns"], list):
        allowed_view = set(LANES[type_key]["viewer_columns"]) | set(ENVELOPE_KEYS)
        out["viewer_columns"] = [str(col) for col in patch["viewer_columns"] if str(col) in allowed_view]
    return out


# ----------------------------------------------------------------------------- overview
def overview(conn) -> dict[str, Any]:
    kinds = [L["kind"] for L in LANES.values()]
    threshold = (datetime.now(UTC) - timedelta(days=7)).isoformat()
    placeholders = ",".join("?" for _ in kinds)
    rows = conn.execute(
        f"SELECT kind, count(*) AS total, "
        f"SUM(CASE WHEN annotation_json <> '{{}}' THEN 1 ELSE 0 END) AS annotated, "
        f"SUM(CASE WHEN annotation_json = '{{}}' AND happened_at >= ? THEN 1 ELSE 0 END) AS new_count "
        f"FROM palimpsest WHERE kind IN ({placeholders}) GROUP BY kind",
        (threshold, *kinds),
    ).fetchall()
    by_kind = {}
    for r in rows:
        d = r if isinstance(r, dict) else {"kind": r[0], "total": r[1], "annotated": r[2], "new_count": r[3]}
        by_kind[d["kind"]] = d
    spend = ledger_summary()
    types = []
    for key, L in LANES.items():
        d = by_kind.get(L["kind"], {})
        total = int(d.get("total") or 0)
        annotated = int(d.get("annotated") or 0)
        new_count = int(d.get("new_count") or 0)
        prof = effective_profile(conn, key)
        types.append({
            "type": key, "label": L["label"], "icon": L["icon"], "status": L["status"],
            "model": prof.get("model"), "models": prof.get("models") or {}, "multimodal": L["multimodal"], "grain": L["grain"],
            "total": total, "annotated": annotated, "unannotated": total - annotated,
            "new": new_count, "coverage": round(100.0 * annotated / total, 1) if total else 0.0,
            "prompt": prof.get("prompt", ""), "fields": prof.get("fields", []),
            "viewer_columns": prof.get("viewer_columns", []),
            "label_field": L.get("label_field", "type"),
            "label_vocab": L.get("label_vocab", []),
            "spend_usd": round(float(spend.get("by_type", {}).get(key, 0.0)), 4),
        })
    return {
        "schema_version": "suite-annotation-overview-v1",
        "generated_at": _now(),
        "envelope_keys": list(ENVELOPE_KEYS),
        "contract": ANNOTATION_CONTRACT,
        "cap_usd": float(spend.get("cap_usd") or spend_cap_usd()),
        "spend_config": spend_config(),
        "spend_total_usd": round(float(spend.get("total", 0.0)), 4),
        "provider_limit": provider_limit_status(),
        "types": types,
    }


def diagnostics(conn) -> dict[str, Any]:
    """Read-only storage audit: prove one logical item = one canonical (father) row, and
    surface where the child evidence table is over-exploded. No writes, no model calls."""
    excessive_threshold = 12
    lanes = []
    for type_key, L in LANES.items():
        kind, tbl = L["kind"], L["child_table"]
        father_n = _scalar(conn, "SELECT count(*) FROM palimpsest WHERE kind=?", (kind,))
        try:
            rows = conn.execute(
                f"SELECT palimpsest_id, count(*) AS c FROM {tbl} GROUP BY palimpsest_id",
            ).fetchall()
        except Exception:
            rows = []
        counts = [int((r["c"] if isinstance(r, dict) else r[1]) or 0) for r in rows]
        total_children = sum(counts)
        try:
            missing_type_id = _scalar(
                conn,
                f"SELECT count(*) FROM {tbl} WHERE COALESCE(metadata_json,'') NOT LIKE '%row_type_registry_id%'",
            )
        except Exception:
            missing_type_id = -1
        lanes.append({
            "type": type_key,
            "logical_father_rows": father_n,
            "child_evidence_rows": total_children,
            "fathers_with_children": len(counts),
            "children_per_father_avg": round(total_children / len(counts), 2) if counts else 0.0,
            "children_per_father_max": max(counts) if counts else 0,
            "excessive_children_fathers": sum(1 for c in counts if c > excessive_threshold),
            "child_rows_missing_type_id": missing_type_id,
        })
    return {
        "schema_version": "suite-annotation-diagnostics-v1",
        "generated_at": _now(),
        "contract": "father=one canonical row per logical item; children=bounded evidence; raw=provenance only",
        "excessive_children_threshold": excessive_threshold,
        "lanes": lanes,
    }


def _scalar(conn, sql: str, params: tuple = ()) -> int:
    row = (conn.execute(sql, params) if params else conn.execute(sql)).fetchone()
    if row is None:
        return 0
    value = row[0] if not isinstance(row, dict) else list(row.values())[0]
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _sample_field_value(field: str) -> Any:
    array_names = {
        "key_points", "repos", "domains", "visible_text", "data_points", "regions",
        "symbols", "features", "decisions", "action_items", "tools_mentioned",
        "files_mentioned", "open_questions", "topics", "participants", "notable_quotes",
        "artifacts", "risks", "user_requests", "attachments", "referenced_items",
        "manual_tags", "related_people_orgs", "subjects", "objects", "location_hints",
        "quality_flags", "claims", "entities_mentioned", "links", "people_orgs",
        "blockers", "dependencies", "next_steps", "broken_edges", "tasks",
        "affected_files", "evidence_refs", "follow_up", "evidence", "source_anchors",
        "quality_notes", "knowledge_gaps", "teaching_notes", "source_timeline", "message_evidence", "tool_events",
        "confidence_notes", "timestamped_summary", "speaker_turns",
        "screenshot_observations", "source_artifacts",
    }
    if field == "sentiment":
        return "neutral"
    if field in array_names or field.endswith("s"):
        return [f"<{field} item>"]
    if field in {"cost_summary", "legend", "axes"}:
        return {"summary": f"<{field}>"}
    return f"<{field}>"


def preview(type_key: str) -> dict[str, Any]:
    """A sample of the envelope this type's pass will produce (illustrative, no model call)."""
    L = LANES[type_key]
    sample = {
        "v": ENVELOPE_VERSION, "by": "sample", "model": L["model"], "at": _now(),
        "confidence": 0.0, "gist": f"<one-line {L['label'].lower()} summary>", "type": "<class>",
        "tags": ["<tag>"], "entities": [{"kind": "<kind>", "value": "<value>"}],
        "safety": {"privacy": "private", "nsfw": False, "flags": []},
        "fields": {field: _sample_field_value(field) for field in L["fields"]},
    }
    return {
        "schema_version": "suite-annotation-preview-v1",
        "type": type_key,
        "profile": {
            "label": L["label"],
            "model": L["model"],
            "fallback_model": L.get("fallback_model", ""),
            "multimodal": bool(L["multimodal"]),
            "grain": L["grain"],
            "prompt": PROMPT_ENVELOPE + "\n\n" + PROMPTS.get(type_key, ""),
            "fields": list(L["fields"]),
            "label_field": L.get("label_field", "type"),
            "label_vocab": list(L.get("label_vocab", [])),
        },
        "input_format": {
            "packet_keys": ["row_id", "row_type", "source_type", "data_id", "mother_registry_id",
                            "father_id", "source_packet", "text_body", "metadata_json", "media_refs",
                            "external_refs", "raw_evidence_refs", "prior_annotation", "token_estimate"],
            "identity_keys": list(CANONICAL_IDENTITY_FIELDS),
            "media": f"up to {MAX_MODEL_IMAGES} local image refs sent in the same OpenRouter message as the text packet",
            "boundary": "packet is built before the model loop; no relationship building in this pass",
        },
        "output_format": {
            "fixed_envelope_keys": list(ENVELOPE_KEYS),
            "common_enrichment_fields": list(COMMON_ENRICHMENT_FIELDS),
            "lane_owned_fields": list(L["fields"]),
            "limits": ENVELOPE_LIMITS,
        },
        "latency_log": str(RUN_LEDGER_PATH.relative_to(Path(__file__).resolve().parents[3])),
        "envelope": sample,
    }


# ----------------------------------------------------------------------------- packet builder
# Canonical storage contract that annotation consumes (read layer):
#   father  = ONE canonical row per logical item (the palimpsest spine row).
#   mother  = the logical thing, via its suite_data_registry row_type id.
#   children = bounded supporting assets/evidence only; granular source rows are
#             referenced as raw_evidence_refs (provenance), never separate product rows.
CANONICAL_IDENTITY_FIELDS = (
    "row_id", "row_type", "source_type", "source_id", "source_uri", "data_id",
    "mother_registry_id", "father_id",
)

SOURCE_PACKET_SCHEMA_VERSION = "suite-annotation-source-packet-v1"
SOURCE_REF_COLUMNS = (
    "palimpsest_id", "row_type", "source_lane_id", "source_family", "source_provider",
    "source_record_id", "source_event_id", "source_artifact_id", "source_artifact_path",
    "source_artifact_sha256", "source_artifact_size_bytes", "source_artifact_mtime",
    "event_at", "happened_at", "captured_at", "content_hash", "parent_content_hash",
    "consumption_lane_id", "sync_status", "parse_status", "machine_accessible",
)
ARTIFACT_PATH_KEYS = (
    "source_artifact_path", "source_path", "stored_path", "original_path", "image_path",
    "path", "poster_path", "transcript_path", "transcript_json_path", "manifest",
)


def build_packet(conn, palimpsest_id: str, type_key: str) -> dict[str, Any]:
    """Build the ONE canonical (father) annotation row for a logical item.

    Comments, replies, thread context, link enrichment and metrics are NESTED into
    this single row's metadata_json; media are media_refs[]; external links are
    external_refs[]; the granular source rows are referenced as raw_evidence_refs
    (provenance only). The model receives exactly ONE canonical row per logical item —
    never a dump of every comment/ref/page/metric as separate rows.
    """
    L = LANES[type_key]
    spine = conn.execute(
        "SELECT palimpsest_id, kind, category, subcategory, feature_key, tool_key, "
        "title, summary, body_text, full_text, thread_text, source_system, source_table, "
        "source_record_id, source_path, happened_at, captured_at, tags_json, links_json, "
        "connections_json, events_json, checks_json, metadata_json, annotation_json "
        "FROM palimpsest WHERE palimpsest_id=?",
        (palimpsest_id,),
    ).fetchone()
    if spine is None:
        raise KeyError(palimpsest_id)
    spine_cols = (
        "palimpsest_id", "kind", "category", "subcategory", "feature_key", "tool_key",
        "title", "summary", "body_text", "full_text", "thread_text", "source_system",
        "source_table", "source_record_id", "source_path", "happened_at", "captured_at",
        "tags_json", "links_json", "connections_json", "events_json", "checks_json",
        "metadata_json", "annotation_json",
    )
    s = _row_to_dict(spine, spine_cols)
    children = conn.execute(
        f"SELECT * FROM {L['child_table']} WHERE palimpsest_id=? ORDER BY event_at, happened_at",
        (palimpsest_id,),
    ).fetchall()
    child_rows = [_row_to_dict(c) for c in children]
    _validate_child_mothers(child_rows)                       # provenance integrity (raises if broken)
    meta = _safe_json(s.get("metadata_json"))
    if not isinstance(meta, dict):
        meta = {}
    media_refs = list(dict.fromkeys([
        *_metadata_media_paths(meta),
        *_collect_media(child_rows),
    ]))[:6]
    body = "\n\n".join(
        part for part in (
            s.get("full_text") or s.get("body_text") or s.get("summary") or s.get("title") or "",
            s.get("thread_text") or "",
        )
        if str(part or "").strip()
    )
    nested = _nested_evidence(type_key, child_rows)           # comments/thread/link_enrichment/metrics
    external_refs = _external_refs(child_rows)
    raw_evidence_refs = _raw_evidence_refs(child_rows, limit=64)
    source_packet = _source_packet(
        type_key=type_key,
        spine=s,
        child_rows=child_rows,
        meta=meta,
        text_body=body,
        media_refs=media_refs,
        external_refs=external_refs,
        raw_evidence_refs=raw_evidence_refs,
    )
    metadata_json = {k: v for k, v in meta.items() if k not in {"refs", "local_paths"}}
    metadata_json.update(_parent_context(s))
    metadata_json.update(nested)                              # nest evidence INTO the one canonical row
    canonical = {
        "row_id": palimpsest_id,
        "row_type": type_key,
        "source_type": s.get("kind"),
        "source_id": _source_id(meta, s),
        "source_uri": _source_uri(meta, s),
        "data_id": _data_id(meta, s, palimpsest_id),
        "mother_registry_id": _item_mother_id(child_rows),
        "father_id": palimpsest_id,
        "title_or_entity": s.get("title"),
        "source_created_at": s.get("happened_at"),
        "source_packet": source_packet,
        "text_body": body,
        "metadata_json": metadata_json,
        "media_refs": media_refs,
        "external_refs": external_refs,
        "raw_evidence_refs": raw_evidence_refs,
        "prior_annotation": _safe_json(s.get("annotation_json")),
    }
    canonical["evidence_counts"] = {
        "logical_item_count": 1,
        "child_evidence_rows": len(child_rows),
        "media_ref_count": len(media_refs),
        "external_ref_count": len(external_refs),
        "raw_evidence_ref_count": len(child_rows),
        "nested_comment_count": len(nested.get("comments") or []),
    }
    canonical["token_estimate"] = _rough_tokens(json.dumps(canonical, default=str, ensure_ascii=False))
    return canonical


def _source_packet(
    *,
    type_key: str,
    spine: dict[str, Any],
    child_rows: list[dict[str, Any]],
    meta: dict[str, Any],
    text_body: str,
    media_refs: list[str],
    external_refs: list[dict[str, Any]],
    raw_evidence_refs: list[dict[str, Any]],
) -> dict[str, Any]:
    child_refs = [_child_source_ref(row) for row in child_rows[:64]]
    artifact_paths = _unique_truthy([
        *_metadata_artifact_paths(meta),
        *media_refs,
        *[
            str(row.get(key) or "")
            for row in child_rows
            for key in ARTIFACT_PATH_KEYS
            if str(row.get(key) or "").strip()
        ],
    ])[:48]
    child_event_times = _unique_truthy([
        str(row.get("event_at") or row.get("happened_at") or row.get("captured_at") or "")
        for row in child_rows
    ])
    source_lane_ids = _unique_truthy([
        str(meta.get("source_lane_id") or ""),
        *[str(row.get("source_lane_id") or "") for row in child_rows],
    ])
    source_providers = _unique_truthy([
        str(meta.get("source_provider") or spine.get("source_system") or ""),
        *[str(row.get("source_provider") or "") for row in child_rows],
    ])
    source_families = _unique_truthy([
        *[str(row.get("source_family") or "") for row in child_rows],
    ])
    parent_hashes = _unique_truthy([str(row.get("parent_content_hash") or "") for row in child_rows])
    child_hashes = _unique_truthy([str(row.get("content_hash") or "") for row in child_rows])
    artifact_hashes = _unique_truthy([
        str(row.get("source_artifact_sha256") or row.get("image_sha256") or "")
        for row in child_rows
    ])
    source_packet = {
        "schema_version": SOURCE_PACKET_SCHEMA_VERSION,
        "provenance": {
            "source_system": spine.get("source_system") or "",
            "source_table": spine.get("source_table") or LANES[type_key]["child_table"],
            "source_record_id": spine.get("source_record_id") or "",
            "source_path": spine.get("source_path") or "",
            "source_lane_ids": source_lane_ids,
            "source_families": source_families,
            "source_providers": source_providers,
            "source_id": _source_id(meta, spine),
            "source_uri": _source_uri(meta, spine),
        },
        "identity": {
            "row_id": spine.get("palimpsest_id") or "",
            "palimpsest_id": spine.get("palimpsest_id") or "",
            "father_id": spine.get("palimpsest_id") or "",
            "mother_registry_id": _item_mother_id(child_rows),
            "child_table": LANES[type_key]["child_table"],
            "row_type": type_key,
            "source_type": spine.get("kind") or "",
            "data_id": _data_id(meta, spine, str(spine.get("palimpsest_id") or "")),
            "child_ids": _unique_truthy([str(ref.get("child_id") or "") for ref in child_refs])[:64],
            "source_record_ids": _unique_truthy([str(ref.get("source_record_id") or "") for ref in child_refs])[:64],
        },
        "timestamps": {
            "source_created_at": spine.get("happened_at") or "",
            "happened_at": spine.get("happened_at") or "",
            "captured_at": spine.get("captured_at") or "",
            "child_event_at_min": min(child_event_times) if child_event_times else "",
            "child_event_at_max": max(child_event_times) if child_event_times else "",
            "source_artifact_mtimes": _unique_truthy([str(row.get("source_artifact_mtime") or "") for row in child_rows])[:24],
        },
        "hashes": {
            "text_body_sha256": _sha256_text(text_body),
            "parent_content_hashes": parent_hashes[:24],
            "child_content_hashes": child_hashes[:64],
            "source_artifact_sha256s": artifact_hashes[:24],
        },
        "artifacts": {
            "media_refs": media_refs[:12],
            "artifact_paths": artifact_paths,
            "artifact_ids": _unique_truthy([str(row.get("source_artifact_id") or "") for row in child_rows])[:48],
            "external_refs": external_refs[:24],
        },
        "child_rows": child_refs,
        "raw_evidence_refs": raw_evidence_refs[:64],
        "lane_detail": _lane_source_detail(type_key, spine, child_rows, meta, media_refs),
    }
    return _truncate_source_packet(source_packet)


def _child_source_ref(row: dict[str, Any]) -> dict[str, Any]:
    meta = _safe_json(row.get("metadata_json"))
    if not isinstance(meta, dict):
        meta = {}
    mother = meta.get("mother_registry") if isinstance(meta.get("mother_registry"), dict) else {}
    ref = {key: row.get(key) for key in SOURCE_REF_COLUMNS if row.get(key) not in (None, "")}
    ref.update({
        "child_id": row.get("x_id") or row.get("aichat_id") or row.get("meeting_id") or row.get("media_id")
        or row.get("child_id") or row.get("source_record_id") or "",
        "row_type_registry_id": meta.get("row_type_registry_id") or "",
        "mother_registry_id": mother.get("registry_id") or "",
        "parent_palimpsest_id": meta.get("parent_palimpsest_id") or "",
        "source_fact_id": meta.get("source_fact_id") or "",
    })
    return {key: value for key, value in ref.items() if value not in (None, "", [], {})}


def _lane_source_detail(
    type_key: str,
    spine: dict[str, Any],
    child_rows: list[dict[str, Any]],
    meta: dict[str, Any],
    media_refs: list[str],
) -> dict[str, Any]:
    if type_key == "meetings":
        return _meeting_source_detail(spine, child_rows, meta, media_refs)
    if type_key == "aichats":
        return _aichat_source_detail(child_rows)
    return {
        "child_row_type_counts": dict(sorted(_count_by(child_rows, "row_type").items())),
        "source_lane_ids": _unique_truthy([str(row.get("source_lane_id") or "") for row in child_rows]),
        "source_providers": _unique_truthy([str(row.get("source_provider") or "") for row in child_rows]),
    }


def _meeting_source_detail(
    spine: dict[str, Any],
    child_rows: list[dict[str, Any]],
    meta: dict[str, Any],
    media_refs: list[str],
) -> dict[str, Any]:
    meeting_id = str(meta.get("meeting_id") or spine.get("source_record_id") or "").strip()
    manifest_path = _first_existing_path(meta.get("manifest"), spine.get("source_path"))
    manifest_payload = _read_json_file(manifest_path)
    manifest = manifest_payload if isinstance(manifest_payload, dict) else {}
    artifacts = manifest.get("artifacts") if isinstance(manifest.get("artifacts"), dict) else {}
    counts = manifest.get("counts") if isinstance(manifest.get("counts"), dict) else {}
    if not counts and isinstance(manifest.get("manifest_summary"), dict):
        counts = manifest["manifest_summary"].get("counts") if isinstance(manifest["manifest_summary"].get("counts"), dict) else {}
    transcript_path = _first_existing_path(
        artifacts.get("speaker_transcript_text"),
        artifacts.get("transcript_text"),
        artifacts.get("transcript_mlx_text"),
    )
    transcript_json_path = _first_existing_path(
        artifacts.get("speaker_source_json"),
        artifacts.get("transcript_json"),
        artifacts.get("transcript_mlx_json"),
    )
    turns_path = _first_existing_path(artifacts.get("speaker_turns_jsonl"))
    speaker_summary_path = _first_existing_path(artifacts.get("speaker_summary_json"))
    speaker_summary_payload = _read_json_file(speaker_summary_path)
    speaker_summary = speaker_summary_payload if isinstance(speaker_summary_payload, dict) else {}
    speaker_turns = _read_jsonl_sample(turns_path, limit=10)
    screenshots = _meeting_screenshots(artifacts)
    return {
        "meeting_id": meeting_id,
        "manifest_path": str(manifest_path) if manifest_path else "",
        "manifest_status": manifest.get("status") or meta.get("status") or "",
        "counts": counts or meta.get("counts") or {},
        "artifacts": _artifact_summary(artifacts),
        "transcript": {
            "path": str(transcript_path) if transcript_path else "",
            "json_path": str(transcript_json_path) if transcript_json_path else "",
            "snippet": _read_text_snippet(transcript_path, 5000),
        },
        "speaker": {
            "summary_path": str(speaker_summary_path) if speaker_summary_path else "",
            "turns_path": str(turns_path) if turns_path else "",
            "engine": speaker_summary.get("engine") or "",
            "status": speaker_summary.get("status") or ("ok" if speaker_turns else ""),
            "speaker_labels": speaker_summary.get("speaker_labels") if isinstance(speaker_summary.get("speaker_labels"), list) else [],
            "speaker_count": speaker_summary.get("speaker_count") or len(speaker_summary.get("speaker_labels") or []),
            "turn_count": speaker_summary.get("turn_count") or len(speaker_turns),
            "speaker_label_policy": speaker_summary.get("speaker_label_policy") or "",
            "turns_sample": speaker_turns,
        },
        "screenshots": screenshots,
        "media_refs": media_refs[:12],
        "child_row_type_counts": dict(sorted(_count_by(child_rows, "row_type").items())),
    }


def _aichat_source_detail(child_rows: list[dict[str, Any]]) -> dict[str, Any]:
    ordered = sorted(
        child_rows,
        key=lambda row: (
            str(row.get("event_at") or row.get("happened_at") or row.get("created_at") or ""),
            _int_value(row.get("source_row_number")),
        ),
    )
    messages: list[dict[str, Any]] = []
    token_totals = {
        "input_tokens": 0,
        "output_tokens": 0,
        "reasoning_tokens": 0,
        "cached_input_tokens": 0,
        "cache_creation_input_tokens": 0,
        "cache_read_input_tokens": 0,
        "tool_tokens": 0,
        "total_tokens": 0,
    }
    for row in ordered:
        for key in token_totals:
            token_totals[key] += _int_value(row.get(key))
        if len(messages) >= 40:
            continue
        meta = _safe_json(row.get("content_json") or row.get("metadata_json"))
        text = str(row.get("content_text") or row.get("conversation_text") or row.get("summary") or row.get("title") or "")
        messages.append({
            "row_type": row.get("row_type") or "",
            "role": row.get("role") or "",
            "model": row.get("model") or "",
            "event_at": row.get("event_at") or row.get("happened_at") or "",
            "source_lane_id": row.get("source_lane_id") or "",
            "source_provider": row.get("source_provider") or "",
            "source_thread_id": row.get("source_thread_id") or row.get("source_chat_id") or "",
            "source_message_id": row.get("source_message_id") or "",
            "source_turn_id": row.get("source_turn_id") or "",
            "source_row_number": row.get("source_row_number") or "",
            "tool_name": row.get("tool_name") or "",
            "tool_provider": row.get("tool_provider") or "",
            "tokens": {
                "input": _int_value(row.get("input_tokens")),
                "output": _int_value(row.get("output_tokens")),
                "reasoning": _int_value(row.get("reasoning_tokens")),
                "cached_input": _int_value(row.get("cached_input_tokens")),
                "tool": _int_value(row.get("tool_tokens")),
                "total": _int_value(row.get("total_tokens")),
            },
            "text": _compact_text(text)[:1000],
            "source_metadata": _shallow_metadata(meta),
        })
    return {
        "thread_ids": _unique_truthy([
            str(row.get("source_thread_id") or row.get("source_chat_id") or row.get("aichat_chat_id") or "")
            for row in child_rows
        ]),
        "source_conversation_ids": _unique_truthy([
            str(row.get("source_conversation_id") or row.get("source_session_id") or "")
            for row in child_rows
        ]),
        "source_lanes": _unique_truthy([str(row.get("source_lane_id") or "") for row in child_rows]),
        "providers": _unique_truthy([str(row.get("source_provider") or "") for row in child_rows]),
        "models": _unique_truthy([str(row.get("model") or "") for row in child_rows]),
        "tools": _unique_truthy([
            " / ".join(part for part in (str(row.get("tool_provider") or ""), str(row.get("tool_name") or "")) if part)
            for row in child_rows
        ]),
        "token_totals": token_totals,
        "message_sample": messages,
        "message_count": sum(1 for row in child_rows if str(row.get("row_type") or "") == "message"),
        "token_receipt_count": sum(1 for row in child_rows if str(row.get("row_type") or "") in {"token_receipt", "model_usage"}),
        "child_row_type_counts": dict(sorted(_count_by(child_rows, "row_type").items())),
    }


def _artifact_summary(artifacts: Any) -> dict[str, Any]:
    if not isinstance(artifacts, dict):
        return {}
    keep: dict[str, Any] = {}
    for key, value in artifacts.items():
        if key in {
            "compressed_proxy", "smoke_proxy", "audio_wav", "frames_10s",
            "transcript_text", "transcript_json", "transcript_mlx_text",
            "transcript_mlx_json", "speaker_transcript_text", "speaker_turns_jsonl",
            "speaker_summary_json", "screenshots_index", "screenshots_mlx",
        }:
            keep[key] = value
    return keep


def _meeting_screenshots(artifacts: Any) -> list[dict[str, Any]]:
    if not isinstance(artifacts, dict):
        return []
    index_path = _first_existing_path(artifacts.get("screenshots_index"))
    rows: list[Any] = []
    payload = _read_json_file(index_path)
    if isinstance(payload, list):
        rows = payload
    elif isinstance(payload, dict):
        for key in ("screenshots", "items", "rows"):
            if isinstance(payload.get(key), list):
                rows = payload[key]
                break
    out: list[dict[str, Any]] = []
    for item in rows[:12]:
        if not isinstance(item, dict):
            continue
        out.append({
            "path": item.get("path") or item.get("image_path") or item.get("stored_path") or "",
            "timestamp": item.get("timestamp") or item.get("time") or item.get("at") or "",
            "second": item.get("second") or item.get("t") or item.get("offset_seconds") or "",
            "caption": item.get("caption") or item.get("summary") or "",
        })
    if out:
        return out
    screenshots_dir = _first_existing_path(artifacts.get("screenshots_mlx"))
    if screenshots_dir and screenshots_dir.is_dir():
        for path in sorted(screenshots_dir.iterdir())[:12]:
            if path.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}:
                out.append({"path": str(path), "timestamp": "", "second": "", "caption": ""})
    return out


def _metadata_artifact_paths(meta: Any) -> list[str]:
    if not isinstance(meta, dict):
        return []
    out: list[str] = []
    for key in ARTIFACT_PATH_KEYS:
        value = str(meta.get(key) or "").strip()
        if value:
            out.append(value)
    artifacts = meta.get("artifacts")
    if isinstance(artifacts, dict):
        for value in artifacts.values():
            if isinstance(value, str) and value.strip():
                out.append(value)
    return out


def _first_existing_path(*values: Any) -> Path | None:
    for value in values:
        text = str(value or "").strip()
        if not text:
            continue
        path = Path(text).expanduser()
        if path.exists():
            return path
        if not path.is_absolute():
            rooted = (ROOT / path).expanduser()
            if rooted.exists():
                return rooted
    return None


def _read_json_file(path: Path | None) -> Any:
    if not path or not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
    except (OSError, json.JSONDecodeError):
        return {}
    return payload


def _read_text_snippet(path: Path | None, limit: int) -> str:
    if not path or not path.is_file():
        return ""
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit] + ("...[truncated]" if len(text) > limit else "")


def _read_jsonl_sample(path: Path | None, *, limit: int) -> list[dict[str, Any]]:
    if not path or not path.is_file():
        return []
    out: list[dict[str, Any]] = []
    try:
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError:
        return out
    for line in lines:
        if len(out) >= limit:
            break
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(item, dict):
            continue
        out.append({
            "speaker": item.get("speaker") or item.get("label") or "",
            "start": item.get("start") or item.get("start_s") or item.get("start_seconds") or "",
            "end": item.get("end") or item.get("end_s") or item.get("end_seconds") or "",
            "text": _compact_text(item.get("text") or item.get("utterance") or "")[:500],
        })
    return out


def _truncate_source_packet(value: Any, *, depth: int = 0) -> Any:
    if isinstance(value, str):
        limit = 5000 if depth <= 2 else 1200
        return value[:limit] + ("...[truncated]" if len(value) > limit else "")
    if isinstance(value, list):
        max_items = 64 if depth <= 1 else 20
        return [_truncate_source_packet(item, depth=depth + 1) for item in value[:max_items]]
    if isinstance(value, dict):
        max_items = 80 if depth <= 1 else 40
        return {str(k): _truncate_source_packet(v, depth=depth + 1) for k, v in list(value.items())[:max_items]}
    return value


def _unique_truthy(values: list[Any]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for value in values:
        text = str(value or "").strip()
        if text and text not in seen:
            seen.add(text)
            out.append(text)
    return out


def _count_by(rows: list[dict[str, Any]], key: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for row in rows:
        value = str(row.get(key) or "unknown")
        out[value] = out.get(value, 0) + 1
    return out


def _sha256_text(text: Any) -> str:
    value = str(text or "")
    return hashlib.sha256(value.encode("utf-8")).hexdigest() if value else ""


def _int_value(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _collect_media(child_rows: list[dict]) -> list[str]:
    typed: list[str] = []
    fallback: list[str] = []
    out: list[str] = []
    for c in child_rows:
        row_type = str(c.get("row_type") or "")
        meta = _safe_json(c.get("metadata_json"))
        paths = _metadata_media_paths(meta)
        if row_type in {"image", "video"}:
            typed.extend(paths)
        elif row_type == "screenshot":
            if not _is_bad_screenshot(meta):
                fallback.extend(paths)
        else:
            out.extend(paths)
        for col in ("image_path", "stored_path", "source_artifact_path", "source_path"):
            v = str(c.get(col) or "").strip()
            if v and v.lower().endswith((".png", ".jpg", ".jpeg", ".webp", ".gif")):
                if row_type in {"image", "video"}:
                    typed.append(v)
                elif row_type == "screenshot":
                    if not _is_bad_screenshot(meta):
                        fallback.append(v)
                else:
                    out.append(v)
    return list(dict.fromkeys([*typed, *out, *fallback]))[:6]


def _metadata_media_paths(meta: Any) -> list[str]:
    paths: list[str] = []
    if not isinstance(meta, dict):
        return paths
    for key in ("path", "stored_path", "image_path", "poster_path", "sourcePath", "source_path", "original_path"):
        value = str(meta.get(key) or "").strip()
        if value:
            paths.append(value)
    public_src = str(meta.get("publicSrc") or "").strip()
    if public_src.startswith("/data/"):
        paths.append(str((PRATIKR_FRONTEND_ROOT / "public" / public_src.lstrip("/")).resolve()))
    local_paths = meta.get("local_paths")
    if isinstance(local_paths, list):
        paths.extend(str(item) for item in local_paths if str(item or "").strip())
    ref = meta.get("media_ref")
    if isinstance(ref, dict):
        for key in ("path", "stored_path", "image_path"):
            value = str(ref.get(key) or "").strip()
            if value:
                paths.append(value)
    refs = meta.get("refs")
    if isinstance(refs, list):
        for item in refs:
            if not isinstance(item, dict):
                continue
            for key in ("path", "stored_path", "image_path"):
                value = str(item.get(key) or "").strip()
                if value:
                    paths.append(value)
    return [
        path for path in paths
        if path.lower().endswith((".png", ".jpg", ".jpeg", ".webp", ".gif"))
    ]


def _is_bad_screenshot(meta: Any) -> bool:
    if not isinstance(meta, dict):
        return False
    ref = meta.get("media_ref")
    if isinstance(ref, dict):
        try:
            return int(ref.get("height") or 0) > 1200
        except Exception:
            return False
    return False


def _validate_child_mothers(child_rows: list[dict]) -> None:
    missing = []
    for row in child_rows:
        meta = _safe_json(row.get("metadata_json"))
        mother = meta.get("mother_registry") if isinstance(meta, dict) else {}
        if not isinstance(mother, dict):
            mother = {}
        required = (
            meta.get("row_type_registry_id") if isinstance(meta, dict) else "",
            meta.get("mother_row_type_registry_id") if isinstance(meta, dict) else "",
            mother.get("registry_id"),
            mother.get("registry_level"),
            mother.get("child_table"),
            mother.get("row_type"),
            meta.get("parent_palimpsest_id") if isinstance(meta, dict) else "",
            meta.get("source_fact_id") if isinstance(meta, dict) else "",
        )
        if any(not str(item or "").strip() for item in required):
            missing.append(f"{row.get('row_type') or '?'}:{row.get('source_record_id') or row.get('x_id') or '?'}")
    if missing:
        raise ValueError(f"packet child rows missing mother registry metadata: {', '.join(missing[:8])}")


def _x_child_ref(row: dict) -> dict[str, Any]:
    meta = _safe_json(row.get("metadata_json"))
    if not isinstance(meta, dict):
        meta = {}
    mother = meta.get("mother_registry") if isinstance(meta.get("mother_registry"), dict) else {}
    return {
        "child_id": row.get("x_id") or row.get("child_id") or "",
        "row_type": row.get("row_type") or "",
        "source_record_id": row.get("source_record_id") or "",
        "title": row.get("title") or "",
        "summary": row.get("summary") or "",
        "row_type_registry_id": meta.get("row_type_registry_id", ""),
        "mother_registry": mother,
        "metadata": _x_packet_metadata(meta),
    }


def _x_packet_metadata(meta: dict[str, Any]) -> dict[str, Any]:
    keep = {}
    for key in (
        "status_id",
        "comment_count",
        "self_reply_count",
        "thread_chunk_count",
        "preview",
        "source_url",
        "poster_url",
        "url",
        "domain",
        "owner",
        "repo",
        "repo_key",
        "storage",
        "exists",
        "local_paths",
        "media_ref",
        "refs",
        "snapshot",
        "post_chars",
        "link_count",
        "github_repo_count",
        "downloaded_image_count",
        "video_ref_count",
    ):
        if key in meta:
            keep[key] = meta[key]
    return keep


_X_LINK_GROUP = {
    "github_repo": "github_repos",
    "repo_snapshot": "repo_snapshots",
    "external_page": "external_pages",
    "page_snapshot": "page_snapshots",
}


def _nested_evidence(type_key: str, child_rows: list[dict]) -> dict[str, Any]:
    """Collapse granular evidence rows into nested fields ON the one canonical row.

    This is what makes one tweet = one row: comments/thread/links/metrics become nested
    JSON, not separate annotation/data rows."""
    if type_key != "x":
        return _generic_nested_evidence(child_rows)
    comments: list[dict[str, Any]] = []
    thread_context: list[dict[str, Any]] = []
    link_enrichment: dict[str, list] = {"github_repos": [], "repo_snapshots": [],
                                         "external_pages": [], "page_snapshots": []}
    metrics: dict[str, Any] = {}
    seq = 0
    for row in child_rows:
        rt = str(row.get("row_type") or "")
        ref = _x_child_ref(row)
        if rt == "comment":
            seq += 1
            comments.append({"sequence": seq, "child_id": ref["child_id"],
                             "text": ref.get("summary") or ref.get("title") or "",
                             "row_type_registry_id": ref.get("row_type_registry_id", "")})
        elif rt == "thread_context":
            thread_context.append({"child_id": ref["child_id"],
                                   "text": ref.get("summary") or ref.get("title") or ""})
        elif rt in _X_LINK_GROUP:
            link_enrichment[_X_LINK_GROUP[rt]].append(ref.get("metadata") or {})
        elif rt == "metric":
            for key, value in (ref.get("metadata") or {}).items():
                if key.endswith("_count") or key in {"post_chars"}:   # real metrics only
                    metrics.setdefault(key, value)
    nested: dict[str, Any] = {}
    if comments:
        nested["comments"] = comments
    if thread_context:
        nested["thread_context"] = thread_context
    pruned_links = {k: v for k, v in link_enrichment.items() if v}
    if pruned_links:
        nested["link_enrichment"] = pruned_links
    if metrics:
        nested["metrics"] = metrics
    return nested


def _generic_nested_evidence(child_rows: list[dict]) -> dict[str, Any]:
    """Small bounded evidence summary for non-X lanes, without dumping every child row."""
    if not child_rows:
        return {}
    evidence: list[dict[str, Any]] = []
    for row in child_rows[:12]:
        meta = _safe_json(row.get("metadata_json"))
        evidence.append({
            "child_id": row.get("source_record_id") or row.get("palimpsest_id") or "",
            "row_type": row.get("row_type") or "",
            "title": str(row.get("title") or "")[:300],
            "summary": str(row.get("summary") or row.get("body_preview") or "")[:800],
            "metadata": _shallow_metadata(meta),
        })
    return {
        "supporting_evidence": evidence,
        "supporting_evidence_total": len(child_rows),
    }


def _shallow_metadata(meta: Any) -> dict[str, Any]:
    if not isinstance(meta, dict):
        return {}
    keep: dict[str, Any] = {}
    for key in (
        "status", "source_fact_id", "meeting_id", "manifest", "artifacts", "media_type",
        "mime_type", "description", "user_tags", "merchant", "direction", "debit", "credit",
        "amount", "statement_filename", "sender", "room_id", "message_type", "media_count",
        "id", "url", "title", "annotation", "topic", "section", "model", "provider_total_tokens",
    ):
        if key in meta:
            keep[key] = meta[key]
    return keep


def _external_refs(child_rows: list[dict]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in child_rows:
        rt = str(row.get("row_type") or "")
        if rt not in {"external_page", "github_repo"}:
            continue
        meta = _safe_json(row.get("metadata_json"))
        url = str((meta.get("url") or meta.get("source_url") or "")).strip() if isinstance(meta, dict) else ""
        if url and url not in seen:
            seen.add(url)
            out.append({"kind": rt, "url": url,
                        "domain": str(meta.get("domain") or "") if isinstance(meta, dict) else ""})
    return out[:24]


def _raw_evidence_refs(child_rows: list[dict], *, limit: int = 64) -> list[dict[str, Any]]:
    """Provenance pointers to granular source rows — references only, never product rows."""
    out: list[dict[str, Any]] = []
    for row in child_rows[:limit]:
        meta = _safe_json(row.get("metadata_json"))
        mother = meta.get("mother_registry") if isinstance(meta, dict) and isinstance(meta.get("mother_registry"), dict) else {}
        out.append({
            "child_id": row.get("x_id") or row.get("child_id") or row.get("source_record_id") or "",
            "row_type": row.get("row_type") or "",
            "source_record_id": row.get("source_record_id") or "",
            "source_lane_id": row.get("source_lane_id") or "",
            "source_provider": row.get("source_provider") or "",
            "source_event_id": row.get("source_event_id") or "",
            "event_at": row.get("event_at") or row.get("happened_at") or "",
            "content_hash": row.get("content_hash") or "",
            "source_artifact_path": row.get("source_artifact_path") or "",
            "mother_registry_id": str(mother.get("registry_id") or ""),
        })
    return out


def _parent_context(spine: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key in (
        "category", "subcategory", "feature_key", "tool_key", "source_system",
        "source_table", "source_record_id", "source_path", "captured_at",
    ):
        value = spine.get(key)
        if value not in (None, ""):
            out[key] = value
    for key in ("tags_json", "links_json", "connections_json", "events_json", "checks_json"):
        parsed = _safe_json(spine.get(key))
        if parsed:
            out[key.replace("_json", "")] = parsed
    return out


def _source_id(meta: dict[str, Any], spine: dict[str, Any]) -> str:
    for key in ("status_id", "source_id", "id", "tweet_id", "source_fact_id",
                "transaction_id", "meeting_id", "event_id"):
        value = str(meta.get(key) or "").strip()
        if value:
            return value
    for key in ("source_record_id", "content_hash"):
        value = str(spine.get(key) or "").strip()
        if value:
            return value
    return ""


def _source_uri(meta: dict[str, Any], spine: dict[str, Any]) -> str:
    for key in ("source_url", "url", "permalink", "publicSrc", "sourcePath"):
        value = str(meta.get(key) or "").strip()
        if value:
            return value
    value = str(spine.get("source_path") or "").strip()
    if value:
        return value
    return ""


def _data_id(meta: dict[str, Any], spine: dict[str, Any], palimpsest_id: str) -> str:
    return _source_id(meta, spine) or str(palimpsest_id)


def _item_mother_id(child_rows: list[dict]) -> str:
    """The logical item's mother = its primary child's row_type registry id."""
    primary = {"post", "chart", "map", "chat"}
    fallback = ""
    for row in child_rows:
        meta = _safe_json(row.get("metadata_json"))
        mother = meta.get("mother_registry") if isinstance(meta, dict) and isinstance(meta.get("mother_registry"), dict) else {}
        mid = str(mother.get("registry_id") or "")
        if not mid:
            continue
        if str(row.get("row_type") or "") in primary:
            return mid
        fallback = fallback or mid
    return fallback


def _row_to_dict(row: Any, columns: tuple[str, ...] | None = None) -> dict[str, Any]:
    if isinstance(row, dict):
        return dict(row)
    try:
        return dict(row)
    except Exception:
        if columns:
            return {key: row[i] for i, key in enumerate(columns) if i < len(row)}
        return {str(i): value for i, value in enumerate(row)}


# ----------------------------------------------------------------------------- annotator
# Cooperative cancellation: an operator can ask a future run to stop AFTER the current
# item. The run loop checks this set between items; it never interrupts an in-flight call.
_CANCEL_REQUESTS: set[str] = set()


def request_cancel(run_id: str) -> bool:
    rid = str(run_id or "").strip()
    if rid:
        _CANCEL_REQUESTS.add(rid)
    return bool(rid)


def _sanitize_provider_error(error: str) -> str:
    text = str(error or "")
    text = re.sub(r"https://openrouter\.ai/[^\s\"'}]+", "OpenRouter key management URL", text)
    text = re.sub(r"sk-or-v1-[A-Za-z0-9]+", "sk-or-v1-[redacted]", text)
    return text


def _is_provider_limit_error(error: str) -> bool:
    text = str(error or "").lower()
    markers = (
        "key limit exceeded",
        "weekly limit",
        "rate limit",
        "quota",
        "insufficient credits",
        "openrouter http 402",
        "openrouter http 403",
        "openrouter http 429",
    )
    return any(marker in text for marker in markers)


def provider_limit_status(*, recent_minutes: int = 360) -> dict[str, Any]:
    """Recent provider/key quota limiter from the run ledger.

    OpenRouter credits can still be positive while a specific key has a weekly
    limit. The generation call is the authoritative surface for that condition,
    so runs should respect recent ledger evidence before queueing more paid work.
    """
    recent_minutes = max(1, int(recent_minutes or 360))
    latest: dict[str, Any] | None = None
    if RUN_LEDGER_PATH.exists():
        for raw in reversed(RUN_LEDGER_PATH.read_text(encoding="utf-8").splitlines()):
            try:
                row = json.loads(raw)
            except Exception:
                continue
            if not isinstance(row, dict):
                continue
            text = " ".join(str(row.get(key) or "") for key in ("error", "reason", "blocked_reason"))
            if not _is_provider_limit_error(text):
                continue
            ts_text = str(row.get("ts") or "")
            latest = {
                "ts": ts_text,
                "run_id": str(row.get("run_id") or ""),
                "type": str(row.get("type") or ""),
                "event": str(row.get("event") or ""),
                "reason": _sanitize_provider_error(text)[:500],
            }
            break
    if not latest:
        return {"blocked": False, "recent_minutes": recent_minutes}
    age_minutes: float | None = None
    try:
        parsed = datetime.fromisoformat(str(latest.get("ts") or ""))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        age_minutes = max(0.0, (datetime.now(UTC) - parsed.astimezone(UTC)).total_seconds() / 60.0)
    except Exception:
        age_minutes = None
    blocked = age_minutes is None or age_minutes <= recent_minutes
    latest.update({
        "blocked": blocked,
        "age_minutes": round(age_minutes, 2) if age_minutes is not None else None,
        "recent_minutes": recent_minutes,
        "blocked_until": (
            (datetime.now(UTC) + timedelta(minutes=max(0.0, recent_minutes - age_minutes))).strftime("%Y-%m-%dT%H:%M:%S")
            if blocked and age_minutes is not None
            else ""
        ),
    })
    return latest


REANNOTATION_MODES = ("stale", "weak")
WEAK_CONFIDENCE_DEFAULT = 0.75


def select_reannotation_candidates(
    conn,
    type_key: str,
    *,
    mode: str,
    limit: int = 0,
    confidence_below: float = WEAK_CONFIDENCE_DEFAULT,
    target_version: str | None = None,
) -> dict[str, Any]:
    """Pick already-annotated rows whose annotation should be redone.

    `stale`  - produced by an older prompt version: for x, annotation_version !=
               target_version; for every other lane, missing the v2 relational
               fields (search_phrases is the v2 marker).
    `weak`   — confidence below the threshold, or the packet-quality scores the
               lane's own quality gate would reject today.
    Returns counts plus the ordered candidate ids (weakest/oldest first).
    """
    if type_key not in LANES:
        raise ValueError(f"unknown type: {type_key}")
    if mode not in REANNOTATION_MODES:
        raise ValueError(f"unknown reannotation mode: {mode}")
    target_version = str(target_version or X_PROMPT_VERSION).strip() or X_PROMPT_VERSION
    if type_key == "x" and target_version not in {str(opt.get("id") or "") for opt in ANNOTATION_VERSION_OPTIONS}:
        raise ValueError(f"unknown annotation target version for x: {target_version}")
    L = LANES[type_key]
    rows = conn.execute(
        "SELECT palimpsest_id, annotation_json FROM palimpsest "
        "WHERE kind=? AND annotation_json IS NOT NULL AND annotation_json NOT IN ('', '{}') "
        "ORDER BY happened_at DESC",
        (L["kind"],),
    ).fetchall()
    scanned = 0
    scored: list[tuple[float, str, str]] = []  # (sort_key, reason, palimpsest_id)
    for row in rows:
        data = _row_to_dict(row, ("palimpsest_id", "annotation_json"))
        pid = str(data.get("palimpsest_id") or "")
        try:
            ann_obj = json.loads(str(data.get("annotation_json") or "{}"))
        except (TypeError, json.JSONDecodeError):
            ann_obj = {}
        if not isinstance(ann_obj, dict) or not ann_obj:
            continue
        scanned += 1
        fields = ann_obj.get("fields") if isinstance(ann_obj.get("fields"), dict) else {}
        confidence = ann_obj.get("confidence")
        confidence = float(confidence) if isinstance(confidence, (int, float)) else 0.0
        if mode == "stale":
            if type_key == "x":
                version = str(fields.get("annotation_version") or "").strip()
                if version != target_version:
                    scored.append((confidence, f"annotation_version {version or 'v0'}", pid))
            else:
                if "search_phrases" not in fields:
                    scored.append((confidence, "missing v2 relational fields", pid))
        else:  # weak
            if confidence < confidence_below:
                scored.append((confidence, f"confidence {confidence:.2f}", pid))
    scored.sort(key=lambda item: item[0])
    candidates = [{"palimpsest_id": pid, "reason": reason, "confidence": round(sort_key, 3)} for sort_key, reason, pid in scored]
    if limit:
        candidates = candidates[: int(limit)]
    return {
        "type": type_key,
        "mode": mode,
        "confidence_below": confidence_below if mode == "weak" else None,
        "annotated_scanned": scanned,
        "candidate_count": len(scored),
        "candidates": candidates,
        "current_x_version": X_PROMPT_VERSION,
        "target_version": target_version,
        "version_options": list(ANNOTATION_VERSION_OPTIONS),
    }


def _select_annotation_targets(
    conn,
    type_key: str,
    *,
    limit: int,
    target_ids: list[str] | None,
    save_as_version: bool,
) -> list[Any]:
    """Select exact rows or the next pending rows for annotation.

    `target_ids` is the controlled retry/sample path. It is intentionally explicit:
    existing annotated rows are skipped unless `save_as_version` is true, so a
    broad caller cannot silently replace v0/v1 work.
    """
    L = LANES[type_key]
    if not target_ids:
        return list(conn.execute(
            "SELECT palimpsest_id FROM palimpsest WHERE kind=? AND annotation_json='{}' "
            "ORDER BY happened_at DESC LIMIT ?",
            (L["kind"], int(limit)),
        ).fetchall())

    cleaned: list[str] = []
    seen: set[str] = set()
    for rid in target_ids:
        value = str(rid or "").strip()
        if value and value not in seen:
            cleaned.append(value)
            seen.add(value)
    if not cleaned:
        return []

    placeholders = ",".join("?" for _ in cleaned)
    rows = conn.execute(
        f"SELECT palimpsest_id, kind, annotation_json FROM palimpsest "
        f"WHERE palimpsest_id IN ({placeholders})",
        tuple(cleaned),
    ).fetchall()
    by_id: dict[str, dict[str, Any]] = {}
    for row in rows:
        data = _row_to_dict(row, ("palimpsest_id", "kind", "annotation_json"))
        by_id[str(data.get("palimpsest_id") or "")] = data

    missing = [rid for rid in cleaned if rid not in by_id]
    wrong_kind = [rid for rid in cleaned if rid in by_id and str(by_id[rid].get("kind") or "") != str(L["kind"])]
    annotated = [
        rid for rid in cleaned
        if rid in by_id and str(by_id[rid].get("annotation_json") or "{}").strip() != "{}"
    ]
    if missing or wrong_kind or (annotated and not save_as_version):
        parts: list[str] = []
        if missing:
            parts.append(f"missing rows: {', '.join(missing[:5])}")
        if wrong_kind:
            parts.append(f"wrong lane rows: {', '.join(wrong_kind[:5])}")
        if annotated and not save_as_version:
            parts.append("already annotated rows require save_as_version=true")
        raise ValueError("; ".join(parts))

    ordered = [rid for rid in cleaned if rid in by_id and rid not in wrong_kind]
    limited = ordered[: max(1, int(limit))]
    return [{"palimpsest_id": rid} for rid in limited]


def _annotation_version_name(annotation: dict[str, Any]) -> str:
    fields = annotation.get("fields") if isinstance(annotation.get("fields"), dict) else {}
    return str(
        fields.get("annotation_version")
        or annotation.get("annotation_version")
        or annotation.get("version")
        or annotation.get("v")
        or "unversioned"
    )


def _annotation_version_id(palimpsest_id: str, annotation: dict[str, Any], run_id: str = "") -> str:
    basis = json.dumps(
        {
            "palimpsest_id": palimpsest_id,
            "annotation_version": _annotation_version_name(annotation),
            "at": annotation.get("versioned_at") or annotation.get("at"),
            "by": annotation.get("by"),
            "model": annotation.get("model"),
            "gist": annotation.get("gist"),
            "run_id": annotation.get("run_id") or run_id or "",
        },
        sort_keys=True,
        default=str,
    )
    return "annver_" + hashlib.sha1(basis.encode("utf-8")).hexdigest()[:20]


def _with_annotation_version_metadata(
    annotation: dict[str, Any],
    *,
    palimpsest_id: str,
    run_id: str,
    version_sequence: int,
) -> dict[str, Any]:
    out = dict(annotation)
    timestamp = str(out.get("versioned_at") or out.get("at") or _now())
    out["versioned_at"] = timestamp
    out["run_id"] = str(out.get("run_id") or run_id or "")
    out["version_id"] = str(out.get("version_id") or _annotation_version_id(palimpsest_id, out, run_id))
    out["version_sequence"] = int(version_sequence)
    out["annotation_version"] = _annotation_version_name(out)
    return out


def _versioned_annotation_payload(
    existing: Any,
    current: dict[str, Any],
    *,
    palimpsest_id: str = "",
    run_id: str = "",
) -> dict[str, Any]:
    """Return current annotation while preserving older annotations as versions.

    `palimpsest.annotation_json` remains the read surface for the latest/current
    annotation, but prior values are carried forward under `versions[]`. This is
    append/preserve semantics, not a destructive overwrite of v0.
    """
    prior = existing if isinstance(existing, dict) else _safe_json(existing)
    if not isinstance(prior, dict) or not prior:
        return _with_annotation_version_metadata(
            current,
            palimpsest_id=palimpsest_id,
            run_id=run_id,
            version_sequence=1,
        )
    if str(prior.get("v") or "") == "" and not prior.get("gist") and not prior.get("fields"):
        return _with_annotation_version_metadata(
            current,
            palimpsest_id=palimpsest_id,
            run_id=run_id,
            version_sequence=1,
        )

    history: list[dict[str, Any]] = []
    for old in prior.get("versions") or []:
        if isinstance(old, dict):
            history.append(
                _with_annotation_version_metadata(
                    old,
                    palimpsest_id=palimpsest_id,
                    run_id=str(old.get("run_id") or ""),
                    version_sequence=int(old.get("version_sequence") or len(history) + 1),
                )
            )

    prior_copy = {k: v for k, v in prior.items() if k != "versions"}
    prior_version = str(((prior_copy.get("fields") or {}) if isinstance(prior_copy.get("fields"), dict) else {}).get("annotation_version") or prior_copy.get("version") or "v0")
    prior_copy.setdefault("annotation_version", prior_version)
    prior_copy = _with_annotation_version_metadata(
        prior_copy,
        palimpsest_id=palimpsest_id,
        run_id=str(prior_copy.get("run_id") or ""),
        version_sequence=int(prior_copy.get("version_sequence") or len(history) + 1),
    )
    if prior_copy not in history:
        history.append(prior_copy)

    out = _with_annotation_version_metadata(
        current,
        palimpsest_id=palimpsest_id,
        run_id=run_id,
        version_sequence=len(history) + 1,
    )
    out["versions"] = history[-20:]
    out["version_count"] = len(out["versions"]) + 1
    return out


def _event_id(*parts: Any) -> str:
    text = "|".join(str(part or "") for part in parts)
    return "evt_" + hashlib.sha1(text.encode("utf-8")).hexdigest()[:32]


def _json_list(value: Any) -> list[Any]:
    parsed = value if isinstance(value, list) else _safe_json(value)
    if isinstance(parsed, list):
        return parsed
    if isinstance(parsed, dict) and isinstance(parsed.get("events"), list):
        return parsed["events"]
    return []


def _palimpsest_event(
    *,
    event_type: str,
    run_id: str,
    type_key: str,
    row_id: str,
    status: str,
    model: str,
    packet: dict[str, Any],
    latency_ms: float,
    model_latency_ms: float | None = None,
    usage: dict[str, Any] | None = None,
    cost_usd: float | None = None,
    error: str = "",
    occurred_at: str | None = None,
) -> dict[str, Any]:
    happened_at = str(occurred_at or _now())
    usage = usage if isinstance(usage, dict) else {}
    input_tokens = int(usage.get("input_tokens") or 0)
    output_tokens = int(usage.get("output_tokens") or 0)
    total_tokens = int(usage.get("total_tokens") or (input_tokens + output_tokens))
    image_count = int(usage.get("image_count") or min(MAX_MODEL_IMAGES, len(packet.get("media_refs") or [])))
    return {
        "event_id": _event_id(run_id, row_id, event_type, happened_at, status),
        "event_type": event_type,
        "occurred_at": happened_at,
        "actor": {
            "actor_type": "system",
            "actor_id": "suite.annotation",
            "agent_id": "openrouter",
        },
        "surface": "annotation",
        "workflow": {
            "workflow_id": f"annotation.{type_key}",
            "run_id": run_id,
            "stage": "annotated" if status == "ok" else "failed",
        },
        "target": {
            "palimpsest_id": row_id,
            "child_table": type_key,
            "row_type": packet.get("row_type") or type_key,
            "source_type": packet.get("source_type") or "",
            "data_id": packet.get("data_id") or "",
            "mother_registry_id": packet.get("mother_registry_id") or "",
            "father_id": packet.get("father_id") or row_id,
        },
        "cost": {
            "usd": round(float(cost_usd or 0.0), 8),
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "total_tokens": total_tokens,
            "images": image_count,
            "provider": "openrouter",
            "model": model,
            "cost_source": usage.get("cost_source") or "openrouter_catalog_estimate",
        },
        "latency": {
            "total_ms": round(float(latency_ms or 0.0), 2),
            "model_ms": round(float(model_latency_ms or 0.0), 2) if model_latency_ms is not None else None,
        },
        "model_stats": {
            "model": model,
            "provider": "openrouter",
            "context_token_estimate": int(packet.get("token_estimate") or 0),
            "media_ref_count": len(packet.get("media_refs") or []),
            "external_ref_count": len(packet.get("external_refs") or []),
            "raw_evidence_ref_count": len(packet.get("raw_evidence_refs") or []),
        },
        "status": status,
        "error": str(error or "")[:500],
        "schema_version": "suite-palimpsest-telemetry-event-v1",
    }


def _append_palimpsest_annotation_event(conn, row_id: str, event: dict[str, Any]) -> None:
    """Mirror annotation telemetry into the Palimpsest row itself.

    JSONL remains the audit trail, but `events_json` and `metadata_json` are the
    canonical UI/agent read surface.
    """
    row = conn.execute(
        "SELECT metadata_json, events_json FROM palimpsest WHERE palimpsest_id=? LIMIT 1",
        (row_id,),
    ).fetchone()
    if not row:
        return
    if isinstance(row, dict):
        raw_meta = row.get("metadata_json")
        raw_events = row.get("events_json")
    else:
        raw_meta = row[0]
        raw_events = row[1]
    meta = _safe_json(raw_meta)
    if not isinstance(meta, dict):
        meta = {}
    events = [item for item in _json_list(raw_events) if isinstance(item, dict)]
    event_id = str(event.get("event_id") or "")
    if event_id and not any(str(item.get("event_id") or "") == event_id for item in events):
        events.append(event)

    telemetry = meta.get("annotation_telemetry")
    telemetry = telemetry if isinstance(telemetry, dict) else {}
    history = [item for item in (telemetry.get("history") or []) if isinstance(item, dict)]
    snapshot = {
        "event_id": event.get("event_id"),
        "event_type": event.get("event_type"),
        "occurred_at": event.get("occurred_at"),
        "run_id": (event.get("workflow") or {}).get("run_id"),
        "workflow_id": (event.get("workflow") or {}).get("workflow_id"),
        "status": event.get("status"),
        "cost": event.get("cost"),
        "latency": event.get("latency"),
        "model_stats": event.get("model_stats"),
        "error": event.get("error") or "",
    }
    snapshot_id = str(snapshot.get("event_id") or "")
    if not snapshot_id or not any(str(item.get("event_id") or "") == snapshot_id for item in history):
        history.append(snapshot)
    meta["annotation_telemetry"] = {
        "schema_version": "suite-annotation-telemetry-v1",
        "latest": snapshot,
        "history": history[-50:],
    }
    conn.execute(
        "UPDATE palimpsest SET events_json=?, metadata_json=?, updated_at=? WHERE palimpsest_id=?",
        (json.dumps(events[-200:]), json.dumps(meta), _now(), row_id),
    )


def backfill_telemetry_from_ledgers(conn, type_key: str | None = None) -> dict[str, Any]:
    """Replay runtime annotation ledgers into Palimpsest row events/metadata.

    This is idempotent because event IDs are derived from run_id, row_id,
    event_type, occurred_at, and status.
    """
    type_filter = str(type_key or "").strip()
    spend_by_key: dict[tuple[str, str], dict[str, Any]] = {}
    if LEDGER_PATH.exists():
        for raw in LEDGER_PATH.read_text(encoding="utf-8").splitlines():
            try:
                item = json.loads(raw)
            except Exception:
                continue
            if type_filter and str(item.get("type") or "") != type_filter:
                continue
            run_id = str(item.get("run_id") or "")
            row_id = str(item.get("row_id") or "")
            if run_id and row_id:
                spend_by_key[(run_id, row_id)] = item

    run_models: dict[str, str] = {}
    row_packets: dict[tuple[str, str], dict[str, Any]] = {}
    written = 0
    failed = 0
    skipped = 0
    if not RUN_LEDGER_PATH.exists():
        return {"status": "ok", "written_events": 0, "failed_events": 0, "skipped": 0}

    for raw in RUN_LEDGER_PATH.read_text(encoding="utf-8").splitlines():
        try:
            event = json.loads(raw)
        except Exception:
            continue
        lane = str(event.get("type") or "")
        if type_filter and lane != type_filter:
            continue
        run_id = str(event.get("run_id") or "")
        if not run_id:
            skipped += 1
            continue
        if event.get("event") == "run_start":
            run_models[run_id] = str(event.get("model") or run_models.get(run_id) or "")
            continue
        row_id = str(event.get("row_id") or "")
        if not row_id:
            continue
        key = (run_id, row_id)
        if isinstance(event.get("packet_summary"), dict):
            row_packets[key] = dict(event["packet_summary"])
        packet = dict(row_packets.get(key) or {})
        packet.setdefault("father_id", row_id)
        packet.setdefault("row_type", lane)
        packet.setdefault("data_id", event.get("data_id") or "")
        packet.setdefault("source_type", event.get("source_type") or "")
        model = str(event.get("model") or run_models.get(run_id) or "")
        if event.get("event") == "row_written":
            spend = spend_by_key.get(key, {})
            usage = {
                "input_tokens": event.get("tokens_in") or spend.get("tokens_in") or 0,
                "output_tokens": event.get("tokens_out") or spend.get("tokens_out") or 0,
                "total_tokens": spend.get("total_tokens") or 0,
                "image_count": event.get("images") or spend.get("images") or 0,
                "cost_source": spend.get("cost_source") or "openrouter_catalog_estimate",
            }
            pal_event = _palimpsest_event(
                event_type="llm.annotation.row_written",
                run_id=run_id,
                type_key=lane,
                row_id=row_id,
                status="ok",
                model=model or str(spend.get("model") or ""),
                packet=packet,
                latency_ms=float(event.get("latency_ms") or 0),
                model_latency_ms=float(event.get("model_latency_ms") or 0),
                usage=usage,
                cost_usd=float(event.get("usd") or spend.get("usd") or 0),
                occurred_at=str(event.get("ts") or spend.get("ts") or _now()),
            )
            _append_palimpsest_annotation_event(conn, row_id, pal_event)
            written += 1
        elif event.get("event") == "row_failed":
            pal_event = _palimpsest_event(
                event_type="llm.annotation.row_failed",
                run_id=run_id,
                type_key=lane,
                row_id=row_id,
                status="failed",
                model=model,
                packet=packet,
                latency_ms=float(event.get("latency_ms") or 0),
                error=str(event.get("error") or ""),
                occurred_at=str(event.get("ts") or _now()),
            )
            _append_palimpsest_annotation_event(conn, row_id, pal_event)
            failed += 1
    try:
        conn.commit()
    except Exception:
        pass
    return {"status": "ok", "written_events": written, "failed_events": failed, "skipped": skipped}


def annotate(
    conn,
    type_key: str,
    *,
    limit: int = 10,
    mode: str = "real",
    run_id: str | None = None,
    target_ids: list[str] | None = None,
    save_as_version: bool = False,
    budget_usd: float = 0.0,
) -> dict[str, Any]:
    """Annotate unannotated entities of a type using OpenRouter.

    Mock/dry-run writes are intentionally disabled. The operator can still preview
    packet/output shape through `preview`, but dropping a card must not create fake
    annotations.
    """
    if type_key not in LANES:
        raise KeyError(type_key)
    run_id = str(run_id or f"ann-{int(time.time())}")[:96]
    if mode != "real":
        _append_run_log({"ts": _now(), "event": "run_blocked", "run_id": run_id,
                         "type": type_key, "mode": mode,
                         "reason": "mock/dry_run writes are disabled"})
        return {"status": "blocked", "reason": "mock/dry_run writes are disabled",
                "type": type_key, "run_id": run_id}
    try:
        budget_usd = max(0.0, float(budget_usd or 0.0))
    except (TypeError, ValueError):
        budget_usd = 0.0
    api_key = _openrouter_api_key()
    if not api_key:
        _append_run_log({"ts": _now(), "event": "run_blocked", "run_id": run_id,
                         "type": type_key, "mode": mode,
                         "reason": "no OpenRouter provider configured"})
        return {"status": "blocked", "reason": "no OpenRouter provider configured",
                "type": type_key, "run_id": run_id}
    started = time.perf_counter()
    L = LANES[type_key]
    profile = effective_profile(conn, type_key)
    model = str(profile.get("model") or L["model"])
    gate_models = profile.get("models") if isinstance(profile.get("models"), dict) else {}
    select_started = time.perf_counter()
    targets = _select_annotation_targets(
        conn,
        type_key,
        limit=int(limit),
        target_ids=target_ids,
        save_as_version=save_as_version,
    )
    select_ms = _elapsed_ms(select_started)
    ids = [str(t[0] if not isinstance(t, dict) else t["palimpsest_id"]) for t in targets]
    packet_started = time.perf_counter()
    packets = [(pid, build_packet(conn, pid, type_key)) for pid in ids]
    packet_ms = _elapsed_ms(packet_started)
    _append_run_log({
        "ts": _now(),
        "event": "run_start",
        "run_id": run_id,
        "type": type_key,
        "mode": mode,
        "planned_rows": len(packets),
        "model": model,
        "select_ms": select_ms,
        "packet_build_ms": packet_ms,
        "target_mode": "row_ids" if target_ids else "pending",
        "save_as_version": bool(save_as_version),
        "budget_usd": round(budget_usd, 6) if budget_usd else 0.0,
        "review_gate": ANNOTATION_CONTRACT["operator_review_gate"],
    })
    done = 0
    failed = 0
    blocked_reason = ""
    spend = 0.0
    write_started = time.perf_counter()
    for pid, packet in packets:
        if run_id in _CANCEL_REQUESTS:
            _CANCEL_REQUESTS.discard(run_id)
            blocked_reason = "cancelled by operator after current item"
            _append_run_log({"ts": _now(), "event": "run_blocked", "run_id": run_id,
                             "type": type_key, "reason": blocked_reason})
            break
        row_started = time.perf_counter()
        live_packet = _run_packet_summary(packet)
        image_count = min(MAX_MODEL_IMAGES, len(packet.get("media_refs") or []))
        row_model = model
        if type_key == "x" and gate_models:
            row_model = (gate_models.get("x_multimodal") if image_count > 0 else gate_models.get("x_text")) or model
        _append_run_log({
            "ts": _now(),
            "event": "row_start",
            "run_id": run_id,
            "type": type_key,
            "row_id": pid,
            "title": str(packet.get("title_or_entity") or "")[:180],
            "data_id": str(packet.get("data_id") or "")[:180],
            "source_type": str(packet.get("source_type") or "")[:80],
            "token_estimate": int(packet.get("token_estimate") or 0),
            "image_count": image_count,
            "packet_summary": live_packet,
        })
        estimated_preflight = _estimate_openrouter_cost(
            row_model,
            {
                "input_tokens": packet.get("token_estimate", 0),
                "output_tokens": _max_output_tokens(type_key),
                "image_count": image_count,
            },
        )
        if budget_usd and (spend + estimated_preflight) > budget_usd:
            blocked_reason = f"run budget would be exceeded before row {pid}"
            _append_run_log({"ts": _now(), "event": "run_blocked", "run_id": run_id,
                             "type": type_key, "row_id": pid, "reason": blocked_reason,
                             "estimated_next_usd": round(estimated_preflight, 6),
                             "run_spend_usd": round(spend, 6),
                             "budget_usd": round(budget_usd, 6)})
            break
        if not cap_ok(estimated_preflight):
            blocked_reason = f"spend cap would be exceeded before row {pid}"
            _append_run_log({"ts": _now(), "event": "run_blocked", "run_id": run_id,
                             "type": type_key, "row_id": pid, "reason": blocked_reason,
                             "estimated_next_usd": round(estimated_preflight, 6),
                             "cap_usd": spend_cap_usd()})
            break
        try:
            prompt_text = str(profile.get("prompt") or PROMPTS.get(type_key, ""))
            effective_model = row_model
            raw, usage, call_latency = _call_openrouter_annotation(
                api_key=api_key,
                model=row_model,
                type_key=type_key,
                packet=packet,
                prompt=prompt_text,
            )
            raw["by"] = "openrouter"
            raw["model"] = effective_model
            raw["at"] = _now()
            env = normalize_envelope(type_key, raw)
            env = _normalize_v1_fields(type_key, env, packet)
            env = _normalize_common_enrichment_fields(type_key, env, packet)
            _validate_v1_envelope(type_key, env, packet)
        except Exception as exc:  # noqa: BLE001 - row-level ledger must capture exact failure.
            failed += 1
            row_latency_ms = _elapsed_ms(row_started)
            err_text = str(exc)
            failure_event = _palimpsest_event(
                event_type="llm.annotation.row_failed",
                run_id=run_id,
                type_key=type_key,
                row_id=pid,
                status="failed",
                model=row_model,
                packet=packet,
                latency_ms=row_latency_ms,
                error=err_text,
            )
            _append_palimpsest_annotation_event(conn, pid, failure_event)
            _append_run_log({"ts": _now(), "event": "row_failed", "run_id": run_id,
                             "type": type_key, "row_id": pid,
                             "error": err_text[:500],
                             "latency_ms": row_latency_ms})
            if _is_provider_limit_error(err_text):
                blocked_reason = "OpenRouter provider/key limit reached; stopping run"
                _append_run_log({"ts": _now(), "event": "run_blocked", "run_id": run_id,
                                 "type": type_key, "reason": blocked_reason,
                                 "row_id": pid, "error": err_text[:500]})
                break
            if failed >= 3 and done == 0:
                blocked_reason = "first three rows failed; stopping run"
                _append_run_log({"ts": _now(), "event": "run_blocked", "run_id": run_id,
                                 "type": type_key, "reason": blocked_reason})
                break
            continue
        existing_annotation = packet.get("prior_annotation")
        stored_env = _versioned_annotation_payload(existing_annotation, env, palimpsest_id=pid, run_id=run_id)
        conn.execute(
            "UPDATE palimpsest SET annotation_json=?, updated_at=? WHERE palimpsest_id=?",
            (json.dumps(stored_env), _now(), pid),
        )
        try:
            # No id should exist outside the mother registry -- annotation versions
            # are ids too. Deferred import (manager.py imports this module) and
            # best-effort: a registry hiccup must never block a paid annotation write.
            from backend.sync import manager as _manager

            _fields = stored_env.get("fields") if isinstance(stored_env.get("fields"), dict) else {}
            _ann_version = str(_fields.get("annotation_version") or stored_env.get("annotation_version") or "unversioned")
            _version_id = str(stored_env.get("version_id") or _annotation_version_id(pid, stored_env, run_id))
            _manager.ensure_annotation_version_registry(
                conn, type_key=type_key, palimpsest_id=pid, version_id=_version_id, annotation_version=_ann_version,
            )
        except Exception:
            pass
        cost = _estimate_openrouter_cost(effective_model, usage)
        spend += cost
        row_latency_ms = _elapsed_ms(row_started)
        telemetry_event = _palimpsest_event(
            event_type="llm.annotation.row_written",
            run_id=run_id,
            type_key=type_key,
            row_id=pid,
            status="ok",
            model=effective_model,
            packet=packet,
            latency_ms=row_latency_ms,
            model_latency_ms=call_latency,
            usage=usage,
            cost_usd=cost,
        )
        _append_palimpsest_annotation_event(conn, pid, telemetry_event)
        _append_ledger({"ts": _now(), "type": type_key, "row_id": pid, "model": effective_model,
                        "tokens_in": int(usage.get("input_tokens") or 0),
                        "tokens_out": int(usage.get("output_tokens") or 0),
                        "total_tokens": int(usage.get("total_tokens") or 0),
                        "images": int(usage.get("image_count") or 0),
                        "usd": round(cost, 8), "run_id": run_id,
                        "version_id": stored_env.get("version_id") or "",
                        "cost_source": usage.get("cost_source", "openrouter_catalog_estimate")})
        _append_run_log({"ts": _now(), "event": "row_written", "run_id": run_id, "type": type_key,
                         "row_id": pid, "tokens_in": int(usage.get("input_tokens") or 0),
                         "tokens_out": int(usage.get("output_tokens") or 0),
                         "images": int(usage.get("image_count") or 0),
                         "usd": round(cost, 8),
                         "latency_ms": row_latency_ms,
                         "model_latency_ms": call_latency,
                         "title": str(packet.get("title_or_entity") or "")[:180],
                         "data_id": str(packet.get("data_id") or "")[:180],
                         "source_type": str(packet.get("source_type") or "")[:80],
                         "token_estimate": int(packet.get("token_estimate") or 0),
                         "version_id": stored_env.get("version_id") or "",
                         "version_count": int(stored_env.get("version_count") or 1),
                         "packet_summary": live_packet})
        try:
            conn.commit()
        except Exception:
            pass
        done += 1
    write_ms = _elapsed_ms(write_started)
    try:
        conn.commit()
    except Exception:
        pass
    _rebuild_summary()
    latency = {"total_ms": _elapsed_ms(started), "select_ms": select_ms,
               "packet_build_ms": packet_ms, "write_ms": write_ms}
    _append_run_log({"ts": _now(), "event": "run_complete", "run_id": run_id,
                     "type": type_key, "annotated": done, "failed": failed,
                     "blocked_reason": blocked_reason, "spend_usd": round(spend, 6),
                     "latency": latency})
    status = "blocked" if blocked_reason and done == 0 else "ok"
    return {"status": status, "mode": "real", "type": type_key,
            "annotated": done, "failed": failed, "blocked_reason": blocked_reason,
            "spend_usd": round(spend, 6), "budget_usd": round(budget_usd, 6) if budget_usd else 0.0,
            "run_id": run_id, "latency": latency}


def _run_packet_summary(packet: dict[str, Any]) -> dict[str, Any]:
    """Small live packet snapshot for run-status UI; exact packet can be rebuilt by row_id."""
    ev = packet.get("evidence_counts") if isinstance(packet.get("evidence_counts"), dict) else {}
    sp = packet.get("source_packet") if isinstance(packet.get("source_packet"), dict) else {}
    provenance = sp.get("provenance") if isinstance(sp.get("provenance"), dict) else {}
    hashes = sp.get("hashes") if isinstance(sp.get("hashes"), dict) else {}
    artifacts = sp.get("artifacts") if isinstance(sp.get("artifacts"), dict) else {}
    raw_refs = packet.get("raw_evidence_refs") if isinstance(packet.get("raw_evidence_refs"), list) else []
    child_counts: dict[str, int] = {}
    for ref in raw_refs:
        if not isinstance(ref, dict):
            continue
        key = str(ref.get("row_type") or "unknown")
        child_counts[key] = child_counts.get(key, 0) + 1
    return {
        "title": str(packet.get("title_or_entity") or "")[:180],
        "father_id": packet.get("father_id"),
        "row_type": packet.get("row_type"),
        "source_type": packet.get("source_type"),
        "data_id": packet.get("data_id"),
        "mother_registry_id": packet.get("mother_registry_id"),
        "source_lane_id": ", ".join((provenance.get("source_lane_ids") or [])[:3]) if isinstance(provenance.get("source_lane_ids"), list) else "",
        "source_provider": ", ".join((provenance.get("source_providers") or [])[:3]) if isinstance(provenance.get("source_providers"), list) else "",
        "content_hash": ", ".join((hashes.get("child_content_hashes") or hashes.get("parent_content_hashes") or [])[:2]) if isinstance(hashes.get("child_content_hashes") or hashes.get("parent_content_hashes"), list) else "",
        "artifact_path_count": len(artifacts.get("artifact_paths") or []) if isinstance(artifacts.get("artifact_paths"), list) else 0,
        "token_estimate": int(packet.get("token_estimate") or 0),
        "media_refs": [str(path) for path in (packet.get("media_refs") or [])[:MAX_MODEL_IMAGES]],
        "media_ref_count": int(ev.get("media_ref_count") or len(packet.get("media_refs") or [])),
        "external_ref_count": int(ev.get("external_ref_count") or len(packet.get("external_refs") or [])),
        "raw_evidence_ref_count": int(ev.get("raw_evidence_ref_count") or len(raw_refs)),
        "nested_comment_count": int(ev.get("nested_comment_count") or 0),
        "child_counts": dict(sorted(child_counts.items())),
    }


def _validate_v1_envelope(type_key: str, env: dict[str, Any], packet: dict[str, Any]) -> None:
    """Reject shallow v1 outputs before they become annotation_json."""
    if type_key != "x":
        return
    fields = env.get("fields") if isinstance(env.get("fields"), dict) else {}
    media_count = len(packet.get("media_refs") or [])
    required = ["annotation_version", "content_type", "key_points", "evidence_summary"]
    if media_count:
        required.extend(["extracted_text", "media_descriptions", "media_ocr", "visual_detail_score", "packet_coverage_score"])
    missing = [key for key in required if _field_is_empty(fields.get(key))]
    if missing:
        raise ValueError(f"x-v2 validation failed: missing required fields {', '.join(missing)}")
    if str(fields.get("annotation_version") or "").strip() != X_PROMPT_VERSION:
        raise ValueError("x-v2 validation failed: annotation_version mismatch")
    needs_retry = str(fields.get("needs_retry") or "").strip().lower() in {"true", "1", "yes"}
    if needs_retry:
        reason = str(fields.get("retry_reason") or "").strip()[:240]
        raise ValueError(f"x-v2 validation requested retry: {reason or 'no reason supplied'}")
    if media_count:
        visual_score = _float(fields.get("visual_detail_score"))
        coverage_score = _float(fields.get("packet_coverage_score"))
        if visual_score < 0.55 or coverage_score < 0.55:
            raise ValueError(
                f"x-v2 validation failed: low quality scores visual={visual_score:.2f} coverage={coverage_score:.2f}"
            )
        if env.get("confidence", 0) >= 0.95:
            ocr_text = " ".join(str(x) for x in _as_list(fields.get("media_ocr"))).strip().lower()
            descriptions = " ".join(str(x) for x in _as_list(fields.get("media_descriptions"))).strip()
            if len(descriptions) < 40 or not ocr_text:
                raise ValueError("x-v2 validation failed: confidence too high for weak media extraction")


def _normalize_common_enrichment_fields(type_key: str, env: dict[str, Any], packet: dict[str, Any]) -> dict[str, Any]:
    fields = env.get("fields") if isinstance(env.get("fields"), dict) else {}
    out = dict(env)
    normalized = dict(fields)
    if "sentiment" in LANES[type_key]["fields"]:
        sentiment = str(normalized.get("sentiment") or "").strip()
        normalized["sentiment"] = sentiment or "neutral"
    if "evidence" in LANES[type_key]["fields"]:
        evidence = [str(item).strip() for item in _as_list(normalized.get("evidence")) if str(item).strip()]
        if not evidence:
            summary = normalized.get("evidence_summary") or out.get("gist") or packet.get("title_or_entity") or ""
            if str(summary or "").strip():
                evidence = [str(summary).strip()[:500]]
        normalized["evidence"] = evidence[:16]
    if "source_anchors" in LANES[type_key]["fields"]:
        anchors = [str(item).strip() for item in _as_list(normalized.get("source_anchors")) if str(item).strip()]
        if not anchors:
            source_packet = packet.get("source_packet") if isinstance(packet.get("source_packet"), dict) else {}
            provenance = source_packet.get("provenance") if isinstance(source_packet.get("provenance"), dict) else {}
            identity = source_packet.get("identity") if isinstance(source_packet.get("identity"), dict) else {}
            timestamps = source_packet.get("timestamps") if isinstance(source_packet.get("timestamps"), dict) else {}
            hashes = source_packet.get("hashes") if isinstance(source_packet.get("hashes"), dict) else {}
            for value in (
                identity.get("father_id"),
                identity.get("mother_registry_id"),
                identity.get("data_id"),
                provenance.get("source_record_id"),
                timestamps.get("happened_at"),
                (hashes.get("child_content_hashes") or [""])[0] if isinstance(hashes.get("child_content_hashes"), list) else "",
            ):
                text = str(value or "").strip()
                if text and text not in anchors:
                    anchors.append(text)
        normalized["source_anchors"] = anchors[:16]
    if "quality_notes" in LANES[type_key]["fields"]:
        notes = [str(item).strip() for item in _as_list(normalized.get("quality_notes")) if str(item).strip()]
        if not notes and packet.get("source_packet"):
            notes.append("grounded in dense source_packet provenance")
        normalized["quality_notes"] = notes[:16]
    if "eli15_explanation" in LANES[type_key]["fields"]:
        explanation = str(normalized.get("eli15_explanation") or "").strip()
        if not explanation:
            source_packet = packet.get("source_packet") if isinstance(packet.get("source_packet"), dict) else {}
            lane_detail = source_packet.get("lane_detail") if isinstance(source_packet.get("lane_detail"), dict) else {}
            fallback = out.get("gist") or normalized.get("summary") or normalized.get("transcript_summary") or normalized.get("visual_description")
            if not fallback and lane_detail:
                fallback = "This item needs review with its source packet because the model did not produce a simple explanation."
            explanation = str(fallback or "").strip()
        normalized["eli15_explanation"] = explanation[: ENVELOPE_LIMITS["field_value_chars"]]
    if "knowledge_gaps" in LANES[type_key]["fields"]:
        gaps = [str(item).strip() for item in _as_list(normalized.get("knowledge_gaps")) if str(item).strip()]
        source_packet = packet.get("source_packet") if isinstance(packet.get("source_packet"), dict) else {}
        lane_detail = source_packet.get("lane_detail") if isinstance(source_packet.get("lane_detail"), dict) else {}
        if not gaps:
            if type_key == "meetings":
                speaker = lane_detail.get("speaker") if isinstance(lane_detail.get("speaker"), dict) else {}
                transcript = lane_detail.get("transcript") if isinstance(lane_detail.get("transcript"), dict) else {}
                if speaker and "pyannote" not in str(speaker.get("engine") or "").lower():
                    gaps.append("higher quality diarization would improve speaker-specific labels")
                if transcript and not str(transcript.get("snippet") or "").strip():
                    gaps.append("longer transcript evidence would improve meeting summary confidence")
            elif type_key == "aichats":
                if not lane_detail.get("message_sample"):
                    gaps.append("more message samples would improve intent and action extraction")
                if not lane_detail.get("token_totals"):
                    gaps.append("token receipts are missing or incomplete")
            if not gaps and packet.get("source_packet"):
                gaps.append("review raw source evidence for any context not present in the packet")
        normalized["knowledge_gaps"] = gaps[:16]
    if "teaching_notes" in LANES[type_key]["fields"]:
        teaching = [str(item).strip() for item in _as_list(normalized.get("teaching_notes")) if str(item).strip()]
        if not teaching:
            if type_key == "meetings":
                teaching.append("read timestamps and speaker turns as evidence trails, not perfect truth")
            elif type_key == "aichats":
                teaching.append("use source ids, message samples, tools, and token receipts together to understand the chat")
            elif type_key == "media":
                teaching.append("separate visible/OCR facts from inferred context when reviewing media")
        normalized["teaching_notes"] = teaching[:16]
    out["fields"] = normalized
    return out


def _normalize_v1_fields(type_key: str, env: dict[str, Any], packet: dict[str, Any]) -> dict[str, Any]:
    if type_key != "x":
        return env
    fields = env.get("fields") if isinstance(env.get("fields"), dict) else {}
    out = dict(env)
    normalized = dict(fields)
    for key in ("key_points", "extracted_text", "media_descriptions", "media_ocr",
                "repos", "domains", "quality_flags"):
        normalized[key] = [str(item).strip() for item in _as_list(normalized.get(key)) if str(item).strip()]
    normalized["visual_detail_score"] = max(0.0, min(1.0, _float(normalized.get("visual_detail_score"))))
    normalized["packet_coverage_score"] = max(0.0, min(1.0, _float(normalized.get("packet_coverage_score"))))
    normalized["needs_retry"] = _bool_value(normalized.get("needs_retry"))

    media_ocr = " ".join(normalized.get("media_ocr") or []).strip().lower()
    if normalized.get("ocr_present") in (None, "", "unknown"):
        normalized["ocr_present"] = bool(media_ocr and "no legible text visible" not in media_ocr)
    else:
        normalized["ocr_present"] = _bool_value(normalized.get("ocr_present"))
    if packet.get("media_refs") and not normalized.get("media_ocr"):
        normalized["media_ocr"] = ["no legible text visible"]
        normalized["ocr_present"] = False

    normalized["annotation_version"] = str(normalized.get("annotation_version") or "").strip()
    normalized["content_type"] = str(normalized.get("content_type") or env.get("type") or "").strip()
    normalized["claim"] = str(normalized.get("claim") or "").strip()
    normalized["evidence_summary"] = str(normalized.get("evidence_summary") or "").strip()
    normalized["retry_reason"] = str(normalized.get("retry_reason") or "").strip()
    out["fields"] = normalized
    out = _recover_v1_required_fields(out, packet)
    return out


def _recover_v1_required_fields(env: dict[str, Any], packet: dict[str, Any]) -> dict[str, Any]:
    """Recover paid v1 responses that are structurally valid but omit small required fields.

    The model sometimes returns useful media/text extraction while missing a required
    summary list. Do not throw away the paid response for that alone. Store a clear
    quality flag and reduce confidence so the review/retry queue can find it.
    """
    fields = env.get("fields") if isinstance(env.get("fields"), dict) else {}
    out = dict(env)
    normalized = dict(fields)
    flags = [str(item).strip() for item in _as_list(normalized.get("quality_flags")) if str(item).strip()]
    recovered: list[str] = []
    snippets = _v1_packet_snippets(packet)
    gist = str(out.get("gist") or "").strip()
    title = str(packet.get("title_or_entity") or "").strip()

    if _field_is_empty(normalized.get("annotation_version")):
        normalized["annotation_version"] = X_PROMPT_VERSION
        recovered.append("annotation_version")
    if _field_is_empty(normalized.get("content_type")):
        normalized["content_type"] = str(out.get("type") or "thread").strip() or "thread"
        recovered.append("content_type")
    if _field_is_empty(normalized.get("key_points")):
        points = []
        if gist:
            points.append(gist)
        points.extend(snippets[:2])
        if not points and title:
            points.append(title)
        normalized["key_points"] = points[:3] or ["Packet reviewed but model omitted explicit key points."]
        recovered.append("key_points")
    if _field_is_empty(normalized.get("evidence_summary")):
        bits = []
        if title:
            bits.append(title)
        if gist:
            bits.append(gist)
        if snippets:
            bits.append(snippets[0])
        media_count = len(packet.get("media_refs") or [])
        evidence = packet.get("evidence_counts") if isinstance(packet.get("evidence_counts"), dict) else {}
        raw_count = int(evidence.get("raw_evidence_ref_count") or len(packet.get("raw_evidence_refs") or []))
        if media_count or raw_count:
            bits.append(f"packet carried {media_count} media ref(s) and {raw_count} provenance ref(s)")
        normalized["evidence_summary"] = "; ".join(bits)[:600] or "Model response omitted evidence_summary; recovered from canonical packet context."
        recovered.append("evidence_summary")
    if packet.get("media_refs") and _field_is_empty(normalized.get("media_descriptions")):
        normalized["media_descriptions"] = ["Media was supplied with the packet, but the model omitted a detailed media description."]
        recovered.append("media_descriptions")
    if packet.get("media_refs") and _field_is_empty(normalized.get("extracted_text")):
        normalized["extracted_text"] = snippets[:4] or [str(packet.get("text_body") or title or "")]
        recovered.append("extracted_text")
    if recovered:
        for key in recovered:
            flag = f"auto_recovered_missing_{key}"
            if flag not in flags:
                flags.append(flag)
        normalized["quality_flags"] = flags[:16]
        out["confidence"] = min(_float(out.get("confidence")), 0.84)
        normalized["packet_coverage_score"] = max(_float(normalized.get("packet_coverage_score")), 0.56)
        normalized["visual_detail_score"] = max(_float(normalized.get("visual_detail_score")), 0.56)
    out["fields"] = normalized
    return out


def _v1_packet_snippets(packet: dict[str, Any]) -> list[str]:
    snippets: list[str] = []
    for value in (packet.get("text_body"), packet.get("title_or_entity")):
        text = _compact_text(value)
        if text:
            snippets.append(text)
    meta = packet.get("metadata_json") if isinstance(packet.get("metadata_json"), dict) else {}
    for key in ("comments", "thread_context", "link_enrichment", "metrics"):
        value = meta.get(key)
        if isinstance(value, list):
            for item in value[:2]:
                text = _compact_text(item)
                if text:
                    snippets.append(text)
        elif isinstance(value, dict):
            text = _compact_text(value)
            if text:
                snippets.append(text)
    out: list[str] = []
    seen: set[str] = set()
    for snippet in snippets:
        key = snippet.lower()
        if key and key not in seen:
            seen.add(key)
            out.append(snippet[:280])
    return out[:8]


def _compact_text(value: Any) -> str:
    if value in (None, "", [], {}):
        return ""
    if isinstance(value, dict):
        parts = []
        for key in ("text", "body", "content", "summary", "title", "url", "repo", "label", "value"):
            item = value.get(key)
            if item not in (None, "", [], {}):
                parts.append(str(item))
        if not parts:
            parts = [f"{k}: {v}" for k, v in list(value.items())[:4] if v not in (None, "", [], {})]
        value = " · ".join(parts)
    elif isinstance(value, list):
        value = " · ".join(str(item) for item in value[:4] if item not in (None, "", [], {}))
    text = re.sub(r"\s+", " ", str(value)).strip()
    return text[:400]


def _bool_value(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    text = str(value or "").strip().lower()
    return text in {"true", "1", "yes", "y", "present", "legible"}


def _field_is_empty(value: Any) -> bool:
    if value in (None, "", [], {}):
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, list):
        return not any(not _field_is_empty(item) for item in value)
    if isinstance(value, dict):
        return not any(not _field_is_empty(item) for item in value.values())
    return False


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else ([] if value in (None, "") else [value])


def _parse_run_ts(value: Any) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def run_status(run_id: str) -> dict[str, Any]:
    run_id = str(run_id or "")[:96]
    events: list[dict[str, Any]] = []
    completed_ids: list[str] = []
    planned_rows = 0
    annotated = 0
    failed = 0
    spend_usd = 0.0
    blocked_reason = ""
    run_type = ""
    mode = ""
    last_event: dict[str, Any] = {}
    last_row_event: dict[str, Any] = {}
    active_row_event: dict[str, Any] = {}
    latency: dict[str, Any] = {}
    if RUN_LEDGER_PATH.exists():
        for raw in RUN_LEDGER_PATH.read_text(encoding="utf-8").splitlines():
            try:
                event = json.loads(raw)
            except Exception:
                continue
            if str(event.get("run_id") or "") != run_id:
                continue
            events.append(event)
            last_event = event
            run_type = str(event.get("type") or run_type)
            mode = str(event.get("mode") or mode)
            if event.get("event") == "run_start":
                planned_rows = int(event.get("planned_rows") or planned_rows or 0)
            if event.get("event") == "row_written":
                row_id = str(event.get("row_id") or "")
                if row_id and row_id not in completed_ids:
                    completed_ids.append(row_id)
                spend_usd += float(event.get("usd") or 0.0)
                last_row_event = event
                active_row_event = {}
            if event.get("event") == "row_failed":
                failed += 1
                last_row_event = event
                active_row_event = {}
            if event.get("event") == "row_start":
                active_row_event = event
                last_row_event = event
            if event.get("event") == "run_blocked":
                blocked_reason = str(event.get("reason") or blocked_reason)
            if event.get("event") == "run_error":
                blocked_reason = str(event.get("error") or blocked_reason)
            if event.get("event") == "run_complete":
                annotated = int(event.get("annotated") or len(completed_ids))
                failed = int(event.get("failed") or failed)
                spend_usd = float(event.get("spend_usd") or spend_usd)
                blocked_reason = str(event.get("blocked_reason") or blocked_reason)
                latency = event.get("latency") if isinstance(event.get("latency"), dict) else {}
    if not annotated:
        annotated = len(completed_ids)
    terminal_event = bool(last_event and last_event.get("event") in {"run_complete", "run_error"})
    last_ts_text = str(last_event.get("ts") or "") if last_event else ""
    last_ts = _parse_run_ts(last_ts_text)
    stale = bool(events and not terminal_event and last_ts and datetime.now(UTC) - last_ts > RUN_STALE_AFTER)
    if stale and not blocked_reason:
        blocked_reason = (
            f"stale run log: no annotation event since {last_ts_text}; "
            "treat as stopped until a new run is started"
        )
    return {
        "schema_version": "suite-annotation-run-status-v1",
        "run_id": run_id,
        "type": run_type,
        "mode": mode,
        "found": bool(events),
        "planned_rows": planned_rows,
        "completed_rows": len(completed_ids),
        "annotated": annotated,
        "failed_rows": failed,
        "spend_usd": round(spend_usd, 6),
        "blocked_reason": blocked_reason,
        "stale": stale,
        "stale_after_minutes": int(RUN_STALE_AFTER.total_seconds() // 60),
        "complete": bool(terminal_event or stale),
        "last_event": last_event.get("event") if last_event else "",
        "last_ts": last_event.get("ts") if last_event else "",
        "active_row": {
            "event": active_row_event.get("event") or "",
            "row_id": active_row_event.get("row_id") or "",
            "title": active_row_event.get("title") or "",
            "data_id": active_row_event.get("data_id") or "",
            "source_type": active_row_event.get("source_type") or "",
            "token_estimate": active_row_event.get("token_estimate") or 0,
            "image_count": active_row_event.get("image_count") or 0,
            "packet_summary": active_row_event.get("packet_summary") if isinstance(active_row_event.get("packet_summary"), dict) else {},
        },
        "last_row": {
            "event": last_row_event.get("event") or "",
            "row_id": last_row_event.get("row_id") or "",
            "title": last_row_event.get("title") or "",
            "data_id": last_row_event.get("data_id") or "",
            "source_type": last_row_event.get("source_type") or "",
            "token_estimate": last_row_event.get("token_estimate") or 0,
            "image_count": last_row_event.get("image_count") or last_row_event.get("images") or 0,
            "packet_summary": last_row_event.get("packet_summary") if isinstance(last_row_event.get("packet_summary"), dict) else {},
        },
        "row_ids": completed_ids[:2000],
        "latency": latency,
        "events_tail": events[-8:],
    }


def _openrouter_api_key_with_source() -> tuple[str, str]:
    token = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if token:
        return token, "annotation_wallet:env:OPENROUTER_API_KEY"
    try:
        payload = json.loads(OPENROUTER_SECRET_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return "", "annotation_wallet:missing"
    key = str(payload.get("api_key") or "").strip() if isinstance(payload, dict) else ""
    return (key, "annotation_wallet:runtime/secrets/openrouter.json") if key else ("", "annotation_wallet:missing")


def _openrouter_api_key() -> str:
    key, _source = _openrouter_api_key_with_source()
    return key


def _gemini_config() -> dict[str, Any]:
    try:
        payload = json.loads(GEMINI_SECRET_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _gemini_api_key() -> str:
    return ""


def _gemini_model(type_key: str = "") -> str:
    return ""


# Curated for our JSON-annotation use case (excludes TTS/image-gen/audio/robotics models,
# which don't return the JSON envelope this pipeline needs). "tested" = actually called
# successfully against the CEO's key on 2026-07-03; everything else is available on the
# key's model list but unverified for this pipeline.
GEMINI_ANNOTATION_MODELS: tuple[dict[str, Any], ...] = ()


def _gemini_image_parts(paths: list[Any]) -> list[dict[str, Any]]:
    parts: list[dict[str, Any]] = []
    for raw in paths:
        if len(parts) >= MAX_MODEL_IMAGES:
            break
        path = Path(str(raw)).expanduser()
        try:
            path = path.resolve()
        except OSError:
            continue
        if not path.exists() or not path.is_file() or path.stat().st_size > MAX_IMAGE_BYTES:
            continue
        mime = _mime_type(path)
        if not mime.startswith("image/"):
            continue
        encoded = base64.b64encode(path.read_bytes()).decode("ascii")
        parts.append({"inline_data": {"mime_type": mime, "data": encoded}})
    return parts


def _call_gemini_annotation(*, api_key: str, model: str, type_key: str,
                            packet: dict[str, Any], prompt: str) -> tuple[dict[str, Any], dict[str, Any], float]:
    raise RuntimeError("policy_blocked: direct Gemini/Google annotation is disabled for Suite; use OpenRouter")


def _post_gemini_generate(api_key: str, model: str, body: dict[str, Any]) -> dict[str, Any]:
    raise RuntimeError("policy_blocked: direct Gemini/Google API calls are disabled for Suite")


def gemini_config_payload() -> dict[str, Any]:
    file_cfg = _gemini_config()
    return {
        "schema_version": "suite-gemini-config-v1",
        "configured": False,
        "source": "policy_disabled",
        "masked": "",
        "path": str(GEMINI_SECRET_PATH.relative_to(ROOT)) if GEMINI_SECRET_PATH.is_relative_to(ROOT) else str(GEMINI_SECRET_PATH),
        "env_present": bool(str(os.environ.get("GEMINI_API_KEY") or "").strip()),
        "file_present": bool(str(file_cfg.get("api_key") or "").strip()),
        "model": "",
        "default_model": GEMINI_DEFAULT_MODEL,
        "models_by_type": file_cfg.get("models_by_type") if isinstance(file_cfg.get("models_by_type"), dict) else {},
        "available_models": list(GEMINI_ANNOTATION_MODELS),
        "priority": "policy_disabled_openrouter_only",
        "note": "Direct Gemini/Google is disabled for Suite AI usage.",
    }


def gemini_config_verify(api_key: str, model: str) -> dict[str, Any]:
    return {"ok": False, "error": "policy_blocked: direct Gemini/Google is disabled for Suite AI usage"}


def _call_openrouter_annotation(*, api_key: str, model: str, type_key: str,
                                packet: dict[str, Any], prompt: str,
                                system_prompt: str = PROMPT_ENVELOPE,
                                max_tokens: int | None = None,
                                require_json_schema: bool = False) -> tuple[dict[str, Any], dict[str, Any], float]:
    started = time.perf_counter()
    media_parts, image_count = _openrouter_image_parts(
        packet.get("media_refs") or [],
        max_images=None if type_key == "x" else MAX_MODEL_IMAGES,
    )
    text = _packet_text(type_key, packet, prompt)
    content: list[dict[str, Any]] = [{"type": "text", "text": text}, *media_parts]
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": content},
        ],
        "response_format": _annotation_response_format(type_key),
        "provider": {"require_parameters": True},
        "plugins": [{"id": "response-healing"}],
        "temperature": 0.1,
        "max_tokens": int(max_tokens or _max_output_tokens(type_key)),
    }
    # Qwen 3.5 Flash is allowed to reason, but reasoning is optional according
    # to OpenRouter's live model metadata.  Without an explicit control it can
    # spend effectively the entire completion on hidden reasoning and return
    # no JSON at all.  Annotation needs the output budget for the fixed
    # envelope, so disable reasoning for this structured-extraction model.
    if model == "qwen/qwen3.5-flash-02-23":
        payload["reasoning"] = {"effort": "none", "exclude": True}
    try:
        data = _post_openrouter_chat(api_key, payload)
    except RuntimeError as exc:
        # Some providers/models may not accept json_schema. Fall back to JSON
        # object mode rather than blocking all annotation, but prefer schema mode
        # whenever OpenRouter can route to a compatible provider.
        if "response_format" not in str(exc) and "structured" not in str(exc).lower() and "require_parameters" not in str(exc):
            raise
        if require_json_schema:
            raise
        payload.pop("provider", None)
        payload["response_format"] = {"type": "json_object"}
        payload["plugins"] = [{"id": "response-healing"}]
        data = _post_openrouter_chat(api_key, payload)
    choice = ((data.get("choices") or [{}])[0] or {}) if isinstance(data, dict) else {}
    message = choice.get("message") if isinstance(choice.get("message"), dict) else {}
    content_text = _openrouter_message_text(message)
    usage_raw = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    completion_details = (
        usage_raw.get("completion_tokens_details")
        if isinstance(usage_raw.get("completion_tokens_details"), Mapping)
        else {}
    )
    usage = {
        "input_tokens": int(usage_raw.get("prompt_tokens") or usage_raw.get("input_tokens") or packet.get("token_estimate") or 0),
        "output_tokens": int(usage_raw.get("completion_tokens") or usage_raw.get("output_tokens") or _rough_tokens(content_text)),
        "total_tokens": int(usage_raw.get("total_tokens") or 0),
        "image_count": image_count,
        "cost_source": "openrouter_catalog_estimate",
        "provider_request_id": str(data.get("id") or ""),
        "provider_reported_cost": usage_raw.get("cost"),
        "finish_reason": str(choice.get("finish_reason") or ""),
        "reasoning_tokens": int(
            usage_raw.get("reasoning_tokens")
            or completion_details.get("reasoning_tokens")
            or 0
        ),
    }
    if not usage["total_tokens"]:
        usage["total_tokens"] = usage["input_tokens"] + usage["output_tokens"]
    parsed = message.get("parsed")
    if isinstance(parsed, dict):
        envelope = dict(parsed)
    else:
        candidates = [content_text, *_openrouter_tool_argument_texts(message)]
        envelope = None
        last_error: Exception | None = None
        for candidate in candidates:
            if not candidate:
                continue
            try:
                envelope = _json_object_from_text(candidate)
                break
            except ValueError as exc:
                last_error = exc
        if envelope is None:
            refusal = bool(message.get("refusal"))
            detail = (
                f"content_type={type(message.get('content')).__name__}, "
                f"content_chars={len(content_text)}, refusal={str(refusal).lower()}, "
                f"finish_reason={usage['finish_reason'] or 'unknown'}"
            )
            raise OpenRouterAnnotationResponseError(
                f"model did not return a usable JSON object ({detail})"
                if last_error is None else f"{last_error} ({detail})",
                usage=usage,
            ) from last_error
    return envelope, usage, _elapsed_ms(started)


def _openrouter_message_text(message: Mapping[str, Any]) -> str:
    """Normalize the text shapes returned by OpenRouter providers."""

    content = message.get("content")
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, Mapping):
        for key in ("text", "content", "output_text"):
            value = content.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
        return ""
    if not isinstance(content, list):
        return ""
    parts: list[str] = []
    for block in content:
        if isinstance(block, str) and block.strip():
            parts.append(block.strip())
            continue
        if not isinstance(block, Mapping):
            continue
        for key in ("text", "content", "output_text"):
            value = block.get(key)
            if isinstance(value, str) and value.strip():
                parts.append(value.strip())
                break
    return "\n".join(parts).strip()


def _openrouter_tool_argument_texts(message: Mapping[str, Any]) -> list[str]:
    """Accept structured JSON returned as tool arguments by some providers."""

    texts: list[str] = []
    tool_calls = message.get("tool_calls")
    if not isinstance(tool_calls, list):
        return texts
    for call in tool_calls:
        if not isinstance(call, Mapping):
            continue
        function = call.get("function")
        if not isinstance(function, Mapping):
            continue
        arguments = function.get("arguments")
        if isinstance(arguments, str) and arguments.strip():
            texts.append(arguments.strip())
        elif isinstance(arguments, Mapping):
            texts.append(json.dumps(dict(arguments), ensure_ascii=False))
    return texts


def _annotation_response_format(type_key: str) -> dict[str, Any]:
    """Prefer provider-enforced structured output over best-effort JSON mode."""
    field_schema: dict[str, Any] = {}
    required_fields: list[str] = []
    for field in LANES[type_key]["fields"]:
        field_schema[field] = _annotation_field_schema(type_key, field)
        required_fields.append(field)
    return {
        "type": "json_schema",
        "json_schema": {
            "name": f"suite_{re.sub(r'[^a-zA-Z0-9_]+', '_', type_key)}_annotation",
            "strict": True,
            "schema": {
                "type": "object",
                "additionalProperties": False,
                "required": ["confidence", "gist", "type", "tags", "entities", "safety", "fields"],
                "properties": {
                    "confidence": {"type": "number", "minimum": 0, "maximum": 1},
                    "gist": {"type": "string", "maxLength": ENVELOPE_LIMITS["gist_chars"]},
                    "type": {"type": "string", "enum": LANES[type_key].get("label_vocab") or [""]},
                    "tags": {"type": "array", "maxItems": ENVELOPE_LIMITS["tags_max"], "items": {"type": "string"}},
                    "entities": {
                        "type": "array",
                        "maxItems": ENVELOPE_LIMITS["entities_max"],
                        "items": {
                            "type": "object",
                            "additionalProperties": False,
                            "required": ["kind", "value"],
                            "properties": {"kind": {"type": "string"}, "value": {"type": "string"}},
                        },
                    },
                    "safety": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["privacy", "nsfw", "flags"],
                        "properties": {
                            "privacy": {"type": "string"},
                            "nsfw": {"type": "boolean"},
                            "flags": {"type": "array", "items": {"type": "string"}, "maxItems": 16},
                        },
                    },
                    "fields": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": required_fields,
                        "properties": field_schema,
                    },
                },
            },
        },
    }


def _max_output_tokens(type_key: str) -> int:
    return int(MAX_OUTPUT_TOKENS_BY_TYPE.get(type_key, MAX_OUTPUT_TOKENS))


def _annotation_field_schema(type_key: str, field: str) -> dict[str, Any]:
    if field in {
        "key_points", "extracted_text", "media_descriptions", "media_ocr", "repos",
        "domains", "quality_flags", "visible_text", "data_points", "regions", "symbols",
        "features", "decisions", "action_items", "tools_mentioned", "files_mentioned",
        "open_questions", "topics", "participants", "notable_quotes", "artifacts", "risks",
        "user_requests", "attachments", "referenced_items", "manual_tags", "subjects",
        "objects", "location_hints", "claims", "entities_mentioned", "links", "people_orgs",
        "blockers", "dependencies", "next_steps", "broken_edges", "tasks", "affected_files",
        "evidence_refs", "follow_up", "evidence", "source_anchors", "quality_notes",
        "knowledge_gaps", "teaching_notes",
        "source_timeline", "message_evidence", "tool_events", "confidence_notes",
        "comment_evidence",
        "timestamped_summary", "speaker_turns", "screenshot_observations",
        "source_artifacts", "timeline_entries",
        "relationship_hints", "metrics", "search_phrases", "facet_candidates",
        "evidence_inventory", "atomic_facts", "exact_values", "omission_check",
    }:
        return {"type": "array", "items": {"type": "string"}}
    if field in {"visual_data", "axes", "legend", "units", "model_token_usage", "reconstruction_record"}:
        return _json_value_schema()
    if field in {"visual_detail_score", "packet_coverage_score", "handwriting_confidence", "signal_strength"}:
        return {"type": "number", "minimum": 0, "maximum": 1}
    if field in {"ocr_present", "needs_retry", "response_needed", "anomaly"}:
        return {"type": "boolean"}
    if type_key == "x" and field == "annotation_version":
        return {"type": "string", "enum": [X_PROMPT_VERSION]}
    return {"type": "string"}


def _json_value_schema(depth: int = 0) -> dict[str, Any]:
    if depth >= 2:
        return {"type": ["string", "number", "boolean", "null"]}
    return {
        "anyOf": [
            {"type": "string"},
            {"type": "number"},
            {"type": "boolean"},
            {"type": "null"},
            {"type": "array", "items": _json_value_schema(depth + 1)},
            {"type": "object", "additionalProperties": _json_value_schema(depth + 1)},
        ]
    }


def _post_openrouter_chat(api_key: str, payload: dict[str, Any]) -> dict[str, Any]:
    parsed = urlparse(OPENROUTER_CHAT_URL)
    conn: http.client.HTTPSConnection | None = None
    try:
        body = json.dumps(payload).encode("utf-8")
        # Dense DeepSeek responses regularly take longer than two minutes.  The
        # Suite job already has a hard 30-minute lease and a dollar ceiling, so
        # a short socket timeout only turns healthy paid calls into false
        # failures.  Keep this below the job lease while allowing long JSON.
        conn = http.client.HTTPSConnection(parsed.netloc, timeout=600)
        conn.request(
            "POST",
            parsed.path,
            body=body,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
                "Accept": "application/json",
                "HTTP-Referer": "http://localhost:8788",
                "X-Title": "Suite Palimpsest Annotation",
            },
        )
        res = conn.getresponse()
        raw = res.read(2_000_000)
        if res.status >= 400:
            raise RuntimeError(f"OpenRouter HTTP {res.status}: {raw.decode('utf-8', 'ignore')[:400]}")
        return json.loads(raw.decode("utf-8"))
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def _packet_text(type_key: str, packet: dict[str, Any], prompt: str) -> str:
    compact = dict(packet)
    media_refs = packet.get("media_refs") or []
    compact["media_refs"] = [
        str(path) for path in (media_refs if type_key == "x" else media_refs[:MAX_MODEL_IMAGES])
    ]
    text = json.dumps(compact, ensure_ascii=False, default=str)
    # X packets are planned against the selected model's real context window
    # before this function is called.  A fixed character cap here used to
    # reject an otherwise-valid combined multimodal request and forced costly
    # fragment calls.  Keep the legacy guard for lanes that do not yet use the
    # context-aware planner; X must preserve its complete Father packet.
    if type_key != "x" and len(text) > MAX_MODEL_TEXT_CHARS:
        raise RuntimeError(
            f"annotation packet is {len(text)} characters and requires lossless chunking; "
            "refusing to silently truncate evidence"
        )
    return (
        f"Lane: {type_key}\n"
        f"Lane prompt: {prompt}\n\n"
        "Annotate the SINGLE canonical data row below. Comments, thread, links and metrics "
        "are nested inside it (one logical item = one row). Use source_packet for provenance, "
        "source lane/provider, mother/father/child ids, timestamps, hashes, artifacts, meeting "
        "speaker/transcript/screenshot context, and AI chat token/tool/source details. "
        "Return the fixed JSON envelope only.\n"
        "All lane fields are required. If a value is unknown, use an empty string, empty array, "
        "empty object, false, 0, or the literal media_ocr value 'no legible text visible' as appropriate; "
        "do not omit keys.\n\n"
        f"CANONICAL_ROW_JSON:\n{text}"
    )


def _openrouter_image_parts(
    paths: list[Any], *, max_images: int | None = MAX_MODEL_IMAGES,
) -> tuple[list[dict[str, Any]], int]:
    parts: list[dict[str, Any]] = []
    for raw in paths:
        if max_images is not None and len(parts) >= max_images:
            break
        path = Path(str(raw)).expanduser()
        try:
            path = path.resolve()
        except OSError:
            continue
        if not path.exists() or not path.is_file() or path.stat().st_size > MAX_IMAGE_BYTES:
            continue
        mime = _mime_type(path)
        if not mime.startswith("image/"):
            continue
        encoded = base64.b64encode(path.read_bytes()).decode("ascii")
        parts.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{encoded}"}})
    return parts, len(parts)


def _mime_type(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in {".jpg", ".jpeg"}:
        return "image/jpeg"
    if suffix == ".png":
        return "image/png"
    if suffix == ".webp":
        return "image/webp"
    if suffix == ".gif":
        return "image/gif"
    return "application/octet-stream"


def _json_object_from_text(text: str) -> dict[str, Any]:
    last_error: Exception | None = None
    for candidate in _json_text_candidates(text):
        for repaired in _json_repair_candidates(candidate):
            try:
                value = json.loads(repaired)
                if isinstance(value, dict):
                    return value
            except json.JSONDecodeError as exc:
                last_error = exc
    if last_error:
        raise ValueError(f"model returned invalid JSON: {last_error}")
    raise ValueError("model did not return a JSON object")


def _json_text_candidates(text: str) -> list[str]:
    raw = str(text or "").strip()
    if not raw:
        return []
    out = [raw]
    fence = re.search(r"```(?:json)?\s*(.*?)```", raw, re.DOTALL | re.IGNORECASE)
    if fence:
        out.append(fence.group(1).strip())
    start = raw.find("{")
    end = raw.rfind("}")
    if start >= 0 and end > start:
        out.append(raw[start:end + 1])
    deduped: list[str] = []
    for item in out:
        if item and item not in deduped:
            deduped.append(item)
    return deduped


def _json_repair_candidates(text: str) -> list[str]:
    raw = str(text or "").strip()
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.IGNORECASE).strip()
    cleaned = re.sub(r"//.*?$", "", cleaned, flags=re.MULTILINE)
    cleaned = re.sub(r",(\s*[}\]])", r"\1", cleaned)
    cleaned = cleaned.replace(": True", ": true").replace(": False", ": false").replace(": None", ": null")
    out: list[str] = []
    for item in (raw, cleaned):
        if item and item not in out:
            out.append(item)
    try:
        value, _end = json.JSONDecoder().raw_decode(cleaned)
        if isinstance(value, dict):
            out.append(json.dumps(value, ensure_ascii=False))
    except Exception:
        pass
    return out


def _estimate_openrouter_cost(model: str, usage: dict[str, Any]) -> float:
    pricing = _openrouter_pricing(model)
    prompt = _float(pricing.get("prompt"))
    completion = _float(pricing.get("completion"))
    image = _float(pricing.get("image"))
    return (
        int(usage.get("input_tokens") or 0) * prompt
        + int(usage.get("output_tokens") or 0) * completion
        + int(usage.get("image_count") or 0) * image
    )


def _openrouter_pricing(model: str) -> dict[str, Any]:
    try:
        payload = json.loads(OPENROUTER_PRICE_SNAPSHOT.read_text(encoding="utf-8"))
        models = payload.get("models") if isinstance(payload.get("models"), dict) else {}
    except Exception:
        return {}
    key = str(model or "").lower().replace("models/", "")
    item = models.get(key)
    if not item and "/" not in key:
        matches = [k for k in models if k.endswith(f"/{key}")]
        item = models.get(sorted(matches, key=len)[0]) if matches else None
    pricing = item.get("pricing") if isinstance(item, dict) and isinstance(item.get("pricing"), dict) else {}
    return dict(pricing)


# NOTE: there is intentionally no _mock_envelope. Mock / dry_run writes are disabled
# end-to-end (annotate() rejects mode != "real"); nothing may ever write by:"mock".


def normalize_envelope(type_key: str, raw: dict[str, Any]) -> dict[str, Any]:
    fields = raw.get("fields") if isinstance(raw.get("fields"), dict) else {}
    allowed_fields = LANES[type_key]["fields"]
    allowed_entity = ("kind", "value")
    safety = raw.get("safety") if isinstance(raw.get("safety"), dict) else {}
    return {
        "v": ENVELOPE_VERSION,
        "by": str(raw.get("by") or "")[:80],
        "model": str(raw.get("model") or "")[:160],
        "at": str(raw.get("at") or _now())[:40],
        "confidence": max(0.0, min(1.0, _float(raw.get("confidence")))),
        "gist": str(raw.get("gist") or "")[:ENVELOPE_LIMITS["gist_chars"]],
        "type": str(raw.get("type") or "")[:80],
        "tags": [str(tag)[:80] for tag in (raw.get("tags") if isinstance(raw.get("tags"), list) else [])[:ENVELOPE_LIMITS["tags_max"]]],
        "entities": [
            {key: str(ent.get(key) or "")[:160] for key in allowed_entity}
            for ent in (raw.get("entities") if isinstance(raw.get("entities"), list) else [])[:ENVELOPE_LIMITS["entities_max"]]
            if isinstance(ent, dict)
        ],
        "safety": {
            "privacy": str(safety.get("privacy") or "private")[:40],
            "nsfw": bool(safety.get("nsfw")),
            "flags": [str(flag)[:120] for flag in (safety.get("flags") if isinstance(safety.get("flags"), list) else [])[:16]],
        },
        "fields": {field: _field_value(fields.get(field)) for field in allowed_fields},
    }


def _field_value(value: Any) -> Any:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, list):
        return [_field_value(item) for item in value[:64]]
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for key, item in list(value.items())[:48]:
            out[str(key)[:100]] = _field_value(item)
        return out
    return str(value or "")[:ENVELOPE_LIMITS["field_value_chars"]]


# ----------------------------------------------------------------------------- ledger
def _append_ledger(line: dict[str, Any]) -> None:
    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    with LEDGER_PATH.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(line) + "\n")


def _append_run_log(line: dict[str, Any]) -> None:
    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    with RUN_LEDGER_PATH.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(line) + "\n")


def spend_config() -> dict[str, Any]:
    config = {
        "schema_version": "suite-annotation-spend-config-v1",
        "cap_usd": float(SPEND_CAP_USD),
        "source": "default",
        "path": str(CONFIG_PATH.relative_to(ROOT)),
    }
    if CONFIG_PATH.exists():
        try:
            payload = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            cap = float(payload.get("cap_usd") or SPEND_CAP_USD)
            if cap > 0:
                config.update(payload if isinstance(payload, dict) else {})
                config["cap_usd"] = round(cap, 6)
                config["source"] = "runtime_config"
        except Exception:
            config["source"] = "default_config_unreadable"
    return config


def spend_cap_usd() -> float:
    try:
        cap = float(spend_config().get("cap_usd") or SPEND_CAP_USD)
        return cap if cap > 0 else float(SPEND_CAP_USD)
    except Exception:
        return float(SPEND_CAP_USD)


def update_spend_config(*, cap_usd: float, actor: str = "operator") -> dict[str, Any]:
    if cap_usd <= 0:
        raise ValueError("cap_usd must be positive")
    if cap_usd > 100:
        raise ValueError("cap_usd above 100 requires code-level approval")
    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": "suite-annotation-spend-config-v1",
        "cap_usd": round(float(cap_usd), 6),
        "updated_at": _now(),
        "updated_by": actor[:80],
        "note": "Local annotation spend safety cap. This is not the OpenRouter provider balance.",
    }
    CONFIG_PATH.write_text(json.dumps(payload, indent=1) + "\n", encoding="utf-8")
    _rebuild_summary()
    return spend_config()


def _rebuild_summary() -> dict[str, Any]:
    by_type: dict[str, float] = {}
    total = 0.0
    if LEDGER_PATH.exists():
        for raw in LEDGER_PATH.read_text(encoding="utf-8").splitlines():
            try:
                d = json.loads(raw)
            except Exception:
                continue
            usd = float(d.get("usd") or 0.0)
            by_type[d.get("type", "?")] = by_type.get(d.get("type", "?"), 0.0) + usd
            total += usd
    cap = spend_cap_usd()
    summary = {"generated_at": _now(), "total": round(total, 6),
               "by_type": {k: round(v, 6) for k, v in by_type.items()}, "cap_usd": cap}
    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    SUMMARY_PATH.write_text(json.dumps(summary, indent=1), encoding="utf-8")
    return summary


def ledger_summary() -> dict[str, Any]:
    cap = spend_cap_usd()
    if SUMMARY_PATH.exists():
        try:
            payload = json.loads(SUMMARY_PATH.read_text(encoding="utf-8"))
            if isinstance(payload, dict):
                payload["cap_usd"] = cap
                return payload
        except Exception:
            pass
    return {"total": 0.0, "by_type": {}, "cap_usd": cap}


def cap_ok(additional_usd: float = 0.0) -> bool:
    return (float(_rebuild_summary().get("total", 0.0)) + additional_usd) < spend_cap_usd()


def spend_history(limit: int = 100) -> dict[str, Any]:
    limit = max(1, min(int(limit or 100), 5000))
    rows: list[dict[str, Any]] = []
    event_rows: list[dict[str, Any]] = []
    failure_rows: list[dict[str, Any]] = []
    run_events_by_key: dict[tuple[str, str], dict[str, Any]] = {}
    by_type: dict[str, float] = {}
    by_model: dict[str, float] = {}
    by_run: dict[str, float] = {}
    token_totals = {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0, "images": 0}
    tokens_by_type: dict[str, dict[str, Any]] = {}
    tokens_by_model: dict[str, dict[str, Any]] = {}
    tokens_by_run: dict[str, dict[str, Any]] = {}
    max_token_row: dict[str, Any] = {}
    max_latency_row: dict[str, Any] = {}
    latency_values: list[float] = []
    model_latency_values: list[float] = []
    event_totals = {"row_written": 0, "row_failed": 0, "rows_with_latency": 0}
    total = 0.0
    ledger_rows_total = 0

    def compact_packet_summary(packet: Any) -> dict[str, Any]:
        packet = packet if isinstance(packet, dict) else {}
        child_counts = packet.get("child_counts") if isinstance(packet.get("child_counts"), dict) else {}
        return {
            "token_estimate": int(packet.get("token_estimate") or 0),
            "artifact_path_count": int(packet.get("artifact_path_count") or 0),
            "media_ref_count": int(packet.get("media_ref_count") or 0),
            "external_ref_count": int(packet.get("external_ref_count") or 0),
            "raw_evidence_ref_count": int(packet.get("raw_evidence_ref_count") or 0),
            "nested_comment_count": int(packet.get("nested_comment_count") or 0),
            "source_lane_id": str(packet.get("source_lane_id") or ""),
            "source_provider": str(packet.get("source_provider") or ""),
            "content_hash": str(packet.get("content_hash") or ""),
            "child_counts": {str(k): int(v or 0) for k, v in child_counts.items()},
        }

    def percentile(values: list[float], q: float) -> float:
        if not values:
            return 0.0
        ordered = sorted(values)
        idx = min(len(ordered) - 1, max(0, int(round((len(ordered) - 1) * q))))
        return ordered[idx]

    if RUN_LEDGER_PATH.exists():
        for raw in RUN_LEDGER_PATH.read_text(encoding="utf-8").splitlines():
            try:
                event = json.loads(raw)
            except Exception:
                continue
            if not isinstance(event, dict):
                continue
            event_name = str(event.get("event") or "")
            if event_name not in {"row_written", "row_failed"}:
                continue
            status = "failed" if event_name == "row_failed" else "ok"
            run_id = str(event.get("run_id") or "")
            row_id = str(event.get("row_id") or "")
            latency_ms = float(event.get("latency_ms") or 0.0)
            model_latency_ms = float(event.get("model_latency_ms") or 0.0)
            if latency_ms > 0:
                latency_values.append(latency_ms)
                event_totals["rows_with_latency"] += 1
            if model_latency_ms > 0:
                model_latency_values.append(model_latency_ms)
            event_totals[event_name] += 1
            payload = {
                "ts": event.get("ts") or "",
                "status": status,
                "event": event_name,
                "type": str(event.get("type") or "?"),
                "row_id": row_id,
                "run_id": run_id,
                "model": str(event.get("model") or ""),
                "title": str(event.get("title") or "")[:180],
                "data_id": str(event.get("data_id") or "")[:180],
                "source_type": str(event.get("source_type") or "")[:80],
                "tokens_in": int(event.get("tokens_in") or 0),
                "tokens_out": int(event.get("tokens_out") or 0),
                "total_tokens": int(event.get("total_tokens") or 0)
                or int(event.get("tokens_in") or 0) + int(event.get("tokens_out") or 0),
                "images": int(event.get("images") or 0),
                "usd": round(float(event.get("usd") or 0.0), 6),
                "latency_ms": round(latency_ms, 2),
                "model_latency_ms": round(model_latency_ms, 2),
                "token_estimate": int(event.get("token_estimate") or 0),
                "version_id": str(event.get("version_id") or ""),
                "version_count": int(event.get("version_count") or 0),
                "packet": compact_packet_summary(event.get("packet_summary")),
                "error": _sanitize_provider_error(str(event.get("error") or ""))[:500],
            }
            event_rows.append(payload)
            if event_name == "row_written":
                run_events_by_key[(run_id, row_id)] = payload
            else:
                failure_rows.append(payload)
            if latency_ms > float(max_latency_row.get("latency_ms") or 0.0):
                max_latency_row = dict(payload)

    if LEDGER_PATH.exists():
        for raw in LEDGER_PATH.read_text(encoding="utf-8").splitlines():
            ledger_rows_total += 1
            try:
                row = json.loads(raw)
            except Exception:
                continue
            if not isinstance(row, dict):
                continue
            usd = float(row.get("usd") or 0.0)
            total += usd
            type_key = str(row.get("type") or "?")
            model = str(row.get("model") or "?")
            run_id = str(row.get("run_id") or "")
            tokens_in = int(row.get("tokens_in") or 0)
            tokens_out = int(row.get("tokens_out") or 0)
            total_tokens = int(row.get("total_tokens") or 0)
            images = int(row.get("images") or 0)
            if not total_tokens:
                total_tokens = tokens_in + tokens_out
            event_payload = run_events_by_key.get((run_id, str(row.get("row_id") or "")), {})
            by_type[type_key] = by_type.get(type_key, 0.0) + usd
            by_model[model] = by_model.get(model, 0.0) + usd
            if run_id:
                by_run[run_id] = by_run.get(run_id, 0.0) + usd
            token_totals["input_tokens"] += tokens_in
            token_totals["output_tokens"] += tokens_out
            token_totals["total_tokens"] += total_tokens
            token_totals["images"] += images
            row_payload = {
                "ts": row.get("ts") or "",
                "type": type_key,
                "row_id": row.get("row_id") or "",
                "run_id": run_id,
                "model": model,
                "tokens_in": tokens_in,
                "tokens_out": tokens_out,
                "total_tokens": total_tokens,
                "images": images,
                "usd": round(usd, 6),
                "cost_source": row.get("cost_source") or "",
                "status": str(event_payload.get("status") or "ok"),
                "latency_ms": float(event_payload.get("latency_ms") or 0.0),
                "model_latency_ms": float(event_payload.get("model_latency_ms") or 0.0),
                "title": str(event_payload.get("title") or ""),
                "data_id": str(event_payload.get("data_id") or ""),
                "source_type": str(event_payload.get("source_type") or ""),
                "token_estimate": int(event_payload.get("token_estimate") or 0),
                "packet": event_payload.get("packet") if isinstance(event_payload.get("packet"), dict) else {},
            }
            rows.append(row_payload)
            if total_tokens > int(max_token_row.get("total_tokens") or 0):
                max_token_row = dict(row_payload)

            def add_token_bucket(bucket: dict[str, dict[str, Any]], key: str) -> None:
                item = bucket.setdefault(
                    key,
                    {
                        "rows": 0,
                        "input_tokens": 0,
                        "output_tokens": 0,
                        "total_tokens": 0,
                        "images": 0,
                        "usd": 0.0,
                        "latest_ts": "",
                    },
                )
                item["rows"] += 1
                item["input_tokens"] += tokens_in
                item["output_tokens"] += tokens_out
                item["total_tokens"] += total_tokens
                item["images"] += images
                item["usd"] += usd
                item["latest_ts"] = max(str(item.get("latest_ts") or ""), str(row_payload["ts"] or ""))

            add_token_bucket(tokens_by_type, type_key)
            add_token_bucket(tokens_by_model, model)
            if run_id:
                add_token_bucket(tokens_by_run, run_id)
    rows = rows[-limit:]
    event_rows = event_rows[-limit:]
    failure_rows = failure_rows[-min(limit, 100):]
    def compact_token_bucket(bucket: dict[str, dict[str, Any]], *, limit_items: int = 20) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for key, item in sorted(bucket.items(), key=lambda pair: int(pair[1].get("total_tokens") or 0), reverse=True)[:limit_items]:
            out[key] = {
                "rows": int(item.get("rows") or 0),
                "input_tokens": int(item.get("input_tokens") or 0),
                "output_tokens": int(item.get("output_tokens") or 0),
                "total_tokens": int(item.get("total_tokens") or 0),
                "images": int(item.get("images") or 0),
                "usd": round(float(item.get("usd") or 0.0), 6),
                "latest_ts": str(item.get("latest_ts") or ""),
            }
        return out

    latency_totals = {
        "rows": len(latency_values),
        "avg_ms": round(sum(latency_values) / len(latency_values), 2) if latency_values else 0.0,
        "p50_ms": round(percentile(latency_values, 0.50), 2),
        "p95_ms": round(percentile(latency_values, 0.95), 2),
        "max_ms": round(max(latency_values), 2) if latency_values else 0.0,
        "model_avg_ms": round(sum(model_latency_values) / len(model_latency_values), 2) if model_latency_values else 0.0,
        "model_p95_ms": round(percentile(model_latency_values, 0.95), 2),
    }

    return {
        "schema_version": "suite-annotation-spend-history-v1",
        "generated_at": _now(),
        "total_usd": round(total, 6),
        "cap_usd": spend_cap_usd(),
        "remaining_usd": round(max(0.0, spend_cap_usd() - total), 6),
        "row_count": len(rows),
        "ledger_rows_total": ledger_rows_total,
        "by_type": {k: round(v, 6) for k, v in sorted(by_type.items())},
        "by_model": {k: round(v, 6) for k, v in sorted(by_model.items(), key=lambda item: -item[1])[:20]},
        "by_run": {k: round(v, 6) for k, v in sorted(by_run.items(), key=lambda item: -item[1])[:20]},
        "token_totals": token_totals,
        "tokens_by_type": compact_token_bucket(tokens_by_type),
        "tokens_by_model": compact_token_bucket(tokens_by_model),
        "tokens_by_run": compact_token_bucket(tokens_by_run),
        "max_token_row": max_token_row,
        "latency_totals": latency_totals,
        "event_totals": event_totals,
        "max_latency_row": max_latency_row,
        "recent_failures": list(reversed(failure_rows)),
        "event_rows": list(reversed(event_rows)),
        "rows": list(reversed(rows)),
    }


# ----------------------------------------------------------------------------- helpers
def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S")


def _safe_json(raw: Any) -> Any:
    try:
        return json.loads(raw or "{}")
    except Exception:
        return {}


def _rough_tokens(text: str) -> int:
    return max(1, len(str(text)) // 4)


def _float(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _elapsed_ms(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 2)
