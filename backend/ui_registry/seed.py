"""Seed the approved familiar UI contract without importing Claude's mutable rows."""

from __future__ import annotations

import uuid
from typing import Any

from backend.db.ids import stable_uuid


ACTIVE_UI = (
    ("nav.today", "navigation", "today", "On This Day", "", "", "?page=today", 10, {"icon": "🕰️", "page_key": "today"}),
    ("nav.tools", "navigation", "tools", "Tools", "", "", "?page=tools", 20, {"icon": "🧰", "page_key": "tools"}),
    ("nav.signals", "navigation", "signals", "Signals", "", "", "?page=newspaper", 30, {"icon": "📡", "page_key": "newspaper"}),
    ("nav.suite", "navigation", "suite", "Suite", "", "", "?page=suite", 40, {"icon": "🗂️", "page_key": "suite"}),
    ("nav.enrichment", "navigation", "enrichment", "Enrichment", "", "", "?page=annotation", 50, {"icon": "🏷️", "page_key": "annotation"}),
    ("nav.rag", "navigation", "rag", "RAG", "", "", "?page=rag", 60, {"icon": "⇄", "page_key": "rag"}),
    ("nav.live-map", "navigation", "live-map", "Live Map", "", "", "?page=map", 70, {"icon": "🧭", "page_key": "map"}),
    ("page.today", "page", "today", "On This Day", "father.timeline.summary", "GET", "?page=today", 110, {}),
    ("panel.calendar-day", "panel", "calendar-day", "Calendar Day", "father.calendar.day", "GET", "?page=today&view=calendar&grain=Day", 111, {"source": "palimpsest_father"}),
    ("page.tools", "page", "tools", "Tools", "tools.catalogue", "GET", "?page=tools", 120, {}),
    ("page.signals", "page", "signals", "Signals", "signals.list", "GET", "?page=newspaper", 130, {}),
    ("page.suite", "page", "suite", "Suite", "system.manifest", "GET", "?page=suite", 140, {}),
    ("page.enrichment", "page", "enrichment", "Enrichment", "model_gate.status", "GET", "?page=annotation", 150, {}),
    ("page.rag", "page", "rag", "RAG", "father.rag.retrieve", "POST", "?page=rag", 160, {"read_only": True}),
    ("page.live-map", "page", "live-map", "Live Map", "health.status", "GET", "?page=map", 170, {"derived": True}),
    ("control.refresh", "control", "global", "Refresh", "", "", "", 900, {"local_only": True}),
    ("control.api-health", "control", "global", "API health", "health.live", "GET", "", 910, {}),
    ("control.aichat-import", "control", "aichat", "Local pull", "aichats.historical_import.request", "POST", "?page=tools&tool=aichat", 920, {"queue": "kafka", "idempotent": True}),
    ("control.x-pull", "control", "x_scraper", "Collect fresh X", "x.source_action.create", "POST", "?page=tools&tool=x", 925, {"queue": "kafka", "idempotent": True}),
    ("control.meeting-source", "control", "meeting", "Meeting source actions", "meetings.source_action.create", "POST", "?page=tools&tool=meeting", 930, {"queue": "kafka", "idempotent": True}),
    ("control.meeting-paid-transcript", "control", "meeting", "Enhance with paid transcript", "meetings.paid_transcription.create", "POST", "?page=tools&tool=meeting", 931, {"queue": "kafka", "spend": True, "idempotent": True}),
    ("control.meeting-speaker-tag", "control", "meeting", "Register and tag speaker", "meetings.speakers.assign", "POST", "?page=tools&tool=meeting", 932, {"human_confirmation": True, "idempotent": True}),
    ("control.wallet-openrouter", "control", "enrichment-wallet", "OpenRouter key", "wallet.openrouter.update", "POST", "?page=annotation&view=wallet", 940, {"secret_store": True, "confirmation": True, "idempotent": True}),
    ("control.wallet-model-refresh", "control", "enrichment-wallet", "Refresh live VLMs", "models.catalogue.refresh-openrouter", "POST", "?page=annotation&view=wallet", 941, {"official_sdk": True, "servant_only": True, "idempotent": True}),
    ("control.wallet-maker-gate", "control", "enrichment-wallet", "Approve model company", "models.maker-approvals.update", "POST", "?page=annotation&view=wallet", 942, {"human_approval": True, "does_not_select_model": True, "idempotent": True}),
    ("control.annotation-model-choice", "control", "enrichment", "Choose annotation model", "annotations.model-choices.update", "POST", "?page=annotation", 943, {"company_gate_required": True, "does_not_run_model": True, "idempotent": True}),
)


DENIED_LEGACY_CONTROLS = (
    ("legacy.annotation.run", "/api/annotation/run"),
    ("legacy.annotation.cancel", "/api/annotation/cancel"),
    ("legacy.annotation.spend-config", "/api/annotation/spend-config"),
    ("legacy.openrouter.config", "/api/openrouter/config"),
    ("legacy.openrouter.model-registry", "/api/openrouter/model-registry"),
    ("legacy.rag.transfer", "/api/rag/transfer"),
    ("legacy.switchboard.company-add", "/api/switchboard/company/add"),
    ("legacy.switchboard.project-add", "/api/switchboard/project/add"),
    ("legacy.aichat.local-pull", "/api/palimpsest/actions/aichat/local-pull"),
    ("legacy.finance.extract", "/api/palimpsest/actions/finance/extract"),
    ("legacy.finance.sync", "/api/palimpsest/actions/finance/sync"),
    ("legacy.finance.validate", "/api/palimpsest/actions/finance/validate-liteparse"),
    ("legacy.gmail.pull-body", "/api/gmail/pull-body"),
    ("legacy.gmail.refresh", "/api/gmail/refresh"),
    ("legacy.gmail.tags", "/api/gmail/tags"),
    ("legacy.meeting.scan", "/api/palimpsest/actions/meeting/scan-inbox"),
    ("legacy.meeting.start", "/api/palimpsest/actions/meeting/start"),
    ("legacy.open-target", "/api/palimpsest/actions/open-target"),
    ("legacy.x.sync", "/api/palimpsest/actions/x/sync"),
    ("legacy.website-events.pull", "/api/palimpsest/actions/webs/pull"),
    ("legacy.finance.tags", "/api/finance/tags"),
    ("legacy.media.ingest", "/api/palimpsest/actions/media/ingest"),
)


def seed_current_ui(connection: Any, approval_agentops_id: uuid.UUID) -> dict[str, int]:
    try:
        from psycopg2.extras import Json
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("psycopg2 is required for the UI registry") from exc
    inserted = 0
    with connection.cursor() as cursor:
        for (
            logical_key,
            item_kind,
            surface_key,
            label,
            route_id,
            method,
            ui_path,
            sort_order,
            metadata,
        ) in ACTIVE_UI:
            cursor.execute(
                """
                INSERT INTO suite_ui_registry_versions(
                    ui_registry_version_id, logical_key, version, item_kind,
                    surface_key, label, route_id, route_method, ui_path,
                    sort_order, is_active, approval_agentops_id, metadata
                ) VALUES (%s, %s, 1, %s, %s, %s, %s, %s, %s, %s, TRUE, %s, %s)
                ON CONFLICT (logical_key, version) DO NOTHING
                """,
                (
                    stable_uuid("servant.ui", logical_key, 1), logical_key, item_kind,
                    surface_key, label, route_id, method, ui_path, sort_order,
                    approval_agentops_id, Json(metadata),
                ),
            )
            inserted += cursor.rowcount
        for index, (logical_key, legacy_path) in enumerate(DENIED_LEGACY_CONTROLS, start=1):
            cursor.execute(
                """
                INSERT INTO suite_ui_registry_versions(
                    ui_registry_version_id, logical_key, version, item_kind,
                    surface_key, label, sort_order, is_active,
                    approval_agentops_id, metadata
                ) VALUES (%s, %s, 1, 'control', 'legacy', %s, %s, FALSE, %s, %s)
                ON CONFLICT (logical_key, version) DO NOTHING
                """,
                (
                    stable_uuid("servant.ui", logical_key, 1), logical_key,
                    logical_key.removeprefix("legacy.").replace("-", " "),
                    2000 + index, approval_agentops_id,
                    Json({"legacy_path": legacy_path, "denied_reason": "bypasses_v2_safety"}),
                ),
            )
            inserted += cursor.rowcount
    connection.commit()
    return {
        "inserted": inserted,
        "active": len(ACTIVE_UI),
        "denied_legacy_controls": len(DENIED_LEGACY_CONTROLS),
    }
