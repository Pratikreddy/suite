#!/usr/bin/env python3
"""Suite read API.

Small stdlib HTTP server for the current Suite UI. JSON files are import
sources only; request handlers serve lane status and materialized projections
from the live Suite database selected by runtime/suite-db.json.
"""

from __future__ import annotations

import argparse
import calendar as cal
import hashlib
import html
import http.client
import io
import importlib.util
import json
import logging
import mimetypes
import os
import re
import shlex
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import traceback
import uuid
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import parse_qs, quote, unquote, urlparse
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Real structured logging: every unhandled request exception used to vanish
# (do_GET/do_POST had no except clause and log_message() was overridden to a
# no-op), so a crash left zero diagnostic trail beyond a broken client
# connection. logger.error(..., exc_info=True) below is the fix; other
# backend modules should get their logger the same way (logging.getLogger(__name__)
# after this basicConfig call has run once via import of this module).
_LOG_DIR = ROOT / "runtime" / "logs"
_LOG_DIR.mkdir(parents=True, exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    handlers=[logging.FileHandler(_LOG_DIR / "read-api-errors.log")],
)
logger = logging.getLogger("suite.read_api")

from backend.api import db as suite_db
from backend.api import runtime_optional
from backend.api.bootstrap import agent_ops_file_status, ensure_install_layout
from backend.config import PORTS
from backend.path_policy import (
    FINANCE_PROVIDER_ROOT,
    LIVE_DATA_ROOT,
    MEDIA_INBOX,
    MEETING_INBOX,
    PRATIKR_FRONTEND_ROOT,
    SWITCHBOARD_TASK_LEDGER_ROOTS,
    TWIT_PROJECT_ROOT,
    XSCRAPIN_ROOT,
    ensure_inboxes,
)
from backend.mother.schema import (
    AICHATS_TYPED_COLUMNS,
    CHILD_TYPED_COLUMNS,
    CHILD_TABLE_ID_COLUMNS,
    CHILD_TABLE_NAMES,
    PALIMPSEST_API_COLUMNS,
    PALIMPSEST_DBEAVER_VIEWS,
    PALIMPSEST_KIND_CONFIG,
    SUITE_DATA_REGISTRY_TABLE,
    child_extra_columns,
    create_palimpsest_schema,
)
from backend.children.contracts import load_contract


ensure_inboxes()
LOCAL_TZ = ZoneInfo("Asia/Kolkata")
ACTIVITY_QUERY_LIMIT_DEFAULT = 500
ACTIVITY_QUERY_LIMIT_MAX = 2000
ACTIVITY_QUERY_DETAIL_LIMIT_MAX = 50000
FINANCE_PREVIEW_LIMIT_DEFAULT = 200
FINANCE_PREVIEW_LIMIT_MAX = 1000
FINANCE_PREVIEW_DETAIL_LIMIT_MAX = 20000
OPENROUTER_SECRET_PATH = ROOT / "runtime" / "secrets" / "openrouter.json"
OPENROUTER_KEY_URL = "https://openrouter.ai/api/v1/key"
OPENROUTER_CREDITS_URL = "https://openrouter.ai/api/v1/credits"
LOCAL_LLM_OLLAMA_URL = os.environ.get("SUITE_LOCAL_LLM_OLLAMA_URL", "http://192.168.3.47:11434").rstrip("/")
LOCAL_LLM_RECOMMENDED_MODELS = (
    "qwen3-vl:30b",
    "qwen3-vl:32b",
    "qwen3:30b",
    "deepseek-r1:32b",
    "gemma3:27b",
    "mistral-small3.2",
    "openbmb/minicpm-o2.6",
)
DOWNLOADS_MEDIA_ROOTS = (
    Path("/Users/p/Downloads/Charts"),
    Path("/Users/p/Downloads/Maps"),
)
PRODUCT_SOURCE_LABEL = "source: father"
CHILD_SOURCE_LABEL = "source: child table/internal"
LOCAL_ANNOTATION_LEDGER_SOURCE_LABEL = "source: local annotation ledger"
PROVIDER_LIVE_SOURCE_LABEL = "source: provider live"
PRODUCT_SOURCE_KIND = "palimpsest_father"
CHILD_SOURCE_KIND = "child_table_internal"
LOCAL_LEDGER_SOURCE_KIND = "local_annotation_ledger"
PROVIDER_LIVE_SOURCE_KIND = "provider_live_openrouter"
_AICHAT_HAS_V2_CACHE: tuple[float, bool] | None = None
_AICHAT_DAILY_SCOPE_CACHE: tuple[float, str, tuple[Any, ...]] | None = None
PRODUCT_READ_CONTRACT = {
    "product_surface": PRODUCT_SOURCE_LABEL,
    "child_surface": CHILD_SOURCE_LABEL,
    "mother_table": "suite_data_registry",
    "father_table": "palimpsest",
    "rule": "Normal product UI and annotation consume Palimpsest father rows; child tables are ingest/source-detail/admin exceptions.",
    "identity_rule": "suite_data_registry controls row types, source lanes, consumption lanes, IDs, privacy, and cardinality; child and father rows use registry-derived identity.",
    "canonicalization_rule": "Many child facts can collapse into one canonical Palimpsest father row for product and annotation consumption.",
}
PRODUCT_FATHER_FALLBACK = "Use /api/palimpsest/activities for normal product/card reads backed by Palimpsest father projections."


def product_source_metadata(surface_kind: str, *, source_detail: str = "") -> dict[str, Any]:
    source_contract = {
        **PRODUCT_READ_CONTRACT,
        "classification": "product father projection",
        "source_label": PRODUCT_SOURCE_LABEL,
        "source_kind": PRODUCT_SOURCE_KIND,
        "surface_kind": surface_kind,
    }
    if source_detail:
        source_contract["source_detail"] = source_detail
    metadata: dict[str, Any] = {
        "source_label": PRODUCT_SOURCE_LABEL,
        "source_kind": PRODUCT_SOURCE_KIND,
        "surface_kind": surface_kind,
        "source_contract": source_contract,
        "read_contract": PRODUCT_READ_CONTRACT,
    }
    if source_detail:
        metadata["source_detail"] = source_detail
    return metadata


def with_product_source_metadata(
    payload: dict[str, Any],
    surface_kind: str,
    *,
    source_detail: str = "",
) -> dict[str, Any]:
    for key, value in product_source_metadata(surface_kind, source_detail=source_detail).items():
        payload.setdefault(key, value)
    return payload


def child_source_metadata(
    surface_kind: str,
    exception_reason: str,
    *,
    product_fallback: str = PRODUCT_FATHER_FALLBACK,
) -> dict[str, Any]:
    source_contract = {
        **PRODUCT_READ_CONTRACT,
        "classification": "child/source-detail exception",
        "source_label": CHILD_SOURCE_LABEL,
        "source_kind": CHILD_SOURCE_KIND,
        "surface_kind": surface_kind,
        "exception_reason": exception_reason,
    }
    if product_fallback:
        source_contract["product_fallback"] = product_fallback
    metadata: dict[str, Any] = {
        "source_label": CHILD_SOURCE_LABEL,
        "source_kind": CHILD_SOURCE_KIND,
        "surface_kind": surface_kind,
        "source_contract": source_contract,
        "exception_reason": exception_reason,
    }
    if product_fallback:
        metadata["product_fallback"] = product_fallback
    return metadata


def with_child_source_metadata(
    payload: dict[str, Any],
    surface_kind: str,
    exception_reason: str,
    *,
    product_fallback: str = PRODUCT_FATHER_FALLBACK,
) -> dict[str, Any]:
    for key, value in child_source_metadata(surface_kind, exception_reason, product_fallback=product_fallback).items():
        payload.setdefault(key, value)
    return payload


def with_local_source_metadata(
    payload: dict[str, Any],
    surface_kind: str,
    source_label: str,
    source_detail: str,
) -> dict[str, Any]:
    payload.setdefault("source_label", source_label)
    payload.setdefault("source_kind", LOCAL_LEDGER_SOURCE_KIND)
    payload.setdefault("surface_kind", surface_kind)
    payload.setdefault("source_detail", source_detail)
    payload.setdefault(
        "source_contract",
        {
            **PRODUCT_READ_CONTRACT,
            "classification": "local ledger/source detail",
            "source_label": source_label,
            "source_kind": LOCAL_LEDGER_SOURCE_KIND,
            "surface_kind": surface_kind,
            "source_detail": source_detail,
            "product_fallback": PRODUCT_FATHER_FALLBACK,
        },
    )
    return payload


AI_USAGE_SOURCE_EXCEPTION = (
    "Reads the aichats child table for assistant usage, token, and source detail; normal product UI should prefer Palimpsest father projections."
)
AICHAT_SOURCE_EXCEPTION = (
    "Reads aichats child rows for message, thread, token, and source-id detail that is intentionally outside the normal Palimpsest father projection."
)
TOOL_SOURCE_EXCEPTION = (
    "Tool pages expose lane-specific child/internal counts, source detail, and operator controls; normal product surfaces should prefer Palimpsest father rows."
)
MEETING_SOURCE_EXCEPTION = (
    "Meeting detail resolves manifest, transcript, screenshot, and media artifacts behind a Palimpsest father meeting row; artifact views are child/source-detail."
)
TIMESTAMP_COLUMNS = ("updated_at", "captured_at", "happened_at", "event_at", "created_at", "imported_at")
ANNOTATION_ROWS_MAX_LIMIT = 5000
ANNOTATION_ROWS_COMPACT_MAX_LIMIT = 200

from backend.mother.registry import registry_payload as suite_registry_payload
from backend.mother.registry import tools_payload as suite_tools_payload
from backend.children._shared import annotation as ann
from backend.sync import action_events
from backend.sync import action_queue


def _local_day(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        stamp = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return text[:10] if re.match(r"^\d{4}-\d{2}-\d{2}", text) else ""
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=UTC)
    return stamp.astimezone(LOCAL_TZ).date().isoformat()


def _utc_range_for_local_day(day: date) -> tuple[str, str]:
    start_local = datetime(day.year, day.month, day.day, tzinfo=LOCAL_TZ)
    end_local = start_local + timedelta(days=1)
    return start_local.astimezone(UTC).isoformat(), end_local.astimezone(UTC).isoformat()


def _utc_range_for_local_month(year: int, month: int) -> tuple[str, str]:
    start_local = datetime(year, month, 1, tzinfo=LOCAL_TZ)
    if month == 12:
        end_local = datetime(year + 1, 1, 1, tzinfo=LOCAL_TZ)
    else:
        end_local = datetime(year, month + 1, 1, tzinfo=LOCAL_TZ)
    return start_local.astimezone(UTC).isoformat(), end_local.astimezone(UTC).isoformat()


def _utc_range_for_local_year(year: int) -> tuple[str, str]:
    start_local = datetime(year, 1, 1, tzinfo=LOCAL_TZ)
    end_local = datetime(year + 1, 1, 1, tzinfo=LOCAL_TZ)
    return start_local.astimezone(UTC).isoformat(), end_local.astimezone(UTC).isoformat()


def _previous_month_day(month_day: str) -> str:
    try:
        month, day = [int(part) for part in month_day.split("-", 1)]
        return (date(2024, month, day) - timedelta(days=1)).strftime("%m-%d")
    except (TypeError, ValueError):
        return ""


def _truthy_param(params: dict[str, list[str]], *keys: str) -> bool:
    for key in keys:
        value = str((params.get(key) or [""])[0]).strip().lower()
        if value in {"1", "true", "yes", "full", "detail"}:
            return True
    return False


def _bounded_limit(
    params: dict[str, list[str]],
    *,
    default: int,
    max_limit: int,
    detail_max_limit: int | None = None,
    detail: bool = False,
) -> dict[str, Any]:
    requested = _int_param(params, "limit", default) if "limit" in params else default
    requested = max(1, requested)
    ceiling = detail_max_limit if detail and detail_max_limit else max_limit
    effective = max(1, min(requested, int(ceiling)))
    return {
        "requested_limit": requested,
        "limit": effective,
        "max_limit": int(ceiling),
        "normal_max_limit": int(max_limit),
        "detail_max_limit": int(detail_max_limit or max_limit),
        "cap_applied": effective < requested,
        "detail": bool(detail),
    }


def _limit_alias_params(params: dict[str, list[str]], *aliases: str) -> dict[str, list[str]]:
    if "limit" in params:
        return params
    for alias in aliases:
        if alias in params:
            copied = dict(params)
            copied["limit"] = params[alias]
            return copied
    return params


def _existing_or_live(path: Path) -> Path:
    if path.exists() or LIVE_DATA_ROOT == ROOT:
        return path
    try:
        live_path = LIVE_DATA_ROOT / path.relative_to(ROOT)
    except ValueError:
        return path
    return live_path if live_path.exists() else path


for package_root in (ROOT / "backend" / "father",):
    if str(package_root) not in sys.path:
        sys.path.insert(0, str(package_root))
GATE_PATH = ROOT / "suite-data-gate.json"
DATA_ROOT = ROOT / "data"
PROJECT_TREE_PATH = DATA_ROOT / "children" / "switchboard" / "source" / "evidence" / "project-tree-projection.json"
BRIC_REGISTRY_PATH = DATA_ROOT / "children" / "switchboard" / "source" / "evidence" / "brick-registry.json"
PRATIKR_PUBLIC_DATA_ROOT = PRATIKR_FRONTEND_ROOT / "public" / "data"
PRATIKR_ARTICLES_PATH = PRATIKR_FRONTEND_ROOT / "src" / "lib" / "articles.ts"
MEETINGS_PATH = ROOT / "documentation" / "2026-06-01-suite-v1-meeting-library-full-sweep.json"
MEETING_EXTRACTOR_ROOT = DATA_ROOT / "children" / "meetings"
MEETING_EXTRACTOR_ROOT = _existing_or_live(MEETING_EXTRACTOR_ROOT)
LIVE_MEETING_EXTRACTOR_ROOT = LIVE_DATA_ROOT / "data" / "children" / "meetings"
if (LIVE_MEETING_EXTRACTOR_ROOT / "library").exists():
    MEETING_EXTRACTOR_ROOT = LIVE_MEETING_EXTRACTOR_ROOT
MEETING_RAW_ARCHIVE_LEDGER = MEETING_EXTRACTOR_ROOT / "state" / "raw_archive_ledger.jsonl"
MEETING_RAW_DELETION_LEDGER = MEETING_EXTRACTOR_ROOT / "state" / "raw_deletion_ledger.jsonl"
PALIMPSEST_FAST_HTML = ROOT / "frontend" / "suite.html"
MEETING_INDEX_PATH = MEETING_EXTRACTOR_ROOT / "state" / "meetings_index.json"
LEGACY_MEETING_EXTRACTOR_ROOTS = (
    ROOT / "palimpsest" / "meeting-extractor",
    LIVE_DATA_ROOT / "palimpsest" / "meeting-extractor",
)
SOURCE_REFS_PATH = ROOT / "documentation" / "2026-06-01-suite-v1-local-source-ref-index.json"
SWITCHBOARD_TASKS_COMPLETED_MD = DATA_ROOT / "children" / "switchboard" / "source" / "local" / "tasks-completed.md"
ACTIONS_DIR = DATA_ROOT / "children" / "meetings" / "actions"
ACTIONS_DIR = _existing_or_live(ACTIONS_DIR)
ACTION_RESOURCE_SAMPLE_SCHEMA_VERSION = "suite-action-resource-sample-v1"
ACTION_RESOURCE_SAMPLE_MIN_SECONDS = 5
MEDIA_ROOT = DATA_ROOT / "children" / "media" / "runtime"
MEDIA_ROOT = _existing_or_live(MEDIA_ROOT)
MEDIA_INDEX = MEDIA_ROOT / "media-index.jsonl"
READ_MODEL_MUTATION_MARKER = ROOT / "runtime" / "read-model-mutated-at.json"
COMMUNICATIONS_ROOT = DATA_ROOT / "children" / "communications" / "runtime"
COMMUNICATIONS_ROOT = _existing_or_live(COMMUNICATIONS_ROOT)
MATRIX_EVENTS_INDEX = COMMUNICATIONS_ROOT / "matrix-events.jsonl"
FINANCE_PROVIDER_DB = FINANCE_PROVIDER_ROOT / "data" / "app.db"
FINANCE_TOOLS = ROOT / "backend" / "children" / "finances" / "tools.py"
MEDIA_INGEST = ROOT / "backend" / "children" / "media" / "media_ingest.py"
MEETING_BRIC = ROOT / "backend" / "children" / "meetings" / "tools.py"
RAG_RETRIEVAL_BUILD = ROOT / "backend" / "father" / "rag_retrieval_build.py"
ASSISTANT_USAGE_BUILD = ROOT / "backend" / "children" / "aichats" / "tools.py"
SUITE_DATA_SYNC = ROOT / "backend" / "sync" / "manager.py"
SUITE_X_COLLECT_SYNC = ROOT / "backend" / "children" / "x" / "tools.py"
PALIMPSEST_PRIVATE_ROOT = DATA_ROOT / "father" / "palimpsest" / "private" / "palimpsest-rag"
PALIMPSEST_PRIVATE_ROOT = _existing_or_live(PALIMPSEST_PRIVATE_ROOT)
RAG_ROOT = ROOT / "agent-ops" / "rag"
RAG_TEXT_COLLECTION = "palimpsest_text"
RAG_MEDIA_COLLECTION = "palimpsest_media"
RAG_DEFAULT_TEXT_DIM = 3072
RAG_DEFAULT_MEDIA_DIM = 3072
ASSISTANT_TIMELINE_RECORDS = PALIMPSEST_PRIVATE_ROOT / "timeline" / "assistant_ingestion_records.jsonl"
ASSISTANT_USAGE_INDEX_ROOT = PALIMPSEST_PRIVATE_ROOT / "index" / "assistant-usage" / "v2"
ASSISTANT_USAGE_LATEST = ASSISTANT_USAGE_INDEX_ROOT / "latest.json"
ASSISTANT_LATEST_MANIFEST = PALIMPSEST_PRIVATE_ROOT / "manifests" / "latest.json"
CLAUDE_PROJECTS_ROOT = Path.home() / ".claude" / "projects"
SUITE_PYTHON = ROOT / "runtime" / "venv" / "bin" / "python"
SUITE_PYTHON = _existing_or_live(SUITE_PYTHON)
TWIT_ROOT = ROOT / "backend" / "children" / "x" / "twitter"
TWIT_PYTHON = TWIT_PROJECT_ROOT / ".venv" / "bin" / "python"
TWIT_RUNTIME_DIR = DATA_ROOT / "children" / "x" / "runtime"
TWIT_RUNTIME_DIR = _existing_or_live(TWIT_RUNTIME_DIR)
TWIT_EXPORT_DIR = DATA_ROOT / "exports" / "palimpsest" / "twitter"
TWIT_DB = TWIT_RUNTIME_DIR / "db" / "twit.db"
XSCRAPIN_PYTHON = XSCRAPIN_ROOT / ".venv" / "bin" / "python"
XSCRAPIN_MAIN = XSCRAPIN_ROOT / "main.py"
SCHEMA_VERSION = "suite-node-read-api-v1"
LANE_SCHEMA_VERSION = "suite-lane-status-v1"
DEFAULT_SUITE_VERSION = "1.5"
DEFAULT_NODE_ID_TEMPLATE = "suite-v{suite_version}-local-manager"

_AICHAT_SOURCE_PATH_CACHE: dict[str, Any] = {"built_at": 0.0, "paths": {}}
NODE_ID = "suite-v1.5-local-manager"
NODE_TYPE = "manager"
PRIVACY_DEFAULT = "private"
DEFAULT_STORAGE = {"engine": "sqlite", "path_template": "runtime/db/suite-v{suite_version}.sqlite3"}
CODE_EXTENSIONS = frozenset({".py", ".sh", ".html", ".css", ".js", ".jsx", ".ts", ".tsx"})
LOC_EXCLUDED_PARTS = frozenset(
    {
        ".cache",
        ".git",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        ".venv",
        "__pycache__",
        "archive",
        "build",
        "dist",
        "logs",
        "models",
        "node_modules",
        "site-packages",
        "venv",
    }
)
LOC_EXCLUDED_PREFIXES = (
    # data/ is the data tree, not codebase: stray .html/.py artifacts inside it
    # (e.g. OCR previews) must not inflate the code counter
    "data",
    "runtime/exports",
    "runtime/logs",
    "runtime/pids",
    "runtime/venv",
    # proof screenshots/JSON live here; the 3 canonical manager .py files are
    # directly under agent-ops/ and stay counted
    "agent-ops/proof",
    "agent-ops/generated",
    "agent-ops/resume",
    "agent-ops/princess-video",
)
UPTIME_RETENTION_DAYS = 7
UPTIME_POLL_SECONDS = 60
ASSISTANT_SOURCE_INVENTORY_CACHE: dict[str, Any] = {"stamp": None, "cards": []}
DB_FRESHNESS_CACHE: dict[str, float] = {"checked_at": 0.0}
DB_FRESHNESS_CHECK_SECONDS = 15.0
SEARCH_ROOTS = ("palimpsest", "agent_ops")
PALIMPSEST_ACTIVITY_STREAMS = {
    "meeting": {
        "kind": "meeting",
        "root_key": "palimpsest",
        "lane_key": "meeting_transcriber",
        "record_kind": "meeting_activity",
        "plain_name": "Meetings",
        "mode": "dated",
        "sidebar": True,
    },
    "x": {
        "kind": "tweet",
        "root_key": "palimpsest",
        "lane_key": "x_scraper",
        "record_kind": "x_activity",
        "plain_name": "X posts",
        "mode": "dated",
        "sidebar": True,
    },
    "ai_chat": {
        "kind": "agent_session",
        "root_key": "palimpsest",
        "lane_key": "ai_chat_ingest",
        "record_kind": "ai_chat_activity",
        "plain_name": "AI chats",
        "mode": "dated",
        "sidebar": True,
    },
    "finance": {
        "kind": "finance",
        "root_key": "palimpsest",
        "lane_key": "finance_tool",
        "record_kind": "finance_transaction",
        "plain_name": "Finance",
        "mode": "dated",
        "sidebar": True,
    },
    "timeline": {
        "kind": "timeline_day",
        "root_key": "palimpsest",
        "lane_key": "dated_timeline",
        "record_kind": "calendar_day",
        "plain_name": "Timeline",
        "mode": "dated",
        "sidebar": False,
    },
    "switchboard": {
        "kind": "task",
        "root_key": "palimpsest",
        "lane_key": "task_ledger",
        "record_kind": "switchboard_activity",
        "plain_name": "Switchboard",
        "mode": "dated",
        "sidebar": True,
    },
    "agentops": {
        "kind": "agentops_note",
        "root_key": "palimpsest",
        "lane_key": "agent_ops_documents",
        "record_kind": "agentops_activity",
        "plain_name": "Agent Ops",
        "mode": "dated",
        "sidebar": True,
    },
    "maps": {
        "kind": "map",
        "root_key": "palimpsest",
        "lane_key": "maps",
        "record_kind": "map_activity",
        "plain_name": "Maps",
        "mode": "dated",
        "sidebar": True,
    },
    "charts": {
        "kind": "chart",
        "root_key": "palimpsest",
        "lane_key": "charts",
        "record_kind": "chart_activity",
        "plain_name": "Charts",
        "mode": "dated",
        "sidebar": True,
    },
    "communications": {
        "kind": "communication",
        "root_key": "palimpsest",
        "lane_key": "communications",
        "record_kind": "communication_activity",
        "plain_name": "Communications",
        "mode": "dated",
        "sidebar": True,
    },
    "google": {
        "kind": "google",
        "root_key": "palimpsest",
        "lane_key": "google",
        "record_kind": "google_activity",
        "plain_name": "Google",
        "mode": "dated",
        "sidebar": True,
    },
    "gmail": {
        "kind": "gmail",
        "root_key": "palimpsest",
        "lane_key": "gmail",
        "record_kind": "gmail_activity",
        "plain_name": "Gmail",
        "mode": "dated",
        "sidebar": True,
    },
    "articles": {
        "kind": "article",
        "root_key": "palimpsest",
        "lane_key": "articles",
        "record_kind": "article_activity",
        "plain_name": "Articles",
        "mode": "dated",
        "sidebar": True,
    },
    "youtube": {
        "kind": "youtube",
        "root_key": "palimpsest",
        "lane_key": "youtube",
        "record_kind": "youtube_activity",
        "plain_name": "YouTube",
        "mode": "dated",
        "sidebar": True,
    },
    "notes": {
        "kind": "note",
        "root_key": "palimpsest",
        "lane_key": "notes_scanner",
        "record_kind": "note_activity",
        "plain_name": "Notes",
        "mode": "dated",
        "sidebar": True,
    },
    "media": {
        "kind": "media",
        "root_key": "palimpsest",
        "lane_key": "media_library",
        "record_kind": "media_activity",
        "plain_name": "Media",
        "mode": "dated",
        "sidebar": True,
    },
}
PALIMPSEST_ACTIVITY_KIND_TO_STREAM = {
    str(config["kind"]): stream for stream, config in PALIMPSEST_ACTIVITY_STREAMS.items()
}
PALIMPSEST_ACTIVITY_VISIBLE_KINDS = tuple(str(config["kind"]) for config in PALIMPSEST_ACTIVITY_STREAMS.values())
PALIMPSEST_STREAM_LANES = {
    stream: str(config["lane_key"]) for stream, config in PALIMPSEST_ACTIVITY_STREAMS.items()
}
PALIMPSEST_SEARCH_KINDS = (
    *PALIMPSEST_ACTIVITY_VISIBLE_KINDS,
    "readiness_note",
)
PALIMPSEST_NEWSPAPER_SECTIONS = ("finance", "sports", "global_news", "meetings", "stats_maps", "agent_ops")
AGENT_OPS_FEATURE_LANES = {
    "agentops-md": "agentops_md",
    "research-md": "research_md",
    "mistakes-md": "mistakes_md",
    "insultbench-md": "insultbench_md",
}
AGENT_OPS_CANONICAL_IMPORT_PATH = ROOT / "documentation" / "imports" / "2026-06-01-agent-ops-canonical-agent-chrome-import.json"
AGENT_OPS_MANAGER_IMPORT_PATH = ROOT / "documentation" / "imports" / "2026-06-01-agent-ops-manager-files-import.json"
PAYLOAD_SOURCES = {
    "suite_data_gate": GATE_PATH,
    "project_tree": PROJECT_TREE_PATH,
    "meetings": MEETINGS_PATH,
    "source_refs": SOURCE_REFS_PATH,
}
DB_WRITE_LOCK = threading.Lock()
ANNOTATION_THREAD_LOCK = threading.Lock()
ANNOTATION_THREADS: dict[str, threading.Thread] = {}
PALIMPSEST_JSON_CACHE: dict[str, dict[str, list[dict[str, Any]]]] = {}
PALIMPSEST_JSON_CACHE_ACTIVE = False


class ClosingConnection(sqlite3.Connection):
    def __exit__(self, exc_type: Any, exc_value: Any, traceback: Any) -> bool:
        super().__exit__(exc_type, exc_value, traceback)
        self.close()
        return False


def load_json(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text())
    except Exception:
        return default


def gate_source() -> dict[str, Any]:
    return load_json(GATE_PATH, {})


def suite_version(cfg: dict[str, Any] | None = None) -> str:
    return str((cfg or gate_source()).get("suite_version") or DEFAULT_SUITE_VERSION)


def _render_suite_template(value: str, cfg: dict[str, Any] | None = None) -> str:
    return value.replace("{suite_version}", suite_version(cfg))


def node_id_value(cfg: dict[str, Any] | None = None) -> str:
    active_cfg = cfg or gate_source()
    template = str(active_cfg.get("node_id_template") or active_cfg.get("node_id") or DEFAULT_NODE_ID_TEMPLATE)
    return _render_suite_template(template, active_cfg)


def storage_info(cfg: dict[str, Any] | None = None) -> dict[str, str]:
    active_cfg = cfg or gate_source()
    storage = active_cfg.get("storage", {}) or {}
    path_template = str(storage.get("path_template") or storage.get("path") or DEFAULT_STORAGE["path_template"])
    return {
        "engine": str(storage.get("engine") or DEFAULT_STORAGE["engine"]),
        "path": _render_suite_template(path_template, active_cfg),
        "path_template": path_template,
        "suite_version": suite_version(active_cfg),
    }


def database_path(cfg: dict[str, Any] | None = None) -> Path:
    path = Path(storage_info(cfg)["path"])
    return path if path.is_absolute() else ROOT / path


def storage_path_string(cfg: dict[str, Any] | None = None) -> str:
    return storage_info(cfg)["path"]


def ensure_database() -> None:
    if suite_db.is_postgres():
        _ensure_database_postgres()
        return
    db_path = database_path()
    now = time.monotonic()
    if db_path.exists() and now - DB_FRESHNESS_CACHE.get("checked_at", 0.0) < DB_FRESHNESS_CHECK_SECONDS:
        return
    ensure_install_layout(ROOT)
    cfg = gate_source()
    db_path = database_path(cfg)
    if not _db_is_stale(db_path, cfg):
        DB_FRESHNESS_CACHE["checked_at"] = now
        return
    with DB_WRITE_LOCK:
        if not _db_is_stale(db_path, cfg):
            DB_FRESHNESS_CACHE["checked_at"] = time.monotonic()
            return
        db_path.parent.mkdir(parents=True, exist_ok=True)
        structural_reset = _needs_structural_reset(db_path)
        with sqlite3.connect(db_path, timeout=30, factory=ClosingConnection) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA busy_timeout = 30000")
            conn.execute("PRAGMA journal_mode=WAL")  # readers (DBeaver) + writer coexist; no lock fights
            # Append/upsert-only: drop & rewrite the product tables ONLY when the
            # schema shape is wrong. A normal refresh upserts each row by its
            # deterministic id instead of wiping and re-pulling the whole spine.
            _create_schema(conn, reset_palimpsest=structural_reset)
            _clear_rows(conn, clear_product=structural_reset)
            _insert_meta(conn, cfg)
            _insert_lanes(conn, cfg)
            _insert_payloads(conn, cfg)
            _insert_timeline_activities(conn)
            _insert_code_metrics(conn)
            _insert_switchboard_task_ledger(conn)
            _insert_search_documents(conn)
            _insert_searchability_audit(conn)
            _insert_canonical_items(conn)
            _insert_additional_palimpsest_items(conn)
            _flush_palimpsest_json_cache(conn)
            _sync_child_tables_from_palimpsest(conn, clear_first=structural_reset)
            _fill_palimpsest_full_text(conn)
            _drop_legacy_projection_tables(conn)
        DB_FRESHNESS_CACHE["checked_at"] = time.monotonic()


PG_BUILD_MARKER = ROOT / "runtime" / ".pg-built-at"


def _pg_is_stale(cfg: dict[str, Any]) -> bool:
    if not PG_BUILD_MARKER.exists():
        return True
    marker_mtime = PG_BUILD_MARKER.stat().st_mtime
    candidates = {
        GATE_PATH,
        TWIT_DB,
        ASSISTANT_TIMELINE_RECORDS,
        ASSISTANT_USAGE_LATEST,
        MEETING_RAW_ARCHIVE_LEDGER,
        MEETING_RAW_DELETION_LEDGER,
        SWITCHBOARD_TASKS_COMPLETED_MD,
        MEDIA_INDEX,
        MATRIX_EVENTS_INDEX,
        PRATIKR_ARTICLES_PATH,
    }
    for name in ("maps-annotations.json", "charts-annotations.json", "youtube-videos.json",
                 "public-suite-feed.json", "tweets-timeline.json", "tweets-annotations.json"):
        candidates.add(PRATIKR_PUBLIC_DATA_ROOT / name)
    return any(p.exists() and p.stat().st_mtime > marker_mtime for p in candidates)


def _ensure_database_postgres() -> None:
    now = time.monotonic()
    if now - DB_FRESHNESS_CACHE.get("checked_at", 0.0) < DB_FRESHNESS_CHECK_SECONDS:
        return
    ensure_install_layout(ROOT)
    # Postgres reads must not trigger a full source rematerialization. That work can
    # take minutes and it blocks the read API before it even starts listening.
    # Source collectors/actions update source files; materialization belongs behind
    # an explicit rebuild lane, not health/status/page reads.
    if PG_BUILD_MARKER.exists():
        DB_FRESHNESS_CACHE["checked_at"] = now
        return
    with DB_WRITE_LOCK:
        if PG_BUILD_MARKER.exists():
            DB_FRESHNESS_CACHE["checked_at"] = time.monotonic()
            return
        with suite_db.connect_postgres() as conn:
            _create_canonical_schema(conn, reset_palimpsest=False)
        PG_BUILD_MARKER.write_text(datetime.now(UTC).isoformat())
        DB_FRESHNESS_CACHE["checked_at"] = time.monotonic()


def _needs_structural_reset(db_path: Path) -> bool:
    """True only when the schema shape itself is wrong (missing tables/columns or
    forbidden visible objects). That is the only case that justifies dropping and
    rebuilding the product tables; a routine source-change refresh keeps the data
    and upserts in place."""
    if not db_path.exists():
        return True
    if _db_has_forbidden_visible_objects(db_path):
        return True
    if (
        _db_missing_table(db_path, SUITE_DATA_REGISTRY_TABLE["name"])
        or _db_missing_table(db_path, "palimpsest")
        or any(_db_missing_table(db_path, table) for table in CHILD_TABLE_NAMES)
    ):
        return True
    if _db_missing_columns(
        db_path,
        "palimpsest",
        {
            "palimpsest_id",
            "kind",
            "title",
            "summary",
            "status",
            "source_system",
            "source_table",
            "source_record_id",
            "privacy_level",
            "content_hash",
            "body_text",
            "body_preview",
            "search_text",
            "full_text",
            "thread_text",
            "full_text_source",
            "full_text_chars",
            "full_text_hash",
            "links_json",
            "tags_json",
            "connections_json",
            "events_json",
            "exports_json",
            "checks_json",
            "category",
            "subcategory",
            "feature_key",
            "tool_key",
        },
    ):
        return True
    for table in CHILD_TABLE_NAMES:
        if _db_missing_columns(
            db_path,
            table,
            {
                CHILD_TABLE_ID_COLUMNS[table],
                "palimpsest_id",
                "kind",
                "title",
                "summary",
                "source_system",
                "source_record_id",
                "source_path",
                "happened_at",
                "captured_at",
                "privacy_level",
                "metadata_json",
            },
        ):
            return True
    if _db_table_count(db_path, "palimpsest") == 0:
        return True
    return False


def _db_is_stale(db_path: Path, cfg: dict[str, Any]) -> bool:
    if not db_path.exists():
        return True
    if _needs_structural_reset(db_path):
        return True
    source_paths = {
        GATE_PATH,
        ROOT / "backend" / "api" / "read_api.py",
        ROOT / "backend" / "mother" / "schema.py",
        PALIMPSEST_FAST_HTML,
        MEETING_INDEX_PATH,
        *PAYLOAD_SOURCES.values(),
    }
    for external in (
        TWIT_DB,
        ASSISTANT_TIMELINE_RECORDS,
        ASSISTANT_USAGE_LATEST,
        PRATIKR_PUBLIC_DATA_ROOT / "maps-annotations.json",
        PRATIKR_PUBLIC_DATA_ROOT / "charts-annotations.json",
        PRATIKR_PUBLIC_DATA_ROOT / "youtube-videos.json",
        PRATIKR_PUBLIC_DATA_ROOT / "public-suite-feed.json",
        PRATIKR_PUBLIC_DATA_ROOT / "tweets-timeline.json",
        PRATIKR_PUBLIC_DATA_ROOT / "tweets-annotations.json",
        PRATIKR_PUBLIC_DATA_ROOT / "cleanliness-report.json",
        PRATIKR_ARTICLES_PATH,
        MEETING_RAW_ARCHIVE_LEDGER,
        MEETING_RAW_DELETION_LEDGER,
        SWITCHBOARD_TASKS_COMPLETED_MD,
        MEDIA_INDEX,
        MATRIX_EVENTS_INDEX,
    ):
        if external.exists():
            source_paths.add(external)
    source_paths.update(_switchboard_task_ledger_source_paths())
    for row in iter_code_metric_rows():
        source_paths.add(ROOT / str(row["path"]))
    for root in (cfg.get("root_items", {}) or {}).values():
        for relative in root.get("materialized_files", []) or []:
            source_paths.add(ROOT / relative)
        for lane in (root.get("lanes", {}) or {}).values():
            for relative in lane.get("materialized_files", []) or []:
                source_paths.add(ROOT / relative)
    db_mtime = db_path.stat().st_mtime
    return any(path.exists() and path.stat().st_mtime > db_mtime for path in source_paths)


def _db_missing_table(db_path: Path, table: str) -> bool:
    try:
        with sqlite3.connect(db_path, factory=ClosingConnection) as conn:
            row = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)).fetchone()
            return row is None
    except sqlite3.Error:
        return True


def _db_has_forbidden_visible_objects(db_path: Path) -> bool:
    # palimpsest spine + satellites + the persistent DBeaver readable views are all
    # expected/allowed. Anything else is a legacy stray object. NOTE: the DBeaver
    # views MUST be whitelisted here — otherwise they are treated as "forbidden",
    # which forces a structural reset that DELETEs the spine on every startup.
    allowed = {SUITE_DATA_REGISTRY_TABLE["name"], "palimpsest", *CHILD_TABLE_NAMES, *PALIMPSEST_DBEAVER_VIEWS}
    try:
        with sqlite3.connect(db_path, factory=ClosingConnection) as conn:
            rows = conn.execute(
                """
                SELECT name
                FROM sqlite_master
                WHERE type IN ('table', 'view')
                  AND name NOT LIKE 'sqlite_%'
                """
            ).fetchall()
            return any(str(row[0]) not in allowed for row in rows)
    except sqlite3.Error:
        return True


def _db_missing_columns(db_path: Path, table: str, columns: set[str]) -> bool:
    try:
        with sqlite3.connect(db_path, factory=ClosingConnection) as conn:
            present = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
            return not columns.issubset(present)
    except sqlite3.Error:
        return True


def _db_table_count(db_path: Path, table: str) -> int:
    try:
        with sqlite3.connect(db_path, factory=ClosingConnection) as conn:
            return int(conn.execute(f"SELECT COUNT(*) FROM {_quote_identifier(table)}").fetchone()[0] or 0)
    except sqlite3.Error:
        return 0


def _create_canonical_schema(conn: sqlite3.Connection, *, reset_palimpsest: bool = False) -> None:
    create_palimpsest_schema(conn, reset=reset_palimpsest)
    # #9 annotation layer: additively add the annotation columns to already-existing
    # tables (CREATE TABLE IF NOT EXISTS won't alter them). No data is touched.
    annotation_cols = {
        "annotation_json": "TEXT NOT NULL DEFAULT '{}'",
        "label": "TEXT NOT NULL DEFAULT ''",
    }
    for table in ("palimpsest", *CHILD_TABLE_NAMES):
        _ensure_columns(conn, table, annotation_cols)
    for table in CHILD_TABLE_NAMES:
        _ensure_columns(conn, table, CHILD_TYPED_COLUMNS)
    _ensure_columns(
        conn,
        "aichats",
        {"conversation_text": "TEXT NOT NULL DEFAULT ''", **AICHATS_TYPED_COLUMNS},
    )
    _ensure_columns(
        conn,
        "meetings",
        {"transcript_text": "TEXT NOT NULL DEFAULT ''"},
    )
    _ensure_columns(
        conn,
        "x",
        {
            "post_text": "TEXT NOT NULL DEFAULT ''",
            "comments_text": "TEXT NOT NULL DEFAULT ''",
        },
    )
    _ensure_columns(
        conn,
        "palimpsest",
        {
            "full_text": "TEXT NOT NULL DEFAULT ''",
            "thread_text": "TEXT NOT NULL DEFAULT ''",
            "full_text_source": "TEXT NOT NULL DEFAULT ''",
            "full_text_chars": "INTEGER NOT NULL DEFAULT 0",
            "full_text_hash": "TEXT NOT NULL DEFAULT ''",
        },
    )


def _create_schema(
    conn: sqlite3.Connection,
    *,
    reset_palimpsest: bool = False,
    include_canonical: bool = True,
) -> None:
    if include_canonical:
        _create_canonical_schema(conn, reset_palimpsest=reset_palimpsest)
    conn.execute("CREATE TEMP TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    conn.execute(
        """
        CREATE TEMP TABLE IF NOT EXISTS lanes(
            root_key TEXT,
            lane_key TEXT,
            label TEXT,
            original_row TEXT,
            state TEXT,
            running INTEGER,
            exposure_state TEXT,
            ui_visible INTEGER,
            api_path TEXT,
            blocker TEXT,
            make_running_action TEXT,
            materialized_files_json TEXT,
            actions_json TEXT,
            freshness_json TEXT,
            PRIMARY KEY(root_key,lane_key)
        )
        """
    )
    conn.execute(
        """
        CREATE TEMP TABLE IF NOT EXISTS payloads(
            name TEXT PRIMARY KEY,
            source_path TEXT,
            generated_at TEXT,
            payload_json TEXT NOT NULL,
            freshness_json TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TEMP TABLE IF NOT EXISTS code_metrics(
            path TEXT PRIMARY KEY,
            product TEXT NOT NULL,
            lane_key TEXT NOT NULL,
            layer TEXT NOT NULL,
            file_type TEXT NOT NULL,
            total_lines INTEGER NOT NULL,
            code_lines INTEGER NOT NULL
        )
        """
    )
    code_metric_columns = {row[1] for row in conn.execute("PRAGMA table_info(code_metrics)")}
    if "lane_key" not in code_metric_columns:
        conn.execute("ALTER TABLE code_metrics ADD COLUMN lane_key TEXT NOT NULL DEFAULT 'unknown'")
    conn.execute(
        """
        CREATE TEMP TABLE IF NOT EXISTS uptime_samples(
            sampled_at TEXT NOT NULL,
            service TEXT NOT NULL,
            port INTEGER NOT NULL,
            pid INTEGER,
            alive INTEGER NOT NULL,
            listening INTEGER NOT NULL,
            uptime_seconds INTEGER NOT NULL
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_uptime_samples_service_time ON uptime_samples(service,sampled_at)")
    conn.execute(
        """
        CREATE TEMP TABLE IF NOT EXISTS timeline_activities(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_date TEXT NOT NULL,
            event_at TEXT NOT NULL DEFAULT '',
            stream TEXT NOT NULL,
            title TEXT NOT NULL,
            detail TEXT NOT NULL,
            status TEXT NOT NULL,
            source_ref TEXT NOT NULL DEFAULT '',
            source_path TEXT NOT NULL DEFAULT '',
            source_record_id TEXT NOT NULL DEFAULT '',
            open_target TEXT NOT NULL DEFAULT '',
            external_url TEXT NOT NULL DEFAULT '',
            collected_at TEXT NOT NULL DEFAULT '',
            tags_json TEXT NOT NULL DEFAULT '[]',
            token_count INTEGER NOT NULL DEFAULT 0,
            input_token_count INTEGER NOT NULL DEFAULT 0,
            output_token_count INTEGER NOT NULL DEFAULT 0,
            tool_token_count INTEGER NOT NULL DEFAULT 0,
            thinking_token_count INTEGER NOT NULL DEFAULT 0,
            other_token_count INTEGER NOT NULL DEFAULT 0,
            word_count INTEGER NOT NULL DEFAULT 0,
            model TEXT NOT NULL DEFAULT '',
            message_count INTEGER NOT NULL DEFAULT 0,
            is_archived INTEGER NOT NULL DEFAULT 0,
            token_source TEXT NOT NULL DEFAULT '',
            source_type TEXT NOT NULL DEFAULT '',
            record_kind TEXT NOT NULL DEFAULT '',
            role TEXT NOT NULL DEFAULT '',
            model_source TEXT NOT NULL DEFAULT '',
            thread_key TEXT NOT NULL DEFAULT '',
            agent_kind TEXT NOT NULL DEFAULT 'main',
            agent_nickname TEXT NOT NULL DEFAULT '',
            parent_thread_id TEXT NOT NULL DEFAULT '',
            input_messages INTEGER NOT NULL DEFAULT 0,
            output_messages INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    _ensure_columns(
        conn,
        "timeline_activities",
        {
            "event_at": "TEXT NOT NULL DEFAULT ''",
            "source_path": "TEXT NOT NULL DEFAULT ''",
            "source_record_id": "TEXT NOT NULL DEFAULT ''",
            "open_target": "TEXT NOT NULL DEFAULT ''",
            "external_url": "TEXT NOT NULL DEFAULT ''",
            "collected_at": "TEXT NOT NULL DEFAULT ''",
            "tags_json": "TEXT NOT NULL DEFAULT '[]'",
            "token_count": "INTEGER NOT NULL DEFAULT 0",
            "input_token_count": "INTEGER NOT NULL DEFAULT 0",
            "output_token_count": "INTEGER NOT NULL DEFAULT 0",
            "tool_token_count": "INTEGER NOT NULL DEFAULT 0",
            "thinking_token_count": "INTEGER NOT NULL DEFAULT 0",
            "other_token_count": "INTEGER NOT NULL DEFAULT 0",
            "word_count": "INTEGER NOT NULL DEFAULT 0",
            "model": "TEXT NOT NULL DEFAULT ''",
            "message_count": "INTEGER NOT NULL DEFAULT 0",
            "is_archived": "INTEGER NOT NULL DEFAULT 0",
            "token_source": "TEXT NOT NULL DEFAULT ''",
            "source_type": "TEXT NOT NULL DEFAULT ''",
            "record_kind": "TEXT NOT NULL DEFAULT ''",
            "role": "TEXT NOT NULL DEFAULT ''",
            "model_source": "TEXT NOT NULL DEFAULT ''",
            "thread_key": "TEXT NOT NULL DEFAULT ''",
            "agent_kind": "TEXT NOT NULL DEFAULT 'main'",
            "agent_nickname": "TEXT NOT NULL DEFAULT ''",
            "parent_thread_id": "TEXT NOT NULL DEFAULT ''",
            "input_messages": "INTEGER NOT NULL DEFAULT 0",
            "output_messages": "INTEGER NOT NULL DEFAULT 0",
        },
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_timeline_activities_date ON timeline_activities(event_date)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_timeline_activities_stream_date ON timeline_activities(stream,event_date)")
    conn.execute(
        """
        CREATE TEMP TABLE IF NOT EXISTS search_documents(
            doc_id TEXT PRIMARY KEY,
            root_key TEXT NOT NULL,
            lane_key TEXT NOT NULL,
            kind TEXT NOT NULL,
            stream TEXT NOT NULL DEFAULT '',
            event_date TEXT NOT NULL DEFAULT '',
            event_at TEXT NOT NULL DEFAULT '',
            title TEXT NOT NULL,
            summary TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT '',
            source_ref TEXT NOT NULL DEFAULT '',
            source_path TEXT NOT NULL DEFAULT '',
            source_record_id TEXT NOT NULL DEFAULT '',
            open_target TEXT NOT NULL DEFAULT '',
            external_url TEXT NOT NULL DEFAULT '',
            media_refs_json TEXT NOT NULL DEFAULT '[]',
            searchable_fields_json TEXT NOT NULL DEFAULT '[]',
            held_fields_json TEXT NOT NULL DEFAULT '[]',
            tags_json TEXT NOT NULL DEFAULT '[]',
            metadata_json TEXT NOT NULL DEFAULT '{}'
        )
        """
    )
    _ensure_columns(
        conn,
        "search_documents",
        {
            "stream": "TEXT NOT NULL DEFAULT ''",
            "event_date": "TEXT NOT NULL DEFAULT ''",
            "event_at": "TEXT NOT NULL DEFAULT ''",
            "summary": "TEXT NOT NULL DEFAULT ''",
            "status": "TEXT NOT NULL DEFAULT ''",
            "source_ref": "TEXT NOT NULL DEFAULT ''",
            "source_path": "TEXT NOT NULL DEFAULT ''",
            "source_record_id": "TEXT NOT NULL DEFAULT ''",
            "open_target": "TEXT NOT NULL DEFAULT ''",
            "external_url": "TEXT NOT NULL DEFAULT ''",
            "media_refs_json": "TEXT NOT NULL DEFAULT '[]'",
            "searchable_fields_json": "TEXT NOT NULL DEFAULT '[]'",
            "held_fields_json": "TEXT NOT NULL DEFAULT '[]'",
            "tags_json": "TEXT NOT NULL DEFAULT '[]'",
            "metadata_json": "TEXT NOT NULL DEFAULT '{}'",
        },
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_search_documents_lane ON search_documents(root_key,lane_key)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_search_documents_stream_date ON search_documents(stream,event_date)")
    conn.execute(
        """
        CREATE TEMP TABLE IF NOT EXISTS switchboard_task_ledger(
            task_row_id TEXT PRIMARY KEY,
            legacy_task_id TEXT NOT NULL DEFAULT '',
            source_path TEXT NOT NULL,
            source_index INTEGER NOT NULL,
            service_id TEXT NOT NULL DEFAULT '',
            project_root TEXT NOT NULL DEFAULT '',
            timestamp TEXT NOT NULL DEFAULT '',
            title TEXT NOT NULL DEFAULT '',
            summary TEXT NOT NULL DEFAULT '',
            version TEXT NOT NULL DEFAULT '',
            agent TEXT NOT NULL DEFAULT '',
            tool TEXT NOT NULL DEFAULT '',
            tags_json TEXT NOT NULL DEFAULT '[]',
            changed_paths_json TEXT NOT NULL DEFAULT '[]',
            notes_json TEXT NOT NULL DEFAULT '[]',
            runtime_services_json TEXT NOT NULL DEFAULT '[]',
            dependencies_json TEXT NOT NULL DEFAULT '[]',
            cross_dependencies_json TEXT NOT NULL DEFAULT '[]',
            duplicate_key TEXT NOT NULL DEFAULT ''
        )
        """
    )
    _ensure_columns(
        conn,
        "switchboard_task_ledger",
        {
            "legacy_task_id": "TEXT NOT NULL DEFAULT ''",
            "runtime_services_json": "TEXT NOT NULL DEFAULT '[]'",
            "dependencies_json": "TEXT NOT NULL DEFAULT '[]'",
            "cross_dependencies_json": "TEXT NOT NULL DEFAULT '[]'",
        },
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_switchboard_task_ledger_time ON switchboard_task_ledger(timestamp)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_switchboard_task_ledger_source ON switchboard_task_ledger(source_path)")
    conn.execute(
        """
        CREATE TEMP TABLE IF NOT EXISTS searchability_audit(
            root_key TEXT NOT NULL,
            lane_key TEXT NOT NULL,
            label TEXT NOT NULL,
            state TEXT NOT NULL,
            exposure_state TEXT NOT NULL,
            indexed_records INTEGER NOT NULL,
            searchable_fields_json TEXT NOT NULL,
            held_fields_json TEXT NOT NULL,
            media_refs INTEGER NOT NULL,
            calendar_fit TEXT NOT NULL,
            newspaper_fit TEXT NOT NULL,
            rag_fit TEXT NOT NULL,
            freshness_json TEXT NOT NULL,
            tests_status TEXT NOT NULL,
            notes TEXT NOT NULL DEFAULT '',
            PRIMARY KEY(root_key,lane_key)
        )
        """
    )


def _ensure_columns(conn: sqlite3.Connection, table: str, columns: dict[str, str]) -> None:
    present = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
    for name, declaration in columns.items():
        if name not in present:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {declaration}")


def _clear_rows(conn: sqlite3.Connection, *, clear_product: bool = False) -> None:
    _start_palimpsest_json_cache()
    conn.execute("DELETE FROM meta")
    conn.execute("DELETE FROM lanes")
    conn.execute("DELETE FROM payloads")
    conn.execute("DELETE FROM code_metrics")
    conn.execute("DELETE FROM switchboard_task_ledger")
    conn.execute("DELETE FROM timeline_activities")
    conn.execute("DELETE FROM search_documents")
    conn.execute("DELETE FROM searchability_audit")
    # Product tables (the palimpsest spine + its satellites) are append/upsert-only.
    # Every row carries a deterministic id, so re-materializing upserts in place.
    # Only wipe them on a structural reset, never on a routine source refresh.
    if clear_product:
        for table in CHILD_TABLE_NAMES:
            conn.execute(f"DELETE FROM {_quote_identifier(table)}")
        conn.execute("DELETE FROM palimpsest")


def _drop_legacy_projection_tables(conn: sqlite3.Connection) -> None:
    for name in (
        "meta",
        "lanes",
        "payloads",
        "code_metrics",
        "uptime_samples",
        "xposts",
        "timeline_activities",
        "search_documents",
        "search_documents_fts",
        "searchability_audit",
        "switchboard_task_ledger",
        "item_checks",
        "item_exports",
        "item_events",
        "item_relations",
        "item_tags",
        "item_links",
        "item_text",
        "items",
    ):
        conn.execute(f"DROP TABLE IF EXISTS main.{_quote_identifier(name)}")
    for suffix in ("config", "content", "data", "docsize", "idx"):
        conn.execute(f"DROP TABLE IF EXISTS main.{_quote_identifier(f'search_documents_fts_{suffix}')}")
    legacy_prefix = "palimpsest" + "_"
    for name in (
        legacy_prefix + "text",
        legacy_prefix + "links",
        legacy_prefix + "tags",
        legacy_prefix + "connections",
        legacy_prefix + "events",
        legacy_prefix + "exports",
        legacy_prefix + "checks",
        "v_" + legacy_prefix + "connections_readable",
        "v_newspaper_ready_palimpsest",
        "v_palimpsest_export_gate",
        "v_items_join_map",
        "v_item_relations_readable",
        "v_newspaper_ready_items",
        "v_export_gate",
    ):
        conn.execute(f"DROP VIEW IF EXISTS main.{_quote_identifier(name)}")


def _prepare_runtime_tables(conn: sqlite3.Connection) -> None:
    cfg = gate_source()
    _create_schema(conn, include_canonical=not suite_db.is_postgres())
    conn.execute("DELETE FROM meta")
    conn.execute("DELETE FROM lanes")
    conn.execute("DELETE FROM payloads")
    conn.execute("DELETE FROM code_metrics")
    _insert_meta(conn, cfg)
    _insert_lanes(conn, cfg)
    _insert_payloads(conn, cfg)
    _insert_code_metrics(conn)


def _insert_meta(conn: sqlite3.Connection, cfg: dict[str, Any]) -> None:
    values = {
        "schema_version": SCHEMA_VERSION,
        "lane_schema_version": LANE_SCHEMA_VERSION,
        "node_type": str(cfg.get("node_type") or NODE_TYPE),
        "node_id": node_id_value(cfg),
        "privacy_default": str(cfg.get("privacy_default") or PRIVACY_DEFAULT),
        "ports_json": json.dumps(cfg.get("ports", {}), sort_keys=True),
        "enabled_surfaces_json": json.dumps(cfg.get("enabled_suite_items", []), sort_keys=True),
        "root_item_order_json": json.dumps(cfg.get("root_item_order", []), sort_keys=True),
        "root_labels_json": json.dumps(_root_labels(cfg), sort_keys=True),
        "storage_json": json.dumps(storage_info(cfg), sort_keys=True),
        "generated_at": str(cfg.get("generated_at") or ""),
        "imported_at": datetime.now(UTC).isoformat(),
    }
    conn.executemany("INSERT INTO meta(key,value) VALUES(?,?)", values.items())


def _insert_lanes(conn: sqlite3.Connection, cfg: dict[str, Any]) -> None:
    root_items = cfg.get("root_items", {}) or {}
    for root_key in cfg.get("root_item_order", list(root_items.keys())):
        root = root_items.get(root_key, {}) or {}
        for lane_key, lane in (root.get("lanes", {}) or {}).items():
            state = str(lane.get("state") or lane.get("gate") or "hold")
            actions = _normalized_actions(lane.get("actions", []), state)
            row = {
                "root_key": root_key,
                "lane_key": lane_key,
                "label": str(lane.get("label") or lane_key),
                "original_row": str(lane.get("original_row") or lane.get("label") or lane_key),
                "state": state,
                "running": 1 if state == "live" else 0,
                "exposure_state": str(lane.get("exposure_state") or root.get("exposure_state") or PRIVACY_DEFAULT),
                "ui_visible": 1 if lane.get("ui_visible", True) else 0,
                "api_path": f"/api/lanes/{root_key}/{lane_key}",
                "blocker": str(lane.get("blocker") or ""),
                "make_running_action": str(lane.get("make_running_action") or ""),
                "materialized_files_json": json.dumps(lane.get("materialized_files", []) or [], sort_keys=True),
                "actions_json": json.dumps(actions, sort_keys=True),
                "freshness_json": json.dumps(_lane_freshness(lane), sort_keys=True),
            }
            conn.execute(
                """
                INSERT INTO lanes(
                    root_key,lane_key,label,original_row,state,running,exposure_state,ui_visible,
                    api_path,blocker,make_running_action,materialized_files_json,actions_json,freshness_json
                )
                VALUES(
                    :root_key,:lane_key,:label,:original_row,:state,:running,:exposure_state,:ui_visible,
                    :api_path,:blocker,:make_running_action,:materialized_files_json,:actions_json,:freshness_json
                )
                """,
                row,
            )


def _insert_payloads(conn: sqlite3.Connection, cfg: dict[str, Any]) -> None:
    for name, path in PAYLOAD_SOURCES.items():
        default = {} if name != "meetings" else {"records": []}
        payload = load_json(path, default)
        row = {
            "name": name,
            "source_path": _relative(path),
            "generated_at": _payload_generated_at_from_data(payload) or str(cfg.get("generated_at") or ""),
            "payload_json": json.dumps(payload, sort_keys=True),
            "freshness_json": json.dumps(freshness_for_path(path, cfg), sort_keys=True),
        }
        conn.execute(
            """
            INSERT INTO payloads(name,source_path,generated_at,payload_json,freshness_json)
            VALUES(:name,:source_path,:generated_at,:payload_json,:freshness_json)
            """,
            row,
        )


def _insert_code_metrics(conn: sqlite3.Connection) -> None:
    for row in iter_code_metric_rows():
        conn.execute(
            """
            INSERT INTO code_metrics(path,product,lane_key,layer,file_type,total_lines,code_lines)
            VALUES(:path,:product,:lane_key,:layer,:file_type,:total_lines,:code_lines)
            """,
            row,
        )


def _insert_switchboard_task_ledger(conn: sqlite3.Connection) -> None:
    conn.executemany(
        """
        INSERT INTO switchboard_task_ledger(
            task_row_id,legacy_task_id,source_path,source_index,service_id,project_root,timestamp,title,summary,
            version,agent,tool,tags_json,changed_paths_json,notes_json,runtime_services_json,
            dependencies_json,cross_dependencies_json,duplicate_key
        )
        VALUES(
            :task_row_id,:legacy_task_id,:source_path,:source_index,:service_id,:project_root,:timestamp,:title,:summary,
            :version,:agent,:tool,:tags_json,:changed_paths_json,:notes_json,:runtime_services_json,
            :dependencies_json,:cross_dependencies_json,:duplicate_key
        )
        """,
        _switchboard_task_ledger_rows(),
    )


def _insert_timeline_activities(conn: sqlite3.Connection) -> None:
    rows = _activity_rows_from_sources(conn)
    conn.executemany(
        """
        INSERT INTO timeline_activities(
            event_date,event_at,stream,title,detail,status,source_ref,source_path,
            source_record_id,open_target,external_url,collected_at,tags_json,token_count,
            input_token_count,output_token_count,tool_token_count,thinking_token_count,other_token_count,word_count,
            model,message_count,is_archived,token_source,source_type
            ,record_kind,role,model_source,thread_key,agent_kind,agent_nickname,parent_thread_id,input_messages,output_messages
        )
        VALUES(
            :date,:event_at,:stream,:title,:detail,:status,:source_ref,:source_path,
            :source_record_id,:open_target,:external_url,:collected_at,:tags_json,:token_count,
            :input_token_count,:output_token_count,:tool_token_count,:thinking_token_count,:other_token_count,:word_count,
            :model,:message_count,:is_archived,:token_source,:source_type
            ,:record_kind,:role,:model_source,:thread_key,:agent_kind,:agent_nickname,:parent_thread_id,:input_messages,:output_messages
        )
        """,
        rows,
    )


def _insert_search_documents(conn: sqlite3.Connection) -> None:
    docs = [_normalize_search_document(doc) for doc in search_documents_from_sources(conn)]
    conn.executemany(
        """
        INSERT INTO search_documents(
            doc_id,root_key,lane_key,kind,stream,event_date,event_at,title,summary,status,
            source_ref,source_path,source_record_id,open_target,external_url,media_refs_json,
            searchable_fields_json,held_fields_json,tags_json,metadata_json
        )
        VALUES(
            :doc_id,:root_key,:lane_key,:kind,:stream,:event_date,:event_at,:title,:summary,:status,
            :source_ref,:source_path,:source_record_id,:open_target,:external_url,:media_refs_json,
            :searchable_fields_json,:held_fields_json,:tags_json,:metadata_json
        )
        """,
        docs,
    )


def _insert_searchability_audit(conn: sqlite3.Connection) -> None:
    for item in lanes(conn):
        root_key = item["root_key"]
        lane_key = item["lane_key"]
        if root_key not in SEARCH_ROOTS:
            continue
        docs = [
            dict(row)
            for row in conn.execute(
                "SELECT searchable_fields_json, held_fields_json, media_refs_json FROM search_documents WHERE root_key = ? AND lane_key = ?",
                (root_key, lane_key),
            )
        ]
        searchable_fields: set[str] = set()
        held_fields: set[str] = set(_default_held_fields(root_key, lane_key))
        media_refs = 0
        for doc in docs:
            searchable_fields.update(_json_list(doc.get("searchable_fields_json")))
            held_fields.update(_json_list(doc.get("held_fields_json")))
            media_refs += len(_json_payload(doc.get("media_refs_json"), []))
        fits = _lane_fit(root_key, lane_key)
        conn.execute(
            """
            INSERT INTO searchability_audit(
                root_key,lane_key,label,state,exposure_state,indexed_records,searchable_fields_json,
                held_fields_json,media_refs,calendar_fit,newspaper_fit,rag_fit,freshness_json,tests_status,notes
            )
            VALUES(
                :root_key,:lane_key,:label,:state,:exposure_state,:indexed_records,:searchable_fields_json,
                :held_fields_json,:media_refs,:calendar_fit,:newspaper_fit,:rag_fit,:freshness_json,:tests_status,:notes
            )
            """,
            {
                "root_key": root_key,
                "lane_key": lane_key,
                "label": item["label"],
                "state": item["state"],
                "exposure_state": item["exposure_state"],
                "indexed_records": len(docs),
                "searchable_fields_json": json.dumps(sorted(searchable_fields), sort_keys=True),
                "held_fields_json": json.dumps(sorted(held_fields), sort_keys=True),
                "media_refs": media_refs,
                "calendar_fit": fits["calendar_fit"],
                "newspaper_fit": fits["newspaper_fit"],
                "rag_fit": fits["rag_fit"],
                "freshness_json": json.dumps(item["freshness"], sort_keys=True),
                "tests_status": "unit_covered",
                "notes": fits["notes"],
            },
        )


def _insert_canonical_items(conn: sqlite3.Connection) -> None:
    for row in conn.execute("SELECT * FROM search_documents ORDER BY root_key,lane_key,event_date,event_at,doc_id"):
        _insert_canonical_from_search_document(conn, dict(row))
    for row in conn.execute("SELECT * FROM switchboard_task_ledger ORDER BY timestamp,task_row_id"):
        _insert_canonical_from_task_ledger(conn, dict(row))
    for row in conn.execute("SELECT * FROM searchability_audit ORDER BY root_key,lane_key"):
        _insert_canonical_checks_from_audit(conn, dict(row))


def _insert_additional_palimpsest_items(conn: sqlite3.Connection) -> None:
    _insert_pratikr_maps(conn)
    _insert_pratikr_charts(conn)
    _insert_pratikr_youtube(conn)
    _insert_pratikr_articles(conn)
    _insert_pratikr_public_feed_articles(conn)
    _insert_public_tweet_annotation_facts(conn)
    _insert_meeting_raw_ledger_items(conn)
    _insert_switchboard_markdown_task_sections(conn)
    _insert_media_items(conn)
    _insert_communication_items(conn)


def _insert_media_items(conn: sqlite3.Connection) -> None:
    """Materialize the compressed-media store (data/children/media/runtime/media-index.jsonl).

    Source-only ingest: media_ingest.py compresses an image + appends an index
    line; this turns each line into a palimpsest `media` row (the satellite's typed
    columns are then promoted from metadata_json). Distinct from meetings.
    """
    if not MEDIA_INDEX.exists():
        return
    for line in MEDIA_INDEX.read_text(encoding="utf-8").splitlines():
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(entry, dict) or not entry.get("id"):
            continue
        width, height = int(entry.get("image_width") or 0), int(entry.get("image_height") or 0)
        orig, stored = int(entry.get("original_size_bytes") or 0), int(entry.get("stored_size_bytes") or 0)
        saved = f", {round(100 * (orig - stored) / orig)}% smaller" if orig else ""
        description = str(entry.get("description") or "").strip()
        row_type = str(entry.get("row_type") or entry.get("media_type") or "media").strip()
        source_lane_id = str(entry.get("source_lane_id") or "media_library").strip()
        tags = ["media", row_type, str(entry.get("media_type") or "image"), *[str(tag).strip() for tag in (entry.get("tags") if isinstance(entry.get("tags"), list) else []) if str(tag).strip()]]
        _insert_external_item(
            conn,
            item_type="media",
            source_name=source_lane_id,
            source_table="media-index.jsonl",
            source_id=str(entry["id"]),
            source_path=MEDIA_INDEX,
            title=str(entry.get("title") or f"media {entry['id']}"),
            summary=description or f"{row_type} {width}x{height}{saved}",
            body=description,
            happened_at=str(entry.get("happened_at") or ""),
            captured_at=str(entry.get("captured_at") or ""),
            privacy_level="private",
            tags=tags,
            links=[
                ("stored", "Compressed", str(entry.get("stored_path") or ""), 1, 1),
                ("source", "Original", str(entry.get("original_path") or ""), 1, 1),
            ],
            metadata=entry,
            export_state="blocked",
            export_reason="Private media; not a public export by default",
            checks=[("searchability", "pass", "Media metadata indexed")],
        )


def _insert_communication_items(conn: sqlite3.Connection) -> None:
    """Materialize Matrix/Element message events from the Suite communications source.

    The source of truth is data/children/communications/runtime/matrix-events.jsonl. A later
    collector should append Matrix event JSON there; this function only turns those
    source rows into Palimpsest `communication` rows and the communications child
    table. Media attachments are linked to existing `media` rows via connections.
    """
    for entry in _iter_jsonl(MATRIX_EVENTS_INDEX):
        source_id = str(entry.get("id") or entry.get("event_id") or entry.get("eventId") or "").strip()
        if not source_id:
            continue
        sender = str(entry.get("sender") or entry.get("from") or "").strip()
        room_id = str(entry.get("room_id") or entry.get("roomId") or "").strip()
        message_type = str(entry.get("message_type") or entry.get("msgtype") or entry.get("event_type") or "m.room.message").strip()
        body = str(entry.get("transcript_text") or entry.get("body") or entry.get("text") or entry.get("formatted_body") or "").strip()
        media_items = entry.get("media_items") if isinstance(entry.get("media_items"), list) else []
        media_ids = []
        for item in media_items:
            if isinstance(item, dict):
                media_value = item.get("media_id") or item.get("id") or ""
            else:
                media_value = item
            media_id = str(media_value or "").strip()
            if media_id:
                media_ids.append(media_id)
        media_count = int(entry.get("media_count") or len(media_ids) or 0)
        is_voice = message_type in {"m.audio", "audio", "voice", "voice_note"}
        is_transcribable = is_voice or message_type in {"m.video", "video"}
        source_modalities = {"text"}
        if is_voice:
            source_modalities.add("audio")
        if message_type in {"m.video", "video"}:
            source_modalities.add("video")
        if message_type in {"m.image", "image"}:
            source_modalities.add("image")
        for item in media_items:
            if isinstance(item, dict) and item.get("media_type"):
                source_modalities.add(str(item["media_type"]))
        metadata = {
            **entry,
            "source_ref_id": "source_palimpsest_matrix_element_001",
            "source_tool": "matrix_element",
            "conversation_id": str(entry.get("conversation_id") or room_id),
            "room_id": room_id,
            "event_id": source_id,
            "sender": sender,
            "message_type": message_type,
            "body_format": str(entry.get("body_format") or entry.get("format") or "plain"),
            "media_count": media_count,
            "has_media": 1 if media_count else 0,
            "media_ids": media_ids,
            "media_items": media_items,
            "source_modalities": sorted(source_modalities),
            "source_text_column": "metadata_json.transcript_text" if entry.get("transcript_text") else "metadata_json.body",
            "transcription_status": str(entry.get("transcription_status") or ("pending" if is_transcribable else "not_applicable")),
            "voice_note_status": str(entry.get("voice_note_status") or ("pending" if is_voice else "not_applicable")),
        }
        title_bits = [part for part in (sender, message_type, source_id[-8:]) if part]
        item_id = _insert_external_item(
            conn,
            item_type="communication",
            source_name="matrix_element",
            source_table="matrix-events.jsonl",
            source_id=source_id,
            source_path=MATRIX_EVENTS_INDEX,
            title=" · ".join(title_bits) or f"Matrix message {source_id[-8:]}",
            summary=(body[:240] if body else f"{message_type} event"),
            body=body,
            happened_at=str(entry.get("happened_at") or entry.get("origin_server_ts_iso") or entry.get("sent_at") or ""),
            captured_at=str(entry.get("captured_at") or ""),
            privacy_level="private",
            tags=["communications", "matrix", "element", message_type],
            links=[("matrix_room", "Matrix room", room_id, 0, 1)] if room_id else [],
            metadata=metadata,
            export_state="blocked",
            export_reason="Private communication source; not public export material",
            checks=[
                ("source_present", "pass", "Imported from Matrix/Element communications source"),
                ("media_refs", "pass" if media_count == len(media_ids) else "warn", f"{len(media_ids)} linked media id(s), {media_count} declared"),
            ],
        )
        if item_id and media_ids:
            _insert_communication_media_connections(conn, item_id, media_ids)


def _insert_communication_media_connections(conn: sqlite3.Connection, item_id: str, media_ids: list[str]) -> None:
    for media_id in media_ids:
        media_item_id = _stable_item_id("media", "media_library", "media-index.jsonl", media_id)
        _upsert_palimpsest_json_entry(
            conn,
            item_id,
            "connections_json",
            {
                "child_palimpsest_id": media_item_id,
                "connection_kind": "attached_media",
                "connection_note": f"Matrix/Element message attachment {media_id}",
            },
            ("child_palimpsest_id", "connection_kind"),
        )


def _insert_external_item(
    conn: sqlite3.Connection,
    *,
    item_type: str,
    source_name: str,
    source_table: str,
    source_id: str,
    source_path: Path | str,
    title: str,
    summary: str,
    body: str,
    happened_at: str = "",
    captured_at: str = "",
    privacy_level: str = "private",
    tags: list[Any] | None = None,
    links: list[tuple[str, str, str, int, int]] | None = None,
    metadata: dict[str, Any] | None = None,
    export_state: str = "blocked",
    export_reason: str = "Not curated for public website receiver",
    checks: list[tuple[str, str, str]] | None = None,
) -> str:
    source_id = str(source_id or "").strip()
    title = str(title or "").strip()
    if not source_id or not title:
        return ""
    item_id = _stable_item_id(item_type, source_name, source_table, source_id)
    metadata = metadata if isinstance(metadata, dict) else {}
    clean_tags = sorted({str(tag).strip() for tag in (tags or []) if str(tag or "").strip()})
    source_path_text = _relative(Path(source_path)) if isinstance(source_path, Path) else str(source_path or "")
    content = {
        "source_name": source_name,
        "source_table": source_table,
        "source_id": source_id,
        "title": title,
        "summary": summary,
        "body": body,
        "metadata": metadata,
        "tags": clean_tags,
    }
    _insert_item_core(
        conn,
        {
            "item_id": item_id,
            "item_type": item_type,
            "item_title": title[:240],
            "item_summary": str(summary or "")[:1000],
            "item_status": "active",
            "source_name": source_name,
            "source_table": source_table,
            "source_id": source_id,
            "source_path": source_path_text,
            "happened_at": happened_at,
            "captured_at": captured_at or happened_at,
            "privacy_level": privacy_level,
            "node_id": node_id_value(),
            "content_hash": _content_hash(content),
            "metadata_json": json.dumps(metadata, sort_keys=True, default=str),
        },
    )
    text_policy = "public_summary" if privacy_level == "public_safe" else "private_summary"
    _insert_item_text(conn, item_id, title, str(summary or ""), str(body or summary or title), text_policy, clean_tags)
    _insert_item_links(conn, item_id, links or [])
    _insert_item_tags(conn, item_id, clean_tags, source_name=source_name)
    _insert_item_event(conn, item_id, "captured", happened_at or captured_at or datetime.now(UTC).isoformat(), f"Materialized from {source_table}")
    _insert_item_export(conn, item_id, "private_search", "private_only", "Private Suite search item")
    _insert_item_export(conn, item_id, "pratikr", export_state, export_reason)
    for check_name, check_state, check_note in checks or []:
        _insert_item_check(conn, item_id, check_name, check_state, check_note)
    if not checks:
        _insert_item_check(conn, item_id, "source_present", "pass", f"Imported from {source_table}")
    return item_id


def _insert_pratikr_maps(conn: sqlite3.Connection) -> None:
    path = PRATIKR_PUBLIC_DATA_ROOT / "maps-annotations.json"
    payload = load_json(path, {})
    items = payload.get("items", []) if isinstance(payload, dict) else []
    safety = _cleanliness_flags_by_type().get("maps", {})
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            continue
        source_id = _clean_text(item.get("id")) or f"map-{index + 1:03d}"
        public_src = _clean_text(item.get("publicSrc"))
        flags = safety.get(source_id, {})
        flag_values = _json_list(flags.get("flags") or [])
        title = _clean_text(item.get("title")) or f"Map visual reference {index + 1}"
        summary = _clean_text(item.get("subject")) or _clean_text(item.get("notes")) or "Collected map signal."
        body_parts = [
            summary,
            _clean_text(item.get("inferredPlace")),
            _clean_text(item.get("mapForm")),
            " ".join(_json_list(item.get("visibleText") or [])),
            _clean_text(item.get("notes")),
        ]
        tags = [
            *(_json_list(item.get("tags") or [])),
            *(_json_list(item.get("collectionTags") or [])),
            _clean_text(item.get("inferredPlace")),
            _clean_text(item.get("mapForm")),
            _clean_text(item.get("subject")),
            *flag_values,
        ]
        export_state, export_reason = _export_state_from_flags(flag_values, public_src)
        checks = [
            ("annotation_quality", "pass" if _float_value(item.get("annotationConfidence")) >= 0.55 else "warn", "Map annotation confidence recorded"),
            ("export_safety", "warn" if flag_values else "pass", _clean_text(flags.get("reason")) or "Public map asset metadata imported"),
        ]
        _insert_external_item(
            conn,
            item_type="map",
            source_name="pratikr_public_data",
            source_table="maps-annotations.json",
            source_id=source_id,
            source_path=path,
            title=title,
            summary=summary,
            body=" · ".join(part for part in body_parts if part),
            happened_at=_date_from_slug(_clean_text(item.get("filename")) or public_src),
            privacy_level="internal",
            tags=tags,
            links=[
                ("source", "Source data", _relative(path), 1, 1),
                ("public_asset", "Public asset", public_src, 1, 0),
            ],
            metadata={**item, "safety": flags},
            export_state=export_state,
            export_reason=export_reason,
            checks=checks,
        )


def _insert_pratikr_charts(conn: sqlite3.Connection) -> None:
    path = PRATIKR_PUBLIC_DATA_ROOT / "charts-annotations.json"
    payload = load_json(path, {})
    items = payload.get("items", []) if isinstance(payload, dict) else []
    safety = _cleanliness_flags_by_type().get("charts", {})
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            continue
        source_id = _clean_text(item.get("id")) or f"chart-{index + 1:03d}"
        public_src = _clean_text(item.get("publicSrc"))
        raw_flags = _json_list(item.get("safetyFlags") or [])
        report_flags = _json_list((safety.get(source_id) or {}).get("flags") or [])
        flag_values = sorted({flag for flag in [*raw_flags, *report_flags] if flag and flag != "none"})
        title = _clean_text(item.get("title")) or _clean_text(item.get("fileName")) or f"Chart visual reference {index + 1}"
        summary = _clean_text(item.get("summary")) or "Collected chart signal."
        happened_at = _clean_text(item.get("capturedAt")) or _date_from_slug(_clean_text(item.get("fileName")) or public_src)
        export_state, export_reason = _export_state_from_flags(flag_values, public_src)
        checks = [
            ("annotation_quality", "pass" if _float_value(item.get("confidence")) >= 0.55 else "warn", "Chart annotation confidence recorded"),
            ("export_safety", "warn" if flag_values else "pass", _clean_text((safety.get(source_id) or {}).get("reason")) or "Public chart asset metadata imported"),
        ]
        _insert_external_item(
            conn,
            item_type="chart",
            source_name="pratikr_public_data",
            source_table="charts-annotations.json",
            source_id=source_id,
            source_path=path,
            title=title,
            summary=summary,
            body=" · ".join(
                part
                for part in (
                    summary,
                    _clean_text(item.get("chartType")),
                    _clean_text(item.get("domain")),
                    _clean_text(item.get("signalType")),
                )
                if part
            ),
            happened_at=happened_at,
            privacy_level="internal",
            tags=[
                *(_json_list(item.get("tags") or [])),
                _clean_text(item.get("chartType")),
                _clean_text(item.get("domain")),
                _clean_text(item.get("signalType")),
                *flag_values,
            ],
            links=[
                ("source", "Source data", _relative(path), 1, 1),
                ("public_asset", "Public asset", public_src, 1, 0),
            ],
            metadata={**item, "safety": safety.get(source_id, {})},
            export_state=export_state,
            export_reason=export_reason,
            checks=checks,
        )


def _insert_pratikr_youtube(conn: sqlite3.Connection) -> None:
    path = PRATIKR_PUBLIC_DATA_ROOT / "youtube-videos.json"
    payload = load_json(path, {})
    items = payload.get("items", []) if isinstance(payload, dict) else []
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            continue
        source_id = _clean_text(item.get("id")) or f"youtube-{index + 1:03d}"
        url = _clean_text(item.get("url"))
        embed_url = _clean_text(item.get("embedUrl"))
        thumbnail_url = _clean_text(item.get("thumbnailUrl"))
        title = _clean_text(item.get("title")) or f"YouTube video {index + 1}"
        summary = _clean_text(item.get("annotation")) or "YouTube video metadata."
        _insert_external_item(
            conn,
            item_type="youtube",
            source_name="pratikr_public_data",
            source_table="youtube-videos.json",
            source_id=source_id,
            source_path=path,
            title=title,
            summary=summary,
            body=summary,
            happened_at=_date_from_public_text(_clean_text(item.get("publishedText"))),
            privacy_level="public_safe",
            tags=["youtube", "video"],
            links=[
                ("source", "Source data", _relative(path), 1, 1),
                ("external_url", "YouTube", url, 1, 0),
                ("embed", "Embed", embed_url, 1, 0),
                ("thumbnail", "Thumbnail", thumbnail_url, 1, 0),
            ],
            metadata=item,
            export_state="already_exported",
            export_reason="Public PratikR YouTube metadata source",
            checks=[("export_safety", "pass", "Public YouTube metadata imported")],
        )


def _insert_pratikr_articles(conn: sqlite3.Connection) -> None:
    for index, item in enumerate(_parse_pratikr_articles()):
        source_id = _clean_text(item.get("url")) or _clean_text(item.get("title")) or f"article-{index + 1:03d}"
        title = _clean_text(item.get("title")) or f"Article {index + 1}"
        summary = _clean_text(item.get("excerpt")) or "Article metadata."
        _insert_external_item(
            conn,
            item_type="article",
            source_name="pratikr_public_data",
            source_table="articles.ts",
            source_id=source_id,
            source_path=PRATIKR_ARTICLES_PATH,
            title=title,
            summary=summary,
            body=summary,
            happened_at=_clean_text(item.get("date")),
            privacy_level="public_safe",
            tags=["article", _clean_text(item.get("topic"))],
            links=[
                ("source", "Source data", _relative(PRATIKR_ARTICLES_PATH), 1, 1),
                ("external_url", "Article URL", _clean_text(item.get("url")), 1, 0),
            ],
            metadata=item,
            export_state="already_exported",
            export_reason="Public PratikR article card source",
            checks=[("export_safety", "pass", "Public article metadata imported")],
        )


def _insert_pratikr_public_feed_articles(conn: sqlite3.Connection) -> None:
    path = PRATIKR_PUBLIC_DATA_ROOT / "public-suite-feed.json"
    payload = load_json(path, {})
    if not isinstance(payload, dict):
        return
    section_specs = {
        "timeline": ("date", ("publicSummary", "displayDetail", "lane")),
        "education": ("year", ("publicSummary", "institution", "privacyBoundary")),
        "proofItems": ("year", ("publicSummary", "issuer", "redactionNote")),
        "resumeHighlights": ("year", ("detail", "kind")),
        "lifeTracks": ("", ("summary", "label", "status")),
        "suiteLanes": ("", ("publicSummary", "role", "state", "privacyBoundary")),
        "projects": ("date", ("summary", "tools", "sourceStatus")),
    }
    for section, (date_key, summary_keys) in section_specs.items():
        rows = payload.get(section, [])
        if not isinstance(rows, list):
            continue
        for index, item in enumerate(rows):
            if not isinstance(item, dict):
                continue
            source_id = f"{section}:{_clean_text(item.get('id')) or index + 1}"
            title = _clean_text(item.get("title") or item.get("name")) or source_id
            summary = " · ".join(_clean_text(item.get(key)) for key in summary_keys if _clean_text(item.get(key)))
            happened_at = _clean_text(item.get(date_key)) if date_key else ""
            if re.fullmatch(r"\d{4}", happened_at):
                happened_at = f"{happened_at}-01-01"
            elif "–" in happened_at or "-" in happened_at and not re.match(r"\d{4}-\d{2}-\d{2}$", happened_at):
                happened_at = _date_from_slug(happened_at)
            href = _clean_text(item.get("href") or item.get("imageHref"))
            _insert_external_item(
                conn,
                item_type="article",
                source_name="pratikr_public_data",
                source_table="public-suite-feed.json",
                source_id=source_id,
                source_path=path,
                title=title,
                summary=summary or "Public Suite feed item.",
                body=summary or title,
                happened_at=happened_at,
                privacy_level="public_safe",
                tags=["public-suite-feed", section, _clean_text(item.get("lane") or item.get("track") or item.get("kind"))],
                links=[
                    ("source", "Source data", _relative(path), 1, 1),
                    ("public_asset", "Public asset", href, 1, 0),
                ],
                metadata={"section": section, **item},
                export_state="already_exported",
                export_reason="Public PratikR suite feed source",
                checks=[("export_safety", "pass", "Public Suite feed metadata imported")],
            )


def _insert_public_tweet_annotation_facts(conn: sqlite3.Connection) -> None:
    timeline_path = PRATIKR_PUBLIC_DATA_ROOT / "tweets-timeline.json"
    annotations_path = PRATIKR_PUBLIC_DATA_ROOT / "tweets-annotations.json"
    timeline_payload = load_json(timeline_path, {})
    annotations_payload = load_json(annotations_path, {})
    timeline_items = timeline_payload.get("items", []) if isinstance(timeline_payload, dict) else []
    annotation_items = annotations_payload.get("items", []) if isinstance(annotations_payload, dict) else []
    status_ids = {
        str(item.get("id") or ""): _status_id_from_url(str(item.get("url") or ""))
        for item in timeline_items
        if isinstance(item, dict)
    }
    safety = _cleanliness_flags_by_type().get("tweets", {})
    for item in annotation_items:
        if not isinstance(item, dict):
            continue
        public_id = str(item.get("id") or "")
        status_id = status_ids.get(public_id)
        if not status_id:
            continue
        item_id = _stable_item_id("tweet", status_id)
        exists = conn.execute("SELECT 1 FROM palimpsest WHERE palimpsest_id = ? AND kind = 'tweet'", (item_id,)).fetchone()
        if not exists:
            continue
        tags = [
            _clean_text(item.get("primaryTopic")),
            _clean_text(item.get("signalType")),
            *(_json_list(item.get("systems") or [])),
            *(_json_list(item.get("keywords") or [])),
        ]
        flag_row = safety.get(public_id, {})
        flag_values = _json_list(flag_row.get("flags") or [])
        for tag in [*tags, *flag_values]:
            if tag:
                _insert_item_tag(conn, item_id, "tag", tag, "pratikr_public_data")
        annotation = _clean_text(item.get("annotation"))
        if annotation:
            _insert_item_tag(conn, item_id, "public_annotation", annotation, "pratikr_public_data")
        if flag_values:
            _insert_item_check(conn, item_id, "public_safety_annotation", "warn", _clean_text(flag_row.get("reason")) or ", ".join(flag_values))
        _insert_item_event(conn, item_id, "public_annotation_imported", _source_mtime_iso(annotations_path), "PratikR public tweet annotation attached to existing X row")


def _insert_meeting_raw_ledger_items(conn: sqlite3.Connection) -> None:
    # Raw archive/deletion ledgers describe storage handling for a meeting.
    # They stay in manifest/ledger files and should not become separate meeting rows.
    return
    for row in _iter_jsonl(MEETING_RAW_ARCHIVE_LEDGER):
        meeting_id = _clean_text(row.get("meeting_id"))
        if not meeting_id:
            continue
        happened_at = _clean_text(row.get("archived_at_local")) or _date_from_slug(meeting_id)
        _insert_external_item(
            conn,
            item_type="meeting",
            source_name="meeting_raw_ledger",
            source_table="raw_archive_ledger.jsonl",
            source_id=f"{meeting_id}:archive",
            source_path=MEETING_RAW_ARCHIVE_LEDGER,
            title=f"{meeting_id} raw archive",
            summary=f"{_clean_text(row.get('status')) or 'archived'} · raw source retained by local archive policy",
            body=json.dumps(_meeting_ledger_public_fields(row), sort_keys=True, default=str),
            happened_at=happened_at,
            captured_at=happened_at,
            privacy_level="private",
            tags=["meeting", "raw_archive", _clean_text(row.get("status"))],
            links=[
                ("source", "Source data", _relative(MEETING_RAW_ARCHIVE_LEDGER), 1, 1),
                ("manifest", "Manifest", _clean_text(row.get("manifest")), 1, 1),
                ("meeting_dir", "Meeting directory", _clean_text(row.get("meeting_dir")), 1, 1),
                ("archive_path", "Archive path", _clean_text(row.get("archive_path")), 1, 1),
            ],
            metadata=_meeting_ledger_public_fields(row),
            export_state="blocked",
            export_reason="Meeting raw archive rows stay local",
            checks=[("raw_media_policy", "pass", "Raw video path is linked as private local evidence only")],
        )
    for row in _iter_jsonl(MEETING_RAW_DELETION_LEDGER):
        meeting_id = _clean_text(row.get("meeting_id"))
        if not meeting_id:
            continue
        happened_at = _clean_text(row.get("deleted_at_utc") or row.get("requested_at_utc")) or _date_from_slug(meeting_id)
        _insert_external_item(
            conn,
            item_type="meeting",
            source_name="meeting_raw_ledger",
            source_table="raw_deletion_ledger.jsonl",
            source_id=f"{meeting_id}:deletion",
            source_path=MEETING_RAW_DELETION_LEDGER,
            title=f"{meeting_id} raw deletion",
            summary=_clean_text(row.get("reason")) or f"{_clean_text(row.get('status')) or 'deleted'} raw source evidence",
            body=json.dumps(_meeting_ledger_public_fields(row), sort_keys=True, default=str),
            happened_at=happened_at,
            captured_at=happened_at,
            privacy_level="private",
            tags=["meeting", "raw_deletion", _clean_text(row.get("status"))],
            links=[
                ("source", "Source data", _relative(MEETING_RAW_DELETION_LEDGER), 1, 1),
                ("manifest", "Manifest", _clean_text(row.get("manifest")), 1, 1),
                ("meeting_dir", "Meeting directory", _clean_text(row.get("meeting_dir")), 1, 1),
            ],
            metadata=_meeting_ledger_public_fields(row),
            export_state="blocked",
            export_reason="Meeting raw deletion rows stay local",
            checks=[("raw_media_policy", "pass", "Deletion ledger imported as private metadata only")],
        )


def _insert_switchboard_markdown_task_sections(conn: sqlite3.Connection) -> None:
    for index, row in enumerate(_switchboard_markdown_task_sections(SWITCHBOARD_TASKS_COMPLETED_MD)):
        source_id = row.get("source_id") or f"tasks-completed:{index + 1}"
        title = row.get("title") or "Switchboard task ledger section"
        summary = row.get("summary") or "Switchboard task ledger section."
        _insert_external_item(
            conn,
            item_type="task",
            source_name="switchboard_task_ledger",
            source_table="tasks-completed.md",
            source_id=source_id,
            source_path=SWITCHBOARD_TASKS_COMPLETED_MD,
            title=title,
            summary=summary,
            body=row.get("body") or summary,
            happened_at=row.get("timestamp") or "",
            privacy_level="internal",
            tags=row.get("tags") or [],
            links=[("source", "Source data", _relative(SWITCHBOARD_TASKS_COMPLETED_MD), 1, 1)],
            metadata=row,
            export_state="blocked",
            export_reason="Switchboard task ledger rows are not public website exports by default",
            checks=[("task_ledger_shape", "pass", "Imported top-level task section; Bric entries stayed control evidence")],
        )


def _insert_canonical_from_search_document(conn: sqlite3.Connection, row: dict[str, Any]) -> None:
    item_id = _canonical_item_id_from_search_doc(row)
    item_type = _canonical_item_type_from_search_doc(row)
    article_text = _newspaper_article_text(row)
    body_text = article_text or str(row.get("summary") or "")
    summary = str(row.get("summary") or "") or _plain_snippet(body_text, "", 240)
    tags = _json_payload(row.get("tags_json"), [])
    metadata = _json_payload(row.get("metadata_json"), {})
    privacy_level = "internal" if row.get("root_key") == "agent_ops" else "private"
    source_id = str(row.get("source_record_id") or row.get("doc_id") or item_id)
    happened_at = str(row.get("event_at") or row.get("event_date") or "")
    _insert_item_core(
        conn,
        {
            "item_id": item_id,
            "item_type": item_type,
            "item_title": str(row.get("title") or "Untitled item")[:240],
            "item_summary": summary[:1000],
            "item_status": "active",
            "source_name": str(row.get("source_ref") or row.get("root_key") or "suite"),
            "source_table": "search_documents",
            "source_id": source_id,
            "source_path": str(row.get("source_path") or ""),
            "happened_at": happened_at,
            "captured_at": str(metadata.get("collected_at") or row.get("event_at") or row.get("event_date") or ""),
            "privacy_level": privacy_level,
            "node_id": node_id_value(),
            "content_hash": _content_hash(row),
            "metadata_json": json.dumps(
                {
                    **metadata,
                    "root_key": row.get("root_key") or "",
                    "lane_key": row.get("lane_key") or "",
                    "stream": row.get("stream") or "",
                    "kind": row.get("kind") or "",
                    "media_refs": _json_payload(row.get("media_refs_json"), []),
                    "held_fields": _json_payload(row.get("held_fields_json"), []),
                },
                sort_keys=True,
            ),
        },
    )
    _insert_item_text(conn, item_id, row["title"], summary, body_text, _text_policy_for_row(row, body_text), tags)
    _insert_item_links(
        conn,
        item_id,
        [
            ("source", "Source", str(row.get("source_path") or ""), 0, 1),
            ("open_target", "Open", str(row.get("open_target") or ""), 1, 1),
            ("external_url", "External URL", str(row.get("external_url") or ""), 1, 0),
        ],
    )
    _insert_item_tags(conn, item_id, tags, source_name=str(row.get("source_ref") or "search_documents"))
    for key, value in metadata.items():
        if isinstance(value, (str, int, float, bool)) and str(value):
            _insert_item_tag(conn, item_id, str(key), str(value), "search_documents")
    _insert_item_event(conn, item_id, "captured", happened_at or datetime.now(UTC).isoformat(), "Materialized from Suite search projection")
    _insert_item_export(conn, item_id, "private_search", "private_only", "Private Suite search item")
    _insert_item_export(conn, item_id, "pratikr", "blocked", "Not curated for public website receiver")
    _insert_item_check(
        conn,
        item_id,
        "export_safety",
        "fail" if privacy_level == "private" else "warn",
        "Default block until a human-readable public-safe export is approved",
    )
    _insert_item_check(
        conn,
        item_id,
        "newspaper_quality",
        "pass" if len(body_text.split()) >= 12 else "warn",
        "Readable private text exists" if body_text else "No readable text yet",
    )


def _insert_canonical_from_task_ledger(conn: sqlite3.Connection, row: dict[str, Any]) -> None:
    source_id = str(row.get("duplicate_key") or row.get("task_row_id") or row.get("legacy_task_id") or "")
    item_id = _stable_item_id("task", source_id)
    title = str(row.get("title") or "Untitled task")[:240]
    summary = str(row.get("summary") or "")
    body = "\n".join(part for part in (title, summary) if part)
    timestamp = str(row.get("timestamp") or "")
    _insert_item_core(
        conn,
        {
            "item_id": item_id,
            "item_type": "task",
            "item_title": title,
            "item_summary": summary[:1000],
            "item_status": "active",
            "source_name": "switchboard_task_ledger",
            "source_table": "switchboard_task_ledger",
            "source_id": source_id or item_id,
            "source_path": str(row.get("source_path") or ""),
            "happened_at": timestamp,
            "captured_at": timestamp,
            "privacy_level": "internal",
            "node_id": node_id_value(),
            "content_hash": _content_hash(row),
        },
    )
    tags = _json_payload(row.get("tags_json"), [])
    safe_facts = [
        str(row.get("service_id") or ""),
        str(row.get("project_root") or ""),
        str(row.get("agent") or ""),
        str(row.get("tool") or ""),
    ]
    _insert_item_text(conn, item_id, title, summary, body, "private_summary", [*tags, *(item for item in safe_facts if item)])
    _insert_item_links(conn, item_id, [("source", "Source", str(row.get("source_path") or ""), 1, 1)])
    _insert_item_tags(conn, item_id, tags, source_name="switchboard_task_ledger")
    for key in ("service_id", "project_root", "agent", "tool", "version"):
        value = str(row.get(key) or "")
        if value:
            _insert_item_tag(conn, item_id, key, value, "switchboard_task_ledger")
    _insert_item_event(conn, item_id, "captured", timestamp or datetime.now(UTC).isoformat(), "Materialized from Switchboard task ledger")
    _insert_item_export(conn, item_id, "private_search", "private_only", "Private Switchboard task item")
    _insert_item_export(conn, item_id, "pratikr", "blocked", "Switchboard tasks are not curated website exports by default")
    _insert_item_check(conn, item_id, "searchability", "pass" if body else "warn", "Task has readable title/summary" if body else "Task text missing")


def _insert_canonical_checks_from_audit(conn: sqlite3.Connection, row: dict[str, Any]) -> None:
    item_id = _stable_item_id("readiness_note", row["root_key"], row["lane_key"])
    title = f"{row['label']} readiness"
    summary = str(row.get("notes") or "")
    _insert_item_core(
        conn,
        {
            "item_id": item_id,
            "item_type": "readiness_note",
            "item_title": title[:240],
            "item_summary": summary[:1000],
            "item_status": "active",
            "source_name": "searchability_audit",
            "source_table": "searchability_audit",
            "source_id": f"{row['root_key']}:{row['lane_key']}",
            "source_path": storage_path_string(),
            "happened_at": "",
            "captured_at": "",
            "privacy_level": "internal",
            "node_id": node_id_value(),
            "content_hash": _content_hash(row),
        },
    )
    body = " · ".join(
        part
        for part in (
            f"State: {row.get('state')}",
            f"Exposure: {row.get('exposure_state')}",
            f"Indexed records: {row.get('indexed_records')}",
            summary,
        )
        if part
    )
    _insert_item_text(conn, item_id, title, summary, body, "private_summary", [row["root_key"], row["lane_key"]])
    for name, state in (
        ("calendar_fit", row.get("calendar_fit")),
        ("newspaper_fit", row.get("newspaper_fit")),
        ("rag_fit", row.get("rag_fit")),
        ("tests_status", row.get("tests_status")),
    ):
        check_state = "pass" if state in {"ready", "unit_covered", "curated_view", "status_section"} else "warn"
        _insert_item_check(conn, item_id, name, check_state, str(state or "unknown"))
    _insert_item_export(conn, item_id, "private_search", "private_only", "Private readiness note")
    _insert_item_export(conn, item_id, "pratikr", "blocked", "Readiness notes are not website exports by default")


def _insert_item_core(conn: sqlite3.Connection, row: dict[str, Any]) -> None:
    taxonomy = PALIMPSEST_KIND_CONFIG.get(str(row.get("item_type") or ""), {})
    source_name = str(row.get("source_name") or "")
    # source_system MUST be a stable domain key, never an absolute/archive file path
    # (the full path is preserved separately in source_path). Canonicalize path-like
    # values so the spine is not polluted with archive/.../desktop-relics/... systems.
    if "/" in source_name or source_name.startswith(("archive", "/Users", "/home")):
        source_name = (str(row.get("tool_key") or taxonomy.get("tool_key") or "")
                       or str(row.get("root_key") or "") or "internal")
    row = {
        **row,
        # global datetime standardization: canonical UTC ISO-8601, garbage years dropped
        "source_name": source_name,
        "happened_at": _canonical_dt(row.get("happened_at")),
        "captured_at": _canonical_dt(row.get("captured_at")),
        "category": row.get("category") or taxonomy.get("category", ""),
        "subcategory": row.get("subcategory") or taxonomy.get("subcategory", ""),
        "feature_key": row.get("feature_key") or taxonomy.get("feature_key", ""),
        "tool_key": row.get("tool_key") or taxonomy.get("tool_key", ""),
        "metadata_json": row.get("metadata_json") or "{}",
    }
    conn.execute(
        """
        INSERT INTO palimpsest(
            palimpsest_id,kind,category,subcategory,feature_key,tool_key,title,summary,status,source_system,source_table,source_record_id,
            source_path,happened_at,captured_at,privacy_level,node_id,content_hash,metadata_json
        )
        VALUES(
            :item_id,:item_type,:category,:subcategory,:feature_key,:tool_key,:item_title,:item_summary,:item_status,:source_name,:source_table,:source_id,
            :source_path,:happened_at,:captured_at,:privacy_level,:node_id,:content_hash,:metadata_json
        )
        ON CONFLICT(palimpsest_id) DO UPDATE SET
            kind=excluded.kind,
            category=excluded.category,
            subcategory=excluded.subcategory,
            feature_key=excluded.feature_key,
            tool_key=excluded.tool_key,
            title=excluded.title,
            summary=excluded.summary,
            status=excluded.status,
            source_system=excluded.source_system,
            source_table=excluded.source_table,
            source_record_id=excluded.source_record_id,
            source_path=excluded.source_path,
            happened_at=excluded.happened_at,
            captured_at=excluded.captured_at,
            privacy_level=excluded.privacy_level,
            node_id=excluded.node_id,
            content_hash=excluded.content_hash,
            metadata_json=excluded.metadata_json,
            updated_at=CURRENT_TIMESTAMP
        """,
        row,
    )


def _insert_item_text(
    conn: sqlite3.Connection,
    item_id: str,
    title: str,
    summary: str,
    body_text: str,
    text_policy: str,
    tags: list[Any],
) -> None:
    clean_body = " ".join(str(body_text or "").split())[:8000]
    body_preview = _plain_snippet(clean_body or summary, "", 320)
    tag_text = " ".join(str(tag) for tag in tags if str(tag or "").strip())
    search_text = " ".join(part for part in (title, summary, clean_body, tag_text) if part)[:12000]
    word_count = len(clean_body.split())
    conn.execute(
        """
        UPDATE palimpsest
        SET body_text = ?,
            body_preview = ?,
            search_text = ?,
            text_policy = ?,
            language = ?,
            word_count = ?,
            updated_at=CURRENT_TIMESTAMP
        WHERE palimpsest_id = ?
        """,
        (clean_body, body_preview, search_text, text_policy, "en", word_count, item_id),
    )


def _insert_item_links(conn: sqlite3.Connection, item_id: str, links: list[tuple[str, str, str, int, int]]) -> None:
    for link_kind, label, target, is_openable, is_private in links:
        target = str(target or "").strip()
        if not target:
            continue
        _upsert_palimpsest_json_entry(
            conn,
            item_id,
            "links_json",
            {
                "link_id": _stable_item_id("link", item_id, link_kind, target),
                "link_kind": link_kind,
                "label": label,
                "target": target,
                "is_openable": int(is_openable),
                "is_private": int(is_private),
            },
            ("link_kind", "target"),
        )


def _insert_item_tags(conn: sqlite3.Connection, item_id: str, tags: Any, *, source_name: str) -> None:
    tag_values = tags if isinstance(tags, list) else []
    for tag in tag_values:
        value = str(tag).strip()
        if value:
            _insert_item_tag(conn, item_id, "tag", value, source_name)


def _insert_item_tag(conn: sqlite3.Connection, item_id: str, tag_key: str, tag_value: str, source_name: str) -> None:
    _upsert_palimpsest_json_entry(
        conn,
        item_id,
        "tags_json",
        {
            "tag_key": tag_key[:80],
            "tag_value": tag_value[:240],
            "tag_version": "v1",
            "source_system": source_name[:120],
        },
        ("tag_key", "tag_value", "tag_version"),
    )


def _insert_item_event(conn: sqlite3.Connection, item_id: str, event_type: str, event_at: str, event_note: str) -> None:
    _upsert_palimpsest_json_entry(
        conn,
        item_id,
        "events_json",
        {
            "event_id": _stable_item_id("event", item_id, event_type, event_at),
            "event_type": event_type,
            "event_at": event_at,
            "event_note": event_note,
            "actor": "system",
            "node_id": node_id_value(),
        },
        ("event_id",),
    )


def _insert_item_export(conn: sqlite3.Connection, item_id: str, target_name: str, export_state: str, export_reason: str) -> None:
    _upsert_palimpsest_json_entry(
        conn,
        item_id,
        "exports_json",
        {
            "export_id": _stable_item_id("export", item_id, target_name),
            "target_name": target_name,
            "export_state": export_state,
            "export_reason": export_reason,
            "exported_payload_json": "{}",
            "exported_at": "",
            "reviewed_by": "",
        },
        ("target_name",),
    )


def _insert_item_check(conn: sqlite3.Connection, item_id: str, check_name: str, check_state: str, check_note: str) -> None:
    _upsert_palimpsest_json_entry(
        conn,
        item_id,
        "checks_json",
        {
            "check_name": check_name,
            "check_state": check_state,
            "check_note": check_note,
            "checked_at": datetime.now(UTC).isoformat(),
        },
        ("check_name",),
    )


_PALIMPSEST_JSON_ARRAY_COLUMNS = frozenset(
    {
        "links_json",
        "tags_json",
        "connections_json",
        "events_json",
        "exports_json",
        "checks_json",
    }
)


def _palimpsest_json_array(conn: sqlite3.Connection, item_id: str, column: str) -> list[dict[str, Any]]:
    if column not in _PALIMPSEST_JSON_ARRAY_COLUMNS:
        raise ValueError(f"unsupported Palimpsest JSON column: {column}")
    if PALIMPSEST_JSON_CACHE_ACTIVE:
        cached = PALIMPSEST_JSON_CACHE.setdefault(item_id, {})
        if column in cached:
            return [dict(item) for item in cached[column]]
    row = conn.execute(f"SELECT {column} FROM palimpsest WHERE palimpsest_id = ?", (item_id,)).fetchone()
    if not row:
        return []
    try:
        payload = json.loads(str(row[0] or "[]"))
    except json.JSONDecodeError:
        return []
    return [item for item in payload if isinstance(item, dict)] if isinstance(payload, list) else []


def _write_palimpsest_json_array(conn: sqlite3.Connection, item_id: str, column: str, rows: list[dict[str, Any]]) -> None:
    if column not in _PALIMPSEST_JSON_ARRAY_COLUMNS:
        raise ValueError(f"unsupported Palimpsest JSON column: {column}")
    if PALIMPSEST_JSON_CACHE_ACTIVE:
        PALIMPSEST_JSON_CACHE.setdefault(item_id, {})[column] = [dict(item) for item in rows]
        return
    conn.execute(
        """
        UPDATE palimpsest
        SET """ + column + """ = ?,
            updated_at = CURRENT_TIMESTAMP
        WHERE palimpsest_id = ?
        """,
        (json.dumps(rows, sort_keys=True), item_id),
    )


def _upsert_palimpsest_json_entry(
    conn: sqlite3.Connection,
    item_id: str,
    column: str,
    entry: dict[str, Any],
    key_fields: tuple[str, ...],
) -> None:
    rows = _palimpsest_json_array(conn, item_id, column)
    entry = {key: value for key, value in entry.items() if value is not None}
    entry.setdefault("created_at", datetime.now(UTC).isoformat())
    for index, existing in enumerate(rows):
        if all(str(existing.get(key, "")) == str(entry.get(key, "")) for key in key_fields):
            merged = {**existing, **entry}
            rows[index] = merged
            break
    else:
        rows.append(entry)
    _write_palimpsest_json_array(conn, item_id, column, rows)


def _start_palimpsest_json_cache() -> None:
    global PALIMPSEST_JSON_CACHE_ACTIVE
    PALIMPSEST_JSON_CACHE.clear()
    PALIMPSEST_JSON_CACHE_ACTIVE = True


def _flush_palimpsest_json_cache(conn: sqlite3.Connection) -> None:
    global PALIMPSEST_JSON_CACHE_ACTIVE
    for item_id, columns in PALIMPSEST_JSON_CACHE.items():
        for column, rows in columns.items():
            if column not in _PALIMPSEST_JSON_ARRAY_COLUMNS:
                continue
            conn.execute(
                """
                UPDATE palimpsest
                SET """ + column + """ = ?,
                    updated_at = CURRENT_TIMESTAMP
                WHERE palimpsest_id = ?
                """,
                (json.dumps(rows, sort_keys=True), item_id),
            )
    PALIMPSEST_JSON_CACHE.clear()
    PALIMPSEST_JSON_CACHE_ACTIVE = False


CHILD_TABLE_KIND_MAP = {
    "x": {"tweet"},
    "meetings": {"meeting"},
    "switchboard": {"task"},
    "agentops": {"agentops_note"},
    "maps": {"map"},
    "charts": {"chart"},
    "aichats": {"agent_session"},
    "communications": {"communication"},
    "articles": {"article"},
    "youtube": {"youtube"},
    "notes": {"note"},
    "media": {"media"},
}


def _child_visible_kind(table: str, row: sqlite3.Row) -> str:
    """Human-facing subtype for child tables; the spine keeps the broad lane."""
    kind = str(row["kind"] or "")
    metadata = _json_payload(row["metadata_json"], {})
    if not isinstance(metadata, dict):
        metadata = {}
    if table == "aichats":
        source_type = str(metadata.get("source_type") or "").strip()
        record_kind = str(metadata.get("record_kind") or "").strip()
        if source_type:
            return source_type if not record_kind else f"{source_type}:{record_kind}"
    if table == "media":
        row_type = str(metadata.get("row_type") or "").strip()
        if row_type:
            return row_type
        media_type = str(metadata.get("media_type") or "").strip()
        if media_type:
            return media_type
    if table == "communications":
        message_type = str(metadata.get("message_type") or metadata.get("msgtype") or "").strip()
        if message_type:
            return message_type
    return kind


CHILD_DEFAULT_ROW_TYPES = {
    "aichats": "chat",
    "x": "post",
    "meetings": "meeting",
    "switchboard": "task",
    "agentops": "note",
    "maps": "map",
    "charts": "chart",
    "articles": "article",
    "youtube": "video",
    "notes": "note",
    "media": "media",
    "communications": "message",
}


CHILD_DEFAULT_SOURCE_LANES = {
    "aichats": "ai_chat_ingest",
    "x": "x_scraper",
    "meetings": "meeting_bric",
    "switchboard": "switchboard_task_ledger",
    "agentops": "canonical_editor",
    "maps": "pratikr_public_data",
    "charts": "pratikr_public_data",
    "articles": "pratikr_public_data",
    "youtube": "youtube",
    "notes": "notes_ocr",
    "media": "media_library",
    "communications": "matrix_element",
}


CHILD_DEFAULT_CONSUMPTION_LANES = {
    "aichats": "palimpsest_timeline",
    "x": "timeline",
    "meetings": "meeting_library",
    "switchboard": "task_ledger",
    "agentops": "manager",
    "maps": "map_browser",
    "charts": "chart_browser",
    "articles": "article_browser",
    "youtube": "video_browser",
    "notes": "note_browser",
    "media": "media_browser",
    "communications": "conversation_browser",
}


def _sync_child_tables_from_palimpsest(conn: sqlite3.Connection, *, clear_first: bool = False) -> None:
    # Satellites mirror the active spine rows via deterministic child ids, so the
    # upsert below keeps them in sync without a wipe. Only clear on a structural
    # reset, matching the append/upsert-only spine.
    if clear_first:
        for table in CHILD_TABLE_NAMES:
            conn.execute(f"DELETE FROM {_quote_identifier(table)}")
    rows = conn.execute(
        """
        SELECT palimpsest_id, kind, title, summary, source_system, source_record_id,
               source_path, happened_at, captured_at, privacy_level, content_hash, metadata_json
        FROM palimpsest
        WHERE status = 'active'
        ORDER BY happened_at, palimpsest_id
        """
    ).fetchall()
    for row in rows:
        table = _child_table_for_palimpsest_row(row)
        if not table:
            continue
        if table == "media":
            # Media child rows are owned by data/children/media/runtime/media-index.jsonl
            # via backend.sync.manager. The legacy spine mirror cannot preserve
            # screenshot row types/source lanes and creates duplicate generic image rows.
            continue
        id_column = CHILD_TABLE_ID_COLUMNS[table]
        table_sql = _quote_identifier(table)
        id_sql = _quote_identifier(id_column)
        conn.execute(
            f"""
            INSERT INTO {table_sql}(
                {id_sql},palimpsest_id,kind,title,summary,source_system,source_record_id,
                source_path,happened_at,captured_at,privacy_level,metadata_json,
                row_type,source_lane_id,source_family,source_provider,source_artifact_id,
                source_artifact_path,source_event_id,event_at,content_hash,sync_status,
                parse_status,consumption_lane_id,machine_accessible
            )
            VALUES(
                :child_id,:palimpsest_id,:kind,:title,:summary,:source_system,:source_record_id,
                :source_path,:happened_at,:captured_at,:privacy_level,:metadata_json,
                :row_type,:source_lane_id,:source_family,:source_provider,:source_artifact_id,
                :source_artifact_path,:source_event_id,:event_at,:content_hash,:sync_status,
                :parse_status,:consumption_lane_id,:machine_accessible
            )
            ON CONFLICT({id_sql}) DO UPDATE SET
                palimpsest_id=excluded.palimpsest_id,
                kind=excluded.kind,
                title=excluded.title,
                summary=excluded.summary,
                source_system=excluded.source_system,
                source_record_id=excluded.source_record_id,
                source_path=excluded.source_path,
                happened_at=excluded.happened_at,
                captured_at=excluded.captured_at,
                privacy_level=excluded.privacy_level,
                metadata_json=excluded.metadata_json,
                row_type=excluded.row_type,
                source_lane_id=excluded.source_lane_id,
                source_family=excluded.source_family,
                source_provider=excluded.source_provider,
                source_artifact_id=excluded.source_artifact_id,
                source_artifact_path=excluded.source_artifact_path,
                source_event_id=excluded.source_event_id,
                event_at=excluded.event_at,
                content_hash=excluded.content_hash,
                sync_status=excluded.sync_status,
                parse_status=excluded.parse_status,
                consumption_lane_id=excluded.consumption_lane_id,
                machine_accessible=excluded.machine_accessible,
                updated_at=CURRENT_TIMESTAMP
            """,
            {
                "child_id": _stable_item_id(table, row["palimpsest_id"]),
                "palimpsest_id": row["palimpsest_id"],
                "kind": _child_visible_kind(table, row),
                "title": str(row["title"] or table),
                "summary": str(row["summary"] or ""),
                "source_system": str(row["source_system"] or ""),
                "source_record_id": str(row["source_record_id"] or ""),
                "source_path": str(row["source_path"] or ""),
                "happened_at": str(row["happened_at"] or ""),
                "captured_at": str(row["captured_at"] or ""),
                "privacy_level": str(row["privacy_level"] or "private"),
                "metadata_json": row["metadata_json"] or "{}",
                "row_type": CHILD_DEFAULT_ROW_TYPES.get(table, str(row["kind"] or table)),
                "source_lane_id": CHILD_DEFAULT_SOURCE_LANES.get(table, str(row["source_system"] or table)),
                "source_family": table,
                "source_provider": str(row["source_system"] or CHILD_DEFAULT_SOURCE_LANES.get(table, table)),
                "source_artifact_id": _stable_item_id(f"{table}:artifact", row["source_path"] or row["palimpsest_id"]),
                "source_artifact_path": str(row["source_path"] or ""),
                "source_event_id": str(row["source_record_id"] or row["palimpsest_id"]),
                "event_at": str(row["happened_at"] or ""),
                "content_hash": str(row["content_hash"] or _stable_item_id(f"{table}:content", row["palimpsest_id"])),
                "sync_status": "ready_not_synced" if table != "aichats" else "synced",
                "parse_status": "parsed",
                "consumption_lane_id": CHILD_DEFAULT_CONSUMPTION_LANES.get(table, ""),
                "machine_accessible": 1,
            },
        )
    _promote_child_typed_columns(conn)


def _fill_palimpsest_full_text(conn: sqlite3.Connection) -> None:
    rows = conn.execute(
        """
        SELECT palimpsest_id, kind, source_record_id, source_path, metadata_json
        FROM palimpsest
        WHERE kind IN ('meeting','agent_session','tweet','map','chart','communication','media','note')
        """
    ).fetchall()
    ai_cache = _assistant_raw_cache(rows)
    for row in rows:
        item = dict(row)
        kind = str(item.get("kind") or "")
        full_text = ""
        thread_text = ""
        source = ""
        if kind == "meeting":
            full_text, source = _meeting_full_text(item)
        elif kind == "agent_session":
            full_text, thread_text, source = _assistant_full_text(item, ai_cache)
        elif kind == "tweet":
            full_text, thread_text, source = _x_full_text(item)
        elif kind in {"map", "chart"}:
            full_text, source = _visual_full_text(item)
        elif kind == "communication":
            full_text, source = _communication_full_text(item)
        elif kind == "media":
            full_text, source = _media_full_text(item)
        elif kind == "note":
            full_text, source = _note_full_text(item)
        full_text = _pg_text(full_text)
        thread_text = _pg_text(thread_text)
        combined = "\n\n".join(part for part in (full_text, thread_text) if part)
        conn.execute(
            """
            UPDATE palimpsest
            SET full_text = ?,
                thread_text = ?,
                full_text_source = ?,
                full_text_chars = ?,
                full_text_hash = ?,
                updated_at = CURRENT_TIMESTAMP
            WHERE palimpsest_id = ?
            """,
            (
                full_text,
                thread_text,
                source,
                len(combined),
                hashlib.sha256(combined.encode("utf-8")).hexdigest() if combined else "",
                item["palimpsest_id"],
            ),
        )
    _promote_child_typed_columns(conn)


def _meeting_full_text(row: dict[str, Any]) -> tuple[str, str]:
    meeting_id = str(row.get("source_record_id") or "")
    manifest_source = str(row.get("source_path") or "")
    manifest_path = Path(manifest_source) if manifest_source else Path("")
    manifest_path = _resolve_meeting_path(manifest_path, meeting_id)
    if (not manifest_source or not manifest_path.is_file()) and meeting_id:
        manifest_path = MEETING_EXTRACTOR_ROOT / "library" / meeting_id / "manifest.json"
    manifest = load_json(manifest_path, {}) if manifest_path.exists() else {}
    artifacts = manifest.get("artifacts", {}) if isinstance(manifest, dict) else {}
    artifacts = _resolve_meeting_artifacts(meeting_id, artifacts)
    artifacts = _meeting_speaker_artifacts(meeting_id, artifacts)
    transcript_source = str(artifacts.get("speaker_transcript_text") or artifacts.get("transcript_text") or "")
    transcript_path = Path(transcript_source) if transcript_source else Path("")
    transcript_path = _resolve_meeting_path(transcript_path, meeting_id)
    if (not transcript_source or not transcript_path.is_file()) and meeting_id:
        transcript_path = MEETING_EXTRACTOR_ROOT / "library" / meeting_id / "transcripts_whisper" / f"{meeting_id}.audio.txt"
    if not transcript_path.is_file():
        return "", ""
    try:
        return transcript_path.read_text(encoding="utf-8", errors="ignore").strip(), str(transcript_path)
    except OSError:
        return "", str(transcript_path)


def _resolve_meeting_path(value: Any, meeting_id: str = "") -> Path:
    text = str(value or "").strip()
    if not text:
        return Path("")
    path = Path(text).expanduser()
    if path.exists():
        return path
    candidates: list[Path] = []
    for legacy_root in LEGACY_MEETING_EXTRACTOR_ROOTS:
        prefix = str(legacy_root)
        if text == prefix or text.startswith(prefix + "/"):
            candidates.append(MEETING_EXTRACTOR_ROOT / text[len(prefix):].lstrip("/"))
    if meeting_id:
        marker = f"/library/{meeting_id}/"
        if marker in text:
            candidates.append(MEETING_EXTRACTOR_ROOT / "library" / meeting_id / text.split(marker, 1)[1])
        if text.endswith(f"/library/{meeting_id}/manifest.json"):
            candidates.append(MEETING_EXTRACTOR_ROOT / "library" / meeting_id / "manifest.json")
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return path


def _resolve_meeting_artifacts(meeting_id: str, artifacts: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in dict(artifacts or {}).items():
        if isinstance(value, str):
            if not value.strip():
                out[key] = value
                continue
            resolved = _resolve_meeting_path(value, meeting_id)
            out[key] = str(resolved) if str(resolved) else value
        else:
            out[key] = value
    return out


def _meeting_speaker_artifacts(meeting_id: str, artifacts: dict[str, Any]) -> dict[str, Any]:
    out = dict(artifacts or {})
    if not meeting_id:
        return out
    speaker_dir = MEETING_EXTRACTOR_ROOT / "library" / meeting_id / "speaker_diarization"
    names = {
        "speaker_source_json": f"{meeting_id}.speaker_source.json",
        "speaker_turns_jsonl": f"{meeting_id}.speaker_turns.jsonl",
        "speaker_transcript_text": f"{meeting_id}.speaker_transcript.txt",
        "speaker_summary_json": f"{meeting_id}.speaker_summary.json",
        "speaker_identity_notes_json": f"{meeting_id}.speaker_identity_notes.json",
    }
    for key, filename in names.items():
        if str(out.get(key) or ""):
            continue
        path = speaker_dir / filename
        if path.is_file():
            out[key] = str(path)
    if any(str(out.get(key) or "") for key in names):
        out.setdefault("speaker_diarization_dir", str(speaker_dir))
    return out


def _meeting_speaker_summary(meeting_id: str, artifacts: dict[str, Any]) -> dict[str, Any]:
    artifacts = _meeting_speaker_artifacts(meeting_id, artifacts)
    summary_path = Path(str(artifacts.get("speaker_summary_json") or ""))
    summary = load_json(summary_path, {}) if summary_path.is_file() else {}
    if not isinstance(summary, dict):
        summary = {}
    turns_path = Path(str(artifacts.get("speaker_turns_jsonl") or ""))
    turn_count = 0
    if turns_path.is_file():
        try:
            turn_count = sum(1 for line in turns_path.read_text(encoding="utf-8", errors="ignore").splitlines() if line.strip())
        except OSError:
            turn_count = 0
    labels = summary.get("speaker_labels") if isinstance(summary.get("speaker_labels"), list) else []
    return {
        "engine": str(summary.get("engine") or "whisper.cpp tinydiarize"),
        "status": str(summary.get("status") or ("ok" if turns_path.is_file() else "missing")),
        "speaker_labels": labels,
        "speaker_count": len(labels),
        "turn_count": int(summary.get("turn_count") or turn_count or 0),
        "speaker_transcript_text": str(artifacts.get("speaker_transcript_text") or ""),
        "speaker_turns_jsonl": str(artifacts.get("speaker_turns_jsonl") or ""),
        "speaker_identity_notes_json": str(artifacts.get("speaker_identity_notes_json") or ""),
        "speaker_label_policy": str(summary.get("speaker_label_policy") or "provisional labels; human/AI naming can be added later"),
    }


def _communication_full_text(row: dict[str, Any]) -> tuple[str, str]:
    metadata = _json_payload(row.get("metadata_json"), {})
    if not isinstance(metadata, dict):
        return "", ""
    body = str(metadata.get("body") or metadata.get("text") or metadata.get("formatted_body") or "").strip()
    return body, str(row.get("source_path") or MATRIX_EVENTS_INDEX)


def _media_full_text(row: dict[str, Any]) -> tuple[str, str]:
    metadata = _json_payload(row.get("metadata_json"), {})
    if not isinstance(metadata, dict):
        return "", ""
    parts = [
        str(metadata.get("title") or "").strip(),
        str(metadata.get("media_type") or "").strip(),
        str(metadata.get("mime_type") or "").strip(),
        str(metadata.get("original_path") or "").strip(),
        str(metadata.get("stored_path") or "").strip(),
    ]
    width = int(metadata.get("image_width") or 0)
    height = int(metadata.get("image_height") or 0)
    if width or height:
        parts.append(f"{width}x{height}")
    return "\n".join(part for part in parts if part), str(metadata.get("stored_path") or row.get("source_path") or MEDIA_INDEX)


def _note_full_text(row: dict[str, Any]) -> tuple[str, str]:
    metadata = _json_payload(row.get("metadata_json"), {})
    if not isinstance(metadata, dict):
        return "", ""
    text = str(metadata.get("ocr_text") or metadata.get("text") or "").strip()
    source = str(metadata.get("image_path") or row.get("source_path") or "")
    return text, source


def _assistant_raw_cache(rows: list[Any]) -> dict[str, tuple[str, str, str]]:
    needed_ids: set[str] = set()
    web_paths: set[Path] = set()
    jsonl_needed: dict[Path, set[str]] = {}
    for row in rows:
        item = dict(row)
        if str(item.get("kind") or "") != "agent_session":
            continue
        source_path = str(item.get("source_path") or "")
        record_id = str(item.get("source_record_id") or "")
        if source_path and record_id and Path(source_path).exists():
            jsonl_needed.setdefault(Path(source_path), set()).add(record_id)
        if record_id:
            needed_ids.add(record_id)
    out: dict[str, tuple[str, str, str]] = {}
    if not needed_ids or not ASSISTANT_TIMELINE_RECORDS.exists():
        return out
    try:
        with ASSISTANT_TIMELINE_RECORDS.open(encoding="utf-8", errors="ignore") as handle:
            for line in handle:
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                source_type = str(row.get("source_type") or "")
                source_path = str(row.get("source_path") or row.get("lineage", {}).get("raw_source") or "")
                path = Path(source_path)
                if source_type in {"chatgpt_web_export", "claude_web_export"} and path.exists():
                    web_paths.add(path)
                ids = {
                    str(row.get("source_record_id") or ""),
                    str(row.get("record_id") or ""),
                    str(row.get("hash") or ""),
                    *[str(item) for item in row.get("lineage", {}).get("derived_from", [])],
                }
                matched = {item for item in ids if item in needed_ids}
                if not matched or not path.exists():
                    continue
                if source_type in {"claude_code_jsonl", "codex_session_jsonl"}:
                    jsonl_needed.setdefault(path, set()).update(matched)
    except OSError:
        return out
    for path, ids in jsonl_needed.items():
        out.update(_assistant_jsonl_payloads(path, ids))
    still_missing = needed_ids - set(out)
    for record_id in list(still_missing):
        codex_path = _codex_session_path(record_id)
        if codex_path:
            out.update(_assistant_jsonl_payloads(codex_path, {record_id}))
    still_missing = needed_ids - set(out)
    for record_id in list(still_missing):
        codex_path = _codex_conversation_path(record_id)
        if not codex_path:
            continue
        text = _assistant_session_text(codex_path)
        if text:
            out[record_id] = (text, "", str(codex_path))
    still_missing = needed_ids - set(out)
    if still_missing:
        out.update(_assistant_claude_local_payloads(still_missing))
    still_missing = needed_ids - set(out)
    if still_missing:
        for path in web_paths:
            out.update(_assistant_web_payloads(path, still_missing))
            still_missing -= set(out)
            if not still_missing:
                break
    return out


def _codex_session_path(record_id: str) -> Path | None:
    match = re.match(r"^(rollout-[^:]+):(?:user|assistant):\d+$", record_id)
    if not match:
        return None
    session_name = match.group(1)
    return _codex_session_file(session_name)


def _codex_conversation_path(record_id: str) -> Path | None:
    match = re.match(r"^(rollout-[^:]+):conversation$", record_id)
    if not match:
        return None
    return _codex_session_file(match.group(1))


def _codex_session_file(session_name: str) -> Path | None:
    root = Path.home() / ".codex" / "sessions"
    if not root.exists():
        return None
    direct = next(root.glob(f"**/{session_name}.jsonl"), None)
    return direct if direct and direct.exists() else None


def _assistant_session_text(path: Path) -> str:
    lines: list[str] = []
    try:
        with path.open(encoding="utf-8", errors="ignore") as handle:
            for line in handle:
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                text = _assistant_raw_text(row)
                if text:
                    lines.append(text)
    except OSError:
        return ""
    return "\n\n".join(lines)


def _assistant_claude_local_payloads(ids: set[str]) -> dict[str, tuple[str, str, str]]:
    targets = {item for item in ids if re.fullmatch(r"[0-9a-fA-F-]{36}", item)}
    out: dict[str, tuple[str, str, str]] = {}
    if not targets or not CLAUDE_PROJECTS_ROOT.exists():
        return out
    for path in CLAUDE_PROJECTS_ROOT.glob("**/*.jsonl"):
        if targets <= set(out):
            break
        try:
            with path.open(encoding="utf-8", errors="ignore") as handle:
                for line in handle:
                    if not line.strip():
                        continue
                    try:
                        row = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    record_id = str(row.get("uuid") or "")
                    if record_id not in targets or record_id in out:
                        continue
                    text = _assistant_raw_text(row)
                    if text:
                        out[record_id] = (text, "", str(path))
        except OSError:
            continue
    return out


def _assistant_jsonl_payloads(path: Path, ids: set[str]) -> dict[str, tuple[str, str, str]]:
    out: dict[str, tuple[str, str, str]] = {}
    indexed_ids = {item for item in ids if re.search(r"[-:](\d+)$", item)}
    try:
        with path.open(encoding="utf-8", errors="ignore") as handle:
            for index, line in enumerate(handle):
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                raw_ids = {str(row.get("uuid") or ""), str(row.get("id") or "")}
                raw_ids.update(item for item in indexed_ids if item.endswith(f"-{index}") or item.endswith(f":{index}"))
                for record_id in raw_ids & ids:
                    text = _assistant_raw_text(row)
                    raw = _json_text(row)
                    if text or raw:
                        out[record_id] = (text, raw, str(path))
    except OSError:
        return out
    return out


def _assistant_web_payloads(path: Path, ids: set[str]) -> dict[str, tuple[str, str, str]]:
    out: dict[str, tuple[str, str, str]] = {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
    except (OSError, json.JSONDecodeError):
        return out
    conversations = payload if isinstance(payload, list) else list(payload.values()) if isinstance(payload, dict) else []
    for index, convo in enumerate(conversations):
        if not isinstance(convo, dict):
            continue
        raw_ids = {
            str(convo.get("uuid") or ""),
            str(convo.get("id") or ""),
            str(convo.get("conversation_id") or ""),
            f"{path.stem}-{index}",
        }
        matched = raw_ids & ids
        if not matched:
            continue
        text = _assistant_web_text(convo)
        raw = _json_text(convo)
        for record_id in matched:
            if text or raw:
                out[record_id] = (text, raw, str(path))
    return out


def _assistant_full_text(row: dict[str, Any], cache: dict[str, tuple[str, str, str]]) -> tuple[str, str, str]:
    record_id = str(row.get("source_record_id") or "")
    if not record_id:
        return "", "", ""
    text, raw, source = cache.get(record_id, ("", "", ""))
    # Clean ordered turns only. The raw JSON must NOT be the user-facing conversation
    # text — it stays as provenance in the source files (source_path). If the parser
    # produced no clean text, leave it empty (honest) rather than dumping raw JSON.
    return text, "", (source if text else "")


def _assistant_web_text(convo: dict[str, Any]) -> str:
    if isinstance(convo.get("mapping"), dict):
        messages = []
        for node in convo["mapping"].values():
            message = node.get("message") if isinstance(node, dict) else None
            if isinstance(message, dict):
                messages.append(message)
        messages.sort(key=lambda item: item.get("create_time") or 0)
        return "\n\n".join(_assistant_message_line(item) for item in messages if _assistant_message_line(item))
    chat_messages = convo.get("chat_messages")
    if isinstance(chat_messages, list):
        return "\n\n".join(_assistant_message_line(item) for item in chat_messages if isinstance(item, dict) and _assistant_message_line(item))
    return _assistant_raw_text(convo)


def _assistant_message_line(message: dict[str, Any]) -> str:
    author = message.get("author") if isinstance(message.get("author"), dict) else {}
    role = str(
        author.get("role")
        or author.get("name")
        or message.get("sender")
        or message.get("role")
        or message.get("type")
        or "message"
    ).strip()
    text = _message_content_text(message.get("content", message.get("text")))
    return f"{role}: {text}".strip(": ").strip() if text else ""


def _assistant_raw_text(raw: dict[str, Any]) -> str:
    if not raw:
        return ""
    if isinstance(raw.get("payload"), dict):
        payload = raw["payload"]
        role = str(payload.get("role") or raw.get("type") or "").strip()
        content = payload.get("content", payload.get("message"))
        if content is None and isinstance(payload.get("payload"), dict):
            content = payload["payload"].get("content")
        if isinstance(content, str):
            text = content
        else:
            text = _message_content_text(content)
        if not text and payload.get("message"):
            text = str(payload.get("message") or "")
        return f"{role}: {text}".strip(": ").strip() if text else ""
    message = raw.get("message") if isinstance(raw.get("message"), dict) else {}
    role = str(message.get("role") or raw.get("type") or raw.get("role") or "").strip()
    content = message.get("content", raw.get("content"))
    text = _message_content_text(content)
    return f"{role}: {text}".strip(": ").strip() if text else ""


def _json_text(value: Any) -> str:
    try:
        return _pg_text(json.dumps(value, ensure_ascii=False, sort_keys=True))
    except (TypeError, ValueError):
        return ""


def _pg_text(value: str) -> str:
    return str(value or "").replace("\x00", "")


def _message_content_text(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        parts = []
        for item in value:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                parts.append(str(item.get("text") or item.get("content") or ""))
        return "\n".join(part.strip() for part in parts if part and part.strip())
    if isinstance(value, dict):
        # ChatGPT message content is {"content_type": "text"|"code"|..., "parts": [...]}.
        # The text lives in parts, not in a "text"/"content" key — extract it (this is
        # what was leaving ChatGPT turns empty and falling back to raw-JSON dumps).
        if isinstance(value.get("parts"), list):
            return _message_content_text(value["parts"])
        return str(value.get("text") or value.get("content") or value.get("result") or "").strip()
    return ""


def _x_full_text(row: dict[str, Any]) -> tuple[str, str, str]:
    status_id = str(row.get("source_record_id") or "")
    if not TWIT_DB.exists() or not status_id:
        return "", "", ""
    try:
        with sqlite3.connect(TWIT_DB, factory=ClosingConnection) as x_conn:
            x_conn.row_factory = sqlite3.Row
            post = x_conn.execute(
                """
                SELECT p.id, pv.text
                FROM posts p
                LEFT JOIN post_versions pv ON pv.post_id = p.id AND pv.version_hash = p.latest_version_hash
                WHERE p.status_id = ?
                LIMIT 1
                """,
                (status_id,),
            ).fetchone()
            if not post:
                return "", "", str(TWIT_DB)
            comments = x_conn.execute(
                """
                SELECT c.author_handle, cv.text
                FROM comments c
                LEFT JOIN comment_versions cv ON cv.comment_id = c.id AND cv.version_hash = c.latest_version_hash
                WHERE c.parent_post_id = ?
                ORDER BY COALESCE(c.latest_timestamp, c.first_seen_at), c.id
                """,
                (post["id"],),
            ).fetchall()
    except sqlite3.Error:
        return "", "", str(TWIT_DB)
    full_text = _clean_x_post_text(str(post["text"] or ""))
    thread_text = "\n\n".join(
        f"{str(comment['author_handle'] or '').strip()}: {_clean_x_post_text(str(comment['text'] or ''))}".strip(": ")
        for comment in comments
        if str(comment["text"] or "").strip()
    )
    return full_text, thread_text, str(TWIT_DB)


def _x_screenshot_refs(status_id: str) -> list[dict[str, Any]]:
    if not TWIT_DB.exists() or not status_id:
        return []
    try:
        with sqlite3.connect(TWIT_DB, factory=ClosingConnection) as x_conn:
            x_conn.row_factory = sqlite3.Row
            rows = x_conn.execute(
                """
                SELECT s.image_path, s.image_width, s.image_height, s.image_bytes, s.image_sha256, s.captured_at
                FROM post_screenshots s
                JOIN posts p ON p.id = s.post_id
                WHERE p.status_id = ?
                ORDER BY s.captured_at DESC
                """,
                (status_id,),
            ).fetchall()
    except sqlite3.Error:
        return []
    refs = []
    for row in rows:
        path = Path(str(row["image_path"] or ""))
        if not path.exists() and path.name:
            migrated = DATA_ROOT / "children" / "x" / "runtime" / "screenshots" / path.name
            if migrated.exists():
                path = migrated
        refs.append(
            {
                "kind": "image",
                "path": str(path),
                "exists": path.exists(),
                "width": int(row["image_width"] or 0),
                "height": int(row["image_height"] or 0),
                "size_bytes": int(row["image_bytes"] or 0),
                "sha256": str(row["image_sha256"] or ""),
                "captured_at": str(row["captured_at"] or ""),
            }
        )
    return refs


def _x_text_quality(text: str) -> str:
    compact = re.sub(r"\s+", " ", str(text or "")).strip()
    if len(compact) < 20:
        return "short_or_ui_only"
    if re.fullmatch(
        r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]* \d{1,2}(?:, \d{4})?",
        compact,
        flags=re.IGNORECASE,
    ):
        return "short_or_ui_only"
    return "readable"


def _visual_full_text(row: dict[str, Any]) -> tuple[str, str]:
    metadata = _json_payload(row.get("metadata_json"), {})
    if not isinstance(metadata, dict):
        return "", ""
    parts: list[str] = []
    for key in ("visibleText", "visualFeatures", "notes", "title", "summary"):
        value = metadata.get(key)
        if isinstance(value, list):
            parts.extend(str(item) for item in value if str(item or "").strip())
        elif value:
            parts.append(str(value))
    source = str(metadata.get("source_path") or row.get("source_path") or "")
    return "\n".join(dict.fromkeys(part.strip() for part in parts if part.strip())), source


def _promote_child_typed_columns(conn: sqlite3.Connection) -> None:
    """Fill each satellite's typed columns from its spine row's metadata_json.

    Satellites with `child_extra_columns` (notes, media) carry readable,
    domain-specific columns. The generic sync only copies the shared skeleton, so
    here we promote the typed values out of palimpsest.metadata_json via
    json_extract. Idempotent and keeps the spine the single source of truth.
    """
    for table in CHILD_TABLE_NAMES:
        extras = child_extra_columns(table)
        if not extras:
            continue
        table_sql = _quote_identifier(table)
        for column_def, meta_key in extras:
            column = column_def.split()[0]
            is_int = " INTEGER" in column_def.upper()
            default = "0" if is_int else "''"
            cast_open, cast_close = ("CAST(", " AS INTEGER)") if is_int else ("", "")
            conn.execute(
                f"""
                UPDATE {table_sql}
                SET {_quote_identifier(column)} = COALESCE(
                    {cast_open}(
                        SELECT json_extract(p.metadata_json, '$.{meta_key}')
                        FROM palimpsest p
                        WHERE p.palimpsest_id = {table_sql}.palimpsest_id
                    ){cast_close}, {default})
                """
            )
    conn.execute(
        """
        UPDATE aichats
        SET conversation_text = COALESCE((
            SELECT trim(p.full_text || CASE WHEN p.thread_text <> '' THEN char(10) || char(10) || p.thread_text ELSE '' END)
            FROM palimpsest p
            WHERE p.palimpsest_id = aichats.palimpsest_id
        ), '')
        """
    )
    conn.execute(
        """
        UPDATE meetings
        SET transcript_text = COALESCE((
            SELECT p.full_text
            FROM palimpsest p
            WHERE p.palimpsest_id = meetings.palimpsest_id
        ), '')
        """
    )
    conn.execute(
        """
        UPDATE x
        SET post_text = COALESCE((
                SELECT p.full_text
                FROM palimpsest p
                WHERE p.palimpsest_id = x.palimpsest_id
            ), ''),
            comments_text = COALESCE((
                SELECT p.thread_text
                FROM palimpsest p
                WHERE p.palimpsest_id = x.palimpsest_id
            ), '')
        """
    )


def _child_table_for_palimpsest_row(row: sqlite3.Row) -> str:
    kind = str(row["kind"] or "")
    metadata = _json_payload(row["metadata_json"], {})
    feature_key = str(metadata.get("feature_key") or "") if isinstance(metadata, dict) else ""
    category = str(metadata.get("category") or "") if isinstance(metadata, dict) else ""
    for table, kinds in CHILD_TABLE_KIND_MAP.items():
        if kind in kinds:
            return table
    if feature_key in CHILD_TABLE_NAMES:
        return feature_key
    if category in CHILD_TABLE_NAMES:
        return category
    return ""


def _stable_item_id(*parts: object) -> str:
    raw = "|".join(str(part or "") for part in parts)
    return f"item:{uuid.uuid5(uuid.NAMESPACE_URL, raw).hex}"


def _content_hash(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:24]


def _canonical_item_id_from_search_doc(row: dict[str, Any]) -> str:
    root_key = str(row.get("root_key") or "")
    lane_key = str(row.get("lane_key") or "")
    source_record_id = str(row.get("source_record_id") or "")
    doc_id = str(row.get("doc_id") or "")
    if root_key == "palimpsest" and lane_key == "x_scraper" and source_record_id:
        return _stable_item_id("tweet", source_record_id)
    if root_key == "palimpsest" and lane_key == "meeting_transcriber" and source_record_id:
        return _stable_item_id("meeting", source_record_id)
    if root_key == "palimpsest" and lane_key == "ai_chat_ingest":
        metadata = _json_payload(row.get("metadata_json"), {})
        thread_key = str(metadata.get("thread_key") or source_record_id or doc_id)
        return _stable_item_id("agent_session", thread_key)
    if root_key == "agent_ops":
        return _stable_item_id("agentops_note", row.get("source_path") or "", source_record_id or doc_id)
    return _stable_item_id(root_key, lane_key, row.get("kind") or "", source_record_id or doc_id)


def _canonical_item_type_from_search_doc(row: dict[str, Any]) -> str:
    root_key = str(row.get("root_key") or "")
    lane_key = str(row.get("lane_key") or "")
    kind = str(row.get("kind") or "")
    if kind == "lane_metadata":
        return "readiness_note"
    if root_key == "palimpsest" and lane_key == "x_scraper":
        return "tweet"
    if root_key == "palimpsest" and lane_key == "meeting_transcriber":
        return "meeting"
    if root_key == "palimpsest" and lane_key == "ai_chat_ingest":
        return "agent_session"
    if root_key == "palimpsest" and kind == "calendar_day":
        return "timeline_day"
    if root_key == "agent_ops":
        return "agentops_note"
    return kind.replace("_activity", "") or "item"


def _text_policy_for_row(row: dict[str, Any], body_text: str) -> str:
    if not body_text:
        return "blocked"
    if row.get("root_key") == "palimpsest" and row.get("lane_key") in {"x_scraper", "meeting_transcriber"}:
        return "private_full_text"
    return "private_summary"


def search_documents_from_sources(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    docs: list[dict[str, Any]] = []
    lane_rows = [item for item in lanes(conn) if item["root_key"] in SEARCH_ROOTS]
    docs.extend(_lane_search_documents(lane_rows))
    docs.extend(_palimpsest_activity_search_documents(conn))
    docs.extend(_palimpsest_calendar_search_documents(conn))
    docs.extend(_agent_ops_manager_search_documents())
    docs.extend(_agent_ops_canonical_search_documents())
    docs.extend(_agent_ops_proof_search_documents())
    docs.extend(_agent_ops_timestamp_search_documents())
    return docs


def _lane_search_documents(lane_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    docs = []
    for item in lane_rows:
        root_key = item["root_key"]
        lane_key = item["lane_key"]
        materialized = item.get("materialized_files", [])
        summary = " · ".join(
            part
            for part in (
                f"state {item['state']}",
                f"exposure {item['exposure_state']}",
                item.get("blocker") or item.get("make_running_action") or "",
                "sources " + ", ".join(Path(path).name for path in materialized) if materialized else "",
            )
            if part
        )
        docs.append(
            _search_doc(
                root_key=root_key,
                lane_key=lane_key,
                kind="lane_metadata",
                title=item["label"],
                summary=summary,
                status=item["state"],
                source_ref="suite-data-gate",
                source_path="suite-data-gate.json",
                source_record_id=f"{root_key}:{lane_key}",
                open_target=item.get("api_path", ""),
                searchable_fields=["label", "state", "exposure_state", "blocker", "make_running_action", "materialized_files", "freshness"],
                held_fields=_default_held_fields(root_key, lane_key),
                metadata={
                    "running": bool(item.get("running")),
                    "freshness": item.get("freshness", {}),
                    "actions": item.get("actions", []),
                    "materialized_files": materialized,
                },
            )
        )
    return docs


def _palimpsest_activity_search_documents(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    docs = []
    allowed_media_root = (MEETING_EXTRACTOR_ROOT / "library").resolve()
    for row in _timeline_projection_activities(conn):
        stream = str(row.get("stream") or "")
        lane_key = PALIMPSEST_STREAM_LANES.get(stream)
        if not lane_key:
            continue
        media_refs = []
        if stream == "meeting":
            target = str(row.get("open_target") or "")
            if target:
                try:
                    target_path = Path(target).expanduser().resolve()
                    target_path.relative_to(allowed_media_root)
                    media_refs.append(
                        {
                            "kind": _media_content_type(target_path).split("/", 1)[0],
                            "path": str(target_path),
                            "exists": target_path.exists(),
                        }
                    )
                except (OSError, ValueError):
                    pass
        elif stream == "x":
            media_refs.extend(_x_screenshot_refs(str(row.get("source_record_id") or "")))
        if stream == "meeting":
            source_modalities = ["audio", "video", "text", "image"]
        elif stream == "x" and media_refs:
            source_modalities = ["text", "image"]
        else:
            source_modalities = ["text"]
        metadata = {
            "token_count": int(row.get("token_count") or 0),
            "message_count": int(row.get("message_count") or 0),
            "model": row.get("model", ""),
            "source_type": row.get("source_type", ""),
            "text_quality": _x_text_quality(str(row.get("detail") or "")) if stream == "x" else "",
            "source_modalities": source_modalities,
            "record_kind": row.get("record_kind", ""),
            "collected_at": row.get("collected_at", ""),
            "thread_key": row.get("thread_key", ""),
            "agent_kind": row.get("agent_kind", ""),
            "agent_nickname": row.get("agent_nickname", ""),
            "parent_thread_id": row.get("parent_thread_id", ""),
        }
        docs.append(
            _search_doc(
                root_key="palimpsest",
                lane_key=lane_key,
                kind=f"{stream}_activity",
                stream=stream,
                event_date=str(row.get("date") or ""),
                event_at=str(row.get("event_at") or ""),
                title=str(row.get("title") or "Palimpsest activity"),
                summary=str(row.get("detail") or ""),
                status=str(row.get("status") or ""),
                source_ref=str(row.get("source_ref") or stream),
                source_path=str(row.get("source_path") or ""),
                source_record_id=str(row.get("source_record_id") or ""),
                open_target=str(row.get("open_target") or ""),
                external_url=str(row.get("external_url") or ""),
                media_refs=media_refs,
                searchable_fields=[
                    "title",
                    "detail",
                    "status",
                    "source_ref",
                    "source_path",
                    "source_record_id",
                    "event_date",
                    "event_at",
                    "external_url",
                    "open_target",
                    "tags",
                    "model",
                    "source_type",
                    "record_kind",
                    "collected_at",
                ],
                held_fields=_default_held_fields("palimpsest", lane_key),
                tags=row.get("tags", []),
                metadata=metadata,
            )
        )
    return docs


def _palimpsest_calendar_search_documents(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    by_date: dict[str, Counter[str]] = {}
    for row in _timeline_projection_activities(conn):
        event_date = str(row.get("date") or "")
        stream = str(row.get("stream") or "")
        if event_date and stream:
            by_date.setdefault(event_date, Counter())[stream] += 1
    docs = []
    for event_date, counts in sorted(by_date.items()):
        total = sum(counts.values())
        summary = " · ".join(f"{stream} {count}" for stream, count in sorted(counts.items()))
        docs.append(
            _search_doc(
                root_key="palimpsest",
                lane_key="dated_timeline",
                kind="calendar_day",
                stream="timeline",
                event_date=event_date,
                event_at=event_date,
                title=f"Palimpsest activity on {event_date}",
                summary=f"{total} indexed activities · {summary}",
                status="calendar-ready metadata",
                source_ref="timeline_activities",
                source_path=storage_path_string(),
                source_record_id=f"calendar:{event_date}",
                searchable_fields=["event_date", "stream_counts", "title", "summary", "status"],
                held_fields=_default_held_fields("palimpsest", "dated_timeline"),
                metadata={"stream_counts": dict(counts), "total": total},
            )
        )
    return docs


def _timeline_projection_activities(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = list(
        conn.execute(
            """
            SELECT event_date AS date, stream, title, detail, status, source_ref
                 , event_at, source_path, source_record_id, open_target, external_url, collected_at, tags_json, token_count
                 , input_token_count, output_token_count, tool_token_count, thinking_token_count, other_token_count, word_count
                 , model, message_count, is_archived, token_source, source_type, record_kind, role, model_source
                 , thread_key, agent_kind, agent_nickname, parent_thread_id, input_messages, output_messages
            FROM timeline_activities
            ORDER BY event_date
            """
        )
    )
    out = []
    for row in rows:
        item = dict(row)
        try:
            item["tags"] = json.loads(item.pop("tags_json") or "[]")
        except json.JSONDecodeError:
            item["tags"] = []
        item["is_archived"] = bool(item.get("is_archived"))
        item.update(token_sanity_fields(item))
        out.append(item)
    return out


def _agent_ops_manager_search_documents() -> list[dict[str, Any]]:
    payload = load_json(AGENT_OPS_MANAGER_IMPORT_PATH, {})
    docs = []
    features = payload.get("features", []) if isinstance(payload, dict) else []
    for feature in features:
        lane_key = AGENT_OPS_FEATURE_LANES.get(str(feature.get("feature_id") or ""))
        if not lane_key:
            continue
        source_meta = feature.get("source_metadata", {}) or {}
        counts = feature.get("counts", {}) or {}
        summary = " · ".join(
            part
            for part in (
                str(feature.get("import_status") or ""),
                str(feature.get("truth_gate") or ""),
                str(feature.get("hold_gate") or ""),
                f"lines {source_meta.get('line_count')}" if source_meta.get("line_count") is not None else "",
                _compact_counts(counts),
            )
            if part
        )
        docs.append(
            _search_doc(
                root_key="agent_ops",
                lane_key=lane_key,
                kind="agent_ops_file_metadata",
                title=f"Agent Ops {feature.get('feature_name') or lane_key}",
                summary=summary,
                status=str(feature.get("import_status") or ""),
                source_ref=str(feature.get("source_ref") or ""),
                source_path=str(feature.get("source_ref") or ""),
                source_record_id=str(feature.get("feature_id") or lane_key),
                open_target=str(feature.get("source_ref") or ""),
                searchable_fields=["feature_name", "import_status", "truth_gate", "hold_gate", "counts", "source_metadata"],
                held_fields=_default_held_fields("agent_ops", lane_key),
                metadata={"counts": counts, "source_metadata": source_meta},
            )
        )
    return docs


def _agent_ops_canonical_search_documents() -> list[dict[str, Any]]:
    path = ROOT / "agent-ops" / "canonical-edits" / "suite-edit-log.jsonl"
    docs = []
    for index, row in enumerate(_iter_jsonl(path)):
        record_id = str(row.get("id") or "")
        if not record_id:
            continue
        approval = row.get("approval", {}) if isinstance(row.get("approval"), dict) else {}
        metadata = {
            "kind": row.get("kind", ""),
            "owner": row.get("owner", ""),
            "targets": row.get("targets", []),
            "approval_status": approval.get("status", ""),
            "approval_agent": approval.get("agent", ""),
            "approval_ref": approval.get("ref", ""),
            "timestamp": row.get("timestamp", ""),
        }
        summary = " · ".join(
            str(row.get(key) or "")
            for key in ("summary", "next_action", "blocker")
            if str(row.get(key) or "")
        )
        docs.append(
            _search_doc(
                root_key="agent_ops",
                lane_key="canonical_editor",
                kind="canonical_log",
                event_date=_date_from_iso(str(row.get("timestamp") or "")),
                event_at=str(row.get("timestamp") or ""),
                title=record_id,
                summary=summary,
                status=str(row.get("status") or ""),
                source_ref="agent-ops/canonical-edits/suite-edit-log.jsonl",
                source_path="agent-ops/canonical-edits/suite-edit-log.jsonl",
                source_record_id=record_id,
                open_target="agent-ops/canonical-edits/suite-edit-log.jsonl",
                searchable_fields=[
                    "id",
                    "kind",
                    "status",
                    "summary",
                    "next_action",
                    "owner",
                    "targets",
                    "timestamp",
                    "approval",
                    "blocker",
                ],
                held_fields=["raw_source", *_default_held_fields("agent_ops", "canonical_editor")],
                tags=[str(row.get("kind") or ""), str(row.get("status") or "")],
                metadata=metadata,
            )
        )
    return docs


def _agent_ops_proof_search_documents() -> list[dict[str, Any]]:
    specs = [
        ("talk_to_agent", ROOT / "agent-ops" / "proof" / "talk-to-agent.jsonl"),
        ("talk_to_chrome", ROOT / "agent-ops" / "proof" / "talk-to-chrome.jsonl"),
    ]
    docs = []
    for lane_key, path in specs:
        for index, row in enumerate(_iter_jsonl(path)):
            source_ref = str(row.get("source_ref") or path.name)
            metadata = {
                "schema_version": row.get("schema_version", ""),
                "source_lines": row.get("source_lines", 0),
                "redactions": row.get("redactions", 0),
                "ported_at": row.get("ported_at", ""),
            }
            docs.append(
                _search_doc(
                    root_key="agent_ops",
                    lane_key=lane_key,
                    kind="agent_ops_proof_metadata",
                    event_date=_date_from_iso(str(row.get("ported_at") or "")),
                    event_at=str(row.get("ported_at") or ""),
                    title=f"{_clean_title(source_ref)} proof metadata",
                    summary=f"{path.name} · source lines {row.get('source_lines', 0)} · redactions {row.get('redactions', 0)}",
                    status=str(row.get("schema_version") or ""),
                    source_ref=source_ref,
                    source_path=path.relative_to(ROOT).as_posix(),
                    source_record_id=f"{path.name}:{index}",
                    open_target=path.relative_to(ROOT).as_posix(),
                    searchable_fields=["source_ref", "ported_at", "schema_version", "source_lines", "redactions"],
                    held_fields=["content", *_default_held_fields("agent_ops", lane_key)],
                    metadata=metadata,
                )
            )
    return docs


def _agent_ops_timestamp_search_documents() -> list[dict[str, Any]]:
    path = ROOT / "agent-ops" / "generated" / "agent-timestamps.jsonl"
    docs = []
    for index, row in enumerate(_iter_jsonl(path)):
        source_ref = str(row.get("source_ref") or "")
        # Skip stale entries whose source file no longer exists (e.g. deleted
        # archive/.../desktop-relics docs) so we stop re-emitting dead-path rows.
        if source_ref:
            ref_path = Path(source_ref) if source_ref.startswith("/") else (ROOT / source_ref)
            if not ref_path.exists():
                continue
        docs.append(
            _search_doc(
                root_key="agent_ops",
                lane_key="agent_timestamps",
                kind="agent_timestamp_ref",
                event_date=_date_from_iso(str(row.get("source_mtime_utc") or row.get("ported_at") or "")),
                event_at=str(row.get("source_mtime_utc") or row.get("ported_at") or ""),
                title=f"Agent source timestamp {Path(source_ref).name or index}",
                summary=f"{source_ref} · target {row.get('target_key', '')} · source lines {row.get('source_lines', 0)}",
                status=str(row.get("schema_version") or ""),
                source_ref=source_ref,
                source_path=path.relative_to(ROOT).as_posix(),
                source_record_id=f"agent-timestamps:{index}",
                open_target=path.relative_to(ROOT).as_posix(),
                searchable_fields=["source_ref", "target_key", "ported_at", "source_mtime_utc", "source_lines", "schema_version"],
                held_fields=_default_held_fields("agent_ops", "agent_timestamps"),
                metadata={
                    "target_key": row.get("target_key", ""),
                    "source_lines": row.get("source_lines", 0),
                    "source_size_bytes": row.get("source_size_bytes", 0),
                },
            )
        )
    return docs


def _search_doc(**values: Any) -> dict[str, Any]:
    key = "|".join(
        str(values.get(name, ""))
        for name in ("root_key", "lane_key", "kind", "source_record_id", "event_at", "title")
    )
    values.setdefault("doc_id", f"search:{uuid.uuid5(uuid.NAMESPACE_URL, key).hex}")
    values.setdefault("stream", "")
    values.setdefault("event_date", "")
    values.setdefault("event_at", "")
    values.setdefault("summary", "")
    values.setdefault("status", "")
    values.setdefault("source_ref", "")
    values.setdefault("source_path", "")
    values.setdefault("source_record_id", "")
    values.setdefault("open_target", "")
    values.setdefault("external_url", "")
    values.setdefault("media_refs", [])
    values.setdefault("searchable_fields", [])
    values.setdefault("held_fields", [])
    values.setdefault("tags", [])
    values.setdefault("metadata", {})
    return values


def _normalize_search_document(doc: dict[str, Any]) -> dict[str, Any]:
    tags = [str(tag) for tag in doc.get("tags", []) if str(tag)]
    metadata = doc.get("metadata", {}) if isinstance(doc.get("metadata"), dict) else {}
    row = {
        "doc_id": str(doc["doc_id"]),
        "root_key": str(doc["root_key"]),
        "lane_key": str(doc["lane_key"]),
        "kind": str(doc["kind"]),
        "stream": str(doc.get("stream") or ""),
        "event_date": str(doc.get("event_date") or ""),
        "event_at": str(doc.get("event_at") or ""),
        "title": str(doc.get("title") or "untitled")[:240],
        "summary": str(doc.get("summary") or "")[:1000],
        "status": str(doc.get("status") or "")[:240],
        "source_ref": str(doc.get("source_ref") or "")[:500],
        "source_path": str(doc.get("source_path") or "")[:500],
        "source_record_id": str(doc.get("source_record_id") or "")[:260],
        "open_target": str(doc.get("open_target") or "")[:500],
        "external_url": str(doc.get("external_url") or "")[:500],
        "media_refs_json": json.dumps(doc.get("media_refs") or [], sort_keys=True),
        "searchable_fields_json": json.dumps(sorted(set(str(value) for value in doc.get("searchable_fields", []) if str(value))), sort_keys=True),
        "held_fields_json": json.dumps(sorted(set(str(value) for value in doc.get("held_fields", []) if str(value))), sort_keys=True),
        "tags_json": json.dumps(sorted(set(tags)), sort_keys=True),
        "metadata_json": json.dumps(metadata, sort_keys=True),
    }
    row["tags_text"] = " ".join(tags)
    row["metadata_text"] = _metadata_search_text(metadata)
    return row


def _metadata_search_text(metadata: dict[str, Any]) -> str:
    values = []
    for key, value in metadata.items():
        if isinstance(value, (str, int, float, bool)):
            values.append(f"{key} {value}")
        elif isinstance(value, list):
            values.append(f"{key} " + " ".join(str(item) for item in value if isinstance(item, (str, int, float, bool))))
        elif isinstance(value, dict):
            values.append(f"{key} " + " ".join(str(item) for item in value.values() if isinstance(item, (str, int, float, bool))))
    return " ".join(values)[:2000]


def _iter_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    try:
        with path.open(encoding="utf-8") as handle:
            for line in handle:
                if not line.strip():
                    continue
                try:
                    payload = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(payload, dict):
                    rows.append(payload)
    except OSError:
        return []
    return rows


def _compact_counts(value: dict[str, Any]) -> str:
    parts = []
    for key, item in value.items():
        if isinstance(item, (str, int, float, bool)):
            parts.append(f"{key} {item}")
        elif isinstance(item, dict):
            parts.append(f"{key} " + " ".join(f"{k}:{v}" for k, v in item.items() if isinstance(v, (str, int, float, bool))))
    return " · ".join(parts)[:500]


def _json_payload(value: Any, default: Any) -> Any:
    if isinstance(value, (dict, list)):
        return value
    if not value:
        return default
    try:
        return json.loads(str(value))
    except json.JSONDecodeError:
        return default


def _json_object_list(value: Any) -> list[dict[str, Any]]:
    parsed = _json_payload(value, [])
    if not isinstance(parsed, list):
        return []
    return [item for item in parsed if isinstance(item, dict)]


def _tag_rows_from_json(value: Any) -> list[dict[str, str]]:
    rows = []
    for tag in _json_object_list(value):
        rows.append(
            {
                "tag_key": str(tag.get("tag_key") or ""),
                "tag_value": str(tag.get("tag_value") or ""),
                "source_name": str(tag.get("source_system") or "system"),
            }
        )
    return sorted(rows, key=lambda item: (item["tag_key"], item["tag_value"]))


def _tag_values_from_json(value: Any, keys: set[str] | None = None) -> list[str]:
    values = []
    for tag in _tag_rows_from_json(value):
        if keys is not None and tag["tag_key"] not in keys:
            continue
        if tag["tag_value"]:
            values.append(tag["tag_value"])
    return sorted(values)


def _link_rows_from_json(value: Any) -> list[dict[str, Any]]:
    rows = []
    for link in _json_object_list(value):
        rows.append(
            {
                "link_kind": str(link.get("link_kind") or ""),
                "label": str(link.get("label") or ""),
                "target": str(link.get("target") or ""),
                "is_openable": bool(link.get("is_openable") or False),
                "is_private": bool(link.get("is_private") if link.get("is_private") is not None else True),
            }
        )
    return sorted(rows, key=lambda item: (item["link_kind"], item["target"]))


def _check_rows_from_json(value: Any) -> list[dict[str, str]]:
    rows = []
    for check in _json_object_list(value):
        rows.append(
            {
                "check_name": str(check.get("check_name") or ""),
                "check_state": str(check.get("check_state") or "unknown"),
                "check_note": str(check.get("check_note") or ""),
                "checked_at": str(check.get("checked_at") or ""),
            }
        )
    return sorted(rows, key=lambda item: item["check_name"])


def _export_rows_from_json(value: Any) -> list[dict[str, str]]:
    rows = []
    for export in _json_object_list(value):
        rows.append(
            {
                "target_name": str(export.get("target_name") or ""),
                "export_state": str(export.get("export_state") or "blocked"),
                "export_reason": str(export.get("export_reason") or ""),
                "exported_at": str(export.get("exported_at") or ""),
            }
        )
    return sorted(rows, key=lambda item: item["target_name"])


def _clean_text(value: Any) -> str:
    return str(value or "").strip()


def _float_value(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _positive_float(value: Any) -> float:
    return max(0.0, _float_value(value))


def _elapsed_ms(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 2)


def _split_host_port(value: str, default_port: int | None = None) -> tuple[str, int | None]:
    text = str(value or "").strip()
    if not text:
        return "", default_port
    if "://" in text:
        parsed = urlparse(text)
        return parsed.hostname or "", parsed.port or default_port
    first = text.split(",", 1)[0].strip()
    if ":" in first:
        host, _, port_text = first.rpartition(":")
        try:
            return host.strip("[]") or "127.0.0.1", int(port_text)
        except ValueError:
            return host.strip("[]") or "127.0.0.1", default_port
    return first, default_port


def _tcp_probe(host: str, port: int | None, timeout: float = 0.2) -> dict[str, Any]:
    if not host or not port:
        return {"reachable": False, "detail": "host/port not configured"}
    started = time.perf_counter()
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return {"reachable": True, "detail": "tcp connect ok", "latency_ms": _elapsed_ms(started)}
    except OSError as exc:
        return {"reachable": False, "detail": str(exc)[:160], "latency_ms": _elapsed_ms(started)}


def redis_status_payload() -> dict[str, Any]:
    probe = runtime_optional.redis_status()
    cached_routes = [
        {
            "route": "/api/search/newspaper",
            "aliases": ["/api/search/signals"],
            "namespace": "read_api.search.newspaper",
            "fallback": "postgres_palimpsest",
            "ttl_seconds": _newspaper_cache_ttl_seconds(),
            "version": "suite-private-newspaper-v1",
            "source": "palimpsest father projection",
            "ignored_key_params": sorted(runtime_optional.DEFAULT_CACHE_IGNORED_PARAMS),
            "metadata": "responses include cache.status, cache.decision, cache.path, cache.fallback_used, and latency.cache_status",
        },
        {
            "route": "/api/palimpsest/fast-home",
            "namespace": "read_api.palimpsest.fast_home",
            "fallback": "postgres_palimpsest",
            "ttl_seconds": _redis_route_cache_ttl_seconds("FAST_HOME", 20, maximum=60),
            "version": "suite-palimpsest-fast-home-v1",
            "source": "palimpsest father projection",
            "mode": "compact bounded limit",
        },
        {
            "route": "/api/status?counts=1",
            "namespace": "read_api.status.compact_counts",
            "fallback": "postgres_palimpsest",
            "ttl_seconds": _redis_route_cache_ttl_seconds("STATUS_COUNTS", 10, maximum=30),
            "version": "suite-status-v1",
            "source": "compact status/count read model",
            "mode": "compact counts only; detail status remains direct",
        },
        {
            "route": "/api/palimpsest/activity-index",
            "namespace": "read_api.palimpsest.activity_index",
            "fallback": "postgres_palimpsest",
            "ttl_seconds": _redis_route_cache_ttl_seconds("ACTIVITY_INDEX", 120, maximum=300),
            "version": "suite-palimpsest-activity-index-v1",
            "source": "palimpsest father projection",
            "mode": "compact only; detail=1 remains direct",
        },
        {
            "route": "/api/palimpsest/activities",
            "namespace": "read_api.palimpsest.activities",
            "fallback": "postgres_palimpsest",
            "ttl_seconds": _redis_route_cache_ttl_seconds("ACTIVITIES", 20, maximum=60),
            "version": "suite-palimpsest-activities-v1",
            "source": "palimpsest father projection",
            "mode": "bounded father-card params only; child/detail requests remain direct",
        },
        {
            "route": "/api/tools",
            "namespace": "read_api.tools.registry",
            "fallback": "postgres_palimpsest",
            "ttl_seconds": _redis_route_cache_ttl_seconds("TOOLS", 45, maximum=120),
            "version": "suite-tools-registry-v1",
            "source": "suite registry/control read model",
            "mode": "compact registry list",
        },
        {
            "route": "/api/confidence-gate",
            "namespace": "read_api.confidence_gate",
            "fallback": "live_gate_rebuild",
            "ttl_seconds": _redis_route_cache_ttl_seconds("CONFIDENCE_GATE", 120, maximum=300),
            "version": "suite-live-confidence-gate-v1",
            "source": "live child/mother/father identity + infra + telemetry gate",
            "mode": "whole-system gate; ~60s to rebuild, cached so it is not a 60s request",
        },
        {
            "route": "/api/annotation/overview",
            "namespace": "read_api.annotation.overview",
            "fallback": "postgres_palimpsest",
            "ttl_seconds": _redis_route_cache_ttl_seconds("ANNOTATION_OVERVIEW", 60, maximum=300),
            "version": "suite-annotation-overview-v1",
            "source": "annotation father overview",
        },
        {
            "route": "/api/annotation/rows",
            "namespace": "read_api.annotation.rows",
            "fallback": "postgres_palimpsest",
            "ttl_seconds": _redis_route_cache_ttl_seconds("ANNOTATION_ROWS", 60, maximum=300),
            "version": "suite-annotation-rows-v1",
            "source": "annotation father rows",
            "mode": "bypassed when run_id is set, so active-run progress is never stale",
        },
        {
            "route": "/api/annotation/telemetry",
            "namespace": "read_api.annotation.telemetry",
            "fallback": "postgres_palimpsest",
            "ttl_seconds": _redis_route_cache_ttl_seconds("ANNOTATION_TELEMETRY", 60, maximum=300),
            "version": "suite-annotation-telemetry-v1",
            "source": "annotation father telemetry",
        },
        {
            "route": "/api/search",
            "namespace": "read_api.search",
            "fallback": "postgres_palimpsest",
            "ttl_seconds": _redis_route_cache_ttl_seconds("SEARCH", 20, maximum=60),
            "version": "suite-search-v1",
            "source": "palimpsest father search",
        },
        {
            "route": "/api/items",
            "namespace": "read_api.items",
            "fallback": "postgres_palimpsest",
            "ttl_seconds": _redis_route_cache_ttl_seconds("ITEMS", 20, maximum=60),
            "version": "suite-items-v1",
            "source": "palimpsest father items",
        },
        {
            "route": "/api/search/items",
            "namespace": "read_api.search_items",
            "fallback": "postgres_palimpsest",
            "ttl_seconds": _redis_route_cache_ttl_seconds("SEARCH_ITEMS", 20, maximum=60),
            "version": "suite-item-search-v1",
            "source": "palimpsest father item search",
        },
        {
            "route": "/api/telemetry/global-ledger",
            "namespace": "read_api.telemetry.global_ledger",
            "fallback": "live_ledger_rebuild",
            "ttl_seconds": _redis_route_cache_ttl_seconds("GLOBAL_LEDGER", 10, maximum=30),
            "version": "suite-global-telemetry-ledger-v1",
            "source": "mixed telemetry ledgers",
            "mode": "bypassed when detail=1 is set",
        },
    ]
    return {
        "component": "redis",
        "configured": bool(probe.get("configured")),
        "config_source": probe.get("config_source", "env"),
        "role": "read-through cache and fast UI acceleration layer; Postgres/Palimpsest remains durable truth",
        "host": probe.get("host"),
        "port": probe.get("port"),
        "database": probe.get("database", 0),
        "reachable": bool(probe.get("reachable")),
        "status": "reachable" if probe.get("reachable") else "unavailable",
        "detail": probe.get("detail", ""),
        "latency_ms": probe.get("latency_ms"),
        "cache_schema_version": runtime_optional.REDIS_CACHE_SCHEMA_VERSION,
        **_redis_coverage_accounting(cached_routes),
        "next_config": "Run ./start.sh infra-start for the local optional Redis/Redpanda stack; override with SUITE_REDIS_URL if needed.",
    }


def _redis_coverage_accounting(hand_listed_routes: list[dict[str, Any]]) -> dict[str, Any]:
    """Coverage computed from the same tables that wire the caching, so the
    report can never drift from reality. Intended surface = every GET the UI
    actually fetches, minus documented live-by-design exceptions."""
    spec_routes = [
        {
            "route": route,
            "namespace": spec["namespace"],
            "fallback": "postgres_palimpsest",
            "ttl_seconds": _redis_route_cache_ttl_seconds(spec["ttl"][0], spec["ttl"][1], maximum=spec["ttl"][2]),
            "version": spec["version"],
            "source": spec["source"],
        }
        for route, spec in REDIS_UI_READ_CACHE_SPECS.items()
    ]
    cached_routes = [*hand_listed_routes, *spec_routes]
    cached_route_names = {str(item["route"]).split("?", 1)[0] for item in cached_routes}
    # Every GET route the UI fetches (grep of frontend/suite.html), path-param routes
    # collapsed to their prefix. POST/action routes are not reads and are out of scope.
    ui_get_reads = {
        "/api/annotation/overview", "/api/annotation/packet-preview", "/api/annotation/preview",
        "/api/annotation/rows", "/api/annotation/runs", "/api/annotation/spend",
        "/api/data/table", "/api/data/tables", "/api/health", "/api/openrouter/config", "/api/openrouter/wallet",
        "/api/palimpsest/actions", "/api/palimpsest/activities", "/api/palimpsest/ai-usage",
        "/api/palimpsest/aichat/recent-threads", "/api/palimpsest/calendar",
        "/api/palimpsest/aichat/thread", "/api/palimpsest/fast-home", "/api/palimpsest/meeting",
        "/api/palimpsest/observability", "/api/palimpsest/source-refs", "/api/palimpsest/streams",
        "/api/palimpsest/token-stats", "/api/palimpsest/tool",
        "/api/registry", "/api/search/signals", "/api/search/newspaper", "/api/status", "/api/telemetry/global-ledger",
        "/api/tools", "/api/switchboard/companies", "/api/switchboard/task-ledger",
        "/api/annotation/run-status", "/api/infra/status",
    }
    intended = ui_get_reads - set(REDIS_LIVE_BY_DESIGN)
    missing = sorted(intended - cached_route_names)
    full = not missing
    return {
        "coverage_status": "full" if full else "partial",
        "coverage_basis": "every UI GET read is either Redis-cached with SQL/Palimpsest fallback or a documented live-by-design exception",
        "cached_routes": cached_routes,
        "cached_route_count": len(cached_routes),
        "fallback": "postgres_palimpsest",
        "fallback_configured_for_routes": [item["route"] for item in cached_routes],
        "fallback_proven_for_routes": ["/api/search/signals", "/api/search/newspaper", "/api/palimpsest/activity-index"],
        "full_read_cache": full,
        "intended_ui_read_routes": sorted(intended),
        "missing_from_cache": missing,
        "live_by_design": [{"route": route, "reason": reason} for route, reason in sorted(REDIS_LIVE_BY_DESIGN.items())],
        "bypass_modes": [
            {"route": "/api/palimpsest/activities", "mode": "detail=1/source=child requests stay direct (large child payloads)"},
            {"route": "/api/annotation/rows", "mode": "run_id-scoped requests stay direct (active-run progress must not be stale)"},
            {"route": "/api/status", "mode": "detail=1 stays direct (explicitly-requested fresh scans)"},
            {"route": "/api/telemetry/global-ledger", "mode": "detail=1 stays direct (uncapped event dump)"},
        ],
        "missing_for_full_gate": "" if full else f"UI read routes not yet cached: {', '.join(missing)}",
    }


def kafka_status_payload() -> dict[str, Any]:
    brokers = (
        os.environ.get("SUITE_KAFKA_BOOTSTRAP_SERVERS")
        or os.environ.get("KAFKA_BOOTSTRAP_SERVERS")
        or os.environ.get("REDPANDA_BROKERS")
        or os.environ.get("KAFKA_BROKERS")
        or ""
    )
    configured = bool(brokers.strip())
    effective_brokers = brokers.strip() or "127.0.0.1:9092"
    host, port = _split_host_port(effective_brokers, 9092)
    probe = _tcp_probe(host, port)
    source = "env" if configured else "suite-local-default"
    consumer = action_queue.read_consumer_status()
    return {
        "component": "kafka_redpanda",
        "configured": configured or bool(probe.get("reachable")),
        "config_source": source,
        "role": "event orchestration log for concurrent Suite actions; not a source-of-truth store",
        "full_kafka_executor": False,
        "executor_scope": (
            "consumer proves broker delivery and locking for every action type. For action types in "
            "backend/sync/action_consumer.py ACTION_EXECUTORS (currently annotation.run only) the consumer "
            "also performs real execution as a lock-safe backup to the direct-call path; other action types "
            "remain delivery/locking proof only, with execution still owned by their existing direct-call paths."
        ),
        "executed_action_types": ["annotation.run"],
        "bootstrap_servers": effective_brokers,
        "probe_host": host,
        "probe_port": port,
        "reachable": bool(probe.get("reachable")),
        "status": "reachable" if probe.get("reachable") else "unavailable",
        "detail": probe.get("detail", ""),
        "latency_ms": probe.get("latency_ms"),
        "consumer_status": consumer.get("consumer_status", "not_running"),
        "consumer_group": consumer.get("group"),
        "consumer_pid": consumer.get("pid"),
        "consumer_last_heartbeat_at": consumer.get("last_heartbeat_at"),
        "consumer_heartbeat_age_seconds": consumer.get("heartbeat_age_seconds"),
        "consumer_counts": {
            "consumed": consumer.get("consumed_count"),
            "dead_letter": consumer.get("dead_letter_count"),
            "skipped": consumer.get("skipped_count"),
            "lock_conflict": consumer.get("lock_conflict_count"),
        },
        "next_config": "Run ./start.sh infra-start for the local optional Redis/Redpanda stack; override with SUITE_KAFKA_BOOTSTRAP_SERVERS if needed. Consumer is managed by ./start.sh action-consumer.",
    }


def clickhouse_status_payload() -> dict[str, Any]:
    return {
        "component": "clickhouse",
        "configured": False,
        "config_source": "operator_disabled",
        "role": "disabled by operator; Postgres/Palimpsest remains durable truth and Redis/Redpanda remain the active optional infra",
        "url": "",
        "reachable": False,
        "status": "disabled_by_operator",
        "detail": "ClickHouse is disabled for the current Suite runtime because it was consuming excessive local resources.",
        "latency_ms": 0,
        "telemetry_enabled": False,
        "telemetry_table": "",
        "telemetry_schema_version": runtime_optional.CLICKHOUSE_TELEMETRY_SCHEMA_VERSION,
        "telemetry": {"status": "disabled_by_operator"},
        "telemetry_high_water_mark": "",
        "palimpsest_mirror": {"status": "disabled_by_operator"},
        "mirror_status": "disabled_by_operator",
        "full_palimpsest_mirror_proven": False,
        "missing_for_full_gate": "ClickHouse intentionally excluded from the active confidence gate.",
        "next_config": "No ClickHouse in the current Suite runtime.",
    }


def infra_status_payload() -> dict[str, Any]:
    queue = action_queue.queue_status()
    return {
        "schema_version": "suite-infra-status-v1",
        "generated_at": datetime.now(UTC).isoformat(),
        "truth_contract": "Postgres/Palimpsest is durable truth. Redis is cache, Kafka/Redpanda is event orchestration. ClickHouse is disabled in the current runtime.",
        "redis": redis_status_payload(),
        "kafka_redpanda": kafka_status_payload(),
        "action_queue": queue,
        "clickhouse": clickhouse_status_payload(),
    }


def runtime_resource_status() -> dict[str, Any]:
    load_avg: list[float] = []
    try:
        load_avg = [round(float(value), 2) for value in os.getloadavg()]
    except OSError:
        load_avg = []
    rows = []
    for service in _service_definitions():
        pid = _service_pid(str(service.get("pid_service") or service.get("service") or "")) if service.get("pid_service") else None
        if not pid or not _pid_alive(pid):
            continue
        try:
            raw = subprocess.check_output(["ps", "-o", "%cpu=,%mem=,rss=", "-p", str(pid)], text=True, timeout=0.5).strip()
            parts = raw.split()
            rows.append(
                {
                    "service": service.get("service"),
                    "pid": pid,
                    "cpu_percent": float(parts[0]) if len(parts) > 0 else None,
                    "mem_percent": float(parts[1]) if len(parts) > 1 else None,
                    "rss_bytes": int(parts[2]) * 1024 if len(parts) > 2 else None,
                }
            )
        except (OSError, subprocess.SubprocessError, ValueError):
            rows.append({"service": service.get("service"), "pid": pid, "cpu_percent": None, "mem_percent": None, "rss_bytes": None})
    return {
        "schema_version": "suite-runtime-resources-v1",
        "load_average": load_avg,
        "processes": rows,
        "available": bool(load_avg or rows),
    }


def _mask_secret(value: str) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    if len(text) <= 10:
        return "****"
    return f"{text[:6]}...{text[-4:]}"


def _openrouter_file_key() -> str:
    try:
        payload = json.loads(OPENROUTER_SECRET_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return ""
    return str(payload.get("api_key") or "").strip() if isinstance(payload, dict) else ""


def openrouter_config_payload() -> dict[str, Any]:
    key, source = ann._openrouter_api_key_with_source()  # type: ignore[attr-defined]
    configured = bool(key)
    return {
        "schema_version": "suite-openrouter-config-v1",
        "configured": configured,
        "source": source if configured else "",
        "canonical_source": "annotation_wallet",
        "masked": _mask_secret(key),
        "path": _relative(OPENROUTER_SECRET_PATH),
        "env_present": source == "annotation_wallet:env:OPENROUTER_API_KEY",
        "file_present": source == "annotation_wallet:runtime/secrets/openrouter.json",
    }


def _openrouter_api_key() -> str:
    return ann._openrouter_api_key()


def _openrouter_get(url: str, api_key: str) -> tuple[dict[str, Any] | None, str]:
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.netloc:
        return None, "invalid OpenRouter URL"
    conn: http.client.HTTPSConnection | None = None
    try:
        conn = http.client.HTTPSConnection(parsed.netloc, timeout=4)
        conn.request(
            "GET",
            parsed.path,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Accept": "application/json",
                "User-Agent": "suite-local-read-api",
            },
        )
        res = conn.getresponse()
        raw = res.read(512_000)
        if res.status >= 400:
            return None, f"HTTP {res.status}"
        payload = json.loads(raw.decode("utf-8"))
        return payload if isinstance(payload, dict) else {"data": payload}, ""
    except Exception as exc:
        return None, str(exc)[:160]
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def _ai_chat_local_estimated_spend(conn: sqlite3.Connection) -> dict[str, Any]:
    started = time.perf_counter()
    priced_predicate = "cost_confidence = 'openrouter_catalog_estimate' OR COALESCE(estimated_cost_usd, '') <> ''"
    try:
        if suite_db.is_postgres():
            row = conn.execute(
                f"""
                SELECT
                    COALESCE(SUM(CASE
                        WHEN ({priced_predicate}) AND estimated_cost_usd ~ '^[0-9]+(\\.[0-9]+)?$'
                        THEN estimated_cost_usd::double precision ELSE 0 END), 0) AS spend,
                    COALESCE(SUM(CASE WHEN ({priced_predicate}) THEN 1 ELSE 0 END), 0) AS priced_rows,
                    COALESCE(SUM(CASE WHEN NOT ({priced_predicate}) THEN 1 ELSE 0 END), 0) AS missing_cost_rows
                FROM aichats
                WHERE row_type = 'model_usage'
                """
            ).fetchone()
        else:
            row = conn.execute(
                f"""
                SELECT
                    COALESCE(SUM(CASE WHEN ({priced_predicate}) THEN CAST(estimated_cost_usd AS REAL) ELSE 0 END), 0) AS spend,
                    COALESCE(SUM(CASE WHEN ({priced_predicate}) THEN 1 ELSE 0 END), 0) AS priced_rows,
                    COALESCE(SUM(CASE WHEN NOT ({priced_predicate}) THEN 1 ELSE 0 END), 0) AS missing_cost_rows
                FROM aichats
                WHERE row_type = 'model_usage'
                """
            ).fetchone()
        return {
            "estimated_cost_usd": round(_positive_float(row["spend"]), 6) if row else 0.0,
            "priced_model_usage_rows": int(row["priced_rows"] or 0) if row else 0,
            "missing_cost_rows": int(row["missing_cost_rows"] or 0) if row else 0,
            "query_ms": _elapsed_ms(started),
            "source": "aichats.model_usage.estimated_cost_usd.aggregate",
        }
    except Exception:
        pass
    spend = 0.0
    priced_rows = 0
    missing_cost_rows = 0
    try:
        rows = conn.execute(
            """
            SELECT estimated_cost_usd, cost_confidence
            FROM aichats
            WHERE row_type = 'model_usage'
            """
        ).fetchall()
    except Exception:
        rows = []
    for row in rows:
        try:
            cost_raw = row["estimated_cost_usd"]
            confidence_raw = row["cost_confidence"]
        except Exception:
            cost_raw = row[0]
            confidence_raw = row[1]
        cost = _positive_float(cost_raw)
        confidence = str(confidence_raw or "")
        is_priced = confidence == "openrouter_catalog_estimate" or bool(str(cost_raw or "").strip())
        if is_priced:
            spend += cost
            priced_rows += 1
        else:
            missing_cost_rows += 1
    return {
        "estimated_cost_usd": round(spend, 6),
        "priced_model_usage_rows": priced_rows,
        "missing_cost_rows": missing_cost_rows,
        "query_ms": _elapsed_ms(started),
        "source": "aichats.model_usage.estimated_cost_usd",
    }


def openrouter_wallet_payload() -> dict[str, Any]:
    started = time.perf_counter()
    config = openrouter_config_payload()
    key = _openrouter_api_key()
    local_spend = {"estimated_cost_usd": 0.0, "priced_model_usage_rows": 0, "missing_cost_rows": 0, "query_ms": 0.0, "source": ""}
    try:
        with db_connect() as conn:
            local_spend = _ai_chat_local_estimated_spend(conn)
    except Exception:
        local_spend = {"estimated_cost_usd": 0.0, "priced_model_usage_rows": 0, "missing_cost_rows": 0, "query_ms": 0.0, "source": ""}
    out: dict[str, Any] = {
        "schema_version": "suite-openrouter-wallet-v1",
        "configured": bool(key),
        "source_label": PROVIDER_LIVE_SOURCE_LABEL,
        "source_kind": PROVIDER_LIVE_SOURCE_KIND,
        "surface_kind": "OpenRouter provider wallet",
        "source_detail": "Live OpenRouter key and credits APIs; this is not Suite local annotation spend.",
        "source_contract": {
            **PRODUCT_READ_CONTRACT,
            "classification": "provider live external",
            "source_label": PROVIDER_LIVE_SOURCE_LABEL,
            "source_kind": PROVIDER_LIVE_SOURCE_KIND,
            "surface_kind": "OpenRouter provider wallet",
            "source_detail": "Live OpenRouter key and credits APIs; local spend remains in /api/annotation/spend-history.",
            "product_fallback": "No Palimpsest fallback for provider wallet balance; local annotation spend history is separate.",
        },
        "source": config.get("source", ""),
        "masked": config.get("masked", ""),
        "local_model_usage_estimated_cost_usd": round(float(local_spend.get("estimated_cost_usd") or 0.0), 6),
        "local_model_usage_source": local_spend.get("source", ""),
        "local_model_usage_note": "Internal aichats model-usage estimate; not the OpenRouter wallet balance.",
        "priced_model_usage_rows": int(local_spend.get("priced_model_usage_rows") or 0),
        "missing_cost_rows": int(local_spend.get("missing_cost_rows") or 0),
        "latency": {"local_spend_ms": local_spend.get("query_ms", 0.0)},
        "key": {},
        "credits": {},
        "errors": {},
    }
    if not key:
        out["latency"]["total_ms"] = _elapsed_ms(started)
        return out
    key_started = time.perf_counter()
    key_payload, key_error = _openrouter_get(OPENROUTER_KEY_URL, key)
    out["latency"]["key_ms"] = _elapsed_ms(key_started)
    if key_error:
        out["errors"]["key"] = key_error
    else:
        data = (key_payload or {}).get("data") if isinstance((key_payload or {}).get("data"), dict) else key_payload or {}
        out["key"] = {
            "label": data.get("label") or data.get("name") or "",
            "usage": _positive_float(data.get("usage")),
            "limit": data.get("limit"),
            "limit_remaining": data.get("limit_remaining"),
            "is_free_tier": bool(data.get("is_free_tier")) if "is_free_tier" in data else None,
        }
    credits_started = time.perf_counter()
    credits_payload, credits_error = _openrouter_get(OPENROUTER_CREDITS_URL, key)
    out["latency"]["credits_ms"] = _elapsed_ms(credits_started)
    if credits_error:
        out["errors"]["credits"] = credits_error
    else:
        data = (credits_payload or {}).get("data") if isinstance((credits_payload or {}).get("data"), dict) else credits_payload or {}
        total = _positive_float(data.get("total_credits"))
        used = _positive_float(data.get("total_usage"))
        out["credits"] = {
            "total_credits": total,
            "total_usage": used,
            "balance": round(total - used, 6) if total or used else None,
        }
    out["latency"]["total_ms"] = _elapsed_ms(started)
    return out


def local_llm_status_payload() -> dict[str, Any]:
    started = time.perf_counter()
    parsed = urlparse(LOCAL_LLM_OLLAMA_URL)
    out: dict[str, Any] = {
        "schema_version": "suite-local-llm-status-v1",
        "provider": "ollama",
        "endpoint": LOCAL_LLM_OLLAMA_URL,
        "configured": bool(parsed.scheme and parsed.netloc),
        "reachable": False,
        "model_count": 0,
        "models": [],
        "recommended_models": list(LOCAL_LLM_RECOMMENDED_MODELS),
        "recommended_missing": list(LOCAL_LLM_RECOMMENDED_MODELS),
        "mode": "status_only_no_generation",
        "errors": {},
        "latency": {},
    }
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        out["errors"]["endpoint"] = "invalid SUITE_LOCAL_LLM_OLLAMA_URL"
        out["latency"]["total_ms"] = _elapsed_ms(started)
        return out
    conn_cls = http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
    path = (parsed.path.rstrip("/") if parsed.path else "") + "/api/tags"
    conn: http.client.HTTPConnection | http.client.HTTPSConnection | None = None
    try:
        request_started = time.perf_counter()
        conn = conn_cls(parsed.netloc, timeout=3)
        conn.request("GET", path, headers={"Accept": "application/json", "User-Agent": "suite-local-read-api"})
        res = conn.getresponse()
        raw = res.read(512_000)
        out["latency"]["request_ms"] = _elapsed_ms(request_started)
        if res.status >= 400:
            out["errors"]["tags"] = f"HTTP {res.status}"
            out["latency"]["total_ms"] = _elapsed_ms(started)
            return out
        payload = json.loads(raw.decode("utf-8"))
        models_raw = payload.get("models") if isinstance(payload, dict) else []
        models: list[dict[str, Any]] = []
        for model in models_raw if isinstance(models_raw, list) else []:
            if not isinstance(model, dict):
                continue
            details = model.get("details") if isinstance(model.get("details"), dict) else {}
            name = str(model.get("name") or model.get("model") or "").strip()
            if not name:
                continue
            models.append(
                {
                    "name": name,
                    "family": details.get("family") or "",
                    "parameter_size": details.get("parameter_size") or "",
                    "quantization": details.get("quantization_level") or "",
                    "size_bytes": model.get("size") or 0,
                    "modified_at": model.get("modified_at") or "",
                }
            )
        installed = {str(model.get("name") or "") for model in models}
        out.update(
            {
                "reachable": True,
                "model_count": len(models),
                "models": models,
                "recommended_missing": [name for name in LOCAL_LLM_RECOMMENDED_MODELS if name not in installed],
            }
        )
    except Exception as exc:
        out["errors"]["tags"] = str(exc)[:180]
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
    out["latency"]["total_ms"] = _elapsed_ms(started)
    return out


def openrouter_config_post(body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    action = str(body.get("action") or "save").strip().lower()
    if action == "clear":
        try:
            OPENROUTER_SECRET_PATH.unlink()
        except FileNotFoundError:
            pass
        except OSError as exc:
            return 500, {"error": f"failed to clear OpenRouter key: {exc}"}
        return 200, openrouter_config_payload()
    key = str(body.get("api_key") or body.get("key") or "").strip()
    if not key:
        return 400, {"error": "missing api_key"}
    OPENROUTER_SECRET_PATH.parent.mkdir(parents=True, exist_ok=True)
    OPENROUTER_SECRET_PATH.write_text(json.dumps({"api_key": key}, indent=1) + "\n", encoding="utf-8")
    try:
        OPENROUTER_SECRET_PATH.chmod(0o600)
    except OSError:
        pass
    return 200, openrouter_config_payload()


def gemini_config_post(body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    action = str(body.get("action") or "save").strip().lower()
    if action == "clear":
        try:
            ann.GEMINI_SECRET_PATH.unlink()
        except FileNotFoundError:
            pass
        except OSError as exc:
            return 500, {"error": f"failed to clear Gemini key: {exc}"}
        return 200, ann.gemini_config_payload()
    if action == "verify":
        return 403, {"error": "policy_blocked", "detail": "Direct Gemini/Google verification is disabled for Suite; use OpenRouter."}
    return 403, {"error": "policy_blocked", "detail": "Direct Gemini/Google credentials are disabled for Suite; use OpenRouter."}


def _date_from_slug(value: str) -> str:
    text = _clean_text(value)
    if not text:
        return ""
    iso = _date_from_iso(text)
    if iso:
        return iso
    compact = re.search(r"(?<!\d)(20\d{2})[-_]?([01]\d)[-_]?([0-3]\d)(?!\d)", text)
    if compact:
        year, month, day = compact.groups()
        try:
            return date(int(year), int(month), int(day)).isoformat()
        except ValueError:
            return ""
    year = re.search(r"(?<!\d)(20\d{2})(?!\d)", text)
    return f"{year.group(1)}-01-01" if year else ""


def _meeting_recorded_at(meeting_id: str) -> str:
    # Meeting ids are created from the source recording name and carry the
    # recording date. Processing/import timestamps must not become event dates.
    return _date_from_slug(meeting_id)


def _date_from_public_text(value: str) -> str:
    text = _clean_text(value)
    if not text:
        return ""
    for fmt in ("%b %d, %Y", "%B %d, %Y"):
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            continue
    return _date_from_slug(text)


def _source_mtime_iso(path: Path) -> str:
    try:
        return datetime.fromtimestamp(path.stat().st_mtime, UTC).isoformat()
    except OSError:
        return datetime.now(UTC).isoformat()


def _status_id_from_url(value: str) -> str:
    match = re.search(r"/status/(\d+)", value or "")
    return match.group(1) if match else ""


def _export_state_from_flags(flags: list[str], public_ref: str) -> tuple[str, str]:
    clean_flags = [flag for flag in flags if flag and flag != "none"]
    if clean_flags:
        return ("review_needed", "Safety flags require review before public export: " + ", ".join(clean_flags[:6]))
    if public_ref:
        return ("already_exported", "Public asset metadata already exists in PratikR public data")
    return ("blocked", "No public asset reference")


def _cleanliness_flags_by_type() -> dict[str, dict[str, dict[str, Any]]]:
    payload = load_json(PRATIKR_PUBLIC_DATA_ROOT / "cleanliness-report.json", {})
    out: dict[str, dict[str, dict[str, Any]]] = {}
    if not isinstance(payload, dict):
        return out
    rows = payload.get("flaggedItems", [])
    if not isinstance(rows, list):
        return out
    for row in rows:
        if not isinstance(row, dict):
            continue
        data_type = _clean_text(row.get("dataType"))
        item_id = _clean_text(row.get("id"))
        if data_type and item_id:
            out.setdefault(data_type, {})[item_id] = row
    return out


def _parse_pratikr_articles() -> list[dict[str, str]]:
    try:
        text = PRATIKR_ARTICLES_PATH.read_text(encoding="utf-8")
    except OSError:
        return []
    match = re.search(r"export\s+const\s+ARTICLES\s*:\s*Article\[\]\s*=\s*\[(?P<body>.*?)\];", text, re.S)
    if not match:
        return []
    rows: list[dict[str, str]] = []
    for item_match in re.finditer(r"\{(?P<object>.*?)\}", match.group("body"), re.S):
        block = item_match.group("object")
        row: dict[str, str] = {}
        for field in ("topic", "title", "date", "url", "excerpt"):
            field_match = re.search(rf"{field}\s*:\s*\"(?P<value>(?:\\.|[^\"\\])*)\"", block, re.S)
            if not field_match:
                continue
            try:
                row[field] = json.loads(f"\"{field_match.group('value')}\"")
            except json.JSONDecodeError:
                row[field] = field_match.group("value")
        if row.get("title") and row.get("url"):
            rows.append(row)
    return rows


def _meeting_ledger_public_fields(row: dict[str, Any]) -> dict[str, Any]:
    allowed = {
        "meeting_id",
        "schema",
        "status",
        "reason",
        "archived_at_local",
        "deleted_at_utc",
        "requested_at_utc",
        "permanent_delete",
        "verified_absent",
        "source_size_bytes",
        "source_mtime_epoch",
        "source_path",
        "original_path",
        "archive_path",
        "manifest",
        "meeting_dir",
    }
    out = {key: value for key, value in row.items() if key in allowed and value not in (None, "")}
    validation = row.get("artifact_validation", {})
    if isinstance(validation, dict):
        out["artifact_validation"] = {
            key: validation.get(key)
            for key in (
                "missing_required_artifacts",
                "compressed_proxy_size_bytes",
                "audio_wav_size_bytes",
                "frame_count",
                "row_count",
                "selected_screenshots",
                "missing_screenshots",
                "validated_at_utc",
            )
            if validation.get(key) not in (None, "")
        }
    return out


def _switchboard_markdown_task_sections(path: Path) -> list[dict[str, Any]]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    sections: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    body: list[str] = []

    def flush() -> None:
        nonlocal current, body
        if not current:
            return
        cleaned_body: list[str] = []
        skip = False
        for line in body:
            stripped = line.strip()
            if stripped in {"- Brick Entries:", "- Scope Entries:", "- Runtime:"}:
                skip = True
                continue
            if skip and stripped.startswith("- ") and not stripped.startswith("- Tags:") and not stripped.startswith("- Summary:"):
                continue
            if skip and stripped and not stripped.startswith("- "):
                skip = False
            if not skip:
                cleaned_body.append(line)
        text = "\n".join(cleaned_body).strip()
        current["body"] = text
        current.setdefault("summary", _extract_markdown_field(cleaned_body, "Summary") or _plain_snippet(text, "", 180))
        current.setdefault("tags", [part.strip() for part in _extract_markdown_field(cleaned_body, "Tags").split(",") if part.strip()])
        sections.append(current)
        current = None
        body = []

    for line in lines:
        heading = re.match(r"^##\s+(?P<timestamp>[^|]+?)\s*\|\s*(?P<title>.+?)\s*$", line)
        if heading:
            flush()
            timestamp = heading.group("timestamp").strip()
            title = heading.group("title").strip()
            current = {
                "timestamp": timestamp,
                "title": title,
                "source_id": "tasks-completed:" + uuid.uuid5(uuid.NAMESPACE_URL, f"{path}:{timestamp}:{title}").hex,
            }
            body = []
            continue
        if current is not None:
            body.append(line)
    flush()
    return sections


def _extract_markdown_field(lines: list[str], field: str) -> str:
    prefix = f"- {field}:"
    for line in lines:
        stripped = line.strip()
        if stripped.startswith(prefix):
            return stripped[len(prefix):].strip()
    return ""


def _default_held_fields(root_key: str, lane_key: str) -> list[str]:
    if root_key == "palimpsest":
        return {
            "dated_timeline": ["raw_source_payloads", "raw_chat_messages", "raw_transcripts", "raw_tweet_text"],
            "project_tree": ["raw_project_files", "private_catalog_payloads"],
            "x_scraper": ["raw_tweet_text", "raw_json", "browser_session_data", "cookies", "screenshots"],
            "meeting_transcriber": ["raw_transcript_text", "raw_audio", "raw_video", "unreviewed_screenshots"],
            "lineage_privacy_health": ["secret_values", "raw_payloads"],
            "rag_sources": ["raw_chunks", "embeddings", "raw_chat_payloads"],
            "ai_chat_ingest": ["raw_messages", "raw_chat_payloads", "session_jsonl_payloads"],
            "newspaper": ["unannotated_items", "unrated_items", "raw_public_export"],
        }.get(lane_key, ["raw_payloads"])
    if root_key == "agent_ops":
        return {
            "canonical_editor": ["raw_source", "secret_values"],
            "talk_to_agent": ["content", "raw_proof_body"],
            "talk_to_chrome": ["content", "raw_proof_body", "browser_session_data"],
            "agent_timestamps": ["raw_source_body"],
        }.get(lane_key, ["raw_pratik_words", "archive_packet_bodies", "secret_values", "raw_payloads"])
    return []


def _lane_fit(root_key: str, lane_key: str) -> dict[str, str]:
    if root_key == "palimpsest":
        values = {
            "dated_timeline": ("ready", "ready", "metadata_only"),
            "project_tree": ("not_applicable", "metadata_only", "not_applicable"),
            "x_scraper": ("ready", "metadata_only", "held_until_redacted_adapter"),
            "meeting_transcriber": ("ready", "metadata_only", "held_until_transcript_policy"),
            "lineage_privacy_health": ("not_applicable", "status_section", "policy_metadata"),
            "rag_sources": ("not_applicable", "status_section", "source_readiness_only"),
            "ai_chat_ingest": ("ready", "usage_section", "held_until_annotation"),
            "newspaper": ("ready", "ready", "curated_view"),
        }
    else:
        values = {
            "agentops_md": ("metadata_dates_only", "status_section", "held"),
            "research_md": ("metadata_dates_only", "status_section", "held"),
            "mistakes_md": ("metadata_dates_only", "status_section", "held"),
            "insultbench_md": ("not_applicable", "status_section", "held"),
            "canonical_editor": ("ready", "status_section", "metadata_only"),
            "talk_to_agent": ("metadata_dates_only", "status_section", "held"),
            "talk_to_chrome": ("metadata_dates_only", "status_section", "held"),
            "agent_timestamps": ("ready", "status_section", "metadata_only"),
            "start_md": ("metadata_dates_only", "status_section", "held"),
        }
    calendar_fit, newspaper_fit, rag_fit = values.get(lane_key, ("not_applicable", "metadata_only", "held"))
    return {
        "calendar_fit": calendar_fit,
        "newspaper_fit": newspaper_fit,
        "rag_fit": rag_fit,
        "notes": "Derived private metadata projection; core lane state remains owned by suite-data-gate.json.",
    }


def _normalized_actions(actions: list[dict[str, Any]], lane_state: str) -> list[dict[str, str]]:
    normalized: list[dict[str, str]] = []
    for action in actions or []:
        state = str(action.get("state") or "hold")
        if lane_state != "live" and state == "live":
            state = "hold"
        normalized.append({"action_id": str(action.get("action_id") or "unknown"), "state": state})
    return normalized


def _lane_freshness(lane: dict[str, Any]) -> dict[str, Any]:
    files = lane.get("materialized_files", []) or []
    if not files:
        return freshness_for_path(GATE_PATH)
    freshness_values = [freshness_for_path(ROOT / _render_suite_template(str(relative))) for relative in files]
    first = dict(freshness_values[0])
    statuses = {item.get("status") for item in freshness_values}
    if "missing" in statuses:
        first["status"] = "missing"
    elif "stale" in statuses:
        first["status"] = "stale"
    else:
        first["status"] = "fresh"
    return first


def freshness_for_path(path: Path, cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    gate_cfg = cfg if cfg is not None else gate_source()
    stale_after = int((gate_cfg.get("freshness_policy", {}) or {}).get("stale_after_minutes") or 1440)
    if not path.exists():
        return {"status": "missing", "path": _relative(path), "exists": False}
    mtime = datetime.fromtimestamp(path.stat().st_mtime, UTC)
    age_minutes = max(0, int((datetime.now(UTC) - mtime).total_seconds() // 60))
    return {
        "status": "stale" if age_minutes > stale_after else "fresh",
        "path": _relative(path),
        "exists": True,
        "updated_at": mtime.isoformat(),
        "age_minutes": age_minutes,
        "stale_after_minutes": stale_after,
    }


def db_connect():
    ensure_database()
    if suite_db.is_postgres():
        conn = suite_db.connect_postgres()
        _prepare_runtime_tables(conn)
        return conn
    conn = sqlite3.connect(database_path(), timeout=30, factory=ClosingConnection)
    conn.execute("PRAGMA busy_timeout = 30000")
    conn.execute("PRAGMA journal_mode=WAL")  # readers (DBeaver) + writer coexist; no lock fights
    conn.row_factory = sqlite3.Row
    _prepare_runtime_tables(conn)
    return conn


def meta(conn: sqlite3.Connection) -> dict[str, Any]:
    values = {row["key"]: row["value"] for row in conn.execute("SELECT key,value FROM meta")}
    parsed = dict(values)
    for key in ("ports_json", "enabled_surfaces_json", "root_item_order_json", "root_labels_json", "storage_json"):
        if key in parsed:
            parsed[key.removesuffix("_json")] = json.loads(str(parsed[key]))
    return parsed


def payload_row(conn: sqlite3.Connection, name: str) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM payloads WHERE name = ?", (name,)).fetchone()
    if not row:
        return {"payload": {}, "freshness": {"status": "missing", "path": name, "exists": False}, "generated_at": ""}
    return {
        "payload": json.loads(row["payload_json"]),
        "freshness": json.loads(row["freshness_json"]),
        "generated_at": row["generated_at"],
    }


def lanes(conn: sqlite3.Connection, root_key: str | None = None) -> list[dict[str, Any]]:
    sql = "SELECT * FROM lanes"
    params: tuple[Any, ...] = ()
    if root_key:
        sql += " WHERE root_key = ?"
        params = (root_key,)
    sql += " ORDER BY CASE root_key WHEN 'switchboard' THEN 1 WHEN 'palimpsest' THEN 2 WHEN 'agent_ops' THEN 3 ELSE 4 END, rowid"
    return [_lane_from_row(row) for row in conn.execute(sql, params)]


def lane(conn: sqlite3.Connection, root_key: str, lane_key: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM lanes WHERE root_key = ? AND lane_key = ?", (root_key, lane_key)).fetchone()
    return _lane_from_row(row) if row else None


def _lane_from_row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "root_key": row["root_key"],
        "lane_key": row["lane_key"],
        "label": row["label"],
        "original_row": row["original_row"],
        "state": row["state"],
        "running": bool(row["running"]),
        "exposure_state": row["exposure_state"],
        "ui_visible": bool(row["ui_visible"]),
        "api_path": row["api_path"],
        "blocker": row["blocker"],
        "make_running_action": row["make_running_action"],
        "materialized_files": json.loads(row["materialized_files_json"]),
        "actions": json.loads(row["actions_json"]),
        "freshness": json.loads(row["freshness_json"]),
    }


def lane_summary(lane_rows: list[dict[str, Any]]) -> dict[str, Any]:
    summary: dict[str, dict[str, int]] = {}
    for item in lane_rows:
        bucket = summary.setdefault(item["root_key"], {"live": 0, "partial": 0, "hold": 0, "total": 0})
        bucket[item["state"]] += 1
        bucket["total"] += 1
    return summary


def root_summary(root_lanes: list[dict[str, Any]]) -> dict[str, int]:
    summary = {"live": 0, "partial": 0, "hold": 0, "total": 0}
    for item in root_lanes:
        summary[item["state"]] += 1
        summary["total"] += 1
    return summary


def aggregate_freshness(conn: sqlite3.Connection) -> dict[str, Any]:
    gate_payload = payload_row(conn, "suite_data_gate")
    if suite_db.is_postgres():
        database = {"status": "fresh", "path": "postgres://suite", "exists": True}
    else:
        db_path = database_path()
        database = {
            "status": "fresh" if db_path.exists() else "missing",
            "path": _relative(db_path),
            "exists": db_path.exists(),
        }
    gate_status = str(gate_payload["freshness"].get("status") or "missing")
    db_status = str(database.get("status") or "missing")
    return {
        "status": db_status,
        "product_status": db_status,
        "database_status": db_status,
        "gate_status": gate_status,
        "warning": "data_gate_stale_but_database_fresh" if db_status == "fresh" and gate_status != "fresh" else "",
        "data_gate": gate_payload["freshness"],
        "database": database,
    }


def active_storage_info() -> dict[str, str]:
    if suite_db.is_postgres():
        return {
            "engine": "postgres",
            "path": "postgres://suite",
            "path_template": "postgres://suite",
            "suite_version": DEFAULT_SUITE_VERSION,
        }
    return storage_info()


def postgres_node_meta(generated_at: str = "") -> dict[str, Any]:
    return {
        "node_type": NODE_TYPE,
        "node_id": node_id_value(),
        "privacy_default": PRIVACY_DEFAULT,
        "storage": active_storage_info(),
        "generated_at": generated_at,
    }


def node_payload() -> dict[str, Any]:
    with db_connect() as conn:
        m = meta(conn)
        gate_payload = payload_row(conn, "suite_data_gate")["payload"]
        all_lanes = lanes(conn)
        return {
            "schema_version": SCHEMA_VERSION,
            "node_type": m.get("node_type", NODE_TYPE),
            "node_id": m.get("node_id", node_id_value()),
            "mode": "read_api",
            "ports": m.get("ports", {}),
            "enabled_surfaces": m.get("enabled_surfaces", []),
            "privacy_default": m.get("privacy_default", PRIVACY_DEFAULT),
            "storage": active_storage_info(),
            "install_layout": agent_ops_file_status(ROOT),
            "root_items": gate_payload.get("root_items", {}),
            "generated_at": m.get("generated_at"),
            "freshness": aggregate_freshness(conn),
            "lane_summary": lane_summary(all_lanes),
        }


def health_payload() -> dict[str, Any]:
    with db_connect() as conn:
        m = meta(conn)
        return {
            "ok": True,
            "schema_version": SCHEMA_VERSION,
            "node_type": m.get("node_type", NODE_TYPE),
            "node_id": m.get("node_id", node_id_value()),
            "privacy_default": m.get("privacy_default", PRIVACY_DEFAULT),
            "storage": active_storage_info(),
            "install_layout": {
                "agent_ops_root_exists": (ROOT / "agent-ops").is_dir(),
                "documentation_root_exists": (ROOT / "documentation").is_dir(),
                "agent_ops_files_lazy": True,
            },
            "freshness": aggregate_freshness(conn),
        }


def lanes_payload() -> dict[str, Any]:
    with db_connect() as conn:
        m = meta(conn)
        all_lanes = lanes(conn)
        labels = m.get("root_labels", {})
        roots = []
        for root_key in m.get("root_item_order", []):
            root_lanes = [item for item in all_lanes if item["root_key"] == root_key]
            roots.append({"root_key": root_key, "label": labels.get(root_key, root_key), "lanes": root_lanes})
        return {
            "schema_version": LANE_SCHEMA_VERSION,
            "node_type": m.get("node_type", NODE_TYPE),
            "node_id": m.get("node_id", node_id_value()),
            "privacy_default": m.get("privacy_default", PRIVACY_DEFAULT),
            "storage": active_storage_info(),
            "roots": roots,
            "lane_summary": lane_summary(all_lanes),
            "freshness": aggregate_freshness(conn),
        }


def agent_ops_files_payload() -> dict[str, Any]:
    with db_connect() as conn:
        m = meta(conn)
        return {
            "schema_version": "suite-agent-ops-files-v1",
            "node_type": m.get("node_type", NODE_TYPE),
            "node_id": m.get("node_id", node_id_value()),
            "privacy_default": m.get("privacy_default", PRIVACY_DEFAULT),
            "install_layout": agent_ops_file_status(ROOT),
            "note": "Agent Ops content files are created on first canonical editor write.",
        }


def lanes_for_root_payload(root_key: str) -> tuple[int, dict[str, Any]]:
    with db_connect() as conn:
        m = meta(conn)
        if root_key not in m.get("root_item_order", []):
            return 404, {"error": "unknown root", "root_key": root_key}
        root_lanes = lanes(conn, root_key)
        return 200, {
            "schema_version": LANE_SCHEMA_VERSION,
            "root_key": root_key,
            "lanes": root_lanes,
            "summary": root_summary(root_lanes),
            "storage": active_storage_info(),
        }


def lane_payload(root_key: str, lane_key: str) -> tuple[int, dict[str, Any]]:
    with db_connect() as conn:
        m = meta(conn)
        item = lane(conn, root_key, lane_key)
        if not item:
            return 404, {"error": "unknown lane", "root_key": root_key, "lane_key": lane_key}
        return 200, {"schema_version": LANE_SCHEMA_VERSION, "lane": item, "storage": active_storage_info()}


def switchboard_companies_payload() -> dict[str, Any]:
    with db_connect() as conn:
        row = payload_row(conn, "project_tree")
        payload = row["payload"] or {"companies": [], "summary": {}, "task_activity": {}}
        return with_child_source_metadata(
            _with_node_meta(conn, payload, row),
            "switchboard project-tree source-detail read model",
            "Switchboard companies/projects are a source-detail read model; product task cards should use Palimpsest father task rows.",
            product_fallback="/api/switchboard/task-ledger",
        )


def bric_board_payload() -> dict[str, Any]:
    with db_connect() as conn:
        row = payload_row(conn, "bric_registry")
        payload = row["payload"] or {"summary": {}, "bricks": []}
        return _with_node_meta(conn, payload, row)


def switchboard_task_ledger_payload() -> dict[str, Any]:
    with db_connect() as conn:
        rows = [
            dict(row)
            for row in conn.execute(
                f"""
                SELECT {PALIMPSEST_API_COLUMNS}, i.body_preview, i.tags_json
                FROM palimpsest i
                WHERE i.kind = 'task'
                ORDER BY i.happened_at DESC, i.source_path, i.source_record_id
                """
            )
        ]
        source_counts = Counter(row["source_path"] for row in rows)
        unique_count = len({row["source_id"] for row in rows if row["source_id"]})
        return with_product_source_metadata({
            "schema_version": "switchboard-task-ledger-projection-v1",
            "mode": "read_only_lineage_projection",
            "row_count": len(rows),
            "unique_count": unique_count,
            "source_count": len(source_counts),
            "sources": [{"path": path, "rows": count} for path, count in sorted(source_counts.items())],
            "rows": [
                {
                    "item_id": row["item_id"],
                    "task_row_id": row["source_id"],
                    "task_id": row["source_id"],
                    "source_path": row["source_path"],
                    "source_index": 0,
                    "service_id": _str_item_tag(conn, row["item_id"], "service_id"),
                    "project_root": _str_item_tag(conn, row["item_id"], "project_root"),
                    "timestamp": row["happened_at"],
                    "title": row["item_title"],
                    "summary": row["item_summary"] or row.get("body_preview") or "",
                    "version": _str_item_tag(conn, row["item_id"], "version"),
                    "agent": _str_item_tag(conn, row["item_id"], "agent"),
                    "tool": _str_item_tag(conn, row["item_id"], "tool"),
                    "tags": _tag_values_from_json(row.get("tags_json"), {"tag"}),
                    "changed_paths": [],
                    "notes": [],
                    "runtime_services": [],
                    "dependencies": [],
                    "cross_dependencies": [],
                }
                for row in rows
            ],
        }, "switchboard task ledger father projection", source_detail="Switchboard task ledger rows are selected from Palimpsest father task rows.")


def canonical_stream_counts(conn: sqlite3.Connection) -> dict[str, int]:
    rows = conn.execute(
        """
        SELECT kind AS item_type, COUNT(*) AS count
        FROM palimpsest
        WHERE status = 'active'
        GROUP BY kind
        """
    ).fetchall()
    by_type = {str(row["item_type"]): int(row["count"] or 0) for row in rows}
    counts = {
        stream: by_type.get(str(config["kind"]), 0)
        for stream, config in PALIMPSEST_ACTIVITY_STREAMS.items()
    }
    counts["task"] = by_type.get("task", 0)
    return counts


def _stream_payloads(stream_counts: dict[str, int]) -> list[dict[str, Any]]:
    streams = [
        {
            "key": stream,
            "plain_name": str(config["plain_name"]),
            "count": int(stream_counts.get(stream, 0) or 0),
            "mode": str(config["mode"]),
        }
        for stream, config in PALIMPSEST_ACTIVITY_STREAMS.items()
        if config.get("sidebar")
    ]
    streams.append({"key": "code", "plain_name": "Suite code lines", "count": 0, "mode": "metric"})
    return streams


def _activity_kind_sql(kinds: tuple[str, ...] = PALIMPSEST_ACTIVITY_VISIBLE_KINDS) -> str:
    return "(" + ",".join("'" + kind.replace("'", "''") + "'" for kind in kinds) + ")"


def streams_payload() -> dict[str, Any]:
    with db_connect() as conn:
        stream_counts = canonical_stream_counts(conn)
        streams = _stream_payloads(stream_counts)
        streams[-1]["count"] = palimpsest_code_lines(conn)
        return {
            **_node_meta(conn, payload_row(conn, "source_refs")),
            "streams": streams,
            "freshness": {
                "meetings": payload_row(conn, "meetings")["freshness"],
                "source_refs": payload_row(conn, "source_refs")["freshness"],
                "twitter": freshness_for_path(TWIT_DB, gate_source()),
                "ai_chats": freshness_for_path(ASSISTANT_TIMELINE_RECORDS, gate_source()),
            },
        }


def palimpsest_fast_home_payload(params: dict[str, list[str]]) -> dict[str, Any]:
    if suite_db.is_postgres():
        return _palimpsest_fast_home_postgres_payload(params)
    limit = _int_param(params, "limit", 500)
    actions = action_status_payload().get("actions", [])
    with db_connect() as conn:
        m = meta(conn)
        stream_counts = canonical_stream_counts(conn)
        streams = _stream_payloads(stream_counts)
        streams[-1]["count"] = palimpsest_code_lines(conn)
        health = {
            "ok": True,
            "schema_version": SCHEMA_VERSION,
            "node_type": m.get("node_type", NODE_TYPE),
            "node_id": m.get("node_id", node_id_value()),
            "privacy_default": m.get("privacy_default", PRIVACY_DEFAULT),
            "storage": active_storage_info(),
            "install_layout": {
                "agent_ops_root_exists": (ROOT / "agent-ops").is_dir(),
                "documentation_root_exists": (ROOT / "documentation").is_dir(),
                "agent_ops_files_lazy": True,
            },
            "freshness": aggregate_freshness(conn),
        }
        activities = fast_home_activities(limit, conn)
        source_inventory = source_inventory_payload(conn)
    return {
        "schema_version": "suite-palimpsest-fast-home-v1",
        "health": health,
        "streams": streams,
        "activities": activities,
        "source_refs": [],
        "source_inventory": source_inventory,
        "actions": [fast_action_summary(action) for action in actions],
    }


def _palimpsest_fast_home_postgres_payload(params: dict[str, list[str]]) -> dict[str, Any]:
    limit = _int_param(params, "limit", 500)
    actions = action_status_payload().get("actions", [])
    with suite_db.connect_postgres() as conn:
        stream_counts = canonical_stream_counts(conn)
        streams = _stream_payloads(stream_counts)
        streams[-1]["count"] = palimpsest_code_lines(conn)
        gate_freshness = freshness_for_path(GATE_PATH)
        health = {
            "ok": True,
            "schema_version": SCHEMA_VERSION,
            "node_type": NODE_TYPE,
            "node_id": node_id_value(),
            "privacy_default": PRIVACY_DEFAULT,
            "storage": active_storage_info(),
            "install_layout": {
                "agent_ops_root_exists": (ROOT / "agent-ops").is_dir(),
                "documentation_root_exists": (ROOT / "documentation").is_dir(),
                "agent_ops_files_lazy": True,
            },
            "freshness": {
                "status": gate_freshness.get("status", "missing"),
                "data_gate": gate_freshness,
                "database": {"status": "fresh", "path": "postgres://suite", "exists": True},
            },
        }
        activities = fast_home_activities(limit, conn)
        source_inventory = source_inventory_payload(conn)
    return {
        "schema_version": "suite-palimpsest-fast-home-v1",
        "health": health,
        "streams": streams,
        "activities": activities,
        "source_refs": [],
        "source_inventory": source_inventory,
        "actions": [fast_action_summary(action) for action in actions],
    }


def source_inventory_payload(conn: sqlite3.Connection | None = None) -> list[dict[str, Any]]:
    assistant_sources = assistant_source_inventory_from_db(conn) if conn is not None else assistant_source_inventory()
    if conn is None:
        with db_connect() as owned_conn:
            stream_counts = canonical_stream_counts(owned_conn)
    else:
        stream_counts = canonical_stream_counts(conn)
    cards = [
        *assistant_sources,
        {
            "source": "Meeting Extractor",
            "stream": "meeting",
            "lane": "Finalised",
            "records": stream_counts.get("meeting", 0),
            "threads": 0,
            "messages": 0,
            "token_receipts": 0,
            "provider_tokens": 0,
            "models": 0,
            "summary": "Extracted meeting videos, transcripts, screenshots, and manifests.",
        },
        {
            "source": "X Scraper",
            "stream": "x",
            "lane": "Finalised",
            "records": stream_counts.get("x", 0),
            "threads": 0,
            "messages": 0,
            "token_receipts": 0,
            "provider_tokens": 0,
            "models": 0,
            "summary": "Collected posts and comment events.",
        },
        {
            "source": "Switchboard Sync",
            "stream": "switchboard",
            "lane": "To collect",
            "records": 0,
            "threads": 0,
            "messages": 0,
            "token_receipts": 0,
            "provider_tokens": 0,
            "models": 0,
            "summary": "Sync slot is visible; source inventory is not wired into Palimpsest yet.",
        },
    ]
    return cards


def assistant_source_inventory_from_db(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = []
    for item in conn.execute("SELECT tags_json FROM palimpsest WHERE kind = 'agent_session'"):
        tag_values: dict[str, str] = {}
        tags = _json_payload(item["tags_json"], [])
        if isinstance(tags, list):
            for tag in tags:
                if isinstance(tag, dict):
                    tag_values[str(tag.get("tag_key") or "")] = str(tag.get("tag_value") or "")
        rows.append(
            {
                "source_type": tag_values.get("source_type", ""),
                "record_kind": tag_values.get("record_kind", "") or "agent_session",
                "thread_key": tag_values.get("thread_key", ""),
                "message_count": _int_string(tag_values.get("message_count")),
                "input_messages": 0,
                "output_messages": 0,
                "token_count": _int_string(tag_values.get("token_count")),
                "input_token_count": 0,
                "output_token_count": 0,
                "tool_token_count": 0,
                "thinking_token_count": 0,
                "other_token_count": 0,
                "model": tag_values.get("model", ""),
            }
        )
    source_map = {
        "chatgpt_web_export": "ChatGPT web export",
        "claude_web_export": "Claude web export",
    }
    grouped: dict[str, list[dict[str, Any]]] = {source: [] for source in ("Codex local", "Claude local", "ChatGPT web export", "Claude web export")}
    for row in rows:
        source_type = str(row.get("source_type") or "")
        if source_type.startswith("codex"):
            source = "Codex local"
        elif source_type.startswith("claude_code") or source_type.startswith("claude_desktop"):
            source = "Claude local"
        else:
            source = source_map.get(source_type, "")
        if source:
            grouped[source].append(row)
    return assistant_inventory_cards(grouped)


def assistant_source_inventory() -> list[dict[str, Any]]:
    if not ASSISTANT_USAGE_LATEST.exists():
        return []
    try:
        stat = ASSISTANT_USAGE_LATEST.stat()
        stamp = (stat.st_mtime_ns, stat.st_size)
    except OSError:
        return []
    if ASSISTANT_SOURCE_INVENTORY_CACHE.get("stamp") == stamp:
        return list(ASSISTANT_SOURCE_INVENTORY_CACHE.get("cards") or [])
    try:
        payload = json.loads(ASSISTANT_USAGE_LATEST.read_text())
    except (OSError, json.JSONDecodeError):
        return []
    rows = payload.get("rows") or []
    order = ["Codex local", "Claude local", "ChatGPT web export", "Claude web export"]
    grouped: dict[str, list[dict[str, Any]]] = {source: [] for source in order}
    for row in rows:
        source = str(row.get("source") or "")
        if source in grouped:
            grouped[source].append(row)
    cards = assistant_inventory_cards(grouped)
    ASSISTANT_SOURCE_INVENTORY_CACHE["stamp"] = stamp
    ASSISTANT_SOURCE_INVENTORY_CACHE["cards"] = cards
    return list(cards)


def assistant_inventory_cards(grouped: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    order = ["Codex local", "Claude local", "ChatGPT web export", "Claude web export"]
    cards = []
    for source in order:
        source_rows = grouped.get(source, [])
        provider_tokens = sum(int(row.get("provider_total_tokens") or row.get("token_count") or 0) for row in source_rows)
        token_receipts = sum(1 for row in source_rows if row.get("record_kind") == "token_receipt" or int(row.get("provider_total_tokens") or row.get("token_count") or 0))
        messages = sum(int(row.get("message_count") or 0) for row in source_rows)
        input_messages = sum(int(row.get("input_messages") or 0) for row in source_rows)
        output_messages = sum(int(row.get("output_messages") or 0) for row in source_rows)
        models = {str(row.get("model") or "").strip() for row in source_rows if str(row.get("model") or "").strip()}
        threads = {str(row.get("thread_key") or "") for row in source_rows if row.get("thread_key")}
        record_kinds = Counter(str(row.get("record_kind") or "metadata") for row in source_rows)
        token_types = {
            "input_tokens": sum(int(row.get("input_tokens") or row.get("input_token_count") or 0) for row in source_rows),
            "output_tokens": sum(int(row.get("output_tokens") or row.get("output_token_count") or 0) for row in source_rows),
            "tool_tokens": sum(int(row.get("tool_tokens") or row.get("tool_token_count") or 0) for row in source_rows),
            "thinking_tokens": sum(int(row.get("reasoning_tokens") or row.get("thinking_token_count") or 0) for row in source_rows),
            "other_tokens": sum(int(row.get("other_token_count") or 0) for row in source_rows),
        }
        providers = Counter(str(row.get("internal_source_type") or row.get("source_type") or source) for row in source_rows)
        model_breakdown = assistant_model_breakdown(source_rows)
        quality_score, quality_label, limitations = assistant_source_quality(
            source=source,
            threads=len(threads),
            messages=messages,
            provider_tokens=provider_tokens,
            token_receipts=token_receipts,
            models=len(models),
        )
        lane = "Collected not annotated"
        if source == "Claude web export":
            summary = "Poorest assistant source: conversations and messages only; no model or token receipts in the export."
        elif source == "ChatGPT web export":
            summary = "Conversation history with message counts and model labels; no provider token receipts."
        elif source == "Codex local":
            summary = "Richest assistant source: local threads, message roles, models, and provider token receipts."
        else:
            summary = "Rich local assistant source: threads, message roles, models, and provider token receipts."
        cards.append(
            {
                "feature_root": "palimpsest",
                "feature_key": "ai_chat_ingest",
                "feature_label": "Palimpsest AI Chat Ingest",
                "feature_flow": ["ai_chat_ingest", "dated_timeline", "rag_sources"],
                "timeline_feature_key": "dated_timeline",
                "timeline_feature_label": "Palimpsest Timeline",
                "rag_feature_key": "rag_sources",
                "rag_feature_label": "Palimpsest RAG",
                "annotation_status": "collected_not_annotated",
                "source": source,
                "stream": "ai_chat",
                "lane": lane,
                "records": len(source_rows),
                "threads": len(threads),
                "thread_count": len(threads),
                "messages": messages,
                "turn_count": input_messages + output_messages,
                "roles": {"human": input_messages, "agent": output_messages},
                "human_turns": input_messages,
                "agent_turns": output_messages,
                "human_turn_count": input_messages,
                "agent_turn_count": output_messages,
                "input_messages": input_messages,
                "output_messages": output_messages,
                "token_receipts": token_receipts,
                "token_usage_record_count": token_receipts,
                "provider_tokens": provider_tokens,
                "provider_total_tokens": provider_tokens,
                "providers": dict(sorted(providers.items())),
                "token_types": token_types,
                "models": len(models),
                "model_count": len(models),
                "record_kinds": dict(sorted(record_kinds.items())),
                "model_breakdown": model_breakdown,
                "quality_score": quality_score,
                "quality_label": quality_label,
                "limitations": limitations,
                "summary": summary,
            }
        )
    return cards


def assistant_model_breakdown(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    buckets: dict[str, dict[str, Any]] = {}
    for row in rows:
        model = str(row.get("model") or "").strip() or "model not recorded"
        bucket = buckets.setdefault(
            model,
            {
                "model": model,
                "records": 0,
                "threads": set(),
                "messages": 0,
                "input_messages": 0,
                "output_messages": 0,
                "token_receipts": 0,
                "provider_tokens": 0,
            },
        )
        bucket["records"] += 1
        thread_key = str(row.get("thread_key") or "")
        if thread_key:
            bucket["threads"].add(thread_key)
        bucket["messages"] += int(row.get("message_count") or 0)
        bucket["input_messages"] += int(row.get("input_messages") or 0)
        bucket["output_messages"] += int(row.get("output_messages") or 0)
        if row.get("record_kind") == "token_receipt":
            bucket["token_receipts"] += 1
        bucket["provider_tokens"] += int(row.get("provider_total_tokens") or row.get("token_count") or 0)
    out = []
    for bucket in buckets.values():
        item = dict(bucket)
        item["threads"] = len(bucket["threads"])
        out.append(item)
    return sorted(out, key=lambda item: (int(item["provider_tokens"]), int(item["messages"]), int(item["records"])), reverse=True)


def assistant_source_quality(
    *,
    source: str,
    threads: int,
    messages: int,
    provider_tokens: int,
    token_receipts: int,
    models: int,
) -> tuple[int, str, list[str]]:
    score = 0
    limitations = []
    if threads:
        score += 20
    else:
        limitations.append("no thread ids")
    if messages:
        score += 20
    else:
        limitations.append("no message counts")
    if models:
        score += 20
    else:
        limitations.append("no model names")
    if provider_tokens and token_receipts:
        score += 40
    else:
        limitations.append("no provider token receipts")
    if source == "ChatGPT web export" and models and messages:
        score = max(score, 60)
    if score >= 90:
        label = "best"
    elif score >= 75:
        label = "good"
    elif score >= 55:
        label = "useful but incomplete"
    else:
        label = "poor"
    return score, label, limitations


def fast_action_summary(action: dict[str, Any]) -> dict[str, Any]:
    keys = (
        "action_id",
        "action_type",
        "status",
        "created_at",
        "updated_at",
        "age_seconds",
        "updated_seconds_ago",
        "display_name",
        "meeting_id",
        "output_video",
        "output_video_exists",
        "pull_stats",
        "progress",
        "result",
        "result_detail",
        "live_updated_at",
        "live_updated_seconds_ago",
    )
    return {key: action.get(key) for key in keys if key in action}


def fast_home_activities(limit: int, conn: sqlite3.Connection | None = None) -> list[dict[str, Any]]:
    limit = max(1, min(limit, 1000))
    if conn is None:
        with db_connect() as owned_conn:
            return fast_home_activities(limit, owned_conn)
    visible_kinds = _activity_kind_sql()
    rows = conn.execute(
        f"""
        SELECT
            palimpsest_id AS item_id,
            kind AS item_type,
            title AS item_title,
            summary AS item_summary,
            status AS item_status,
            source_system AS source_name,
            source_path,
            source_record_id AS source_id,
            happened_at,
            captured_at,
            body_preview,
            word_count,
            tags_json,
            links_json
        FROM palimpsest
        WHERE kind IN {visible_kinds}
          AND status = 'active'
        ORDER BY CASE WHEN happened_at = '' THEN 1 ELSE 0 END, happened_at DESC, palimpsest_id
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    return [_fast_activity_from_row(row) for row in rows]


def _fast_activity_from_row(row: sqlite3.Row) -> dict[str, Any]:
    item = dict(row)
    _root_key, _lane_key, stream, kind = _item_projection_keys(str(item["item_type"]))
    tag_values: dict[str, str] = {}
    tags: list[str] = []
    tag_payload = _json_payload(item.get("tags_json"), [])
    if isinstance(tag_payload, list):
        for tag in tag_payload:
            if not isinstance(tag, dict):
                continue
            key = str(tag.get("tag_key") or "")
            value = str(tag.get("tag_value") or "")
            if key:
                tag_values[key] = value
            if value:
                tags.append(value)
    links: dict[str, str] = {}
    link_payload = _json_payload(item.get("links_json"), [])
    if isinstance(link_payload, list):
        for link in link_payload:
            if isinstance(link, dict):
                links[str(link.get("link_kind") or "")] = str(link.get("target") or "")
    happened = str(item.get("happened_at") or "")
    activity = {
        "date": _local_day(happened) if happened else "",
        "stream": stream,
        "title": item["item_title"],
        "detail": item["item_summary"] or item.get("body_preview") or "",
        "status": item["item_status"],
        "source_ref": item["source_name"],
        "event_at": happened,
        "source_path": item["source_path"],
        "source_record_id": item["source_id"],
        "open_target": links.get("open_target") or links.get("source") or "",
        "external_url": links.get("external_url") or "",
        "collected_at": item.get("captured_at") or "",
        "tags": tags,
        "token_count": _int_string(tag_values.get("token_count")),
        "input_token_count": 0,
        "output_token_count": 0,
        "tool_token_count": 0,
        "thinking_token_count": 0,
        "other_token_count": 0,
        "word_count": int(item.get("word_count") or 0),
        "model": tag_values.get("model", ""),
        "message_count": _int_string(tag_values.get("message_count")),
        "is_archived": False,
        "token_source": "",
        "source_type": item["item_type"],
        "record_kind": kind,
        "role": "",
        "model_source": "",
        "thread_key": tag_values.get("thread_key", ""),
        "agent_kind": tag_values.get("agent_kind", "main") or "main",
        "agent_nickname": tag_values.get("agent_nickname", ""),
        "parent_thread_id": tag_values.get("parent_thread_id", ""),
        "input_messages": 0,
        "output_messages": 0,
    }
    activity.update(token_sanity_fields(activity))
    return activity


def _int_string(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _typed_child_daily_counts(conn: sqlite3.Connection, table: str, limit_days: int = 120) -> list[dict[str, Any]]:
    if table not in CHILD_TABLE_NAMES:
        return []
    table_sql = _quote_identifier(table)
    rows = conn.execute(
        f"""
        SELECT
          substr(COALESCE(NULLIF(event_at,''), NULLIF(happened_at,'')), 1, 10) AS day,
          row_type,
          source_lane_id,
          COUNT(*) AS rows,
          MAX(COALESCE(NULLIF(event_at,''), NULLIF(happened_at,''))) AS latest_at
        FROM {table_sql}
        WHERE COALESCE(NULLIF(event_at,''), NULLIF(happened_at,'')) <> ''
        GROUP BY 1,2,3
        ORDER BY day DESC, source_lane_id, row_type
        LIMIT ?
        """,
        (limit_days * 20,),
    ).fetchall()
    return [dict(row) for row in rows]


def _aichat_has_v2_rows(conn: sqlite3.Connection) -> bool:
    global _AICHAT_HAS_V2_CACHE
    now = time.monotonic()
    if _AICHAT_HAS_V2_CACHE and now - _AICHAT_HAS_V2_CACHE[0] < 60:
        return _AICHAT_HAS_V2_CACHE[1]
    try:
        row = conn.execute(
            "SELECT 1 AS n FROM aichats WHERE sync_status = 'assistant_usage_v2_synced' LIMIT 1"
        ).fetchone()
        result = bool(row and int(row["n"] or 0))
        _AICHAT_HAS_V2_CACHE = (now, result)
        return result
    except suite_db.db_errors():
        return False


def _aichat_v2_clause(conn: sqlite3.Connection) -> tuple[str, tuple[Any, ...]]:
    if _aichat_has_v2_rows(conn):
        return " AND sync_status = ? ", ("assistant_usage_v2_synced",)
    return "", ()


def _aichat_daily_scope_clause(conn: sqlite3.Connection, day_expr: str = "substr(event_at, 1, 10)") -> tuple[str, tuple[Any, ...]]:
    """Prefer v2 daily rows, but include newer canonical sync rows after v2 stops.

    The historical v2 filter prevented double counting when legacy/raw and v2
    rows coexist. Newer local pulls write normal `synced` rows, so a hard v2-only
    filter makes daily metadata stale while the actual activity rows are fresh.
    """
    global _AICHAT_DAILY_SCOPE_CACHE
    now = time.monotonic()
    if _AICHAT_DAILY_SCOPE_CACHE and now - _AICHAT_DAILY_SCOPE_CACHE[0] < 60:
        clause, values = _AICHAT_DAILY_SCOPE_CACHE[1], _AICHAT_DAILY_SCOPE_CACHE[2]
        return clause.replace("{day_expr}", day_expr), values
    if not _aichat_has_v2_rows(conn):
        _AICHAT_DAILY_SCOPE_CACHE = (now, "", ())
        return "", ()
    try:
        row = conn.execute(
            """
            SELECT MAX(substr(COALESCE(NULLIF(event_at,''), NULLIF(happened_at,'')), 1, 10)) AS day
            FROM aichats
            WHERE sync_status = 'assistant_usage_v2_synced'
              AND COALESCE(NULLIF(event_at,''), NULLIF(happened_at,'')) <> ''
            """
        ).fetchone()
        max_v2_day = str(row["day"] or "") if row else ""
    except suite_db.db_errors():
        max_v2_day = ""
    if not max_v2_day:
        clause, values = " AND sync_status = ? ", ("assistant_usage_v2_synced",)
    else:
        clause = " AND (sync_status = ? OR ({day_expr}) > ?) "
        values = ("assistant_usage_v2_synced", max_v2_day)
    _AICHAT_DAILY_SCOPE_CACHE = (now, clause, values)
    return clause.replace("{day_expr}", day_expr), values


def _aichat_daily_usage_from_db(conn: sqlite3.Connection, limit_days: int = 120) -> list[dict[str, Any]]:
    daily_clause, daily_values = _aichat_daily_scope_clause(conn)
    if suite_db.is_postgres() and limit_days < 1000:
        sample_rows = max(1000, min(50000, limit_days * 1000))
        result_rows = max(8, limit_days * 8)
        rows = conn.execute(
            f"""
            WITH recent AS (
              SELECT source_lane_id, row_type, event_at, total_tokens, input_tokens,
                     output_tokens, tool_tokens, reasoning_tokens, cached_input_tokens,
                     cache_creation_input_tokens, cache_read_input_tokens
              FROM aichats
              WHERE event_at <> ''
                AND row_type IN ('chat','message','token_receipt','tool_call','model_usage')
                {daily_clause}
              ORDER BY event_at DESC
              LIMIT ?
            )
            SELECT
              substr(event_at, 1, 10) AS day,
              source_lane_id,
              SUM(CASE WHEN row_type='message' THEN 1 ELSE 0 END) AS message_rows,
              SUM(CASE WHEN row_type='chat' THEN 1 ELSE 0 END) AS chat_rows,
              SUM(CASE WHEN row_type='tool_call' THEN 1 ELSE 0 END) AS tool_rows,
              SUM(CASE WHEN row_type='token_receipt' THEN 1 ELSE 0 END) AS token_receipts,
              SUM(CASE WHEN row_type='token_receipt' THEN COALESCE(total_tokens,0) ELSE 0 END) AS total_tokens,
              SUM(CASE WHEN row_type='token_receipt' THEN COALESCE(input_tokens,0) ELSE 0 END) AS input_tokens,
              SUM(CASE WHEN row_type='token_receipt' THEN COALESCE(output_tokens,0) ELSE 0 END) AS output_tokens,
              SUM(CASE WHEN row_type='token_receipt' THEN COALESCE(tool_tokens,0) ELSE 0 END) AS tool_tokens,
              SUM(CASE WHEN row_type='token_receipt' THEN COALESCE(reasoning_tokens,0) ELSE 0 END) AS thinking_tokens,
              SUM(CASE WHEN row_type='token_receipt' THEN COALESCE(cached_input_tokens,0) + COALESCE(cache_creation_input_tokens,0) + COALESCE(cache_read_input_tokens,0) ELSE 0 END) AS other_tokens,
              MAX(event_at) AS latest_at
            FROM recent
            GROUP BY 1,2
            ORDER BY day DESC, source_lane_id
            LIMIT ?
            """,
            (*daily_values, sample_rows, result_rows),
        ).fetchall()
        return [dict(row) for row in rows]
    day_expr = "substr(COALESCE(NULLIF(event_at,''), NULLIF(happened_at,'')), 1, 10)"
    daily_clause, daily_values = _aichat_daily_scope_clause(conn, day_expr=day_expr)
    rows = conn.execute(
        f"""
        SELECT
          {day_expr} AS day,
          source_lane_id,
          SUM(CASE WHEN row_type='message' THEN 1 ELSE 0 END) AS message_rows,
          SUM(CASE WHEN row_type='chat' THEN 1 ELSE 0 END) AS chat_rows,
          SUM(CASE WHEN row_type='tool_call' THEN 1 ELSE 0 END) AS tool_rows,
          SUM(CASE WHEN row_type='token_receipt' THEN 1 ELSE 0 END) AS token_receipts,
          SUM(CASE WHEN row_type='token_receipt' THEN COALESCE(total_tokens,0) ELSE 0 END) AS total_tokens,
          SUM(CASE WHEN row_type='token_receipt' THEN COALESCE(input_tokens,0) ELSE 0 END) AS input_tokens,
          SUM(CASE WHEN row_type='token_receipt' THEN COALESCE(output_tokens,0) ELSE 0 END) AS output_tokens,
          SUM(CASE WHEN row_type='token_receipt' THEN COALESCE(tool_tokens,0) ELSE 0 END) AS tool_tokens,
          SUM(CASE WHEN row_type='token_receipt' THEN COALESCE(reasoning_tokens,0) ELSE 0 END) AS thinking_tokens,
          SUM(CASE WHEN row_type='token_receipt' THEN COALESCE(cached_input_tokens,0) + COALESCE(cache_creation_input_tokens,0) + COALESCE(cache_read_input_tokens,0) ELSE 0 END) AS other_tokens,
          MAX(COALESCE(NULLIF(event_at,''), NULLIF(happened_at,''))) AS latest_at
        FROM aichats
        WHERE COALESCE(NULLIF(event_at,''), NULLIF(happened_at,'')) <> ''
          AND row_type IN ('chat','message','token_receipt','tool_call','model_usage')
          {daily_clause}
        GROUP BY 1,2
        ORDER BY day DESC, source_lane_id
        LIMIT ?
        """,
        (*daily_values, limit_days * 8),
    ).fetchall()
    return [dict(row) for row in rows]


def _ai_chat_father_compact_stats(conn: sqlite3.Connection) -> dict[str, Any]:
    """First-paint AI stats from Palimpsest father rows only.

    Detailed token receipts remain available as an explicitly labeled aichats
    source-detail view. The compact product surface must not scan the child
    table or claim child-derived values are father-only.
    """
    rows = conn.execute(
        """
        SELECT happened_at, metadata_json
        FROM palimpsest
        WHERE kind='agent_session'
          AND status='active'
        """
    ).fetchall()
    messages = 0
    provider_tokens = 0
    token_receipts = 0
    models: set[str] = set()
    latest_day = ""
    for raw in rows:
        row = dict(raw)
        happened_at = str(row.get("happened_at") or "")
        if happened_at:
            latest_day = max(latest_day, happened_at[:10])
        metadata = _json_payload(row.get("metadata_json"), {})
        if not isinstance(metadata, dict):
            continue
        ai_meta = metadata.get("ai_chat") if isinstance(metadata.get("ai_chat"), dict) else {}
        token_totals = ai_meta.get("token_totals") if isinstance(ai_meta.get("token_totals"), dict) else {}
        messages += int(metadata.get("message_count") or ai_meta.get("message_count") or 0)
        provider_tokens += int(
            metadata.get("provider_total_tokens")
            or metadata.get("token_count")
            or token_totals.get("provider_total_tokens")
            or 0
        )
        if token_totals or metadata.get("token_count") or metadata.get("provider_total_tokens"):
            token_receipts += 1
        model = str(metadata.get("model") or ai_meta.get("model") or "").strip()
        if model:
            models.add(model)
    return {
        "rows": len(rows),
        "messages": messages,
        "provider_tokens": provider_tokens,
        "token_receipts": token_receipts,
        "tool_calls": 0,
        "model_usage": len(models),
        "source_sessions": len(rows),
        "latest_day": latest_day,
        "row_types": {"agent_session": len(rows)},
        "source": "palimpsest father metadata",
    }


def _aichat_activities_from_db(conn: sqlite3.Connection, params: dict[str, list[str]], limit: int) -> list[dict[str, Any]]:
    event_expr = "COALESCE(NULLIF(event_at,''), NULLIF(happened_at,''), NULLIF(created_at,''))"
    range_expr = "event_at"
    filters = [
        "row_type IN ('chat','message','tool_call','token_receipt','model_usage')",
        "event_at <> ''",
    ]
    values: list[Any] = []
    exact = _date_param(params, "date")
    start = _date_param(params, "from")
    end = _date_param(params, "to")
    month_day = (params.get("month_day") or [""])[0]
    year = _int_param(params, "year", 0) if "year" in params else 0
    month = _int_param(params, "month", 0) if "month" in params else 0
    if exact:
        start_utc, end_utc = _utc_range_for_local_day(exact)
        filters.append(f"{range_expr} >= ? AND {range_expr} < ?")
        values.extend([start_utc, end_utc])
    if month_day:
        prev_month_day = _previous_month_day(month_day)
        if prev_month_day:
            filters.append(f"(substr({event_expr}, 6, 5) = ? OR substr({event_expr}, 6, 5) = ?)")
            values.extend([month_day, prev_month_day])
        else:
            filters.append(f"substr({event_expr}, 6, 5) = ?")
            values.append(month_day)
    if year and month:
        start_utc, end_utc = _utc_range_for_local_month(year, month)
        filters.append(f"{range_expr} >= ? AND {range_expr} < ?")
        values.extend([start_utc, end_utc])
    elif year:
        start_utc, end_utc = _utc_range_for_local_year(year)
        filters.append(f"{range_expr} >= ? AND {range_expr} < ?")
        values.extend([start_utc, end_utc])
    elif month:
        filters.append(f"substr({event_expr}, 6, 2) = ?")
        values.append(f"{month:02d}")
    if start:
        start_utc, _ = _utc_range_for_local_day(start)
        filters.append(f"{range_expr} >= ?")
        values.append(start_utc)
    if end:
        _, end_utc = _utc_range_for_local_day(end)
        filters.append(f"{range_expr} < ?")
        values.append(end_utc)
    if suite_db.is_postgres():
        sample = min(50000, max(2000, limit * 300))
        group_limit = max(limit * 4, limit)
        thread_expr = """
            CASE
              WHEN row_type = 'chat'
                   AND source_lane_id IN ('chatgpt_web','claude_web')
                   AND COALESCE(NULLIF(source_record_id,''), '') <> ''
                THEN source_record_id
              ELSE COALESCE(
                NULLIF(source_chat_id,''),
                NULLIF(aichat_chat_id,''),
                NULLIF(source_thread_id,''),
                NULLIF(source_conversation_id,''),
                NULLIF(source_session_id,''),
                NULLIF(palimpsest_id,''),
                NULLIF(source_record_id,'')
              )
            END
        """
        rows = conn.execute(
            f"""
            WITH recent_raw AS (
              SELECT
                {thread_expr} AS thread_key,
                aichat_id, palimpsest_id, title, source_lane_id, source_provider,
                source_record_id, source_path, event_at, happened_at, captured_at,
                created_at, role, model, row_type, input_tokens, output_tokens,
                tool_tokens, reasoning_tokens, cached_input_tokens,
                cache_creation_input_tokens, cache_read_input_tokens, total_tokens
              FROM aichats
              WHERE {' AND '.join(filters)}
              ORDER BY event_at DESC, source_row_number DESC, aichat_id
              LIMIT ?
            ),
            recent AS (
              SELECT * FROM recent_raw WHERE COALESCE(thread_key, '') <> ''
            )
            SELECT
              thread_key,
              MAX(event_at) AS latest_at,
              MAX(happened_at) AS happened_at,
              MAX(created_at) AS created_at,
              MAX(captured_at) AS collected_at,
              MAX(NULLIF(source_lane_id,'')) AS source_lane_id,
              MAX(NULLIF(source_provider,'')) AS source_provider,
              MAX(NULLIF(source_path,'')) AS source_path,
              MAX(NULLIF(title,'')) AS title,
              MAX(NULLIF(model,'')) AS model,
              COUNT(*) AS rows_seen,
              SUM(CASE WHEN row_type='message' THEN 1 ELSE 0 END) AS message_count,
              SUM(CASE WHEN row_type='message' AND lower(COALESCE(role,''))='user' THEN 1 ELSE 0 END) AS input_messages,
              SUM(CASE WHEN row_type='message' AND lower(COALESCE(role,''))='assistant' THEN 1 ELSE 0 END) AS output_messages,
              SUM(CASE WHEN row_type='model_usage' THEN COALESCE(total_tokens,0) ELSE 0 END) AS token_count,
              SUM(CASE WHEN row_type='model_usage' THEN COALESCE(input_tokens,0) ELSE 0 END) AS input_token_count,
              SUM(CASE WHEN row_type='model_usage' THEN COALESCE(output_tokens,0) ELSE 0 END) AS output_token_count,
              SUM(CASE WHEN row_type='model_usage' THEN COALESCE(tool_tokens,0) ELSE 0 END) AS tool_token_count,
              SUM(CASE WHEN row_type='model_usage' THEN COALESCE(reasoning_tokens,0) ELSE 0 END) AS thinking_token_count,
              SUM(CASE WHEN row_type='model_usage' THEN COALESCE(cached_input_tokens,0) + COALESCE(cache_creation_input_tokens,0) + COALESCE(cache_read_input_tokens,0) ELSE 0 END) AS other_token_count,
              COUNT(DISTINCT NULLIF(model,'')) AS model_count
            FROM recent
            GROUP BY thread_key
            ORDER BY latest_at DESC
            LIMIT ?
            """,
            (*values, sample, group_limit),
        ).fetchall()
        activities = []
        for row in rows:
            latest_at = str(row["latest_at"] or row["happened_at"] or row["created_at"] or "")
            local_group_date = _local_day(latest_at) or latest_at[:10]
            if exact and local_group_date != exact.isoformat():
                continue
            if month_day and local_group_date[5:10] != month_day:
                continue
            if year and local_group_date[:4] != f"{year:04d}":
                continue
            if month and local_group_date[5:7] != f"{month:02d}":
                continue
            if start and local_group_date < start.isoformat():
                continue
            if end and local_group_date > end.isoformat():
                continue
            source_lane = str(row["source_lane_id"] or "")
            title = _aichat_snippet(row["title"] or "", 120)
            if _aichat_generic_title(title) or _aichat_context_noise(title):
                title = f"{source_lane or row['source_provider'] or 'AI chat'} private conversation"
            message_count = int(row["message_count"] or 0)
            rows_seen = int(row["rows_seen"] or 0)
            model_count = int(row["model_count"] or 0)
            activity = {
                "date": local_group_date,
                "event_at": latest_at,
                "stream": "ai_chat",
                "title": title,
                "detail": f"{rows_seen} aichats rows · {model_count} model{'' if model_count == 1 else 's'}",
                "status": " · ".join(part for part in (f"{message_count} messages", source_lane) if part),
                "source_ref": "ai_chat",
                "source_type": str(row["source_provider"] or source_lane or "ai_chat"),
                "source_path": str(row["source_path"] or ""),
                "source_record_id": str(row["thread_key"] or ""),
                "open_target": "",
                "external_url": "",
                "collected_at": str(row["collected_at"] or ""),
                "tags": [],
                "token_count": int(row["token_count"] or 0),
                "input_token_count": int(row["input_token_count"] or 0),
                "output_token_count": int(row["output_token_count"] or 0),
                "tool_token_count": int(row["tool_token_count"] or 0),
                "thinking_token_count": int(row["thinking_token_count"] or 0),
                "other_token_count": int(row["other_token_count"] or 0),
                "word_count": 0,
                "model": str(row["model"] or ""),
                "message_count": message_count,
                "is_archived": False,
                "token_source": "model_usage",
                "source_lane_id": source_lane,
                "record_kind": "thread",
                "role": "",
                "model_source": "",
                "thread_key": str(row["thread_key"] or ""),
                "agent_kind": "main",
                "agent_nickname": "",
                "parent_thread_id": "",
                "input_messages": int(row["input_messages"] or 0),
                "output_messages": int(row["output_messages"] or 0),
            }
            activity.update(token_sanity_fields(activity))
            activities.append(activity)
            if len(activities) >= limit:
                break
        return activities
    sample = min(50000, max(5000, limit * 200))
    values.append(sample)
    rows = conn.execute(
        f"""
        SELECT aichat_id, palimpsest_id, title, source_lane_id, source_provider,
               source_record_id, source_event_id, source_path, event_at, happened_at,
               captured_at, created_at, role, model, row_type, aichat_chat_id,
               source_chat_id, source_conversation_id, source_session_id, source_thread_id,
               content_text, conversation_text,
               input_tokens, output_tokens, tool_tokens, reasoning_tokens, cached_input_tokens,
               cache_creation_input_tokens, cache_read_input_tokens, total_tokens, metadata_json
        FROM aichats
        WHERE {' AND '.join(filters)}
        ORDER BY event_at DESC, source_row_number DESC, aichat_id
        LIMIT ?
        """,
        values,
    ).fetchall()
    groups: dict[str, dict[str, Any]] = {}
    for row in rows:
        item = dict(row)
        thread_key = _aichat_thread_key(item)
        if not thread_key:
            continue
        event_at = str(row["event_at"] or row["happened_at"] or row["created_at"] or "")
        local_date = _local_day(event_at) or event_at[:10]
        row_type = str(row["row_type"] or "")
        role = str(row["role"] or "").lower()
        model = str(row["model"] or "")
        group = groups.setdefault(
            thread_key,
            {
                "date": local_date,
                "event_at": event_at,
                "stream": "ai_chat",
                "title": _aichat_title_candidate(item) or f"{row['source_lane_id'] or 'AI chat'} private conversation",
                "detail": "private assistant thread",
                "status": "",
                "source_ref": "ai_chat",
                "source_type": str(row["source_provider"] or row["source_lane_id"] or "ai_chat"),
                "source_path": str(row["source_path"] or ""),
                "source_record_id": thread_key,
                "open_target": "",
                "external_url": "",
                "collected_at": str(row["captured_at"] or ""),
                "tags": [],
                "token_count": 0,
                "input_token_count": 0,
                "output_token_count": 0,
                "tool_token_count": 0,
                "thinking_token_count": 0,
                "other_token_count": 0,
                "word_count": 0,
                "model": "",
                "message_count": 0,
                "is_archived": False,
                "token_source": "model_usage",
                "source_lane_id": str(row["source_lane_id"] or ""),
                "record_kind": "thread",
                "role": "",
                "model_source": "",
                "thread_key": thread_key,
                "agent_kind": "main",
                "agent_nickname": "",
                "parent_thread_id": "",
                "input_messages": 0,
                "output_messages": 0,
                "_models": set(),
                "_text_rows": 0,
                "_rows": 0,
                "_user_title_seen": False,
            },
        )
        group["_rows"] += 1
        if event_at > str(group.get("event_at") or ""):
            group["date"] = local_date
            group["event_at"] = event_at
        if row["captured_at"] and str(row["captured_at"]) > str(group.get("collected_at") or ""):
            group["collected_at"] = str(row["captured_at"])
        if row_type == "message":
            group["message_count"] += 1
            if role == "user":
                group["input_messages"] += 1
            elif role == "assistant":
                group["output_messages"] += 1
        text = str(row["content_text"] or row["conversation_text"] or "").strip()
        if text:
            group["_text_rows"] += 1
            group["word_count"] += len(text.split())
        candidate = _aichat_title_candidate(item)
        if candidate and not _aichat_context_noise(candidate):
            if _aichat_generic_title(str(group.get("title") or "")):
                group["title"] = candidate
            elif role == "user" and not group.get("_user_title_seen"):
                group["title"] = candidate
                group["_user_title_seen"] = True
        if model:
            group["_models"].add(model)
            if not group.get("model"):
                group["model"] = model
        if row_type == "model_usage":
            group["token_count"] += int(row["total_tokens"] or 0)
            group["input_token_count"] += int(row["input_tokens"] or 0)
            group["output_token_count"] += int(row["output_tokens"] or 0)
            group["tool_token_count"] += int(row["tool_tokens"] or 0)
            group["thinking_token_count"] += int(row["reasoning_tokens"] or 0)
            group["other_token_count"] += int(row["cached_input_tokens"] or 0) + int(row["cache_creation_input_tokens"] or 0) + int(row["cache_read_input_tokens"] or 0)
    activities = []
    for group in groups.values():
        if int(group.get("message_count") or 0) <= 0:
            continue
        local_group_date = str(group.get("date") or "")
        if exact and local_group_date != exact.isoformat():
            continue
        if month_day and local_group_date[5:10] != month_day:
            continue
        if year and local_group_date[:4] != f"{year:04d}":
            continue
        if month and local_group_date[5:7] != f"{month:02d}":
            continue
        if start and local_group_date < start.isoformat():
            continue
        if end and local_group_date > end.isoformat():
            continue
        models = sorted(group.pop("_models", set()))
        text_rows = int(group.pop("_text_rows", 0) or 0)
        rows_seen = int(group.pop("_rows", 0) or 0)
        group.pop("_user_title_seen", None)
        if (
            text_rows <= 0
            or _aichat_generic_title(str(group.get("title") or ""))
            or _aichat_context_noise(str(group.get("title") or ""))
        ):
            source_preview = _aichat_source_preview(str(group.get("thread_key") or ""), str(group.get("source_lane_id") or ""))
            if source_preview:
                group["title"] = source_preview
        group["status"] = " · ".join(
            part
            for part in (
                f"{int(group.get('message_count') or 0)} messages",
                f"{text_rows} readable" if text_rows else "metadata only",
                group.get("source_lane_id") or "",
            )
            if part
        )
        group["detail"] = f"{rows_seen} aichats rows · {len(models)} model{'' if len(models) == 1 else 's'}"
        if len(models) == 1:
            group["model"] = models[0]
        group.update(token_sanity_fields(group))
        activities.append(group)
    activities.sort(key=lambda item: str(item.get("event_at") or ""), reverse=True)
    return activities[:limit]


def _period_label(params: dict[str, list[str]]) -> str:
    if (params.get("date") or [""])[0]:
        return (params.get("date") or [""])[0]
    if (params.get("year") or [""])[0] and (params.get("month") or [""])[0]:
        return f"{int((params.get('year') or ['0'])[0]):04d}-{int((params.get('month') or ['0'])[0]):02d}"
    if (params.get("year") or [""])[0]:
        return f"{int((params.get('year') or ['0'])[0]):04d}"
    if (params.get("from") or [""])[0] or (params.get("to") or [""])[0]:
        return f"{(params.get('from') or ['start'])[0] or 'start'}..{(params.get('to') or ['end'])[0] or 'end'}"
    return "all"


def activities_payload(params: dict[str, list[str]]) -> dict[str, Any]:
    if suite_db.is_postgres():
        return _activities_payload_postgres(params)
    detail = _truthy_param(params, "detail", "full")
    limit_info = _bounded_limit(
        params,
        default=ACTIVITY_QUERY_LIMIT_DEFAULT,
        max_limit=ACTIVITY_QUERY_LIMIT_MAX,
        detail_max_limit=ACTIVITY_QUERY_DETAIL_LIMIT_MAX,
        detail=detail,
    )
    limit = int(limit_info["limit"])
    with db_connect() as conn:
        activities = all_palimpsest_activities(conn)
        start = _date_param(params, "from")
        end = _date_param(params, "to")
        exact = _date_param(params, "date")
        month_day = (params.get("month_day") or [""])[0]
        year = _int_param(params, "year", 0) if "year" in params else 0
        month = _int_param(params, "month", 0) if "month" in params else 0
        stream = (params.get("stream") or [""])[0]
        if stream:
            activities = [item for item in activities if item.get("stream") == stream]
        if exact:
            activities = [item for item in activities if _activity_row_date(item) == exact]
        if month_day:
            activities = [item for item in activities if str(item.get("date") or "")[5:] == month_day]
        if year:
            activities = [item for item in activities if (day := _activity_row_date(item)) and day.year == year]
        if month:
            activities = [item for item in activities if (day := _activity_row_date(item)) and day.month == month]
        if start:
            activities = [item for item in activities if (day := _activity_row_date(item)) and day >= start]
        if end:
            activities = [item for item in activities if (day := _activity_row_date(item)) and day <= end]
        has_more = len(activities) > limit
        activities = activities[-limit:]
        row = payload_row(conn, "meetings")
        return with_product_source_metadata({
            **_node_meta(conn, row),
            "activities": activities,
            "source_counts": Counter(item["stream"] for item in activities),
            "stream_summary": stream_summary(activities),
            "token_summary": token_summary(activities),
            "freshness": row["freshness"],
            "requested_limit": limit_info["requested_limit"],
            "limit": limit,
            "max_limit": limit_info["max_limit"],
            "normal_max_limit": limit_info["normal_max_limit"],
            "detail_max_limit": limit_info["detail_max_limit"],
            "cap_applied": limit_info["cap_applied"],
            "has_more": has_more,
            "detail": detail,
        }, "palimpsest father activities", source_detail="SQLite fallback activities read from Palimpsest father projection.")


def _activities_payload_postgres(params: dict[str, list[str]]) -> dict[str, Any]:
    start = _date_param(params, "from")
    end = _date_param(params, "to")
    exact = _date_param(params, "date")
    month_day = (params.get("month_day") or [""])[0]
    year = _int_param(params, "year", 0) if "year" in params else 0
    month = _int_param(params, "month", 0) if "month" in params else 0
    detail = _truthy_param(params, "detail", "full")
    limit_info = _bounded_limit(
        params,
        default=ACTIVITY_QUERY_LIMIT_DEFAULT,
        max_limit=ACTIVITY_QUERY_LIMIT_MAX,
        detail_max_limit=ACTIVITY_QUERY_DETAIL_LIMIT_MAX,
        detail=detail,
    )
    limit = int(limit_info["limit"])
    query_limit = limit + 1
    stream = (params.get("stream") or [""])[0]
    child_detail = str(
        (params.get("source") or params.get("detail") or params.get("child_detail") or [""])[0]
    ).lower() in {"child", "internal", "source-detail", "source_detail", "1", "true", "yes"}
    if stream == "ai_chat" and child_detail:
        with suite_db.connect_postgres() as conn:
            fetched_activities = _aichat_activities_from_db(conn, params, query_limit)
            activities = fetched_activities[:limit]
            db_daily = _aichat_daily_usage_from_db(conn, limit_days=max(7, min(120, limit)))
        freshness = freshness_for_path(GATE_PATH)
        fallback_used = not bool(activities)
        has_more = len(fetched_activities) > limit
        return with_child_source_metadata({
            **postgres_node_meta(),
            "activities": activities,
            "source_counts": Counter(item["stream"] for item in activities),
            "stream_summary": stream_summary(activities),
            "token_summary": token_summary(activities),
            "freshness": freshness,
            "db_daily_usage": db_daily,
            "db_latest_day": max((str(row.get("day") or "") for row in db_daily), default=""),
            "fallback_used": fallback_used,
            "fallback_reason": "no DB-backed aichat message rows matched params" if fallback_used else "",
            "requested_limit": limit_info["requested_limit"],
            "limit": limit,
            "max_limit": limit_info["max_limit"],
            "normal_max_limit": limit_info["normal_max_limit"],
            "detail_max_limit": limit_info["detail_max_limit"],
            "cap_applied": limit_info["cap_applied"],
            "has_more": has_more,
            "detail": detail,
        }, "assistant chat child activity detail", AICHAT_SOURCE_EXCEPTION)
    stream_kinds = {
        stream: str(config["kind"]) for stream, config in PALIMPSEST_ACTIVITY_STREAMS.items()
    }
    visible_kinds = _activity_kind_sql()
    filters = [f"kind IN {visible_kinds}", "status = 'active'"]
    values: list[Any] = []
    if stream in stream_kinds:
        filters.append("kind = ?")
        values.append(stream_kinds[stream])
    if exact:
        start_utc, end_utc = _utc_range_for_local_day(exact)
        filters.append("happened_at >= ? AND happened_at < ?")
        values.extend([start_utc, end_utc])
    if month_day:
        prev_month_day = _previous_month_day(month_day)
        if prev_month_day:
            filters.append("(substr(happened_at, 6, 5) = ? OR substr(happened_at, 6, 5) = ?)")
            values.extend([month_day, prev_month_day])
        else:
            filters.append("substr(happened_at, 6, 5) = ?")
            values.append(month_day)
    if year and month:
        start_utc, end_utc = _utc_range_for_local_month(year, month)
        filters.append("happened_at >= ? AND happened_at < ?")
        values.extend([start_utc, end_utc])
    elif year:
        start_utc, end_utc = _utc_range_for_local_year(year)
        filters.append("happened_at >= ? AND happened_at < ?")
        values.extend([start_utc, end_utc])
    elif month:
        filters.append("substr(happened_at, 6, 2) = ?")
        values.append(f"{month:02d}")
    if start:
        start_utc, _ = _utc_range_for_local_day(start)
        filters.append("happened_at >= ?")
        values.append(start_utc)
    if end:
        _, end_utc = _utc_range_for_local_day(end)
        filters.append("happened_at < ?")
        values.append(end_utc)
    values.append(query_limit)
    with suite_db.connect_postgres() as conn:
        rows = conn.execute(
            f"""
            SELECT
                palimpsest_id AS item_id,
                kind AS item_type,
                title AS item_title,
                summary AS item_summary,
                status AS item_status,
                source_system AS source_name,
                source_path,
                source_record_id AS source_id,
                happened_at,
                captured_at,
                body_preview,
                word_count,
                tags_json,
                links_json
            FROM palimpsest
            WHERE {' AND '.join(filters)}
            ORDER BY CASE WHEN happened_at = '' THEN 1 ELSE 0 END, happened_at DESC, palimpsest_id
            LIMIT ?
            """,
            values,
        ).fetchall()
    has_more = len(rows) > limit
    activities = [_fast_activity_from_row(row) for row in rows[:limit]]
    if exact:
        activities = [item for item in activities if str(item.get("date") or "") == exact.isoformat()]
    if month_day:
        activities = [item for item in activities if str(item.get("date") or "")[5:10] == month_day]
    if year:
        activities = [item for item in activities if str(item.get("date") or "")[:4] == f"{year:04d}"]
    if month:
        activities = [item for item in activities if str(item.get("date") or "")[5:7] == f"{month:02d}"]
    if start:
        activities = [item for item in activities if str(item.get("date") or "") >= start.isoformat()]
    if end:
        activities = [item for item in activities if str(item.get("date") or "") <= end.isoformat()]
    freshness = freshness_for_path(GATE_PATH)
    return with_product_source_metadata({
        **postgres_node_meta(),
        "activities": activities,
        "source_counts": Counter(item["stream"] for item in activities),
        "stream_summary": stream_summary(activities),
        "token_summary": token_summary(activities),
        "freshness": freshness,
        "requested_limit": limit_info["requested_limit"],
        "limit": limit,
        "max_limit": limit_info["max_limit"],
        "normal_max_limit": limit_info["normal_max_limit"],
        "detail_max_limit": limit_info["detail_max_limit"],
        "cap_applied": limit_info["cap_applied"],
        "has_more": has_more,
        "detail": detail,
    }, "palimpsest father activities", source_detail="Normal activity cards are projected from Palimpsest father rows.")


def _activity_row_date(item: dict[str, Any]) -> date | None:
    try:
        value = str(item.get("date") or "")
        return date.fromisoformat(value) if value else None
    except ValueError:
        return None


def activity_index_payload(params: dict[str, list[str]] | None = None) -> dict[str, Any]:
    started = time.perf_counter()
    params = params or {}
    detail = str((params.get("detail") or [""])[0]).lower() in {"1", "true", "yes", "full"}
    with db_connect() as conn:
        if detail:
            activities = all_palimpsest_activities(conn)
            dates = sorted({item["date"] for item in activities if item.get("date")})
            months = sorted({item["date"][:7] for item in activities if item.get("date")})
            years = sorted({int(item["date"][:4]) for item in activities if item.get("date") and item["date"][:4].isdigit()})
            source_counts = Counter(item["stream"] for item in activities)
            count = len(activities)
        else:
            visible_kinds = _activity_kind_sql()
            row = conn.execute(
                f"""
                SELECT COUNT(*) AS c,
                       MIN(substr(happened_at,1,10)) AS min_date,
                       MAX(substr(happened_at,1,10)) AS max_date
                FROM palimpsest
                WHERE kind IN {visible_kinds}
                  AND status='active'
                  AND COALESCE(happened_at,'') <> ''
                """
            ).fetchone()
            count = int(row["c"] or 0) if row else 0
            dates = [str(row["min_date"] or ""), str(row["max_date"] or "")] if row else []
            dates = [value for value in dates if value]
            months = [
                str(item["month"])
                for item in conn.execute(
                    f"""
                    SELECT DISTINCT substr(happened_at,1,7) AS month
                    FROM palimpsest
                    WHERE kind IN {visible_kinds}
                      AND status='active'
                      AND COALESCE(happened_at,'') <> ''
                    ORDER BY month
                    """
                ).fetchall()
                if item["month"]
            ]
            years = [
                int(item["year"])
                for item in conn.execute(
                    f"""
                    SELECT DISTINCT substr(happened_at,1,4) AS year
                    FROM palimpsest
                    WHERE kind IN {visible_kinds}
                      AND status='active'
                      AND COALESCE(happened_at,'') <> ''
                    ORDER BY year
                    """
                ).fetchall()
                if str(item["year"] or "").isdigit()
            ]
            kind_to_stream = {str(config["kind"]): stream for stream, config in PALIMPSEST_ACTIVITY_STREAMS.items()}
            source_counts = Counter()
            for item in conn.execute(
                f"SELECT kind, COUNT(*) AS c FROM palimpsest WHERE kind IN {visible_kinds} AND status='active' GROUP BY kind"
            ).fetchall():
                source_counts[kind_to_stream.get(str(item["kind"] or ""), str(item["kind"] or "unknown"))] += int(item["c"] or 0)
        payload = {
            **_node_meta(conn, payload_row(conn, "meetings")),
            "count": count,
            "min_date": dates[0] if dates else "",
            "max_date": dates[-1] if dates else "",
            "months": months,
            "years": years,
            "source_counts": source_counts,
            "detail": detail,
            "detail_endpoint": "/api/palimpsest/activity-index?detail=1",
        }
        if suite_db.is_postgres():
            compact_ai = _ai_chat_father_compact_stats(conn) if not detail else {}
            db_daily = [] if not detail else _aichat_daily_usage_from_db(conn, limit_days=5000)
            db_days = sorted({str(row.get("day") or "") for row in db_daily if row.get("day")})
            if db_days:
                payload["max_date"] = max([payload["max_date"], db_days[-1]])
                payload["min_date"] = min([value for value in (payload["min_date"], db_days[0]) if value])
                payload["months"] = sorted(set(payload["months"]) | {day[:7] for day in db_days})
                payload["years"] = sorted(set(payload["years"]) | {int(day[:4]) for day in db_days if day[:4].isdigit()})
                payload["source_counts"]["ai_chat"] = sum(int(row.get("message_rows") or 0) for row in db_daily)
            elif compact_ai:
                payload["source_counts"]["ai_chat"] = int(compact_ai.get("rows") or 0)
                if compact_ai.get("latest_day"):
                    payload["max_date"] = max([value for value in (payload["max_date"], str(compact_ai.get("latest_day"))) if value])
            payload["db_daily_usage"] = db_daily if detail else []
            payload["db_latest_day"] = db_days[-1] if db_days else str(compact_ai.get("latest_day") or "")
            payload["fallback_used"] = False
            payload["fallback_reason"] = ""
            payload["ai_chat_compact"] = compact_ai if not detail else {}
        payload["latency"] = {"total_ms": _elapsed_ms(started), "detail": detail, "source": "read_api.activity_index_payload"}
        return with_product_source_metadata(
            payload,
            "palimpsest father activity index",
            source_detail="Activity index summary is selected from Palimpsest father rows; AI chat compact counts are father-linked projection metadata.",
        )


def calendar_payload(params: dict[str, list[str]]) -> dict[str, Any]:
    with db_connect() as conn:
        today = date.today()
        year = _int_param(params, "year", today.year)
        month = _int_param(params, "month", today.month)
        _, days_in_month = cal.monthrange(year, month)
        activities = all_palimpsest_activities(conn)
        day_counts: dict[str, dict[str, int]] = {}
        for day in range(1, days_in_month + 1):
            key = date(year, month, day).isoformat()
            stream_counts = Counter(item["stream"] for item in activities if item["date"] == key)
            if stream_counts:
                day_counts[key] = dict(stream_counts)
        row = payload_row(conn, "meetings")
        return with_product_source_metadata(
            {**_node_meta(conn, row), "year": year, "month": month, "day_counts": day_counts, "freshness": row["freshness"]},
            "palimpsest father calendar projection",
            source_detail="Calendar counts are computed from Palimpsest father activity rows.",
        )


def token_stats_payload(params: dict[str, list[str]] | None = None) -> dict[str, Any]:
    started = time.perf_counter()
    params = params or {}
    detail = str((params.get("detail") or [""])[0]).lower() in {"1", "true", "yes", "full"}
    if suite_db.is_postgres():
        with suite_db.connect_postgres() as conn:
            if not detail:
                stats = _ai_chat_father_compact_stats(conn)
                return with_product_source_metadata({
                    **postgres_node_meta(),
                    "daily": [],
                    "monthly": [],
                    "yearly": [],
                    "summary": {
                        "rows": stats["rows"],
                        "provider_tokens": stats["provider_tokens"],
                        "token_receipts": stats["token_receipts"],
                        "messages": stats["messages"],
                        "source_sessions": stats["source_sessions"],
                    },
                    "db_daily_usage": [],
                    "db_latest_day": stats.get("latest_day") or "",
                    "fallback_used": False,
                    "fallback_reason": "",
                    "detail_deferred": True,
                    "detail_endpoint": "/api/palimpsest/token-stats?detail=1",
                    "detail_source_label": CHILD_SOURCE_LABEL,
                    "compact_source": stats.get("source"),
                    "latency": {"total_ms": _elapsed_ms(started), "detail": False, "source": "read_api.token_stats_payload"},
                }, "palimpsest father token summary", source_detail="Compact token summary reads Palimpsest father metadata; detail=1 drills into aichats child token receipts.")
            usage_rows = _aichat_daily_usage_from_db(conn, limit_days=5000)
        by_day: dict[str, dict[str, Any]] = {}
        for row in usage_rows:
            day = str(row.get("day") or "")
            if not day:
                continue
            target = by_day.setdefault(
                day,
                {
                    "date": day,
                    "stream": "ai_chat",
                    "tokens": 0,
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "tool_tokens": 0,
                    "thinking_tokens": 0,
                    "other_tokens": 0,
                    "component_tokens": 0,
                    "token_balance": 0,
                    "words": 0,
                    "rows": 0,
                },
            )
            target["tokens"] += int(row.get("total_tokens") or 0)
            target["input_tokens"] += int(row.get("input_tokens") or 0)
            target["output_tokens"] += int(row.get("output_tokens") or 0)
            target["tool_tokens"] += int(row.get("tool_tokens") or 0)
            target["thinking_tokens"] += int(row.get("thinking_tokens") or 0)
            target["other_tokens"] += int(row.get("other_tokens") or 0)
            target["rows"] += int(row.get("message_rows") or 0)
        daily = []
        for item in sorted(by_day.values(), key=lambda row: row["date"]):
            item["component_tokens"] = int(item["input_tokens"] + item["output_tokens"] + item["tool_tokens"])
            item["token_balance"] = int(item["tokens"] - item["component_tokens"])
            daily.append(item)
        monthly_counter: dict[tuple[str, str], dict[str, int]] = {}
        yearly_counter: dict[tuple[str, str], dict[str, int]] = {}
        for item in daily:
            for key, bucket in ((item["date"][:7], monthly_counter), (item["date"][:4], yearly_counter)):
                target = bucket.setdefault(
                    (key, item["stream"]),
                    {
                        "tokens": 0,
                        "input_tokens": 0,
                        "output_tokens": 0,
                        "tool_tokens": 0,
                        "thinking_tokens": 0,
                        "other_tokens": 0,
                        "component_tokens": 0,
                        "token_balance": 0,
                        "words": 0,
                        "rows": 0,
                    },
                )
                for metric in target:
                    target[metric] += int(item.get(metric) or 0)
        monthly = [{"month": key[0], "stream": key[1], **value} for key, value in sorted(monthly_counter.items())]
        yearly = [{"year": key[0], "stream": key[1], **value} for key, value in sorted(yearly_counter.items())]
        return with_child_source_metadata({
            **postgres_node_meta(),
            "daily": daily,
            "monthly": monthly,
            "yearly": yearly,
            "db_daily_usage": usage_rows,
            "db_latest_day": max((str(row.get("day") or "") for row in usage_rows), default=""),
            "fallback_used": not bool(usage_rows),
            "fallback_reason": "" if usage_rows else "no DB-backed aichat token rows",
            "latency": {"total_ms": _elapsed_ms(started), "detail": True, "source": "read_api.token_stats_payload"},
        }, "assistant token receipt source-detail", AI_USAGE_SOURCE_EXCEPTION)
    if not detail:
        with db_connect() as conn:
            count = int(conn.execute("SELECT COUNT(*) FROM palimpsest WHERE kind='agent_session'").fetchone()[0] or 0)
        return with_product_source_metadata({
            "daily": [],
            "monthly": [],
            "yearly": [],
            "summary": {"rows": count, "provider_tokens": 0, "token_receipts": 0, "messages": 0, "source_sessions": 0},
            "detail_deferred": True,
            "detail_endpoint": "/api/palimpsest/token-stats?detail=1",
            "latency": {"total_ms": _elapsed_ms(started), "detail": False, "source": "read_api.token_stats_payload"},
        }, "palimpsest father token summary", source_detail="Compact token summary reads Palimpsest father rows.")
    with db_connect() as conn:
        rows = []
        for row in conn.execute(
            """
            SELECT substr(i.happened_at, 1, 10) AS event_date, COUNT(*) AS rows, SUM(i.word_count) AS words
            FROM palimpsest i
            WHERE i.kind = 'agent_session'
            GROUP BY substr(i.happened_at, 1, 10)
            ORDER BY event_date
            """
        ):
            tokens = 0
            for item in conn.execute(
                "SELECT palimpsest_id AS item_id FROM palimpsest WHERE kind = 'agent_session' AND substr(happened_at, 1, 10) = ?",
                (row["event_date"],),
            ):
                tokens += _int_item_tag(conn, str(item["item_id"]), "token_count")
            rows.append({"event_date": row["event_date"], "stream": "ai_chat", "tokens": tokens, "words": row["words"], "rows": row["rows"]})
        daily = [
            {
                "date": row["event_date"],
                "stream": row["stream"],
                "tokens": int(row["tokens"] or 0),
                "input_tokens": 0,
                "output_tokens": 0,
                "tool_tokens": 0,
                "thinking_tokens": 0,
                "other_tokens": 0,
                "component_tokens": 0,
                "token_balance": int(row["tokens"] or 0),
                "words": int(row["words"] or 0),
                "rows": int(row["rows"] or 0),
            }
            for row in rows
        ]
        monthly_counter: dict[tuple[str, str], dict[str, int]] = {}
        yearly_counter: dict[tuple[str, str], dict[str, int]] = {}
        for item in daily:
            for key, bucket in ((item["date"][:7], monthly_counter), (item["date"][:4], yearly_counter)):
                target = bucket.setdefault(
                    (key, item["stream"]),
                    {
                        "tokens": 0,
                        "input_tokens": 0,
                        "output_tokens": 0,
                        "tool_tokens": 0,
                        "thinking_tokens": 0,
                        "other_tokens": 0,
                        "component_tokens": 0,
                        "token_balance": 0,
                        "words": 0,
                        "rows": 0,
                    },
                )
                for metric in (
                    "tokens",
                    "input_tokens",
                    "output_tokens",
                    "tool_tokens",
                    "thinking_tokens",
                    "other_tokens",
                    "component_tokens",
                    "token_balance",
                    "words",
                    "rows",
                ):
                    target[metric] += item[metric]
        monthly = [{"month": key[0], "stream": key[1], **value} for key, value in sorted(monthly_counter.items())]
        yearly = [{"year": key[0], "stream": key[1], **value} for key, value in sorted(yearly_counter.items())]
        return with_product_source_metadata({**_node_meta(conn, payload_row(conn, "meetings")), "daily": daily, "monthly": monthly, "yearly": yearly,
                "latency": {"total_ms": _elapsed_ms(started), "detail": True, "source": "read_api.token_stats_payload"}}, "palimpsest father token summary", source_detail="SQLite fallback token stats read Palimpsest father rows.")


def stream_summary(activities: list[dict[str, Any]]) -> list[dict[str, Any]]:
    counts = Counter(item["stream"] for item in activities)
    tokens = Counter()
    input_tokens = Counter()
    output_tokens = Counter()
    tool_tokens = Counter()
    thinking_tokens = Counter()
    other_tokens = Counter()
    words = Counter()
    tagged = Counter()
    for item in activities:
        stream = item["stream"]
        tokens[stream] += int(item.get("token_count") or 0)
        input_tokens[stream] += int(item.get("input_token_count") or 0)
        output_tokens[stream] += int(item.get("output_token_count") or 0)
        tool_tokens[stream] += int(item.get("tool_token_count") or 0)
        thinking_tokens[stream] += int(item.get("thinking_token_count") or 0)
        other_tokens[stream] += int(item.get("other_token_count") or 0)
        words[stream] += int(item.get("word_count") or 0)
        if item.get("tags"):
            tagged[stream] += 1
    return [
        {
            "stream": stream,
            "count": count,
            "tokens": tokens[stream],
            "input_tokens": input_tokens[stream],
            "output_tokens": output_tokens[stream],
            "tool_tokens": tool_tokens[stream],
            "thinking_tokens": thinking_tokens[stream],
            "other_tokens": other_tokens[stream],
            "words": words[stream],
            "tagged": tagged[stream],
        }
        for stream, count in sorted(counts.items())
    ]


def token_summary(activities: list[dict[str, Any]]) -> dict[str, int]:
    component_tokens = sum(int(item.get("component_token_count") or 0) for item in activities)
    tokens = sum(int(item.get("token_count") or 0) for item in activities)
    return {
        "tokens": tokens,
        "input_tokens": sum(int(item.get("input_token_count") or 0) for item in activities),
        "output_tokens": sum(int(item.get("output_token_count") or 0) for item in activities),
        "tool_tokens": sum(int(item.get("tool_token_count") or 0) for item in activities),
        "thinking_tokens": sum(int(item.get("thinking_token_count") or 0) for item in activities),
        "other_tokens": sum(int(item.get("other_token_count") or 0) for item in activities),
        "component_tokens": component_tokens,
        "token_balance": tokens - component_tokens,
        "words": sum(int(item.get("word_count") or 0) for item in activities),
        "rows": len(activities),
    }


def _meeting_speaker_engine_metrics() -> list[dict[str, str]]:
    def module_available(name: str) -> bool:
        try:
            return importlib.util.find_spec(name) is not None
        except ModuleNotFoundError:
            return False

    whisperx_installed = module_available("whisperx") or bool(shutil.which("whisperx"))
    pyannote_installed = module_available("pyannote.audio")
    hf_ready = bool(os.environ.get("HUGGINGFACE_TOKEN") or os.environ.get("HF_TOKEN"))
    pyannote_key_ready = bool(os.environ.get("PYANNOTEAI_API_KEY"))
    return [
        {"label": "Current speaker engine", "value": "whisper.cpp tinydiarize fallback"},
        {"label": "Recommended engine", "value": "pyannote community-1 local; precision-2 when API key is allowed"},
        {"label": "pyannote.audio", "value": "installed" if pyannote_installed else "not installed"},
        {"label": "pyannote token", "value": "ready" if (hf_ready or pyannote_key_ready) else "missing"},
        {"label": "WhisperX", "value": "installed" if whisperx_installed else "registered, not installed"},
        {"label": "Runtime mode", "value": "on-demand action, no daemon"},
        {"label": "Storage source", "value": "palimpsest father + meeting index"},
        {"label": "Speaker data", "value": "artifact-level sidecars; no speaker table"},
    ]


def _whisperx_tool_payload() -> dict[str, Any]:
    return {
        "plain_what": "Speaker-aware meeting transcription is registered as an on-demand meeting tool. Current local fallback is tinydiarize; the recommended upgrade target is pyannote community-1 locally, or precision-2 when API use is allowed.",
        "metrics": _meeting_speaker_engine_metrics(),
        "actions": [],
    }


def _meeting_tool_payload(conn: sqlite3.Connection) -> dict[str, Any]:
    father_count = 0
    try:
        father_count = int(
            conn.execute("SELECT COUNT(*) FROM palimpsest WHERE kind = 'meeting' AND status = 'active'").fetchone()[0] or 0
        )
    except suite_db.db_errors():
        father_count = 0
    meetings = _all_meetings(conn)
    index_count = sum(1 for row in meetings if str(row.get("source_scope") or "") == "meeting index")
    unprojected = max(0, index_count)
    return {
        "plain_what": "Meeting source-detail/admin viewer. Product surfaces should use Palimpsest father rows; index-only rows are shown here only so fresh extractions are visible before projection.",
        "metrics": [
            {"label": "Father rows", "value": father_count},
            {"label": "Visible here", "value": len(meetings)},
            {"label": "Index-only", "value": unprojected},
            *_meeting_metrics(conn),
            {"label": "Each", "value": "audio / transcript / shots"},
            *_meeting_speaker_engine_metrics(),
        ],
        "meeting_counts": {
            "palimpsest_father": father_count,
            "meeting_index_visible": len(meetings),
            "meeting_index_only": unprojected,
            "contract": "tool/source-detail may show index-only rows; product UI should consume father projections",
        },
        "meetings": meetings,
        "actions": _actions(["scan_inbox", "start_extraction", "add_path"]),
    }


def _finance_source_payload(preview_limit: int = FINANCE_PREVIEW_LIMIT_DEFAULT) -> dict[str, Any]:
    preview_limit = max(1, min(int(preview_limit), FINANCE_PREVIEW_DETAIL_LIMIT_MAX))
    payload: dict[str, Any] = {
        "provider_root": str(FINANCE_PROVIDER_ROOT),
        "provider_db": str(FINANCE_PROVIDER_DB),
        "provider_root_exists": FINANCE_PROVIDER_ROOT.exists(),
        "provider_db_exists": FINANCE_PROVIDER_DB.exists(),
        "active_extractor": "liteparse_v2",
        "openai_extraction_enabled": False,
        "counts": {
            "statements": 0,
            "transactions": 0,
            "liteparse_statements": 0,
            "liteparse_transactions": 0,
            "pages": 0,
            "alerts": 0,
            "manual_groups": 0,
            "distinct_txn_keys": 0,
            "timed_transactions": 0,
        },
        "by_source_kind": [],
        "months": [],
        "statements_preview": [],
        "preview_transactions": [],
        "preview_limit": preview_limit,
        "preview_count": 0,
        "preview_transactions_omitted": 0,
        "error": "",
    }
    if not FINANCE_PROVIDER_DB.exists():
        payload["error"] = "provider DB missing"
        return payload
    try:
        with sqlite3.connect(f"file:{FINANCE_PROVIDER_DB.resolve()}?mode=ro", uri=True) as conn:
            conn.row_factory = sqlite3.Row
            counts = payload["counts"]
            counts["statements"] = int(conn.execute("SELECT COUNT(*) FROM statements").fetchone()[0] or 0)
            counts["transactions"] = int(conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0] or 0)
            counts["pages"] = int(conn.execute("SELECT COUNT(*) FROM pages").fetchone()[0] or 0)
            counts["alerts"] = int(conn.execute("SELECT COUNT(*) FROM alerts").fetchone()[0] or 0)
            counts["manual_groups"] = int(conn.execute("SELECT COUNT(*) FROM transaction_groups").fetchone()[0] or 0)
            counts["distinct_txn_keys"] = int(conn.execute("SELECT COUNT(DISTINCT COALESCE(txn_key, txn_id)) FROM transactions").fetchone()[0] or 0)
            counts["timed_transactions"] = int(
                conn.execute("SELECT COUNT(*) FROM transactions WHERE COALESCE(raw, '') LIKE '%time_text%'").fetchone()[0] or 0
            )
            counts["liteparse_statements"] = int(
                conn.execute("SELECT COUNT(*) FROM statements WHERE COALESCE(extraction_tool, '') = 'liteparse_v2'").fetchone()[0] or 0
            )
            counts["liteparse_transactions"] = int(
                conn.execute("SELECT COUNT(*) FROM transactions WHERE COALESCE(extraction_tool, '') = 'liteparse_v2'").fetchone()[0] or 0
            )
            payload["by_source_kind"] = [
                {
                    "source_kind": str(row["source_kind"] or "unknown"),
                    "extraction_tool": str(row["extraction_tool"] or "unknown"),
                    "statements": int(row["statements"] or 0),
                    "transactions": int(row["transactions"] or 0),
                }
                for row in conn.execute(
                    """
                    SELECT
                        COALESCE(s.source_kind, 'unknown') AS source_kind,
                        COALESCE(s.extraction_tool, 'unknown') AS extraction_tool,
                        COUNT(DISTINCT s.statement_id) AS statements,
                        COUNT(t.txn_id) AS transactions
                    FROM statements s
                    LEFT JOIN transactions t ON t.statement_id = s.statement_id
                    GROUP BY COALESCE(s.source_kind, 'unknown'), COALESCE(s.extraction_tool, 'unknown')
                    ORDER BY transactions DESC, statements DESC
                    """
                ).fetchall()
            ]
            payload["months"] = [
                str(row["month"] or "")
                for row in conn.execute(
                    """
                    SELECT DISTINCT substr(COALESCE(t.txn_date, t.value_date, s.latest_date, s.created_at, ''), 1, 7) AS month
                    FROM transactions t
                    LEFT JOIN statements s ON s.statement_id = t.statement_id
                    WHERE substr(COALESCE(t.txn_date, t.value_date, s.latest_date, s.created_at, ''), 1, 7) <> ''
                    ORDER BY month DESC
                    LIMIT 84
                    """
                ).fetchall()
            ]
            payload["statements_preview"] = [
                {
                    "statement_id": str(row["statement_id"] or ""),
                    "source_kind": str(row["source_kind"] or ""),
                    "extraction_tool": str(row["extraction_tool"] or ""),
                    "filename": str(row["filename"] or ""),
                    "storage_relpath": str(row["storage_relpath"] or ""),
                    "earliest_date": str(row["earliest_date"] or ""),
                    "latest_date": str(row["latest_date"] or ""),
                    "created_at": str(row["created_at"] or ""),
                    "status": str(row["status"] or ""),
                    "alerts": int(row["alerts"] or 0),
                }
                for row in conn.execute(
                    """
                    SELECT statement_id, source_kind, extraction_tool, filename, storage_relpath,
                           earliest_date, latest_date, created_at, status, alerts
                    FROM statements
                    ORDER BY COALESCE(latest_date, earliest_date, created_at, '') DESC, created_at DESC
                    LIMIT 96
                    """
                ).fetchall()
            ]
            preview_rows = conn.execute(
                """
                SELECT
                    t.txn_id,
                    COALESCE(t.txn_date, t.value_date, '') AS finance_date,
                    COALESCE(t.source_kind, s.source_kind, '') AS source_kind,
                    COALESCE(t.extraction_tool, s.extraction_tool, '') AS extraction_tool,
                    t.statement_id,
                    s.filename,
                    s.storage_relpath,
                    COALESCE(t.txn_key, '') AS txn_key,
                    COALESCE(t.signed_amount, COALESCE(t.credit, 0) - COALESCE(t.debit, 0)) AS amount,
                    COALESCE(t.balance, 0) AS balance,
                    COALESCE(t.currency, 'INR') AS currency,
                    COALESCE(t.ref, '') AS ref,
                    COALESCE(t.description, '') AS description,
                    COALESCE(t.source_page, 0) AS source_page,
                    COALESCE(t.source_row_idx, 0) AS source_row_idx,
                    COALESCE(t.raw, '{}') AS raw_json
                FROM transactions t
                LEFT JOIN statements s ON s.statement_id = t.statement_id
                ORDER BY COALESCE(t.txn_date, t.value_date, '') DESC, t.txn_id DESC
                LIMIT ?
                """,
                (preview_limit,),
            ).fetchall()
            preview = []
            for row in preview_rows:
                raw = _json_payload(row["raw_json"], {})
                statement_id = str(row["statement_id"] or "")
                txn_id = str(row["txn_id"] or "")
                preview.append(
                    {
                        "txn_id": txn_id,
                        "source_record_id": f"finance:transaction:{statement_id}:{txn_id}",
                        "date": str(row["finance_date"] or "")[:10],
                        "time": str(raw.get("time_text") or ""),
                        "source_kind": str(row["source_kind"] or ""),
                        "extraction_tool": str(row["extraction_tool"] or ""),
                        "statement_id": statement_id,
                        "statement_file": str(row["storage_relpath"] or row["filename"] or ""),
                        "txn_key": str(row["txn_key"] or ""),
                        "amount": float(row["amount"] or 0),
                        "balance": float(row["balance"] or 0),
                        "currency": str(row["currency"] or "INR"),
                        "ref": str(row["ref"] or ""),
                        "description_preview": " ".join(str(row["description"] or "").split())[:180],
                        "source_page": int(row["source_page"] or 0),
                        "source_row": int(row["source_row_idx"] or 0),
                        "transaction_id": str(raw.get("transaction_id") or ""),
                        "utr": str(raw.get("utr") or ""),
                    }
                )
            payload["preview_transactions"] = preview
            payload["preview_count"] = len(preview)
            payload["preview_transactions_omitted"] = max(0, int(counts.get("transactions") or 0) - len(preview))
    except sqlite3.Error as exc:
        payload["error"] = str(exc)[:240]
    return payload


def _finance_provider_default_password() -> str:
    """Reads DEFAULT_ACCOUNT_NUMBER from the provider's own .env (outside Suite)
    as a fallback when no password is typed for a one-off extract run. This is
    the pre-existing default the provider's Validate flow already tries — Suite
    itself still stores nothing new."""
    env_path = FINANCE_PROVIDER_ROOT / ".env"
    if not env_path.exists():
        return ""
    try:
        for line in env_path.read_text().splitlines():
            line = line.strip()
            if line.startswith("DEFAULT_ACCOUNT_NUMBER="):
                return line.split("=", 1)[1].strip()
    except OSError:
        pass
    return ""


FINANCE_DOWNLOADS_ROOT = Path.home() / "Downloads"
FINANCE_DOWNLOADS_NAME_HINTS: tuple[tuple[str, str], ...] = (
    ("phonepe", "phonepe"),
    ("account statement", "unionbank"),
    ("statement_", "unionbank"),
)


def finance_downloads_scan_payload(_params: dict[str, list[str]] | None = None) -> tuple[int, dict[str, Any]]:
    """Read-only listing of candidate statement PDFs sitting in ~/Downloads.
    Never reads or stores passwords; never writes anything. Purely a picker
    for the UI's extract form so paths don't have to be typed by hand."""
    known_filenames: set[str] = set()
    if FINANCE_PROVIDER_DB.exists():
        try:
            with sqlite3.connect(f"file:{FINANCE_PROVIDER_DB.resolve()}?mode=ro", uri=True) as conn:
                for row in conn.execute("SELECT DISTINCT filename FROM statements WHERE filename IS NOT NULL"):
                    name = str(row[0] or "").strip()
                    if name:
                        known_filenames.add(name.lower())
        except sqlite3.Error:
            pass
    candidates: list[dict[str, Any]] = []
    if FINANCE_DOWNLOADS_ROOT.exists():
        for entry in FINANCE_DOWNLOADS_ROOT.glob("*.pdf"):
            lower = entry.name.lower()
            provider = next((kind for hint, kind in FINANCE_DOWNLOADS_NAME_HINTS if hint in lower), "")
            if not provider:
                continue
            try:
                stat = entry.stat()
            except OSError:
                continue
            candidates.append(
                {
                    "name": entry.name,
                    "path": str(entry),
                    "provider": provider,
                    "size_bytes": int(stat.st_size),
                    "modified_at": datetime.fromtimestamp(stat.st_mtime, tz=UTC).isoformat(),
                    "already_ingested": lower in known_filenames,
                }
            )
    candidates.sort(key=lambda c: c["modified_at"], reverse=True)
    return 200, {
        "schema_version": "suite-finance-downloads-scan-v1",
        "root": str(FINANCE_DOWNLOADS_ROOT),
        "candidates": candidates,
        "new_count": sum(1 for c in candidates if not c["already_ingested"]),
    }


def _finance_suite_row_count(conn: Any | None) -> int:
    if conn is None:
        return 0
    try:
        return int(conn.execute("SELECT COUNT(*) FROM finances").fetchone()[0] or 0)
    except suite_db.db_errors():
        return 0


def _finance_metadata_tags(metadata_json: Any) -> list[str]:
    meta = _json_payload(metadata_json, {})
    raw = meta.get("user_tags") if isinstance(meta, dict) else []
    if not isinstance(raw, list):
        return []
    return sorted({str(tag).strip() for tag in raw if str(tag).strip()}, key=str.lower)


def _finance_enrich_preview(conn: Any | None, source: dict[str, Any]) -> None:
    if conn is None:
        return
    preview = source.get("preview_transactions")
    if not isinstance(preview, list) or not preview:
        return
    ids = [str(row.get("source_record_id") or "") for row in preview if isinstance(row, dict) and row.get("source_record_id")]
    if not ids:
        return
    try:
        placeholders = ",".join("?" for _ in ids)
        rows = conn.execute(
            f"""
            SELECT finance_id, palimpsest_id, source_record_id, metadata_json
            FROM finances
            WHERE source_record_id IN ({placeholders})
            """,
            ids,
        ).fetchall()
        by_source = {str(row["source_record_id"]): row for row in rows}
        for item in preview:
            if not isinstance(item, dict):
                continue
            match = by_source.get(str(item.get("source_record_id") or ""))
            if not match:
                item.setdefault("tags", [])
                continue
            item["finance_id"] = str(match["finance_id"] or "")
            item["palimpsest_id"] = str(match["palimpsest_id"] or "")
            item["tags"] = _finance_metadata_tags(match["metadata_json"])
    except Exception:
        for item in preview:
            if isinstance(item, dict):
                item.setdefault("tags", [])


def _finance_tool_payload(conn: Any | None = None, *, preview_limit_info: dict[str, Any] | None = None) -> dict[str, Any]:
    preview_limit_info = preview_limit_info or {
        "requested_limit": FINANCE_PREVIEW_LIMIT_DEFAULT,
        "limit": FINANCE_PREVIEW_LIMIT_DEFAULT,
        "max_limit": FINANCE_PREVIEW_LIMIT_MAX,
        "normal_max_limit": FINANCE_PREVIEW_LIMIT_MAX,
        "detail_max_limit": FINANCE_PREVIEW_DETAIL_LIMIT_MAX,
        "cap_applied": False,
        "detail": False,
    }
    source = _finance_source_payload(int(preview_limit_info.get("limit") or FINANCE_PREVIEW_LIMIT_DEFAULT))
    _finance_enrich_preview(conn, source)
    counts = source.get("counts", {})
    suite_rows = _finance_suite_row_count(conn)
    return {
        "plain_what": "Finance ingestion is stored in the Suite finances child. Active extraction is LiteParse v2; historical Union Bank rows are stored backfill only.",
        "metrics": [
            {"label": "Active extractor", "value": "LiteParse v2"},
            {"label": "Stored transactions", "value": int(counts.get("transactions") or 0)},
            {"label": "LiteParse transactions", "value": int(counts.get("liteparse_transactions") or 0)},
            {"label": "Suite finance rows", "value": suite_rows},
            {"label": "Timed rows", "value": int(counts.get("timed_transactions") or 0)},
            {"label": "Source DB", "value": "found" if source.get("provider_db_exists") else "missing"},
            {"label": "OpenAI scraping", "value": "disabled"},
        ],
        "breakdown": {
            **source,
            "suite_rows": suite_rows,
            "summary_mode": not bool(preview_limit_info.get("detail")),
            "preview": {
                **preview_limit_info,
                "returned": int(source.get("preview_count") or 0),
                "total_available": int(counts.get("transactions") or 0),
                "has_more": int(source.get("preview_transactions_omitted") or 0) > 0,
                "detail_endpoint": f"/api/palimpsest/tool/finance?detail=1&limit={FINANCE_PREVIEW_DETAIL_LIMIT_MAX}",
            },
            "readiness": {
                "provider_db": "ok" if source.get("provider_db_exists") else "missing",
                "active_extractor": "liteparse_v2",
                "openai_extraction_enabled": False,
                "password_storage": "disabled",
                "visible_columns": "compact ledger/provenance only",
            },
        },
        "actions": _actions(["finance_sync", "finance_liteparse_validate", "finance_extract"]),
    }


def _media_tool_payload(conn: Any, *, preview_limit: int = 24) -> dict[str, Any]:
    preview_limit = max(1, min(int(preview_limit or 24), 100))
    total = int(conn.execute('SELECT COUNT(*) FROM media').fetchone()[0] or 0)
    palimpsest_fathers = int(
        conn.execute(
            """
            SELECT COUNT(DISTINCT p.palimpsest_id)
            FROM media m
            JOIN palimpsest p ON p.palimpsest_id = m.palimpsest_id
            """
        ).fetchone()[0]
        or 0
    )
    bad_generic_screenshots = int(
        conn.execute(
            """
            SELECT COUNT(*)
            FROM media
            WHERE (title LIKE '%Screenshot%' OR metadata_json LIKE '%screenshot%')
              AND NOT (row_type='desktop_screenshot' AND source_lane_id='screenshots')
            """
        ).fetchone()[0]
        or 0
    )
    duplicate_source_groups = int(
        conn.execute(
            """
            SELECT COUNT(*) FROM (
              SELECT source_record_id
              FROM media
              GROUP BY source_record_id
              HAVING COUNT(*) > 1
            ) d
            """
        ).fetchone()[0]
        or 0
    )
    buckets = [
        dict(row)
        for row in conn.execute(
            """
            SELECT
              COALESCE(NULLIF(row_type,''),'media') AS row_type,
              COALESCE(NULLIF(source_lane_id,''),'media_library') AS source_lane_id,
              COALESCE(NULLIF(source_provider,''),'media_library') AS source_provider,
              COUNT(*) AS rows
            FROM media
            GROUP BY 1,2,3
            ORDER BY rows DESC, row_type, source_lane_id, source_provider
            """
        )
    ]
    preview_rows = [
        dict(row)
        for row in conn.execute(
            """
            SELECT
              media_id, palimpsest_id, title, summary, row_type, source_lane_id,
              source_provider, media_type, mime_type, stored_path, original_path,
              image_width, image_height, original_size_bytes, stored_size_bytes,
              happened_at, captured_at, machine_accessible, error_summary
            FROM media
            WHERE COALESCE(machine_accessible, 1) = 1
            ORDER BY COALESCE(NULLIF(captured_at,''), NULLIF(happened_at,'')) DESC, media_id
            LIMIT ?
            """,
            (preview_limit,),
        )
    ]
    return {
        "plain_what": "Media source-detail rows. Product surfaces should read Palimpsest father rows; this page is for compressed assets, proof screenshots, and source-lane audit.",
        "row_count": total,
        "metrics": [
            {"label": "Media rows", "value": total},
            {"label": "Palimpsest fathers", "value": palimpsest_fathers},
            {"label": "Screenshot rows", "value": sum(int(row.get("rows") or 0) for row in buckets if row.get("row_type") == "desktop_screenshot")},
            {"label": "Duplicate source ids", "value": duplicate_source_groups},
            {"label": "Bad screenshot rows", "value": bad_generic_screenshots},
        ],
        "breakdown": {
            "buckets": buckets,
            "preview_rows": preview_rows,
            "preview_limit": preview_limit,
            "duplicate_source_groups": duplicate_source_groups,
            "bad_generic_screenshot_rows": bad_generic_screenshots,
            "readiness": {
                "screenshot_lane": "ok" if bad_generic_screenshots == 0 else "needs_cleanup",
                "one_child_per_media_source_id": duplicate_source_groups == 0,
                "father_projection": "ok" if palimpsest_fathers == total else "mismatch",
            },
        },
        "actions": _actions(["media_ingest"]),
    }


def _child_table_tool_payload(
    conn: Any,
    *,
    table: str,
    plain_what: str,
    action_ids: list[str] | None = None,
    held_action_ids: list[str] | None = None,
) -> dict[str, Any]:
    try:
        total = int(conn.execute(f"SELECT COUNT(*) AS c FROM {_quote_identifier(table)}").fetchone()["c"] or 0)
        latest_row = conn.execute(
            f"SELECT MAX(COALESCE(NULLIF(event_at,''), NULLIF(happened_at,''), NULLIF(captured_at,''), NULLIF(created_at,''))) AS latest FROM {_quote_identifier(table)}"
        ).fetchone()
        latest = str(latest_row["latest"] or "") if latest_row else ""
        by_type = [
            {"row_type": str(row["row_type"] or ""), "count": int(row["c"] or 0)}
            for row in conn.execute(
                f"SELECT COALESCE(NULLIF(row_type,''),'unknown') AS row_type, COUNT(*) AS c FROM {_quote_identifier(table)} GROUP BY COALESCE(NULLIF(row_type,''),'unknown') ORDER BY c DESC LIMIT 12"
            ).fetchall()
        ]
        by_lane = [
            {"source_lane_id": str(row["source_lane_id"] or ""), "count": int(row["c"] or 0)}
            for row in conn.execute(
                f"SELECT COALESCE(NULLIF(source_lane_id,''),'unknown') AS source_lane_id, COUNT(*) AS c FROM {_quote_identifier(table)} GROUP BY COALESCE(NULLIF(source_lane_id,''),'unknown') ORDER BY c DESC LIMIT 12"
            ).fetchall()
        ]
    except Exception as exc:
        return {
            "plain_what": plain_what,
            "metrics": [{"label": "Status", "value": "not ready"}],
            "breakdown": {"error": str(exc)[:300], "table": table},
            "actions": _held_actions(held_action_ids or []),
        }
    return {
        "plain_what": plain_what,
        "metrics": [
            {"label": "Rows", "value": total},
            {"label": "Latest", "value": _human_datetime(latest) or "none"},
            {"label": "Row types", "value": len(by_type)},
            {"label": "Source lanes", "value": len(by_lane)},
        ],
        "breakdown": {
            "table": table,
            "by_type": by_type,
            "by_lane": by_lane,
            "latest": latest,
        },
        "actions": _actions(action_ids or []) + _held_actions(held_action_ids or []),
    }


def tool_payload(tool: str, params: dict[str, list[str]] | None = None) -> dict[str, Any]:
    started = time.perf_counter()
    params = params or {}
    detail = _truthy_param(params, "detail")
    requested_tool = tool
    tool = {"meetings": "meeting"}.get(tool, tool)
    finance_params = _limit_alias_params(params, "preview_limit")
    finance_limit_info = _bounded_limit(
        finance_params,
        default=FINANCE_PREVIEW_LIMIT_DEFAULT,
        max_limit=FINANCE_PREVIEW_LIMIT_MAX,
        detail_max_limit=FINANCE_PREVIEW_DETAIL_LIMIT_MAX,
        detail=detail,
    )
    if suite_db.is_postgres():
        payload = _tool_payload_postgres(tool, requested_tool, detail=detail, params=finance_params)
        payload.setdefault("latency", {"source": "read_api.tool_payload"})
        payload["latency"]["total_ms"] = _elapsed_ms(started)
        if tool == "finance":
            payload["latency"]["preview"] = finance_limit_info
        return with_child_source_metadata(
            payload,
            "tool/source-detail child exception",
            TOOL_SOURCE_EXCEPTION,
        )
    with db_connect() as conn:
        refs = source_refs_from_db(conn)
        activities = meeting_activities_from_db(conn)
        tools = {
            "meeting": {
                **_meeting_tool_payload(conn),
            },
            "whisperx": _whisperx_tool_payload(),
            "x": lambda: {
                "plain_what": "One X/Twit collector: fresh posts, comments, Palimpsest export, and timeline rows.",
                "metrics": _twit_metrics(conn),
                "breakdown": _x_breakdown(conn),
                "actions": _actions(["x_collect_fresh"]),
            },
            "switchboard": lambda: {
                "plain_what": "Switchboard work projected into Palimpsest as timeline material.",
                "metrics": [
                    {"label": "Workspaces", "value": ref_num(refs, "workspaces-manifest")},
                    {"label": "Projects", "value": ref_num(refs, "projects-manifest")},
                    {"label": "Services", "value": ref_num(refs, "services-manifest")},
                    {"label": "Done tasks", "value": ref_num(refs, "old-switchboard-completed-tasks")},
                ],
                "actions": _held_actions(["sync_switchboard"]),
            },
            "agentops": {
                "plain_what": "Agent Ops manager record metadata. Product UI/runtime remains held.",
                "metrics": [{"label": "Gate", "value": "hold"}],
                "actions": _held_actions(["sync_agent_ops"]),
            },
            "aichat": lambda: {
                "plain_what": "ChatGPT and Claude conversation lanes. Raw messages stay private.",
                "breakdown": _ai_chat_breakdown(conn, detail=detail),
                "actions": _actions(["local_pull", "add_export_root"]) + _held_actions(["dot47_pull"]),
            },
            "notes": lambda: {
                "plain_what": "Scanned note OCR rows. Counts come from the live notes table, not preview files.",
                "metrics": _notes_metrics(conn),
                "actions": _held_actions(["notes_ocr"]),
            },
            "media": lambda: _media_tool_payload(conn),
            "youtube": lambda: _child_table_tool_payload(conn, table="youtube", plain_what="YouTube child rows. Private watch history needs Google Takeout; API rows are metadata/source detail.", action_ids=["youtube_sync"], held_action_ids=["youtube_takeout_watch_history"]),
            "maps": lambda: _child_table_tool_payload(conn, table="maps", plain_what="Map child rows and source annotations projected to Palimpsest.", held_action_ids=["maps_sync"]),
            "charts": lambda: _child_table_tool_payload(conn, table="charts", plain_what="Chart child rows and source annotations projected to Palimpsest.", held_action_ids=["charts_sync"]),
            "articles": lambda: _child_table_tool_payload(conn, table="articles", plain_what="Article child rows and source feed entries projected to Palimpsest.", held_action_ids=["articles_sync"]),
            "google": lambda: _child_table_tool_payload(
                conn,
                table="google",
                plain_what="Google source receipts, OAuth/API inventory, Takeout manifests, and cross-child reconciliation state.",
                action_ids=["google_inventory"],
                held_action_ids=["google_reconcile"],
            ),
            "gmail": lambda: _child_table_tool_payload(
                conn,
                table="gmail",
                plain_what="Gmail message metadata for local tagging, search, and cleanup review. Cleanup actions are held until explicitly approved.",
                action_ids=["gmail_pull"],
                held_action_ids=["gmail_cleanup"],
            ),
            "finance": lambda: _finance_tool_payload(conn, preview_limit_info=finance_limit_info),
        }
        if tool not in tools:
            return with_child_source_metadata(
                {"error": "unknown tool", "tool": requested_tool},
                "tool/source-detail child exception",
                TOOL_SOURCE_EXCEPTION,
            )
        row = payload_row(conn, "source_refs")
        selected = tools[tool]
        selected_payload = selected() if callable(selected) else selected
        return with_child_source_metadata(
            {**_node_meta(conn, row), "tool": requested_tool, **selected_payload, "freshness": row["freshness"],
             "latency": {"total_ms": _elapsed_ms(started), "tool": requested_tool, "detail": detail, "source": "read_api.tool_payload"}},
            "tool/source-detail child exception",
            TOOL_SOURCE_EXCEPTION,
        )


def _tool_payload_postgres(
    tool: str,
    requested_tool: str | None = None,
    *,
    detail: bool = False,
    params: dict[str, list[str]] | None = None,
) -> dict[str, Any]:
    started = time.perf_counter()
    params = _limit_alias_params(params or {}, "preview_limit")
    requested_tool = requested_tool or tool
    source_payload = load_json(SOURCE_REFS_PATH, {"refs": []})
    refs = source_payload.get("refs", []) or []
    finance_limit_info = _bounded_limit(
        params,
        default=FINANCE_PREVIEW_LIMIT_DEFAULT,
        max_limit=FINANCE_PREVIEW_LIMIT_MAX,
        detail_max_limit=FINANCE_PREVIEW_DETAIL_LIMIT_MAX,
        detail=detail,
    )
    with suite_db.connect_postgres() as conn:
        tools = {
            "meeting": lambda: {
                **_meeting_tool_payload(conn),
            },
            "whisperx": _whisperx_tool_payload(),
            "x": lambda: {
                "plain_what": "One local X/Twit collector: fresh posts, comments, Palimpsest export, and dated events.",
                "metrics": _twit_metrics(conn),
                "breakdown": _x_breakdown(conn),
                "actions": _actions(["x_collect_fresh"]),
            },
            "switchboard": lambda: {
                "plain_what": "Switchboard work projected into Palimpsest as timeline material.",
                "metrics": [
                    {"label": "Workspaces", "value": ref_num(refs, "workspaces-manifest")},
                    {"label": "Projects", "value": ref_num(refs, "projects-manifest")},
                    {"label": "Services", "value": ref_num(refs, "services-manifest")},
                    {"label": "Done tasks", "value": ref_num(refs, "old-switchboard-completed-tasks")},
                ],
                "actions": _held_actions(["sync_switchboard"]),
            },
            "agentops": {
                "plain_what": "Agent Ops manager record metadata. Product UI/runtime remains held.",
                "metrics": [{"label": "Gate", "value": "hold"}],
                "actions": _held_actions(["sync_agent_ops"]),
            },
            "aichat": lambda: {
                "plain_what": "ChatGPT and Claude conversation lanes. Raw messages stay private.",
                "breakdown": _ai_chat_breakdown(conn, detail=detail),
                "actions": _actions(["local_pull", "add_export_root"]) + _held_actions(["dot47_pull"]),
            },
            "notes": lambda: {
                "plain_what": "Scanned note OCR rows. Counts come from the live notes table, not preview files.",
                "metrics": _notes_metrics(conn),
                "actions": _held_actions(["notes_ocr"]),
            },
            "media": lambda: _media_tool_payload(conn),
            "youtube": lambda: _child_table_tool_payload(conn, table="youtube", plain_what="YouTube child rows. Private watch history needs Google Takeout; API rows are metadata/source detail.", action_ids=["youtube_sync"], held_action_ids=["youtube_takeout_watch_history"]),
            "maps": lambda: _child_table_tool_payload(conn, table="maps", plain_what="Map child rows and source annotations projected to Palimpsest.", held_action_ids=["maps_sync"]),
            "charts": lambda: _child_table_tool_payload(conn, table="charts", plain_what="Chart child rows and source annotations projected to Palimpsest.", held_action_ids=["charts_sync"]),
            "articles": lambda: _child_table_tool_payload(conn, table="articles", plain_what="Article child rows and source feed entries projected to Palimpsest.", held_action_ids=["articles_sync"]),
            "google": lambda: _child_table_tool_payload(
                conn,
                table="google",
                plain_what="Google source receipts, OAuth/API inventory, Takeout manifests, and cross-child reconciliation state.",
                action_ids=["google_inventory"],
                held_action_ids=["google_reconcile"],
            ),
            "gmail": lambda: _child_table_tool_payload(
                conn,
                table="gmail",
                plain_what="Gmail message metadata for local tagging, search, and cleanup review. Cleanup actions are held until explicitly approved.",
                action_ids=["gmail_pull"],
                held_action_ids=["gmail_cleanup"],
            ),
            "finance": lambda: _finance_tool_payload(conn, preview_limit_info=finance_limit_info),
        }
        if tool not in tools:
            return {"error": "unknown tool", "tool": requested_tool}
        selected = tools[tool]
        selected_payload = selected() if callable(selected) else selected
        return {**postgres_node_meta(str(source_payload.get("generated_at") or "")), "tool": requested_tool, **selected_payload, "freshness": freshness_for_path(SOURCE_REFS_PATH),
                "latency": {"total_ms": _elapsed_ms(started), "tool": requested_tool, "detail": detail, "source": "read_api._tool_payload_postgres"}}


def meeting_detail_payload(meeting_id: str) -> tuple[int, dict[str, Any]]:
    started = time.perf_counter()
    safe_id = re.sub(r"[^A-Za-z0-9_.-]+", "-", meeting_id).strip("-")
    if not safe_id:
        return 400, with_child_source_metadata(
            {"error": "meeting id is required"},
            "meeting child artifact detail",
            MEETING_SOURCE_EXCEPTION,
        )
    spine_row: dict[str, Any] = {}
    try:
        with db_connect() as conn:
            row = conn.execute(
                """
                SELECT *
                FROM palimpsest
                WHERE kind = 'meeting'
                  AND status = 'active'
                  AND (source_record_id = ? OR palimpsest_id = ?)
                LIMIT 1
                """,
                (safe_id, safe_id),
            ).fetchone()
            spine_row = dict(row) if row else {}
    except Exception:
        spine_row = {}
    meeting_dir = MEETING_EXTRACTOR_ROOT / "library" / safe_id
    manifest_path = meeting_dir / "manifest.json"
    if spine_row:
        spine_manifest = _resolve_meeting_path(spine_row.get("source_path"), safe_id)
        if spine_manifest.exists():
            manifest_path = spine_manifest
    if not manifest_path.exists() and not spine_row:
        return 404, with_child_source_metadata(
            {"error": "meeting not found", "meeting_id": safe_id},
            "meeting child artifact detail",
            MEETING_SOURCE_EXCEPTION,
        )
    manifest = load_json(manifest_path, {})
    db_metadata = _json_payload(spine_row.get("metadata_json"), {}) if spine_row else {}
    artifacts = manifest.get("artifacts", {}) if isinstance(manifest, dict) else {}
    if not artifacts and isinstance(db_metadata, dict):
        artifacts = db_metadata.get("artifacts", {}) if isinstance(db_metadata.get("artifacts"), dict) else {}
    artifacts = _resolve_meeting_artifacts(safe_id, artifacts)
    artifacts = _meeting_speaker_artifacts(safe_id, artifacts)
    if isinstance(manifest, dict):
        manifest = {**manifest, "artifacts": artifacts}
    speaker_summary = _meeting_speaker_summary(safe_id, artifacts)
    transcript_path = Path(
        str(
            artifacts.get("speaker_transcript_text")
            or artifacts.get("transcript_text")
            or meeting_dir / "transcripts_whisper" / "source_proxy.txt"
        )
    )
    breakdown_path = _resolve_meeting_path(artifacts.get("meeting_breakdown_md") or meeting_dir / "meeting_breakdown_mlx.md", safe_id)
    transcript = _read_text_limited(transcript_path, 24000)
    if spine_row:
        transcript = str(spine_row.get("full_text") or "")[:24000] or transcript
    breakdown = _read_text_limited(breakdown_path, 24000)
    source = manifest.get("source") or {} if isinstance(manifest, dict) else {}
    archive = source.get("archive") or {} if isinstance(source, dict) else {}
    artifact_status = meeting_artifact_status(artifacts)
    artifact_summary = meeting_artifact_summary(manifest, artifact_status)
    artifact_summary.update(
        {
            "speaker_turn_count": speaker_summary["turn_count"],
            "speaker_count": speaker_summary["speaker_count"],
            "speaker_labels": speaker_summary["speaker_labels"],
            "speaker_engine": speaker_summary["engine"],
        }
    )
    if spine_row:
        artifact_summary["transcript_chars"] = int(spine_row.get("full_text_chars") or len(str(spine_row.get("full_text") or transcript or "")))
    screenshots = meeting_screenshots_payload(safe_id, artifacts)
    return 200, with_child_source_metadata(
        {
        "schema_version": "suite-palimpsest-meeting-detail-v1",
        "meeting_id": safe_id,
        "manifest": str(manifest_path),
        "source": (source.get("path", "") if isinstance(source, dict) else "") or str(spine_row.get("source_path") or ""),
        "metadata": {
            "source_path": (source.get("path", "") if isinstance(source, dict) else "") or str(spine_row.get("source_path") or ""),
            "archive_path": archive.get("archive_path", "") if isinstance(archive, dict) else "",
            "original_path": archive.get("original_path", "") if isinstance(archive, dict) else "",
            "raw_archived": bool(source.get("raw_archived")) if isinstance(source, dict) else False,
            "updated_at": manifest.get("updated_at_local") or manifest.get("updated_at_utc") or str(spine_row.get("updated_at") or ""),
            "duration_sec": (source.get("metadata") or {}).get("duration_sec") if isinstance(source, dict) else None,
        },
        "artifacts": artifacts,
        "speaker": speaker_summary,
        "artifact_status": artifact_status,
        "output_targets": meeting_output_targets(artifacts),
        "artifact_summary": artifact_summary,
        "screenshots": screenshots,
        "status": manifest.get("status", "") if isinstance(manifest, dict) else "",
        "parallel_context": manifest.get("parallel_context", []) if isinstance(manifest, dict) else [],
        "transcript": transcript,
        "breakdown": breakdown,
        "latency": {
            "total_ms": _elapsed_ms(started),
            "screenshot_ms": screenshots.get("latency", {}).get("total_ms"),
            "transcript_chars": len(transcript),
            "breakdown_chars": len(breakdown),
            "source": "read_api.meeting_detail_payload",
        },
        },
        "meeting child artifact detail",
        MEETING_SOURCE_EXCEPTION,
    )


def meeting_output_targets(artifacts: dict[str, Any]) -> list[dict[str, Any]]:
    labels = {
        "compressed_proxy": "Compressed video",
        "smoke_proxy": "Smoke video",
        "audio_wav": "Audio",
        "transcript_text": "Transcript text",
        "speaker_transcript_text": "Speaker transcript",
        "speaker_turns_jsonl": "Speaker turns",
        "speaker_summary_json": "Speaker summary",
        "speaker_identity_notes_json": "Speaker identity notes",
        "meeting_breakdown_md": "Timeline breakdown",
        "screenshots_index": "Screenshot index",
    }
    targets = []
    for key, label in labels.items():
        value = str(artifacts.get(key) or "")
        if not value:
            continue
        path = Path(value)
        targets.append(
            {
                "key": key,
                "label": label,
                "path": value,
                "exists": path.exists(),
                "size_bytes": path.stat().st_size if path.exists() and path.is_file() else 0,
            }
        )
    return targets


def meeting_artifact_status(artifacts: dict[str, Any]) -> dict[str, Any]:
    required = ("compressed_proxy", "audio_wav", "transcript_text", "meeting_breakdown_md", "screenshots_index")
    status = {}
    missing = []
    for key in required:
        value = str(artifacts.get(key) or "")
        exists = bool(value) and Path(value).exists()
        status[key] = {"path": value, "exists": exists}
        if not exists:
            missing.append(key)
    status["missing_required"] = missing
    status["ok"] = not missing
    return status


def meeting_artifact_summary(manifest: dict[str, Any], artifact_status: dict[str, Any]) -> dict[str, Any]:
    artifacts = manifest.get("artifacts", {}) if isinstance(manifest, dict) else {}
    source = manifest.get("source", {}) if isinstance(manifest, dict) else {}
    metadata = source.get("metadata", {}) if isinstance(source, dict) else {}
    return {
        "duration_sec": metadata.get("duration_sec"),
        "source_size_bytes": metadata.get("size_bytes"),
        "compressed_proxy_size_bytes": _path_size(artifacts.get("compressed_proxy")),
        "audio_size_bytes": _path_size(artifacts.get("audio_wav")),
        "frame_count": int(artifacts.get("bucket_count") or 0),
        "selected_screenshots": int(artifacts.get("selected_screenshots") or 0),
        "transcript_chars": len(_read_text_limited(Path(str(artifacts.get("speaker_transcript_text") or artifacts.get("transcript_text") or "")), 10_000_000)),
        "ok": bool(artifact_status.get("ok")),
        "missing_required": artifact_status.get("missing_required", []),
    }


def meeting_screenshots_payload(meeting_id: str, artifacts: dict[str, Any]) -> dict[str, Any]:
    started = time.perf_counter()
    index_path = _resolve_meeting_path(artifacts.get("screenshots_index"), meeting_id)
    screenshots_dir = _resolve_meeting_path(artifacts.get("screenshots_dir") or artifacts.get("screenshots_mlx"), meeting_id)
    raw_items: list[Any] = []
    if index_path.exists() and index_path.is_file():
        payload = load_json(index_path, [])
        if isinstance(payload, list):
            raw_items = payload
        elif isinstance(payload, dict):
            for key in ("screenshots", "items", "frames"):
                value = payload.get(key)
                if isinstance(value, list):
                    raw_items = value
                    break
    if not raw_items and screenshots_dir.exists() and screenshots_dir.is_dir():
        raw_items = [{"path": str(path), "time": "", "start_sec": None} for path in sorted(screenshots_dir.rglob("*")) if path.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}]
    items = []
    for idx, item in enumerate(raw_items):
        if not isinstance(item, dict):
            continue
        raw_path = item.get("path") or item.get("file") or item.get("relative_path") or ""
        path = _resolve_meeting_path(raw_path, meeting_id)
        if not path.exists() and item.get("relative_path"):
            path = (MEETING_EXTRACTOR_ROOT / "library" / meeting_id / str(item.get("relative_path"))).resolve()
        items.append(
            {
                "index": int(item.get("interval_index") if item.get("interval_index") is not None else idx),
                "time": str(item.get("time") or ""),
                "start_sec": item.get("start_sec"),
                "path": str(path) if str(path) else str(raw_path or ""),
                "exists": path.exists() and path.is_file(),
                "size_bytes": path.stat().st_size if path.exists() and path.is_file() else 0,
                "detail": str(item.get("detail") or "")[:500],
                "ocr_excerpt": str(item.get("ocr_text") or "")[:500],
                "keywords": [str(value) for value in (item.get("keywords") or [])[:12]] if isinstance(item.get("keywords"), list) else [],
                "importance_score": item.get("importance_score"),
            }
        )
    items.sort(key=lambda row: (float(row["start_sec"]) if row.get("start_sec") is not None else float(row["index"]), row["index"]))
    return {
        "available": bool(items),
        "source_label": CHILD_SOURCE_LABEL,
        "surface_kind": "meeting artifact screenshot index",
        "index_path": str(index_path) if str(index_path) else "",
        "screenshots_dir": str(screenshots_dir) if str(screenshots_dir) else "",
        "count": len(items),
        "items": items,
        "latency": {"total_ms": _elapsed_ms(started), "source": "read_api.meeting_screenshots_payload"},
    }


def _path_size(value: Any) -> int:
    if not value:
        return 0
    path = Path(str(value))
    return path.stat().st_size if path.exists() and path.is_file() else 0


def _human_size(value: int) -> str:
    size = float(value)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024:
            return f"{size:.0f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"


def _read_text_limited(path: Path, limit: int) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore")[:limit]
    except OSError:
        return ""


def _action_health_summary(actions: list[dict[str, Any]]) -> dict[str, Any]:
    heavy_markers = ("meeting", "aichat", "x-collect", "finance", "annotation")
    latest_success: dict[str, dict[str, Any]] = {}
    latest_failure: dict[str, dict[str, Any]] = {}
    running_heavy = []
    by_type = Counter(str(action.get("action_type") or action.get("action_id") or "action") for action in actions)
    for action in actions:
        action_type = str(action.get("action_type") or action.get("action_id") or "action")
        compact = {
            "action_id": action.get("action_id"),
            "action_type": action_type,
            "display_name": action.get("display_name") or _action_display_name(action_type),
            "status": action.get("status"),
            "result": action.get("result"),
            "updated_at": action.get("live_updated_at") or action.get("updated_at"),
            "result_detail": action.get("result_detail") or "",
        }
        if str(action.get("status") or "") == "running" and any(marker in action_type for marker in heavy_markers):
            running_heavy.append(compact)
        if action.get("result") in {"ok", "completed_with_warnings"} or (action.get("status") == "finished" and action.get("result") in {"ok", None, ""}):
            latest_success.setdefault(action_type, compact)
        if action.get("result") == "failed" or action.get("error") or action.get("result_detail") and "failed" in str(action.get("result_detail")).lower():
            latest_failure.setdefault(action_type, compact)
    warning = ""
    if len(running_heavy) > 1:
        warning = f"{len(running_heavy)} heavy actions are running; avoid starting another long job until one finishes."
    return {
        "total": len(actions),
        "running": sum(1 for action in actions if str(action.get("status") or "") == "running"),
        "failed": sum(1 for action in actions if action.get("result") == "failed"),
        "by_type": dict(sorted(by_type.items())),
        "latest_success": latest_success,
        "latest_failure": latest_failure,
        "running_heavy": running_heavy,
        "parallel_warning": warning,
    }


def action_status_payload(params: dict[str, list[str]] | None = None) -> dict[str, Any]:
    started = time.perf_counter()
    params = params or {}
    detail = str((params.get("detail") or [""])[0]).lower() in {"1", "true", "yes", "full"}
    action_id = str((params.get("action_id") or [""])[0]).strip()
    limit = max(1, min(_int_param(params, "limit", 20), 200))
    canonical_progress, canonical_rows, canonical_meta = _canonical_action_progress_index(
        action_id=action_id,
        limit=max(limit, 200) if not action_id else 50,
    )
    queue_progress, queue_rows = _action_progress_index()
    paths = [path for path in ACTIONS_DIR.glob("*.json") if not path.name.endswith(".progress.json")]
    if action_id:
        paths = [path for path in paths if path.stem == action_id]
    canonical_subjects = {str(key) for key in canonical_progress if str(key)}
    all_legacy_actions = sorted(
        (_action_status(path, detail=detail or bool(action_id), queue_progress={**queue_progress, **canonical_progress}) for path in paths),
        key=lambda item: item["updated_at"],
        reverse=True,
    )
    legacy_by_id = {str(action.get("action_id") or ""): action for action in all_legacy_actions if str(action.get("action_id") or "")}
    canonical_rows = [_stale_canonical_action_row(_reconcile_action_row_with_legacy(row, legacy_by_id)) for row in canonical_rows]
    legacy_paths = [
        path for path in paths
        if not canonical_subjects or path.stem not in canonical_subjects
    ]
    legacy_path_ids = {path.stem for path in legacy_paths}
    all_actions = [action for action in all_legacy_actions if str(action.get("action_id") or "") in legacy_path_ids]
    action_ids = {str(action.get("action_id") or "") for action in all_actions}
    if action_id:
        if canonical_rows:
            all_actions = canonical_rows
        elif not all_actions and action_id in queue_progress:
            all_actions = [row for row in queue_rows if row.get("action_id") == action_id or row.get("queue_subject_action_id") == action_id]
    else:
        queue_only = [
            row for row in queue_rows
            if str(row.get("queue_subject_action_id") or row.get("action_id") or "") not in action_ids
            and str(row.get("action_id") or "") not in action_ids
            and str(row.get("queue_subject_action_id") or row.get("action_id") or "") not in canonical_subjects
            and str(row.get("action_id") or "") not in canonical_subjects
        ]
        all_actions.extend(canonical_rows)
        all_actions.extend(queue_only)
        all_actions.sort(key=lambda item: str(item.get("live_updated_at") or item.get("updated_at") or ""), reverse=True)
    total_available = len(all_actions)
    summary = _action_health_summary(all_actions)
    progress_coverage = _action_progress_coverage(all_actions)
    actions = all_actions
    if not action_id:
        actions = actions[:limit]
    return {
        "schema_version": "suite-palimpsest-actions-v1",
        "progress_contract_schema": "suite-action-progress-v1",
        "actions": actions,
        "summary": summary,
        "progress_coverage": progress_coverage,
        "orchestration_gate": {
            "status": "partial",
            "full_kafka_executor": False,
            "transport": "postgres_outbox",
            "kafka_ready": True,
            "canonical_rows_visible": len(canonical_rows),
            "queue_rows_visible": len(queue_rows),
            "source_of_truth": "suite_action and suite_action_event are canonical for new action progress; legacy action JSON/JSONL rows are fallback for historical gaps.",
            "canonical_status": canonical_meta,
            "missing_for_full_gate": [
                "not every historical direct action has a matching queue event",
                "Kafka/Redpanda producer acknowledgement does not prove external consumer execution",
                "media ingest is still a direct synchronous action; it records action JSON/progress but is not executed by a full Kafka worker",
            ],
        },
        "latency": {
            "total_ms": _elapsed_ms(started),
            "row_count": len(actions),
            "total_available": total_available,
            "has_more": bool(total_available > len(actions)),
            "limit": limit,
            "detail": detail,
            "source": "read_api.action_status_payload",
        },
    }


def _switchboard_slug(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", str(value or "").strip().lower()).strip("-")
    return slug


def _load_project_tree() -> dict[str, Any]:
    data = load_json(PROJECT_TREE_PATH, {"companies": [], "task_activity": {"global": {"total": 0}}})
    if not isinstance(data, dict):
        data = {"companies": []}
    data.setdefault("companies", [])
    return data


def _save_project_tree(data: dict[str, Any]) -> None:
    PROJECT_TREE_PATH.parent.mkdir(parents=True, exist_ok=True)
    data["generated_at"] = datetime.now(UTC).isoformat()
    PROJECT_TREE_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def switchboard_add_company(body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    name = str(body.get("name") or "").strip()
    if not name:
        return 400, {"error": "name is required"}
    tier = str(body.get("tier") or "none").strip().lower()
    if tier not in {"none", "primary", "secondary"}:
        tier = "none"
    slug = _switchboard_slug(name)
    if not slug:
        return 400, {"error": "name must contain at least one letter or digit"}
    company_id = f"company:{slug}"
    data = _load_project_tree()
    if any(c.get("company_id") == company_id for c in data["companies"]):
        return 409, {"error": "company already exists", "company_id": company_id}
    company = {
        "company_id": company_id,
        "name": name,
        "favorite_tier": tier,
        "status": "user_added",
        "source_kind": "switchboard_manual_add",
        "server_refs": [],
        "projects": [],
        "service_only_refs": [],
        "service_refs": [],
        "missing_service_refs": [],
        "tags": ["company", "user_added"],
        "counts": {
            "project_count": 0,
            "service_ref_count": 0,
            "service_only_count": 0,
            "server_ref_count": 0,
            "missing_service_ref_count": 0,
        },
    }
    data["companies"].append(company)
    _save_project_tree(data)
    return 200, {"status": "added", "company_id": company_id, "company": company}


def switchboard_add_project(body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    company_id = str(body.get("company_id") or "").strip()
    name = str(body.get("name") or "").strip()
    if not company_id:
        return 400, {"error": "company_id is required"}
    if not name:
        return 400, {"error": "name is required"}
    proj_slug = _switchboard_slug(name)
    if not proj_slug:
        return 400, {"error": "name must contain at least one letter or digit"}
    data = _load_project_tree()
    company = next((c for c in data["companies"] if c.get("company_id") == company_id), None)
    if company is None:
        return 404, {"error": "company not found", "company_id": company_id}
    company_slug = company_id.split(":", 1)[-1] or _switchboard_slug(company.get("name", ""))
    project_id = f"project:{company_slug}:{proj_slug}"
    company.setdefault("projects", [])
    existing = {p.get("project_id") for p in company["projects"]}
    existing |= {p.get("project_id") for p in company.get("service_only_refs", [])}
    if project_id in existing:
        return 409, {"error": "project already exists", "project_id": project_id}
    project = {
        "company_id": company_id,
        "project_id": project_id,
        "name": name,
        "source_kind": "switchboard_manual_add",
        "service_ids": [],
    }
    company["projects"].append(project)
    counts = company.setdefault("counts", {})
    counts["project_count"] = len(company["projects"])
    _save_project_tree(data)
    return 200, {"status": "added", "project_id": project_id, "company_id": company_id, "project": project}


def finance_tags_post(body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    source_record_id = str(body.get("source_record_id") or "").strip()
    finance_id = str(body.get("finance_id") or "").strip()
    palimpsest_id = str(body.get("palimpsest_id") or "").strip()
    action = str(body.get("action") or "add").strip().lower()
    tag = str(body.get("tag") or "").strip()
    incoming_tags = body.get("tags") if isinstance(body.get("tags"), list) else None
    if not any((source_record_id, finance_id, palimpsest_id)):
        return 400, {"error": "finance_id, palimpsest_id, or source_record_id is required"}
    if action == "add" and not tag:
        return 400, {"error": "tag is required"}
    where = []
    values: list[Any] = []
    if finance_id:
        where.append("finance_id = ?")
        values.append(finance_id)
    if palimpsest_id:
        where.append("palimpsest_id = ?")
        values.append(palimpsest_id)
    if source_record_id:
        where.append("source_record_id = ?")
        values.append(source_record_id)
    now = datetime.now(UTC).isoformat()
    with db_connect() as conn:
        row = conn.execute(
            f"SELECT finance_id, palimpsest_id, source_record_id, metadata_json FROM finances WHERE {' OR '.join(where)} LIMIT 1",
            values,
        ).fetchone()
        if row is None:
            return 404, {"error": "finance row not found"}
        meta = _json_payload(row["metadata_json"], {})
        if not isinstance(meta, dict):
            meta = {}
        current = _finance_metadata_tags(row["metadata_json"])
        if action == "clear":
            tags: list[str] = []
        elif action == "set" and incoming_tags is not None:
            tags = sorted({str(x).strip() for x in incoming_tags if str(x).strip()}, key=str.lower)
        else:
            tags = sorted({*current, tag}, key=str.lower)
        meta["user_tags"] = tags
        meta["user_tags_updated_at"] = now
        conn.execute(
            "UPDATE finances SET metadata_json = ?, updated_at = ? WHERE finance_id = ?",
            (json.dumps(meta, sort_keys=True), now, row["finance_id"]),
        )
        parent = conn.execute("SELECT tags_json FROM palimpsest WHERE palimpsest_id = ? LIMIT 1", (row["palimpsest_id"],)).fetchone()
        if parent is not None:
            parent_tags = _json_payload(parent["tags_json"], [])
            if not isinstance(parent_tags, list):
                parent_tags = []
            parent_tags = [
                item for item in parent_tags
                if not (isinstance(item, dict) and item.get("source_system") == "suite_finance_manual" and item.get("tag_key") == "tag")
            ]
            parent_tags.extend(
                {
                    "tag_key": "tag",
                    "tag_value": value[:240],
                    "tag_version": "v1",
                    "source_system": "suite_finance_manual",
                }
                for value in tags
            )
            conn.execute(
                "UPDATE palimpsest SET tags_json = ?, updated_at = ? WHERE palimpsest_id = ?",
                (json.dumps(parent_tags, sort_keys=True), now, row["palimpsest_id"]),
            )
        conn.commit()
        _touch_read_model_mutation_marker("finance_tags_saved", lane="finances", action_id=str(row["finance_id"] or ""))
        return 200, {
            "status": "saved",
            "finance_id": row["finance_id"],
            "palimpsest_id": row["palimpsest_id"],
            "source_record_id": row["source_record_id"],
            "tags": tags,
        }


def _gmail_metadata_tags(metadata_json: Any) -> list[str]:
    meta = _json_payload(metadata_json, {})
    raw = meta.get("user_tags") if isinstance(meta, dict) else []
    if not isinstance(raw, list):
        return []
    return sorted({str(tag).strip() for tag in raw if str(tag).strip()}, key=str.lower)


def _gmail_fetch_packet(msg_id: str) -> dict[str, Any]:
    """Fetch one message (format=full) via the existing gmail_pull machinery."""
    from backend.children.google.gmail_pull import fetch_compact_message
    from backend.children.google.oauth_inventory import refresh_if_needed

    token = refresh_if_needed()
    return fetch_compact_message(token, msg_id, include_body_text=True)


def gmail_pull_body_post(body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """On-demand body+attachments pull for one gmail child row."""
    gmail_message_id = str(body.get("gmail_message_id") or "").strip()
    gmail_id = str(body.get("gmail_id") or "").strip()
    source_record_id = str(body.get("source_record_id") or "").strip()
    if not any((gmail_message_id, gmail_id, source_record_id)):
        return 400, {"error": "gmail_message_id, gmail_id, or source_record_id is required"}
    where = []
    values: list[Any] = []
    if gmail_message_id:
        where.append("gmail_message_id = ?")
        values.append(gmail_message_id)
    if gmail_id:
        where.append("gmail_id = ?")
        values.append(gmail_id)
    if source_record_id:
        where.append("source_record_id = ?")
        values.append(source_record_id)
    now = datetime.now(UTC).isoformat()
    with db_connect() as conn:
        row = conn.execute(
            f"SELECT gmail_id, gmail_message_id, palimpsest_id, source_record_id, metadata_json FROM gmail WHERE {' OR '.join(where)} LIMIT 1",
            values,
        ).fetchone()
        if row is None:
            return 404, {"error": "gmail row not found"}
        msg_id = str(row["gmail_message_id"] or "").strip()
        if not msg_id:
            return 400, {"error": "row has no gmail_message_id to pull"}
        try:
            packet = _gmail_fetch_packet(msg_id)
        except Exception as error:  # noqa: BLE001 - surface token/network failure to the UI
            return 502, {"error": f"gmail pull failed: {error}"}
        meta = _json_payload(row["metadata_json"], {})
        if not isinstance(meta, dict):
            meta = {}
        existing = meta.get("gmail") if isinstance(meta.get("gmail"), dict) else {}
        meta["gmail"] = {**existing, **packet}
        meta["body_pulled_at"] = now
        conn.execute(
            "UPDATE gmail SET metadata_json = ?, updated_at = ? WHERE gmail_id = ?",
            (json.dumps(meta, sort_keys=True), now, row["gmail_id"]),
        )
        conn.commit()
        _touch_read_model_mutation_marker("gmail_body_pulled", lane="gmail", action_id=str(row["gmail_id"] or ""))
        return 200, {
            "status": "pulled",
            "gmail_id": row["gmail_id"],
            "gmail_message_id": msg_id,
            "body_chars": len(str(packet.get("body_text_sample") or "")),
            "attachment_count": int(packet.get("attachment_count") or 0),
            "metadata_json": json.dumps(meta, sort_keys=True),
        }


def gmail_refresh_post(body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """Fresh pull: fetch the newest N inbox message packets and update matching child rows."""
    import urllib.parse as _urlparse

    from backend.children.google.gmail_pull import api_get, fetch_compact_message
    from backend.children.google.oauth_inventory import refresh_if_needed

    limit = max(1, min(int(body.get("limit") or 25), 50))
    try:
        token = refresh_if_needed()
        listing = api_get(
            token,
            "https://gmail.googleapis.com/gmail/v1/users/me/messages?"
            + _urlparse.urlencode({"maxResults": str(limit)}),
        )
    except Exception as error:  # noqa: BLE001
        return 502, {"error": f"gmail list failed: {error}"}
    ids = [str(item.get("id") or "") for item in listing.get("messages", []) or [] if item.get("id")]
    now = datetime.now(UTC).isoformat()
    updated = 0
    missing_rows = 0
    failed = 0
    with db_connect() as conn:
        for msg_id in ids:
            row = conn.execute(
                "SELECT gmail_id, metadata_json FROM gmail WHERE gmail_message_id = ? LIMIT 1",
                (msg_id,),
            ).fetchone()
            if row is None:
                missing_rows += 1
                continue
            try:
                packet = fetch_compact_message(token, msg_id, include_body_text=True)
            except Exception:  # noqa: BLE001 - keep refreshing the rest
                failed += 1
                continue
            meta = _json_payload(row["metadata_json"], {})
            if not isinstance(meta, dict):
                meta = {}
            existing = meta.get("gmail") if isinstance(meta.get("gmail"), dict) else {}
            meta["gmail"] = {**existing, **packet}
            meta["body_pulled_at"] = now
            conn.execute(
                "UPDATE gmail SET metadata_json = ?, updated_at = ? WHERE gmail_id = ?",
                (json.dumps(meta, sort_keys=True), now, row["gmail_id"]),
            )
            updated += 1
        conn.commit()
    if updated:
        _touch_read_model_mutation_marker("gmail_refreshed", lane="gmail", action_id=f"refresh-{updated}")
    return 200, {
        "status": "refreshed",
        "listed": len(ids),
        "updated": updated,
        "not_in_child_table": missing_rows,
        "failed": failed,
    }


def gmail_tags_post(body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    source_record_id = str(body.get("source_record_id") or "").strip()
    gmail_id = str(body.get("gmail_id") or "").strip()
    palimpsest_id = str(body.get("palimpsest_id") or "").strip()
    action = str(body.get("action") or "add").strip().lower()
    tag = str(body.get("tag") or "").strip()
    incoming_tags = body.get("tags") if isinstance(body.get("tags"), list) else None
    if not any((source_record_id, gmail_id, palimpsest_id)):
        return 400, {"error": "gmail_id, palimpsest_id, or source_record_id is required"}
    if action == "add" and not tag:
        return 400, {"error": "tag is required"}
    where = []
    values: list[Any] = []
    if gmail_id:
        where.append("gmail_id = ?")
        values.append(gmail_id)
    if palimpsest_id:
        where.append("palimpsest_id = ?")
        values.append(palimpsest_id)
    if source_record_id:
        where.append("source_record_id = ?")
        values.append(source_record_id)
    now = datetime.now(UTC).isoformat()
    with db_connect() as conn:
        row = conn.execute(
            f"SELECT gmail_id, palimpsest_id, source_record_id, metadata_json FROM gmail WHERE {' OR '.join(where)} LIMIT 1",
            values,
        ).fetchone()
        if row is None:
            return 404, {"error": "gmail row not found"}
        meta = _json_payload(row["metadata_json"], {})
        if not isinstance(meta, dict):
            meta = {}
        current = _gmail_metadata_tags(row["metadata_json"])
        if action == "clear":
            tags: list[str] = []
        elif action == "set" and incoming_tags is not None:
            tags = sorted({str(x).strip() for x in incoming_tags if str(x).strip()}, key=str.lower)
        else:
            tags = sorted({*current, tag}, key=str.lower)
        meta["user_tags"] = tags
        meta["user_tags_updated_at"] = now
        conn.execute(
            "UPDATE gmail SET metadata_json = ?, updated_at = ? WHERE gmail_id = ?",
            (json.dumps(meta, sort_keys=True), now, row["gmail_id"]),
        )
        parent = conn.execute("SELECT tags_json FROM palimpsest WHERE palimpsest_id = ? LIMIT 1", (row["palimpsest_id"],)).fetchone()
        if parent is not None:
            parent_tags = _json_payload(parent["tags_json"], [])
            if not isinstance(parent_tags, list):
                parent_tags = []
            parent_tags = [
                item for item in parent_tags
                if not (isinstance(item, dict) and item.get("source_system") == "suite_gmail_manual" and item.get("tag_key") == "tag")
            ]
            parent_tags.extend(
                {
                    "tag_key": "tag",
                    "tag_value": value[:240],
                    "tag_version": "v1",
                    "source_system": "suite_gmail_manual",
                }
                for value in tags
            )
            conn.execute(
                "UPDATE palimpsest SET tags_json = ?, updated_at = ? WHERE palimpsest_id = ?",
                (json.dumps(parent_tags, sort_keys=True), now, row["palimpsest_id"]),
            )
        conn.commit()
        _touch_read_model_mutation_marker("gmail_tags_saved", lane="gmail", action_id=str(row["gmail_id"] or ""))
        return 200, {
            "status": "saved",
            "gmail_id": row["gmail_id"],
            "palimpsest_id": row["palimpsest_id"],
            "source_record_id": row["source_record_id"],
            "tags": tags,
        }


def _request_path_value(value: Any) -> str:
    text = str(value or "").strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in {"'", '"'}:
        text = text[1:-1].strip()
    if text.startswith("file://"):
        parsed = urlparse(text)
        text = unquote(parsed.path or "")
    elif "\\" in text or any(quote_char in text for quote_char in ("'", '"')):
        try:
            parts = shlex.split(text)
            if len(parts) == 1 and parts[0]:
                text = parts[0]
        except ValueError:
            pass
    return text


def _request_path_values(value: Any) -> list[str]:
    text = str(value or "").strip()
    if not text:
        return []
    parts = [item.strip() for item in text.splitlines() if item.strip()]
    if len(parts) == 1:
        parts = [
            item.strip()
            for item in re.split(r"\s+(?=(?:/Users/|/Volumes/|/private/|file:///|~/))", parts[0])
            if item.strip()
        ]
    if len(parts) == 1 and any(ch in parts[0] for ch in ("'", '"')):
        try:
            shell_parts = [item.strip() for item in shlex.split(parts[0]) if item.strip()]
            if len(shell_parts) > 1:
                parts = shell_parts
        except ValueError:
            pass
    return [_request_path_value(item) for item in parts if _request_path_value(item)]


def _media_ingest_source_defaults(path: Path, body: dict[str, Any]) -> tuple[str, str, str, list[str]]:
    explicit_row_type = str(body.get("row_type") or "").strip()
    explicit_lane = str(body.get("source_lane_id") or "").strip()
    explicit_provider = str(body.get("source_provider") or "").strip()
    name = path.name.lower()
    path_text = str(path).lower()
    proofish = (
        name.startswith("screenshot")
        or "screenshot" in name
        or "/agent-ops/proof/" in path_text
    )
    row_type = explicit_row_type or ("desktop_screenshot" if proofish else "media")
    source_lane_id = explicit_lane or ("screenshots" if row_type == "desktop_screenshot" else "media_library")
    source_provider = explicit_provider or "media_ingest"
    tags = [str(tag).strip() for tag in (body.get("tags") if isinstance(body.get("tags"), list) else []) if str(tag).strip()]
    if row_type == "desktop_screenshot":
        for tag in ("screenshot", "macos"):
            if tag not in tags:
                tags.append(tag)
    return row_type, source_lane_id, source_provider, tags


def _write_media_action_progress(
    payload: dict[str, Any],
    *,
    stage: str,
    percent: int,
    progress_status: str,
    current_item: str = "",
    completed: int = 0,
    total: int = 3,
    failed: int = 0,
    result: str = "",
    result_detail: str = "",
    media_result: dict[str, Any] | None = None,
    sync_result: dict[str, Any] | None = None,
    terminal: bool = False,
) -> None:
    now = datetime.now(UTC).isoformat()
    progress = {
        "schema_version": "suite-action-progress-v1",
        "action_id": payload["action_id"],
        "action_type": payload["action_type"],
        "lane": "media",
        "table": "media",
        "stage": stage,
        "phase": stage,
        "status": progress_status,
        "percent": max(0, min(100, int(percent))),
        "progress_pct": max(0, min(100, int(percent))),
        "done": int(completed),
        "total": int(total),
        "counts": {"completed": int(completed), "total": int(total), "failed": int(failed)},
        "current_item": current_item,
        "updated_at": now,
    }
    if failed:
        progress["failures"] = {"count": int(failed), "summary": result_detail[:500]}
    payload["progress"] = progress
    payload["updated_at"] = now
    if terminal:
        payload["status"] = "finished"
    if result:
        payload["result"] = result
    if result_detail:
        payload["result_detail"] = result_detail
    if media_result is not None:
        payload["media_result"] = media_result
    if sync_result is not None:
        payload["sync_result"] = sync_result
    progress_path_text = str(payload.get("progress_path") or "")
    if progress_path_text:
        progress_path = Path(progress_path_text)
        try:
            progress_path.write_text(json.dumps(progress, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        except OSError:
            pass
    _write_action(payload)


def _append_action_log(path: Path, text: str) -> None:
    if not text:
        return
    with path.open("a", encoding="utf-8") as handle:
        handle.write(text)
        if not text.endswith("\n"):
            handle.write("\n")


def _media_action_result_detail(media: dict[str, Any], sync_result: dict[str, Any]) -> str:
    title = str(media.get("title") or media.get("id") or "media")
    width = int(media.get("image_width") or 0)
    height = int(media.get("image_height") or 0)
    original = int(media.get("original_size_bytes") or 0)
    stored = int(media.get("stored_size_bytes") or 0)
    saved_pct = media.get("saved_pct")
    size_part = f"{width}x{height}, {original} -> {stored} bytes"
    if saved_pct is not None:
        size_part += f", {saved_pct}% smaller"
    sync_part = (
        f"sync inserted {int(sync_result.get('inserted') or 0)}, "
        f"updated {int(sync_result.get('updated') or 0)}, "
        f"skipped {int(sync_result.get('skipped') or 0)}"
    )
    errors = sync_result.get("errors") if isinstance(sync_result.get("errors"), list) else []
    warning = f"; warnings: {'; '.join(str(item) for item in errors[:2])[:240]}" if errors else ""
    return f"stored {title}; {size_part}; {sync_part}{warning}"


def _media_sync_failed(sync_result: dict[str, Any], proc: subprocess.CompletedProcess[str]) -> str:
    if not sync_result:
        return (proc.stderr or proc.stdout or "media sync returned unreadable output")[-500:]
    status = str(sync_result.get("status") or "").lower()
    if proc.returncode != 0:
        return (str(sync_result.get("error_summary") or "") or (proc.stderr or proc.stdout or "media sync failed"))[-500:]
    if status in {"error", "blocked", "failed"}:
        return str(sync_result.get("error_summary") or sync_result.get("blocker") or status)[:500]
    return ""


def _media_ingest_paths_from_body(body: dict[str, Any]) -> list[str]:
    raw_values: list[Any] = []
    for key in ("paths", "list"):
        value = body.get(key)
        if isinstance(value, list):
            for item in value:
                raw_values.extend(_request_path_values(item))
        elif isinstance(value, str) and value.strip():
            raw_values.extend(_request_path_values(value))
    text_value = body.get("text")
    if isinstance(text_value, str) and text_value.strip():
        raw_values.extend(_request_path_values(text_value))
    if not raw_values:
        path_value = body.get("path")
        if isinstance(path_value, list):
            for item in path_value:
                raw_values.extend(_request_path_values(item))
        elif isinstance(path_value, str):
            raw_values.extend(_request_path_values(path_value))
        else:
            raw_values.append(path_value or "")
    paths: list[str] = []
    for value in raw_values:
        text = _request_path_value(value)
        if text and text not in paths:
            paths.append(text)
    return paths


def _media_ingest_single_action(body: dict[str, Any], source_text: str) -> tuple[int, dict[str, Any]]:
    source_text = _request_path_value(body.get("path") or "")
    if not source_text:
        return 400, {"error": "path is required"}
    raw = Path(source_text).expanduser()
    row_type, source_lane_id, source_provider, tags = _media_ingest_source_defaults(raw, body)
    description = str(body.get("description") or body.get("reason") or "").strip()
    quality = body.get("quality", 92)
    try:
        quality = max(1, min(100, int(quality)))
    except (TypeError, ValueError):
        quality = 92
    lossless_value = body.get("lossless")
    lossless = lossless_value if isinstance(lossless_value, bool) else str(lossless_value or "").strip().lower() in {"1", "true", "yes", "on"}
    clear_value = body.get("clear_source")
    clear_source = clear_value if isinstance(clear_value, bool) else str(clear_value or "").strip().lower() in {"1", "true", "yes", "on"}
    action_id = f"media-ingest-{uuid.uuid4().hex[:10]}"
    ACTIONS_DIR.mkdir(parents=True, exist_ok=True)
    out_path = ACTIONS_DIR / f"{action_id}.out.log"
    err_path = ACTIONS_DIR / f"{action_id}.err.log"
    progress_path = ACTIONS_DIR / f"{action_id}.progress.json"
    suite_python = str(SUITE_PYTHON if SUITE_PYTHON.exists() else "python3")
    cmd = [suite_python, str(MEDIA_INGEST), "--path", str(raw)]
    if description:
        cmd.extend(["--description", description])
    for tag in tags:
        cmd.extend(["--tag", tag])
    cmd.extend([
        "--row-type", row_type,
        "--source-lane-id", source_lane_id,
        "--source-provider", source_provider,
        "--quality", str(quality),
    ])
    if lossless:
        cmd.append("--lossless")
    if clear_source:
        cmd.append("--clear-source")
    now = datetime.now(UTC).isoformat()
    payload: dict[str, Any] = {
        "action_id": action_id,
        "action_type": "media-ingest",
        "status": "running",
        "pid": os.getpid(),
        "command": cmd,
        "cwd": str(ROOT),
        "created_at": now,
        "updated_at": now,
        "stdout": str(out_path),
        "stderr": str(err_path),
        "progress_path": str(progress_path),
        "metadata": {
            "source": str(raw),
            "requested_path": source_text,
            "row_type": row_type,
            "source_lane_id": source_lane_id,
            "source_provider": source_provider,
            "quality": quality,
            "lossless": lossless,
            "tags": tags,
            "process_scope": "read_api_synchronous_request",
        },
    }
    _write_media_action_progress(
        payload,
        stage="validate source",
        percent=5,
        progress_status="running",
        current_item=str(raw),
        completed=0,
    )
    if not raw.exists() or not raw.is_file():
        detail = f"path does not exist: {raw}"
        _append_action_log(err_path, json.dumps({"status": "error", "error": detail, "path": str(raw)}, sort_keys=True))
        _write_media_action_progress(
            payload,
            stage="failed",
            percent=100,
            progress_status="failed",
            current_item=str(raw),
            completed=0,
            failed=1,
            result="failed",
            result_detail=detail,
            terminal=True,
        )
        return 400, {"error": detail, "path": str(raw), "action_id": action_id, "action": payload}
    _write_media_action_progress(
        payload,
        stage="compress source",
        percent=35,
        progress_status="running",
        current_item=str(raw),
        completed=1,
    )
    proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True)
    _append_action_log(out_path, proc.stdout or "")
    _append_action_log(err_path, proc.stderr or "")
    media = _json_tail_object(proc.stdout)
    if proc.returncode != 0 or not media or media.get("error"):
        detail = str(media.get("error") or (proc.stderr or proc.stdout or "media ingest failed"))[-500:]
        _write_media_action_progress(
            payload,
            stage="failed",
            percent=100,
            progress_status="failed",
            current_item=str(raw),
            completed=1,
            failed=1,
            result="failed",
            result_detail=detail,
            media_result=media if media else None,
            terminal=True,
        )
        return 500, {"error": "media ingest failed", "detail": detail, "path": str(raw), "action_id": action_id, "media": media}
    _write_media_action_progress(
        payload,
        stage="sync media table",
        percent=70,
        progress_status="running",
        current_item=str(media.get("id") or raw),
        completed=2,
        media_result=media,
    )
    sync_cmd = [suite_python, str(SUITE_DATA_SYNC), "sync", "--table", "media", "--json"]
    sync_proc = subprocess.run(sync_cmd, cwd=str(ROOT), capture_output=True, text=True)
    _append_action_log(out_path, sync_proc.stdout or "")
    _append_action_log(err_path, sync_proc.stderr or "")
    sync_result = _json_tail_object(sync_proc.stdout)
    sync_error = _media_sync_failed(sync_result, sync_proc)
    result_status = "failed" if sync_error else ("completed_with_warnings" if str(sync_result.get("status") or "") == "ok_with_errors" else "ok")
    result_detail = sync_error or _media_action_result_detail(media, sync_result)
    _write_media_action_progress(
        payload,
        stage="failed" if sync_error else "complete",
        percent=100,
        progress_status="failed" if sync_error else "completed",
        current_item=str(media.get("id") or raw),
        completed=2 if sync_error else 3,
        failed=1 if sync_error else 0,
        result=result_status,
        result_detail=result_detail,
        media_result=media,
        sync_result=sync_result,
        terminal=True,
    )
    _touch_read_model_mutation_marker("media_ingest_finished", lane="media", action_id=action_id)
    response_status = 500 if sync_error else 200
    response = {
        "status": "ingested" if not sync_error else "sync_failed",
        "action_id": action_id,
        "media": media,
        "sync": sync_result,
        "action": {
            "action_id": action_id,
            "action_type": payload["action_type"],
            "status": payload["status"],
            "result": payload.get("result"),
            "result_detail": payload.get("result_detail"),
            "progress": payload.get("progress"),
            "stdout": str(out_path),
            "stderr": str(err_path),
        },
    }
    if sync_error:
        response["error"] = "media sync failed"
        response["detail"] = sync_error
    return response_status, response


def _media_screenshot_roots_from_body(body: dict[str, Any]) -> list[str]:
    raw_roots: list[Any] = []
    value = body.get("roots")
    if isinstance(value, list):
        raw_roots.extend(value)
    elif isinstance(value, str) and value.strip():
        raw_roots.extend(_request_path_values(value))
    root_value = body.get("root")
    if isinstance(root_value, list):
        raw_roots.extend(root_value)
    elif isinstance(root_value, str) and root_value.strip():
        raw_roots.extend(_request_path_values(root_value))
    if not raw_roots:
        raw_roots.append(str(MEDIA_INBOX))
    roots: list[str] = []
    for item in raw_roots:
        text = _request_path_value(item)
        if text and text not in roots:
            roots.append(text)
    return roots


def _media_ingest_screenshot_batch_action(body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    roots = _media_screenshot_roots_from_body(body)
    recursive_value = body.get("recursive")
    recursive = recursive_value if isinstance(recursive_value, bool) else str(recursive_value or "").strip().lower() in {"1", "true", "yes", "on"}
    quality = body.get("quality", 100)
    try:
        quality = max(1, min(100, int(quality)))
    except (TypeError, ValueError):
        quality = 100
    lossless_value = body.get("lossless")
    lossless = True if lossless_value is None else (lossless_value if isinstance(lossless_value, bool) else str(lossless_value or "").strip().lower() in {"1", "true", "yes", "on"})
    clear_value = body.get("clear_source")
    clear_source = True if clear_value is None else (clear_value if isinstance(clear_value, bool) else str(clear_value or "").strip().lower() in {"1", "true", "yes", "on"})
    action_id = f"media-screenshots-{uuid.uuid4().hex[:10]}"
    ACTIONS_DIR.mkdir(parents=True, exist_ok=True)
    out_path = ACTIONS_DIR / f"{action_id}.out.log"
    err_path = ACTIONS_DIR / f"{action_id}.err.log"
    progress_path = ACTIONS_DIR / f"{action_id}.progress.json"
    suite_python = str(SUITE_PYTHON if SUITE_PYTHON.exists() else "python3")
    cmd = [suite_python, str(MEDIA_INGEST), "--batch-screenshots", "--quality", str(quality)]
    for root in roots:
        cmd.extend(["--root", root])
    if recursive:
        cmd.append("--recursive")
    if lossless:
        cmd.append("--lossless")
    if clear_source:
        cmd.append("--clear-source")
    now = datetime.now(UTC).isoformat()
    payload: dict[str, Any] = {
        "action_id": action_id,
        "action_type": "media-screenshot-batch",
        "status": "running",
        "pid": os.getpid(),
        "command": cmd,
        "cwd": str(ROOT),
        "created_at": now,
        "updated_at": now,
        "stdout": str(out_path),
        "stderr": str(err_path),
        "progress_path": str(progress_path),
        "metadata": {
            "roots": roots,
            "recursive": recursive,
            "row_type": "desktop_screenshot",
            "source_lane_id": "screenshots",
            "source_provider": "macos_screenshot_batch",
            "quality": quality,
            "lossless": lossless,
            "clear_source": clear_source,
            "process_scope": "read_api_synchronous_request",
        },
    }
    _write_media_action_progress(
        payload,
        stage="scan screenshots",
        percent=20,
        progress_status="running",
        current_item=", ".join(roots),
        completed=0,
        total=3,
    )
    proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True)
    _append_action_log(out_path, proc.stdout or "")
    _append_action_log(err_path, proc.stderr or "")
    batch = _json_tail_object(proc.stdout)
    if proc.returncode != 0 or not batch or batch.get("status") == "failed":
        detail = str(batch.get("error") or batch.get("failures") or (proc.stderr or proc.stdout or "screenshot batch ingest failed"))[-500:]
        _write_media_action_progress(
            payload,
            stage="failed",
            percent=100,
            progress_status="failed",
            current_item=", ".join(roots),
            completed=1,
            failed=int(batch.get("failed") or 1) if batch else 1,
            result="failed",
            result_detail=detail,
            media_result=batch if batch else None,
            terminal=True,
        )
        return 500, {"error": "screenshot batch ingest failed", "detail": detail, "action_id": action_id, "batch": batch}
    _write_media_action_progress(
        payload,
        stage="sync media table",
        percent=70,
        progress_status="running",
        current_item=str(batch.get("media_index") or "media-index.jsonl"),
        completed=2,
        total=3,
        media_result=batch,
    )
    sync_cmd = [suite_python, str(SUITE_DATA_SYNC), "sync", "--table", "media", "--json"]
    sync_proc = subprocess.run(sync_cmd, cwd=str(ROOT), capture_output=True, text=True)
    _append_action_log(out_path, sync_proc.stdout or "")
    _append_action_log(err_path, sync_proc.stderr or "")
    sync_result = _json_tail_object(sync_proc.stdout)
    sync_error = _media_sync_failed(sync_result, sync_proc)
    result_detail = sync_error or (
        f"indexed {int(batch.get('new') or 0)} new screenshots, "
        f"{int(batch.get('existing') or 0)} already indexed; "
        f"cleared source={bool(batch.get('clear_source'))}; "
        f"sync inserted {int(sync_result.get('inserted') or 0)}, "
        f"updated {int(sync_result.get('updated') or 0)}, "
        f"skipped {int(sync_result.get('skipped') or 0)}"
    )
    _write_media_action_progress(
        payload,
        stage="failed" if sync_error else "complete",
        percent=100,
        progress_status="failed" if sync_error else "completed",
        current_item=str(batch.get("media_index") or "media-index.jsonl"),
        completed=2 if sync_error else 3,
        total=3,
        failed=int(batch.get("failed") or 0) + (1 if sync_error else 0),
        result="sync_failed" if sync_error else ("completed_with_warnings" if int(batch.get("failed") or 0) else "ok"),
        result_detail=result_detail,
        media_result=batch,
        sync_result=sync_result,
        terminal=True,
    )
    _touch_read_model_mutation_marker("media_screenshot_batch_finished", lane="media", action_id=action_id)
    response_status = 500 if sync_error else (207 if int(batch.get("failed") or 0) else 200)
    response = {
        "status": "ingested" if not sync_error else "sync_failed",
        "action_id": action_id,
        "batch": batch,
        "sync": sync_result,
        "action": {
            "action_id": action_id,
            "action_type": payload["action_type"],
            "status": payload["status"],
            "result": payload.get("result"),
            "result_detail": payload.get("result_detail"),
            "progress": payload.get("progress"),
            "stdout": str(out_path),
            "stderr": str(err_path),
        },
    }
    if sync_error:
        response["error"] = "media sync failed"
        response["detail"] = sync_error
    return response_status, response


def _media_ingest_action(body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    mode = str(body.get("mode") or body.get("source") or "").strip().lower()
    batch_requested = bool(body.get("batch_screenshots") or body.get("all_screenshots")) or mode in {"screenshots", "macos_screenshots"}
    if batch_requested:
        return _media_ingest_screenshot_batch_action(body)
    paths = _media_ingest_paths_from_body(body)
    if not paths:
        return 400, {"error": "path is required"}
    if len(paths) == 1:
        single_body = {**body, "path": paths[0]}
        return _media_ingest_single_action(single_body, paths[0])
    results = []
    ok_count = 0
    failed_count = 0
    for path_text in paths:
        single_body = {**body, "path": path_text}
        code, payload = _media_ingest_single_action(single_body, path_text)
        if 200 <= code < 300:
            ok_count += 1
        else:
            failed_count += 1
        results.append({
            "path": path_text,
            "status_code": code,
            "status": payload.get("status") or ("failed" if code >= 400 else "ok"),
            "action_id": payload.get("action_id"),
            "media": payload.get("media"),
            "sync": payload.get("sync"),
            "action": payload.get("action"),
            "error": payload.get("error") or "",
            "detail": payload.get("detail") or "",
        })
    status_code = 207 if ok_count and failed_count else (200 if ok_count else 400)
    if failed_count and not ok_count and any(int(item.get("status_code") or 0) >= 500 for item in results):
        status_code = 500
    return status_code, {
        "status": "ingested" if not failed_count else ("partial" if ok_count else "failed"),
        "count": len(results),
        "ok": ok_count,
        "failed": failed_count,
        "results": results,
        "action_ids": [str(item.get("action_id") or "") for item in results if item.get("action_id")],
    }


def action_post_payload(path: str, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    if path == "/api/openrouter/config":
        return openrouter_config_post(body)
    if path == "/api/gemini/config":
        return gemini_config_post(body)
    if path == "/api/rag/transfer":
        return rag_transfer_post(body)
    if path == "/api/finance/tags":
        return finance_tags_post(body)
    if path == "/api/gmail/tags":
        return gmail_tags_post(body)
    if path == "/api/gmail/pull-body":
        return gmail_pull_body_post(body)
    if path == "/api/gmail/refresh":
        return gmail_refresh_post(body)
    if path == "/api/annotation/profile":
        return annotation_profile_post(body)
    if path == "/api/annotation/run":
        return annotation_run_post(body)
    if path == "/api/annotation/cancel":
        return annotation_cancel_post(body)
    if path == "/api/annotation/spend-config":
        return annotation_spend_config_post(body)
    if path == "/api/annotation/cap":
        return annotation_spend_config_post(body)
    if path == "/api/switchboard/company/add":
        return switchboard_add_company(body)
    if path == "/api/switchboard/project/add":
        return switchboard_add_project(body)
    if path == "/api/palimpsest/actions/open-target":
        target = str(body.get("target") or "").strip()
        if not target:
            return 400, {"error": "target is required"}
        if target.startswith(("https://", "http://")):
            subprocess.Popen(["open", target], start_new_session=True)
            return 200, {"status": "opened", "target": target}
        local = Path(target).expanduser()
        if not local.exists():
            return 404, {"error": "target does not exist", "target": str(local)}
        subprocess.Popen(["open", str(local)], start_new_session=True)
        return 200, {"status": "opened", "target": str(local)}
    if path == "/api/palimpsest/actions/meeting/start":
        source = str(body.get("path") or "").strip()
        if not source:
            return 400, {"error": "path is required"}
        return _start_action(
            "meeting-extract",
            [
                "python3",
                str(MEETING_BRIC),
                "ingest",
                "--input",
                source,
                "--compression-mode",
                "fast-hevc",
                "--diarize",
            ],
            MEETING_EXTRACTOR_ROOT,
            {"source": source},
        )
    if path == "/api/palimpsest/actions/meeting/scan-inbox":
        return _start_action(
            "meeting-scan-inbox",
            [
                "python3",
                str(MEETING_BRIC),
                "ingest",
                "--latest-inbox",
                "--compression-mode",
                "fast-hevc",
                "--diarize",
            ],
            MEETING_EXTRACTOR_ROOT,
            {"source": str(MEETING_INBOX), "selection": "latest_meeting_inbox_video"},
        )
    if path == "/api/palimpsest/actions/x/sync":
        return _start_action(
            "x-collect-fresh",
            [str(SUITE_PYTHON if SUITE_PYTHON.exists() else "python3"), str(SUITE_X_COLLECT_SYNC), "--max-posts", "100", "--no-discover"],
            ROOT,
            {"source": "twit", "tool_root": str(TWIT_ROOT)},
        )
    if path == "/api/palimpsest/actions/finance/sync":
        return _start_action(
            "finance-sync",
            [str(SUITE_PYTHON if SUITE_PYTHON.exists() else "python3"), str(SUITE_DATA_SYNC), "sync", "--table", "finances", "--json"],
            ROOT,
            {"source": "unionbank_service", "tool_root": str(FINANCE_PROVIDER_ROOT), "active_extractor": "liteparse_v2"},
        )
    if path == "/api/palimpsest/actions/finance/validate-liteparse":
        return _start_action(
            "finance-validate-liteparse",
            [str(SUITE_PYTHON if SUITE_PYTHON.exists() else "python3"), str(FINANCE_TOOLS), "validate-liteparse", "--json"],
            ROOT,
            {"source": "unionbank_service", "tool_root": str(FINANCE_PROVIDER_ROOT), "active_extractor": "liteparse_v2"},
        )
    if path == "/api/palimpsest/actions/finance/extract":
        source = str(body.get("path") or "").strip()
        password = str(body.get("password") or "").strip()
        password_source = "typed"
        if not password:
            password = _finance_provider_default_password()
            password_source = "provider_default" if password else "typed"
        if not source:
            return 400, {"error": "path is required"}
        if not password:
            return 400, {"error": "password is required for this run only"}
        return _start_action(
            "finance-extract",
            [
                str(SUITE_PYTHON if SUITE_PYTHON.exists() else "python3"),
                str(FINANCE_TOOLS),
                "extract",
                "--path",
                source,
                "--account-hint",
                str(body.get("account_hint") or "default"),
                "--group-id",
                str(body.get("group_id") or "suite-finance"),
                "--json",
            ],
            ROOT,
            {"source": source, "tool_root": str(FINANCE_PROVIDER_ROOT), "active_extractor": "liteparse_v2", "password_stored": False, "password_source": password_source},
            env={"FINANCE_PDF_PASSWORD": password},
        )
    if path == "/api/palimpsest/actions/aichat/local-pull":
        root = Path(str(body.get("path") or Path.home() / "Downloads")).expanduser()
        if not root.exists():
            return 400, {"error": "export root does not exist", "path": str(root)}
        return _start_ai_chat_action(root)
    if path == "/api/palimpsest/actions/aichat/add-export-root":
        root = Path(str(body.get("path") or "")).expanduser()
        if not root.exists():
            return 400, {"error": "export root does not exist", "path": str(root)}
        return _start_ai_chat_action(root)
    if path == "/api/palimpsest/actions/aichat/dot47-pull":
        return 403, {"status": "blocked", "reason": ".47 pull is human-gated; local pull is open."}
    if path == "/api/palimpsest/actions/gmail/pull-sync":
        limit = max(1, min(int(body.get("limit") or 1000), 10000))
        body_text_flag = "" if bool(body.get("include_body_text")) else " --no-body-text"
        workers = max(1, min(int(body.get("workers") or 8), 16))
        cmd_text = (
            f"{shlex.quote(str(SUITE_PYTHON if SUITE_PYTHON.exists() else 'python3'))} "
            f"{shlex.quote(str(ROOT / 'backend' / 'children' / 'google' / 'gmail_pull.py'))} messages "
            f"--limit {limit}{body_text_flag} --workers {workers} && "
            f"{shlex.quote(str(SUITE_PYTHON if SUITE_PYTHON.exists() else 'python3'))} "
            f"{shlex.quote(str(ROOT / 'backend' / 'sync' / 'manager.py'))} sync --table gmail"
        )
        return _start_action(
            "gmail-pull-sync",
            ["bash", "-lc", cmd_text],
            ROOT,
            {"source": "gmail_api", "limit": limit, "workers": workers, "include_body_text": bool(body.get("include_body_text"))},
        )
    if path == "/api/palimpsest/actions/media/ingest":
        return _media_ingest_action(body)
    return 404, {"error": "not found", "path": path}


def source_refs_payload() -> dict[str, Any]:
    if suite_db.is_postgres():
        payload = load_json(SOURCE_REFS_PATH, {"summary": {}, "refs": []})
        return {
            **postgres_node_meta(str(payload.get("generated_at") or "")),
            "summary": payload.get("summary", {}),
            "refs": _safe_source_refs(payload.get("refs", []) or []),
            "freshness": freshness_for_path(SOURCE_REFS_PATH),
        }
    with db_connect() as conn:
        row = payload_row(conn, "source_refs")
        refs = source_refs_from_db(conn)
        return {
            **_node_meta(conn, row),
            "summary": (row["payload"] or {}).get("summary", {}),
            "refs": _safe_source_refs(refs),
            "freshness": row["freshness"],
        }


def _safe_source_refs(refs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    safe_refs = []
    for ref in refs:
        shape = ref.get("shape", {}) or {}
        safe_refs.append(
            {
                "category": ref.get("category", ""),
                "system": ref.get("system", ""),
                "exists": bool(ref.get("exists")),
                "privacy": ref.get("privacy", ""),
                "transfer_status": ref.get("transfer_status", ""),
                "prompt_use_policy": ref.get("prompt_use_policy", ""),
                "raw_content_committed": bool(ref.get("raw_content_committed", False)),
                "notes": ref.get("notes", ""),
                "next_bric": ref.get("next_bric", ""),
                "line_count": ref.get("line_count"),
                "size_bytes": ref.get("size_bytes"),
                "sha256": ref.get("sha256", ""),
                "shape": {
                    key: value
                    for key, value in shape.items()
                    if key
                    in {
                        "json_parse",
                        "jsonl_rows",
                        "sources_count",
                        "item_count",
                        "tasks_count",
                        "top_level_type",
                        "top_level_keys",
                    }
                },
                "local_ref_name": Path(str(ref.get("local_ref", ""))).name,
            }
        )
    return safe_refs


def code_lines_payload() -> dict[str, Any]:
    with db_connect() as conn:
        rows = [dict(row) for row in conn.execute("SELECT * FROM code_metrics ORDER BY product, layer, path")]
        products: dict[str, Any] = {}
        lanes_by_product: dict[str, dict[str, Any]] = {}
        global_totals = {"backend": 0, "frontend": 0, "tests": 0, "operations": 0, "manager": 0, "total": 0}
        for row in rows:
            product = row["product"]
            layer = row["layer"]
            lane_key = row["lane_key"]
            code_lines = int(row["code_lines"])
            bucket = products.setdefault(product, {"backend": 0, "frontend": 0, "tests": 0, "operations": 0, "manager": 0, "total": 0, "files": 0})
            bucket[layer] = int(bucket.get(layer, 0)) + code_lines
            bucket["total"] += code_lines
            bucket["files"] += 1
            lane_bucket = lanes_by_product.setdefault(product, {}).setdefault(
                lane_key, {"backend": 0, "frontend": 0, "tests": 0, "operations": 0, "manager": 0, "total": 0, "files": 0}
            )
            lane_bucket[layer] = int(lane_bucket.get(layer, 0)) + code_lines
            lane_bucket["total"] += code_lines
            lane_bucket["files"] += 1
            global_totals[layer] = int(global_totals.get(layer, 0)) + code_lines
            global_totals["total"] += code_lines
        products.setdefault("agent_ops", {"backend": 0, "frontend": 0, "tests": 0, "operations": 0, "manager": 0, "total": 0, "files": 0})
        lanes_by_product.setdefault("agent_ops", {})
        for bucket in products.values():
            _add_line_count_aliases(bucket)
        for lanes in lanes_by_product.values():
            for bucket in lanes.values():
                _add_line_count_aliases(bucket)
        _add_line_count_aliases(global_totals)
        return {
            "schema_version": "suite-code-lines-v1",
            "count_rule": "nonblank non-comment lines for active code/UI files; archives, logs, virtualenvs, vendor packages, model caches, sysdocs, and documentation are excluded; backend is included",
            "products": products,
            "lanes_by_product": lanes_by_product,
            "global": global_totals,
            "totals": global_totals,
            "agent_ops_note": {
                "has_backend": False,
                "has_frontend": False,
                "root_exists": (ROOT / "agent-ops").is_dir(),
                "mode": "manager files created lazily by canonical editor",
            },
            "files": rows,
        }


def _add_line_count_aliases(bucket: dict[str, Any]) -> None:
    bucket["backend_lines"] = int(bucket.get("backend") or 0)
    bucket["ui_lines"] = int(bucket.get("frontend") or 0)
    bucket["test_lines"] = int(bucket.get("tests") or 0)
    bucket["manager_lines"] = int(bucket.get("manager") or 0)
    bucket["operations_lines"] = int(bucket.get("operations") or 0)
    bucket["code_lines"] = int(bucket.get("total") or 0)


def data_lines_payload() -> dict[str, Any]:
    with db_connect() as conn:
        rows = [
            dict(row)
            for row in conn.execute(
                """
                SELECT
                    palimpsest_id,
                    kind,
                    category,
                    subcategory,
                    feature_key,
                    tool_key,
                    source_system,
                    source_table,
                    source_record_id,
                    json_array_length(tags_json) AS tag_lines,
                    json_array_length(links_json) AS link_lines,
                    json_array_length(events_json) AS event_lines,
                    json_array_length(exports_json) AS export_lines,
                    json_array_length(checks_json) AS check_lines,
                    word_count
                FROM palimpsest
                WHERE status = 'active'
                """
            )
        ]
        totals = _empty_data_line_bucket()
        by_tool: dict[str, dict[str, Any]] = {}
        lanes_by_root: dict[str, dict[str, dict[str, Any]]] = {}
        for row in rows:
            facts = _data_line_facts(row)
            _add_data_line_bucket(totals, facts)
            tool_key = str(row.get("tool_key") or row.get("feature_key") or row.get("kind") or "unknown")
            tool_bucket = by_tool.setdefault(
                tool_key,
                {
                    **_empty_data_line_bucket(),
                    "tool_key": tool_key,
                    "feature_keys": set(),
                    "kinds": set(),
                    "categories": set(),
                },
            )
            _add_data_line_bucket(tool_bucket, facts)
            tool_bucket["feature_keys"].add(str(row.get("feature_key") or ""))
            tool_bucket["kinds"].add(str(row.get("kind") or ""))
            tool_bucket["categories"].add(str(row.get("category") or ""))
            lane = _status_lane_for_data_row(row)
            if lane:
                root_key, lane_key = lane
                lane_bucket = lanes_by_root.setdefault(root_key, {}).setdefault(lane_key, _empty_data_line_bucket())
                _add_data_line_bucket(lane_bucket, facts)
        tools = []
        for key, bucket in sorted(by_tool.items()):
            cleaned = {
                key_name: value
                for key_name, value in bucket.items()
                if key_name not in {"feature_keys", "kinds", "categories"}
            }
            cleaned["feature_keys"] = sorted(value for value in bucket["feature_keys"] if value)
            cleaned["kinds"] = sorted(value for value in bucket["kinds"] if value)
            cleaned["categories"] = sorted(value for value in bucket["categories"] if value)
            tools.append(cleaned)
        return {
            "schema_version": "suite-data-lines-v1",
            "count_rule": "one data line is one active row in the singular palimpsest table; fact lines are embedded JSON records on those rows",
            "totals": totals,
            "tools": tools,
            "lanes_by_root": lanes_by_root,
        }


def _empty_data_line_bucket() -> dict[str, int]:
    return {
        "data_lines": 0,
        "tag_lines": 0,
        "link_lines": 0,
        "event_lines": 0,
        "export_lines": 0,
        "check_lines": 0,
        "fact_lines": 0,
        "word_count": 0,
    }


def _data_line_facts(row: dict[str, Any]) -> dict[str, int]:
    tag_lines = int(row.get("tag_lines") or 0)
    link_lines = int(row.get("link_lines") or 0)
    event_lines = int(row.get("event_lines") or 0)
    export_lines = int(row.get("export_lines") or 0)
    check_lines = int(row.get("check_lines") or 0)
    return {
        "data_lines": 1,
        "tag_lines": tag_lines,
        "link_lines": link_lines,
        "event_lines": event_lines,
        "export_lines": export_lines,
        "check_lines": check_lines,
        "fact_lines": tag_lines + link_lines + event_lines + export_lines + check_lines,
        "word_count": int(row.get("word_count") or 0),
    }


def _add_data_line_bucket(bucket: dict[str, Any], values: dict[str, int]) -> None:
    for key, value in values.items():
        bucket[key] = int(bucket.get(key) or 0) + int(value or 0)


def _status_lane_for_data_row(row: dict[str, Any]) -> tuple[str, str] | None:
    kind = str(row.get("kind") or "")
    if kind == "tweet":
        return ("palimpsest", "x_scraper")
    if kind == "meeting":
        return ("palimpsest", "meeting_transcriber")
    if kind == "agent_session":
        return ("palimpsest", "ai_chat_ingest")
    if kind == "timeline_day":
        return ("palimpsest", "dated_timeline")
    if kind in {"article", "map", "chart", "youtube"}:
        return ("palimpsest", "newspaper")
    if kind == "task":
        return ("switchboard", "task_ledger")
    source_id = str(row.get("source_record_id") or "")
    if source_id.startswith("palimpsest:"):
        return ("palimpsest", source_id.split(":", 1)[1])
    if source_id.startswith("agent_ops:"):
        return ("agent_ops", source_id.split(":", 1)[1])
    source_path = str(row.get("source_system") or "") + " " + str(row.get("source_table") or "")
    if "talk-to-chrome" in source_path:
        return ("agent_ops", "talk_to_chrome")
    if "talk-to-agent" in source_path:
        return ("agent_ops", "talk_to_agent")
    if "agent-timestamps" in source_path:
        return ("agent_ops", "agent_timestamps")
    if "suite-edit-log" in source_path or "canonical" in source_path:
        return ("agent_ops", "canonical_editor")
    return None


def cached_search_payload(params: dict[str, list[str]]) -> dict[str, Any]:
    return runtime_optional.redis_read_through_json(
        route="/api/search",
        namespace="read_api.search",
        version="suite-search-v1",
        params=params,
        ttl_seconds=_redis_route_cache_ttl_seconds("SEARCH", 20, maximum=60),
        source="palimpsest father search",
        source_label=PRODUCT_SOURCE_LABEL,
        freshness_token=lambda _params: _redis_freshness_token("search", *_cache_freshness_paths("/api/search", _params)),
        live_builder=search_payload,
    )


def _annotation_terms(annotation: Any) -> tuple[list[str], list[str]]:
    """Pull entity values and tags out of a row's enrichment payload."""
    entities: list[str] = []
    tags: list[str] = []
    if not isinstance(annotation, dict):
        return entities, tags
    for entity in annotation.get("entities") or []:
        value = str(entity.get("value") or "").strip() if isinstance(entity, dict) else str(entity or "").strip()
        if len(value) >= 3:
            entities.append(value)
    for tag in annotation.get("tags") or []:
        value = str(tag or "").strip()
        if len(value) >= 3:
            tags.append(value)
    return entities[:12], tags[:12]


def topic_payload(params: dict[str, list[str]]) -> dict[str, Any]:
    """Everything about one topic, across every data type and lane, in one payload.

    This is the v1 of Pratik's topic system ('everything related to Opus 4.6 in
    one MD file'; geography from continent down to street name). It reads what
    ingestion + enrichment already produced -- title, source text, and the
    annotation layer -- and groups matches by kind. format=md returns the
    ready-to-save markdown document alongside the structured payload.
    """
    term = (params.get("q") or [""])[0].strip()
    if not term or len(term) < 2:
        return {"error": "q parameter required (min 2 chars)", "example": "/api/palimpsest/topic?q=Opus 4.6"}
    limit = max(10, min(_int_param(params, "limit", 200), 500))
    want_md = str((params.get("format") or [""])[0]).lower() == "md"
    needle = f"%{term}%"
    with db_connect() as conn:
        rows = conn.execute(
            f"""
            SELECT {PALIMPSEST_API_COLUMNS}, i.body_preview, i.annotation_json
            FROM palimpsest i
            WHERE i.status = 'active'
              AND (i.title LIKE ? OR i.summary LIKE ? OR i.search_text LIKE ? OR COALESCE(i.annotation_json,'') LIKE ?)
            ORDER BY CASE WHEN i.happened_at = '' THEN 1 ELSE 0 END, i.happened_at DESC, i.palimpsest_id
            LIMIT ?
            """,
            (needle, needle, needle, needle, limit),
        ).fetchall()
        node = _node_meta(conn, payload_row(conn, "suite_data_gate"))
    by_kind: dict[str, list[dict[str, Any]]] = {}
    tag_counts: Counter = Counter()
    entity_counts: Counter = Counter()
    dates: list[str] = []
    for raw in rows:
        row = dict(raw)
        annotation = _json_payload(row.get("annotation_json"), {})
        entities, tags = _annotation_terms(annotation)
        entity_counts.update(entities)
        tag_counts.update(tags)
        day = str(row.get("happened_at") or "")[:10]
        if day:
            dates.append(day)
        by_kind.setdefault(str(row.get("item_type") or "unknown"), []).append({
            "palimpsest_id": row.get("item_id"),
            "title": row.get("item_title"),
            "date": day,
            "summary": str(row.get("item_summary") or "")[:280],
            "gist": str(annotation.get("gist") or "")[:280] if isinstance(annotation, dict) else "",
            "tags": tags[:6],
            "source_table": row.get("source_table"),
        })
    markdown = ""
    if want_md:
        lines = [f"# Topic: {term}", "", f"Generated {datetime.now(UTC).isoformat()} from Palimpsest father rows.", ""]
        for kind in sorted(by_kind):
            lines.append(f"## {kind} ({len(by_kind[kind])})")
            lines.append("")
            for item in by_kind[kind]:
                gist = item["gist"] or item["summary"]
                lines.append(f"- **{item['date'] or 'undated'}** — {item['title']}" + (f" — {gist}" if gist else ""))
            lines.append("")
        markdown = "\n".join(lines)
    return with_product_source_metadata({
        **node,
        "schema_version": "suite-palimpsest-topic-v1",
        "topic": term,
        "match_count": len(rows),
        "date_range": {"first": min(dates) if dates else "", "last": max(dates) if dates else ""},
        "kinds": {kind: len(items) for kind, items in sorted(by_kind.items())},
        "top_tags": [{"tag": tag, "count": count} for tag, count in tag_counts.most_common(15)],
        "top_entities": [{"entity": value, "count": count} for value, count in entity_counts.most_common(15)],
        "sections": by_kind,
        "markdown": markdown,
        "enrichment_note": "Match quality grows with enrichment coverage; unenriched rows only match on title/summary/source text.",
    }, "palimpsest father topic view", source_detail="Topic matches are selected across every kind from Palimpsest father rows, including the enrichment layer.")


def related_payload(params: dict[str, list[str]]) -> dict[str, Any]:
    """Cross-lane relationship discovery for one item.

    v1 heuristics, in Pratik's own framing: a bank debit of 650 and a mail
    saying 'thanks for paying for Hinge' should find each other. Links are
    scored from shared enrichment entities/tags, shared money amounts within a
    +/-5 day window, and same-day activity. Read-only; ingestion untouched.
    """
    pid = (params.get("id") or [""])[0].strip()
    if not pid:
        return {"error": "id parameter required", "example": "/api/palimpsest/related?id=item:abc123"}
    limit = max(5, min(_int_param(params, "limit", 40), 100))
    with db_connect() as conn:
        row = conn.execute(
            f"SELECT {PALIMPSEST_API_COLUMNS}, i.search_text, i.annotation_json FROM palimpsest i WHERE i.palimpsest_id = ?",
            (pid,),
        ).fetchone()
        if row is None:
            return {"error": "unknown palimpsest_id", "id": pid}
        base = dict(row)
        annotation = _json_payload(base.get("annotation_json"), {})
        entities, tags = _annotation_terms(annotation)
        base_day = str(base.get("happened_at") or "")[:10]
        text_blob = " ".join(str(base.get(field) or "") for field in ("item_title", "item_summary", "search_text"))
        # Money extraction, not number extraction: strip dates and long reference
        # numbers first, prefer currency-adjacent values, and never treat a bare
        # year as an amount (a 2026-06-01 transaction is not "amount 2026").
        cleaned = re.sub(r"\d{4}-\d{2}-\d{2}|\d{2}:\d{2}(?::\d{2})?|\b\d{8,}\b", " ", text_blob)
        currency_amounts = re.findall(r"(?:INR|USD|EUR|Rs\.?|₹|\$)\s*(\d{2,7}(?:\.\d{1,2})?)|(\d{2,7}(?:\.\d{1,2})?)\s*(?:INR|USD|EUR)", cleaned)
        amounts = [a or b for a, b in currency_amounts]
        if not amounts:
            amounts = [m for m in re.findall(r"\b\d{3,6}(?:\.\d{1,2})?\b", cleaned) if not (m.isdigit() and 1900 <= int(m) <= 2100)]
        amounts = list(dict.fromkeys(m.lstrip("0") or m for m in amounts))[:6]
        candidates: dict[str, dict[str, Any]] = {}

        def consider(sql_needle: str, reason: str, score: int, *, windowed: bool) -> None:
            filters = ["i.status='active'", "i.palimpsest_id != ?", "(i.title LIKE ? OR i.summary LIKE ? OR i.search_text LIKE ? OR COALESCE(i.annotation_json,'') LIKE ?)"]
            values: list[Any] = [pid, sql_needle, sql_needle, sql_needle, sql_needle]
            if windowed and base_day:
                filters.append("substr(i.happened_at,1,10) BETWEEN ? AND ?")
                base_date = date.fromisoformat(base_day)
                values.extend([(base_date - timedelta(days=5)).isoformat(), (base_date + timedelta(days=5)).isoformat()])
            for cand in conn.execute(
                f"SELECT i.palimpsest_id, i.kind, i.title, i.happened_at, i.source_table FROM palimpsest i WHERE {' AND '.join(filters)} LIMIT 25",
                values,
            ).fetchall():
                c = dict(cand)
                cid = str(c["palimpsest_id"])
                entry = candidates.setdefault(cid, {
                    "palimpsest_id": cid, "kind": c["kind"], "title": c["title"],
                    "date": str(c["happened_at"] or "")[:10], "source_table": c["source_table"],
                    "score": 0, "reasons": [],
                })
                entry["score"] += score
                if reason not in entry["reasons"]:
                    entry["reasons"].append(reason)
                if base_day and entry["date"] == base_day and "same day" not in entry["reasons"]:
                    entry["score"] += 1
                    entry["reasons"].append("same day")

        for value in entities[:8]:
            consider(f"%{value}%", f"shared entity: {value}", 2, windowed=False)
        for value in tags[:6]:
            consider(f"%{value}%", f"shared tag: {value}", 1, windowed=False)
        for amount in amounts:
            consider(f"%{amount}%", f"amount {amount} within 5 days", 3, windowed=True)
    ranked = sorted(candidates.values(), key=lambda item: (-item["score"], item["date"]), reverse=False)[:limit]
    return with_product_source_metadata({
        "schema_version": "suite-palimpsest-related-v1",
        "id": pid,
        "kind": base.get("item_type"),
        "title": base.get("item_title"),
        "date": base_day,
        "signals_used": {"entities": entities[:8], "tags": tags[:6], "amounts": amounts},
        "related_count": len(ranked),
        "related": ranked,
        "enrichment_note": "Relationship quality grows with enrichment coverage; unenriched items only link via amounts/dates and raw text.",
    }, "palimpsest father relationship view", source_detail="Related items are discovered across all kinds from Palimpsest father rows using enrichment entities/tags, shared amounts, and date proximity.")


def search_payload(params: dict[str, list[str]]) -> dict[str, Any]:
    query = (params.get("q") or [""])[0].strip()
    root = (params.get("root") or [""])[0].strip()
    lane_key = (params.get("lane") or [""])[0].strip()
    stream = (params.get("stream") or [""])[0].strip()
    kind = (params.get("kind") or [""])[0].strip()
    start = _date_param(params, "from")
    end = _date_param(params, "to")
    limit = max(1, min(_int_param(params, "limit", 25), 100))
    with db_connect() as conn:
        rows = _search_rows(conn, query, root=root, lane_key=lane_key, stream=stream, kind=kind, start=start, end=end, limit=limit)
        row = payload_row(conn, "suite_data_gate")
        return with_product_source_metadata({
            **_node_meta(conn, row),
            "schema_version": "suite-search-v1",
            "query": query,
            "filters": {
                "root": root,
                "lane": lane_key,
                "stream": stream,
                "kind": kind,
                "from": start.isoformat() if start else "",
                "to": end.isoformat() if end else "",
            },
            "count": len(rows),
            "results": [_search_result_from_row(row, query) for row in rows],
            "freshness": aggregate_freshness(conn),
        }, "palimpsest father search", source_detail="Search results are selected from Palimpsest father rows.")


def cached_items_payload(params: dict[str, list[str]]) -> dict[str, Any]:
    return runtime_optional.redis_read_through_json(
        route="/api/items",
        namespace="read_api.items",
        version="suite-items-v1",
        params=params,
        ttl_seconds=_redis_route_cache_ttl_seconds("ITEMS", 20, maximum=60),
        source="palimpsest father items",
        source_label=PRODUCT_SOURCE_LABEL,
        freshness_token=lambda _params: _redis_freshness_token("items", *_cache_freshness_paths("/api/items", _params)),
        live_builder=items_payload,
    )


def items_payload(params: dict[str, list[str]]) -> dict[str, Any]:
    limit = max(1, min(_int_param(params, "limit", 100), 500))
    item_type = (params.get("item_type") or [""])[0].strip()
    privacy = (params.get("privacy") or [""])[0].strip()
    source_name = (params.get("source_name") or [""])[0].strip()
    values: list[Any] = []
    filters = ["i.status = 'active'"]
    if item_type:
        filters.append("i.kind = ?")
        values.append(item_type)
    if privacy:
        filters.append("i.privacy_level = ?")
        values.append(privacy)
    if source_name:
        filters.append("i.source_system = ?")
        values.append(source_name)
    sql = f"""
        SELECT {PALIMPSEST_API_COLUMNS}, i.body_preview, i.text_policy, i.word_count,
               i.links_json, i.tags_json, i.checks_json, i.exports_json
        FROM palimpsest i
        WHERE {' AND '.join(filters)}
        ORDER BY CASE WHEN i.happened_at = '' THEN 1 ELSE 0 END, i.happened_at DESC, i.palimpsest_id
        LIMIT ?
    """
    values.append(limit)
    with db_connect() as conn:
        rows = [_item_api_row(conn, dict(row)) for row in conn.execute(sql, values)]
        return with_product_source_metadata({
            **_node_meta(conn, payload_row(conn, "suite_data_gate")),
            "schema_version": "suite-items-v1",
            "filters": {"item_type": item_type, "privacy": privacy, "source_name": source_name},
            "count": len(rows),
            "items": rows,
            "freshness": aggregate_freshness(conn),
        }, "palimpsest father items", source_detail="Item list is selected from Palimpsest father rows.")


def cached_item_search_payload(params: dict[str, list[str]]) -> dict[str, Any]:
    return runtime_optional.redis_read_through_json(
        route="/api/search/items",
        namespace="read_api.search_items",
        version="suite-item-search-v1",
        params=params,
        ttl_seconds=_redis_route_cache_ttl_seconds("SEARCH_ITEMS", 20, maximum=60),
        source="palimpsest father item search",
        source_label=PRODUCT_SOURCE_LABEL,
        freshness_token=lambda _params: _redis_freshness_token("search-items", *_cache_freshness_paths("/api/search/items", _params)),
        live_builder=item_search_payload,
    )


def item_search_payload(params: dict[str, list[str]]) -> dict[str, Any]:
    query = (params.get("q") or [""])[0].strip()
    item_type = (params.get("item_type") or [""])[0].strip()
    limit = max(1, min(_int_param(params, "limit", 25), 100))
    with db_connect() as conn:
        rows = _item_search_rows(conn, query, item_type=item_type, limit=limit)
        return with_product_source_metadata({
            **_node_meta(conn, payload_row(conn, "suite_data_gate")),
            "schema_version": "suite-item-search-v1",
            "query": query,
            "filters": {"item_type": item_type},
            "count": len(rows),
            "results": [_item_api_row(conn, row, query=query) for row in rows],
            "freshness": aggregate_freshness(conn),
        }, "palimpsest father item search", source_detail="Item search is selected from Palimpsest father rows.")


def _item_search_rows(conn: sqlite3.Connection, query: str, *, item_type: str, limit: int) -> list[dict[str, Any]]:
    filters = ["i.status = 'active'"]
    values: list[Any] = []
    if item_type:
        filters.append("i.kind = ?")
        values.append(item_type)
    if query:
        terms = _search_terms(query)
        if not terms:
            return []
        for term in terms:
            # annotation_json holds the enrichment layer (gist, tags, entities,
            # extracted_text, media OCR) so enriched data is findable by what
            # the enrichment said about it, not just its original title/text.
            filters.append("(i.title LIKE ? OR i.summary LIKE ? OR i.search_text LIKE ? OR COALESCE(i.annotation_json,'') LIKE ?)")
            needle = f"%{term}%"
            values.extend([needle, needle, needle, needle])
    sql = f"""
        SELECT {PALIMPSEST_API_COLUMNS}, i.body_preview, i.text_policy, i.word_count,
               i.links_json, i.tags_json, i.checks_json, i.exports_json, 0.0 AS rank
        FROM palimpsest i
        WHERE {' AND '.join(filters)}
        ORDER BY CASE WHEN i.happened_at = '' THEN 1 ELSE 0 END, i.happened_at DESC, i.palimpsest_id
        LIMIT ?
    """
    return [dict(row) for row in conn.execute(sql, (*values, limit))]


def _item_api_row(conn: sqlite3.Connection, row: dict[str, Any], *, query: str = "") -> dict[str, Any]:
    item_id = str(row["item_id"])
    links = [
        {
            "link_kind": link["link_kind"],
            "label": link["label"],
            "target": link["target"],
            "is_openable": bool(link["is_openable"]),
            "is_private": bool(link["is_private"]),
        }
        for link in _link_rows_from_json(row.get("links_json"))
    ]
    tags = [
        {"tag_key": tag["tag_key"], "tag_value": tag["tag_value"], "source_name": tag["source_name"]}
        for tag in _tag_rows_from_json(row.get("tags_json"))
    ]
    checks = {
        check["check_name"]: {"state": check["check_state"], "note": check["check_note"], "checked_at": check["checked_at"]}
        for check in _check_rows_from_json(row.get("checks_json"))
    }
    exports = {
        export["target_name"]: {"state": export["export_state"], "reason": export["export_reason"], "exported_at": export["exported_at"]}
        for export in _export_rows_from_json(row.get("exports_json"))
    }
    return {
        "item_id": item_id,
        "item_type": row["item_type"],
        "item_title": row["item_title"],
        "item_summary": row["item_summary"],
        "item_status": row["item_status"],
        "source_name": row["source_name"],
        "source_table": row["source_table"],
        "source_id": row["source_id"],
        "source_path": row["source_path"],
        "happened_at": row["happened_at"],
        "captured_at": row["captured_at"],
        "privacy_level": row["privacy_level"],
        "body_preview": row.get("body_preview") or "",
        "text_policy": row.get("text_policy") or "",
        "word_count": int(row.get("word_count") or 0),
        "links": links,
        "tags": tags,
        "checks": checks,
        "exports": exports,
        "snippet": _plain_snippet(" ".join(str(row.get(key) or "") for key in ("item_title", "item_summary", "body_preview")), query),
        "rank": float(row.get("rank") or 0.0),
    }


def searchability_payload(params: dict[str, list[str]] | None = None) -> dict[str, Any]:
    params = params or {}
    root = (params.get("root") or [""])[0].strip()
    with db_connect() as conn:
        audits = []
        for item in lanes(conn):
            root_key = item["root_key"]
            lane_key = item["lane_key"]
            if root and root_key != root:
                continue
            if root_key not in SEARCH_ROOTS:
                continue
            fits = _lane_fit(root_key, lane_key)
            palimpsest_search_kinds = _activity_kind_sql(PALIMPSEST_SEARCH_KINDS)
            indexed_records = conn.execute(
                f"""
                SELECT COUNT(*)
                FROM palimpsest i
                WHERE i.status = 'active'
                  AND (
                    (? = 'palimpsest' AND i.kind IN {palimpsest_search_kinds})
                    OR (? = 'agent_ops' AND i.kind = 'agentops_note')
                  )
                """,
                (root_key, root_key),
            ).fetchone()[0]
            audits.append(
                {
                    "root_key": root_key,
                    "lane_key": lane_key,
                    "label": item["label"],
                    "state": item["state"],
                    "exposure_state": item["exposure_state"],
                    "indexed_records": int(indexed_records or 0),
                    "searchable_fields": ["item_title", "item_summary", "item_text", "tags"],
                    "held_fields": _default_held_fields(root_key, lane_key),
                    "media_refs": 0,
                    "calendar_fit": fits["calendar_fit"],
                    "newspaper_fit": fits["newspaper_fit"],
                    "rag_fit": fits["rag_fit"],
                    "freshness": item["freshness"],
                    "tests_status": "canonical_item_projection",
                    "notes": fits["notes"],
                }
            )
        counts = {
            "audited_lanes": len(audits),
            "indexed_records": sum(item["indexed_records"] for item in audits),
            "media_refs": sum(item["media_refs"] for item in audits),
        }
        return {
            **_node_meta(conn, payload_row(conn, "suite_data_gate")),
            "schema_version": "suite-searchability-v1",
            "counts": counts,
            "audits": audits,
            "deferred_items": [
                {
                    "root_key": "palimpsest",
                    "lane_key": "forms",
                    "label": "Palimpsest Forms",
                    "status": "deferred_note_only",
                    "note": "Future table-item candidate; not added to suite-data-gate.json in this implementation.",
                }
            ],
            "freshness": aggregate_freshness(conn),
        }


def _newspaper_cache_ttl_seconds() -> int:
    try:
        return max(1, min(60, int(os.environ.get("SUITE_NEWSPAPER_CACHE_TTL_SECONDS", "15"))))
    except ValueError:
        return 15


def _newspaper_cache_key_params(params: dict[str, list[str]]) -> dict[str, list[str]]:
    detail = str((params.get("detail") or [""])[0]).lower() in {"1", "true", "yes", "full"}
    requested_limit = max(1, _int_param(params, "limit", 12))
    limit = max(1, min(requested_limit, 200 if detail else 50))
    return {"detail": ["1" if detail else "0"], "limit": [str(limit)]}


def newspaper_payload(params: dict[str, list[str]]) -> dict[str, Any]:
    return runtime_optional.redis_read_through_json(
        route="/api/search/newspaper",
        namespace="read_api.search.newspaper",
        version="suite-private-newspaper-v1",
        params=params,
        key_params=_newspaper_cache_key_params(params),
        ttl_seconds=_newspaper_cache_ttl_seconds(),
        source="palimpsest father projection",
        source_label=PRODUCT_SOURCE_LABEL,
        freshness_token=lambda _params: _redis_freshness_token("newspaper", GATE_PATH),
        live_builder=_newspaper_payload_live,
    )


def signals_payload(params: dict[str, list[str]]) -> dict[str, Any]:
    payload = dict(newspaper_payload(params))
    payload["surface_name"] = "signals"
    payload["legacy_route"] = "/api/search/newspaper"
    payload["edition_title"] = "Signals"
    payload["detail_endpoint"] = "/api/search/signals?detail=1"
    latency = dict(payload.get("latency") or {})
    latency["route_alias"] = "/api/search/signals"
    payload["latency"] = latency
    return payload


def _newspaper_payload_live(params: dict[str, list[str]]) -> dict[str, Any]:
    started = time.perf_counter()
    detail = str((params.get("detail") or [""])[0]).lower() in {"1", "true", "yes", "full"}
    requested_limit = max(1, _int_param(params, "limit", 12))
    limit = max(1, min(requested_limit, 200 if detail else 50))
    with db_connect() as conn:
        row = payload_row(conn, "suite_data_gate")
        node_meta = _node_meta(conn, row)
        payload_generated_at = datetime.now(UTC).isoformat()
        x_sections = _categorized_x_newspaper_sections(conn, limit, compact=not detail, detail=detail)
        meeting_cards = [_newspaper_card(item, compact=not detail) for item in _latest_search_docs(conn, "palimpsest", "meeting_transcriber", limit)]
        timeline_cards = [_newspaper_card(item, compact=not detail) for item in _latest_search_docs(conn, "palimpsest", "dated_timeline", max(2, limit // 2))]
        project_cards = [_newspaper_card(item, compact=not detail) for item in _latest_search_docs(conn, "palimpsest", "project_tree", max(2, limit // 2))]
        publication_cards = [_newspaper_card(item, compact=not detail) for item in _latest_search_docs(conn, "palimpsest", "newspaper", max(2, limit))]
        ai_usage_cards = _ai_usage_newspaper_cards(conn, max(2, limit // 2))
        stats_cards = (timeline_cards + project_cards + publication_cards + ai_usage_cards)[:limit]
        agent_ops_cards = [_newspaper_card(item, compact=not detail) for item in _latest_search_docs(conn, "agent_ops", "", limit)]
        sections = [
            x_sections["finance"],
            x_sections["sports"],
            x_sections["global_news"],
            {
                "key": "meetings",
                "title": "Meetings / What Was Discussed",
                "cards": meeting_cards,
                "total_available": _latest_search_docs_count(conn, "palimpsest", "meeting_transcriber"),
            },
            {
                "key": "stats_maps",
                "title": "Stats / Maps",
                "cards": stats_cards,
                "total_available": (
                    _latest_search_docs_count(conn, "palimpsest", "dated_timeline")
                    + _latest_search_docs_count(conn, "palimpsest", "project_tree")
                    + _latest_search_docs_count(conn, "palimpsest", "newspaper")
                    + _ai_usage_newspaper_count(conn)
                ),
            },
            {
                "key": "agent_ops",
                "title": "Agent Ops",
                "cards": agent_ops_cards,
                "total_available": _latest_search_docs_count(conn, "agent_ops", ""),
            },
        ]
        for section in sections:
            shown = len(section.get("cards") or [])
            total_available = int(section.get("total_available") if section.get("total_available") is not None else shown)
            section["shown"] = shown
            section["per_section_limit"] = limit
            section["total_available"] = total_available
            section["has_more"] = bool(total_available > shown)
        items_shown = sum(len(section.get("cards") or []) for section in sections)
        items_total_available = sum(int(section.get("total_available") or 0) for section in sections)
        return {
            **node_meta,
            "schema_version": "suite-private-newspaper-v1",
            "generated_at": payload_generated_at,
            "payload_generated_at": payload_generated_at,
            "node_generated_at": node_meta.get("generated_at") or "",
            "edition_title": "Signals",
            "edition_date": _newspaper_edition_date(sections),
            "privacy": "private_metadata_only",
            "source_label": PRODUCT_SOURCE_LABEL,
            "surface_kind": "product father projection",
            "compact": not detail,
            "detail_endpoint": "/api/search/signals?detail=1",
            "requested_limit": requested_limit,
            "per_section_limit": limit,
            "items_shown": items_shown,
            "items_total_available": items_total_available,
            "has_more": bool(items_total_available > items_shown),
            "section_counts": {str(section.get("key") or section.get("title") or ""): len(section.get("cards") or []) for section in sections},
            "section_totals": {str(section.get("key") or section.get("title") or ""): int(section.get("total_available") or 0) for section in sections},
            "read_contract": PRODUCT_READ_CONTRACT,
            "sections": sections,
            "freshness": aggregate_freshness(conn),
            "latency": {
                "total_ms": _elapsed_ms(started),
                "items_shown": items_shown,
                "items_total_available": items_total_available,
                "compact": not detail,
                "source": "read_api.newspaper_payload",
            },
        }


def _categorized_x_newspaper_sections(conn: sqlite3.Connection, limit: int, *, compact: bool = True, detail: bool = False) -> dict[str, dict[str, Any]]:
    sections = {
        "finance": {"key": "finance", "title": "Finance", "cards": [], "total_available": 0},
        "sports": {"key": "sports", "title": "Sports", "cards": [], "total_available": 0},
        "global_news": {"key": "global_news", "title": "Global News", "cards": [], "total_available": 0},
    }
    sample_limit = max(limit * 8, 80) if not detail else max(limit * 8, 800)
    docs = _latest_search_docs(conn, "palimpsest", "x_scraper", sample_limit)
    for doc in docs:
        card = _newspaper_card(doc, compact=compact)
        category = _tweet_category(" ".join(str(card.get(key) or "") for key in ("title", "summary", "article_text")))
        if category in sections:
            sections[category]["total_available"] += 1
            if len(sections[category]["cards"]) < limit:
                sections[category]["cards"].append(card)
    total_x = _latest_search_docs_count(conn, "palimpsest", "x_scraper")
    for section in sections.values():
        section["total_basis"] = "full_category_scan" if detail else f"categorized latest {len(docs)} of {total_x} x rows"
        section["known_total_sample_size"] = len(docs)
        section["overall_x_total_available"] = total_x
    return sections


def _tweet_category(text: str) -> str:
    lowered = text.lower()
    finance = {
        "market", "stock", "stocks", "nifty", "sensex", "bank", "banks", "fed", "inflation", "economy",
        "earnings", "revenue", "profit", "loss", "crypto", "bitcoin", "ethereum", "rupee", "dollar",
        "finance", "financial", "trading", "invest", "investment", "fund", "ipo",
    }
    sports = {
        "cricket", "football", "soccer", "tennis", "ipl", "fifa", "nba", "match", "score", "goal",
        "wicket", "batting", "bowling", "player", "league", "tournament", "olympic",
    }
    global_news = {
        "election", "government", "minister", "president", "parliament", "policy", "court", "war",
        "ukraine", "russia", "israel", "gaza", "iran", "china", "pakistan", "india", "us ", "usa",
        "breaking", "news", "global", "world", "trump", "biden", "modi", "congress",
    }

    def score(words: set[str]) -> int:
        return sum(1 for word in words if re.search(rf"(?<![A-Za-z0-9_]){re.escape(word)}(?![A-Za-z0-9_])", lowered))

    scores = {"finance": score(finance), "sports": score(sports), "global_news": score(global_news)}
    best = max(scores, key=scores.get)
    if best == "sports" and scores[best] < 2:
        return "global_news"
    return best if scores[best] else "global_news"


def _newspaper_edition_date(sections: list[dict[str, Any]]) -> str:
    dates = sorted(
        str(card.get("date") or "")
        for section in sections
        for card in (section.get("cards") or [])
        if card.get("date")
    )
    return dates[-1] if dates else date.today().isoformat()


def _search_rows(
    conn: sqlite3.Connection,
    query: str,
    *,
    root: str,
    lane_key: str,
    stream: str,
    kind: str,
    start: date | None,
    end: date | None,
    limit: int,
) -> list[dict[str, Any]]:
    filters = ["i.status = 'active'"]
    values: list[Any] = []
    if root:
        root_sql = _root_filter_sql(root)
        filters.append(root_sql)
        if "?" in root_sql:
            values.append(root)
    if lane_key:
        lane_sql = _lane_filter_sql(lane_key)
        filters.append(lane_sql)
        if "?" in lane_sql:
            values.append(lane_key)
    if stream:
        stream_sql = _stream_filter_sql(stream)
        filters.append(stream_sql)
        if "?" in stream_sql:
            values.append(stream)
    if kind:
        filters.append("i.kind = ?")
        values.append(kind)
    if start:
        filters.append("substr(i.happened_at, 1, 10) >= ?")
        values.append(start.isoformat())
    if end:
        filters.append("substr(i.happened_at, 1, 10) <= ?")
        values.append(end.isoformat())
    if query:
        terms = _search_terms(query)
        if not terms:
            return []
        for term in terms:
            # annotation_json holds the enrichment layer (gist, tags, entities,
            # extracted_text, media OCR) so enriched data is findable by what
            # the enrichment said about it, not just its original title/text.
            filters.append("(i.title LIKE ? OR i.summary LIKE ? OR i.search_text LIKE ? OR COALESCE(i.annotation_json,'') LIKE ?)")
            needle = f"%{term}%"
            values.extend([needle, needle, needle, needle])
    sql = f"""
        SELECT {PALIMPSEST_API_COLUMNS}, i.body_preview, i.search_text, i.text_policy, i.word_count,
               i.links_json, i.tags_json, i.checks_json, i.exports_json, 0.0 AS rank
        FROM palimpsest i
        WHERE {' AND '.join(filters)}
        ORDER BY CASE WHEN i.happened_at = '' THEN 1 ELSE 0 END, i.happened_at DESC, i.palimpsest_id
        LIMIT ?
    """
    return [_search_doc_row_from_item(conn, dict(row)) for row in conn.execute(sql, (*values, limit))]


def _root_filter_sql(root: str) -> str:
    if root == "palimpsest":
        return f"i.kind IN {_activity_kind_sql(PALIMPSEST_SEARCH_KINDS)}"
    if root == "agent_ops":
        return "i.kind = 'agentops_note'"
    if root == "switchboard":
        return "i.kind = 'task'"
    return "i.source_system = ?"


def _lane_filter_sql(lane_key: str) -> str:
    if lane_key == "x_scraper":
        return "i.kind = 'tweet'"
    if lane_key == "meeting_transcriber":
        return "i.kind = 'meeting'"
    if lane_key == "ai_chat_ingest":
        return "i.kind = 'agent_session'"
    if lane_key == "dated_timeline":
        return "i.kind = 'timeline_day'"
    if lane_key == "newspaper":
        return "i.kind IN ('article','map','chart','youtube')"
    if lane_key == "task_ledger":
        return "i.kind = 'task'"
    return "COALESCE(json_extract(i.metadata_json, '$.lane_key'), '') = ?"


def _stream_filter_sql(stream: str) -> str:
    return {
        "x": "i.kind = 'tweet'",
        "meeting": "i.kind = 'meeting'",
        "ai_chat": "i.kind = 'agent_session'",
        "task": "i.kind = 'task'",
    }.get(stream, "i.kind = ?")


def _search_doc_row_from_item(conn: sqlite3.Connection, row: dict[str, Any]) -> dict[str, Any]:
    root_key, lane_key, stream, kind = _item_projection_keys(str(row["item_type"]))
    metadata = _json_payload(row.get("item_metadata_json"), {})
    if isinstance(metadata, dict):
        lane_key = str(metadata.get("lane_key") or lane_key)
        stream = str(metadata.get("stream") or stream)
        kind = str(metadata.get("kind") or kind)
        root_key = str(metadata.get("root_key") or root_key)
    if row["item_type"] == "agentops_note" and not lane_key:
        source_id = str(row.get("source_id") or "")
        if source_id.startswith("agent_ops:"):
            lane_key = source_id.split(":", 1)[1]
    tags = _tag_values_from_json(row.get("tags_json"), {"tag", "service_id", "project_root"})
    links = {
        link["link_kind"]: link["target"]
        for link in _link_rows_from_json(row.get("links_json"))
    }
    checks = {
        check["check_name"]: check["check_state"]
        for check in _check_rows_from_json(row.get("checks_json"))
    }
    media_refs = metadata.get("media_refs", []) if isinstance(metadata, dict) else []
    held_fields = metadata.get("held_fields", []) if isinstance(metadata, dict) else []
    source_facts = {}
    if isinstance(metadata, dict):
        for key in (
            "content_types",
            "content_type_ids",
            "domains",
            "links",
            "github_repos",
            "link_count",
            "screenshot_count",
            "image_signal",
            "video_signal",
            "source_tool",
            "storage_structure",
        ):
            if key in metadata:
                source_facts[key] = metadata.get(key)
    default_held_fields = _default_held_fields(root_key, lane_key) if root_key else _held_fields_for_item_type(str(row["item_type"]))
    held_fields = [*held_fields, *default_held_fields]
    happened = str(row.get("happened_at") or "")
    return {
        "item_id": row["item_id"],
        "doc_id": row["item_id"],
        "root_key": root_key,
        "lane_key": lane_key,
        "kind": kind,
        "stream": stream,
        "event_date": happened[:10] if happened else "",
        "event_at": happened,
        "title": row["item_title"],
        "summary": row["item_summary"] or row.get("body_preview") or "",
        "status": row["item_status"],
        "source_ref": row["source_name"],
        "source_path": row["source_path"],
        "source_record_id": row["source_id"],
        "open_target": links.get("open_target") or links.get("source") or "",
        "external_url": links.get("external_url") or "",
        "media_refs_json": json.dumps(media_refs, sort_keys=True),
        "searchable_fields_json": json.dumps(["item_title", "item_summary", "item_text", "tags"], sort_keys=True),
        "held_fields_json": json.dumps(sorted(set(str(value) for value in held_fields if str(value))), sort_keys=True),
        "tags_json": json.dumps(tags, sort_keys=True),
        "metadata_json": json.dumps({"checks": checks, "privacy_level": row["privacy_level"], **source_facts}, sort_keys=True),
        "rank": float(row.get("rank") or 0.0),
    }


def _item_projection_keys(item_type: str) -> tuple[str, str, str, str]:
    stream = PALIMPSEST_ACTIVITY_KIND_TO_STREAM.get(item_type)
    if stream:
        config = PALIMPSEST_ACTIVITY_STREAMS[stream]
        return (
            str(config["root_key"]),
            str(config["lane_key"]),
            stream,
            str(config["record_kind"]),
        )
    return {
        "article": ("palimpsest", "newspaper", "article", "article"),
        "map": ("palimpsest", "newspaper", "map", "map"),
        "chart": ("palimpsest", "newspaper", "chart", "chart"),
        "youtube": ("palimpsest", "newspaper", "youtube", "youtube"),
        "task": ("switchboard", "task_ledger", "task", "task"),
        "readiness_note": ("palimpsest", "lineage_privacy_health", "", "readiness_note"),
        "agentops_note": ("agent_ops", "", "", "agentops_note"),
    }.get(item_type, ("palimpsest", "", "", item_type or "item"))


def _held_fields_for_item_type(item_type: str) -> list[str]:
    return {
        "tweet": _default_held_fields("palimpsest", "x_scraper"),
        "meeting": _default_held_fields("palimpsest", "meeting_transcriber"),
        "agent_session": _default_held_fields("palimpsest", "ai_chat_ingest"),
        "article": _default_held_fields("palimpsest", "newspaper"),
        "map": _default_held_fields("palimpsest", "newspaper"),
        "chart": _default_held_fields("palimpsest", "newspaper"),
        "youtube": _default_held_fields("palimpsest", "newspaper"),
        "agentops_note": _default_held_fields("agent_ops", ""),
        "task": ["raw_task_payloads", "private_notes"],
    }.get(item_type, ["raw_payloads"])


def _search_terms(query: str) -> list[str]:
    return [term.lower() for term in re.findall(r"[A-Za-z0-9_]+", query) if term.strip()]


def _fts_query(terms: list[str], *, require_all: bool) -> str:
    operator = " AND " if require_all else " OR "
    return operator.join(f"{term}*" for term in terms)


def _search_result_from_row(row: dict[str, Any], query: str) -> dict[str, Any]:
    return {
        "item_id": row.get("item_id") or _canonical_item_id_from_search_doc(row),
        "doc_id": row["doc_id"],
        "root_key": row["root_key"],
        "lane_key": row["lane_key"],
        "kind": row["kind"],
        "stream": row["stream"],
        "event_date": row["event_date"],
        "event_at": row["event_at"],
        "title": row["title"],
        "summary": row["summary"],
        "snippet": _plain_snippet(" ".join(str(row.get(key) or "") for key in ("title", "summary", "status", "source_ref", "source_path")), query),
        "status": row["status"],
        "source_ref": row["source_ref"],
        "source_path": row["source_path"],
        "source_record_id": row["source_record_id"],
        "open_target": row["open_target"],
        "external_url": row["external_url"],
        "media_refs": _json_payload(row["media_refs_json"], []),
        "searchable_fields": _json_payload(row["searchable_fields_json"], []),
        "held_fields": _json_payload(row["held_fields_json"], []),
        "tags": _json_payload(row["tags_json"], []),
        "metadata": _json_payload(row["metadata_json"], {}),
        "rank": float(row.get("rank") or 0.0),
    }


def _plain_snippet(text: str, query: str, window: int = 90) -> str:
    compact = " ".join(text.split())
    if not compact:
        return ""
    terms = _search_terms(query)
    lowered = compact.lower()
    positions = [lowered.find(term) for term in terms if lowered.find(term) >= 0]
    if not positions:
        return compact[: window * 2]
    start = max(0, min(positions) - window)
    end = min(len(compact), min(positions) + window)
    prefix = "..." if start else ""
    suffix = "..." if end < len(compact) else ""
    return f"{prefix}{compact[start:end]}{suffix}"


def _latest_search_docs(conn: sqlite3.Connection, root_key: str, lane_key: str, limit: int) -> list[dict[str, Any]]:
    filters = ["i.status = 'active'"]
    values: list[Any] = []
    if root_key:
        root_sql = _root_filter_sql(root_key)
        filters.append(root_sql)
        if "?" in root_sql:
            values.append(root_key)
    if lane_key:
        lane_sql = _lane_filter_sql(lane_key)
        filters.append(lane_sql)
        if "?" in lane_sql:
            values.append(lane_key)
    sql = f"""
        SELECT {PALIMPSEST_API_COLUMNS}, i.body_preview, i.search_text, i.text_policy, i.word_count,
               i.links_json, i.tags_json, i.checks_json, i.exports_json, 0.0 AS rank
        FROM palimpsest i
        WHERE {' AND '.join(filters)}
        ORDER BY CASE WHEN i.happened_at = '' THEN 1 ELSE 0 END, i.happened_at DESC, i.palimpsest_id
        LIMIT ?
    """
    values.append(limit)
    return [_search_doc_row_from_item(conn, dict(row)) for row in conn.execute(sql, values)]


def _latest_search_docs_count(conn: sqlite3.Connection, root_key: str, lane_key: str) -> int:
    filters = ["i.status = 'active'"]
    values: list[Any] = []
    if root_key:
        root_sql = _root_filter_sql(root_key)
        filters.append(root_sql)
        if "?" in root_sql:
            values.append(root_key)
    if lane_key:
        lane_sql = _lane_filter_sql(lane_key)
        filters.append(lane_sql)
        if "?" in lane_sql:
            values.append(lane_key)
    row = conn.execute(
        f"SELECT COUNT(*) AS c FROM palimpsest i WHERE {' AND '.join(filters)}",
        values,
    ).fetchone()
    return int(row["c"] or 0) if row else 0


def _newspaper_card(row: dict[str, Any], *, compact: bool = True) -> dict[str, Any]:
    article_text = _newspaper_article_text(row)
    title = _newspaper_card_title(row, article_text)
    body_preview = _plain_snippet(article_text or str(row.get("summary") or ""), "", 260)
    metadata = _json_payload(row.get("metadata_json"), {})
    metadata = metadata if isinstance(metadata, dict) else {}
    media_refs = _json_payload(row["media_refs_json"], [])
    if compact:
        media_refs = [item for item in media_refs if isinstance(item, dict)][:2]
    card = {
        "item_id": row.get("item_id") or _canonical_item_id_from_search_doc(row),
        "doc_id": row["doc_id"],
        "lane_key": row["lane_key"],
        "kind": row["kind"],
        "date": row["event_date"],
        "title": title,
        "summary": _newspaper_card_summary(row, article_text),
        "status": row["status"],
        "source_ref": row["source_ref"],
        "source_label": _newspaper_source_label(row),
        "open_target": row["open_target"],
        "external_url": row["external_url"],
        "media_refs": media_refs,
        "content_types": (metadata.get("content_types", []) or [])[:6],
        "domains": (metadata.get("domains", []) or [])[:8],
        "github_repos": (metadata.get("github_repos", []) or [])[:4],
        "links": (metadata.get("links", []) or [])[:4],
        "link_count": metadata.get("link_count", 0),
        "screenshot_count": metadata.get("screenshot_count", 0),
        "source_tool": metadata.get("source_tool", ""),
        "privacy": "private",
        "annotation_state": _newspaper_annotation_state(row, article_text),
        "rating": _newspaper_rating(row, article_text),
    }
    if compact:
        card["body_preview"] = _plain_snippet(body_preview, "", 160)
        card["article_text_available"] = bool(article_text)
    else:
        card["body_preview"] = body_preview
        card["article_text"] = article_text
    return card


def _newspaper_source_label(row: dict[str, Any]) -> str:
    root_key = str(row.get("root_key") or "")
    lane_key = str(row.get("lane_key") or "")
    if root_key == "palimpsest" and lane_key == "x_scraper":
        return "X private source"
    if root_key == "palimpsest" and lane_key == "meeting_transcriber":
        return "Meeting extractor"
    if root_key == "agent_ops":
        return "Agent Ops"
    return str(row.get("source_ref") or lane_key or root_key or "Suite")


def _newspaper_card_title(row: dict[str, Any], article_text: str) -> str:
    root_key = str(row.get("root_key") or "")
    lane_key = str(row.get("lane_key") or "")
    if root_key == "palimpsest" and lane_key == "x_scraper" and article_text:
        first = _plain_snippet(article_text, "", 70)
        return first or str(row.get("title") or "X post")
    if root_key == "agent_ops":
        return _agent_ops_plain_title(row)
    return str(row.get("title") or "Untitled")


def _newspaper_card_summary(row: dict[str, Any], article_text: str) -> str:
    if str(row.get("root_key") or "") == "agent_ops":
        return _agent_ops_plain_summary(row)
    if article_text:
        root_key = str(row.get("root_key") or "")
        lane_key = str(row.get("lane_key") or "")
        if root_key == "palimpsest" and lane_key == "x_scraper":
            # The headline already used the first ~140 chars of article_text
            # (see _newspaper_card_title). The deck must continue past that
            # point, not restart at char 0 -- found live 2026-07-05: every X
            # card's summary was just the headline repeated verbatim with a
            # few extra words, which reads as a fake/duplicated newspaper card
            # rather than a real headline+deck.
            compact = " ".join(article_text.split())
            continuation = compact[140:].strip()
            return _plain_snippet(continuation, "", 190) if continuation else ""
        return _plain_snippet(article_text, "", 190)
    return str(row.get("summary") or "")


def _newspaper_annotation_state(row: dict[str, Any], article_text: str) -> str:
    lane_key = str(row.get("lane_key") or "")
    if lane_key in {"x_scraper", "meeting_transcriber"} and article_text:
        return "content_extracted_unrated"
    if lane_key in {"dated_timeline", "project_tree", "ai_chat_ingest"}:
        return "stats_generated_unrated"
    if str(row.get("root_key") or "") == "agent_ops":
        return "plain_language_generated_unrated"
    return "indexed_unrated"


def _newspaper_rating(row: dict[str, Any], article_text: str) -> dict[str, Any]:
    score = 0
    reasons = []
    if article_text:
        score += 2
        reasons.append("has_readable_content")
    if len(article_text.split()) >= 20:
        score += 1
        reasons.append("enough_text_for_card")
    if row.get("event_date"):
        score += 1
        reasons.append("dated")
    if row.get("open_target") or row.get("external_url"):
        score += 1
        reasons.append("open_target")
    return {
        "score": min(score, 5),
        "scale": 5,
        "state": "unrated_auto",
        "reasons": reasons,
    }


def _newspaper_article_text(row: dict[str, Any]) -> str:
    root_key = str(row.get("root_key") or "")
    lane_key = str(row.get("lane_key") or "")
    if root_key == "palimpsest" and lane_key == "x_scraper":
        text = _x_post_text(str(row.get("source_record_id") or ""), str(row.get("external_url") or row.get("open_target") or ""))
        if text:
            return _clean_x_post_text(text)
    if root_key == "palimpsest" and lane_key == "meeting_transcriber":
        text = _meeting_newspaper_text(
            str(row.get("source_record_id") or ""),
            str(row.get("source_path") or ""),
        )
        if text:
            return text
    return str(row.get("summary") or "")


def _clean_x_post_text(text: str) -> str:
    lines = [line.strip() for line in text.splitlines()]
    cleaned: list[str] = []
    skip_next_name = False
    for line in lines:
        if not line:
            continue
        low = line.lower()
        if low in {"you reposted", "quote", "show more"}:
            skip_next_name = low == "you reposted"
            continue
        if skip_next_name:
            skip_next_name = False
            continue
        if line.startswith("@") or line == "-" or line == "·":
            continue
        if re.fullmatch(r"(?:\d+(?:\.\d+)?[KMB]?|[0-9,]+)", line, flags=re.IGNORECASE):
            continue
        if re.fullmatch(r"(?:\d+h|\d+d|may \d+|jun \d+|\d{1,2}:\d{2})", line, flags=re.IGNORECASE):
            continue
        if line.startswith("From "):
            continue
        cleaned.append(line)
    compact = " ".join(cleaned)
    compact = re.sub(r"\s+", " ", compact).strip()
    return compact or " ".join(line for line in lines if line)


def _agent_ops_plain_title(row: dict[str, Any]) -> str:
    lane = str(row.get("lane_key") or "").replace("_", " ")
    kind = str(row.get("kind") or "").replace("_", " ")
    summary = str(row.get("summary") or "")
    if summary:
        return _plain_snippet(summary, "", 75)
    return f"Agent Ops {lane or kind}".strip()


def _agent_ops_plain_summary(row: dict[str, Any]) -> str:
    metadata = _json_payload(row.get("metadata_json") or "{}", {})
    parts = []
    status = str(row.get("status") or "")
    if status:
        parts.append(f"Status: {status}.")
    summary = str(row.get("summary") or "")
    if summary:
        parts.append(summary)
    targets = metadata.get("targets") if isinstance(metadata, dict) else None
    if targets:
        parts.append("Touches: " + ", ".join(str(item) for item in targets[:4]) + ".")
    approval = metadata.get("approval_status") if isinstance(metadata, dict) else ""
    if approval:
        parts.append(f"Approval: {approval}.")
    return _plain_snippet(" ".join(parts), "", 190)


def _x_post_text(status_id: str, post_url: str = "") -> str:
    if not TWIT_DB.exists() or (not status_id and not post_url):
        return ""
    clauses = []
    values: list[str] = []
    if status_id:
        clauses.append("p.status_id = ?")
        values.append(status_id)
    if post_url:
        clauses.append("p.post_url = ?")
        values.append(post_url)
    sql = f"""
        SELECT pv.text
        FROM posts p
        JOIN post_versions pv ON pv.post_id = p.id AND pv.version_hash = p.latest_version_hash
        WHERE {' OR '.join(clauses)}
        LIMIT 1
    """
    try:
        with sqlite3.connect(TWIT_DB, factory=ClosingConnection) as x_conn:
            row = x_conn.execute(sql, values).fetchone()
    except sqlite3.Error:
        return ""
    return str(row[0] or "").strip() if row else ""


def _meeting_newspaper_text(meeting_id: str, source_path: str = "") -> str:
    meeting_dir = MEETING_EXTRACTOR_ROOT / "library" / meeting_id if meeting_id else Path("")
    manifest_path = Path(source_path) if source_path else meeting_dir / "manifest.json"
    manifest = load_json(manifest_path, {}) if manifest_path.exists() else {}
    artifacts = manifest.get("artifacts", {}) if isinstance(manifest, dict) else {}
    breakdown_path = Path(str(artifacts.get("meeting_breakdown_md") or meeting_dir / "meeting_breakdown_mlx.md"))
    transcript_path = Path(str(artifacts.get("transcript_text") or meeting_dir / "transcripts_whisper" / f"{meeting_id}.audio.txt"))
    breakdown = _read_text_limited(breakdown_path, 6000)
    if breakdown:
        return _meeting_breakdown_summary(breakdown)
    transcript = _read_text_limited(transcript_path, 2500)
    return _plain_snippet(transcript, "", 900)


def _meeting_breakdown_summary(text: str) -> str:
    lines = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or line.startswith("Generated from") or line.startswith("Screenshots are"):
            continue
        if line.startswith("- Source:") or "Screenshot:" in line:
            continue
        line = re.sub(r"`/Users/[^`]+`", "", line)
        line = re.sub(r"^(\d{2}:\d{2}:\d{2})(?:\s+to\s+\d{2}:\d{2}:\d{2})?\s*(?:\[[^\]]+\])?:?", r"At \1,", line)
        line = re.sub(r"\s+", " ", line).strip(" -")
        if line:
            lines.append(line)
        if len(" ".join(lines)) > 1700:
            break
    return " ".join(lines)[:1800].strip()


def _ai_usage_newspaper_cards(conn: sqlite3.Connection, limit: int) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT substr(happened_at, 1, 10) AS event_date, COUNT(*) AS rows
        FROM palimpsest
        WHERE kind = 'agent_session'
        GROUP BY substr(happened_at, 1, 10)
        ORDER BY event_date DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    return [
        {
            "doc_id": f"ai-usage:{row['event_date']}",
            "lane_key": "ai_chat_ingest",
            "kind": "ai_usage_day",
            "date": row["event_date"],
            "title": f"AI usage on {row['event_date']}",
            "summary": f"{int(row['rows'] or 0):,} canonical agent sessions",
            "status": "private metadata only",
            "source_ref": "items",
            "open_target": "",
            "external_url": "",
            "media_refs": [],
        }
        for row in rows
    ]


def _ai_usage_newspaper_count(conn: sqlite3.Connection) -> int:
    row = conn.execute(
        """
        SELECT COUNT(*) AS c
        FROM (
            SELECT substr(happened_at, 1, 10) AS event_date
            FROM palimpsest
            WHERE kind = 'agent_session'
            GROUP BY substr(happened_at, 1, 10)
        ) d
        """
    ).fetchone()
    return int(row["c"] or 0) if row else 0


def palimpsest_code_lines(conn: sqlite3.Connection) -> int:
    # Must equal /api/code-lines global.total: two visible counters that
    # disagree (sidebar stream vs Suite-page codebase strip) read as a lie
    # even when each is defensible alone.
    # code_metrics exists only on the sqlite runtime; querying it on Postgres
    # poisons the transaction (InFailedSqlTransaction kills the whole route
    # even if the exception is caught), so PG always uses the Python scan.
    if not suite_db.is_postgres():
        row = conn.execute("SELECT COALESCE(SUM(code_lines), 0) FROM code_metrics").fetchone()
        count = int(row[0] or 0) if row else 0
        if count:
            return count
    return sum(int(item["code_lines"] or 0) for item in iter_code_metric_rows())


def _all_meetings(conn: sqlite3.Connection | None = None) -> list[dict[str, Any]]:
    """Every extracted meeting straight from `palimpsest` (engine-agnostic, uncapped).
    The meeting tool list reads this so it isn't limited by the fast-home activity window."""
    close_conn = False
    if conn is None:
        conn = db_connect()
        close_conn = True
    # READ ONLY: no sync/write/materialization in request path.
    # Source ingestion must run through explicit backend sync commands/actions.
    try:
        rows = conn.execute(
            "SELECT source_record_id, title, happened_at, summary, source_path FROM palimpsest "
            "WHERE kind = 'meeting' AND status = 'active' ORDER BY happened_at DESC"
        ).fetchall()
        meetings = []
        seen_ids: set[str] = set()
        for row in rows:
            meeting_id = str(row["source_record_id"] or "")
            seen_ids.add(meeting_id)
            manifest_path = _resolve_meeting_path(row["source_path"], meeting_id)
            if not manifest_path.is_file() and meeting_id:
                manifest_path = MEETING_EXTRACTOR_ROOT / "library" / meeting_id / "manifest.json"
            manifest = load_json(manifest_path, {}) if manifest_path.is_file() else {}
            artifacts = _resolve_meeting_artifacts(meeting_id, manifest.get("artifacts", {}) if isinstance(manifest, dict) else {})
            source = manifest.get("source", {}) if isinstance(manifest, dict) else {}
            metadata = source.get("metadata", {}) if isinstance(source, dict) else {}
            transcript_chars = len(_read_text_limited(_resolve_meeting_path(artifacts.get("speaker_transcript_text") or artifacts.get("transcript_text"), meeting_id), 10_000_000))
            selected_screenshots = int(artifacts.get("selected_screenshots") or 0)
            frame_count = int(artifacts.get("bucket_count") or 0)
            proxy_path = _resolve_meeting_path(artifacts.get("compressed_proxy"), meeting_id)
            detail_bits = []
            if proxy_path.is_file():
                detail_bits.append(f"video {_human_size(proxy_path.stat().st_size)}")
            if transcript_chars:
                detail_bits.append(f"transcript {transcript_chars:,} chars")
            if selected_screenshots:
                detail_bits.append(f"{selected_screenshots:,} screenshots")
            if frame_count:
                detail_bits.append(f"{frame_count:,} frames")
            meetings.append(
                {
                    "source_record_id": meeting_id,
                    "title": str(row["title"] or ""),
                    "date": str(row["happened_at"] or "")[:10],
                    "detail": " · ".join(detail_bits) or str(row["summary"] or ""),
                    "stream": "meeting",
                    "source_path": str(manifest_path) if manifest_path else "",
                    "open_target": str(proxy_path) if proxy_path.is_file() else str(manifest_path),
                    "duration_sec": metadata.get("duration_sec") if isinstance(metadata, dict) else None,
                    "source_scope": "palimpsest father",
                }
            )
        live_index = load_json(MEETING_INDEX_PATH, {"meetings": []})
        live_meetings = live_index.get("meetings", []) if isinstance(live_index, dict) else []
        for record in live_meetings:
            meeting_id = str(record.get("meeting_id") or "")
            if not meeting_id or meeting_id in seen_ids:
                continue
            manifest_path = Path(str(record.get("manifest") or MEETING_EXTRACTOR_ROOT / "library" / meeting_id / "manifest.json"))
            manifest = load_json(manifest_path, {}) if manifest_path.is_file() else {}
            artifacts = _resolve_meeting_artifacts(meeting_id, manifest.get("artifacts", {}) if isinstance(manifest, dict) else {})
            source = manifest.get("source", {}) if isinstance(manifest, dict) else {}
            metadata = source.get("metadata", {}) if isinstance(source, dict) else {}
            transcript_chars = len(_read_text_limited(_resolve_meeting_path(artifacts.get("speaker_transcript_text") or artifacts.get("transcript_text"), meeting_id), 10_000_000))
            selected_screenshots = int(artifacts.get("selected_screenshots") or 0)
            frame_count = int(artifacts.get("bucket_count") or 0)
            proxy_path = _resolve_meeting_path(artifacts.get("compressed_proxy"), meeting_id)
            detail_bits = []
            if proxy_path.is_file():
                detail_bits.append(f"video {_human_size(proxy_path.stat().st_size)}")
            if transcript_chars:
                detail_bits.append(f"transcript {transcript_chars:,} chars")
            if selected_screenshots:
                detail_bits.append(f"{selected_screenshots:,} screenshots")
            if frame_count:
                detail_bits.append(f"{frame_count:,} frames")
            meetings.append(
                {
                    "source_record_id": meeting_id,
                    "title": _clean_title(meeting_id[11:]),
                    "date": _meeting_recorded_at(meeting_id)[:10] or meeting_id[:10],
                    "detail": " · ".join(detail_bits) or str(record.get("status") or "indexed meeting"),
                    "stream": "meeting",
                    "source_path": str(manifest_path) if manifest_path else "",
                    "open_target": str(proxy_path) if proxy_path.is_file() else str(manifest_path),
                    "duration_sec": metadata.get("duration_sec") if isinstance(metadata, dict) else None,
                    "source_scope": "meeting index",
                }
            )
            seen_ids.add(meeting_id)
        return sorted(meetings, key=lambda item: str(item.get("date") or ""), reverse=True)
    except Exception:
        return []
    finally:
        if close_conn:
            conn.close()


def meeting_activities_from_db(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    activities_by_id: dict[str, dict[str, Any]] = {}
    records = (payload_row(conn, "meetings")["payload"] or {"records": []}).get("records", [])
    for record in records:
        meeting_id = str(record.get("meeting_id") or "")
        try:
            event_date = date.fromisoformat(meeting_id[:10])
        except ValueError:
            continue
        artifact_summary = record.get("artifact_summary", {}) or {}
        artifact_count = int(artifact_summary.get("artifact_count") or 0)
        local_manifest = MEETING_EXTRACTOR_ROOT / "library" / meeting_id / "manifest.json"
        source_path = str(local_manifest) if local_manifest.exists() else ""
        activities_by_id[meeting_id] = {
            "date": event_date.isoformat(),
            "event_at": event_date.isoformat(),
            "stream": "meeting",
            "title": _clean_title(meeting_id[11:]),
            "detail": "transcript ready" if artifact_count else "metadata only",
            "status": str(record.get("status", "")).replace("_", " "),
            "source_ref": "palimpsest_meeting_history",
            "source_path": source_path,
            "source_record_id": meeting_id,
            "open_target": source_path,
            "collected_at": str(record.get("generated_at") or ""),
        }

    live_index = load_json(MEETING_INDEX_PATH, {"meetings": []})
    live_meetings = live_index.get("meetings", []) if isinstance(live_index, dict) else []
    if live_meetings:
        for record in live_meetings:
            meeting_id = str(record.get("meeting_id") or "")
            try:
                event_date = date.fromisoformat(meeting_id[:10])
            except ValueError:
                continue
            manifest_path = str(record.get("manifest") or "")
            manifest = load_json(Path(manifest_path), {}) if manifest_path else {}
            artifacts = manifest.get("artifacts", {}) if isinstance(manifest, dict) else {}
            counts = (manifest.get("counts") or manifest.get("manifest_summary", {}).get("counts") or {}) if isinstance(manifest, dict) else {}
            transcript_chars = int(counts.get("transcript_chars") or 0)
            if not transcript_chars and isinstance(artifacts, dict):
                transcript_chars = len(_read_text_limited(Path(str(artifacts.get("transcript_text") or "")), 10_000_000))
            source = manifest.get("source") or {} if isinstance(manifest, dict) else {}
            raw_archived = bool(source.get("raw_archived")) if isinstance(source, dict) else False
            artifact_status = meeting_artifact_status(artifacts if isinstance(artifacts, dict) else {})
            compressed_proxy = str((artifacts or {}).get("compressed_proxy") or "") if isinstance(artifacts, dict) else ""
            selected_screenshots = int((artifacts or {}).get("selected_screenshots") or counts.get("screenshots") or 0) if isinstance(artifacts, dict) else 0
            frame_count = int((artifacts or {}).get("bucket_count") or counts.get("frames_10s") or 0) if isinstance(artifacts, dict) else 0
            status = "transcript ready"
            if raw_archived:
                status += " · raw archived"
            if not artifact_status.get("ok"):
                status += " · missing artifacts"
            detail_bits = []
            if compressed_proxy:
                proxy_size = _path_size(compressed_proxy)
                detail_bits.append(f"video {_human_size(proxy_size)}" if proxy_size else "video path")
            if transcript_chars:
                detail_bits.append(f"transcript {transcript_chars:,} chars")
            if selected_screenshots:
                detail_bits.append(f"{selected_screenshots:,} screenshots")
            if frame_count:
                detail_bits.append(f"{frame_count:,} frames")
            activities_by_id[meeting_id] = {
                "date": event_date.isoformat(),
                "event_at": _meeting_recorded_at(meeting_id),
                "stream": "meeting",
                "title": _clean_title(meeting_id[11:]),
                "detail": " · ".join(detail_bits) if detail_bits else ("transcript ready" if transcript_chars else "transcript available"),
                "status": status,
                "source_ref": "meetings",
                "source_path": manifest_path,
                "source_record_id": meeting_id,
                "open_target": compressed_proxy or manifest_path,
                "collected_at": _meeting_recorded_at(meeting_id),
                "processed_at": str(record.get("updated_at_utc") or ""),
            }
    return sorted(activities_by_id.values(), key=lambda item: item["date"])


def _activity_rows_from_sources(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = []
    rows.extend(meeting_activities_from_db(conn))
    rows.extend(x_activities_from_db())
    rows.extend(ai_chat_activities_from_private_records())
    normalized = []
    for row in rows:
        if not row.get("date"):
            continue
        token_fields = token_sanity_fields(row)
        normalized.append(
            {
                "date": str(row.get("date") or ""),
                "event_at": str(row.get("event_at") or row.get("date") or ""),
                "stream": str(row.get("stream") or "unknown"),
                "title": str(row.get("title") or "untitled")[:160],
                "detail": str(row.get("detail") or "")[:240],
                "status": str(row.get("status") or "")[:120],
                "source_ref": str(row.get("source_ref") or row.get("stream") or "unknown")[:160],
                "source_path": str(row.get("source_path") or "")[:500],
                "source_record_id": str(row.get("source_record_id") or "")[:240],
                "open_target": str(row.get("open_target") or row.get("external_url") or row.get("source_path") or "")[:500],
                "external_url": str(row.get("external_url") or "")[:500],
                "collected_at": str(row.get("collected_at") or "")[:80],
                "tags_json": json.dumps(sorted(set(row.get("tags") or []))),
                "token_count": int(row.get("token_count") or 0),
                "input_token_count": int(row.get("input_token_count") or 0),
                "output_token_count": int(row.get("output_token_count") or 0),
                "tool_token_count": int(row.get("tool_token_count") or 0),
                "thinking_token_count": int(row.get("thinking_token_count") or 0),
                "other_token_count": int(row.get("other_token_count") or 0),
                "word_count": int(row.get("word_count") or 0),
                "model": str(row.get("model") or "")[:160],
                "message_count": int(row.get("message_count") or 0),
                "is_archived": 1 if row.get("is_archived") else 0,
                "token_source": str(row.get("token_source") or "")[:120],
                "source_type": str(row.get("source_type") or row.get("stream") or "")[:120],
                "record_kind": str(row.get("record_kind") or "")[:80],
                "role": str(row.get("role") or "")[:80],
                "model_source": str(row.get("model_source") or "")[:120],
                "thread_key": str(row.get("thread_key") or "")[:160],
                "agent_kind": str(row.get("agent_kind") or "main")[:40],
                "agent_nickname": str(row.get("agent_nickname") or "")[:120],
                "parent_thread_id": str(row.get("parent_thread_id") or "")[:160],
                "input_messages": int(row.get("input_messages") or 0),
                "output_messages": int(row.get("output_messages") or 0),
                **token_fields,
            }
        )
    return normalized


def all_palimpsest_activities(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    out = []
    visible_kinds = _activity_kind_sql()
    rows = conn.execute(
        f"""
        SELECT {PALIMPSEST_API_COLUMNS}, i.body_preview, i.word_count, i.links_json, i.tags_json
        FROM palimpsest i
        WHERE i.kind IN {visible_kinds}
          AND i.status = 'active'
        ORDER BY i.happened_at
        """
    ).fetchall()
    for row in rows:
        item = dict(row)
        root_key, lane_key, stream, kind = _item_projection_keys(str(item["item_type"]))
        tags = _tag_values_from_json(item.get("tags_json"))
        links = {
            link["link_kind"]: link["target"]
            for link in _link_rows_from_json(item.get("links_json"))
        }
        happened = str(item.get("happened_at") or "")
        activity = {
            "date": happened[:10] if happened else "",
            "stream": stream,
            "title": item["item_title"],
            "detail": item["item_summary"] or item.get("body_preview") or "",
            "status": item["item_status"],
            "source_ref": item["source_name"],
            "event_at": happened,
            "source_path": item["source_path"],
            "source_record_id": item["source_id"],
            "open_target": links.get("open_target") or links.get("source") or "",
            "external_url": links.get("external_url") or "",
            "collected_at": item.get("captured_at") or "",
            "tags": tags,
            "token_count": _int_item_tag(conn, item["item_id"], "token_count"),
            "input_token_count": 0,
            "output_token_count": 0,
            "tool_token_count": 0,
            "thinking_token_count": 0,
            "other_token_count": 0,
            "word_count": int(item.get("word_count") or 0),
            "model": _str_item_tag(conn, item["item_id"], "model"),
            "message_count": _int_item_tag(conn, item["item_id"], "message_count"),
            "is_archived": False,
            "token_source": "",
            "source_type": item["item_type"],
            "record_kind": kind,
            "role": "",
            "model_source": "",
            "thread_key": _str_item_tag(conn, item["item_id"], "thread_key"),
            "agent_kind": _str_item_tag(conn, item["item_id"], "agent_kind") or "main",
            "agent_nickname": _str_item_tag(conn, item["item_id"], "agent_nickname"),
            "parent_thread_id": _str_item_tag(conn, item["item_id"], "parent_thread_id"),
            "input_messages": 0,
            "output_messages": 0,
        }
        activity.update(token_sanity_fields(activity))
        out.append(activity)
    return out


def _str_item_tag(conn: sqlite3.Connection, item_id: str, tag_key: str) -> str:
    row = conn.execute("SELECT tags_json FROM palimpsest WHERE palimpsest_id = ? LIMIT 1", (item_id,)).fetchone()
    if not row:
        return ""
    for tag in _tag_rows_from_json(row[0]):
        if tag["tag_key"] == tag_key:
            return tag["tag_value"]
    return ""


def _int_item_tag(conn: sqlite3.Connection, item_id: str, tag_key: str) -> int:
    try:
        return int(_str_item_tag(conn, item_id, tag_key) or 0)
    except ValueError:
        return 0


def token_sanity_fields(row: dict[str, Any]) -> dict[str, Any]:
    input_tokens = int(row.get("input_token_count") or 0)
    output_tokens = int(row.get("output_token_count") or 0)
    tool_tokens = int(row.get("tool_token_count") or 0)
    thinking_tokens = int(row.get("thinking_token_count") or 0)
    other_tokens = int(row.get("other_token_count") or 0)
    provider_total = int(row.get("token_count") or 0)
    component_total = input_tokens + output_tokens + tool_tokens
    balance = provider_total - component_total
    if provider_total == 0 and component_total == 0:
        status = "unavailable"
    elif balance == 0:
        status = "reconciled"
    elif balance > 0:
        status = "provider_total_has_unclassified_tokens"
    else:
        status = "components_exceed_provider_total"
    return {
        "component_token_count": component_total,
        "token_balance": balance,
        "token_sanity": status,
    }


def x_activities_from_db(limit: int | None = None) -> list[dict[str, Any]]:
    if not TWIT_DB.exists():
        return []
    sql = """
        SELECT p.status_id, p.post_url, p.author_handle, p.latest_post_timestamp, p.first_seen_at,
               p.nsfw_candidate, p.tags_json,
               COUNT(c.id) AS comment_count,
               COALESCE(SUM(c.nsfw_candidate), 0) AS comment_nsfw_count,
               COALESCE(LENGTH(pv.text), 0) AS post_chars,
               COALESCE(LENGTH(pv.text) - LENGTH(REPLACE(pv.text, ' ', '')) + 1, 0) AS post_words
        FROM posts p
        LEFT JOIN post_versions pv ON pv.post_id = p.id AND pv.version_hash = p.latest_version_hash
        LEFT JOIN comments c ON c.parent_post_id = p.id
        GROUP BY p.id
        ORDER BY COALESCE(p.latest_post_timestamp, p.first_seen_at) DESC
    """
    if limit:
        sql += " LIMIT ?"
    rows: list[sqlite3.Row] = []
    try:
        with sqlite3.connect(TWIT_DB, factory=ClosingConnection) as x_conn:
            x_conn.row_factory = sqlite3.Row
            rows = list(x_conn.execute(sql, (limit,) if limit else ()))
    except sqlite3.Error:
        return []
    activities = []
    for row in rows:
        event_at = str(row["latest_post_timestamp"] or row["first_seen_at"] or "")
        event_date = _date_from_iso(event_at)
        if not event_date:
            continue
        nsfw_count = int(row["nsfw_candidate"] or 0) + int(row["comment_nsfw_count"] or 0)
        tags = _json_list(row["tags_json"])
        status_bits = ["local private", "x"]
        if nsfw_count:
            status_bits.append("nsfw candidate")
            tags.append("nsfw")
        activities.append(
            {
                "date": event_date,
                "event_at": event_at,
                "stream": "x",
                "title": f"{row['author_handle'] or 'X'} post",
                "detail": f"{int(row['comment_count'] or 0)} replies",
                "status": " · ".join(status_bits),
                "source_ref": "twitter",
                "source_type": "twitter_post",
                "collected_at": str(row["first_seen_at"] or ""),
                "external_url": str(row["post_url"] or ""),
                "open_target": str(row["post_url"] or ""),
                "source_record_id": str(row["status_id"] or ""),
                "tags": sorted(set(tags)),
                "word_count": 0,
                "token_count": 0,
            }
        )
    return activities


def ai_chat_activities_from_private_records(limit: int | None = None) -> list[dict[str, Any]]:
    if ASSISTANT_USAGE_LATEST.exists():
        try:
            from suite.walls.assistant_usage.api import assistant_activities

            return assistant_activities(index_root=ASSISTANT_USAGE_INDEX_ROOT, limit=limit)
        except Exception:
            pass
    if not ASSISTANT_TIMELINE_RECORDS.exists():
        return []
    rows: list[dict[str, Any]] = []
    try:
        with ASSISTANT_TIMELINE_RECORDS.open(encoding="utf-8") as handle:
            for line in handle:
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                event_date = _date_from_iso(str(row.get("event_at") or ""))
                if not event_date:
                    continue
                source_type = str(row.get("source_type") or row.get("source_id") or "ai_chat")
                source_label = readable_source_type(source_type)
                source_path = str(row.get("source_path") or row.get("lineage", {}).get("raw_source") or "")
                source_record_id = str(row.get("source_record_id") or row.get("record_id") or "")
                private_text = " ".join(str(row.get(key) or "") for key in ("title", "summary"))
                token_count = int(row.get("chat_token_count") or 0)
                input_token_count = int(row.get("input_token_count") or 0)
                output_token_count = int(row.get("output_token_count") or 0)
                tool_token_count = int(row.get("tool_token_count") or 0)
                thinking_token_count = int(row.get("thinking_token_count") or 0)
                other_token_count = int(row.get("other_token_count") or 0)
                words = int(row.get("chat_word_count") or 0)
                model = str(row.get("model") or "")
                message_count = int(row.get("message_count") or 0)
                token_source = str(row.get("token_source") or "missing")
                archived = bool(row.get("is_archived"))
                status_bits = [str(row.get("parser_status") or "parsed")]
                if model:
                    status_bits.append(model)
                if archived:
                    status_bits.append("archived")
                if token_source:
                    status_bits.append(token_source)
                is_usage_event = source_type == "codex_usage_event"
                if is_usage_event:
                    title = f"{source_label} token receipt"
                    detail = "provider token accounting event, not a chat message"
                    record_kind = "token_receipt"
                    role = ""
                elif message_count:
                    title = f"{source_label} private message/event"
                    detail = f"{message_count} private message/event{'s' if message_count != 1 else ''}"
                    record_kind = "message"
                    role = ""
                else:
                    title = f"{source_label} private metadata record"
                    detail = "private assistant metadata record"
                    record_kind = "metadata"
                    role = ""
                rows.append(
                    {
                        "date": event_date,
                        "event_at": str(row.get("event_at") or ""),
                        "stream": "ai_chat",
                        "title": title,
                        "detail": detail,
                        "status": " · ".join(status_bits),
                        "source_ref": "ai_chat",
                        "source_type": source_type,
                        "source_path": source_path,
                        "source_record_id": source_record_id,
                        "open_target": source_path,
                        "collected_at": str(row.get("captured_at") or ""),
                        "tags": classify_sensitive_tags(private_text),
                        "word_count": words,
                        "token_count": token_count,
                        "input_token_count": input_token_count,
                        "output_token_count": output_token_count,
                        "tool_token_count": tool_token_count,
                        "thinking_token_count": thinking_token_count,
                        "other_token_count": other_token_count,
                        "model": model,
                        "message_count": message_count,
                        "is_archived": archived,
                        "token_source": token_source,
                        "record_kind": record_kind,
                        "role": role,
                        "model_source": "legacy_private_timeline" if model else "",
                    }
                )
                if limit and len(rows) >= limit:
                    break
    except OSError:
        return []
    return rows


AI_VISIBLE_SOURCES = {
    "codex_usage_event": "Codex local",
    "codex_session_jsonl": "Codex local",
    "codex_app_support": "Codex local",
    "claude_code_jsonl": "Claude local",
    "claude_desktop_app_support": "Claude local",
    "chatgpt_web_export": "ChatGPT web export",
    "claude_web_export": "Claude web export",
}


def ai_visible_source(source_type: str) -> str:
    return AI_VISIBLE_SOURCES.get(source_type, "Unmapped assistant source")


def _ai_period_usage_payload_from_db(conn: sqlite3.Connection, params: dict[str, list[str]]) -> dict[str, Any]:
    started = time.perf_counter()
    detail = str((params.get("detail") or [""])[0]).lower() in {"1", "true", "yes", "full"}
    filters = ["COALESCE(NULLIF(event_at,''), NULLIF(happened_at,'')) <> ''"]
    values: list[Any] = []
    v2_clause, v2_values = _aichat_v2_clause(conn)
    if v2_clause:
        filters.append("sync_status = ?")
        values.extend(v2_values)
    exact = _date_param(params, "date")
    start = _date_param(params, "from")
    end = _date_param(params, "to")
    year = _int_param(params, "year", 0) if "year" in params else 0
    month = _int_param(params, "month", 0) if "month" in params else 0
    if exact:
        filters.append("substr(COALESCE(NULLIF(event_at,''), NULLIF(happened_at,'')), 1, 10) = ?")
        values.append(exact.isoformat())
    if start:
        filters.append("substr(COALESCE(NULLIF(event_at,''), NULLIF(happened_at,'')), 1, 10) >= ?")
        values.append(start.isoformat())
    if end:
        filters.append("substr(COALESCE(NULLIF(event_at,''), NULLIF(happened_at,'')), 1, 10) <= ?")
        values.append(end.isoformat())
    if year:
        filters.append("substr(COALESCE(NULLIF(event_at,''), NULLIF(happened_at,'')), 1, 4) = ?")
        values.append(f"{year:04d}")
    if month:
        filters.append("substr(COALESCE(NULLIF(event_at,''), NULLIF(happened_at,'')), 6, 2) = ?")
        values.append(f"{month:02d}")
    where_sql = " AND ".join(filters)
    total_row = conn.execute(
        f"""
        SELECT
          COUNT(*) AS records,
          COUNT(DISTINCT COALESCE(NULLIF(source_thread_id,''), NULLIF(source_chat_id,''), NULLIF(aichat_chat_id,''), source_record_id)) AS threads,
          SUM(CASE WHEN row_type='message' AND LOWER(COALESCE(role,'')) IN ('user','human') THEN 1 ELSE 0 END) AS input_messages,
          SUM(CASE WHEN row_type='message' AND LOWER(COALESCE(role,'')) IN ('assistant','agent') THEN 1 ELSE 0 END) AS output_messages,
          SUM(CASE WHEN row_type='chat' THEN 1 ELSE 0 END) AS metadata_records,
          SUM(CASE WHEN row_type='token_receipt' THEN 1 ELSE 0 END) AS token_receipts,
          SUM(CASE WHEN row_type='token_receipt' THEN COALESCE(input_tokens,0) ELSE 0 END) AS input_tokens,
          SUM(CASE WHEN row_type='token_receipt' THEN COALESCE(output_tokens,0) ELSE 0 END) AS output_tokens,
          SUM(CASE WHEN row_type='token_receipt' THEN COALESCE(reasoning_tokens,0) ELSE 0 END) AS thinking_tokens,
          SUM(CASE WHEN row_type='token_receipt' THEN COALESCE(total_tokens,0) ELSE 0 END) AS provider_total
        FROM aichats
        WHERE {where_sql}
        """,
        values,
    ).fetchone()
    source_labels = {
        "codex_local": "Codex local",
        "claude_local": "Claude local",
        "chatgpt_web": "ChatGPT web export",
        "claude_web": "Claude web export",
    }
    totals = {
        "records": int(total_row["records"] or 0) if total_row else 0,
        "threads": int(total_row["threads"] or 0) if total_row else 0,
        "input_messages": int(total_row["input_messages"] or 0) if total_row else 0,
        "output_messages": int(total_row["output_messages"] or 0) if total_row else 0,
        "metadata_records": int(total_row["metadata_records"] or 0) if total_row else 0,
        "token_receipts": int(total_row["token_receipts"] or 0) if total_row else 0,
        "input_tokens": int(total_row["input_tokens"] or 0) if total_row else 0,
        "output_tokens": int(total_row["output_tokens"] or 0) if total_row else 0,
        "thinking_tokens": int(total_row["thinking_tokens"] or 0) if total_row else 0,
        "provider_total": int(total_row["provider_total"] or 0) if total_row else 0,
    }
    sources = []
    for row in conn.execute(
        f"""
        SELECT source_lane_id,
               COUNT(*) AS records,
               COUNT(DISTINCT COALESCE(NULLIF(source_thread_id,''), NULLIF(source_chat_id,''), NULLIF(aichat_chat_id,''), source_record_id)) AS threads,
               SUM(CASE WHEN row_type='message' AND LOWER(COALESCE(role,'')) IN ('user','human') THEN 1 ELSE 0 END) AS input_messages,
               SUM(CASE WHEN row_type='message' AND LOWER(COALESCE(role,'')) IN ('assistant','agent') THEN 1 ELSE 0 END) AS output_messages,
               SUM(CASE WHEN row_type='chat' THEN 1 ELSE 0 END) AS metadata_records,
               SUM(CASE WHEN row_type='token_receipt' THEN 1 ELSE 0 END) AS token_receipts,
               SUM(CASE WHEN row_type='token_receipt' THEN COALESCE(input_tokens,0) ELSE 0 END) AS input_tokens,
               SUM(CASE WHEN row_type='token_receipt' THEN COALESCE(output_tokens,0) ELSE 0 END) AS output_tokens,
               SUM(CASE WHEN row_type='token_receipt' THEN COALESCE(reasoning_tokens,0) ELSE 0 END) AS thinking_tokens,
               SUM(CASE WHEN row_type='token_receipt' THEN COALESCE(total_tokens,0) ELSE 0 END) AS provider_total
        FROM aichats
        WHERE {where_sql}
        GROUP BY source_lane_id
        """,
        values,
    ).fetchall():
        lane = str(row["source_lane_id"] or "")
        sources.append({
            "source": source_labels.get(lane, lane or "Unmapped assistant source"),
            "records": int(row["records"] or 0),
            "threads": int(row["threads"] or 0),
            "input_messages": int(row["input_messages"] or 0),
            "output_messages": int(row["output_messages"] or 0),
            "metadata_records": int(row["metadata_records"] or 0),
            "token_receipts": int(row["token_receipts"] or 0),
            "input_tokens": int(row["input_tokens"] or 0),
            "output_tokens": int(row["output_tokens"] or 0),
            "thinking_tokens": int(row["thinking_tokens"] or 0),
            "provider_total": int(row["provider_total"] or 0),
        })
    record_kind_counts = Counter()
    for row in conn.execute(f"SELECT row_type, COUNT(*) AS c FROM aichats WHERE {where_sql} GROUP BY row_type", values).fetchall():
        row_type = str(row["row_type"] or "")
        if row_type == "chat":
            key = "conversation"
        elif row_type == "model_usage":
            key = "metadata"
        else:
            key = row_type or "metadata"
        record_kind_counts[key] += int(row["c"] or 0)
    source_counts = {item["source"]: int(item["records"] or 0) for item in sources}
    models = []
    for row in conn.execute(
        f"""
        SELECT source_lane_id,
               COALESCE(NULLIF(model,''), 'model not recorded in source') AS model,
               COUNT(*) AS records,
               COUNT(DISTINCT COALESCE(NULLIF(source_thread_id,''), NULLIF(source_chat_id,''), NULLIF(aichat_chat_id,''), source_record_id)) AS threads,
               SUM(CASE WHEN row_type='message' AND LOWER(COALESCE(role,'')) IN ('user','human') THEN 1 ELSE 0 END) AS input_messages,
               SUM(CASE WHEN row_type='message' AND LOWER(COALESCE(role,'')) IN ('assistant','agent') THEN 1 ELSE 0 END) AS output_messages,
               SUM(CASE WHEN row_type='token_receipt' THEN COALESCE(input_tokens,0) ELSE 0 END) AS input_tokens,
               SUM(CASE WHEN row_type='token_receipt' THEN COALESCE(output_tokens,0) ELSE 0 END) AS output_tokens,
               SUM(CASE WHEN row_type='token_receipt' THEN COALESCE(reasoning_tokens,0) ELSE 0 END) AS thinking_tokens,
               SUM(CASE WHEN row_type='token_receipt' THEN COALESCE(total_tokens,0) ELSE 0 END) AS provider_total
        FROM aichats
        WHERE {where_sql}
          AND row_type IN ('message','token_receipt')
        GROUP BY source_lane_id, COALESCE(NULLIF(model,''), 'model not recorded in source')
        ORDER BY provider_total DESC, records DESC
        LIMIT 200
        """,
        values,
    ).fetchall():
        lane = str(row["source_lane_id"] or "")
        models.append({
            "source": source_labels.get(lane, lane or "Unmapped assistant source"),
            "model": str(row["model"] or "model not recorded in source"),
            "input_messages": int(row["input_messages"] or 0),
            "output_messages": int(row["output_messages"] or 0),
            "threads": int(row["threads"] or 0),
            "input_tokens": int(row["input_tokens"] or 0),
            "output_tokens": int(row["output_tokens"] or 0),
            "thinking_tokens": int(row["thinking_tokens"] or 0),
            "provider_total": int(row["provider_total"] or 0),
            "records": int(row["records"] or 0),
        })
    db_daily = _aichat_daily_usage_from_db(conn, limit_days=120) if detail else []
    return with_child_source_metadata(
        {
        "schema_version": "suite-palimpsest-ai-period-usage-v2",
        "period": _period_label(params),
        "timezone": "Asia/Kolkata",
        "generated_at": datetime.now(UTC).isoformat(),
        "totals": totals,
        "sources": sources,
        "models": sorted(models, key=lambda item: (item["source"], item["model"])),
        "quality": {
            "schema_version": "suite-palimpsest-assistant-usage-quality-v2",
            "row_count": totals["records"],
            "ok": True,
            "source_counts": source_counts,
            "record_kind_counts": dict(record_kind_counts),
            "raw_payload_field_count": 0,
            "missing_model_token_rows": 0,
            "input_hash": "",
        },
        "db_daily_usage": db_daily,
        "db_latest_day": max((str(row.get("day") or "") for row in db_daily), default=""),
        "fallback_used": False,
        "fallback_reason": "",
        "detail_deferred": not detail,
        "detail_endpoint": "/api/palimpsest/ai-usage?detail=1",
        "latency": {"total_ms": _elapsed_ms(started), "detail": detail, "source": "read_api._ai_period_usage_payload_from_db"},
        },
        "assistant usage child/source-detail summary",
        AI_USAGE_SOURCE_EXCEPTION,
    )


def ai_period_usage_payload(params: dict[str, list[str]]) -> dict[str, Any]:
    started = time.perf_counter()
    detail = str((params.get("detail") or [""])[0]).lower() in {"1", "true", "yes", "full"}

    if suite_db.is_postgres():
        with suite_db.connect_postgres() as conn:
            if not detail:
                stats = _ai_chat_compact_stats(conn)
                return with_child_source_metadata(
                    {
                    "schema_version": "suite-palimpsest-ai-period-usage-summary-v1",
                    "period": _period_label(params),
                    "timezone": "Asia/Kolkata",
                    "generated_at": datetime.now(UTC).isoformat(),
                    "totals": {
                        "records": stats["rows"],
                        "threads": stats["source_sessions"],
                        "input_messages": 0,
                        "output_messages": stats["messages"],
                        "metadata_records": 0,
                        "token_receipts": stats["token_receipts"],
                        "input_tokens": 0,
                        "output_tokens": 0,
                        "thinking_tokens": 0,
                        "provider_total": 0,
                    },
                    "sources": [],
                    "models": [],
                    "quality": {"row_count": stats["rows"], "ok": True, "source_counts": {}, "record_kind_counts": stats.get("row_types", {})},
                    "db_daily_usage": [],
                    "db_latest_day": str(stats.get("latest_day") or ""),
                    "fallback_used": False,
                    "fallback_reason": "",
                    "detail_deferred": True,
                    "detail_endpoint": "/api/palimpsest/ai-usage?detail=1",
                    "compact": True,
                    "summary": stats,
                    "latency": {"total_ms": _elapsed_ms(started), "detail": False, "source": "read_api.ai_period_usage_payload"},
                    },
                    "assistant usage child/source-detail summary",
                    AI_USAGE_SOURCE_EXCEPTION,
                )
            if _aichat_has_v2_rows(conn):
                return _ai_period_usage_payload_from_db(conn, params)
            stats = _ai_chat_db_stats(conn)
            if not detail:
                return with_child_source_metadata(
                    {
                    "schema_version": "suite-palimpsest-ai-period-usage-summary-v1",
                    "period": _period_label(params),
                    "timezone": "Asia/Kolkata",
                    "generated_at": datetime.now(UTC).isoformat(),
                    "totals": {
                        "records": stats["rows"],
                        "threads": stats["source_sessions"],
                        "input_messages": 0,
                        "output_messages": 0,
                        "metadata_records": 0,
                        "token_receipts": stats["token_receipts"],
                        "input_tokens": 0,
                        "output_tokens": 0,
                        "thinking_tokens": 0,
                        "provider_total": stats["provider_tokens"],
                    },
                    "sources": [],
                    "models": [],
                    "quality": {"row_count": stats["rows"], "ok": True, "source_counts": {}, "record_kind_counts": {}},
                    "db_daily_usage": [],
                    "db_latest_day": "",
                    "fallback_used": True,
                    "fallback_reason": "DB-backed assistant_usage_v2 rows not available; compact summary uses live aichats counts",
                    "detail_deferred": True,
                    "detail_endpoint": "/api/palimpsest/ai-usage?detail=1",
                    "latency": {"total_ms": _elapsed_ms(started), "detail": False, "source": "read_api.ai_period_usage_payload"},
                    },
                    "assistant usage child/source-detail summary",
                    AI_USAGE_SOURCE_EXCEPTION,
                )
    if not detail:
        return with_child_source_metadata(
            {
            "schema_version": "suite-palimpsest-ai-period-usage-summary-v1",
            "period": _period_label(params),
            "timezone": "Asia/Kolkata",
            "generated_at": datetime.now(UTC).isoformat(),
            "totals": {"records": 0, "threads": 0, "input_messages": 0, "output_messages": 0, "metadata_records": 0, "token_receipts": 0, "input_tokens": 0, "output_tokens": 0, "thinking_tokens": 0, "provider_total": 0},
            "sources": [],
            "models": [],
            "quality": {"row_count": 0, "ok": True, "source_counts": {}, "record_kind_counts": {}},
            "db_daily_usage": [],
            "db_latest_day": "",
            "fallback_used": True,
            "fallback_reason": "legacy assistant usage rebuild deferred; use detail=1 for the full legacy path",
            "detail_deferred": True,
            "detail_endpoint": "/api/palimpsest/ai-usage?detail=1",
            "latency": {"total_ms": _elapsed_ms(started), "detail": False, "source": "read_api.ai_period_usage_payload"},
            },
            "assistant usage child/source-detail summary",
            AI_USAGE_SOURCE_EXCEPTION,
        )
    from suite.walls.assistant_usage.api import assistant_usage_for_period
    payload = assistant_usage_for_period(params=params, index_root=ASSISTANT_USAGE_INDEX_ROOT)
    payload["fallback_used"] = True
    payload["fallback_reason"] = "DB-backed assistant_usage_v2 rows not available"
    payload["latency"] = {"total_ms": _elapsed_ms(started), "detail": True, "source": "read_api.ai_period_usage_payload"}
    return with_child_source_metadata(
        payload,
        "assistant usage child/source-detail summary",
        AI_USAGE_SOURCE_EXCEPTION,
    )


def _assistant_records_for_params(params: dict[str, list[str]]) -> list[dict[str, Any]]:
    if not ASSISTANT_TIMELINE_RECORDS.exists():
        return []
    start = _date_param(params, "from")
    end = _date_param(params, "to")
    exact = _date_param(params, "date")
    year = _int_param(params, "year", 0) if "year" in params else 0
    month = _int_param(params, "month", 0) if "month" in params else 0
    rows: list[dict[str, Any]] = []
    try:
        with ASSISTANT_TIMELINE_RECORDS.open(encoding="utf-8") as handle:
            for line in handle:
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                event_date = _date_from_iso(str(row.get("event_at") or ""))
                if not event_date:
                    continue
                day = date.fromisoformat(event_date)
                if exact and day != exact:
                    continue
                if year and day.year != year:
                    continue
                if month and day.month != month:
                    continue
                if start and day < start:
                    continue
                if end and day > end:
                    continue
                rows.append(row)
    except OSError:
        return []
    return rows


def _assistant_raw_row(row: dict[str, Any], cache: dict[tuple[str, str], dict[str, Any]]) -> dict[str, Any]:
    path = str(row.get("source_path") or row.get("lineage", {}).get("raw_source") or "")
    record_id = str(row.get("source_record_id") or "")
    key = (path, record_id)
    if key in cache:
        return cache[key]
    raw: dict[str, Any] = {}
    source_type = str(row.get("source_type") or "")
    if path and record_id and source_type == "claude_code_jsonl":
        raw = _find_jsonl_row_by_id(Path(path), record_id)
    cache[key] = raw
    return raw


def _find_jsonl_row_by_id(path: Path, record_id: str) -> dict[str, Any]:
    try:
        with path.open(encoding="utf-8", errors="ignore") as handle:
            for line in handle:
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if str(row.get("uuid") or row.get("id") or "") == record_id:
                    return row
    except OSError:
        return {}
    return {}


def _assistant_record_model(row: dict[str, Any], raw: dict[str, Any]) -> str:
    model = str(row.get("model") or "")
    if model:
        return model
    message = raw.get("message") if isinstance(raw.get("message"), dict) else {}
    model = str(raw.get("model") or raw.get("model_slug") or message.get("model") or message.get("model_slug") or "")
    return model or "model not recorded in source"


def _assistant_message_direction(row: dict[str, Any], raw: dict[str, Any]) -> tuple[int, int]:
    source_type = str(row.get("source_type") or "")
    if source_type == "codex_usage_event":
        return 0, 0
    role = ""
    if raw:
        message = raw.get("message") if isinstance(raw.get("message"), dict) else {}
        role = str(message.get("role") or raw.get("type") or raw.get("role") or "")
    if not role:
        summary = str(row.get("display_summary") or "").lower()
        if " user message" in summary:
            role = "user"
        elif " assistant message" in summary:
            role = "assistant"
    if role == "user":
        return 1, 0
    if role == "assistant":
        return 0, 1
    count = int(row.get("message_count") or 0)
    return count, 0


def _period_label_from_params(params: dict[str, list[str]]) -> str:
    if params.get("date"):
        return (params.get("date") or [""])[0]
    if params.get("year") and params.get("month"):
        return f"{(params.get('year') or [''])[0]}-{int((params.get('month') or ['0'])[0]):02d}"
    if params.get("year"):
        return (params.get("year") or [""])[0]
    if params.get("from") or params.get("to"):
        return f"{(params.get('from') or [''])[0]}..{(params.get('to') or [''])[0]}"
    return "all"


SENSITIVE_TAG_KEYWORDS = {
    "nsfw": [
        "nsfw",
        "porn",
        "nude",
        "nudity",
        "sex worker",
        "sex workers",
        "prostitute",
        "escort",
        "erotic",
        "onlyfans",
        "busty",
        "xxx",
    ],
    "violence": ["murder", "riot", "war crime", "massacre"],
}


def classify_sensitive_tags(text: str) -> list[str]:
    lowered = text.lower()
    tags = []
    for tag, terms in SENSITIVE_TAG_KEYWORDS.items():
        if any(term in lowered for term in terms):
            tags.append(tag)
    return tags


def _json_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(item) for item in value if item]
    if not value:
        return []
    try:
        parsed = json.loads(str(value))
    except json.JSONDecodeError:
        return []
    if not isinstance(parsed, list):
        return []
    return [str(item) for item in parsed if item]


def word_count(text: str) -> int:
    return len(re.findall(r"\w+", text or ""))


def estimate_tokens(char_count: int, words: int) -> int:
    if char_count <= 0 and words <= 0:
        return 0
    return max((char_count + 3) // 4, int(words * 1.33))


def readable_source_type(source_type: str) -> str:
    labels = {
        "claude_code_jsonl": "Claude local JSONL",
        "codex_session_jsonl": "Codex session",
        "chatgpt_web_export": "GPT web export",
        "claude_web_export": "Claude web export",
    }
    return labels.get(source_type, source_type.replace("_", " ").title())


def _date_from_iso(value: str) -> str:
    if not value:
        return ""
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).date().isoformat()
    except ValueError:
        return value[:10] if re.match(r"\d{4}-\d{2}-\d{2}", value) else ""


def source_refs_from_db(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    return (payload_row(conn, "source_refs")["payload"] or {"refs": []}).get("refs", [])


def ref_num(refs: list[dict[str, Any]], category: str) -> int:
    for ref in refs:
        if ref.get("category") != category:
            continue
        shape = ref.get("shape", {}) or {}
        for key in ("jsonl_rows", "sources_count", "item_count", "tasks_count"):
            if key in shape:
                return int(shape.get(key) or 0)
        return int(ref.get("line_count") or 0)
    return 0


def status_payload(params: dict[str, list[str]] | None = None) -> dict[str, Any]:
    started = time.perf_counter()
    params = params or {}
    detail = _truthy_param(params, "detail")
    live_counts = detail or _truthy_param(params, "counts") or _truthy_param(params, "live_counts")
    timings: dict[str, float] = {}
    t0 = time.perf_counter()
    health = health_payload()
    timings["health_ms"] = _elapsed_ms(t0)
    t0 = time.perf_counter()
    lane_status = lanes_payload()
    timings["lanes_ms"] = _elapsed_ms(t0)
    totals = {"live": 0, "partial": 0, "hold": 0, "total": 0}
    for counts in lane_status.get("lane_summary", {}).values():
        for key in totals:
            totals[key] += int(counts.get(key, 0) or 0)
    code = {
        "available": False,
        "status": "deferred",
        "detail_endpoint": "/api/status?detail=1",
        "note": "code line inventory is deferred from the default overview because it is an expensive maintenance scan",
    }
    data_lines = {
        "available": False,
        "status": "deferred",
        "detail_endpoint": "/api/status?detail=1",
        "note": "data line inventory is deferred from the default overview because it is an expensive maintenance scan",
    }
    if detail:
        t0 = time.perf_counter()
        code = code_lines_payload()
        code["available"] = True
        timings["code_lines_ms"] = _elapsed_ms(t0)
        t0 = time.perf_counter()
        data_lines = data_lines_payload()
        data_lines["available"] = True
        timings["data_lines_ms"] = _elapsed_ms(t0)
    t0 = time.perf_counter()
    data_model = data_model_payload(compact=not detail, include_counts=live_counts)
    timings["data_model_ms"] = _elapsed_ms(t0)
    table_counts = {
        str(table.get("name") or ""): int(table.get("row_count") or 0)
        for table in (data_model.get("tables") or [])
        if isinstance(table, dict) and table.get("row_count") is not None
    }
    if live_counts:
        try:
            with db_connect() as count_conn:
                table_counts["suite_data_registry"] = int(
                    count_conn.execute('SELECT COUNT(*) AS n FROM "suite_data_registry"').fetchone()["n"] or 0
                )
        except suite_db.db_errors():
            table_counts.setdefault("suite_data_registry", 0)
    t0 = time.perf_counter()
    services = service_uptime_rows()
    timings["services_ms"] = _elapsed_ms(t0)
    t0 = time.perf_counter()
    if detail:
        actions = action_status_payload({"detail": ["1"], "limit": ["50"]})
    else:
        actions = {
            "summary": {
                "status": "deferred",
                "detail_endpoint": "/api/status?detail=1",
                "note": "action file scan is deferred from compact status",
            }
        }
    timings["actions_ms"] = _elapsed_ms(t0)
    t0 = time.perf_counter()
    request_latency_limit = 500 if detail else 50
    request_latency = _request_latency_summary(request_latency_limit)
    timings["request_latency_ms"] = _elapsed_ms(t0)
    lane_rows = []
    for root in lane_status.get("roots", []):
        root_key = str(root.get("root_key") or "")
        lane_metrics = code.get("lanes_by_product", {}).get(root_key, {})
        data_metrics = data_lines.get("lanes_by_root", {}).get(root_key, {})
        for item in root.get("lanes", []):
            lane_key = str(item.get("lane_key") or "")
            metric = lane_metrics.get(lane_key, {})
            data_metric = data_metrics.get(lane_key, {})
            lane_rows.append(
                {
                    **item,
                    "root_label": root.get("label") or item.get("root_key"),
                    "code_files": int(metric.get("files") or 0),
                    "code_lines": int(metric.get("total") or 0),
                    "backend_lines": int(metric.get("backend_lines") or metric.get("backend") or 0),
                    "ui_lines": int(metric.get("ui_lines") or metric.get("frontend") or 0),
                    "data_lines": int(data_metric.get("data_lines") or 0),
                    "data_fact_lines": int(data_metric.get("fact_lines") or 0),
                }
            )
    return {
        "schema_version": "suite-status-v1",
        "generated_at": datetime.now(UTC).isoformat(),
        "health": health,
        "services": services,
        "uptime_window": uptime_window_payload(),
        "runtime_resources": runtime_resource_status(),
        "infra": infra_status_payload(),
        "request_latency": request_latency,
        "action_health": actions.get("summary", {}),
        "code_lines": code,
        "data_lines": data_lines,
        "data_model": data_model,
        "table_counts": table_counts,
        "table_counts_source": (
            "data_model compact live count(*) over approved Palimpsest tables"
            if table_counts else
            "deferred; call /api/status?counts=1 for compact live counts or /api/status?detail=1 for full scans"
        ),
        "read_contract": PRODUCT_READ_CONTRACT,
        "read_contract_audit": child_read_contract_audit(),
        "lane_totals": totals,
        "lane_summary": lane_status.get("lane_summary", {}),
        "lanes": lane_rows,
        "source_modes": status_source_modes(),
        "storage": health.get("storage", DEFAULT_STORAGE),
        "latency": {
            **timings,
            "total_ms": _elapsed_ms(started),
            "detail": detail,
            "mode": "detail" if detail else "compact",
            "live_counts": live_counts,
            "deferred_sections": [] if detail else [
                "code_lines",
                "data_lines",
                "actions_deep_scan",
                *(["data_model_counts"] if not live_counts else []),
            ],
            "detail_endpoint": "/api/status?detail=1",
            "live_counts_endpoint": "/api/status?counts=1",
            "source": "read_api.status_payload",
        },
    }


def status_source_modes() -> dict[str, str]:
    storage_path = storage_path_string()
    return {
        "services": "live PID files, process liveness, TCP listen probes, and process elapsed time; uptime history is a connection-local runtime projection, not a product DB table",
        "lanes": "tool/control rows loaded from suite-data-gate.json; these gate, rate, maintain, import, and display the data, but are not product data tables",
        "code_lines": "tool/code inventory computed into a connection-local runtime projection; it is maintenance metadata, not product data",
        "data_lines": f"live aggregate over approved product tables in {storage_path}; palimpsest is the parent table and every child table joins to it by palimpsest_id",
    }


def child_read_contract_audit() -> dict[str, Any]:
    child_tables = list(CHILD_TABLE_NAMES)
    return {
        "schema_version": "suite-read-contract-audit-v1",
        **PRODUCT_READ_CONTRACT,
        "direct_child_table_reads": [
            {
                "surface": "/api/data/table",
                "tables": child_tables,
                "classification": "admin/source-detail exception",
                "label": CHILD_SOURCE_LABEL,
                "justification": "Generic data browser for inspecting live table shape, source detail, and ingestion/debug rows.",
            },
            {
                "surface": "/api/palimpsest/tool/<tool>",
                "tables": child_tables,
                "classification": "tool/source-detail exception",
                "label": CHILD_SOURCE_LABEL,
                "justification": "Tool pages expose lane-specific detail and operator controls; normal product projections should prefer palimpsest father rows.",
            },
            {
                "surface": "/api/palimpsest/aichat/*",
                "tables": ["aichats"],
                "classification": "child detail exception",
                "label": CHILD_SOURCE_LABEL,
                "justification": "Thread readers need message/tool/token detail that is intentionally stored in the aichats child mirror.",
            },
            {
                "surface": "/api/palimpsest/meeting/*",
                "tables": ["meetings"],
                "classification": "child detail exception",
                "label": CHILD_SOURCE_LABEL,
                "justification": "Meeting artifact views need transcript/media validation detail behind the father timeline row.",
            },
        ],
        "product_father_reads": [
            "/api/items",
            "/api/search",
            "/api/search/items",
            "/api/palimpsest/activity-index",
            "/api/palimpsest/activities",
            "/api/search/signals",
            "/api/search/newspaper",
            "/api/annotation/overview",
            "/api/annotation/rows",
            "/api/annotation/packet-preview",
            "/api/annotation/telemetry",
        ],
        "local_source_reads": [
            {
                "surface": "/api/annotation/spend-history",
                "classification": "local ledger/source detail",
                "label": LOCAL_ANNOTATION_LEDGER_SOURCE_LABEL,
                "justification": "Spend history reads the local annotation spend ledger, not Palimpsest truth or the provider wallet.",
            },
        ],
        "known_gap": "This audit labels current direct child reads; it does not convert every detail query to a father-first join in this pass.",
    }


def data_model_payload(*, compact: bool = False, include_counts: bool = True) -> dict[str, Any]:
    started = time.perf_counter()
    approved_tables = ["palimpsest", *CHILD_TABLE_NAMES]
    if compact and not include_counts:
        tables = []
        for table_name in approved_tables:
            tables.append(
                {
                    "name": table_name,
                    "role": "parent timeline table" if table_name == "palimpsest" else "child data table",
                    "source_label": PRODUCT_SOURCE_LABEL if table_name == "palimpsest" else CHILD_SOURCE_LABEL,
                    "surface_kind": "product father projection" if table_name == "palimpsest" else "internal/admin child detail",
                    "child_read_exception": "" if table_name == "palimpsest" else "Child rows are internal ingest/source detail; product UI should prefer the palimpsest father row.",
                    "row_count": None,
                    "row_count_basis": "deferred in compact status; use /api/status?detail=1 for live counts",
                    "size_bytes": 0,
                    "joins_to": "" if table_name == "palimpsest" else "palimpsest.palimpsest_id",
                    "join_column": "" if table_name == "palimpsest" else "palimpsest_id",
                    "child_id_column": CHILD_TABLE_ID_COLUMNS.get(table_name, ""),
                    "column_count": None,
                    "columns": [],
                    "relations": [],
                    "freshness": {
                        "latest_at": "",
                        "last_24h_rows": None,
                        "delta_basis": "deferred in compact status; use /api/status?detail=1 for exact freshness scans",
                    },
                }
            )
        return {
            "schema_version": "suite-data-model-v1",
            "compact": True,
            "counts_deferred": True,
            "approved_tables": approved_tables,
            "parent_table": "palimpsest",
            "join_rule": "Every non-parent table has palimpsest_id as a foreign key to palimpsest.palimpsest_id.",
            "read_contract": PRODUCT_READ_CONTRACT,
            "read_contract_audit": child_read_contract_audit(),
            "type_source_contract": {
                "status": "active guardrail",
                "spine_rule": "product UI reads/proclaims palimpsest father rows; child rows are internal/source-detail/admin unless explicitly labeled",
                "type_field": "kind",
                "source_identity_fields": ["source_system", "source_record_id", "source_path"],
                "metadata_lanes": ["metadata_json", "annotation_json", "label", "tags_json"],
                "rule": "Compact status defers live counts, columns, sizes, and freshness; detail endpoints compute them explicitly.",
            },
            "tables": tables,
            "latency": {
                "total_ms": _elapsed_ms(started),
                "table_count": len(tables),
                "compact": True,
                "counts_deferred": True,
                "source": "read_api.data_model_payload",
            },
        }
    pg = suite_db.is_postgres()
    # Compact data-model is used by the live Suite overview. On Postgres it must
    # be a pure read path; the shared db_connect() prepares runtime temp tables
    # and can accidentally touch projection code while the UI is polling.
    conn = suite_db.connect_postgres() if (pg and compact) else (db_connect() if pg else sqlite3.connect(database_path(), timeout=30, factory=ClosingConnection))
    if not pg:
        conn.row_factory = sqlite3.Row
    with conn:
        if pg and compact:
            conn.execute("SET TRANSACTION READ ONLY")
        if compact:
            tables = []
            for table_name in approved_tables:
                try:
                    row_count = int(conn.execute(f"SELECT COUNT(*) AS n FROM {_quote_identifier(table_name)}").fetchone()["n"] or 0)
                except suite_db.db_errors():
                    row_count = 0
                compression: dict[str, Any] | None = None
                if table_name != "palimpsest":
                    try:
                        father_rows = int(
                            conn.execute(
                                f"SELECT COUNT(DISTINCT palimpsest_id) AS n FROM {_quote_identifier(table_name)} "
                                "WHERE COALESCE(palimpsest_id,'')<>''"
                            ).fetchone()["n"]
                            or 0
                        )
                    except suite_db.db_errors():
                        father_rows = 0
                    compression = {
                        "child_rows": row_count,
                        "father_rows": father_rows,
                        "child_rows_per_father": round(row_count / father_rows, 2) if father_rows else None,
                        "shape": (
                            "empty" if row_count == 0
                            else "one_to_one" if row_count == father_rows
                            else "compressed_many_to_one"
                        ),
                        "note": "How many of this child table's rows compress into how many distinct palimpsest father rows.",
                    }
                tables.append(
                    {
                        "name": table_name,
                        "role": "parent timeline table" if table_name == "palimpsest" else "child data table",
                        "source_label": PRODUCT_SOURCE_LABEL if table_name == "palimpsest" else CHILD_SOURCE_LABEL,
                        "surface_kind": "product father projection" if table_name == "palimpsest" else "internal/admin child detail",
                        "child_read_exception": "" if table_name == "palimpsest" else "Child rows are internal ingest/source detail; product UI should prefer the palimpsest father row.",
                        "row_count": row_count,
                        "row_count_basis": "count(*) compact",
                        "compression": compression,
                        "size_bytes": 0,
                        "joins_to": "" if table_name == "palimpsest" else "palimpsest.palimpsest_id",
                        "join_column": "" if table_name == "palimpsest" else "palimpsest_id",
                        "child_id_column": CHILD_TABLE_ID_COLUMNS.get(table_name, ""),
                        "column_count": None,
                        "columns": [],
                        "relations": [],
                        "freshness": {
                            "latest_at": "",
                            "last_24h_rows": None,
                            "delta_basis": "deferred in compact status; use /api/status?detail=1 for exact freshness scans",
                        },
                    }
                )
            return {
                "schema_version": "suite-data-model-v1",
                "compact": True,
                "approved_tables": approved_tables,
                "parent_table": "palimpsest",
                "join_rule": "Every non-parent table has palimpsest_id as a foreign key to palimpsest.palimpsest_id.",
                "read_contract": PRODUCT_READ_CONTRACT,
                "read_contract_audit": child_read_contract_audit(),
                "type_source_contract": {
                    "status": "active guardrail",
                    "spine_rule": "product UI reads/proclaims palimpsest father rows; child rows are internal/source-detail/admin unless explicitly labeled",
                    "type_field": "kind",
                    "source_identity_fields": ["source_system", "source_record_id", "source_path"],
                    "metadata_lanes": ["metadata_json", "annotation_json", "label", "tags_json"],
                    "rule": "Compact status uses live row estimates; exact columns/sizes/freshness are detail-only.",
                },
                "tables": tables,
                "latency": {
                    "total_ms": _elapsed_ms(started),
                    "table_count": len(tables),
                    "compact": True,
                    "source": "read_api.data_model_payload",
                },
            }
        # Real on-disk size per table: dbstat on SQLite, pg_total_relation_size on Postgres.
        size_by_table: dict[str, int] = {}
        try:
            if pg:
                size_rows = (
                    conn.execute(
                        "SELECT tablename AS name, pg_total_relation_size(quote_ident(tablename)) AS bytes "
                        "FROM pg_tables WHERE schemaname='public'"
                    )
                    if not compact
                    else []
                )
                for row in size_rows:
                    size_by_table[str(row["name"])] = int(row["bytes"] or 0)
            elif not compact:
                for row in conn.execute("SELECT name, SUM(pgsize) AS bytes FROM dbstat GROUP BY name"):
                    size_by_table[str(row["name"])] = int(row["bytes"] or 0)
        except suite_db.db_errors():
            size_by_table = {}
        def table_columns(table_name: str) -> list[str]:
            try:
                if pg:
                    rows = conn.execute(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_schema='public' AND table_name = ? "
                        "ORDER BY ordinal_position",
                        (table_name,),
                    ).fetchall()
                    return [str(row["column_name"] if hasattr(row, "keys") else row[0]) for row in rows]
                return [str(row["name"]) for row in conn.execute(f"PRAGMA table_info({_quote_identifier(table_name)})").fetchall()]
            except suite_db.db_errors():
                return []

        def table_freshness(table_name: str, columns: list[str]) -> dict[str, Any]:
            if compact:
                return {
                    "latest_at": "",
                    "last_24h_rows": None,
                    "delta_basis": "deferred in compact status; use /api/status?detail=1 for freshness scans",
                }
            stamp_col = next((col for col in TIMESTAMP_COLUMNS if col in columns), "")
            if not stamp_col:
                return {
                    "latest_at": "",
                    "last_24h_rows": None,
                    "delta_basis": "unavailable: no known timestamp column",
                }
            cutoff = (datetime.now(UTC) - timedelta(hours=24)).isoformat()
            try:
                row = conn.execute(
                    f"SELECT MAX({_quote_identifier(stamp_col)}) AS latest_at, "
                    f"SUM(CASE WHEN {_quote_identifier(stamp_col)} >= ? THEN 1 ELSE 0 END) AS last_24h_rows "
                    f"FROM {_quote_identifier(table_name)}",
                    (cutoff,),
                ).fetchone()
                return {
                    "latest_at": str(row["latest_at"] or "") if hasattr(row, "keys") else str(row[0] or ""),
                    "last_24h_rows": int((row["last_24h_rows"] if hasattr(row, "keys") else row[1]) or 0),
                    "delta_basis": f"{stamp_col} >= now-24h",
                }
            except suite_db.db_errors():
                return {
                    "latest_at": "",
                    "last_24h_rows": None,
                    "delta_basis": f"unavailable: {stamp_col} query failed",
                }

        tables = []
        for table_name in approved_tables:
            try:
                row_count = int(conn.execute(f"SELECT COUNT(*) FROM {_quote_identifier(table_name)}").fetchone()[0] or 0)
            except suite_db.db_errors():
                row_count = 0
            columns = table_columns(table_name)
            child_id_column = CHILD_TABLE_ID_COLUMNS.get(table_name, "")
            relations = []
            if table_name != "palimpsest" and "palimpsest_id" in columns:
                relations.append(
                    {
                        "from": f"{table_name}.palimpsest_id",
                        "to": "palimpsest.palimpsest_id",
                        "status": "live column present",
                    }
                )
            if table_name != "palimpsest" and child_id_column and child_id_column in columns:
                relations.append(
                    {
                        "from": f"{table_name}.{child_id_column}",
                        "to": f"{table_name} primary child id",
                        "status": "live column present",
                    }
                )
            tables.append(
                {
                    "name": table_name,
                    "role": "parent timeline table" if table_name == "palimpsest" else "child data table",
                    "source_label": PRODUCT_SOURCE_LABEL if table_name == "palimpsest" else CHILD_SOURCE_LABEL,
                    "surface_kind": "product father projection" if table_name == "palimpsest" else "internal/admin child detail",
                    "child_read_exception": "" if table_name == "palimpsest" else "Child rows are internal ingest/source detail; product UI should prefer the palimpsest father row.",
                    "row_count": row_count,
                    "size_bytes": size_by_table.get(table_name, 0),
                    "joins_to": "" if table_name == "palimpsest" else "palimpsest.palimpsest_id",
                    "join_column": "palimpsest_id" if "palimpsest_id" in columns or table_name != "palimpsest" else "",
                    "child_id_column": child_id_column,
                    "column_count": len(columns),
                    "columns": columns,
                    "relations": relations,
                    "freshness": table_freshness(table_name, columns),
                }
            )
    return {
        "schema_version": "suite-data-model-v1",
        "compact": compact,
        "approved_tables": approved_tables,
        "parent_table": "palimpsest",
        "join_rule": "Every non-parent table has palimpsest_id as a foreign key to palimpsest.palimpsest_id.",
        "read_contract": PRODUCT_READ_CONTRACT,
        "read_contract_audit": child_read_contract_audit(),
        "type_source_contract": {
            "status": "active guardrail",
            "spine_rule": "product UI reads/proclaims palimpsest father rows; child rows are internal/source-detail/admin unless explicitly labeled",
            "type_field": "kind",
            "source_identity_fields": ["source_system", "source_record_id", "source_path"],
            "metadata_lanes": ["metadata_json", "annotation_json", "label", "tags_json"],
            "id_depth": [
                "palimpsest_id: Suite item id",
                "source_system + source_record_id: source item id",
                "source_path: raw file/artifact provenance",
                "metadata_json/tags_json: thread ids, model ids, modality, and source-specific ids when present",
            ],
            "rule": "Use existing metadata first. Ask before adding durable columns, public tables, or new id levels.",
        },
        "tables": tables,
        "latency": {
            "total_ms": _elapsed_ms(started),
            "table_count": len(tables),
            "compact": compact,
            "source": "read_api.data_model_payload",
        },
    }


def _suite_registry_rows(table: str = "") -> list[dict[str, Any]]:
    try:
        with db_connect() as conn:
            if table:
                rows = conn.execute(
                    "SELECT * FROM suite_data_registry WHERE child_table = ? OR COALESCE(child_table, '') = ''",
                    (table,),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM suite_data_registry").fetchall()
            return [dict(row) for row in rows]
    except Exception:
        return []


def _compact_registry_tool(tool: dict[str, Any]) -> dict[str, Any]:
    return {
        "tool_id": tool.get("tool_id") or "",
        "label": tool.get("label") or tool.get("tool_id") or "",
        "table": tool.get("table") or "",
        "mechanism": tool.get("mechanism") or "",
        "status": tool.get("status") or "",
    }


def _compact_registry_lane(lane: dict[str, Any]) -> dict[str, Any]:
    tool_ids = lane.get("tool_ids") if isinstance(lane.get("tool_ids"), list) else []
    tools = lane.get("tools") if isinstance(lane.get("tools"), list) else []
    data_points = lane.get("data_points") if isinstance(lane.get("data_points"), list) else []
    return {
        "lane_id": lane.get("lane_id") or "",
        "label": lane.get("label") or lane.get("lane_id") or "",
        "direction": lane.get("direction") or "",
        "mechanism": lane.get("mechanism") or lane.get("consumer") or "",
        "provider": lane.get("provider") or "",
        "status": lane.get("status") or "",
        "data_point_count": len(data_points),
        "tool_count": len(tools) or len(tool_ids),
        "tool_ids": tool_ids,
    }


def _compact_registry_child(child: dict[str, Any]) -> dict[str, Any]:
    source_lanes = child.get("source_lanes") if isinstance(child.get("source_lanes"), list) else []
    consumption_lanes = child.get("consumption_lanes") if isinstance(child.get("consumption_lanes"), list) else []
    raw_row_types = child.get("row_types")
    row_types = list(raw_row_types) if isinstance(raw_row_types, (list, tuple)) else []
    tools = child.get("tools") if isinstance(child.get("tools"), list) else []
    locks = child.get("locks") if isinstance(child.get("locks"), list) else []
    return {
        "table": child.get("table") or "",
        "label": child.get("label") or child.get("table") or "",
        "parent_table": child.get("parent_table") or "palimpsest",
        "parent_kind": child.get("parent_kind") or "",
        "child_id_column": child.get("child_id_column") or "",
        "default_row_type": child.get("default_row_type") or "",
        "row_types": row_types,
        "row_type_count": len(row_types),
        "row_count": int(child.get("row_count") or 0),
        "size_bytes": int(child.get("size_bytes") or 0),
        "joins_to": child.get("joins_to") or "palimpsest.palimpsest_id",
        "join_column": child.get("join_column") or "palimpsest_id",
        "mother_registry_counts": child.get("mother_registry_counts") or {},
        "source_lane_count": int(child.get("source_lane_count") or len(source_lanes)),
        "consumption_lane_count": int(child.get("consumption_lane_count") or len(consumption_lanes)),
        "tool_count": int(child.get("tool_count") or len(tools)),
        "lock_count": len(locks),
        "source_lanes": [_compact_registry_lane(lane) for lane in source_lanes],
        "consumption_lanes": [_compact_registry_lane(lane) for lane in consumption_lanes],
        "tools": [_compact_registry_tool(tool) for tool in tools],
    }


def _compact_registry_payload(payload: dict[str, Any]) -> dict[str, Any]:
    compact = dict(payload)
    compact["children"] = [
        _compact_registry_child(child)
        for child in (payload.get("children") or [])
        if isinstance(child, dict)
    ]
    compact["tools"] = [
        _compact_registry_tool(tool)
        for tool in (payload.get("tools") or [])
        if isinstance(tool, dict)
    ]
    compact["compact_note"] = "Default registry response is a product/status summary. Use detail=1 for full data_points, field groups, and source-detail contracts."
    return compact


def registry_api_payload(params: dict[str, list[str]] | None = None) -> dict[str, Any]:
    started = time.perf_counter()
    params = params or {}
    table = str((params.get("table") or [""])[0] or "").strip()
    detail = _truthy_param(params, "detail")
    table_scoped_detail = bool(detail and table)
    data_model = data_model_payload(compact=(not detail) or table_scoped_detail)
    payload = suite_registry_payload(
        table=table,
        data_model=data_model,
        db_registry_rows=_suite_registry_rows(table),
    )
    if not detail:
        payload = _compact_registry_payload(payload)
    payload["compact"] = not detail
    payload["detail_deferred"] = table_scoped_detail
    if table_scoped_detail:
        payload["deferred_detail"] = {
            "reason": "table-scoped registry detail avoids the all-table data-model freshness/size scan",
            "deferred": ["full_data_model_columns", "full_data_model_size_bytes", "full_data_model_freshness"],
            "detail_endpoint": f"/api/registry?detail=1&table={quote(table)}&full_data_model=1",
        }
    if table_scoped_detail and _truthy_param(params, "full_data_model"):
        t0 = time.perf_counter()
        full_model = data_model_payload(compact=False)
        payload["data_model_detail"] = {
            "tables": [
                item
                for item in (full_model.get("tables") or [])
                if isinstance(item, dict) and item.get("name") == table
            ],
            "latency": full_model.get("latency", {}),
        }
        payload["detail_deferred"] = False
        payload["deferred_detail"]["fulfilled_ms"] = _elapsed_ms(t0)
    payload["detail_endpoint"] = "/api/registry?detail=1" + (f"&table={quote(table)}" if table else "")
    payload["latency"] = {
        "total_ms": _elapsed_ms(started),
        "compact": not detail,
        "table": table,
        "table_scoped": bool(table),
        "detail_deferred": payload.get("detail_deferred", False),
        "source": "read_api.registry_api_payload",
    }
    return payload


def data_model_api_payload(params: dict[str, list[str]] | None = None) -> dict[str, Any]:
    params = params or {}
    compact = _truthy_param(params, "compact")
    defer_counts = _truthy_param(params, "defer_counts")
    explicit_counts = _truthy_param(params, "counts") or _truthy_param(params, "live_counts")
    # Standalone compact data-model is often left open in a browser tab while the
    # Suite overview polls /api/status?counts=1. Keep this route contract-only by
    # default so a diagnostic tab cannot perturb source/detail child tables.
    include_counts = (not defer_counts) and (explicit_counts or not compact)
    return data_model_payload(compact=compact, include_counts=include_counts)


def tools_registry_api_payload() -> dict[str, Any]:
    started = time.perf_counter()
    payload = suite_tools_payload(
        data_model=data_model_payload(compact=True),
        db_registry_rows=_suite_registry_rows(),
    )
    payload["latency"] = {
        "total_ms": _elapsed_ms(started),
        "children": len(payload.get("children") or []),
        "tools": len(payload.get("tools") or []),
        "source": "read_api.tools_registry_api_payload",
    }
    return payload


def _redis_route_cache_ttl_seconds(name: str, default: int, *, maximum: int = 300) -> int:
    env_name = f"SUITE_REDIS_{name}_CACHE_TTL_SECONDS"
    try:
        return max(1, min(maximum, int(os.environ.get(env_name, str(default)))))
    except ValueError:
        return default


def _touch_read_model_mutation_marker(reason: str, *, lane: str = "", action_id: str = "") -> None:
    DB_FRESHNESS_CACHE["checked_at"] = 0.0
    payload = {
        "schema_version": "suite-read-model-mutation-marker-v1",
        "updated_at": datetime.now(UTC).isoformat(),
        "reason": str(reason or "mutation")[:120],
        "lane": str(lane or "")[:80],
        "action_id": str(action_id or "")[:120],
    }
    try:
        READ_MODEL_MUTATION_MARKER.parent.mkdir(parents=True, exist_ok=True)
        READ_MODEL_MUTATION_MARKER.write_text(json.dumps(payload, sort_keys=True) + "\n", encoding="utf-8")
    except OSError:
        pass


_LANE_CONTRACT_CACHE: dict[str, dict[str, Any]] = {}


def _lane_contract(lane: str) -> dict[str, Any]:
    if lane not in _LANE_CONTRACT_CACHE:
        _LANE_CONTRACT_CACHE[lane] = load_contract(lane)
    return _LANE_CONTRACT_CACHE[lane]


def _contract_action_prefixes(lane: str) -> tuple[str, ...]:
    actions = _lane_contract(lane).get("actions", {})
    return tuple(str(item).strip() for item in actions.get("types", []) if str(item).strip())


def _contract_routes(lane: str) -> set[str]:
    read_models = _lane_contract(lane).get("read_models", {})
    routes = {str(item).strip() for item in read_models.get("product_routes", []) if str(item).strip()}
    expanded: set[str] = set()
    for route in routes:
        expanded.add(route)
        if route.startswith("/api/palimpsest/tool/"):
            expanded.add("/api/palimpsest/tool")
        if route.startswith("/api/palimpsest/meeting/") or route == "/api/palimpsest/meeting":
            expanded.add("/api/palimpsest/meeting")
    return expanded


def _contract_freshness_paths(lane: str) -> tuple[Path, ...]:
    read_models = _lane_contract(lane).get("read_models", {})
    paths: list[Path] = []
    for value in read_models.get("source_freshness_paths", []):
        text = str(value or "").strip()
        if not text:
            continue
        path = Path(text)
        if not path.is_absolute():
            path = ROOT / path
        paths.append(path)
    return tuple(paths)


def _action_mutates_read_models(action_type: str) -> bool:
    action_type = str(action_type or "")
    if any(action_type.startswith(prefix) for prefix in _contract_action_prefixes("meetings")):
        return True
    return (
        action_type.startswith("meeting")
        or action_type.startswith("aichat")
        or action_type.startswith("finance")
        or action_type.startswith("media")
        or action_type.startswith("google")
        or action_type.startswith("gmail")
        or action_type.startswith("youtube")
        or action_type.startswith("maps")
        or action_type.startswith("charts")
        or action_type.startswith("articles")
        or action_type in {"x-collect-fresh", "twitter-collect-fresh", "xscrapin-export-existing"}
    )


def _redis_freshness_token(label: str, *paths: Path) -> str:
    parts = [label, "postgres_palimpsest"]
    for path in paths:
        try:
            stat = path.stat()
            parts.append(f"{_relative(path)}:{stat.st_mtime_ns}:{stat.st_size}")
        except OSError:
            parts.append(f"{_relative(path)}:missing")
    return "|".join(parts)


def _cache_freshness_paths(route: str, params: dict[str, list[str]]) -> tuple[Path, ...]:
    paths: list[Path] = [READ_MODEL_MUTATION_MARKER, GATE_PATH, PG_BUILD_MARKER]
    google_inventory = ROOT / "data" / "children" / "google" / "runtime" / "google-api-inventory.json"
    gmail_ids = ROOT / "data" / "children" / "google" / "runtime" / "gmail" / "gmail-message-ids.jsonl.gz"
    gmail_messages = ROOT / "data" / "children" / "google" / "runtime" / "gmail" / "gmail-messages.jsonl.gz"
    table = _single_param(params, "table")
    meeting_contract_paths = _contract_freshness_paths("meetings")
    if route == "/api/data/table":
        if table == "media":
            paths.append(MEDIA_INDEX)
        elif table == "aichats":
            paths.append(ASSISTANT_TIMELINE_RECORDS)
        elif table == "meetings":
            paths.extend(meeting_contract_paths)
        elif table == "finances":
            paths.append(FINANCE_PROVIDER_DB)
        elif table == "google":
            paths.append(google_inventory)
        elif table == "gmail":
            paths.extend([gmail_ids, gmail_messages])
    if route in {
        "/api/palimpsest/fast-home",
        "/api/palimpsest/activities",
        "/api/palimpsest/activity-index",
        "/api/palimpsest/calendar",
        "/api/palimpsest/token-stats",
        "/api/palimpsest/tool",
        "/api/tools",
        "/api/status",
        "/api/search",
        "/api/items",
        "/api/search/items",
    }:
        paths.extend([MEDIA_INDEX, ASSISTANT_TIMELINE_RECORDS, MEETING_INDEX_PATH, FINANCE_PROVIDER_DB, TWIT_DB, google_inventory, gmail_ids, gmail_messages])
    if route in {"/api/annotation/overview", "/api/annotation/rows"}:
        paths.extend([MEDIA_INDEX, ASSISTANT_TIMELINE_RECORDS, MEETING_INDEX_PATH, FINANCE_PROVIDER_DB, TWIT_DB, ann.RUN_LEDGER_PATH, ann.LEDGER_PATH])
    if route in {"/api/palimpsest/ai-usage", "/api/palimpsest/aichat/recent-threads", "/api/palimpsest/aichat/thread"}:
        paths.append(ASSISTANT_TIMELINE_RECORDS)
    if route in _contract_routes("meetings"):
        paths.extend(meeting_contract_paths)
    return tuple(dict.fromkeys(paths))


def _single_param(params: dict[str, list[str]], key: str) -> str:
    return str((params.get(key) or [""])[0]).strip()


def _fast_home_cache_key_params(params: dict[str, list[str]]) -> dict[str, list[str]]:
    requested = max(1, _int_param(params, "limit", 500) if "limit" in params else 500)
    return {"limit": [str(min(requested, 1000))]}


def cached_palimpsest_fast_home_payload(params: dict[str, list[str]]) -> dict[str, Any]:
    return runtime_optional.redis_read_through_json(
        route="/api/palimpsest/fast-home",
        namespace="read_api.palimpsest.fast_home",
        version="suite-palimpsest-fast-home-v1",
        params=params,
        key_params=_fast_home_cache_key_params(params),
        ttl_seconds=_redis_route_cache_ttl_seconds("FAST_HOME", 20, maximum=60),
        source="palimpsest father projection",
        source_label=PRODUCT_SOURCE_LABEL,
        freshness_token=lambda _params: _redis_freshness_token("fast-home", *_cache_freshness_paths("/api/palimpsest/fast-home", _params)),
        live_builder=palimpsest_fast_home_payload,
    )


def _status_cacheable(params: dict[str, list[str]]) -> bool:
    # Plain and counts-mode status reads are cache-safe; detail mode stays live
    # because it runs expensive scans callers explicitly asked to be fresh.
    return not _truthy_param(params, "detail")


def cached_status_payload(params: dict[str, list[str]]) -> dict[str, Any]:
    if not _status_cacheable(params):
        return status_payload(params)
    return runtime_optional.redis_read_through_json(
        route="/api/status",
        namespace="read_api.status.compact",
        version="suite-status-v1",
        params=params,
        ttl_seconds=_redis_route_cache_ttl_seconds("STATUS_COUNTS", 10, maximum=30),
        source="compact status/count read model",
        source_label="source: suite status read model",
        freshness_token=lambda _params: _redis_freshness_token("status-counts", *_cache_freshness_paths("/api/status", _params)),
        live_builder=status_payload,
    )


def cached_activity_index_payload(params: dict[str, list[str]] | None = None) -> dict[str, Any]:
    params = params or {}
    if _truthy_param(params, "detail", "full"):
        return activity_index_payload(params)
    return runtime_optional.redis_read_through_json(
        route="/api/palimpsest/activity-index",
        namespace="read_api.palimpsest.activity_index",
        version="suite-palimpsest-activity-index-v1",
        params=params,
        key_params={},
        ttl_seconds=_redis_route_cache_ttl_seconds("ACTIVITY_INDEX", 120, maximum=300),
        source="palimpsest father projection",
        source_label=PRODUCT_SOURCE_LABEL,
        freshness_token=lambda _params: _redis_freshness_token("activity-index", *_cache_freshness_paths("/api/palimpsest/activity-index", _params)),
        live_builder=activity_index_payload,
    )


def _activities_cacheable(params: dict[str, list[str]]) -> bool:
    child_detail = str(
        (params.get("source") or params.get("detail") or params.get("child_detail") or [""])[0]
    ).lower() in {"child", "internal", "source-detail", "source_detail", "1", "true", "yes", "full"}
    return not child_detail and not _truthy_param(params, "detail", "full")


def _activities_cache_key_params(params: dict[str, list[str]]) -> dict[str, list[str]]:
    limit_info = _bounded_limit(
        params,
        default=ACTIVITY_QUERY_LIMIT_DEFAULT,
        max_limit=ACTIVITY_QUERY_LIMIT_MAX,
        detail_max_limit=ACTIVITY_QUERY_DETAIL_LIMIT_MAX,
        detail=False,
    )
    key_params: dict[str, list[str]] = {"limit": [str(limit_info["limit"])]}
    stream = _single_param(params, "stream")
    if stream in PALIMPSEST_ACTIVITY_STREAMS:
        key_params["stream"] = [stream]
    for key in ("date", "from", "to"):
        day = _date_param(params, key)
        if day:
            key_params[key] = [day.isoformat()]
    month_day = _single_param(params, "month_day")
    if re.fullmatch(r"\d{2}-\d{2}", month_day):
        key_params["month_day"] = [month_day]
    year = _int_param(params, "year", 0) if "year" in params else 0
    if year > 0:
        key_params["year"] = [str(year)]
    month = _int_param(params, "month", 0) if "month" in params else 0
    if 1 <= month <= 12:
        key_params["month"] = [str(month)]
    return key_params


def cached_activities_payload(params: dict[str, list[str]]) -> dict[str, Any]:
    if not _activities_cacheable(params):
        return activities_payload(params)
    return runtime_optional.redis_read_through_json(
        route="/api/palimpsest/activities",
        namespace="read_api.palimpsest.activities",
        version="suite-palimpsest-activities-v1",
        params=params,
        key_params=_activities_cache_key_params(params),
        ttl_seconds=_redis_route_cache_ttl_seconds("ACTIVITIES", 20, maximum=60),
        source="palimpsest father projection",
        source_label=PRODUCT_SOURCE_LABEL,
        freshness_token=lambda _params: _redis_freshness_token("activities", *_cache_freshness_paths("/api/palimpsest/activities", _params)),
        live_builder=activities_payload,
    )


def cached_tools_registry_api_payload(params: dict[str, list[str]] | None = None) -> dict[str, Any]:
    params = params or {}
    return runtime_optional.redis_read_through_json(
        route="/api/tools",
        namespace="read_api.tools.registry",
        version="suite-tools-registry-v1",
        params=params,
        key_params={},
        ttl_seconds=_redis_route_cache_ttl_seconds("TOOLS", 45, maximum=120),
        source="suite registry/control read model",
        source_label="source: suite registry/control",
        freshness_token=lambda _params: _redis_freshness_token("tools-registry", SOURCE_REFS_PATH, *_cache_freshness_paths("/api/tools", _params)),
        live_builder=lambda _params: tools_registry_api_payload(),
    )


def _aichat_thread_key(row: dict[str, Any]) -> str:
    row_type = str(row.get("row_type") or "")
    lane = str(row.get("source_lane_id") or "")
    source_record_id = str(row.get("source_record_id") or "").strip()
    source_chat_id = str(row.get("source_chat_id") or "").strip()
    # Web-export conversation metadata stores the raw conversation id as the
    # record id, while message rows store that same id in source_chat_id.
    # Use the shared source id so the metadata row does not become a blank
    # duplicate thread card.
    if row_type == "chat" and lane in {"chatgpt_web", "claude_web"} and source_record_id:
        return source_record_id
    if source_chat_id:
        return source_chat_id
    for key in (
        "aichat_chat_id",
        "source_thread_id",
        "source_conversation_id",
        "source_session_id",
        "palimpsest_id",
        "source_record_id",
    ):
        value = str(row.get(key) or "").strip()
        if value:
            return value
    return ""


def _aichat_generic_title(value: str) -> bool:
    text = str(value or "").strip().lower()
    if not text:
        return True
    return any(
        marker in text
        for marker in (
            " tool call",
            " assistant message",
            " user message",
            " system message",
            " local message",
            " token receipt",
            " model usage",
            " unknown message",
            "codex session ",
            "claude session ",
        )
    )


def _aichat_snippet(value: Any, limit: int = 110) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    text = re.sub(r"<[^>]{1,40}>", "", text).strip()
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def _aichat_title_candidate(row: dict[str, Any]) -> str:
    title = _aichat_readable_text(row.get("title") or "", 90)
    if title and not _aichat_generic_title(title):
        return title
    role = str(row.get("role") or "").lower()
    row_type = str(row.get("row_type") or "").lower()
    text = _aichat_readable_text(row.get("content_text") or row.get("conversation_text") or "", 110)
    if text and (row_type == "message" or role in {"user", "assistant", "system", "tool"}):
        return text
    return title


def _aichat_thread_hash(path: Path) -> str:
    return "thread:" + hashlib.sha256(str(path).encode("utf-8")).hexdigest()[:24]


def _aichat_source_paths() -> dict[str, str]:
    now = time.time()
    cached = _AICHAT_SOURCE_PATH_CACHE.get("paths")
    if isinstance(cached, dict) and now - float(_AICHAT_SOURCE_PATH_CACHE.get("built_at") or 0) < 90:
        return cached
    paths: dict[str, str] = {}
    for root in (Path.home() / ".codex" / "sessions", CLAUDE_PROJECTS_ROOT):
        if not root.exists():
            continue
        for dirpath, _, filenames in os.walk(root, onerror=lambda _: None):
            for filename in filenames:
                if not filename.endswith(".jsonl"):
                    continue
                path = Path(dirpath) / filename
                paths[_aichat_thread_hash(path)] = str(path)
    _AICHAT_SOURCE_PATH_CACHE["built_at"] = now
    _AICHAT_SOURCE_PATH_CACHE["paths"] = paths
    return paths


def _aichat_source_path(thread_key: str) -> Path | None:
    raw = str(thread_key or "").strip()
    if not raw.startswith("thread:"):
        return None
    value = _aichat_source_paths().get(raw)
    return Path(value) if value else None


def _message_content_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "\n".join(part for part in (_message_content_text(item) for item in value) if part)
    if isinstance(value, dict):
        if value.get("type") in {"input_text", "output_text", "text"} and value.get("text") is not None:
            return _message_content_text(value.get("text"))
        for key in ("text", "content", "value", "result", "output"):
            if key in value:
                text = _message_content_text(value.get(key))
                if text:
                    return text
    return ""


def _codex_source_message_text(path: Path, source_record_id: str) -> str:
    try:
        index = int(str(source_record_id).rsplit(":", 1)[-1])
    except ValueError:
        return ""
    try:
        with path.open(encoding="utf-8") as handle:
            for row_index, line in enumerate(handle):
                if row_index != index:
                    continue
                row = json.loads(line)
                payload = row.get("payload") if isinstance(row.get("payload"), dict) else {}
                if row.get("type") == "response_item" and payload.get("type") == "message":
                    return _message_content_text(payload.get("content"))
                return ""
    except (OSError, json.JSONDecodeError):
        return ""
    return ""


def _codex_source_message_map(path: Path, source_record_ids: set[str]) -> dict[str, str]:
    needed: dict[int, str] = {}
    for record_id in source_record_ids:
        try:
            needed[int(str(record_id).rsplit(":", 1)[-1])] = record_id
        except ValueError:
            continue
    if not needed:
        return {}
    out: dict[str, str] = {}
    try:
        with path.open(encoding="utf-8") as handle:
            for row_index, line in enumerate(handle):
                record_id = needed.get(row_index)
                if not record_id:
                    continue
                row = json.loads(line)
                payload = row.get("payload") if isinstance(row.get("payload"), dict) else {}
                if row.get("type") == "response_item" and payload.get("type") == "message":
                    out[record_id] = _message_content_text(payload.get("content"))
                if len(out) >= len(needed):
                    break
    except (OSError, json.JSONDecodeError):
        return out
    return out


def _claude_source_message_text(path: Path, source_record_id: str) -> str:
    try:
        with path.open(encoding="utf-8") as handle:
            for line in handle:
                row = json.loads(line)
                if str(row.get("uuid") or row.get("id") or "") != source_record_id:
                    continue
                message = row.get("message") if isinstance(row.get("message"), dict) else {}
                return _message_content_text(message.get("content") or message.get("text") or row.get("content") or row.get("text"))
    except (OSError, json.JSONDecodeError):
        return ""
    return ""


def _claude_source_message_map(path: Path, source_record_ids: set[str]) -> dict[str, str]:
    needed = {str(record_id) for record_id in source_record_ids if record_id}
    if not needed:
        return {}
    out: dict[str, str] = {}
    try:
        with path.open(encoding="utf-8") as handle:
            for line in handle:
                row = json.loads(line)
                record_id = str(row.get("uuid") or row.get("id") or "")
                if record_id not in needed:
                    continue
                message = row.get("message") if isinstance(row.get("message"), dict) else {}
                out[record_id] = _message_content_text(message.get("content") or message.get("text") or row.get("content") or row.get("text"))
                if len(out) >= len(needed):
                    break
    except (OSError, json.JSONDecodeError):
        return out
    return out


def _aichat_source_message_text(path: Path | None, lane: str, source_record_id: str) -> str:
    if not path or not source_record_id:
        return ""
    if "codex" in lane:
        return _codex_source_message_text(path, source_record_id)
    if "claude" in lane:
        return _claude_source_message_text(path, source_record_id)
    return ""


def _aichat_source_message_map(path: Path | None, lane: str, source_record_ids: set[str]) -> dict[str, str]:
    if not path or not source_record_ids:
        return {}
    if "codex" in lane:
        return _codex_source_message_map(path, source_record_ids)
    if "claude" in lane:
        return _claude_source_message_map(path, source_record_ids)
    return {}


def _aichat_source_preview(thread_key: str, lane: str, limit: int = 160) -> str:
    path = _aichat_source_path(thread_key)
    if not path:
        return ""
    try:
        if "codex" in lane:
            with path.open(encoding="utf-8") as handle:
                for line in handle:
                    row = json.loads(line)
                    payload = row.get("payload") if isinstance(row.get("payload"), dict) else {}
                    if row.get("type") == "response_item" and payload.get("type") == "message" and payload.get("role") == "user":
                        text = _message_content_text(payload.get("content"))
                        if text and not _aichat_context_noise(text):
                            return _aichat_snippet(text, limit)
        if "claude" in lane:
            with path.open(encoding="utf-8") as handle:
                for line in handle:
                    row = json.loads(line)
                    message = row.get("message") if isinstance(row.get("message"), dict) else {}
                    role = str(message.get("role") or row.get("type") or row.get("role") or "")
                    if role == "user":
                        text = _message_content_text(message.get("content") or message.get("text") or row.get("content") or row.get("text"))
                        if text and not _aichat_context_noise(text):
                            return _aichat_snippet(text, limit)
    except (OSError, json.JSONDecodeError):
        return ""
    return ""


def _aichat_context_noise(text: str) -> bool:
    stripped = str(text or "").lstrip()
    return stripped.startswith(("<permissions instructions>", "<app-context>", "<collaboration_mode>", "# AGENTS.md instructions"))


def _aichat_readable_text(value: Any, limit: int = 180) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    if _aichat_context_noise(text):
        return ""
    if text.startswith("{") and len(text) < 20000:
        status_match = re.search(r'"status"\s*:\s*\{\s*"(completed|errored)"\s*:\s*"([^"]+)', text, flags=re.S)
        if status_match and '"agent_path"' in text:
            label = "Subagent completed" if status_match.group(1) == "completed" else "Subagent errored"
            detail = status_match.group(2).replace("\\n", " ").replace("\\t", " ")
            return _aichat_snippet(f"{label}: {detail}", limit)
        try:
            payload = json.loads(text)
        except json.JSONDecodeError:
            payload = None
        if isinstance(payload, dict):
            status = payload.get("status") if isinstance(payload.get("status"), dict) else {}
            for key, label in (("completed", "Subagent completed"), ("errored", "Subagent errored")):
                detail = status.get(key)
                if isinstance(detail, str) and detail.strip():
                    return _aichat_snippet(f"{label}: {detail}", limit)
            if payload.get("agent_path") and status:
                return _aichat_snippet("Subagent status update", limit)
    text = re.sub(r"^PLEASE IMPLEMENT THIS PLAN:\s*", "", text, flags=re.I).strip()
    text = re.sub(r"^#+\s*", "", text).strip()
    if _aichat_context_noise(text):
        return ""
    return _aichat_snippet(text, limit)


def _aichat_model_names(value: Any) -> list[str]:
    names: list[str] = []
    for part in str(value or "").split(","):
        name = part.strip()
        if name and name not in names:
            names.append(name)
    return names


def aichat_recent_threads_payload(params: dict[str, list[str]]) -> dict[str, Any]:
    started = time.perf_counter()
    limit = min(100, max(1, _int_param(params, "limit", 25)))
    sample = min(25000, max(1000, _int_param(params, "sample", 2500)))
    source_preview = str((params.get("source_preview") or ["0"])[0] or "").strip().lower() in {"1", "true", "yes"}
    filters = []
    values: list[Any] = []
    date_filter = str((params.get("date") or [""])[0] or "").strip()
    year_filter = str((params.get("year") or [""])[0] or "").strip()
    month_day_filter = str((params.get("month_day") or [""])[0] or "").strip()
    event_expr = "COALESCE(NULLIF(event_at,''), NULLIF(happened_at,''), NULLIF(created_at,''))"
    range_expr = "event_at"
    if re.match(r"^\d{4}-\d{2}-\d{2}$", date_filter):
        start_utc, end_utc = _utc_range_for_local_day(date.fromisoformat(date_filter))
        filters.append(f"{range_expr} >= ? AND {range_expr} < ?")
        values.extend([start_utc, end_utc])
    else:
        if re.match(r"^\d{4}$", year_filter):
            start_utc, end_utc = _utc_range_for_local_year(int(year_filter))
            filters.append(f"{range_expr} >= ? AND {range_expr} < ?")
            values.extend([start_utc, end_utc])
        if re.match(r"^\d{2}-\d{2}$", month_day_filter):
            prev_month_day = _previous_month_day(month_day_filter)
            if prev_month_day:
                filters.append(f"(substr({event_expr}, 6, 5) = ? OR substr({event_expr}, 6, 5) = ?)")
                values.extend([month_day_filter, prev_month_day])
            else:
                filters.append(f"substr({event_expr}, 6, 5) = ?")
                values.append(month_day_filter)
    where = f"WHERE {' AND '.join(filters)}" if filters else ""
    sql = f"""
        SELECT aichat_id, palimpsest_id, title, source_record_id, event_at, happened_at, created_at,
               row_type, source_lane_id, source_provider, aichat_chat_id, source_chat_id,
               source_conversation_id, source_session_id, source_thread_id, role, model,
               total_tokens, substr(content_text, 1, 800) AS content_text, substr(conversation_text, 1, 800) AS conversation_text
        FROM aichats
        {where}
        ORDER BY event_at DESC, source_row_number DESC
        LIMIT ?
    """
    groups: dict[str, dict[str, Any]] = {}
    with db_connect() as conn:
        rows = [dict(row) for row in conn.execute(sql, (*values, sample)).fetchall()]
    for row in rows:
        thread_id = _aichat_thread_key(row)
        if not thread_id:
            continue
        item = groups.setdefault(
            thread_id,
            {
                "thread_id": thread_id,
                "title": _aichat_title_candidate(row) or thread_id,
                "preview": _aichat_readable_text(row.get("content_text") or row.get("conversation_text") or "", 180),
                "latest_at": row.get("event_at") or row.get("happened_at") or row.get("created_at") or "",
                "source_lane_id": row.get("source_lane_id") or "",
                "source_provider": row.get("source_provider") or "",
                "source_chat_id": row.get("source_chat_id") or "",
                "model": row.get("model") or "",
                "_models": set(),
                "rows": 0,
                "messages": 0,
                "text_rows": 0,
                "tokens": 0,
                "has_text": False,
                "_user_title_seen": False,
            },
        )
        item["rows"] += 1
        if str(row.get("row_type") or "") == "message":
            item["messages"] += 1
        item["tokens"] += int(row.get("total_tokens") or 0)
        text_present = bool(str(row.get("content_text") or row.get("conversation_text") or "").strip())
        item["has_text"] = bool(item["has_text"] or text_present)
        if text_present:
            item["text_rows"] += 1
        row_models = _aichat_model_names(row.get("model"))
        if not item.get("model") and row_models:
            item["model"] = row_models[0]
        for model_name in row_models:
            item["_models"].add(model_name)
        candidate = _aichat_title_candidate(row)
        if candidate and _aichat_generic_title(str(item.get("title") or "")):
            item["title"] = candidate
        elif candidate and str(row.get("role") or "").lower() == "user" and not item.get("_user_title_seen"):
            item["title"] = candidate
            item["_user_title_seen"] = True
        if not item.get("preview"):
            item["preview"] = _aichat_readable_text(row.get("content_text") or row.get("conversation_text") or "", 180)
        latest = str(row.get("event_at") or row.get("happened_at") or row.get("created_at") or "")
        if latest > str(item["latest_at"] or ""):
            item["latest_at"] = latest
    filtered_threads = []
    for item in groups.values():
        local_latest_date = _local_day(item.get("latest_at"))
        if date_filter and local_latest_date != date_filter:
            continue
        if year_filter and local_latest_date[:4] != year_filter:
            continue
        if month_day_filter and local_latest_date[5:10] != month_day_filter:
            continue
        models = sorted(item.pop("_models", set()))
        item["models"] = models[:6]
        item["model_count"] = len(models)
        if source_preview and (
            not item.get("has_text")
            or _aichat_generic_title(str(item.get("title") or ""))
            or _aichat_context_noise(str(item.get("title") or ""))
        ) and item.get("source_chat_id"):
            source_preview = _aichat_source_preview(str(item.get("source_chat_id") or ""), str(item.get("source_lane_id") or ""))
            if source_preview:
                item["title"] = source_preview
                item["preview"] = source_preview
                item["has_text"] = True
        clean_title = _aichat_readable_text(item.get("title") or "", 120)
        clean_preview = _aichat_readable_text(item.get("preview") or "", 180)
        if clean_title and not _aichat_generic_title(clean_title):
            item["title"] = clean_title
        elif clean_preview:
            item["title"] = clean_preview
        if clean_preview:
            item["preview"] = clean_preview
        item.pop("_user_title_seen", None)
        filtered_threads.append(item)
    threads = sorted(filtered_threads, key=lambda item: str(item.get("latest_at") or ""), reverse=True)[:limit]
    payload = with_product_source_metadata(
        {
        "schema_version": "suite-aichat-recent-threads-v1",
        "generated_at": datetime.now(UTC).isoformat(),
        "limit": limit,
        "sample_rows": sample,
        "filters": {"date": date_filter, "year": year_filter, "month_day": month_day_filter},
        "threads": threads,
        "latency": {"total_ms": _elapsed_ms(started), "sample_rows": sample, "thread_count": len(threads), "source_preview": source_preview, "source": "read_api.aichat_recent_threads_payload"},
        },
        "assistant chat product thread index",
        source_detail="aichats child rows are used as the current projection source for grouped thread facts",
    )
    payload["detail_source_label"] = CHILD_SOURCE_LABEL
    payload["detail_exception_reason"] = AICHAT_SOURCE_EXCEPTION
    return payload


def aichat_thread_payload(thread_id: str, params: dict[str, list[str]] | None = None) -> tuple[int, dict[str, Any]]:
    started = time.perf_counter()
    params = params or {}
    thread_id = unquote(str(thread_id or "")).strip()
    if not thread_id:
        return 400, with_child_source_metadata(
            {"error": "thread id is required"},
            "assistant chat child thread detail",
            AICHAT_SOURCE_EXCEPTION,
        )
    limit = min(5000, max(1, _int_param(params, "limit", 2000)))
    base_select = """
        SELECT aichat_id, palimpsest_id, title, summary, source_record_id, event_at, happened_at,
               created_at, row_type, source_lane_id, source_provider, aichat_chat_id, source_chat_id,
               source_conversation_id, source_session_id, source_thread_id, source_message_id,
               source_parent_message_id, source_turn_id, source_row_number, role, model, content_text,
               conversation_text,
               tool_name, input_tokens, output_tokens, reasoning_tokens, cached_input_tokens,
               tool_tokens, total_tokens
        FROM aichats
    """
    order_sql = """
        ORDER BY COALESCE(NULLIF(event_at,''), NULLIF(happened_at,''), NULLIF(created_at,'')) ASC,
                 source_row_number ASC
        LIMIT ?
    """
    key_hint = str((params.get("key") or [""])[0] or "").strip()
    safe_keys = {
        "source_chat_id",
        "aichat_chat_id",
        "source_thread_id",
        "source_conversation_id",
        "source_session_id",
        "source_record_id",
        "palimpsest_id",
    }
    if thread_id.startswith(("item:", "aichat_chat_")):
        sql = base_select + """
        WHERE aichat_chat_id = ?
           OR palimpsest_id = ?
        ORDER BY COALESCE(NULLIF(event_at,''), NULLIF(happened_at,''), NULLIF(created_at,'')) ASC,
                 source_row_number ASC
        LIMIT ?
        """
        query_args: tuple[Any, ...] = (thread_id, thread_id, limit)
        query_mode = "father_or_chat_id"
    else:
        fallback_keys = ("source_chat_id", "aichat_chat_id", "source_thread_id", "source_conversation_id", "source_session_id", "palimpsest_id")
        ordered_keys = [key_hint] if key_hint in safe_keys else []
        ordered_keys.extend([key for key in fallback_keys if key not in ordered_keys])
        sql = ""
        query_args = ()
        rows = []
        query_mode = ""
        with db_connect() as conn:
            for key in ordered_keys:
                candidate_sql = base_select + f" WHERE {key} = ? " + order_sql
                candidate_rows = [dict(row) for row in conn.execute(candidate_sql, (thread_id, limit)).fetchall()]
                if candidate_rows:
                    rows = candidate_rows
                    query_mode = key
                    break
        sql = ""
        query_args = ()
    if sql:
        with db_connect() as conn:
            rows = [dict(row) for row in conn.execute(sql, query_args).fetchall()]
    messages = []
    source_paths: dict[str, Path | None] = {}
    source_record_groups: dict[tuple[str, str], set[str]] = {}
    for row in rows:
        source_chat = str(row.get("source_chat_id") or "")
        lane = str(row.get("source_lane_id") or "")
        if source_chat not in source_paths:
            source_paths[source_chat] = _aichat_source_path(source_chat)
        if (
            str(row.get("row_type") or "") == "message"
            and not str(row.get("content_text") or row.get("conversation_text") or "").strip()
            and str(row.get("source_record_id") or "")
        ):
            source_record_groups.setdefault((source_chat, lane), set()).add(str(row.get("source_record_id") or ""))
    source_texts: dict[tuple[str, str], str] = {}
    for (source_chat, lane), record_ids in source_record_groups.items():
        for record_id, text in _aichat_source_message_map(source_paths.get(source_chat), lane, record_ids).items():
            source_texts[(source_chat, record_id)] = text
    for row in rows:
        source_chat = str(row.get("source_chat_id") or "")
        body_text = row.get("content_text") or row.get("conversation_text") or ""
        content_source = "table"
        if not body_text and str(row.get("row_type") or "") == "message":
            body_text = source_texts.get((source_chat, str(row.get("source_record_id") or "")), "")
            content_source = "local_source" if body_text else "metadata_only"
        context_noise = _aichat_context_noise(str(body_text or ""))
        messages.append(
            {
                "aichat_id": row.get("aichat_id") or "",
                "title": row.get("title") or "",
                "summary": row.get("summary") or "",
                "row_type": row.get("row_type") or "",
                "role": row.get("role") or "",
                "model": row.get("model") or "",
                "content_text": body_text,
                "content_source": content_source,
                "context_noise": context_noise,
                "tool_name": row.get("tool_name") or "",
                "event_at": row.get("event_at") or row.get("happened_at") or row.get("created_at") or "",
                "source_lane_id": row.get("source_lane_id") or "",
                "source_provider": row.get("source_provider") or "",
                "source_message_id": row.get("source_message_id") or "",
                "source_parent_message_id": row.get("source_parent_message_id") or "",
                "source_turn_id": row.get("source_turn_id") or "",
                "tokens": {
                    "input": int(row.get("input_tokens") or 0),
                    "output": int(row.get("output_tokens") or 0),
                    "reasoning": int(row.get("reasoning_tokens") or 0),
                    "cached_input": int(row.get("cached_input_tokens") or 0),
                    "tool": int(row.get("tool_tokens") or 0),
                    "total": int(row.get("total_tokens") or 0),
                },
            }
        )
    thread_title = next((_aichat_title_candidate(row) for row in rows if _aichat_title_candidate(row)), thread_id)
    readable_title = next(
        (
            _aichat_snippet(item.get("content_text") or "", 120)
            for item in messages
            if item.get("role") == "user" and item.get("content_text") and not item.get("context_noise")
        ),
        "",
    )
    if readable_title and (_aichat_generic_title(thread_title) or _aichat_context_noise(thread_title)):
        thread_title = readable_title
    latest_at = max((str(row.get("event_at") or row.get("happened_at") or row.get("created_at") or "") for row in rows), default="")
    source_lane = next((str(row.get("source_lane_id") or "") for row in rows if row.get("source_lane_id")), "")
    source_provider = next((str(row.get("source_provider") or "") for row in rows if row.get("source_provider")), "")
    models = sorted({model_name for row in rows for model_name in _aichat_model_names(row.get("model"))})
    model = models[0] if models else ""
    payload = with_product_source_metadata(
        {
        "schema_version": "suite-aichat-thread-v1",
        "generated_at": datetime.now(UTC).isoformat(),
        "thread_id": thread_id,
        "title": thread_title,
        "latest_at": latest_at,
        "source_lane_id": source_lane,
        "source_provider": source_provider,
        "model": model,
        "models": models[:12],
        "model_count": len(models),
        "row_count": len(rows),
        "message_count": sum(1 for item in messages if item["row_type"] == "message"),
        "readable_message_count": sum(1 for item in messages if item["content_text"]),
        "messages": messages,
        "latency": {"total_ms": _elapsed_ms(started), "query_mode": query_mode, "row_count": len(rows), "source": "read_api.aichat_thread_payload"},
        },
        "assistant chat product thread detail",
        source_detail="raw message rows are read from aichats child detail for this drilldown",
    )
    payload["detail_source_label"] = CHILD_SOURCE_LABEL
    payload["detail_exception_reason"] = AICHAT_SOURCE_EXCEPTION
    return 200, payload


def observability_payload(params: dict[str, list[str]] | None = None) -> dict[str, Any]:
    started = time.perf_counter()
    params = params or {}
    limit = max(50, min(_int_param(params, "limit", 1000), 5000))
    detail = str((params.get("detail") or [""])[0]).lower() in {"1", "true", "yes", "full"}
    with db_connect() as conn:
        return {
            "schema_version": "suite-observability-v1",
            "source_label": "source: observability read model",
            "source_kind": "observability_read_model",
            "surface_kind": "runtime observability",
            "generated_at": datetime.now(UTC).isoformat(),
            "storage": active_storage_info(),
            "request_latency": _request_latency_summary(limit),
            "table_storage": _table_storage_summary(conn) if detail else {"deferred": True, "detail_endpoint": "/api/palimpsest/observability?detail=1"},
            "text_coverage": _palimpsest_inline_text_coverage(conn) if detail else {"deferred": True, "detail_endpoint": "/api/palimpsest/observability?detail=1"},
            "pg_statements": _pg_stat_statement_summary(conn) if detail else [],
            "source_lane_health": _latest_source_lane_observability(),
            "notes": [
                "read_only: this endpoint reads request logs, Postgres sizes, pg_stat_statements, palimpsest text coverage, and source-lane snapshots",
                "no product rows are written here",
            ],
            "latency": {"total_ms": _elapsed_ms(started), "detail": detail, "source": "read_api.observability_payload"},
        }


def cached_global_telemetry_ledger_payload(params: dict[str, list[str]]) -> dict[str, Any]:
    if _truthy_param(params, "detail"):
        return global_telemetry_ledger_payload(params)  # uncapped detail dumps are not cache-worthy
    return runtime_optional.redis_read_through_json(
        route="/api/telemetry/global-ledger",
        namespace="read_api.telemetry.global_ledger",
        version="suite-global-telemetry-ledger-v1",
        params=params,
        ttl_seconds=_redis_route_cache_ttl_seconds("GLOBAL_LEDGER", 10, maximum=30),
        source="mixed telemetry ledgers",
        source_label="source: mixed telemetry ledgers",
        freshness_token=lambda _params: _redis_freshness_token("global-ledger"),
        live_builder=global_telemetry_ledger_payload,
    )


def global_telemetry_ledger_payload(params: dict[str, list[str]] | None = None) -> dict[str, Any]:
    """Normalize existing telemetry into one read-only, explicitly partial ledger."""
    started = time.perf_counter()
    params = params or {}
    limit = max(20, min(_int_param(params, "limit", 200), 2000))
    detail = _truthy_param(params, "detail")
    events: list[dict[str, Any]] = []
    source_status: list[dict[str, Any]] = []
    with db_connect() as conn:
        annotation_events = _global_annotation_telemetry_events(conn, limit)
        aichat_events = _global_aichat_model_usage_events(conn, limit)
    request_events = _global_request_latency_events(limit)
    action_events = _global_action_history_events(limit)
    action_resource_events = _global_action_resource_sample_events(limit)
    process_events = _global_runtime_process_events()
    source_groups = [
        ("annotation_palimpsest_events", annotation_events, "cost, tokens, model, run/workflow, latency for annotation only"),
        ("aichat_model_usage_rows", aichat_events, "AI-chat model/token/cost-estimate rows where source captured them"),
        ("read_api_request_log", request_events, "endpoint latency from read-api log lines"),
        ("action_json_history", action_events, "action status, duration, command, and current CPU/RSS if process still exists"),
        ("action_resource_samples", action_resource_events, "per-action CPU/RSS samples recorded on start/status polling/end for future actions"),
        ("runtime_process_snapshot", process_events, "current service CPU/RSS snapshot"),
    ]
    for source, rows, capability in source_groups:
        source_status.append({
            "source": source,
            "events": len(rows),
            "capability": capability,
            "coverage": "partial" if rows else "empty",
        })
        events.extend(rows)
    events.sort(key=lambda item: str(item.get("event_time") or ""), reverse=True)
    summary = _global_telemetry_summary(events)
    returned_events = events if detail else events[:limit]
    # Durable materialization: persist this build's normalized events into the
    # Postgres ledger table (idempotent on event_id), then read dimension proof
    # back from the table itself -- not from what happens to be in memory. Same
    # materialize-on-read pattern the rest of Suite uses; write frequency is
    # bounded by the route's Redis TTL since only cache misses reach this code.
    try:
        from backend.sync import telemetry_ledger  # deferred: sync modules import read_api at module load

        ingest = telemetry_ledger.ingest_events(events)
        durable = telemetry_ledger.dimension_coverage()
    except Exception as exc:  # noqa: BLE001 - a broken ledger table must degrade to partial, never 500
        ingest = {"status": "error", "detail": str(exc)[:300]}
        durable = {
            "durable": False,
            "global_cost_by_feature_page_workflow_model_user": False,
            "global_latency_by_endpoint_workflow_model": False,
            "global_cpu_process_extent_by_action": False,
            "error": str(exc)[:300],
        }
    cost_ok = bool(durable.get("global_cost_by_feature_page_workflow_model_user"))
    latency_ok = bool(durable.get("global_latency_by_endpoint_workflow_model"))
    cpu_ok = bool(durable.get("global_cpu_process_extent_by_action"))
    ledger_full = cost_ok and latency_ok and cpu_ok
    coverage = {
        "status": "full" if ledger_full else "partial",
        "global_cost_by_feature_page_workflow_model_user": cost_ok,
        "global_latency_by_endpoint_workflow_model": latency_ok,
        "global_cpu_process_extent_by_action": cpu_ok,
        "durable_ledger": durable,
        "durable_ingest_last_run": ingest,
        "implemented_now": [
            "durable Postgres ledger table (suite_telemetry_ledger) fed idempotently from every source below",
            "annotation cost/latency/model/run events from Palimpsest father rows",
            "AI-chat model usage/cost estimates from typed rows joined back to Palimpsest labels",
            "read API endpoint latency from append-only request log",
            "action status/duration from action JSON files",
            "action CPU/RSS samples from action resource JSONL files",
            "current service process CPU/RSS snapshots from pid files",
        ],
        "missing_for_full_gate": {} if ledger_full else {
            "cost": "" if cost_ok else "Durable ledger has no cost event carrying all of feature/surface/workflow/model/actor yet.",
            "latency": "" if latency_ok else "Durable ledger is missing latency events from one of: api requests, annotation model calls, actions.",
            "cpu": "" if cpu_ok else "Durable ledger has no per-action CPU/RSS samples yet.",
        },
        "sql_truth": "Postgres/Palimpsest remains truth; the durable ledger is a Postgres table fed from existing SQL rows, local ledgers, and logs.",
        "clickhouse_truth": "ClickHouse is intentionally out of Suite entirely per operator decision; the durable ledger lives in Postgres.",
        "redis_truth": "Redis is not used for correctness here; cached views must fall back to SQL/Palimpsest.",
        "kafka_truth": "Kafka-compatible queue proof is action orchestration only, not a source-of-truth ledger.",
    }
    return {
        "schema_version": "suite-global-telemetry-ledger-v1",
        "generated_at": datetime.now(UTC).isoformat(),
        "source_label": "source: durable postgres telemetry ledger",
        "source_kind": "observability_durable_ledger" if ledger_full else "observability_partial_ledger",
        "source_contract": {
            "classification": "observability materialization (idempotent, event_id-keyed)",
            "father_table": "palimpsest",
            "mother_table": "suite_data_registry",
            "ledger_table": "suite_telemetry_ledger",
            "rule": "This endpoint normalizes existing telemetry and materializes it durably; missing dimensions are explicit, not silently filled.",
        },
        "coverage": coverage,
        "sources": source_status,
        "summary": {**summary, "returned_events": len(returned_events), "return_truncated": len(returned_events) < len(events)},
        "events": returned_events,
        "latency": {"total_ms": _elapsed_ms(started), "limit": limit, "detail": detail, "source": "read_api.global_telemetry_ledger_payload"},
    }


def _global_annotation_telemetry_events(conn: sqlite3.Connection, limit: int) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT palimpsest_id, kind, title, happened_at, feature_key, tool_key, source_system, metadata_json, events_json
        FROM palimpsest
        WHERE COALESCE(metadata_json,'') LIKE '%annotation_telemetry%'
        ORDER BY updated_at DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw in rows:
        row = dict(raw)
        event_rows = _json_payload(row.get("events_json"), [])
        if not isinstance(event_rows, list):
            event_rows = []
        meta = _json_payload(row.get("metadata_json"), {})
        telemetry = meta.get("annotation_telemetry") if isinstance(meta, dict) else {}
        latest = telemetry.get("latest") if isinstance(telemetry, dict) and isinstance(telemetry.get("latest"), dict) else {}
        candidates = [event for event in event_rows if isinstance(event, dict) and str(event.get("event_type") or "").startswith("llm.annotation.")]
        if not candidates and latest:
            candidates = [latest]
        for event in candidates:
            event_id = str(event.get("event_id") or f"{row.get('palimpsest_id')}:{event.get('occurred_at') or len(out)}")
            if event_id in seen:
                continue
            seen.add(event_id)
            cost = event.get("cost") if isinstance(event.get("cost"), dict) else {}
            latency = event.get("latency") if isinstance(event.get("latency"), dict) else {}
            model_stats = event.get("model_stats") if isinstance(event.get("model_stats"), dict) else {}
            workflow = event.get("workflow") if isinstance(event.get("workflow"), dict) else {}
            actor = event.get("actor") if isinstance(event.get("actor"), dict) else {}
            out.append(_global_telemetry_event(
                source_kind="annotation_palimpsest_event",
                event_id=event_id,
                event_time=str(event.get("occurred_at") or row.get("happened_at") or ""),
                palimpsest_id=str(row.get("palimpsest_id") or ""),
                feature_key=str(row.get("feature_key") or "annotation"),
                tool_key=str(row.get("tool_key") or "annotation"),
                source_system=str(row.get("source_system") or "palimpsest"),
                surface="annotation",
                workflow_id=str(workflow.get("workflow_id") or workflow.get("run_id") or event.get("run_id") or ""),
                run_id=str(workflow.get("run_id") or event.get("run_id") or ""),
                actor_id=str(actor.get("actor_id") or actor.get("id") or ""),
                model=str(cost.get("model") or model_stats.get("model") or ""),
                provider=str(cost.get("provider") or "openrouter"),
                status=str(event.get("status") or ""),
                cost_usd=_float_value(cost.get("usd")),
                input_tokens=int(cost.get("input_tokens") or 0),
                output_tokens=int(cost.get("output_tokens") or 0),
                total_tokens=int(cost.get("total_tokens") or 0),
                latency_ms=int(float(latency.get("total_ms") or 0)),
                model_latency_ms=int(float(latency.get("model_ms") or 0)),
            ))
    return out[:limit]


def _global_aichat_model_usage_events(conn: sqlite3.Connection, limit: int) -> list[dict[str, Any]]:
    try:
        rows = conn.execute(
            """
            SELECT c.aichat_id, c.palimpsest_id, c.source_lane_id, c.source_provider, c.event_at, c.happened_at,
                   c.model, c.input_tokens, c.output_tokens, c.reasoning_tokens, c.cached_input_tokens,
                   c.tool_tokens, c.total_tokens, c.estimated_cost_usd, c.cost_source, c.cost_confidence,
                   p.feature_key, p.tool_key, p.source_system
            FROM aichats c
            LEFT JOIN palimpsest p ON p.palimpsest_id = c.palimpsest_id
            WHERE c.row_type='model_usage'
            ORDER BY COALESCE(NULLIF(c.event_at,''), NULLIF(c.happened_at,''), c.updated_at) DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    except suite_db.db_errors():
        return []
    out = []
    for raw in rows:
        row = dict(raw)
        out.append(_global_telemetry_event(
            source_kind="aichat_model_usage",
            event_id=str(row.get("aichat_id") or ""),
            event_time=str(row.get("event_at") or row.get("happened_at") or ""),
            palimpsest_id=str(row.get("palimpsest_id") or ""),
            feature_key=str(row.get("feature_key") or "aichat"),
            tool_key=str(row.get("tool_key") or "aichat"),
            source_system=str(row.get("source_system") or "aichats"),
            source_lane_id=str(row.get("source_lane_id") or ""),
            provider=str(row.get("source_provider") or ""),
            model=str(row.get("model") or ""),
            status="recorded",
            cost_usd=_float_value(row.get("estimated_cost_usd")),
            input_tokens=int(row.get("input_tokens") or 0),
            output_tokens=int(row.get("output_tokens") or 0),
            total_tokens=int(row.get("total_tokens") or 0),
            metadata={"cost_source": row.get("cost_source"), "cost_confidence": row.get("cost_confidence")},
        ))
    return out


def _global_request_latency_events(limit: int) -> list[dict[str, Any]]:
    lines = _tail_text_lines(READ_API_LOG, limit)
    pattern = re.compile(r"^(?P<ts>\S+)\s+(?P<method>\S+)\s+(?P<path>\S+)\s+(?P<ms>\d+)ms\s+engine=(?P<engine>\S+)$")
    out = []
    for index, line in enumerate(lines):
        match = pattern.match(line.strip())
        if not match:
            continue
        raw_path = match.group("path")
        endpoint = urlparse(raw_path).path or raw_path
        out.append(_global_telemetry_event(
            source_kind="read_api_request_latency",
            event_id=f"read-api:{match.group('ts')}:{index}",
            event_time=match.group("ts"),
            feature_key="read_api",
            tool_key="suite",
            source_system="runtime/logs/read-api.log",
            endpoint=endpoint,
            surface=endpoint,
            status="ok",
            latency_ms=int(match.group("ms")),
            metadata={"method": match.group("method"), "path": raw_path, "engine": match.group("engine")},
        ))
    return out


def _global_action_history_events(limit: int) -> list[dict[str, Any]]:
    paths = sorted(
        (path for path in ACTIONS_DIR.glob("*.json") if not path.name.endswith(".progress.json")),
        key=lambda path: path.stat().st_mtime if path.exists() else 0,
        reverse=True,
    )[:limit]
    out = []
    for path in paths:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        created = _parse_datetime(payload.get("created_at"))
        updated = _parse_datetime(payload.get("updated_at"))
        duration_ms = int((updated - created).total_seconds() * 1000) if created and updated else 0
        pid = int(payload.get("pid") or 0)
        resource = _pid_resource_snapshot(pid) if pid and _pid_alive(pid) else {}
        resource_samples = _read_action_resource_samples(str(payload.get("action_id") or path.stem), limit=200)
        resource_summary = _action_resource_summary(resource_samples)
        progress_path = Path(str(payload.get("progress_path") or ""))
        progress = {}
        if progress_path.exists():
            try:
                parsed = json.loads(progress_path.read_text(encoding="utf-8"))
                if isinstance(parsed, dict):
                    progress = parsed
            except (OSError, json.JSONDecodeError):
                progress = {}
        action_type = str(payload.get("action_type") or "")
        out.append(_global_telemetry_event(
            source_kind="action_json_history",
            event_id=str(payload.get("action_id") or path.stem),
            event_time=str(payload.get("updated_at") or payload.get("created_at") or ""),
            feature_key=str((payload.get("metadata") or {}).get("feature_key") or action_type or "action"),
            tool_key=str((payload.get("metadata") or {}).get("tool_key") or action_type or "action"),
            source_system="runtime/actions",
            workflow_id=str(payload.get("action_id") or path.stem),
            action_id=str(payload.get("action_id") or path.stem),
            status=str(payload.get("result") or payload.get("status") or ""),
            latency_ms=duration_ms,
            cpu_percent=(resource_summary.get("cpu_percent") or {}).get("max") if resource_samples else resource.get("cpu_percent"),
            rss_bytes=(resource_summary.get("rss_bytes") or {}).get("max") if resource_samples else resource.get("rss_bytes"),
            metadata={
                "action_type": action_type,
                "pid": pid or None,
                "cwd": payload.get("cwd"),
                "progress_stage": progress.get("stage") or progress.get("step") or "",
                "progress_percent": progress.get("percent"),
                "resource_summary": resource_summary,
                "resource_scope": "sampled action process" if resource_samples else ("current process snapshot only" if resource else "not available historically"),
            },
        ))
    return out


def _global_runtime_process_events() -> list[dict[str, Any]]:
    rows = []
    now = datetime.now(UTC).isoformat()
    for proc in runtime_resource_status().get("processes", []):
        rows.append(_global_telemetry_event(
            source_kind="runtime_process_snapshot",
            event_id=f"process:{proc.get('service')}:{proc.get('pid')}:{now}",
            event_time=now,
            feature_key="runtime",
            tool_key=str(proc.get("service") or "service"),
            source_system="pid_files_ps",
            status="snapshot",
            cpu_percent=proc.get("cpu_percent"),
            rss_bytes=proc.get("rss_bytes"),
            metadata={"service": proc.get("service"), "pid": proc.get("pid"), "mem_percent": proc.get("mem_percent")},
        ))
    return rows


def _pid_resource_snapshot(pid: int) -> dict[str, Any]:
    try:
        raw = subprocess.check_output(["ps", "-o", "%cpu=,%mem=,rss=", "-p", str(pid)], text=True, timeout=0.5, stderr=subprocess.DEVNULL).strip()
        parts = raw.split()
        return {
            "cpu_percent": float(parts[0]) if len(parts) > 0 else None,
            "mem_percent": float(parts[1]) if len(parts) > 1 else None,
            "rss_bytes": int(parts[2]) * 1024 if len(parts) > 2 else None,
        }
    except (OSError, subprocess.SubprocessError, ValueError):
        return {}


def _pid_command_line(pid: int | None) -> str:
    if not pid:
        return ""
    try:
        return subprocess.check_output(["ps", "-p", str(int(pid)), "-o", "command="], text=True, timeout=0.5, stderr=subprocess.DEVNULL).strip()
    except (OSError, subprocess.SubprocessError, ValueError):
        return ""


def _pid_matches_action_command(pid: int | None, payload: dict[str, Any]) -> bool:
    command_line = _pid_command_line(pid)
    if not command_line:
        return False
    command = payload.get("command") if isinstance(payload.get("command"), list) else []
    expected_parts = [Path(str(part)).name for part in command[:3] if str(part or "").strip()]
    expected_parts = [part for part in expected_parts if part not in {"python", "python3", "env"}]
    if not expected_parts:
        return True
    return any(part and part in command_line for part in expected_parts)


def _path_mtime_utc(path_value: Any) -> datetime | None:
    text = str(path_value or "")
    if not text:
        return None
    path = Path(text)
    try:
        return datetime.fromtimestamp(path.stat().st_mtime, UTC)
    except OSError:
        return None


def _action_heartbeat_at(payload: dict[str, Any]) -> datetime | None:
    times = [
        _parse_datetime(payload.get("updated_at")),
        _path_mtime_utc(payload.get("progress_path")),
        _path_mtime_utc(payload.get("stdout")),
        _path_mtime_utc(payload.get("stderr")),
    ]
    return max((item for item in times if item), default=None)


def _stale_running_action_update(payload: dict[str, Any]) -> dict[str, Any]:
    if payload.get("status") != "running":
        return {}
    now = datetime.now(UTC)
    pid = int(payload.get("pid") or 0)
    pid_alive = _pid_alive(pid) if pid else False
    pid_matches = _pid_matches_action_command(pid, payload) if pid_alive else False
    heartbeat = _action_heartbeat_at(payload)
    created = _parse_datetime(payload.get("created_at"))
    heartbeat_age = int((now - heartbeat).total_seconds()) if heartbeat else None
    action_age = int((now - created).total_seconds()) if created else None
    def env_seconds(name: str, default: int) -> int:
        try:
            return max(1, int(os.environ.get(name, str(default)) or default))
        except (TypeError, ValueError):
            return default

    stale_after = env_seconds("SUITE_ACTION_STALE_HEARTBEAT_SECONDS", 1800)
    missing_pid_after = env_seconds("SUITE_ACTION_MISSING_PID_STALE_SECONDS", 300)
    mismatch_after = env_seconds("SUITE_ACTION_PID_MISMATCH_STALE_SECONDS", 300)
    stale = bool(heartbeat_age is None or heartbeat_age >= stale_after)
    if pid_alive and pid_matches:
        if stale:
            return {
                "stale_running": True,
                "auto_refresh": True,
                "stale_reason": "progress heartbeat is stale but the action process is still alive",
                "heartbeat_age_seconds": heartbeat_age,
                "pid_alive": True,
                "pid_matches_action_command": True,
            }
        return {}
    if not pid and (action_age is None or action_age < missing_pid_after):
        return {}
    if pid_alive and not pid_matches and (heartbeat_age is None or heartbeat_age < mismatch_after):
        return {
            "stale_running": True,
            "auto_refresh": True,
            "stale_reason": "pid is alive but does not match action command; waiting for heartbeat threshold",
            "heartbeat_age_seconds": heartbeat_age,
            "pid_alive": True,
            "pid_matches_action_command": False,
        }
    if not stale and pid_alive:
        return {}
    reason = "pid_missing" if not pid else ("pid_dead" if not pid_alive else "pid_mismatch")
    detail = f"stale running action marked blocked: {reason}; heartbeat_age_seconds={heartbeat_age}; pid={pid or ''}"
    return {
        "status": "finished",
        "result": "blocked",
        "result_detail": detail,
        "stale_running": True,
        "auto_refresh": False,
        "stale_reason": reason,
        "heartbeat_age_seconds": heartbeat_age,
        "pid_alive": pid_alive,
        "pid_matches_action_command": pid_matches,
        "updated_at": now.isoformat(),
        "progress": {
            "schema_version": "suite-action-progress-v1",
            "action_id": str(payload.get("action_id") or ""),
            "action_type": str(payload.get("action_type") or "action"),
            "stage": "stale/blocked",
            "phase": "stale/blocked",
            "status": "blocked",
            "percent": 100,
            "progress_pct": 100,
            "updated_at": now.isoformat(),
            "current_item": reason,
            "failures": {"count": 1, "summary": detail},
        },
    }


def _action_resource_sample_path(action_id: str) -> Path:
    safe = re.sub(r"[^A-Za-z0-9_.:-]+", "_", str(action_id or "unknown"))[:160]
    return ACTIONS_DIR / f"{safe}.resource.jsonl"


def _read_action_resource_samples(action_id: str, *, limit: int = 200) -> list[dict[str, Any]]:
    path = _action_resource_sample_path(action_id)
    rows: list[dict[str, Any]] = []
    if not path.exists():
        return rows
    for line in _tail_text_lines(path, max(1, limit)):
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


def _last_action_resource_sample(action_id: str) -> dict[str, Any]:
    rows = _read_action_resource_samples(action_id, limit=1)
    return rows[-1] if rows else {}


def _action_resource_sampling_enabled(payload: dict[str, Any], action_id: str) -> bool:
    return bool(payload.get("resource_samples_path"))


def _append_action_resource_sample(
    *,
    action_id: str,
    action_type: str,
    pid: int | None,
    phase: str,
    status: str,
    force: bool = False,
) -> dict[str, Any]:
    if not action_id:
        return {}
    pid_int = int(pid or 0)
    alive = _pid_alive(pid_int) if pid_int else False
    last = _last_action_resource_sample(action_id)
    now = datetime.now(UTC)
    if not force and last:
        last_phase = str(last.get("phase") or "")
        last_time = _parse_datetime(last.get("sampled_at"))
        if phase == "end" and last_phase == "end":
            return last
        if last_time and (now - last_time).total_seconds() < ACTION_RESOURCE_SAMPLE_MIN_SECONDS:
            return last
    resource = _pid_resource_snapshot(pid_int) if alive else {}
    row = {
        "schema_version": ACTION_RESOURCE_SAMPLE_SCHEMA_VERSION,
        "action_id": action_id,
        "action_type": action_type,
        "pid": pid_int or None,
        "phase": phase,
        "status": status,
        "sampled_at": now.isoformat(),
        "alive": alive,
        "cpu_percent": resource.get("cpu_percent"),
        "mem_percent": resource.get("mem_percent"),
        "rss_bytes": resource.get("rss_bytes"),
        "resource_scope": "action process snapshot; sampled on action start/status polling/end, not a continuous daemon",
    }
    path = _action_resource_sample_path(action_id)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    except OSError:
        return row
    return row


def _action_resource_summary(samples: list[dict[str, Any]]) -> dict[str, Any]:
    if not samples:
        return {
            "sample_count": 0,
            "coverage": "none",
            "note": "No action process resource samples recorded for this action.",
        }
    cpu_values = [float(row.get("cpu_percent")) for row in samples if row.get("cpu_percent") is not None]
    rss_values = [int(row.get("rss_bytes")) for row in samples if row.get("rss_bytes") is not None]
    return {
        "schema_version": ACTION_RESOURCE_SAMPLE_SCHEMA_VERSION,
        "sample_count": len(samples),
        "coverage": "sampled",
        "first_sampled_at": str(samples[0].get("sampled_at") or ""),
        "last_sampled_at": str(samples[-1].get("sampled_at") or ""),
        "phases": sorted({str(row.get("phase") or "") for row in samples if row.get("phase")}),
        "cpu_percent": {
            "avg": round(sum(cpu_values) / len(cpu_values), 2) if cpu_values else None,
            "max": round(max(cpu_values), 2) if cpu_values else None,
        },
        "rss_bytes": {
            "max": max(rss_values) if rss_values else None,
            "latest": rss_values[-1] if rss_values else None,
        },
        "note": "Poll-based action process samples; this is not full historical CPU extent for old actions.",
    }


def _global_action_resource_sample_events(limit: int) -> list[dict[str, Any]]:
    paths = sorted(
        ACTIONS_DIR.glob("*.resource.jsonl"),
        key=lambda path: path.stat().st_mtime if path.exists() else 0,
        reverse=True,
    )
    out: list[dict[str, Any]] = []
    for path in paths:
        action_id = path.name.replace(".resource.jsonl", "")
        action_file = ACTIONS_DIR / f"{action_id}.json"
        try:
            action_payload = json.loads(action_file.read_text(encoding="utf-8")) if action_file.exists() else {}
        except (OSError, json.JSONDecodeError):
            action_payload = {}
        if not _action_resource_sampling_enabled(action_payload if isinstance(action_payload, dict) else {}, action_id):
            continue
        for row in reversed(_read_action_resource_samples(action_id, limit=limit)):
            out.append(_global_telemetry_event(
                source_kind="action_resource_sample",
                event_id=f"{row.get('action_id')}:{row.get('sampled_at')}:{row.get('phase')}",
                event_time=str(row.get("sampled_at") or ""),
                feature_key="action_resource",
                tool_key=str(row.get("action_type") or "action"),
                source_system="runtime/actions/*.resource.jsonl",
                workflow_id=str(row.get("action_id") or ""),
                action_id=str(row.get("action_id") or ""),
                status=str(row.get("status") or ""),
                cpu_percent=row.get("cpu_percent"),
                rss_bytes=row.get("rss_bytes"),
                metadata={
                    "action_type": row.get("action_type"),
                    "phase": row.get("phase"),
                    "pid": row.get("pid"),
                    "alive": row.get("alive"),
                    "resource_scope": row.get("resource_scope"),
                },
            ))
            if len(out) >= limit:
                return out
    return out


def _global_telemetry_event(**kwargs: Any) -> dict[str, Any]:
    fields = {
        "source_kind": "",
        "event_id": "",
        "event_time": "",
        "palimpsest_id": "",
        "feature_key": "",
        "tool_key": "",
        "source_system": "",
        "source_lane_id": "",
        "surface": "",
        "endpoint": "",
        "workflow_id": "",
        "run_id": "",
        "action_id": "",
        "actor_id": "",
        "model": "",
        "provider": "",
        "status": "",
        "cost_usd": 0.0,
        "input_tokens": 0,
        "output_tokens": 0,
        "total_tokens": 0,
        "latency_ms": 0,
        "model_latency_ms": 0,
        "cpu_percent": None,
        "rss_bytes": None,
        "metadata": {},
    }
    fields.update(kwargs)
    fields["cost_usd"] = round(_float_value(fields.get("cost_usd")), 10)
    for key in ("input_tokens", "output_tokens", "total_tokens", "latency_ms", "model_latency_ms"):
        try:
            fields[key] = int(fields.get(key) or 0)
        except (TypeError, ValueError):
            fields[key] = 0
    return fields


def _global_telemetry_summary(events: list[dict[str, Any]]) -> dict[str, Any]:
    costs = [float(item.get("cost_usd") or 0.0) for item in events]
    latencies = [int(item.get("latency_ms") or 0) for item in events if int(item.get("latency_ms") or 0) > 0]
    by_source = Counter(str(item.get("source_kind") or "") for item in events)
    by_model = Counter(str(item.get("model") or "") for item in events if item.get("model"))
    by_endpoint = Counter(str(item.get("endpoint") or "") for item in events if item.get("endpoint"))
    by_feature = Counter(str(item.get("feature_key") or "") for item in events if item.get("feature_key"))
    by_action = Counter(str((item.get("metadata") or {}).get("action_type") or "") for item in events if (item.get("metadata") or {}).get("action_type"))
    return {
        "event_count": len(events),
        "total_cost_usd": round(sum(costs), 8),
        "total_tokens": sum(int(item.get("total_tokens") or 0) for item in events),
        "costed_events": sum(1 for value in costs if value > 0),
        "latency_events": len(latencies),
        "latency_ms": {
            "avg": round(sum(latencies) / len(latencies), 2) if latencies else 0,
            "p50": _percentile(latencies, 50) if latencies else 0,
            "p95": _percentile(latencies, 95) if latencies else 0,
            "max": max(latencies) if latencies else 0,
        },
        "cpu_snapshot_events": sum(1 for item in events if item.get("cpu_percent") is not None),
        "rss_snapshot_events": sum(1 for item in events if item.get("rss_bytes") is not None),
        "by_source": dict(by_source.most_common()),
        "by_feature": dict(by_feature.most_common(20)),
        "by_model": dict(by_model.most_common(20)),
        "by_endpoint": dict(by_endpoint.most_common(20)),
        "by_action_type": dict(by_action.most_common(20)),
    }


def _latest_source_lane_observability() -> dict[str, Any]:
    path = ROOT / "runtime" / "observability" / "source_lanes.jsonl"
    for line in reversed(_tail_text_lines(path, 20)):
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        data = row.get("data")
        if isinstance(data, dict):
            return {
                "available": True,
                "path": _relative(path),
                "generated_at": str(row.get("generated_at") or ""),
                "lanes": data.get("lanes") or [],
            }
    return {"available": False, "path": _relative(path), "generated_at": "", "lanes": []}


def _request_latency_summary(limit: int) -> dict[str, Any]:
    lines = _tail_text_lines(READ_API_LOG, limit)
    pattern = re.compile(r"^(?P<ts>\S+)\s+(?P<method>\S+)\s+(?P<path>\S+)\s+(?P<ms>\d+)ms\s+engine=(?P<engine>\S+)$")
    buckets: dict[str, dict[str, Any]] = {}
    latest_at = ""
    for line in lines:
        match = pattern.match(line.strip())
        if not match:
            continue
        endpoint = urlparse(match.group("path")).path or match.group("path")
        ms = int(match.group("ms"))
        latest_at = max(latest_at, match.group("ts"))
        bucket = buckets.setdefault(
            endpoint,
            {"endpoint": endpoint, "count": 0, "total_ms": 0, "max_ms": 0, "last_ms": 0, "last_at": "", "engine": match.group("engine"), "samples": []},
        )
        bucket["count"] += 1
        bucket["total_ms"] += ms
        bucket["max_ms"] = max(int(bucket["max_ms"]), ms)
        bucket["last_ms"] = ms
        bucket["last_at"] = match.group("ts")
        bucket["engine"] = match.group("engine")
        bucket["samples"].append(ms)
    endpoints = []
    for bucket in buckets.values():
        samples = [int(value) for value in bucket.pop("samples")]
        endpoints.append(
            {
                **bucket,
                "avg_ms": round(int(bucket["total_ms"]) / max(int(bucket["count"]), 1), 1),
                "p50_ms": _percentile(samples, 50),
                "p95_ms": _percentile(samples, 95),
            }
        )
    endpoints.sort(key=lambda item: (int(item["p95_ms"]), int(item["count"])), reverse=True)
    return {
        "log_path": _relative(READ_API_LOG),
        "sample_lines": len(lines),
        "latest_at": latest_at,
        "endpoints": endpoints,
    }


def _tail_text_lines(path: Path, limit: int) -> list[str]:
    if not path.exists():
        return []
    try:
        with path.open("rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            handle.seek(max(size - 512_000, 0))
            data = handle.read().decode("utf-8", errors="ignore")
    except OSError:
        return []
    return [line for line in data.splitlines() if line.strip()][-limit:]


def _percentile(values: list[int], percentile: int) -> int:
    if not values:
        return 0
    ordered = sorted(values)
    index = round((len(ordered) - 1) * percentile / 100)
    return int(ordered[index])


def _table_storage_summary(conn: sqlite3.Connection) -> dict[str, Any]:
    approved_tables = ["palimpsest", *CHILD_TABLE_NAMES]
    size_by_table: dict[str, int] = {}
    try:
        if suite_db.is_postgres():
            for row in conn.execute(
                "SELECT tablename AS name, pg_total_relation_size(quote_ident(tablename)) AS bytes "
                "FROM pg_tables WHERE schemaname='public'"
            ):
                size_by_table[str(row["name"])] = int(row["bytes"] or 0)
        else:
            for row in conn.execute("SELECT name, SUM(pgsize) AS bytes FROM dbstat GROUP BY name"):
                size_by_table[str(row["name"])] = int(row["bytes"] or 0)
    except suite_db.db_errors():
        size_by_table = {}
    tables = []
    for table in approved_tables:
        try:
            rows = int(conn.execute(f"SELECT COUNT(*) FROM {_quote_identifier(table)}").fetchone()[0] or 0)
        except suite_db.db_errors():
            rows = 0
        tables.append({"table": table, "rows": rows, "bytes": size_by_table.get(table, 0)})
    tables.sort(key=lambda item: int(item["bytes"]), reverse=True)
    return {"total_bytes": sum(int(item["bytes"]) for item in tables), "tables": tables}


def _palimpsest_inline_text_coverage(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    try:
        rows = conn.execute(
            """
            SELECT kind,
                   COUNT(*) AS rows,
                   SUM(CASE WHEN COALESCE(full_text, '') <> '' THEN 1 ELSE 0 END) AS full_text_rows,
                   SUM(CASE WHEN COALESCE(thread_text, '') <> '' THEN 1 ELSE 0 END) AS thread_text_rows,
                   SUM(COALESCE(full_text_chars, 0)) AS text_chars
            FROM palimpsest
            WHERE status = 'active'
            GROUP BY kind
            ORDER BY rows DESC
            """
        ).fetchall()
    except suite_db.db_errors():
        return []
    return [
        {
            "kind": row["kind"],
            "rows": int(row["rows"] or 0),
            "full_text_rows": int(row["full_text_rows"] or 0),
            "thread_text_rows": int(row["thread_text_rows"] or 0),
            "text_chars": int(row["text_chars"] or 0),
        }
        for row in rows
    ]


def _pg_stat_statement_summary(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    if not suite_db.is_postgres():
        return []
    try:
        rows = conn.execute(
            """
            SELECT calls, total_exec_time, mean_exec_time, rows,
                   left(regexp_replace(query, '\\s+', ' ', 'g'), 280) AS query
            FROM pg_stat_statements
            ORDER BY total_exec_time DESC
            LIMIT 15
            """
        ).fetchall()
    except suite_db.db_errors():
        return []
    return [
        {
            "calls": int(row["calls"] or 0),
            "total_ms": round(float(row["total_exec_time"] or 0), 1),
            "mean_ms": round(float(row["mean_exec_time"] or 0), 1),
            "rows": int(row["rows"] or 0),
            "query": str(row["query"] or ""),
        }
        for row in rows
    ]


def service_uptime_rows() -> list[dict[str, Any]]:
    window = uptime_window_payload()
    rows = []
    for service in _service_definitions():
        name = service["service"]
        port = service["port"]
        pid = _service_pid(str(service.get("pid_service") or name)) if service.get("pid_service") else None
        port_listening = _port_listening(port, str(service.get("host") or "127.0.0.1")) if port else False
        alive = _pid_alive(pid) if service.get("managed") else port_listening
        listening = port_listening if port else alive
        uptime_seconds = _pid_uptime_seconds(pid) if alive and pid else None
        uptime_source = "pid" if pid else "port_probe"
        uptime_label = _format_duration(uptime_seconds) if uptime_seconds is not None else ("live port probe" if alive else "down")
        rows.append(
            {
                "service": name,
                "port": port,
                "host": service.get("host") or "127.0.0.1",
                "pid": pid,
                "alive": alive,
                "listening": listening,
                "uptime_seconds": uptime_seconds,
                "uptime": uptime_label,
                "uptime_source": uptime_source,
                "url": service.get("url") or "",
                "seven_day_uptime_percent": window.get("services", {}).get(name, {}).get("uptime_percent", 0.0),
                "seven_day_samples": window.get("services", {}).get(name, {}).get("samples", 0),
            }
        )
    return rows


def record_uptime_sample() -> None:
    now = datetime.now(UTC).isoformat()
    cutoff = (datetime.now(UTC).timestamp() - UPTIME_RETENTION_DAYS * 86400)
    try:
        with DB_WRITE_LOCK:
            conn = suite_db.connect_postgres() if suite_db.is_postgres() else sqlite3.connect(database_path(), timeout=30, factory=ClosingConnection)
            with conn:
                conn.execute("PRAGMA busy_timeout = 30000")
                _create_schema(conn, include_canonical=not suite_db.is_postgres())
                for row in _service_probe_rows():
                    conn.execute(
                        """
                        INSERT INTO uptime_samples(sampled_at,service,port,pid,alive,listening,uptime_seconds)
                        VALUES(:sampled_at,:service,:port,:pid,:alive,:listening,:uptime_seconds)
                        """,
                        {"sampled_at": now, **row},
                    )
                cutoff_iso = datetime.fromtimestamp(cutoff, UTC).isoformat()
                conn.execute("DELETE FROM uptime_samples WHERE sampled_at < ?", (cutoff_iso,))
    except suite_db.db_errors():
        return


def uptime_window_payload() -> dict[str, Any]:
    try:
        conn = suite_db.connect_postgres() if suite_db.is_postgres() else sqlite3.connect(database_path(), factory=ClosingConnection)
        with conn:
            _create_schema(conn, include_canonical=not suite_db.is_postgres())
            cutoff_iso = datetime.fromtimestamp(datetime.now(UTC).timestamp() - UPTIME_RETENTION_DAYS * 86400, UTC).isoformat()
            rows = list(
                conn.execute(
                    """
                    SELECT service,
                           COUNT(*) AS samples,
                           SUM(CASE WHEN alive = 1 AND listening = 1 THEN 1 ELSE 0 END) AS up_samples,
                           MIN(sampled_at) AS first_sampled_at,
                           MAX(sampled_at) AS last_sampled_at
                    FROM uptime_samples
                    WHERE sampled_at >= ?
                    GROUP BY service
                    """,
                    (cutoff_iso,),
                )
            )
    except suite_db.db_errors():
        rows = []
    services = {}
    for row in rows:
        samples = int(row[1] or 0)
        up_samples = int(row[2] or 0)
        services[str(row[0])] = {
            "samples": samples,
            "up_samples": up_samples,
            "uptime_percent": round((up_samples / samples * 100), 2) if samples else 0.0,
            "first_sampled_at": row[3],
            "last_sampled_at": row[4],
        }
    return {"retention_days": UPTIME_RETENTION_DAYS, "poll_seconds": UPTIME_POLL_SECONDS, "services": services}


def _service_probe_rows() -> list[dict[str, Any]]:
    rows = []
    for service in _service_definitions():
        name = service["service"]
        port = service["port"]
        pid = _service_pid(str(service.get("pid_service") or name)) if service.get("pid_service") else None
        port_listening = _port_listening(port, str(service.get("host") or "127.0.0.1")) if port else False
        alive = _pid_alive(pid) if service.get("managed") else port_listening
        listening = port_listening if port else alive
        rows.append(
            {
                "service": name,
                "port": port,
                "pid": pid,
                "alive": 1 if alive else 0,
                "listening": 1 if listening else 0,
                "uptime_seconds": _pid_uptime_seconds(pid) if alive and pid else 0,
            }
        )
    return rows


def start_uptime_poller() -> None:
    def run() -> None:
        while True:
            record_uptime_sample()
            time.sleep(UPTIME_POLL_SECONDS)

    thread = threading.Thread(target=run, name="suite-uptime-poller", daemon=True)
    thread.start()


def status_page_html() -> str:
    payload = lanes_payload()
    code = code_lines_payload()
    data = data_lines_payload()
    data_model = data_model_payload()
    global_code = code.get("global", {})
    global_data = data.get("totals", {})
    refreshed_at = datetime.now(UTC).astimezone().strftime("%d %b %Y, %I:%M %p %Z")
    root_order = [str(root.get("root_key") or "") for root in payload.get("roots", [])]
    root_labels: dict[str, str] = {}
    grouped: dict[str, list[dict[str, Any]]] = {}
    for root in payload.get("roots", []):
        root_key = str(root.get("root_key") or "")
        if not root_key:
            continue
        root_labels[root_key] = str(root.get("label") or root_key)
        grouped[root_key] = list(root.get("lanes") or [])

    service_rows = []
    for service in service_uptime_rows():
        seconds = int(service["uptime_seconds"] or 0)
        width = min(100, max(4, int(seconds / 86400 * 100))) if service["alive"] else 4
        state = "up" if service["alive"] and service["listening"] else "down"
        service_rows.append(
            "<tr>"
            f"<td>{html.escape(service['service'])}</td>"
            f"<td>{service['port']}</td>"
            f"<td>{html.escape(str(service['pid'] or '-'))}</td>"
            f"<td><span class='pill {state}'>{state}</span></td>"
            f"<td><div class='bar'><span style='width:{width}%'></span></div></td>"
            f"<td>{html.escape(service['uptime'])}</td>"
            f"<td>{service.get('seven_day_uptime_percent', 0):.1f}%</td>"
            "</tr>"
        )

    _tables = list(data_model.get("tables", []))
    # spine first, then satellites by row count desc — clean, not the raw dump order
    _tables.sort(key=lambda t: (str(t.get("name")) != "palimpsest", -int(t.get("row_count") or 0)))
    _max_rows = max((int(t.get("row_count") or 0) for t in _tables), default=0) or 1
    data_table_rows = []
    for table in _tables:
        join_text = str(table.get("joins_to") or "parent")
        rows_n = int(table.get("row_count") or 0)
        table_name = str(table.get("name") or "")
        size_bytes = int(table.get("size_bytes") or 0)
        is_spine = table_name == "palimpsest"
        bar_w = max(2, int(rows_n / _max_rows * 100))
        bar_color = "#60a5fa" if is_spine else "#22c55e"
        href = f"/data?table={html.escape(table_name)}"
        data_table_rows.append(
            "<tr>"
            f"<td><a href='{href}'><b>{html.escape(table_name)}</b></a></td>"
            f"<td class='muted'>{html.escape(str(table.get('role') or ''))}</td>"
            f"<td style='text-align:right'>{rows_n:,}</td>"
            f"<td style='text-align:right' class='muted'>{html.escape(_human_size(size_bytes))}</td>"
            f"<td style='width:32%'><div class='bar'><span style='width:{bar_w}%;background:{bar_color}'></span></div></td>"
            f"<td class='muted'>{html.escape(join_text)}</td>"
            "</tr>"
        )
    tool_rows = []
    for tool in data.get("tools", []):
        tool_rows.append(
            "<tr>"
            f"<td>{html.escape(str(tool.get('tool_key') or ''))}</td>"
            f"<td>{int(tool.get('data_lines') or 0):,}</td>"
            f"<td>{int(tool.get('fact_lines') or 0):,}</td>"
            f"<td>{html.escape(', '.join(str(item) for item in tool.get('feature_keys', []) if item))}</td>"
            "</tr>"
        )
    contract = dict(data_model.get("type_source_contract") or {})
    contract_rows = [
        ("Spine", contract.get("spine_rule", "")),
        ("Type field", contract.get("type_field", "")),
        ("Source ids", ", ".join(str(item) for item in contract.get("source_identity_fields", []) if item)),
        ("Metadata lanes", ", ".join(str(item) for item in contract.get("metadata_lanes", []) if item)),
        ("ID depth", " | ".join(str(item) for item in contract.get("id_depth", []) if item)),
        ("Rule", contract.get("rule", "")),
    ]
    contract_html = "".join(
        "<tr>"
        f"<td><b>{html.escape(label)}</b></td>"
        f"<td class='muted'>{html.escape(str(value))}</td>"
        "</tr>"
        for label, value in contract_rows
        if str(value or "").strip()
    )

    def display_label(root_key: str, label: str) -> str:
        root_label = root_labels.get(root_key, "")
        if root_label and label.startswith(f"{root_label} "):
            return label[len(root_label) + 1 :]
        return label

    def table_for_root(root_key: str) -> str:
        rows = []
        lane_metrics = code.get("lanes_by_product", {}).get(root_key, {})
        data_metrics = data.get("lanes_by_root", {}).get(root_key, {})
        for item in grouped.get(root_key, []):
            next_step = item.get("blocker") or item.get("make_running_action") or ""
            sources = item.get("materialized_files") or []
            source_html = "<br>".join(html.escape(str(source)) for source in sources) or "-"
            running = "yes" if item.get("running") else "no"
            lane_key = str(item.get("lane_key") or "")
            metric = lane_metrics.get(lane_key, {})
            data_metric = data_metrics.get(lane_key, {})
            label = display_label(root_key, str(item.get("label") or item.get("lane_key") or ""))
            rows.append(
                "<tr>"
                f"<td>{html.escape(label)}</td>"
                f"<td><span class='pill {html.escape(str(item.get('state') or 'hold'))}'>{html.escape(str(item.get('state') or 'hold'))}</span></td>"
                f"<td>{running}</td>"
                f"<td>{int(metric.get('total') or 0):,}</td>"
                f"<td>{int(metric.get('frontend') or 0):,}</td>"
                f"<td>{int(data_metric.get('data_lines') or 0):,}</td>"
                f"<td>{html.escape(str(item.get('exposure_state') or ''))}</td>"
                f"<td>{html.escape(str(next_step))}</td>"
                f"<td class='sources'>{source_html}</td>"
                "</tr>"
            )
        counts = payload.get("lane_summary", {}).get(root_key, {})
        summary = (
            f"{counts.get('live', 0)} live / "
            f"{counts.get('partial', 0)} partial / "
            f"{counts.get('hold', 0)} hold"
        )
        label = root_labels.get(root_key, root_key.replace("_", " ").title())
        summary_label = html.escape(label)
        if root_key == "switchboard":
            summary_label = f"<a href='/switchboard'>{summary_label}</a>"
        return (
            "<details open>"
            f"<summary><span>{summary_label}</span><span class='muted'>{html.escape(summary)}</span></summary>"
            "<table>"
            "<thead><tr><th>Tool / Feature</th><th>State</th><th>Running</th><th>Code Lines</th><th>UI Lines</th><th>Data Lines Fed</th><th>Exposure</th><th>Gate / Rating / Maintenance Action</th><th>Data Sources</th></tr></thead>"
            f"<tbody>{''.join(rows)}</tbody>"
            "</table>"
            "</details>"
        )

    root_tables = "".join(table_for_root(root_key) for root_key in root_order if grouped.get(root_key))
    services_up = sum(1 for row in service_rows if "pill up" in row)
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Suite Status</title>
  <style>
    :root {{ color-scheme: dark; font-family: ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; background:#0b0d12; color:#e5e7eb; }}
    body {{ margin:0; padding:24px; }}
    main {{ max-width:1180px; margin:0 auto; }}
    h1 {{ margin:0 0 8px; }}
    .muted {{ color:#9aa4b2; }}
    details {{ border:1px solid #273142; border-radius:8px; background:#111827; margin:14px 0; overflow:hidden; }}
    summary {{ cursor:pointer; display:flex; justify-content:space-between; gap:16px; padding:14px 16px; font-weight:700; }}
    table {{ width:100%; border-collapse:collapse; }}
    th,td {{ text-align:left; border-top:1px solid #273142; padding:9px 8px; vertical-align:top; }}
    th {{ color:#9aa4b2; font-size:12px; text-transform:uppercase; letter-spacing:.04em; }}
    .pill {{ display:inline-block; border-radius:999px; padding:2px 9px; font-size:12px; border:1px solid #4b5563; }}
    .pill.live {{ color:#22c55e; background:#22c55e22; border-color:#22c55e66; }}
    .pill.partial {{ color:#eab308; background:#eab30822; border-color:#eab30866; }}
    .pill.hold {{ color:#f87171; background:#f8717122; border-color:#f8717166; }}
    .pill.up {{ color:#22c55e; background:#22c55e22; border-color:#22c55e66; }}
    .pill.down {{ color:#eab308; background:#eab30822; border-color:#eab30866; }}
    .bar {{ width:100%; height:12px; border-radius:999px; background:#1f2937; overflow:hidden; }}
    .bar span {{ display:block; height:100%; background:#22c55e; }}
    .metrics {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(150px,1fr)); gap:10px; margin:16px 0; }}
    .metric {{ border:1px solid #273142; background:#111827; border-radius:8px; padding:12px; }}
    .metric b {{ display:block; font-size:24px; }}
    .metric span {{ color:#9aa4b2; font-size:12px; }}
    .toolbar {{ display:flex; align-items:center; gap:12px; margin:12px 0 18px; }}
    button {{ border:1px solid #3b82f6; background:#1d4ed8; color:#eff6ff; border-radius:6px; padding:7px 11px; font-weight:700; cursor:pointer; }}
    button:hover {{ background:#2563eb; }}
    .deps {{ min-width:170px; }}
    .dep {{ display:inline-block; margin:0 4px 4px 0; border-radius:999px; padding:2px 8px; font-size:12px; border:1px solid #334155; background:#0f172a; color:#cbd5e1; white-space:nowrap; }}
    .dep.out {{ border-color:#22c55e66; color:#bbf7d0; }}
    .dep.in {{ border-color:#60a5fa66; color:#bfdbfe; }}
    .sources {{ color:#cbd5e1; font-size:12px; line-height:1.45; }}
    a {{ color:#93c5fd; }}
  </style>
</head>
<body>
<main>
  <h1>📊 Suite Data</h1>
  <p class="muted">One local Palimpsest spine plus its satellites. Data flows in as tools run; the spine is materialization-only — never hand-edited by human or agent.</p>
  <div class="toolbar">
    <button type="button" onclick="window.location.reload()">Refresh</button>
    <span class="muted">Loaded {html.escape(refreshed_at)}</span>
  </div>
  <div class="metrics">
    <div class="metric"><b>{int(global_data.get('data_lines') or 0):,}</b><span>Palimpsest rows (spine)</span></div>
    <div class="metric"><b>{len(data_table_rows)}</b><span>data tables</span></div>
    <div class="metric"><b>{services_up}/{len(service_rows)}</b><span>services up</span></div>
    <div class="metric"><b>{int(global_code.get('code_lines') or global_code.get('total') or 0):,}</b><span>active code lines</span></div>
  </div>
  <h2>Your data</h2>
  <p class="muted">The spine (<code>palimpsest</code>) and every satellite joined to it by <code>palimpsest_id</code>, sorted by size.</p>
  <details open>
    <summary><span>Type / source / id contract</span><span class="muted">debug guardrail</span></summary>
    <table>
      <tbody>{contract_html}</tbody>
    </table>
  </details>
  <table>
    <thead><tr><th>Table</th><th>Holds</th><th style="text-align:right">Rows</th><th style="text-align:right">Size</th><th>Share</th><th>Joins to</th></tr></thead>
    <tbody>{''.join(data_table_rows)}</tbody>
  </table>
  <h2>Services</h2>
  <table>
    <thead><tr><th>Service</th><th>Port</th><th>PID</th><th>Status</th><th>24h</th><th>Uptime</th><th>7d</th></tr></thead>
    <tbody>{''.join(service_rows)}</tbody>
  </table>
  <details>
    <summary><span>Engineering &amp; maintenance</span><span class="muted">code lines · tool gates · control rows</span></summary>
    <div style="padding:4px 16px 16px">
      <div class="metrics">
        <div class="metric"><b>{int(global_code.get('backend_lines') or 0):,}</b><span>backend lines</span></div>
        <div class="metric"><b>{int(global_code.get('ui_lines') or 0):,}</b><span>UI lines</span></div>
        <div class="metric"><b>{int(global_code.get('test_lines') or 0):,}</b><span>test lines</span></div>
      </div>
      <h3>Tools / gates / maintenance</h3>
      <table>
        <thead><tr><th>Tool</th><th>Parent rows fed</th><th>Fact lines</th><th>Feature keys</th></tr></thead>
        <tbody>{''.join(tool_rows)}</tbody>
      </table>
      <h3>Tool control rows</h3>
      {root_tables}
    </div>
  </details>
  <p class="muted">API: <a href="/api/health">health</a> · <a href="/api/status">status JSON</a> · <a href="/api/lanes">lanes</a> · <a href="/api/switchboard/task-ledger">Task Ledger</a> · <a href="/data">Data browser</a></p>
</main>
</body>
</html>"""


SWITCHBOARD_VIEWER_HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Switchboard</title>
<style>
  :root{
    color-scheme:dark;
    --bg:#0b0d12; --panel:#111827; --panel2:#0f172a; --line:#273142;
    --text:#e5e7eb; --muted:#9aa4b2; --dim:#cbd5e1;
    --green:#22c55e; --yellow:#eab308; --blue:#93c5fd;
    --sky:#38bdf8; --violet:#a78bfa; --amber:#fbbf24; --pink:#f472b6;
    font-family:ui-sans-serif,system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;
    background:var(--bg); color:var(--text);
  }
  *{box-sizing:border-box;}
  body{margin:0; padding:0;}
  a{color:var(--blue); text-decoration:none;}
  a:hover{text-decoration:underline;}
  main{max-width:1180px; margin:0 auto; padding:22px 24px 60px;}
  header.bar{display:flex; align-items:center; justify-content:space-between; gap:16px; margin-bottom:6px;}
  header.bar h1{font-size:26px; margin:0; display:flex; align-items:center; gap:10px;}
  header.bar h1 a{color:inherit;}
  .crumb{color:var(--muted); font-size:13px; margin:2px 0 18px;}
  .crumb a{color:var(--muted);}
  .row{display:flex; align-items:center; gap:8px; flex-wrap:wrap;}
  button{font:inherit; cursor:pointer;}
  .btn{border:1px solid var(--line); background:var(--panel); color:var(--text);
       border-radius:8px; padding:7px 12px; font-size:13px; transition:border-color .12s,background .12s;}
  .btn:hover{border-color:#3b4860; background:#162033;}
  .btn.primary{background:rgba(34,197,94,.14); border-color:#15803d; color:#86efac; font-weight:600;}
  .btn.primary:hover{background:rgba(34,197,94,.22);}
  .btn.ghost{background:transparent;}
  .btn.sm{padding:4px 9px; font-size:12px;}
  .pill{display:inline-block; padding:1px 9px; border-radius:999px; font-size:11px; font-weight:600; vertical-align:middle;}
  .pill.green{background:rgba(34,197,94,.13); color:var(--green); border:1px solid rgba(34,197,94,.4);}
  .pill.yellow{background:rgba(234,179,8,.13); color:var(--yellow); border:1px solid rgba(234,179,8,.4);}
  .pill.gray{background:rgba(148,163,184,.12); color:var(--muted); border:1px solid #334155;}
  .chip{display:inline-block; padding:1px 8px; border-radius:6px; font-size:11px; border:1px solid var(--line); color:var(--dim); margin-right:4px;}
  .chip.mono{font-family:ui-monospace,Menlo,monospace; color:#9aa4b2;}
  .grid{display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:14px; margin:14px 0;}
  @media (max-width:880px){ .grid{grid-template-columns:repeat(2,minmax(0,1fr));} }
  @media (max-width:560px){ .grid{grid-template-columns:1fr;} }
  .card{border:1px solid var(--line); background:var(--panel); border-radius:12px; padding:16px; display:flex; flex-direction:column; gap:10px; min-height:150px;}
  .card.click{cursor:pointer; transition:border-color .12s, transform .08s;}
  .card.click:hover{border-color:#3b4860; transform:translateY(-1px);}
  .card h3{margin:0; font-size:17px; display:flex; align-items:center; gap:8px; flex-wrap:wrap;}
  .card .sub{color:var(--muted); font-size:12px;}
  .card .foot{margin-top:auto; color:var(--muted); font-size:12px;}
  .add-card{border:1px dashed #3b4860; background:transparent; align-items:center; justify-content:center; color:var(--muted); font-size:14px;}
  .add-card:hover{border-color:var(--green); color:#86efac;}
  h2.sec{font-size:15px; text-transform:uppercase; letter-spacing:.05em; color:var(--muted); margin:26px 0 4px;}
  .divider{height:1px; background:var(--line); margin:22px 0;}
  .empty{color:var(--muted); padding:14px 0; font-size:14px;}
  .ledger{display:grid; gap:10px; margin-top:10px;}
  .lcard{border:1px solid var(--line); border-radius:9px; background:var(--panel);}
  .lcard summary{list-style:none; cursor:pointer; padding:12px 14px; display:flex; gap:10px; align-items:flex-start; justify-content:space-between;}
  .lcard summary::-webkit-details-marker{display:none;}
  .ltitle{font-weight:700; color:#f8fafc; line-height:1.3;}
  .lmeta{color:var(--muted); font-size:12px; margin-top:7px; display:flex; flex-wrap:wrap; gap:6px;}
  .lopen{color:var(--muted); font-size:18px; line-height:1;}
  .lcard[open] .lopen{transform:rotate(90deg);}
  .badge{display:inline-flex; align-items:center; height:22px; border-radius:7px; border:1px solid #344050; padding:0 8px; font-size:11px; font-weight:700;}
  .badge.time{color:var(--dim); border-color:#475569; background:rgba(148,163,184,.10);}
  .badge.service{color:var(--green); border-color:#15803d; background:rgba(34,197,94,.12);}
  .badge.agent{color:var(--sky); border-color:#0369a1; background:rgba(56,189,248,.12);}
  .badge.tool{color:var(--violet); border-color:#6d28d9; background:rgba(167,139,250,.12);}
  .badge.task{color:var(--amber); border-color:#b45309; background:rgba(251,191,36,.12);}
  .badge.tag{color:var(--pink); border-color:#be185d; background:rgba(244,114,182,.12);}
  .lbody{border-top:1px solid #202633; padding:12px 14px 14px; color:var(--dim);}
  .llabel{font-size:11px; text-transform:uppercase; letter-spacing:.04em; color:var(--muted); font-weight:700; margin:10px 0 4px;}
  .lbody p{margin:0 0 8px; line-height:1.45;}
  .paths{font-family:ui-monospace,Menlo,monospace; font-size:12px; white-space:pre-wrap; color:var(--dim); background:#090b10; border:1px solid #202633; border-radius:6px; padding:8px;}
  dialog{border:1px solid var(--line); background:var(--panel); color:var(--text); border-radius:14px; padding:0; width:min(420px,92vw);}
  dialog::backdrop{background:rgba(2,4,10,.6);}
  .dlg-head{padding:16px 18px 0; font-size:18px; font-weight:700;}
  .dlg-body{padding:12px 18px 4px; display:grid; gap:12px;}
  .dlg-body label{font-size:12px; color:var(--muted); display:block; margin-bottom:5px;}
  .dlg-body input, .dlg-body select{width:100%; background:var(--panel2); border:1px solid var(--line); color:var(--text); border-radius:8px; padding:9px 10px; font:inherit;}
  .dlg-body input:focus, .dlg-body select:focus{outline:none; border-color:#3b82f6;}
  .dlg-foot{padding:8px 18px 18px; display:flex; gap:8px; justify-content:flex-end; align-items:center;}
  .dlg-err{color:#fca5a5; font-size:12px; margin-right:auto;}
  .toast{position:fixed; bottom:20px; left:50%; transform:translateX(-50%); background:#0f172a; border:1px solid var(--line); color:var(--text); padding:10px 16px; border-radius:10px; font-size:13px; opacity:0; transition:opacity .2s; pointer-events:none; z-index:50;}
  .toast.show{opacity:1;}
  .toast.err{border-color:#7f1d1d; color:#fca5a5;}
  .loading{color:var(--muted); padding:40px 0; text-align:center;}
</style>
</head>
<body>
<main id="app"><div class="loading">Loading switchboard&#8230;</div></main>
<div class="toast" id="toast"></div>

<dialog id="companyDialog">
  <form method="dialog" id="companyForm">
    <div class="dlg-head">Add company</div>
    <div class="dlg-body">
      <div><label for="cName">Company name</label><input id="cName" autocomplete="off" placeholder="Acme Corp"></div>
      <div><label for="cTier">Favorite tier</label>
        <select id="cTier"><option value="none">None</option><option value="primary">Primary</option><option value="secondary">Secondary</option></select></div>
    </div>
    <div class="dlg-foot">
      <span class="dlg-err" id="cErr"></span>
      <button type="button" class="btn ghost" data-close="companyDialog">Cancel</button>
      <button type="submit" class="btn primary">Add company</button>
    </div>
  </form>
</dialog>

<dialog id="projectDialog">
  <form method="dialog" id="projectForm">
    <div class="dlg-head">Add project</div>
    <div class="dlg-body">
      <div><label for="pName">Project name</label><input id="pName" autocomplete="off" placeholder="new-service"></div>
    </div>
    <div class="dlg-foot">
      <span class="dlg-err" id="pErr"></span>
      <button type="button" class="btn ghost" data-close="projectDialog">Cancel</button>
      <button type="submit" class="btn primary">Add project</button>
    </div>
  </form>
</dialog>

<script>
const state = { companies: [], ledger: {rows:[], row_count:0, unique_count:0}, loaded:false };

const esc = s => String(s==null?"":s).replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));

function humanDate(value){
  const t = String(value||"").trim();
  if(!t) return "";
  let d;
  const dateOnly = /^\d{4}-\d{2}-\d{2}$/.test(t);
  if(dateOnly) d = new Date(t+"T00:00:00");
  else d = new Date(t.replace(" ","T"));
  if(isNaN(d)) return t;
  const mon = d.toLocaleString("en-US",{month:"short"});
  if(dateOnly) return d.getDate()+" "+mon+" "+d.getFullYear();
  const h = d.getHours()%12 || 12;
  const m = String(d.getMinutes()).padStart(2,"0");
  const ap = d.getHours()<12 ? "AM":"PM";
  return d.getDate()+" "+mon+" "+d.getFullYear()+", "+h+":"+m+" "+ap;
}

function normalizeCompanies(payload){
  const out = [];
  for(const w of (payload.companies||[])){
    const servers = (w.server_refs||[]).map(s => ({label:s.display_label||"?", vpn:!!s.vpn_required}));
    const projects = (w.projects||[]).map(p => ({
      id:p.project_id, name:p.name, source_kind:p.source_kind, service_ids:p.service_ids||[]
    })).concat((w.service_only_refs||[]).map(p => ({
      id:p.project_id, name:p.name, source_kind:p.source_kind, service_ids:[p.service_id]
    })));
    out.push({
      id:w.company_id, name:w.name, tier:w.favorite_tier||"none",
      status:w.status||"active", servers, projects
    });
  }
  return out;
}

async function loadAll(){
  const [cRes, lRes] = await Promise.all([
    fetch("/api/switchboard/companies").then(r=>r.json()),
    fetch("/api/switchboard/task-ledger").then(r=>r.json()).catch(()=>({rows:[]}))
  ]);
  state.companies = normalizeCompanies(cRes);
  state.ledger = lRes || {rows:[]};
  state.loaded = true;
}

function tierPill(tier){
  if(tier==="primary") return '<span class="pill green">Primary</span>';
  if(tier==="secondary") return '<span class="pill yellow">Secondary</span>';
  return '<span class="pill gray">None</span>';
}
function serverChips(servers){
  if(!servers.length) return '<span class="chip mono">local</span>';
  return servers.map(s => '<span class="chip mono">'+esc(s.label)+'</span>'+(s.vpn?'<span class="chip" style="color:#eab308;border-color:#854d0e">VPN</span>':'')).join("");
}

function taskText(row){
  return [row.service_id,row.project_root,row.source_path,row.title,row.summary,(row.changed_paths||[]).join(" ")]
    .filter(Boolean).map(x=>String(x).toLowerCase()).join(" ");
}
function matchTask(row, needles){
  const text = taskText(row);
  return needles.some(n => n && text.includes(String(n).toLowerCase()));
}
function ledgerRowsFor(company, project){
  const rows = state.ledger.rows||[];
  if(project){
    return rows.filter(r => matchTask(r, [project.id, project.name]));
  }
  if(company){
    const needles = [company.id, company.name];
    for(const p of company.projects) needles.push(p.id, p.name);
    return rows.filter(r => matchTask(r, needles));
  }
  return rows;
}

function badge(text, kind){ return '<span class="badge '+kind+'">'+esc(text)+'</span>'; }

function ledgerCard(row, idx){
  const meta = [];
  if(row.timestamp) meta.push(badge(humanDate(row.timestamp),"time"));
  if(row.service_id) meta.push(badge(row.service_id,"service"));
  if(row.agent) meta.push(badge(row.agent,"agent"));
  if(row.tool) meta.push(badge(row.tool,"tool"));
  if(row.task_id) meta.push(badge(row.task_id,"task"));
  (row.tags||[]).slice(0,6).forEach(t => meta.push(badge("#"+t,"tag")));
  const body = [];
  if(row.summary) body.push('<div class="llabel">Summary</div><p>'+esc(row.summary)+'</p>');
  const changed = row.changed_paths||[];
  if(changed.length){
    const vis = changed.slice(0,24).join("\n") + (changed.length>24 ? "\n... "+(changed.length-24)+" more path(s)":"");
    body.push('<div class="llabel">Changed paths</div><div class="paths">'+esc(vis)+'</div>');
  }
  if(row.source_path) body.push('<div class="llabel">Source</div><div class="paths">'+esc(row.source_path)+'#'+esc(row.source_index!=null?row.source_index:idx)+'</div>');
  return '<details class="lcard"><summary><div style="min-width:0"><div class="ltitle">'+esc(row.title||"Untitled task")+
    '</div><div class="lmeta">'+meta.join("")+'</div></div><div class="lopen">&#8250;</div></summary>'+
    '<div class="lbody">'+(body.join("")||"<p>No detail fields in this source row.</p>")+'</div></details>';
}

function ledgerSection(scopeName, company, project){
  const rows = ledgerRowsFor(company, project);
  const total = state.ledger.row_count||0, uniq = state.ledger.unique_count||0;
  let html = '<h2 class="sec">'+esc(scopeName)+' task ledger <span class="pill yellow">lineage-only</span></h2>';
  html += '<div style="color:var(--muted);font-size:12px">'+rows.length+' matching row(s) here. '+total+' total source row(s), '+uniq+' unique.</div>';
  if(!rows.length) return html + '<div class="empty">No matching task rows for this scope.</div>';
  html += '<div class="ledger">'+rows.slice(0,25).map(ledgerCard).join("")+'</div>';
  if(rows.length>25) html += '<div style="color:var(--muted);font-size:12px;margin-top:8px">Showing 25 of '+rows.length+' matching row(s).</div>';
  return html;
}

function findCompany(id){ return state.companies.find(c=>c.id===id); }

function homeView(){
  let cards = state.companies.map(c =>
    '<div class="card click" data-go="'+esc(c.id)+'">'+
      '<h3>'+esc(c.name)+' '+tierPill(c.tier)+'</h3>'+
      '<div>'+serverChips(c.servers)+'</div>'+
      '<div class="foot">'+c.projects.length+' project(s) &middot; Open &rarr;</div>'+
    '</div>').join("");
  cards += '<button class="card add-card" id="addCompanyBtn">+ Add company</button>';
  return '<header class="bar"><h1>&#128256; Switchboard</h1>'+
    '<div class="row"><a class="btn sm ghost" href="/switchboard/ledger">Task ledger detail &rarr;</a>'+
    '<a class="btn sm ghost" href="/">Suite status</a></div></header>'+
    '<div class="crumb">Companies &amp; projects &middot; read-only viewer with add</div>'+
    '<h2 class="sec">Companies</h2>'+
    '<div class="grid">'+cards+'</div>'+
    '<div class="divider"></div>'+
    ledgerSection("Switchboard", null, null);
}

function companyView(id){
  const c = findCompany(id);
  if(!c){ location.hash = "#/"; return ""; }
  let cards = c.projects.map(p =>
    '<div class="card click" data-go="'+esc(c.id)+'" data-proj="'+esc(p.id)+'">'+
      '<h3>'+esc(p.name)+'</h3>'+
      '<div>'+serverChips(c.servers)+
        (p.source_kind==="old_switchboard_service_only_ref"?'<span class="chip" style="color:#eab308;border-color:#854d0e">service-only</span>':'')+
        (p.source_kind==="switchboard_manual_add" || p.source_kind==="switchboard_"+"ui_add"?'<span class="chip" style="color:#86efac;border-color:#15803d">added</span>':'')+
      '</div>'+
      '<div class="foot">Open &rarr;</div>'+
    '</div>').join("");
  cards += '<button class="card add-card" id="addProjectBtn">+ Add project</button>';
  return '<header class="bar"><h1><a href="#/">&#128256; Switchboard</a></h1>'+
    '<a class="btn sm ghost" href="#/">&larr; Home</a></header>'+
    '<div class="crumb"><a href="#/">Home</a> / '+esc(c.name)+'</div>'+
    '<h1 style="font-size:28px;margin:0 0 6px">'+esc(c.name)+' '+tierPill(c.tier)+'</h1>'+
    '<div class="row" style="margin-bottom:6px"><span style="color:var(--muted)">Servers</span> '+serverChips(c.servers)+
      '<span class="chip">'+esc(c.status)+'</span></div>'+
    '<div class="divider"></div>'+
    '<h2 class="sec">Projects</h2>'+
    '<div class="grid">'+cards+'</div>'+
    '<div class="divider"></div>'+
    ledgerSection(c.name, c, null);
}

function projectView(cid, pid){
  const c = findCompany(cid);
  const p = c && c.projects.find(x=>x.id===pid);
  if(!c || !p){ location.hash = c?("#/c/"+encodeURIComponent(cid)):"#/"; return ""; }
  return '<header class="bar"><h1><a href="#/">&#128256; Switchboard</a></h1>'+
    '<a class="btn sm ghost" href="#/c/'+encodeURIComponent(cid)+'">&larr; '+esc(c.name)+'</a></header>'+
    '<div class="crumb"><a href="#/">Home</a> / <a href="#/c/'+encodeURIComponent(cid)+'">'+esc(c.name)+'</a> / '+esc(p.name)+'</div>'+
    '<h1 style="font-size:28px;margin:0 0 6px">'+esc(p.name)+'</h1>'+
    '<div class="row" style="margin-bottom:6px">'+serverChips(c.servers)+'</div>'+
    '<div class="divider"></div>'+
    ledgerSection(p.name, c, p);
}

function render(){
  const app = document.getElementById("app");
  if(!state.loaded){ app.innerHTML = '<div class="loading">Loading switchboard&#8230;</div>'; return; }
  const hash = location.hash.replace(/^#/,"");
  const parts = hash.split("/").filter(Boolean);
  let html;
  if(parts[0]==="c" && parts[1] && parts[2]==="p" && parts[3]) html = projectView(decodeURIComponent(parts[1]), decodeURIComponent(parts[3]));
  else if(parts[0]==="c" && parts[1]) html = companyView(decodeURIComponent(parts[1]));
  else html = homeView();
  app.innerHTML = html;
  wire();
}

function wire(){
  document.querySelectorAll("[data-go]").forEach(el => el.addEventListener("click", () => {
    const cid = el.getAttribute("data-go"), pid = el.getAttribute("data-proj");
    location.hash = pid ? "#/c/"+encodeURIComponent(cid)+"/p/"+encodeURIComponent(pid) : "#/c/"+encodeURIComponent(cid);
  }));
  const acb = document.getElementById("addCompanyBtn");
  if(acb) acb.addEventListener("click", openCompanyDialog);
  const apb = document.getElementById("addProjectBtn");
  if(apb) apb.addEventListener("click", openProjectDialog);
}

function toast(msg, isErr){
  const t = document.getElementById("toast");
  t.textContent = msg; t.className = "toast show"+(isErr?" err":"");
  setTimeout(()=>{ t.className = "toast"+(isErr?" err":""); }, 2600);
}

document.querySelectorAll("[data-close]").forEach(b => b.addEventListener("click", () => document.getElementById(b.getAttribute("data-close")).close()));

function openCompanyDialog(){
  const dlg = document.getElementById("companyDialog");
  document.getElementById("cName").value = "";
  document.getElementById("cTier").value = "none";
  document.getElementById("cErr").textContent = "";
  dlg.showModal();
  document.getElementById("cName").focus();
}
document.getElementById("companyForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const name = document.getElementById("cName").value.trim();
  const tier = document.getElementById("cTier").value;
  const errEl = document.getElementById("cErr");
  if(!name){ errEl.textContent = "Name is required."; return; }
  try{
    const res = await fetch("/api/switchboard/company/add", {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({name, tier})});
    const data = await res.json();
    if(!res.ok){ errEl.textContent = data.error || "Failed to add."; return; }
    document.getElementById("companyDialog").close();
    await loadAll();
    toast("Added company: "+name);
    location.hash = "#/c/"+encodeURIComponent(data.company_id);
    render();
  }catch(err){ errEl.textContent = String(err); }
});

let projectTargetCompany = null;
function openProjectDialog(){
  const hash = location.hash.replace(/^#/,"").split("/").filter(Boolean);
  projectTargetCompany = (hash[0]==="c" && hash[1]) ? decodeURIComponent(hash[1]) : null;
  if(!projectTargetCompany){ toast("Open a company first.", true); return; }
  const dlg = document.getElementById("projectDialog");
  document.getElementById("pName").value = "";
  document.getElementById("pErr").textContent = "";
  dlg.showModal();
  document.getElementById("pName").focus();
}
document.getElementById("projectForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const name = document.getElementById("pName").value.trim();
  const errEl = document.getElementById("pErr");
  if(!name){ errEl.textContent = "Name is required."; return; }
  if(!projectTargetCompany){ errEl.textContent = "No company selected."; return; }
  try{
    const res = await fetch("/api/switchboard/project/add", {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({company_id:projectTargetCompany, name})});
    const data = await res.json();
    if(!res.ok){ errEl.textContent = data.error || "Failed to add."; return; }
    document.getElementById("projectDialog").close();
    await loadAll();
    toast("Added project: "+name);
    render();
  }catch(err){ errEl.textContent = String(err); }
});

window.addEventListener("hashchange", render);
loadAll().then(render).catch(err => {
  document.getElementById("app").innerHTML = '<div class="loading">Failed to load: '+esc(err.message||err)+'</div>';
});
</script>
</body>
</html>"""


def switchboard_page_html() -> str:
    """Self-contained HTML viewer for Switchboard (replaces the Streamlit app).

    Fully client-rendered: fetches /api/switchboard/companies and
    /api/switchboard/task-ledger from this same origin, renders the
    company/project drilldown, and adds companies/projects via the write
    endpoints.
    """
    return SWITCHBOARD_VIEWER_HTML


def switchboard_explain_page_html() -> str:
    payload = switchboard_task_ledger_payload()
    data = data_lines_payload()
    task_tool = next((item for item in data.get("tools", []) if item.get("tool_key") == "switchboard_task_ledger"), {})
    cards = "".join(_switchboard_task_card(row, index) for index, row in enumerate(payload.get("rows", [])[:100]))
    sources = "".join(
        f"<tr><td class='sources'>{html.escape(str(item.get('path') or ''))}</td><td>{int(item.get('rows') or 0):,}</td></tr>"
        for item in payload.get("sources", [])
    )
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Switchboard Task Ledger</title>
  <style>
    :root {{ color-scheme: dark; font-family: ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; background:#0b0d12; color:#e5e7eb; }}
    body {{ margin:0; padding:24px; }}
    main {{ max-width:1180px; margin:0 auto; }}
    h1 {{ margin:0 0 8px; font-size:34px; }}
    h2 {{ margin-top:28px; }}
    p {{ color:#cbd5e1; line-height:1.55; }}
    a {{ color:#93c5fd; }}
    .grid {{ display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:10px; margin:18px 0; }}
    .metric {{ border:1px solid #273142; background:#111827; border-radius:8px; padding:14px; }}
    .metric b {{ display:block; font-size:24px; }}
    .metric span {{ color:#9aa4b2; font-size:12px; }}
    table {{ width:100%; border-collapse:collapse; background:#111827; border:1px solid #273142; border-radius:8px; overflow:hidden; }}
    th,td {{ text-align:left; border-top:1px solid #273142; padding:9px 8px; vertical-align:top; }}
    th {{ color:#9aa4b2; font-size:12px; text-transform:uppercase; letter-spacing:.04em; }}
    .sources {{ color:#cbd5e1; font-size:12px; line-height:1.45; overflow-wrap:anywhere; }}
    .chip {{ display:inline-block; border:1px solid #334155; background:#0f172a; color:#cbd5e1; border-radius:999px; padding:2px 8px; font-size:11px; }}
    .task-card {{ border:1px solid #273142; background:#111827; border-radius:8px; margin:10px 0; overflow:hidden; }}
    .task-card summary {{ cursor:pointer; display:flex; justify-content:space-between; gap:16px; padding:12px 14px; }}
    .task-title {{ display:flex; align-items:center; flex-wrap:wrap; gap:8px; font-weight:700; }}
    .task-meta {{ color:#9aa4b2; display:flex; gap:10px; flex-wrap:wrap; font-size:12px; }}
    .task-body {{ border-top:1px solid #273142; padding:12px 14px; display:grid; gap:10px; }}
    .task-body h3 {{ margin:0 0 4px; font-size:13px; color:#cbd5e1; }}
    .task-body p {{ margin:0; }}
    .path-list {{ margin:0; padding-left:18px; color:#cbd5e1; overflow-wrap:anywhere; }}
  </style>
</head>
<body>
<main>
  <p><a href="/">← Suite Status</a></p>
  <h1>Switchboard Task Ledger</h1>
  <p>Switchboard is represented here only as read-only task lineage rows stored in the singular Palimpsest table.</p>
  <div class="grid">
    <div class="metric"><b>{int(payload.get('row_count') or 0):,}</b><span>task rows</span></div>
    <div class="metric"><b>{int(payload.get('unique_count') or 0):,}</b><span>unique task ids</span></div>
    <div class="metric"><b>{int(task_tool.get('data_lines') or 0):,}</b><span>Palimpsest data lines</span></div>
    <div class="metric"><b>{int(task_tool.get('fact_lines') or 0):,}</b><span>embedded fact lines</span></div>
  </div>
  <h2>Sources</h2>
  <table><thead><tr><th>Source</th><th>Rows</th></tr></thead><tbody>{sources}</tbody></table>
  <h2>Rows</h2>
  {cards or '<p>No task rows loaded.</p>'}
</main>
</body>
</html>"""


def _switchboard_file_inventory() -> dict[str, Any]:
    base = ROOT / "switchboard"
    groups: dict[str, list[dict[str, Any]]] = {
        "Core contracts": [],
        "Runtime walls": [],
        "Adapters and routes": [],
        "Evidence and data JSON": [],
        "Tests": [],
        "UI and config": [],
        "Markdown and notes": [],
        "Generated/cache files": [],
        "Other files": [],
    }
    files: list[dict[str, Any]] = []
    for path in sorted(base.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(ROOT).as_posix()
        try:
            size = path.stat().st_size
        except OSError:
            size = 0
        total_lines = _line_count(path)
        item = {
            "path": relative,
            "kind": _switchboard_file_kind(path),
            "size_bytes": size,
            "lines": total_lines,
            "purpose": _switchboard_file_purpose(relative),
        }
        files.append(item)
        groups.setdefault(item["kind"], []).append(item)
    return {
        "file_count": len(files),
        "code_count": sum(1 for item in files if Path(item["path"]).suffix in CODE_EXTENSIONS),
        "json_count": sum(1 for item in files if Path(item["path"]).suffix == ".json"),
        "test_count": sum(1 for item in files if "/tests/" in item["path"]),
        "groups": {name: rows for name, rows in groups.items() if rows},
    }


def _line_count(path: Path) -> int:
    try:
        with path.open("r", encoding="utf-8", errors="ignore") as handle:
            return sum(1 for _ in handle)
    except OSError:
        return 0


def _switchboard_file_kind(path: Path) -> str:
    text = path.relative_to(ROOT).as_posix()
    suffix = path.suffix.lower()
    if "__pycache__" in text or suffix == ".pyc":
        return "Generated/cache files"
    if "/suite/core/contracts/" in text:
        return "Core contracts"
    if "/suite/walls/" in text:
        return "Runtime walls"
    if "/switchboard/evidence/" in text or suffix == ".json":
        return "Evidence and data JSON"
    if "/suite/tests/" in text:
        return "Tests"
    if "/ui/" in text:
        return "UI and config"
    if "/switchboard/" in text and (text.endswith("_adapter.py") or "/api_routes/" in text or "/brics/" in text):
        return "Adapters and routes"
    if suffix in {".md", ".txt"}:
        return "Markdown and notes"
    return "Other files"


def _switchboard_file_purpose(relative: str) -> str:
    name = Path(relative).name
    if name == "project-tree-projection.json":
        return "Retired Switchboard project-tree projection kept on disk until archive."
    if name == "brick-registry.json":
        return "Retired Switchboard implementation registry kept on disk until archive."
    if name == "tasks-completed.md":
        return "Local historical completed-task notes; lineage only."
    if name.endswith(".schema.json"):
        return "JSON schema contract: validates the shape of this Switchboard data/control object."
    if name.startswith("test_"):
        return "Regression test for the Switchboard contract or boundary named in the file."
    if relative.endswith("__init__.py"):
        return "Python package marker."
    if "__pycache__" in relative or relative.endswith(".pyc"):
        return "Generated Python bytecode cache; runtime artifact, not source of truth."
    if "/suite/walls/git_gateway/" in relative:
        return "Git safety wall: account routing, gates, transaction contracts, sync, commit, or secret scan."
    if "/suite/walls/project_tree/" in relative:
        return "Builds/validates the project tree data path."
    if "/suite/walls/work_ledger/" in relative:
        return "Work/task ledger rollup and bridge code."
    if "/suite/walls/approval_ledger/" in relative:
        return "Approval/action gate ledger code."
    if "/suite/walls/canonical_editor/" in relative:
        return "Canonical editor backend path definitions."
    if "/suite/walls/context_assembler/" in relative:
        return "Builds context packets from Switchboard records."
    if "/suite/walls/control_file/" in relative:
        return "Control-file contract implementation."
    if "/suite/walls/hook_injector/" in relative:
        return "Hook injection contract implementation."
    if name.endswith("_adapter.py"):
        return "Adapter that exposes a Switchboard wall or evidence object to the app/API layer."
    if "/api_routes/" in relative:
        return "API route helper for Switchboard ownership data."
    if "/brics/" in relative:
        return "Bric registry implementation code."
    if name.endswith(".py"):
        return "Switchboard Python source file."
    if name.endswith(".json"):
        return "Switchboard JSON data or configuration file."
    if name.endswith(".md"):
        return "Switchboard markdown note or local ledger text."
    return "Switchboard support file."


def _switchboard_inventory_section(group: str, files: list[dict[str, Any]]) -> str:
    rows = []
    for item in files:
        rows.append(
            "<tr>"
            f"<td class='file-path'>{html.escape(str(item['path']))}</td>"
            f"<td><span class='chip'>{html.escape(Path(str(item['path'])).suffix or 'file')}</span></td>"
            f"<td>{int(item.get('lines') or 0)}</td>"
            f"<td>{int(item.get('size_bytes') or 0):,}</td>"
            f"<td class='file-purpose'>{html.escape(str(item.get('purpose') or ''))}</td>"
            "</tr>"
        )
    return (
        f"<section class='file-group'><h2>{html.escape(group)} <span class='mini'>{len(files)} files</span></h2>"
        "<table><thead><tr><th>File</th><th>Type</th><th>Lines</th><th>Bytes</th><th>What it does</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table></section>"
    )


def _canonical_dt(value: Any) -> str:
    """STRICT canonical timestamp for the palimpsest spine.

    Every non-empty temporal value becomes UTC ISO-8601 with an explicit offset
    (e.g. 2026-06-16T01:39:32+00:00). Date-only is promoted to midnight UTC so no
    row keeps a bare date. Implausible years (parse garbage like 2074) and
    unparseable values become '' — the field is never left in a non-canonical form.
    """
    text = str(value or "").strip()
    if not text:
        return ""
    max_year = datetime.now(UTC).year + 1
    # date-only -> promote to strict midnight-UTC datetime
    if len(text) == 10 and text[4] == "-" and text[7] == "-":
        try:
            d = datetime.strptime(text, "%Y-%m-%d").replace(tzinfo=UTC)
        except ValueError:
            return ""
        return d.isoformat() if 2000 <= d.year <= max_year else ""
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return ""
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    parsed = parsed.astimezone(UTC)
    return parsed.isoformat() if 2000 <= parsed.year <= max_year else ""


def _json_tail_object(text: str) -> dict[str, Any]:
    stripped = str(text or "").strip()
    if not stripped:
        return {}
    try:
        payload = json.loads(stripped)
    except json.JSONDecodeError:
        match = re.search(r"(\{.*\})\s*$", stripped, re.DOTALL)
        if not match:
            return {}
        try:
            payload = json.loads(match.group(1))
        except json.JSONDecodeError:
            return {}
    return payload if isinstance(payload, dict) else {}


def _intish(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _ai_chat_legacy_backfill_required(text: str) -> int:
    match = re.search(r"(\d+)\s+existing aichats rows still need broad legacy backfill", text)
    return int(match.group(1)) if match else 0


def _ai_chat_failure_line(text: str) -> str:
    for line in reversed([ln.strip() for ln in text.splitlines() if ln.strip()]):
        if line.startswith(("RuntimeError:", "ValueError:", "ERROR:", "Error:")):
            return line[:500]
    return ""


def _detect_action_failure(stderr_tail: str, stdout_tail: str) -> str:
    """Best-effort failure reason for any finished action (terminal state)."""
    for payload in (_json_tail_object(stderr_tail), _json_tail_object(stdout_tail)):
        if not payload:
            continue
        collect = payload.get("collect") if isinstance(payload.get("collect"), dict) else payload
        status = str(payload.get("status") or collect.get("status") or "").lower()
        failures = _intish(collect.get("failures") or collect.get("failed_items") or payload.get("failed_items"))
        error = str(payload.get("error") or collect.get("error") or "").strip()
        child_error = _ai_chat_failure_line(str(payload.get("child_stderr_tail") or ""))
        if status in {"ok", "completed", "complete", "success", "done"} and not failures and not error:
            return ""
        if status in {"failed", "error", "collect_failed", "index_failed", "child_sync_failed", "failed_before_run"} or failures or error:
            return (error or child_error or str(collect.get("message") or status or "action failed"))[:500]
    blob = f"{stderr_tail}\n{stdout_tail}".lower()
    markers = ("traceback (most recent call", "error:", "exception", "failed",
               "fatal", "exit code 1", "no such file", "not found", "refused")
    if any(m in blob for m in markers):
        line = next((ln for ln in stderr_tail.splitlines() if ln.strip()), "")
        if not line:
            line = next((ln for ln in stdout_tail.splitlines()[::-1] if ln.strip()), "")
        return (line.strip() or "non-zero/error in logs")[:200]
    return ""


def _human_datetime(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        if len(text) == 10 and text[4] == "-" and text[7] == "-":
            d = datetime.fromisoformat(text)
            return f"{d.day} {d.strftime('%b %Y')}"
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return text
    parsed = parsed.astimezone() if parsed.tzinfo else parsed
    return f"{parsed.day} {parsed.strftime('%b %Y')}, {parsed.hour % 12 or 12}:{parsed.strftime('%M %p')}"


def _switchboard_task_card(row: dict[str, Any], index: int) -> str:
    title = html.escape(str(row.get("title") or "Untitled task"))
    timestamp = html.escape(_human_datetime(row.get("timestamp")))
    service = html.escape(str(row.get("service_id") or ""))
    agent = html.escape(str(row.get("agent") or ""))
    tool = html.escape(str(row.get("tool") or ""))
    task_id = html.escape(str(row.get("task_id") or ""))
    source = html.escape(str(row.get("source_path") or ""))
    summary = html.escape(str(row.get("summary") or ""))
    tags = [html.escape(str(tag)) for tag in (row.get("tags") or [])[:6]]
    changed_paths = [html.escape(str(path)) for path in (row.get("changed_paths") or [])[:18]]
    chips = "".join(f"<span class='chip'>#{tag}</span>" for tag in tags)
    id_chip = f"<span class='chip'>task {task_id}</span>" if task_id else ""
    meta = "".join(
        f"<span>{item}</span>"
        for item in (timestamp, service, f"agent: {agent}" if agent else "", f"tool: {tool}" if tool else "")
        if item
    )
    paths = "".join(f"<li>{path}</li>" for path in changed_paths) or "<li>-</li>"
    runtime_rows = _mini_table(row.get("runtime_services") or [], ("name", "host", "port", "purpose"))
    dependency_rows = _mini_table(row.get("dependencies") or [], ("kind", "name", "host", "port", "notes"))
    cross_rows = _mini_table(row.get("cross_dependencies") or [], ("kind", "name", "host", "port", "notes"))
    return (
        f"<details class='task-card' {'open' if index == 0 else ''}>"
        "<summary>"
        f"<div class='task-title'><span class='chev'>›</span><span>{title}</span>{id_chip}{chips}</div>"
        f"<div class='task-meta'>{meta}</div>"
        "</summary>"
        "<div class='task-body'>"
        f"<section><h3>Summary</h3><p>{summary or '-'}</p></section>"
        f"<section><h3>Changed Paths</h3><ul class='path-list'>{paths}</ul></section>"
        f"{'<section><h3>Runtime Services</h3>' + runtime_rows + '</section>' if runtime_rows else ''}"
        f"{'<section><h3>Dependencies</h3>' + dependency_rows + '</section>' if dependency_rows else ''}"
        f"{'<section><h3>Cross Dependencies</h3>' + cross_rows + '</section>' if cross_rows else ''}"
        f"<section><h3>Source</h3><p class='sources'>{source}</p></section>"
        "</div>"
        "</details>"
    )


def _mini_table(rows: list[dict[str, Any]], columns: tuple[str, ...]) -> str:
    if not rows:
        return ""
    head = "".join(f"<th>{html.escape(column.replace('_', ' ').title())}</th>" for column in columns)
    body = []
    for row in rows[:10]:
        body.append(
            "<tr>"
            + "".join(f"<td>{html.escape(str(row.get(column) or ''))}</td>" for column in columns)
            + "</tr>"
        )
    return f"<table><thead><tr>{head}</tr></thead><tbody>{''.join(body)}</tbody></table>"


def _switchboard_lane_plain_english(lane_key: str) -> str:
    return {
        "task_ledger": "Read-only completed-task lineage imported into Palimpsest.",
    }.get(lane_key, "Switchboard feature row.")


def _service_pid(service: str) -> int | None:
    if service == "switchboard":
        service = "read-api"
    pid_path = ROOT / "runtime" / "pids" / f"{service}.pid"
    try:
        return int(pid_path.read_text().strip())
    except Exception:
        return None


def _matrix_host_value() -> str:
    return os.environ.get("SUITE_MATRIX_HOST") or "100.81.48.106"


def _service_definitions() -> list[dict[str, Any]]:
    ports = gate_source().get("ports", {}) or {}
    read_api_port = int(ports.get("read_api", PORTS["read_api"]))
    palimpsest_port = int(ports.get("palimpsest_ui", PORTS["palimpsest_ui"]))
    metabase_port = int(os.environ.get("METABASE_PORT") or PORTS["metabase"])
    postgres_port = int(os.environ.get("SUITE_PG_PORT") or PORTS["postgres"])
    matrix_port = int(os.environ.get("SUITE_MATRIX_PORT") or PORTS["matrix_synapse"])
    matrix_host = _matrix_host_value()
    services = [
        {
            "service": "read-api",
            "host": "127.0.0.1",
            "port": read_api_port,
            "url": f"http://127.0.0.1:{read_api_port}/api/health",
            "pid_service": "read-api",
            "managed": True,
        },
        {
            "service": "switchboard",
            "host": "127.0.0.1",
            "port": read_api_port,
            "url": f"http://127.0.0.1:{read_api_port}/switchboard",
            "pid_service": "read-api",
            "managed": True,
        },
        {
            "service": "palimpsest-ui",
            "host": "127.0.0.1",
            "port": palimpsest_port,
            "url": f"http://127.0.0.1:{palimpsest_port}",
            "pid_service": "palimpsest-ui",
            "managed": True,
        },
        {
            "service": "postgres",
            "host": "127.0.0.1",
            "port": postgres_port,
            "url": f"postgresql://127.0.0.1:{postgres_port}/suite",
            "managed": False,
        },
        {
            "service": "portchecker",
            "host": "127.0.0.1",
            "port": 0,
            "url": str(ROOT / "runtime" / "portchecker.jsonl"),
            "pid_service": "portchecker",
            "managed": True,
        },
    ]
    if os.environ.get("SUITE_MATRIX_ENABLED") == "1":
        services.insert(3, {
            "service": "matrix-collector",
            "host": "127.0.0.1",
            "port": 0,
            "url": str(ROOT / "runtime" / "logs" / "matrix-collector.log"),
            "pid_service": "matrix-collector",
            "managed": True,
        })
        services.insert(-1, {
            "service": "matrix-synapse",
            "host": matrix_host,
            "port": matrix_port,
            "url": f"http://{matrix_host}:{matrix_port}/health",
            "managed": False,
        })
    if os.environ.get("SUITE_METABASE_ENABLED") == "1":
        services.insert(3, {
            "service": "metabase",
            "host": "127.0.0.1",
            "port": metabase_port,
            "url": f"http://127.0.0.1:{metabase_port}/api/health",
            "pid_service": "metabase",
            "managed": True,
        })
    return services


def _pid_alive(pid: int | None) -> bool:
    if not pid:
        return False
    try:
        stat = subprocess.check_output(["ps", "-o", "stat=", "-p", str(pid)], text=True, timeout=0.5, stderr=subprocess.DEVNULL).strip()
        if not stat or stat.startswith("Z"):
            return False
        return True
    except OSError:
        return False
    except (subprocess.SubprocessError, FileNotFoundError):
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False


def _port_listening(port: int, host: str = "127.0.0.1") -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.2):
            return True
    except OSError:
        return False


def _pid_uptime_seconds(pid: int | None) -> int:
    if not pid:
        return 0
    for field in ("etimes=", "etime="):
        try:
            result = subprocess.run(["ps", "-p", str(pid), "-o", field], check=True, capture_output=True, text=True)
        except Exception:
            continue
        seconds = _parse_ps_elapsed(result.stdout.strip())
        if seconds:
            return seconds
    return 0


def _parse_ps_elapsed(value: str) -> int:
    text = value.strip()
    if not text:
        return 0
    if text.isdigit():
        return max(0, int(text))
    days = 0
    if "-" in text:
        day_text, text = text.split("-", 1)
        if not day_text.isdigit():
            return 0
        days = int(day_text)
    parts = text.split(":")
    if len(parts) == 3:
        hours_text, minutes_text, seconds_text = parts
    elif len(parts) == 2:
        hours_text = "0"
        minutes_text, seconds_text = parts
    else:
        return 0
    if not all(part.isdigit() for part in (hours_text, minutes_text, seconds_text)):
        return 0
    return max(0, days * 86400 + int(hours_text) * 3600 + int(minutes_text) * 60 + int(seconds_text))


def _format_duration(seconds: int) -> str:
    if seconds <= 0:
        return "0s"
    if seconds < 60:
        return f"{seconds}s"
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, _ = divmod(rem, 60)
    parts = []
    if days:
        parts.append(f"{days}d")
    if hours:
        parts.append(f"{hours}h")
    if minutes or not parts:
        parts.append(f"{minutes}m")
    return " ".join(parts)


def iter_code_metric_rows() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for current, dirs, files in os.walk(ROOT):
        current_path = Path(current)
        try:
            current_relative = current_path.relative_to(ROOT)
        except ValueError:
            continue
        dirs[:] = [
            name
            for name in dirs
            if name not in LOC_EXCLUDED_PARTS and not _loc_path_excluded(current_relative / name)
        ]
        if _loc_path_excluded(current_relative):
            continue
        for name in sorted(files):
            path = current_path / name
            if path.suffix not in CODE_EXTENSIONS:
                continue
            relative = path.relative_to(ROOT)
            product, lane_key, layer = classify_code_path(relative)
            if product == "support":
                continue
            total_lines, code_lines = count_code_lines(path)
            rows.append(
                {
                    "path": relative.as_posix(),
                    "product": product,
                    "lane_key": lane_key,
                    "layer": layer,
                    "file_type": path.suffix.lstrip("."),
                    "total_lines": total_lines,
                    "code_lines": code_lines,
                }
            )
    return rows


def _loc_path_excluded(path: Path) -> bool:
    if any(part in LOC_EXCLUDED_PARTS for part in path.parts):
        return True
    text = path.as_posix()
    return any(text == prefix or text.startswith(f"{prefix}/") for prefix in LOC_EXCLUDED_PREFIXES)


def _switchboard_task_ledger_source_paths() -> list[Path]:
    paths: list[Path] = []
    ignored = {".git", "node_modules", "venv", ".venv", "__pycache__", "runtime", "private"}
    for root in SWITCHBOARD_TASK_LEDGER_ROOTS:
        if not root.exists():
            continue
        for current, dirs, files in os.walk(root):
            dirs[:] = [name for name in dirs if name not in ignored and not name.startswith(".")]
            if "completed-tasks.json" not in files:
                continue
            path = Path(current) / "completed-tasks.json"
            text = path.as_posix()
            if "/switchboard/evidence/completed-tasks.json" in text or text.endswith("/work/zapp/docs/evidence/completed-tasks.json"):
                paths.append(path)
    return sorted(paths, key=lambda item: item.as_posix())


def _switchboard_task_ledger_rows() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for path in _switchboard_task_ledger_source_paths():
        payload = load_json(path, {})
        if not isinstance(payload, dict):
            continue
        source_path = _relative(path)
        service_id = str(payload.get("service_id") or "")
        project_root = str(payload.get("project_root") or "")
        for index, task in enumerate(payload.get("tasks", []) or []):
            if not isinstance(task, dict):
                continue
            duplicate_key = "|".join(
                str(task.get(key) or "").strip()
                for key in ("timestamp", "title", "summary")
            )
            row_id = uuid.uuid5(uuid.NAMESPACE_URL, f"{source_path}:{index}:{duplicate_key}").hex
            rows.append(
                {
                    "task_row_id": row_id,
                    "legacy_task_id": str(task.get("task_id") or ""),
                    "source_path": source_path,
                    "source_index": index,
                    "service_id": service_id,
                    "project_root": project_root,
                    "timestamp": str(task.get("timestamp") or ""),
                    "title": str(task.get("title") or ""),
                    "summary": str(task.get("summary") or ""),
                    "version": str(task.get("version") or ""),
                    "agent": str(task.get("agent") or ""),
                    "tool": str(task.get("tool") or ""),
                    "tags_json": json.dumps(task.get("tags", []) or [], sort_keys=True),
                    "changed_paths_json": json.dumps(task.get("changed_paths", []) or [], sort_keys=True),
                    "notes_json": json.dumps(task.get("notes", []) or [], sort_keys=True),
                    "runtime_services_json": json.dumps(task.get("runtime_services", []) or [], sort_keys=True),
                    "dependencies_json": json.dumps(task.get("dependencies", []) or [], sort_keys=True),
                    "cross_dependencies_json": json.dumps(task.get("cross_dependencies", []) or [], sort_keys=True),
                    "duplicate_key": duplicate_key,
                }
            )
    return rows


def classify_code_path(path: Path) -> tuple[str, str, str]:
    """Map a repo-relative path to (product, lane_key, layer) for the current
    backend/ + frontend/ layout. The pre-refactor branches (top-level
    switchboard/, palimpsest/, suite_read_api.py) classified everything in the
    canonical layout as lane 'misc' layer 'backend', which made ui_lines=0 and
    the lane split meaningless."""
    parts = path.parts
    if parts[0] == "frontend":
        return ("suite_core", "ui", "frontend")
    if parts[0] == "backend":
        section = parts[1] if len(parts) > 1 else ""
        if section == "tests" or "tests" in parts:
            return ("suite_core", "tests", "tests")
        if section == "children":
            # files directly under backend/children/ (e.g. __init__.py) are
            # shared plumbing, not a child lane
            child = parts[2] if len(parts) > 3 else "_shared"
            return ("suite_core", f"child_{child.lstrip('_') or 'shared'}", "backend")
        if section in {"api", "mother", "father", "sync", "tools"}:
            return ("suite_core", section, "backend")
        return ("suite_core", "backend_misc", "backend")
    if parts[0] == "agent-ops":
        return ("agent_ops", "manager_files", "manager")
    if parts[0] in {"sysdocs", "documentation"}:
        return ("support", "docs", "manager")
    if path.name == "start.sh" or path.suffix == ".sh":
        return ("suite_core", "runtime_start", "operations")
    return ("suite_core", "misc", "backend")


def count_code_lines(path: Path) -> tuple[int, int]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except UnicodeDecodeError:
        lines = path.read_text(errors="ignore").splitlines()
    code_lines = 0
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        code_lines += 1
    return len(lines), code_lines


def data_browser_page_html() -> str:
    refreshed_at = datetime.now(UTC).astimezone().strftime("%d %b %Y, %I:%M %p %Z")
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Suite Data Browser</title>
  <style>
    :root {{ color-scheme: dark; font-family: ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; background:#0b0d12; color:#e5e7eb; }}
    * {{ box-sizing:border-box; }}
    body {{ margin:0; min-height:100vh; }}
    a {{ color:#93c5fd; }}
    header {{ border-bottom:1px solid #273142; padding:16px 20px; display:flex; align-items:flex-end; justify-content:space-between; gap:16px; background:#10151f; }}
    h1 {{ margin:0; font-size:24px; }}
    h2 {{ margin:0 0 10px; font-size:16px; }}
    .muted {{ color:#9aa4b2; }}
    .layout {{ display:grid; grid-template-columns:300px minmax(0,1fr); min-height:calc(100vh - 74px); }}
    aside {{ border-right:1px solid #273142; padding:16px; overflow:auto; background:#0f141d; }}
    main {{ padding:16px 18px 28px; min-width:0; overflow:auto; }}
    .db-tabs {{ display:grid; grid-template-columns:1fr 1fr; gap:8px; margin-bottom:14px; }}
    button, select, input {{ font:inherit; }}
    button {{ border:1px solid #334155; background:#172033; color:#e5e7eb; border-radius:6px; padding:7px 10px; cursor:pointer; }}
    button:hover, button.active {{ border-color:#60a5fa; background:#1d4ed8; color:#eff6ff; }}
    input, select {{ width:100%; border:1px solid #334155; background:#0b1220; color:#e5e7eb; border-radius:6px; padding:8px 9px; }}
    .table-list {{ display:flex; flex-direction:column; gap:6px; }}
    .table-button {{ display:grid; grid-template-columns:minmax(0,1fr) auto; align-items:center; text-align:left; width:100%; }}
    .table-button span:first-child {{ overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }}
    .count {{ color:#9aa4b2; font-size:12px; }}
    .toolbar {{ display:grid; grid-template-columns:minmax(180px,340px) 110px 110px auto; gap:10px; align-items:end; margin:12px 0; }}
    .panel {{ border:1px solid #273142; border-radius:8px; background:#111827; margin-bottom:14px; overflow:hidden; }}
    .panel-head {{ padding:12px 14px; border-bottom:1px solid #273142; display:flex; justify-content:space-between; gap:12px; align-items:center; }}
    .panel-body {{ padding:12px 14px; }}
    .schema-grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(180px,1fr)); gap:8px; }}
    .col {{ border:1px solid #273142; border-radius:6px; padding:8px; background:#0b1220; min-width:0; }}
    .col b {{ display:block; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }}
    .pill {{ display:inline-block; border:1px solid #475569; border-radius:999px; padding:1px 7px; color:#cbd5e1; font-size:12px; margin-top:4px; }}
    .table-wrap {{ overflow:auto; max-height:62vh; border-top:1px solid #273142; }}
    table {{ width:100%; border-collapse:collapse; font-size:13px; }}
    th, td {{ border-bottom:1px solid #273142; border-right:1px solid #1f2937; padding:7px 8px; text-align:left; vertical-align:top; max-width:380px; }}
    th {{ position:sticky; top:0; background:#172033; color:#cbd5e1; z-index:1; }}
    td {{ white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }}
    td:hover {{ white-space:normal; overflow:visible; background:#0b1220; }}
    .empty {{ padding:24px; color:#9aa4b2; }}
    .rel-list {{ display:flex; flex-wrap:wrap; gap:8px; }}
    .rel {{ border:1px solid #334155; border-radius:999px; padding:4px 9px; color:#cbd5e1; background:#0b1220; font-size:12px; }}
    tr.data-row {{ cursor:pointer; }}
    tr.data-row:hover td {{ background:#0b1220; }}
    .rc-overlay {{ display:none; position:fixed; inset:0; background:rgba(2,6,12,.72); z-index:50; padding:28px; overflow:auto; }}
    .rc-overlay.show {{ display:block; }}
    .rc-card {{ max-width:900px; margin:0 auto; background:#111827; border:1px solid #273142; border-radius:12px; padding:20px 22px 26px; box-shadow:0 24px 70px rgba(0,0,0,.5); }}
    .rc-head {{ display:flex; justify-content:space-between; align-items:flex-start; gap:16px; margin-bottom:16px; }}
    .rc-table {{ color:#60a5fa; font-size:12px; text-transform:uppercase; letter-spacing:.05em; }}
    .rc-title {{ margin:2px 0 0; font-size:22px; word-break:break-word; }}
    .rc-grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(220px,1fr)); gap:10px; margin-bottom:14px; }}
    .rc-field {{ border:1px solid #273142; border-radius:8px; background:#0b1220; padding:9px 11px; min-width:0; }}
    .rc-key {{ color:#9aa4b2; font-size:11px; text-transform:uppercase; letter-spacing:.04em; margin-bottom:3px; }}
    .rc-val {{ font-size:14px; word-break:break-word; }}
    .rc-block {{ margin-top:12px; }}
    .rc-pre {{ margin:4px 0 0; background:#0b1220; border:1px solid #273142; border-radius:8px; padding:12px; font-size:12.5px; line-height:1.5; white-space:pre-wrap; word-break:break-word; max-height:46vh; overflow:auto; }}
    @media (max-width: 820px) {{
      .layout {{ grid-template-columns:1fr; }}
      aside {{ border-right:0; border-bottom:1px solid #273142; max-height:42vh; }}
      .toolbar {{ grid-template-columns:1fr 1fr; }}
    }}
  </style>
</head>
<body>
<header>
  <div>
    <h1>Suite Data Browser</h1>
    <div class="muted">Read-only live table discovery on port 8790. Loaded {html.escape(refreshed_at)}.</div>
  </div>
  <div class="muted"><a href="/status">Status</a> · <a href="/api/data/tables">JSON</a></div>
</header>
<div class="layout">
  <aside>
    <div class="db-tabs">
      <button type="button" data-db="suite" class="active">Suite DB</button>
      <button type="button" data-db="twitter">X DB</button>
    </div>
    <input id="tableFilter" placeholder="Filter tables">
    <div id="tableList" class="table-list" style="margin-top:12px"></div>
  </aside>
  <main>
    <section class="panel">
      <div class="panel-head">
        <div>
          <h2 id="tableTitle">Pick a table</h2>
          <div id="tableMeta" class="muted">Tables load from live database metadata.</div>
        </div>
        <button type="button" id="refresh">Refresh</button>
      </div>
      <div class="panel-body">
        <div class="toolbar">
          <label><span class="muted">Search rows</span><input id="query" placeholder="LIKE search across text columns"></label>
          <label><span class="muted">Limit</span><select id="limit"><option>50</option><option>100</option><option>250</option><option>500</option></select></label>
          <label><span class="muted">Offset</span><input id="offset" type="number" min="0" value="0"></label>
          <button type="button" id="loadRows">Load rows</button>
        </div>
        <div id="schema" class="schema-grid"></div>
      </div>
      <div id="rows" class="table-wrap"><div class="empty">No table selected.</div></div>
    </section>
    <section class="panel">
      <div class="panel-head"><h2>Relationship Hints</h2><span class="muted">Shared column names, not declared foreign keys.</span></div>
      <div id="relationships" class="panel-body rel-list"></div>
    </section>
  </main>
</div>
<div id="rowCardOverlay" class="rc-overlay"><div class="rc-card" id="rowCardBody"></div></div>
<script>
const state = {{ db: "suite", tables: [], table: new URLSearchParams(location.search).get("table") || "", lastRows: [], lastColumns: [] }};
const tableList = document.getElementById("tableList");
const tableFilter = document.getElementById("tableFilter");
const tableTitle = document.getElementById("tableTitle");
const tableMeta = document.getElementById("tableMeta");
const schema = document.getElementById("schema");
const rows = document.getElementById("rows");
const relationships = document.getElementById("relationships");

function esc(value) {{
  return String(value ?? "").replace(/[&<>"']/g, ch => ({{"&":"&amp;","<":"&lt;",">":"&gt;","\\"":"&quot;","'":"&#39;"}}[ch]));
}}

async function json(url) {{
  const response = await fetch(url);
  if (!response.ok) throw new Error(await response.text());
  return response.json();
}}

function renderTables() {{
  const filter = tableFilter.value.trim().toLowerCase();
  const visible = state.tables.filter(t => t.name.toLowerCase().includes(filter));
  tableList.innerHTML = visible.map(t => `
    <button type="button" class="table-button ${{t.name === state.table ? "active" : ""}}" data-table="${{esc(t.name)}}">
      <span>${{esc(t.name)}}</span><span class="count">${{t.row_count}}</span>
    </button>
  `).join("") || `<div class="empty">No matching tables.</div>`;
  for (const button of tableList.querySelectorAll("button[data-table]")) {{
    button.addEventListener("click", () => loadTable(button.dataset.table));
  }}
}}

async function loadTables() {{
  tableList.innerHTML = `<div class="empty">Loading tables...</div>`;
  const payload = await json(`/api/data/tables?db=${{encodeURIComponent(state.db)}}`);
  state.tables = payload.tables || [];
  relationships.innerHTML = (payload.relationship_hints || []).map(r =>
    `<span class="rel">${{esc(r.left_table)}}.${{esc(r.column)}} -> ${{esc(r.right_table)}}.${{esc(r.column)}}</span>`
  ).join("") || `<span class="muted">No shared-column hints.</span>`;
  if (!state.table || !state.tables.some(t => t.name === state.table)) state.table = state.tables[0]?.name || "";
  renderTables();
  if (state.table) await loadTable(state.table);
}}

async function loadTable(name) {{
  state.table = name;
  renderTables();
  const params = new URLSearchParams({{
    db: state.db,
    table: name,
    q: document.getElementById("query").value,
    limit: document.getElementById("limit").value,
    offset: document.getElementById("offset").value || "0"
  }});
  rows.innerHTML = `<div class="empty">Loading rows...</div>`;
  const payload = await json(`/api/data/table?${{params.toString()}}`);
  tableTitle.textContent = `${{payload.db_label}} / ${{payload.table}}`;
  tableMeta.textContent = `${{payload.filtered_count}} shown from ${{payload.row_count}} rows · ${{payload.path}}`;
  schema.innerHTML = payload.columns.map(c => `
    <div class="col"><b>${{esc(c.name)}}</b><span class="pill">${{esc(c.type || "untyped")}}</span>${{c.pk ? " <span class='pill'>pk</span>" : ""}}${{c.notnull ? " <span class='pill'>not null</span>" : ""}}</div>
  `).join("");
  if (!payload.rows.length) {{
    rows.innerHTML = `<div class="empty">No rows for this query.</div>`;
    return;
  }}
  state.lastRows = payload.rows;
  state.lastColumns = payload.columns;
  rows.innerHTML = `<table><thead><tr>${{payload.columns.map(c => `<th>${{esc(c.name)}}</th>`).join("")}}</tr></thead><tbody>
    ${{payload.rows.map((row, i) => `<tr class="data-row" data-ridx="${{i}}">${{payload.columns.map(c => `<td title="${{esc(row[c.name])}}">${{esc(row[c.name])}}</td>`).join("")}}</tr>`).join("")}}
  </tbody></table>`;
  for (const tr of rows.querySelectorAll("tr.data-row")) {{
    tr.addEventListener("click", () => openRowCard(Number(tr.dataset.ridx)));
  }}
}}

function openRowCard(idx) {{
  const row = state.lastRows[idx];
  if (!row) return;
  const cols = state.lastColumns;
  // Long text / json columns get full-width blocks; short scalars sit in a tidy grid.
  const isLong = v => String(v ?? "").length > 80 || /^[\\[{{]/.test(String(v ?? "").trim());
  const scalars = cols.filter(c => !isLong(row[c.name]));
  const longs = cols.filter(c => isLong(row[c.name]));
  const fmt = (c) => {{
    let v = row[c.name];
    if (/_json$/.test(c.name)) {{ try {{ v = JSON.stringify(JSON.parse(v), null, 2); }} catch (e) {{}} }}
    return esc(v == null || v === "" ? "—" : v);
  }};
  const grid = scalars.map(c => `<div class="rc-field"><div class="rc-key">${{esc(c.name)}}</div><div class="rc-val">${{fmt(c)}}</div></div>`).join("");
  const blocks = longs.map(c => `<div class="rc-block"><div class="rc-key">${{esc(c.name)}}</div><pre class="rc-pre">${{fmt(c)}}</pre></div>`).join("");
  const title = esc(row.title || row[cols[0]?.name] || state.table);
  document.getElementById("rowCardBody").innerHTML =
    `<div class="rc-head"><div><div class="rc-table">${{esc(state.table)}}</div><h2 class="rc-title">${{title}}</h2></div>` +
    `<button type="button" id="rowCardClose">✕ Close</button></div>` +
    (grid ? `<div class="rc-grid">${{grid}}</div>` : "") + blocks;
  document.getElementById("rowCardOverlay").classList.add("show");
  document.getElementById("rowCardClose").addEventListener("click", closeRowCard);
}}

function closeRowCard() {{ document.getElementById("rowCardOverlay").classList.remove("show"); }}

for (const tab of document.querySelectorAll("[data-db]")) {{
  tab.addEventListener("click", async () => {{
    state.db = tab.dataset.db;
    state.table = "";
    document.querySelectorAll("[data-db]").forEach(item => item.classList.toggle("active", item === tab));
    await loadTables();
  }});
}}
tableFilter.addEventListener("input", renderTables);
document.getElementById("rowCardOverlay").addEventListener("click", e => {{ if (e.target.id === "rowCardOverlay") closeRowCard(); }});
document.addEventListener("keydown", e => {{ if (e.key === "Escape") closeRowCard(); }});
document.getElementById("refresh").addEventListener("click", loadTables);
document.getElementById("loadRows").addEventListener("click", () => state.table && loadTable(state.table));
document.getElementById("query").addEventListener("keydown", event => {{ if (event.key === "Enter" && state.table) loadTable(state.table); }});
loadTables().catch(error => {{
  rows.innerHTML = `<div class="empty">${{esc(error.message)}}</div>`;
}});
</script>
</body>
</html>"""


def _data_db_config(alias: str) -> dict[str, Any] | None:
    configs = {
        "suite": {"label": "Suite DB", "path": database_path(), "ensure": True},
        "twitter": {"label": "X DB", "path": TWIT_DB, "ensure": False},
    }
    return configs.get(alias)


def _quote_identifier(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def _sqlite_readonly_connect(path: Path) -> sqlite3.Connection:
    uri = f"file:{path.resolve()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=30, factory=ClosingConnection)
    conn.row_factory = sqlite3.Row
    return conn


def _data_tables(conn, pg: bool = False) -> list[dict[str, Any]]:
    if pg:
        rows = conn.execute(
            "SELECT tablename AS name, 'table' AS type FROM pg_tables WHERE schemaname='public' "
            "ORDER BY name"
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT name, type
            FROM sqlite_master
            WHERE type IN ('table', 'view') AND name NOT LIKE 'sqlite_%'
            ORDER BY name
            """
        ).fetchall()
    tables = []
    for row in rows:
        name = str(row["name"])
        count_sql = f"SELECT COUNT(*) FROM {_quote_identifier(name)}"
        try:
            row_count = int(conn.execute(count_sql).fetchone()[0])
        except suite_db.db_errors():
            row_count = 0
        tables.append({"name": name, "type": row["type"], "row_count": row_count, "system": name.startswith("search_documents_fts")})
    return tables


def _data_columns(conn, table: str) -> list[dict[str, Any]]:
    # PRAGMA table_info works on SQLite and is translated to information_schema by the
    # suite_db adapter on Postgres. (table_xinfo's hidden-column handling isn't needed
    # here — the product/projection tables have no hidden/generated columns.)
    columns = []
    for row in conn.execute(f"PRAGMA table_info({_quote_identifier(table)})"):
        columns.append(
            {
                "name": row["name"],
                "type": row["type"],
                "notnull": bool(row["notnull"]),
                "default": row["dflt_value"],
                "pk": int(row["pk"] or 0),
            }
        )
    return columns


def _data_relationship_hints(conn: sqlite3.Connection, table_names: list[str]) -> list[dict[str, str]]:
    by_column: dict[str, list[str]] = {}
    for table in table_names:
        for column in _data_columns(conn, table):
            name = str(column["name"])
            if name.endswith("_json") or name in {"id", "payload_json", "freshness_json", "detail", "title"}:
                continue
            by_column.setdefault(name, []).append(table)
    hints = []
    for column, tables in sorted(by_column.items()):
        if len(tables) < 2:
            continue
        for index, left in enumerate(tables):
            for right in tables[index + 1 :]:
                hints.append({"column": column, "left_table": left, "right_table": right})
                if len(hints) >= 40:
                    return hints
    return hints


def data_tables_payload(params: dict[str, list[str]]) -> tuple[int, dict[str, Any]]:
    alias = (params.get("db") or ["suite"])[0]
    config = _data_db_config(alias)
    if not config:
        return 400, {"error": "unknown db", "allowed": ["suite", "twitter"]}
    if config["ensure"]:
        ensure_database()
    pg = alias == "suite" and suite_db.is_postgres()
    path = Path(config["path"])
    if not pg and not path.exists():
        return 404, {"error": "database missing", "path": _relative(path)}
    conn = suite_db.connect_postgres() if pg else _sqlite_readonly_connect(path)
    with conn:
        tables = _data_tables(conn, pg=pg)
        return 200, {
            "schema_version": "suite-data-browser-v1",
            "db": alias,
            "db_label": "Suite DB (Postgres)" if pg else config["label"],
            "path": f"postgres://{suite_db.config()['postgres']['dbname']}" if pg else _relative(path),
            "source_label": CHILD_SOURCE_LABEL if alias == "suite" else "source: external/source database",
            "surface_kind": "admin/source-detail table browser",
            "read_contract": PRODUCT_READ_CONTRACT,
            "tables": tables,
            "relationship_hints": _data_relationship_hints(conn, [table["name"] for table in tables if not table["system"]]),
        }


def data_table_payload(params: dict[str, list[str]]) -> tuple[int, dict[str, Any]]:
    alias = (params.get("db") or ["suite"])[0]
    table = (params.get("table") or [""])[0]
    query = (params.get("q") or [""])[0].strip()
    limit = min(500, max(1, _int_param(params, "limit", 50)))
    offset = max(0, _int_param(params, "offset", 0))
    config = _data_db_config(alias)
    if not config:
        return 400, {"error": "unknown db", "allowed": ["suite", "twitter"]}
    if config["ensure"]:
        ensure_database()
    pg = alias == "suite" and suite_db.is_postgres()
    path = Path(config["path"])
    if not pg and not path.exists():
        return 404, {"error": "database missing", "path": _relative(path)}
    conn = suite_db.connect_postgres() if pg else _sqlite_readonly_connect(path)
    with conn:
        table_names = {item["name"] for item in _data_tables(conn, pg=pg)}
        if table not in table_names:
            return 404, {"error": "unknown table", "table": table}
        columns = _data_columns(conn, table)
        if not columns:
            return 404, {"error": "table has no visible columns", "table": table}
        table_sql = _quote_identifier(table)
        where = ""
        values: list[Any] = []
        if query:
            text_columns = [column["name"] for column in columns if not str(column["type"]).upper().startswith(("BLOB",))]
            clauses = [f"CAST({_quote_identifier(column)} AS TEXT) LIKE ?" for column in text_columns]
            where = " WHERE " + " OR ".join(clauses)
            values = [f"%{query}%"] * len(clauses)
        row_count = int(conn.execute(f"SELECT COUNT(*) FROM {table_sql}").fetchone()[0])
        filtered_count = int(conn.execute(f"SELECT COUNT(*) FROM {table_sql}{where}", values).fetchone()[0])
        select_sql = f"SELECT * FROM {table_sql}{where} LIMIT ? OFFSET ?"
        result_rows = []
        for row in conn.execute(select_sql, values + [limit, offset]).fetchall():
            clean = {}
            for key in row.keys():
                value = row[key]
                if isinstance(value, bytes):
                    clean[key] = f"<blob {len(value)} bytes>"
                else:
                    clean[key] = value
            result_rows.append(clean)
        return 200, {
            "schema_version": "suite-data-browser-table-v1",
            "db": alias,
            "db_label": "Suite DB (Postgres)" if pg else config["label"],
            "path": f"postgres://{suite_db.config()['postgres']['dbname']}" if pg else _relative(path),
            "table": table,
            "source_label": PRODUCT_SOURCE_LABEL if alias == "suite" and table == "palimpsest" else CHILD_SOURCE_LABEL,
            "surface_kind": "product father table" if alias == "suite" and table == "palimpsest" else "admin/source-detail table",
            "child_read_exception": "" if alias == "suite" and table == "palimpsest" else "Direct table read is an internal/admin exception; product projections should prefer palimpsest father rows.",
            "read_contract": PRODUCT_READ_CONTRACT,
            "columns": columns,
            "row_count": row_count,
            "filtered_count": filtered_count,
            "limit": limit,
            "offset": offset,
            "rows": result_rows,
        }


def data_relationships_payload() -> tuple[int, dict[str, Any]]:
    ensure_database()
    path = database_path()
    if not path.exists():
        return 404, {"error": "database missing", "path": _relative(path)}
    with _sqlite_readonly_connect(path) as conn:
        tables = [table for table in _data_tables(conn) if not table["system"]]
        return 200, {
            "schema_version": "suite-data-relationships-v1",
            "db": "suite",
            "db_label": "Suite DB",
            "path": _relative(path),
            "source_label": CHILD_SOURCE_LABEL,
            "surface_kind": "admin/source-detail relationship browser",
            "tables": tables,
            "relationship_hints": _data_relationship_hints(conn, [table["name"] for table in tables]),
        }


def annotation_overview_payload(_params: dict[str, list[str]] | None = None) -> dict[str, Any]:
    started = time.perf_counter()
    connect_started = time.perf_counter()
    with db_connect() as conn:
        connect_ms = _elapsed_ms(connect_started)
        overview_started = time.perf_counter()
        payload = ann.overview(conn)
    payload["latency"] = {
        "total_ms": _elapsed_ms(started),
        "db_connect_ms": connect_ms,
        "overview_query_ms": _elapsed_ms(overview_started),
        "source": "read_api.annotation_overview_payload",
    }
    return with_product_source_metadata(
        payload,
        "annotation father overview",
        source_detail="Annotation overview counts and packets are selected from Palimpsest father rows; per-lane detail may resolve bounded media/evidence refs.",
    )


def cached_annotation_overview_payload(params: dict[str, list[str]]) -> dict[str, Any]:
    return runtime_optional.redis_read_through_json(
        route="/api/annotation/overview",
        namespace="read_api.annotation.overview",
        version="suite-annotation-overview-v1",
        params=params,
        key_params={},
        ttl_seconds=_redis_route_cache_ttl_seconds("ANNOTATION_OVERVIEW", 60, maximum=300),
        source="annotation father overview",
        source_label=PRODUCT_SOURCE_LABEL,
        freshness_token=lambda _params: _redis_freshness_token("annotation-overview", *_cache_freshness_paths("/api/annotation/overview", _params)),
        live_builder=annotation_overview_payload,
    )


def annotation_preview_payload(params: dict[str, list[str]]) -> tuple[int, dict[str, Any]]:
    started = time.perf_counter()
    type_key = (params.get("type") or [""])[0]
    if type_key not in ann.LANES:
        return 400, {"error": "unknown type", "type": type_key}
    payload = ann.preview(type_key)
    payload["latency"] = {"total_ms": _elapsed_ms(started), "source": "read_api.annotation_preview_payload"}
    return 200, payload


def _annotation_child_has_mother(child: dict[str, Any]) -> bool:
    """A child row is mother/father-findable when it carries its row-type registry id
    and a resolvable mother_registry.registry_id (the suite_data_registry mother row)."""
    meta = _json_payload(child.get("metadata_json"), {})
    if not isinstance(meta, dict):
        return False
    mother = meta.get("mother_registry") if isinstance(meta.get("mother_registry"), dict) else {}
    return bool(str(meta.get("row_type_registry_id") or "").strip()) and bool(str(mother.get("registry_id") or "").strip())


def annotation_packet_preview_payload(params: dict[str, list[str]]) -> tuple[int, dict[str, Any]]:
    started = time.perf_counter()
    type_key = (params.get("type") or [""])[0]
    if type_key not in ann.LANES:
        return 400, {"error": "unknown type", "type": type_key}
    L = ann.LANES[type_key]
    exact_row_id = str((params.get("row_id") or params.get("palimpsest_id") or [""])[0] or "").strip()
    # For charts/maps the image IS the content: prefer the most-recent pending row that
    # resolves to a real still image; video-only rows must not be the first preview.
    image_first = type_key in {"charts", "maps"}
    scanned = 0
    video_only = 0
    packet_ms = 0.0
    chosen: tuple[dict[str, Any], dict[str, Any], list[str]] | None = None
    fallback: tuple[dict[str, Any], dict[str, Any], list[str]] | None = None
    with db_connect() as conn:
        profile = ann.effective_profile(conn, type_key)
        if exact_row_id:
            row = conn.execute(
                "SELECT palimpsest_id, title, happened_at FROM palimpsest WHERE kind=? AND palimpsest_id=?",
                (L["kind"], exact_row_id),
            ).fetchone()
            rows = [row] if row else []
        else:
            rows = conn.execute(
                "SELECT palimpsest_id, title, happened_at FROM palimpsest "
                "WHERE kind=? AND annotation_json='{}' ORDER BY happened_at DESC LIMIT ?",
                (L["kind"], 48),
            ).fetchall()
        for row in rows:
            if row is None:
                continue
            rd = dict(row) if isinstance(row, dict) else {
                "palimpsest_id": row[0], "title": row[1], "happened_at": row[2]}
            scanned += 1
            pstart = time.perf_counter()
            try:
                packet = ann.build_packet(conn, str(rd["palimpsest_id"]), type_key)
            except Exception:
                continue
            packet_ms += _elapsed_ms(pstart)
            resolved = [ref for ref in (_resolve_annotation_image_ref(x) for x in (packet.get("media_refs") or [])) if ref]
            if fallback is None:
                fallback = (rd, packet, resolved)
            if exact_row_id or resolved or not image_first:
                chosen = (rd, packet, resolved)
                break
            video_only += 1
        if chosen is None:
            chosen = fallback
    if chosen is None:
        blocker = "row_not_found" if exact_row_id else "no_pending_rows"
        detail = f"no row {exact_row_id} for lane {type_key}" if exact_row_id else "no unannotated rows for this lane"
        return 200, {
            "schema_version": "suite-annotation-packet-preview-v1",
            "type": type_key, "target": {}, "model": L["model"],
            "preflight": {"ready": False, "blocker": blocker,
                          "checks": [{"check": "pending_rows_exist", "ok": False,
                                      "detail": detail}]},
            "latency": {"total_ms": _elapsed_ms(started), "packet_build_ms": round(packet_ms, 2),
                        "source": "read_api.annotation_packet_preview_payload"},
        }
    row_dict, packet, media_refs = chosen
    ev = packet.get("evidence_counts") if isinstance(packet.get("evidence_counts"), dict) else {}
    source_packet = packet.get("source_packet") if isinstance(packet.get("source_packet"), dict) else {}
    source_provenance = source_packet.get("provenance") if isinstance(source_packet.get("provenance"), dict) else {}
    source_identity = source_packet.get("identity") if isinstance(source_packet.get("identity"), dict) else {}
    source_hashes = source_packet.get("hashes") if isinstance(source_packet.get("hashes"), dict) else {}
    source_artifacts = source_packet.get("artifacts") if isinstance(source_packet.get("artifacts"), dict) else {}
    raw_refs = packet.get("raw_evidence_refs") if isinstance(packet.get("raw_evidence_refs"), list) else []
    refs_with_mother = sum(1 for r in raw_refs if isinstance(r, dict) and str(r.get("mother_registry_id") or "").strip())
    mother_ok = bool(str(packet.get("mother_registry_id") or "").strip()) and (not raw_refs or refs_with_mother == len(raw_refs))
    child_counts = Counter(str(r.get("row_type") or "unknown") for r in raw_refs if isinstance(r, dict))
    # --- pre-data check (must pass before any paid run) -------------------------------
    openrouter_key_present = bool(ann._openrouter_api_key())
    gemini_key_present = bool(ann._gemini_api_key())
    provider_key_present = bool(openrouter_key_present)
    estimated_next_usd = ann._estimate_openrouter_cost(  # type: ignore[attr-defined]
        str(profile.get("model") or L["model"] or ""),
        {
            "input_tokens": packet.get("token_estimate", 0),
            "output_tokens": ann._max_output_tokens(type_key),  # type: ignore[attr-defined]
            "image_count": min(ann.MAX_MODEL_IMAGES, len(packet.get("media_refs") or [])),
        },
    )
    spend_summary = ann.ledger_summary()
    cap_under = ann.cap_ok(estimated_next_usd)
    prompt_text = str(profile.get("prompt") or "")
    lane_fields = profile.get("fields", []) or []
    fields_ok = set(lane_fields).issubset(set(L["fields"]))
    identity_ok = all(str(packet.get(f) or "").strip() for f in
                      ("row_id", "row_type", "source_type", "data_id", "mother_registry_id", "father_id"))
    source_packet_ok = bool(source_packet) and bool(source_provenance.get("source_record_id") or source_identity.get("data_id")) and bool(source_identity.get("father_id"))
    one_row = int(ev.get("logical_item_count") or 0) == 1
    media_ok = bool(media_refs) if image_first else True
    media_detail = (f"{len(media_refs)} image(s) resolved" if media_ok
                    else f"no resolvable still image (scanned {scanned} pending, {video_only} video-only)")
    preflight_checks = [
        {"check": "one_canonical_row", "ok": one_row,
         "detail": f"logical_item_count={ev.get('logical_item_count')} — evidence nested, not separate rows"},
        {"check": "father_row_exists", "ok": bool(packet.get("father_id")), "detail": str(packet.get("father_id") or "")},
        {"check": "canonical_identity_complete", "ok": identity_ok,
         "detail": f"type={packet.get('row_type')} · source={packet.get('source_type')} · data_id={packet.get('data_id')} · mother={packet.get('mother_registry_id')}"},
        {"check": "dense_source_packet", "ok": source_packet_ok,
         "detail": f"lanes={', '.join(source_provenance.get('source_lane_ids') or []) or '-'} · providers={', '.join(source_provenance.get('source_providers') or []) or '-'} · hashes={len(source_hashes.get('child_content_hashes') or [])}"},
        {"check": "evidence_refs_have_mother_ids", "ok": mother_ok,
         "detail": f"{refs_with_mother}/{len(raw_refs)} nested evidence refs carry mother registry ids"},
        {"check": "media_resolves", "ok": media_ok, "detail": media_detail},
        {"check": "prompt_present", "ok": bool(prompt_text), "detail": f"{len(prompt_text)} chars"},
        {"check": "output_fields_lane_owned", "ok": fields_ok, "detail": ", ".join(lane_fields)},
        {"check": "annotation_provider_present", "ok": provider_key_present,
         "detail": (
             "OpenRouter configured" if openrouter_key_present
             else "set a Suite OpenRouter key"
         )},
        {"check": "spend_cap_ok", "ok": cap_under,
         "detail": f"cap ${ann.spend_cap_usd():.2f} · spent ${float(spend_summary.get('total') or 0):.6f} · next estimate ${estimated_next_usd:.6f}"},
        {"check": "real_only_writer", "ok": True, "detail": "mock/dry_run disabled; by:mock never written"},
    ]
    ready = all(c["ok"] for c in preflight_checks)
    blocker = "" if ready else "; ".join(c["check"] for c in preflight_checks if not c["ok"])
    packet_for_model = _compact_annotation_packet(packet)
    return 200, {
        "schema_version": "suite-annotation-packet-preview-v2",
        "type": type_key,
        "target": row_dict,
        "model": profile.get("model"),
        "prompt": {"system": ann.PROMPT_ENVELOPE, "lane": prompt_text},
        "preflight": {"ready": ready, "blocker": blocker, "checks": preflight_checks},
        "canonical_identity": {f: packet.get(f) for f in ann.CANONICAL_IDENTITY_FIELDS},
        "output_contract": {
            "fixed_envelope_keys": list(ann.ENVELOPE_KEYS),
            "label_field": L.get("label_field", "type"),
            "label_vocab": list(L.get("label_vocab", [])),
            "label_policy": _annotation_label_policy(type_key),
            "tag_policy": f"dense, evidence-grounded tags capped at {ann.ENVELOPE_LIMITS['tags_max']}",
            "entity_policy": "{kind,value} pairs grounded in the canonical row",
            "common_enrichment_fields": list(ann.COMMON_ENRICHMENT_FIELDS),
            "lane_fields": lane_fields,
            "relationship_policy": "not built in annotation; blocked until review",
            "row_contract": "one logical item = one canonical row; comments/links/metrics nested",
            "source_packet_policy": "source_packet carries provenance, lane/provider, ids, timestamps, hashes, artifacts, and lane-specific detail for meeting/aichat rows",
            "quality_gate": (
                "x-v1 media rows must include annotation_version, extracted_text, "
                "media_descriptions, media_ocr, evidence_summary, visual_detail_score, "
                "packet_coverage_score; shallow outputs are rejected before write"
                if type_key == "x" else ""
            ),
        },
        "packet_summary": {
            "father_id": packet.get("father_id"),
            "row_type": packet.get("row_type"),
            "source_type": packet.get("source_type"),
            "kind": packet.get("source_type"),  # back-compat alias
            "source_lane_id": ", ".join((source_provenance.get("source_lane_ids") or [])[:3]),
            "source_provider": ", ".join((source_provenance.get("source_providers") or [])[:3]),
            "content_hash": ", ".join((source_hashes.get("child_content_hashes") or source_hashes.get("parent_content_hashes") or [])[:2]),
            "artifact_path_count": len(source_artifacts.get("artifact_paths") or []) if isinstance(source_artifacts.get("artifact_paths"), list) else 0,
            "logical_item_count": int(ev.get("logical_item_count") or 1),
            "evidence_ref_count": int(ev.get("raw_evidence_ref_count") or len(raw_refs)),
            "child_evidence_rows": int(ev.get("child_evidence_rows") or len(raw_refs)),
            "media_ref_count": int(ev.get("media_ref_count") or len(media_refs)),
            "external_ref_count": int(ev.get("external_ref_count") or 0),
            "raw_evidence_ref_count": int(ev.get("raw_evidence_ref_count") or len(raw_refs)),
            "nested_comment_count": int(ev.get("nested_comment_count") or 0),
            "child_counts": dict(sorted(child_counts.items())),
            "media_refs": media_refs,
            "token_estimate": packet.get("token_estimate", 0),
            "has_mother_registry": mother_ok,
            "scanned_pending": scanned,
            "video_only_pending": video_only,
        },
        "packet_for_model": packet_for_model,
        "latency": {
            "total_ms": _elapsed_ms(started),
            "packet_build_ms": round(packet_ms, 2),
            "source": "read_api.annotation_packet_preview_payload",
        },
    }


def _annotation_label_policy(type_key: str) -> str:
    """Single source of truth: the controlled label vocab declared on the lane."""
    lane = ann.LANES.get(type_key, {})
    vocab = lane.get("label_vocab") or []
    field = lane.get("label_field", "type")
    if vocab:
        return f"{field}: exactly one of {', '.join(vocab)}"
    return "lane-owned class label"


def _compact_annotation_packet(packet: dict[str, Any]) -> dict[str, Any]:
    """Compact view of the ONE canonical row that goes to the model (evidence nested)."""
    out: dict[str, Any] = {}
    for key in ("row_id", "row_type", "source_type", "source_id", "source_uri", "data_id",
                "mother_registry_id", "father_id", "title_or_entity", "source_created_at",
                "source_packet", "text_body", "metadata_json", "media_refs", "external_refs",
                "evidence_counts", "token_estimate"):
        if key in packet:
            out[key] = _truncate_packet_value(packet[key])
    raw_refs = packet.get("raw_evidence_refs") if isinstance(packet.get("raw_evidence_refs"), list) else []
    out["raw_evidence_refs_preview"] = [_truncate_packet_value(item) for item in raw_refs[:6]]
    out["raw_evidence_refs_total"] = len(raw_refs)
    return out


def _truncate_packet_value(value: Any, *, depth: int = 0) -> Any:
    if isinstance(value, str):
        return value[:1200] + ("...[truncated]" if len(value) > 1200 else "")
    if isinstance(value, list):
        return [_truncate_packet_value(item, depth=depth + 1) for item in value[:10]]
    if isinstance(value, dict):
        if depth > 3:
            return {str(k): _truncate_packet_value(v, depth=depth + 1) for k, v in list(value.items())[:12]}
        return {str(k): _truncate_packet_value(v, depth=depth + 1) for k, v in list(value.items())[:30]}
    return value


def _annotation_version_metadata(annotation: dict[str, Any], palimpsest_id: str) -> dict[str, Any]:
    """UI/API version metadata derived from the current annotation envelope.

    First-pass annotations do not have historical `versions[]` yet, but they are
    still versioned rows: the current annotation is version 1. This is response
    metadata only; it does not rewrite `palimpsest.annotation_json`.
    """
    if not isinstance(annotation, dict):
        annotation = {}
    fields = annotation.get("fields") if isinstance(annotation.get("fields"), dict) else {}
    history = [item for item in (annotation.get("versions") or []) if isinstance(item, dict)]
    annotation_version = str(
        fields.get("annotation_version")
        or annotation.get("annotation_version")
        or annotation.get("version")
        or annotation.get("v")
        or "unversioned"
    )
    try:
        version_count = int(annotation.get("version_count") or 0)
    except (TypeError, ValueError):
        version_count = 0
    if version_count <= 0:
        version_count = len(history) + 1
    basis = json.dumps(
        {
            "palimpsest_id": palimpsest_id,
            "annotation_version": annotation_version,
            "at": annotation.get("versioned_at") or annotation.get("at"),
            "by": annotation.get("by"),
            "model": annotation.get("model"),
            "gist": annotation.get("gist"),
            "run_id": annotation.get("run_id") or "",
        },
        sort_keys=True,
        default=str,
    )
    current_version_id = str(annotation.get("version_id") or annotation.get("current_version_id") or "")
    if not current_version_id:
        current_version_id = "annver_" + hashlib.sha1(basis.encode("utf-8")).hexdigest()[:20]
    current_versioned_at = str(annotation.get("versioned_at") or annotation.get("at") or "")
    current_run_id = str(annotation.get("run_id") or "")
    history_summary = []
    for index, item in enumerate(history[-20:]):
        old_fields = item.get("fields") if isinstance(item.get("fields"), dict) else {}
        old_version = str(old_fields.get("annotation_version") or item.get("annotation_version") or item.get("version") or item.get("v") or "unknown")
        old_basis = json.dumps(
            {
                "palimpsest_id": palimpsest_id,
                "annotation_version": old_version,
                "at": item.get("versioned_at") or item.get("at"),
                "by": item.get("by"),
                "model": item.get("model"),
                "gist": item.get("gist"),
                "run_id": item.get("run_id") or "",
            },
            sort_keys=True,
            default=str,
        )
        history_summary.append({
            "index": index + 1,
            "version_id": str(item.get("version_id") or "annver_" + hashlib.sha1(old_basis.encode("utf-8")).hexdigest()[:20]),
            "annotation_version": old_version,
            "at": item.get("versioned_at") or item.get("at") or "",
            "run_id": item.get("run_id") or "",
            "by": item.get("by") or "",
            "model": item.get("model") or "",
            "gist": item.get("gist") or "",
            "confidence": item.get("confidence"),
        })
    return {
        "schema_version": "suite-annotation-version-metadata-v1",
        "annotation_version": annotation_version,
        "current_version_id": current_version_id,
        "current_run_id": current_run_id,
        "current_versioned_at": current_versioned_at,
        "version_count": version_count,
        "history_count": len(history),
        "has_history": bool(history),
        "versions": history_summary,
    }


def cached_annotation_rows_payload(params: dict[str, list[str]]) -> tuple[int, dict[str, Any]]:
    # Bypass cache for unknown types (let the live path produce its own 400) and for
    # run_id-scoped lookups (an active run's progress must never read stale/cached rows).
    type_key = (params.get("type") or [""])[0]
    run_id = (params.get("run_id") or [""])[0].strip()
    if type_key not in ann.LANES or run_id:
        return annotation_rows_payload(params)
    payload = runtime_optional.redis_read_through_json(
        route="/api/annotation/rows",
        namespace="read_api.annotation.rows",
        version="suite-annotation-rows-v1",
        params=params,
        ttl_seconds=_redis_route_cache_ttl_seconds("ANNOTATION_ROWS", 60, maximum=300),
        source="annotation father rows",
        source_label=PRODUCT_SOURCE_LABEL,
        freshness_token=lambda _params: _redis_freshness_token("annotation-rows", *_cache_freshness_paths("/api/annotation/rows", _params)),
        live_builder=lambda p: annotation_rows_payload(p)[1],
    )
    return 200, payload


def annotation_rows_payload(params: dict[str, list[str]]) -> tuple[int, dict[str, Any]]:
    started = time.perf_counter()
    type_key = (params.get("type") or [""])[0]
    run_id = (params.get("run_id") or [""])[0].strip()
    raw_limit = max(1, int((params.get("limit") or ["20"])[0]))
    offset = max(0, _int_param(params, "offset", 0))
    detail = str((params.get("detail") or [""])[0]).lower() in {"1", "true", "yes", "full"}
    limit = min(ANNOTATION_ROWS_MAX_LIMIT if detail else ANNOTATION_ROWS_COMPACT_MAX_LIMIT, raw_limit)
    if type_key not in ann.LANES:
        return 400, {"error": "unknown type", "type": type_key}
    kind = ann.LANES[type_key]["kind"]
    cols = ("palimpsest_id", "title", "happened_at", "annotation_json", "source_path", "metadata_json", "events_json")
    query_ms = 0.0
    media_ms = 0.0
    packet_ms = 0.0
    packet_fetches = 0
    media_ref_count = 0
    with db_connect() as conn:
        query_started = time.perf_counter()
        run_status = ann.run_status(run_id) if run_id else {}
        total_available = 0
        if run_id:
            all_run_rows = run_status.get("row_ids") or []
            run_rows = all_run_rows[offset:offset + limit]
            total_available = int(run_status.get("completed_rows") or len(run_status.get("row_ids") or []))
            if run_rows:
                run_order = {str(pid): i for i, pid in enumerate(run_rows)}
                placeholders = ",".join("?" for _ in run_rows)
                rows = conn.execute(
                    "SELECT palimpsest_id, title, happened_at, annotation_json, source_path, metadata_json, events_json "
                    f"FROM palimpsest WHERE kind=? AND palimpsest_id IN ({placeholders}) "
                    "ORDER BY happened_at DESC LIMIT ?",
                    (kind, *run_rows, limit),
                ).fetchall()
                rows = sorted(rows, key=lambda r: run_order.get(str(r["palimpsest_id"]), len(run_order)))
            else:
                rows = []
        else:
            total_available = int(conn.execute(
                "SELECT COUNT(*) AS c FROM palimpsest WHERE kind=? AND annotation_json <> '{}'",
                (kind,),
            ).fetchone()["c"] or 0)
            rows = conn.execute(
                "SELECT palimpsest_id, title, happened_at, annotation_json, source_path, metadata_json, events_json "
                "FROM palimpsest WHERE kind=? AND annotation_json <> '{}' "
                "ORDER BY happened_at DESC LIMIT ? OFFSET ?",
                (kind, limit, offset),
            ).fetchall()
        query_ms = _elapsed_ms(query_started)
        out = []
        for r in rows:
            d = dict(r) if isinstance(r, dict) else {k: r[i] for i, k in enumerate(cols)}
            try:
                full_annobj = json.loads(d.get("annotation_json") or "{}")
            except Exception:
                full_annobj = {}
            versioning = _annotation_version_metadata(full_annobj if isinstance(full_annobj, dict) else {}, str(d.get("palimpsest_id") or ""))
            annobj = full_annobj if isinstance(full_annobj, dict) else {}
            if not detail:
                annobj = _compact_annotation_value(annobj)
            if isinstance(annobj, dict):
                annobj.setdefault("annotation_version", versioning["annotation_version"])
                annobj.setdefault("current_version_id", versioning["current_version_id"])
                annobj.setdefault("version_id", versioning["current_version_id"])
                annobj.setdefault("run_id", versioning.get("current_run_id") or "")
                annobj.setdefault("versioned_at", versioning.get("current_versioned_at") or "")
                annobj.setdefault("version_count", versioning["version_count"])
                annobj.setdefault("versions", versioning["versions"])
            meta = _json_payload(d.get("metadata_json"), {})
            telemetry = meta.get("annotation_telemetry") if isinstance(meta, dict) else {}
            telemetry = telemetry if isinstance(telemetry, dict) else {}
            event_rows = _json_payload(d.get("events_json"), [])
            annotation_events = [
                item for item in (event_rows if isinstance(event_rows, list) else [])
                if isinstance(item, dict) and str(item.get("event_type") or "").startswith("llm.annotation.")
            ][-10:]
            media_started = time.perf_counter()
            media_refs = _annotation_media_refs(d, [])
            media_ms += _elapsed_ms(media_started)
            if not media_refs:
                packet_fetches += 1
                packet_started = time.perf_counter()
                packet_refs: list[str] = []
                try:
                    packet_refs = ann.build_packet(conn, str(d["palimpsest_id"]), type_key).get("media_refs", [])
                except Exception:
                    packet_refs = []
                packet_ms += _elapsed_ms(packet_started)
                media_refs = _annotation_media_refs(d, packet_refs)
            media_ref_count += len(media_refs)
            out.append({"palimpsest_id": d["palimpsest_id"], "title": d["title"],
                        "happened_at": d["happened_at"], "annotation": annobj,
                        "versioning": versioning,
                        "source_path": d.get("source_path"), "media": media_refs,
                        "annotation_telemetry": telemetry,
                        "annotation_events": annotation_events})
    return 200, {"schema_version": "suite-annotation-rows-v1", "type": type_key,
                 "source_label": PRODUCT_SOURCE_LABEL,
                 "surface_kind": "annotation review father rows",
                 "compact": not detail,
                 "detail_endpoint": "/api/annotation/rows?detail=1",
                 "read_contract": PRODUCT_READ_CONTRACT,
                 "viewer_columns": ann.LANES[type_key]["viewer_columns"], "rows": out,
                 "latency": {
                     "total_ms": _elapsed_ms(started),
                     "query_ms": query_ms,
                     "media_ref_ms": round(media_ms, 2),
                     "packet_fallback_ms": round(packet_ms, 2),
                     "packet_fallbacks": packet_fetches,
                     "row_count": len(out),
                     "total_available": total_available,
                     "has_more": bool(offset + len(out) < total_available),
                     "limit": limit,
                     "offset": offset,
                     "requested_limit": raw_limit,
                     "max_limit": ANNOTATION_ROWS_MAX_LIMIT if detail else ANNOTATION_ROWS_COMPACT_MAX_LIMIT,
                     "detail": detail,
                     "run_id": run_id,
                     "run_completed_rows": int(run_status.get("completed_rows") or 0) if run_id else 0,
                     "run_failed_rows": int(run_status.get("failed_rows") or 0) if run_id else 0,
                     "media_refs": media_ref_count,
                     "versioned_rows": sum(1 for row in out if int((row.get("versioning") or {}).get("version_count") or 0) >= 1),
                     "source": "read_api.annotation_rows_payload",
                 }}


def annotation_run_status_payload(params: dict[str, list[str]]) -> tuple[int, dict[str, Any]]:
    run_id = (params.get("run_id") or [""])[0].strip()
    if not run_id:
        return 400, {"error": "run_id is required"}
    return 200, ann.run_status(run_id)


def annotation_reannotation_candidates_payload(params: dict[str, list[str]]) -> tuple[int, dict[str, Any]]:
    type_key = (params.get("type") or [""])[0].strip()
    mode = (params.get("mode") or ["stale"])[0].strip()
    limit = max(0, _int_param(params, "limit", 200))
    if limit and limit > 5000:
        limit = 5000
    target_version = (params.get("target_version") or params.get("annotation_version") or [ann.X_PROMPT_VERSION])[0].strip()
    try:
        confidence_below = float((params.get("confidence_below") or [str(ann.WEAK_CONFIDENCE_DEFAULT)])[0])
    except ValueError:
        confidence_below = ann.WEAK_CONFIDENCE_DEFAULT
    try:
        with db_connect() as conn:
            payload = ann.select_reannotation_candidates(
                conn,
                type_key,
                mode=mode,
                limit=limit,
                confidence_below=confidence_below,
                target_version=target_version,
            )
    except ValueError as exc:
        return 400, {"error": str(exc)}
    return 200, payload


def annotation_runs_payload(params: dict[str, list[str]]) -> tuple[int, dict[str, Any]]:
    started = time.perf_counter()
    limit = max(1, min(100, _int_param(params, "limit", 20)))
    events_by_run: dict[str, list[dict[str, Any]]] = {}
    path = getattr(ann, "RUN_LEDGER_PATH", None)
    if path and Path(path).exists():
        for raw in Path(path).read_text(encoding="utf-8").splitlines():
            try:
                event = json.loads(raw)
            except Exception:
                continue
            run_id = str(event.get("run_id") or "").strip()
            if not run_id:
                continue
            events_by_run.setdefault(run_id, []).append(event)
    rows: list[dict[str, Any]] = []
    for run_id, events in events_by_run.items():
        last = events[-1] if events else {}
        first = events[0] if events else {}
        status = ann.run_status(run_id)
        row_status = "stale" if status.get("stale") else ("complete" if status.get("complete") else "running")
        rows.append({
            "run_id": run_id,
            "type": status.get("type") or first.get("type") or "",
            "mode": status.get("mode") or first.get("mode") or "",
            "status": row_status,
            "last_event": status.get("last_event") or last.get("event") or "",
            "created_at": first.get("ts") or "",
            "updated_at": status.get("last_ts") or last.get("ts") or "",
            "planned_rows": int(status.get("planned_rows") or 0),
            "completed_rows": int(status.get("completed_rows") or 0),
            "failed_rows": int(status.get("failed_rows") or 0),
            "spend_usd": float(status.get("spend_usd") or 0.0),
            "blocked_reason": status.get("blocked_reason") or "",
            "stale": bool(status.get("stale")),
            "stale_after_minutes": int(status.get("stale_after_minutes") or 0),
        })
    rows.sort(key=lambda row: str(row.get("updated_at") or row.get("created_at") or ""), reverse=True)
    return 200, with_local_source_metadata(
        {
            "schema_version": "suite-annotation-runs-v1",
            "rows": rows[:limit],
            "row_count": len(rows),
            "limit": limit,
            "latency": {"total_ms": _elapsed_ms(started), "source": "read_api.annotation_runs_payload"},
        },
        "annotation run ledger",
        LOCAL_ANNOTATION_LEDGER_SOURCE_LABEL,
        "Read-only local annotation run ledger; this is operational history, not provider wallet balance.",
    )


def _annotation_html_shell(title: str, body: str, *, refresh_seconds: int = 0) -> str:
    refresh = f'<meta http-equiv="refresh" content="{int(refresh_seconds)}">' if refresh_seconds else ""
    return f"""<!doctype html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
{refresh}
<title>{html.escape(title)}</title>
<style>
:root{{color-scheme:dark;--bg:#07100a;--panel:#101812;--line:#26382b;--ink:#e5eee7;--muted:#94a39a;--green:#4ade80;--red:#fca5a5;--gold:#facc15}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--ink);font:14px/1.45 system-ui,-apple-system,Segoe UI,sans-serif}}main{{max-width:1280px;margin:0 auto;padding:16px;display:grid;gap:12px}}
a{{color:#93c5fd}}.card{{border:1px solid var(--line);border-radius:8px;background:var(--panel);overflow:hidden}}.pad{{padding:12px}}.head{{display:flex;justify-content:space-between;gap:10px;align-items:flex-start;border-bottom:1px solid var(--line);padding:12px;background:#0d160f}}
.muted{{color:var(--muted)}}.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:8px}}.metric{{border:1px solid var(--line);border-radius:6px;padding:8px;background:#0b130d}}.metric b{{display:block;font-size:20px}}.ok{{color:var(--green)}}.bad{{color:var(--red)}}.warn{{color:var(--gold)}}
table{{width:100%;border-collapse:collapse}}th,td{{border-top:1px solid var(--line);padding:8px;text-align:left;vertical-align:top}}th{{color:var(--muted);font-size:12px}}td{{overflow-wrap:anywhere}}pre{{white-space:pre-wrap;overflow:auto;max-height:70vh;background:#07100a;border:1px solid var(--line);border-radius:6px;padding:10px}}img{{max-width:120px;max-height:90px;object-fit:contain;border:1px solid var(--line);border-radius:5px;margin:2px}}.nav{{display:flex;gap:8px;flex-wrap:wrap}}.btn,button{{border:1px solid var(--line);background:#0b130d;color:var(--ink);border-radius:6px;padding:6px 10px;text-decoration:none;cursor:pointer}}form{{display:inline}}.event{{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12px}}
</style></head><body><main>{body}</main></body></html>"""


def _annotation_html_nav(run_id: str, type_key: str) -> str:
    q = f"run_id={quote(run_id)}"
    tq = quote(type_key)
    return (
        "<div class='nav'>"
        f"<a class='btn' href='/annotation/live?{q}'>Live</a>"
        f"<a class='btn' href='/annotation/review?type={tq}&{q}&limit=200'>Review rows</a>"
        f"<a class='btn' href='/annotation/packet?{q}'>Current/latest packet</a>"
        f"<a class='btn' href='/annotation/failures?{q}'>Failures</a>"
        f"<a class='btn' href='/api/annotation/run-status?{q}'>JSON status</a>"
        "</div>"
    )


def _annotation_run_id(params: dict[str, list[str]]) -> str:
    return str((params.get("run_id") or [""])[0]).strip()[:96]


def _annotation_run_status_or_message(params: dict[str, list[str]]) -> tuple[str, dict[str, Any]]:
    run_id = _annotation_run_id(params)
    if not run_id:
        return "", {"error": "run_id is required"}
    return run_id, ann.run_status(run_id)


def annotation_live_page_html(params: dict[str, list[str]]) -> str:
    run_id, status = _annotation_run_status_or_message(params)
    if not run_id:
        return _annotation_html_shell("Annotation live", "<div class='card pad bad'>run_id is required</div>")
    type_key = str(status.get("type") or "")
    complete = bool(status.get("complete"))
    done = int(status.get("completed_rows") or 0)
    failed = int(status.get("failed_rows") or 0)
    planned = int(status.get("planned_rows") or 0)
    spend = float(status.get("spend_usd") or 0.0)
    blocked = str(status.get("blocked_reason") or "")
    active = status.get("active_row") if isinstance(status.get("active_row"), dict) else {}
    last = status.get("last_row") if isinstance(status.get("last_row"), dict) else {}
    row = active if active.get("row_id") else last
    state_cls = "bad" if blocked else ("ok" if complete else "warn")
    cancel_form = ""
    if not complete:
        cancel_form = (
            "<form method='post' action='/annotation/cancel'>"
            f"<input type='hidden' name='run_id' value='{html.escape(run_id, quote=True)}'>"
            "<button type='submit'>Stop after current item</button>"
            "</form>"
        )
    body = f"""
<section class='card'><div class='head'><div><h1>Annotation live - {html.escape(type_key or run_id)}</h1><div class='muted'>{html.escape(run_id)}</div></div><b class='{state_cls}'>{html.escape(blocked or ('complete' if complete else 'running'))}</b></div>
<div class='pad'>{_annotation_html_nav(run_id,type_key)}
<div class='grid' style='margin-top:10px'>
<div class='metric'><b>{done}/{planned or '?'}</b><span>logical items written</span></div>
<div class='metric'><b class='bad'>{failed}</b><span>failed</span></div>
<div class='metric'><b>${spend:.6f}</b><span>run spend</span></div>
<div class='metric'><b>{html.escape(str(status.get('last_event') or ''))}</b><span>last event</span></div>
</div><div style='margin-top:10px'>{cancel_form}</div></div></section>
<section class='card'><div class='head'><strong>Current / latest row</strong><span class='muted'>backend truth, not cached first packet</span></div>
<div class='pad'><table><tbody>
<tr><th>row_id</th><td>{html.escape(str(row.get('row_id') or ''))}</td></tr>
<tr><th>title</th><td>{html.escape(str(row.get('title') or ''))}</td></tr>
<tr><th>data_id</th><td>{html.escape(str(row.get('data_id') or ''))}</td></tr>
<tr><th>source_type</th><td>{html.escape(str(row.get('source_type') or ''))}</td></tr>
<tr><th>tokens/images</th><td>{html.escape(str(row.get('token_estimate') or ''))} / {html.escape(str(row.get('image_count') or ''))}</td></tr>
</tbody></table></div></section>
<section class='card'><div class='head'><strong>Recent events</strong><span class='muted'>refreshes every 2s while running</span></div><div class='pad'>
{_annotation_events_table(status.get('events_tail') if isinstance(status.get('events_tail'), list) else [])}
</div></section>"""
    return _annotation_html_shell("Annotation live", body, refresh_seconds=0 if complete else 2)


def _annotation_events_table(events: list[dict[str, Any]]) -> str:
    rows = []
    for event in events[-20:]:
        rows.append(
            "<tr>"
            f"<td>{html.escape(str(event.get('ts') or ''))}</td>"
            f"<td>{html.escape(str(event.get('event') or ''))}</td>"
            f"<td>{html.escape(str(event.get('row_id') or ''))}</td>"
            f"<td>{html.escape(str(event.get('error') or event.get('reason') or event.get('usd') or ''))}</td>"
            "</tr>"
        )
    return "<table><thead><tr><th>time</th><th>event</th><th>row</th><th>detail</th></tr></thead><tbody>" + "".join(rows) + "</tbody></table>"


def _annotation_latest_telemetry(row: dict[str, Any]) -> dict[str, Any]:
    telemetry = row.get("annotation_telemetry") if isinstance(row.get("annotation_telemetry"), dict) else {}
    latest = telemetry.get("latest") if isinstance(telemetry.get("latest"), dict) else {}
    if latest:
        return latest
    history = telemetry.get("history") if isinstance(telemetry.get("history"), list) else []
    for item in reversed(history):
        if isinstance(item, dict):
            return item
    return {}


def _annotation_telemetry_cells(row: dict[str, Any]) -> str:
    latest = _annotation_latest_telemetry(row)
    cost = latest.get("cost") if isinstance(latest.get("cost"), dict) else {}
    latency = latest.get("latency") if isinstance(latest.get("latency"), dict) else {}
    stats = latest.get("model_stats") if isinstance(latest.get("model_stats"), dict) else {}
    run_id = str(latest.get("run_id") or "")
    status = str(latest.get("status") or "")
    model = str(cost.get("model") or stats.get("model") or "")
    usd = float(cost.get("usd") or 0.0)
    input_tokens = int(cost.get("input_tokens") or 0)
    output_tokens = int(cost.get("output_tokens") or 0)
    total_tokens = int(cost.get("total_tokens") or 0)
    total_ms = float(latency.get("total_ms") or 0)
    model_ms = float(latency.get("model_ms") or 0)
    return (
        f"<td>${usd:.6f}<div class='muted'>{html.escape(status)}"
        f"{' · ' + html.escape(run_id) if run_id else ''}</div></td>"
        f"<td>{total_ms:.0f} ms<div class='muted'>model {model_ms:.0f} ms</div></td>"
        f"<td>{total_tokens:,} tok<div class='muted'>in {input_tokens:,} · out {output_tokens:,}"
        f"{' · ' + html.escape(model) if model else ''}</div></td>"
    )


def annotation_review_page_html(params: dict[str, list[str]]) -> str:
    type_key = str((params.get("type") or [""])[0]).strip()
    run_id = _annotation_run_id(params)
    status, payload = annotation_rows_payload(params)
    if status != 200:
        return _annotation_html_shell("Annotation review", f"<div class='card pad bad'>{html.escape(str(payload.get('error') or payload))}</div>")
    cols = payload.get("viewer_columns") if isinstance(payload.get("viewer_columns"), list) else []
    rows = payload.get("rows") if isinstance(payload.get("rows"), list) else []
    lat = payload.get("latency") if isinstance(payload.get("latency"), dict) else {}
    run_status = ann.run_status(run_id) if run_id else {}
    complete = bool(run_status.get("complete")) if run_id else True
    headers = "".join(f"<th>{html.escape(str(c))}</th>" for c in cols)
    body_rows = []
    for row in rows:
        annobj = row.get("annotation") if isinstance(row.get("annotation"), dict) else {}
        media = "".join(f"<img src='/api/palimpsest/media?path={quote(str(ref))}' loading='lazy'>" for ref in (row.get("media") or [])[:4])
        cells = []
        for col in cols:
            value = _annotation_col_value(annobj, str(col))
            if isinstance(value, (dict, list)):
                value = json.dumps(value, ensure_ascii=False)
            cells.append(f"<td>{html.escape(str(value or ''))}</td>")
        body_rows.append(
            f"<tr><td>{media}</td><td>{html.escape(str(row.get('title') or row.get('palimpsest_id') or ''))}</td>{_annotation_telemetry_cells(row)}{''.join(cells)}</tr>"
        )
    title = f"Annotation review - {type_key}"
    empty_table_row = '<tr><td colspan="20">No rows yet.</td></tr>'
    table_body = "".join(body_rows) or empty_table_row
    body = f"""
<section class='card'><div class='head'><div><h1>{html.escape(title)}</h1><div class='muted'>{html.escape(run_id)}</div></div><b>{len(rows)} rows shown</b></div>
<div class='pad'>{_annotation_html_nav(run_id,type_key) if run_id else ''}<p class='muted'>run completed {int(lat.get('run_completed_rows') or 0)} · failed {int(lat.get('run_failed_rows') or 0)} · query {html.escape(str(lat.get('query_ms') or ''))} ms</p></div></section>
<section class='card'><div class='pad' style='overflow:auto'><table><thead><tr><th>media</th><th>entity</th><th>cost</th><th>latency</th><th>tokens/model</th>{headers}</tr></thead><tbody>{table_body}</tbody></table></div></section>"""
    return _annotation_html_shell("Annotation review", body, refresh_seconds=0 if complete else 3)


def _annotation_col_value(annotation_obj: dict[str, Any], col: str) -> Any:
    cur: Any = annotation_obj
    for part in str(col or "").split("."):
        if isinstance(cur, dict):
            cur = cur.get(part)
        else:
            return ""
    return cur


def _compact_annotation_value(value: Any, *, limit: int = 900, depth: int = 0) -> Any:
    if isinstance(value, str):
        if len(value) <= limit:
            return value
        return value[:limit].rstrip() + "...[truncated]"
    if isinstance(value, list):
        max_items = 10 if depth < 2 else 5
        out = [_compact_annotation_value(item, limit=limit, depth=depth + 1) for item in value[:max_items]]
        if len(value) > max_items:
            out.append(f"...[{len(value) - max_items} more]")
        return out
    if isinstance(value, dict):
        max_items = 30 if depth < 2 else 12
        items = list(value.items())
        out = {str(k): _compact_annotation_value(v, limit=limit, depth=depth + 1) for k, v in items[:max_items]}
        if len(items) > max_items:
            out["_truncated_keys"] = len(items) - max_items
        return out
    return value


def _annotation_row_id_from_status(status: dict[str, Any]) -> str:
    for key in ("active_row", "last_row"):
        row = status.get(key) if isinstance(status.get(key), dict) else {}
        rid = str(row.get("row_id") or "").strip()
        if rid:
            return rid
    for event in reversed(status.get("events_tail") if isinstance(status.get("events_tail"), list) else []):
        rid = str(event.get("row_id") or "").strip()
        if rid:
            return rid
    return ""


def annotation_packet_page_html(params: dict[str, list[str]]) -> str:
    run_id, status = _annotation_run_status_or_message(params)
    if not run_id:
        return _annotation_html_shell("Annotation packet", "<div class='card pad bad'>run_id is required</div>")
    type_key = str(status.get("type") or "")
    row_id = str((params.get("row_id") or [""])[0]).strip() or _annotation_row_id_from_status(status)
    if not row_id or type_key not in ann.LANES:
        return _annotation_html_shell("Annotation packet", f"<div class='card pad'>{_annotation_html_nav(run_id,type_key)}<p>No current/latest row available yet.</p></div>", refresh_seconds=0 if status.get("complete") else 2)
    try:
        with db_connect() as conn:
            packet = ann.build_packet(conn, row_id, type_key)
        compact = _compact_annotation_packet(packet)
        summary = {
            "father_id": packet.get("father_id"),
            "header": packet.get("header"),
            "data_id": packet.get("data_id"),
            "source_type": packet.get("source_type"),
            "token_estimate": packet.get("token_estimate"),
            "media_refs": packet.get("media_refs"),
            "evidence_counts": packet.get("evidence_counts"),
        }
        packet_html = html.escape(json.dumps(compact, ensure_ascii=False, indent=2, default=str))
        summary_rows = "".join(f"<tr><th>{html.escape(str(k))}</th><td>{html.escape(json.dumps(v, ensure_ascii=False, default=str) if isinstance(v,(dict,list)) else str(v or ''))}</td></tr>" for k,v in summary.items())
        body = f"<section class='card'><div class='head'><h1>Annotation packet</h1><span>{html.escape(run_id)}</span></div><div class='pad'>{_annotation_html_nav(run_id,type_key)}<table>{summary_rows}</table><h2>Exact compact packet</h2><pre>{packet_html}</pre></div></section>"
    except Exception as exc:
        body = f"<section class='card pad bad'>Packet build failed: {html.escape(str(exc))}</section>"
    return _annotation_html_shell("Annotation packet", body, refresh_seconds=0 if status.get("complete") else 2)


def annotation_failures_page_html(params: dict[str, list[str]]) -> str:
    run_id, status = _annotation_run_status_or_message(params)
    if not run_id:
        return _annotation_html_shell("Annotation failures", "<div class='card pad bad'>run_id is required</div>")
    type_key = str(status.get("type") or "")
    failures = []
    if ann.RUN_LEDGER_PATH.exists():
        for raw in ann.RUN_LEDGER_PATH.read_text(encoding="utf-8").splitlines():
            try:
                event = json.loads(raw)
            except Exception:
                continue
            if str(event.get("run_id") or "") == run_id and event.get("event") == "row_failed":
                failures.append(event)
    rows = "".join(
        f"<tr><td>{html.escape(str(e.get('ts') or ''))}</td><td>{html.escape(str(e.get('row_id') or ''))}</td><td class='bad'>{html.escape(str(e.get('error') or ''))}</td><td>{html.escape(str(e.get('latency_ms') or ''))}</td></tr>"
        for e in failures
    )
    empty_failure_row = '<tr><td colspan="4">No failures.</td></tr>'
    failure_rows = rows or empty_failure_row
    body = f"<section class='card'><div class='head'><h1>Annotation failures - {html.escape(type_key)}</h1><b class='bad'>{len(failures)}</b></div><div class='pad'>{_annotation_html_nav(run_id,type_key)}<table><thead><tr><th>time</th><th>row</th><th>error</th><th>latency ms</th></tr></thead><tbody>{failure_rows}</tbody></table></div></section>"
    return _annotation_html_shell("Annotation failures", body, refresh_seconds=0 if status.get("complete") else 3)


def _resolve_annotation_image_ref(ref: Any) -> str:
    text = str(ref or "").strip()
    if not text:
        return ""
    candidates: list[Path] = []
    raw = Path(text).expanduser()
    if raw.exists():
        candidates.append(raw)
    if text.startswith("/data/"):
        candidates.append(PRATIKR_FRONTEND_ROOT / "public" / text.lstrip("/"))
    name = Path(text).name
    if name:
        candidates.append(PRATIKR_PUBLIC_DATA_ROOT / "charts" / name)
        candidates.append(PRATIKR_PUBLIC_DATA_ROOT / "maps" / name)
        for root in DOWNLOADS_MEDIA_ROOTS:
            candidates.append(root / name)
        # Public assets are kebab/lowercase jpgs while source metadata often
        # holds IMG_0673.PNG style filenames.
        stem = Path(name).stem.lower().replace("_", "-").replace(" ", "-")
        for root in (PRATIKR_PUBLIC_DATA_ROOT / "charts", PRATIKR_PUBLIC_DATA_ROOT / "maps"):
            for ext in (".jpg", ".jpeg", ".png", ".webp"):
                candidates.append(root / f"{stem}{ext}")
    allowed_roots = [
        MEDIA_ROOT.resolve(),
        (COMMUNICATIONS_ROOT / "media").resolve(),
        (DATA_ROOT / "children" / "x" / "runtime" / "screenshots").resolve(),
        (DATA_ROOT / "children" / "x" / "runtime" / "media").resolve(),
        (PRATIKR_PUBLIC_DATA_ROOT / "maps").resolve(),
        (PRATIKR_PUBLIC_DATA_ROOT / "charts").resolve(),
        *[root.resolve() for root in DOWNLOADS_MEDIA_ROOTS if root.exists()],
    ]
    for candidate in candidates:
        try:
            path = candidate.expanduser().resolve()
        except OSError:
            continue
        if (
            path.exists()
            and path.is_file()
            and path.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp", ".gif"}
            and any(root == path or root in path.parents for root in allowed_roots)
        ):
            return str(path)
    return ""


def _annotation_media_refs(row: dict[str, Any], packet_refs: list[str]) -> list[str]:
    refs: list[str] = []
    meta = _json_payload(row.get("metadata_json"), {})
    if isinstance(meta, dict):
        media_refs = meta.get("media_refs")
        if isinstance(media_refs, list):
            preferred: list[str] = []
            fallback: list[str] = []
            for item in media_refs:
                if not isinstance(item, dict):
                    continue
                value = str(item.get("path") or item.get("stored_path") or item.get("image_path") or "").strip()
                if not value:
                    continue
                storage = str(item.get("storage") or "")
                if storage in {"downloaded_image", "downloaded_video_poster"}:
                    preferred.append(value)
                else:
                    fallback.append(value)
            refs.extend(preferred + fallback)
        for key in ("sourcePath", "stored_path", "image_path", "original_path"):
            value = str(meta.get(key) or "").strip()
            if value:
                refs.append(value)
        public_src = str(meta.get("publicSrc") or "").strip()
        if public_src.startswith("/data/"):
            refs.append(str((PRATIKR_FRONTEND_ROOT / "public" / public_src.lstrip("/")).resolve()))
        file_name = str(meta.get("fileName") or meta.get("filename") or "").strip()
        if file_name:
            for folder in ("maps", "charts"):
                candidate = (PRATIKR_PUBLIC_DATA_ROOT / folder / file_name).resolve()
                if candidate.exists():
                    refs.append(str(candidate))
    refs.extend(str(ref) for ref in packet_refs if str(ref or "").strip())
    out: list[str] = []
    for ref in refs:
        text = _resolve_annotation_image_ref(ref)
        if text and text not in out:
            out.append(text)
    return out[:6]


def annotation_profile_post(body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    type_key = str(body.get("type") or "")
    if type_key not in ann.LANES:
        return 400, {"error": "unknown type", "type": type_key}
    patch = {k: body[k] for k in ("prompt", "model", "fields", "viewer_columns") if k in body}
    with db_connect() as conn:
        prof = ann.profile_set(conn, type_key, patch)
    return 200, {"status": "saved", "type": type_key,
                 "profile": {"prompt": prof.get("prompt"), "model": prof.get("model")}}


def _annotation_action_lock_scope(type_key: str) -> str:
    safe_type = re.sub(r"[^A-Za-z0-9_.:-]+", "_", str(type_key or "unknown"))[:80]
    return f"lane:{safe_type}:action:annotation.run"


def _annotation_action_payload(
    *,
    type_key: str,
    mode: str,
    run_id: str,
    limit: int,
    row_ids: list[str],
    save_as_version: bool,
    target_version: str,
    budget_usd: float,
) -> dict[str, Any]:
    return {
        "run_id": run_id,
        "type": type_key,
        "lane": type_key,
        "mode": mode,
        "limit": int(limit),
        "target_mode": "row_ids" if row_ids else "pending",
        "row_ids": row_ids[:50],
        "row_ids_preview_count": min(len(row_ids), 50),
        "row_ids_truncated": len(row_ids) > 50,
        "row_count": len(row_ids),
        "save_as_version": bool(save_as_version),
        "target_version": target_version,
        "budget_usd": round(float(budget_usd or 0.0), 6),
        "paid_calls_planned": True,
        "source": "read_api.annotation_run_post",
        "notes": "Action intent only; annotation rows are written by the existing lane worker after the queue event is durable.",
    }


def _compact_queue_delivery(queue_result: dict[str, Any]) -> dict[str, Any]:
    delivery = queue_result.get("delivery") if isinstance(queue_result.get("delivery"), dict) else {}
    kafka = delivery.get("kafka") if isinstance(delivery, dict) and isinstance(delivery.get("kafka"), dict) else {}
    local_jsonl = delivery.get("local_jsonl") if isinstance(delivery, dict) and isinstance(delivery.get("local_jsonl"), dict) else {}
    return {
        "status": queue_result.get("status"),
        "action_id": queue_result.get("action_id"),
        "duplicate_event_id": queue_result.get("duplicate_event_id"),
        "kafka_status": kafka.get("status"),
        "kafka_reason": kafka.get("reason"),
        "local_jsonl_status": local_jsonl.get("status"),
        "local_jsonl_path": local_jsonl.get("path"),
    }


def _action_lane_for_type(action_type: str, metadata: dict[str, Any] | None = None) -> str:
    metadata = metadata or {}
    source = str(metadata.get("source") or "").lower()
    if action_type.startswith("meeting"):
        return "meetings"
    if action_type in {"x-collect-fresh", "twitter-collect-fresh", "xscrapin-export-existing"} or "twit" in source:
        return "x"
    if action_type.startswith("aichat"):
        return "aichats"
    if action_type.startswith("finance"):
        return "finances"
    if action_type.startswith("media"):
        return "media"
    if action_type.startswith("annotation"):
        return str(metadata.get("type") or metadata.get("lane") or "annotation")
    return str(metadata.get("lane") or metadata.get("type") or action_type or "unknown")


def _action_progress_index() -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    """Queue progress lookup keyed by direct action id and queue event id."""
    by_subject: dict[str, dict[str, Any]] = {}
    rows: list[dict[str, Any]] = []
    try:
        latest = action_queue.latest_events()
    except Exception:
        return by_subject, rows
    for event in latest.values():
        try:
            progress = action_queue.action_progress_from_event(event)
        except Exception:
            continue
        payload = event.get("payload") if isinstance(event.get("payload"), dict) else {}
        event_id = str(event.get("action_id") or progress.get("action_id") or "")
        subject_id = str(payload.get("direct_action_id") or payload.get("action_json_id") or event_id)
        if subject_id:
            by_subject[subject_id] = progress
        if event_id:
            by_subject[event_id] = progress
        queue_row = {
            "action_id": event_id,
            "action_type": progress.get("action_type"),
            "display_name": _action_display_name(str(progress.get("action_type") or "")),
            "status": progress.get("status"),
            "result": "queue_event",
            "result_detail": progress.get("result_summary") or "",
            "updated_at": progress.get("updated_at") or "",
            "live_updated_at": progress.get("updated_at") or "",
            "created_at": progress.get("queued_at") or "",
            "action_source": "queue_event_ledger_only" if subject_id == event_id else "queue_event_for_direct_action",
            "queue_subject_action_id": subject_id,
            "action_progress": progress,
        }
        rows.append(queue_row)
    return by_subject, rows


def _canonical_action_progress_index(
    *,
    action_id: str = "",
    limit: int = 200,
) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    """Postgres action progress keyed by canonical action id and subject id."""
    by_subject: dict[str, dict[str, Any]] = {}
    rows: list[dict[str, Any]] = []
    meta: dict[str, Any] = {
        "status": "unavailable",
        "source": "suite_action/suite_action_event",
        "transport": "postgres_outbox",
        "kafka_ready": True,
        "full_kafka_executor": False,
    }
    try:
        progress_rows = action_events.fetch_action_progress(action_id=action_id, limit=limit)
    except Exception as exc:  # noqa: BLE001 - legacy action files remain the fallback.
        meta.update({"status": "error", "error_summary": str(exc)[:500]})
        return by_subject, rows, meta
    meta.update({"status": "ok", "row_count": len(progress_rows)})
    for progress in progress_rows:
        canonical_id = str(progress.get("action_id") or "")
        subject_id = str(progress.get("subject_action_id") or canonical_id)
        if canonical_id:
            by_subject[canonical_id] = progress
        if subject_id:
            by_subject[subject_id] = progress
        action_type = str(progress.get("action_type") or "action")
        status = str(progress.get("status") or "")
        failures = progress.get("failures") if isinstance(progress.get("failures"), dict) else {}
        row = {
            "action_id": subject_id or canonical_id,
            "canonical_action_id": canonical_id,
            "action_type": action_type,
            "display_name": _action_display_name(action_type),
            "status": status,
            "result": "failed" if status in {"failed", "dead_lettered"} else ("ok" if status == "completed" else status),
            "result_detail": str(failures.get("summary") or ""),
            "updated_at": progress.get("updated_at") or "",
            "live_updated_at": progress.get("updated_at") or "",
            "created_at": progress.get("requested_at") or progress.get("updated_at") or "",
            "action_source": "postgres_action_event" if subject_id == canonical_id else "postgres_action_event_for_direct_action",
            "queue_subject_action_id": subject_id,
            "action_progress": progress,
        }
        rows.append(row)
    return by_subject, rows, meta


def _stale_canonical_action_row(canonical_row: dict[str, Any]) -> dict[str, Any]:
    if str(canonical_row.get("status") or "") != "running":
        return canonical_row
    progress = canonical_row.get("action_progress") if isinstance(canonical_row.get("action_progress"), dict) else {}
    updated = _parse_datetime(canonical_row.get("live_updated_at") or canonical_row.get("updated_at") or progress.get("updated_at"))
    if not updated:
        return canonical_row
    try:
        stale_after = max(60, int(os.environ.get("SUITE_CANONICAL_ACTION_STALE_SECONDS", "1800") or "1800"))
    except (TypeError, ValueError):
        stale_after = 1800
    age = int((datetime.now(UTC) - updated).total_seconds())
    if age < stale_after:
        return canonical_row
    detail = f"stale canonical running action marked blocked: no live worker heartbeat for {age}s"
    stale_progress = dict(progress)
    stale_progress.update({
        "status": "blocked",
        "result_summary": "blocked",
        "auto_refresh": False,
        "stale_running": True,
        "stale_reason": "canonical_running_stale",
        "stale_age_seconds": age,
        "error_summary": detail,
        "current_item": stale_progress.get("current_item") or str(canonical_row.get("action_id") or ""),
        "truth_scope": "canonical_action_event_presented_as_stale_not_live",
    })
    failures = stale_progress.get("failures") if isinstance(stale_progress.get("failures"), dict) else {}
    stale_progress["failures"] = {**failures, "count": max(1, _intish(failures.get("count"))), "summary": detail}
    out = dict(canonical_row)
    out.update({
        "status": "finished",
        "result": "blocked",
        "result_detail": detail,
        "stale_running": True,
        "stale_reason": "canonical_running_stale",
        "stale_age_seconds": age,
        "auto_refresh": False,
        "canonical_status_before_stale": "running",
        "action_progress": stale_progress,
    })
    return out


def _reconcile_action_row_with_legacy(canonical_row: dict[str, Any], legacy_by_id: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Canonical queue rows prove orchestration, but the direct JSON row proves
    direct-process runtime until the full executor exists. Surface the direct
    row whenever it has live progress or terminal truth so UI polling does not
    fall back to generic canonical stages like source_scan.
    """
    subject_id = str(canonical_row.get("queue_subject_action_id") or canonical_row.get("action_id") or "")
    legacy = legacy_by_id.get(subject_id)
    if not legacy:
        return canonical_row
    legacy_status = str(legacy.get("status") or "")
    legacy_result = str(legacy.get("result") or "")
    legacy_progress = legacy.get("progress") if isinstance(legacy.get("progress"), dict) else {}
    legacy_action_progress = legacy.get("action_progress") if isinstance(legacy.get("action_progress"), dict) else {}
    terminal = legacy_status and legacy_status != "running"
    terminal = terminal or legacy_result in {"ok", "failed", "blocked", "completed_with_warnings"}
    has_runtime_progress = bool(legacy_progress or legacy_action_progress or legacy.get("resource_summary"))
    if not terminal and not has_runtime_progress:
        return canonical_row
    merged = dict(legacy)
    merged["canonical_action_id"] = canonical_row.get("canonical_action_id") or ""
    merged["queue_subject_action_id"] = subject_id
    merged["canonical_status_before_reconcile"] = canonical_row.get("status") or ""
    canonical_progress = canonical_row.get("action_progress") if isinstance(canonical_row.get("action_progress"), dict) else {}
    if legacy_result in {"ok", "completed_with_warnings"}:
        canonical_progress = _terminal_queue_progress_view(canonical_progress, result=legacy_result)
    merged["canonical_action_progress"] = canonical_progress
    merged["action_source"] = "postgres_action_event_reconciled_with_action_json"
    return merged


def _action_counts_from_payload(payload: dict[str, Any], progress: dict[str, Any]) -> dict[str, Any]:
    action_type = str(payload.get("action_type") or "")
    counts: dict[str, Any] = {
        "planned": None,
        "completed": None,
        "total": progress.get("total"),
        "failures": 0,
    }
    if progress:
        counts["completed"] = progress.get("done")
        counts["total"] = progress.get("total")
        if progress.get("frame_count") is not None:
            counts["frame_count"] = progress.get("frame_count")
        blocked = progress.get("blocked_stages") if isinstance(progress.get("blocked_stages"), list) else []
        counts["failures"] = len(blocked)
    if action_type == "x-collect-fresh" and isinstance(payload.get("x_pull_stats"), dict):
        stats = payload["x_pull_stats"]
        posts_saved = _intish(stats.get("posts_saved"))
        counts.update({
            "posts_saved": posts_saved,
            "replies_saved": _intish(stats.get("replies_saved")),
            "duplicates": _intish(stats.get("duplicates")),
            "sync_inserted": _intish(stats.get("sync_inserted")),
            "sync_updated": _intish(stats.get("sync_updated")),
            "sync_skipped": _intish(stats.get("sync_skipped")),
            "db_rows_after": _intish(stats.get("db_rows_after")),
            "failures": _intish(stats.get("failures")),
        })
        if posts_saved:
            counts["completed"] = posts_saved
            counts["total"] = posts_saved
    elif action_type == "aichat-local-pull" and isinstance(payload.get("pull_stats"), dict):
        stats = payload["pull_stats"]
        counts.update({
            "row_count": _intish(stats.get("row_count")),
            "sync_inserted": _intish(stats.get("sync_inserted")),
            "sync_updated": _intish(stats.get("sync_updated")),
            "sync_skipped": _intish(stats.get("sync_skipped")),
            "source_rows_seen": _intish(stats.get("sync_source_rows_seen")),
            "legacy_backfill_required_rows": _intish(stats.get("legacy_backfill_required_rows")),
            "missing_model_token_rows": _intish(stats.get("missing_model_token_rows")),
            "failures": 0 if stats.get("ok") else 1,
        })
        if counts["total"] is None:
            counts["total"] = (
                counts["source_rows_seen"]
                or counts["row_count"]
                or counts["legacy_backfill_required_rows"]
                or None
            )
        if counts["completed"] is None:
            counts["completed"] = (
                counts["sync_inserted"] + counts["sync_updated"] + counts["sync_skipped"]
                if counts["source_rows_seen"]
                else 0
            )
    elif action_type.startswith("finance") and isinstance(payload.get("result"), dict):
        result = payload["result"]
        counts.update({
            "inserted": _intish(result.get("inserted")),
            "updated": _intish(result.get("updated")),
            "skipped": _intish(result.get("skipped")),
            "failures": _intish(result.get("failures")),
        })
    metadata = payload.get("metadata") if isinstance(payload.get("metadata"), dict) else {}
    if metadata.get("limit") is not None:
        counts["planned"] = _intish(metadata.get("limit"))
    return counts


def _terminal_queue_progress_view(queue_progress: dict[str, Any] | None, *, result: str) -> dict[str, Any]:
    """Present the queue ledger as terminal when the direct action JSON proves
    a terminal result. The queue event remains orchestration evidence; stale
    pid-death markers are not the runtime truth for completed direct actions.
    """
    if not queue_progress:
        return {}

    def scrub(value: Any) -> Any:
        if isinstance(value, dict):
            out: dict[str, Any] = {}
            for key, item in value.items():
                text = str(item or "")
                if key in {"stage", "stage_key", "raw_stage_key"} and text == "stale/blocked":
                    out[key] = "done"
                elif key == "status" and text in {"blocked", "stale/blocked"}:
                    out[key] = "completed"
                elif key == "current_item" and text == "pid_dead":
                    out[key] = "complete"
                elif key == "stale_running":
                    out[key] = False
                elif key == "stale_reason":
                    out[key] = ""
                else:
                    out[key] = scrub(item)
            return out
        if isinstance(value, list):
            return [scrub(item) for item in value]
        return value

    out = scrub(queue_progress)
    out.update({
        "status": "completed",
        "stage": "done",
        "stage_key": "done",
        "raw_stage_key": "done",
        "current_item": "complete",
        "result_summary": result or "ok",
        "auto_refresh": False,
        "stale_running": False,
        "stale_reason": "",
        "presentation_note": "direct action JSON/log result is terminal; queue ledger is orchestration-only evidence",
    })
    return out


def _normal_action_progress(payload: dict[str, Any], queue_progress: dict[str, Any] | None = None) -> dict[str, Any]:
    action_id = str(payload.get("action_id") or "")
    action_type = str(payload.get("action_type") or "action")
    metadata = payload.get("metadata") if isinstance(payload.get("metadata"), dict) else {}
    progress = payload.get("progress") if isinstance(payload.get("progress"), dict) else {}
    stage = str(progress.get("stage") or progress.get("step") or payload.get("status") or "")
    status = str(payload.get("status") or "")
    result = str(payload.get("result") or "")
    result_detail = str(payload.get("result_detail") or "")
    terminal_ok = status == "finished" and result in {"ok", "completed_with_warnings"}
    if terminal_ok:
        stage = "done"
        progress = {**progress, "stage": "done", "percent": 100, "current_item": "complete"}
        queue_progress = _terminal_queue_progress_view(queue_progress, result=result)
    blocked = progress.get("blocked_stages") if isinstance(progress.get("blocked_stages"), list) else []
    failures = _intish((_action_counts_from_payload(payload, progress)).get("failures"))
    if blocked and failures == 0:
        failures = len(blocked)
    error_summary = str(payload.get("error") or "")
    if result == "failed" and result_detail:
        error_summary = result_detail
    pct = progress.get("percent")
    if pct is None and status == "running":
        pct = None
    elif pct is None and status == "finished":
        pct = 100
    current_item = str(progress.get("current_item") or progress.get("last_log_line") or "")
    stale_running = bool(payload.get("stale_running"))
    stale_reason = str(payload.get("stale_reason") or "")
    if terminal_ok:
        current_item = "complete"
        error_summary = ""
        stale_running = False
        stale_reason = ""
    return {
        "schema_version": "suite-action-progress-v1",
        "action_id": action_id,
        "action_type": action_type,
        "lane": _action_lane_for_type(action_type, metadata),
        "table": _action_lane_for_type(action_type, metadata),
        "source": str(metadata.get("source") or metadata.get("web_export_dir") or metadata.get("tool_root") or ""),
        "status": status,
        "phase": stage or status,
        "stage": stage or status,
        "progress_pct": pct,
        "counts": _action_counts_from_payload(payload, progress),
        "failures": {"count": failures, "items": blocked, "summary": error_summary[:300]},
        "current_item": current_item,
        "resource_summary": payload.get("resource_summary") if isinstance(payload.get("resource_summary"), dict) else {},
        "queued_at": str((queue_progress or {}).get("queued_at") or payload.get("created_at") or ""),
        "started_at": str(payload.get("created_at") or ""),
        "updated_at": str(payload.get("live_updated_at") or payload.get("updated_at") or payload.get("created_at") or ""),
        "finished_at": str(payload.get("updated_at") or "") if status == "finished" else "",
        "result_summary": result or ("running" if status == "running" else ""),
        "error_summary": error_summary[:500],
        "auto_refresh": bool(payload.get("auto_refresh", status == "running")),
        "stale_running": stale_running,
        "stale_reason": stale_reason,
        "orchestration": {
            "scope": "direct_process_action_with_optional_queue_event" if queue_progress else "direct_process_action_no_queue_event_recorded",
            "queue": queue_progress or {},
            "full_kafka_executor": False,
            "note": "Action JSON/process status is the local progress source; Kafka/Redpanda is only an orchestration ledger unless a consumer is explicitly proven.",
        },
        "truth_scope": "action_runtime_status_not_palimpsest_truth",
    }


def _action_progress_coverage(actions: list[dict[str, Any]]) -> dict[str, Any]:
    by_type: dict[str, dict[str, Any]] = {}
    for action in actions:
        action_type = str(action.get("action_type") or "action")
        progress = action.get("action_progress") if isinstance(action.get("action_progress"), dict) else {}
        row = by_type.setdefault(
            action_type,
            {
                "actions": 0,
                "has_progress_contract": 0,
                "has_stage": 0,
                "has_counts": 0,
                "has_resource_summary": 0,
                "has_queue_event": 0,
                "source_modes": set(),
            },
        )
        row["actions"] += 1
        if progress:
            row["has_progress_contract"] += 1
        if progress.get("stage") or progress.get("phase"):
            row["has_stage"] += 1
        if isinstance(progress.get("counts"), dict) and progress.get("counts"):
            row["has_counts"] += 1
        resource = progress.get("resource_summary") if isinstance(progress.get("resource_summary"), dict) else {}
        if resource and resource.get("coverage") != "none":
            row["has_resource_summary"] += 1
        orchestration = progress.get("orchestration") if isinstance(progress.get("orchestration"), dict) else {}
        queue = orchestration.get("queue") if isinstance(orchestration.get("queue"), dict) else {}
        if (
            queue
            or action.get("action_source") in {"queue_event_ledger_only", "postgres_action_event", "postgres_action_event_for_direct_action"}
            or orchestration.get("transport") == "postgres_outbox"
        ):
            row["has_queue_event"] += 1
        row["source_modes"].add(str(action.get("action_source") or "action_json"))
    out: dict[str, dict[str, Any]] = {}
    for action_type, row in sorted(by_type.items()):
        out[action_type] = {
            key: sorted(value) if isinstance(value, set) else value
            for key, value in row.items()
        }
    missing_queue = [
        action_type for action_type, row in out.items()
        if int(row.get("has_queue_event") or 0) < int(row.get("actions") or 0)
    ]
    return {
        "by_action_type": out,
        "all_rows_have_progress_contract": all(
            int(row.get("has_progress_contract") or 0) == int(row.get("actions") or 0)
            for row in out.values()
        ) if out else True,
        "queue_event_gap_action_types": missing_queue,
        "note": "Progress fields are normalized for returned rows; queue gaps mean historical direct actions lack an orchestration event, not that their runtime result is hidden.",
    }


def annotation_run_post(body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    type_key = str(body.get("type") or "")
    if type_key not in ann.LANES:
        return 400, {"error": "unknown type", "type": type_key}
    mode = str(body.get("mode") or "real")
    if mode != "real":
        return 400, {"error": "mock/dry_run annotation writes are disabled", "mode": mode}
    row_ids_raw = body.get("row_ids")
    row_ids = [str(x).strip() for x in row_ids_raw if str(x or "").strip()] if isinstance(row_ids_raw, list) else []
    select_mode = str(body.get("select") or "").strip()
    selected_by_server = False
    target_version = str(body.get("target_version") or body.get("annotation_version") or ann.X_PROMPT_VERSION).strip()
    if not target_version:
        target_version = ann.X_PROMPT_VERSION
    try:
        budget_usd = float(body.get("budget_usd") or 0.0)
    except (TypeError, ValueError):
        return 400, {"error": "budget_usd must be a positive number when provided"}
    if budget_usd < 0:
        return 400, {"error": "budget_usd must be positive"}
    if select_mode:
        # One-call re-annotation: pick stale/weak annotated rows and rerun them as a new version.
        if select_mode not in ann.REANNOTATION_MODES:
            return 400, {"error": f"unknown select mode: {select_mode}", "allowed": list(ann.REANNOTATION_MODES)}
        if row_ids:
            return 400, {"error": "pass either row_ids or select, not both"}
        try:
            requested_limit = int(body["limit"]) if "limit" in body else 0
        except (TypeError, ValueError):
            requested_limit = 0
        batch = 0 if body.get("all") or requested_limit <= 0 else max(1, requested_limit)
        try:
            confidence_below = float(body.get("confidence_below") or ann.WEAK_CONFIDENCE_DEFAULT)
        except (TypeError, ValueError):
            confidence_below = ann.WEAK_CONFIDENCE_DEFAULT
        with db_connect() as conn:
            picked = ann.select_reannotation_candidates(
                conn,
                type_key,
                mode=select_mode,
                limit=batch,
                confidence_below=confidence_below,
                target_version=target_version,
            )
        row_ids = [str(c["palimpsest_id"]) for c in picked["candidates"]]
        if not row_ids:
            return 200, {"status": "nothing_to_reannotate", "type": type_key, "select": select_mode,
                         "annotated_scanned": picked["annotated_scanned"], "target_version": target_version}
        body["save_as_version"] = True
        selected_by_server = True
    if row_ids and len(row_ids) > 50 and not selected_by_server and not body.get("allow_large_row_ids"):
        return 400, {"error": "row_ids run is capped at 50 rows", "row_count": len(row_ids)}
    try:
        raw_limit = int(body["limit"]) if "limit" in body else (len(row_ids) or 100)
    except (TypeError, ValueError):
        raw_limit = len(row_ids) or 100
    if row_ids and selected_by_server and (body.get("all") or raw_limit <= 0):
        raw_limit = len(row_ids)
    limit = max(1, raw_limit)
    if row_ids:
        limit = min(limit, len(row_ids))
    else:
        limit = min(5000, limit)
    save_as_version = bool(body.get("save_as_version") or body.get("retry_existing"))
    if body.get("validate_only"):
        try:
            with db_connect() as conn:
                targets = ann._select_annotation_targets(  # type: ignore[attr-defined]
                    conn,
                    type_key,
                    limit=limit,
                    target_ids=row_ids or None,
                    save_as_version=save_as_version,
                )
        except Exception as exc:  # noqa: BLE001 - validation should return operator-readable blockers.
            return 400, {"status": "blocked", "type": type_key, "target_mode": "row_ids" if row_ids else "pending",
                         "reason": str(exc)[:1000], "save_as_version": save_as_version}
        selected = [str(t.get("palimpsest_id") if isinstance(t, dict) else t[0]) for t in targets]
        return 200, {"status": "validated", "mode": mode, "type": type_key,
                     "target_mode": "row_ids" if row_ids else "pending",
                     "limit": limit, "row_ids": selected,
                     "row_ids_preview": selected[:50],
                     "row_ids_truncated": len(selected) > 50,
                     "planned_rows": len(selected),
                     "target_version": target_version,
                     "budget_usd": round(float(budget_usd or 0.0), 6),
                     "provider_limit": ann.provider_limit_status(),
                     "spend_summary": ann.ledger_summary(),
                     "save_as_version": save_as_version,
                     "writes": False, "paid_calls": False}
    spend_summary = ann.ledger_summary()
    if not ann.cap_ok(0.0):
        return 200, {
            "status": "blocked",
            "mode": mode,
            "type": type_key,
            "target_mode": "row_ids" if row_ids else "pending",
            "limit": limit,
            "row_count": len(row_ids),
            "target_version": target_version,
            "reason": "local annotation spend cap reached; no paid work started",
            "spend_summary": spend_summary,
            "paid_calls": False,
            "writes": False,
        }
    provider_limit = ann.provider_limit_status()
    if provider_limit.get("blocked") and not body.get("override_provider_limit"):
        return 200, {
            "status": "blocked",
            "mode": mode,
            "type": type_key,
            "target_mode": "row_ids" if row_ids else "pending",
            "limit": limit,
            "row_count": len(row_ids),
            "target_version": target_version,
            "reason": "recent provider/key limit detected; no paid work started",
            "provider_limit": provider_limit,
            "paid_calls": False,
            "writes": False,
        }
    run_id = str(body.get("run_id") or "")[:96] or None
    if not run_id:
        run_id = f"ann-{type_key}-{int(time.time())}-{uuid.uuid4().hex[:6]}"
    lane_thread_name = f"suite-annotation-{type_key}"
    with ANNOTATION_THREAD_LOCK:
        existing = ANNOTATION_THREADS.get(run_id)
        if existing and existing.is_alive():
            return 200, {"status": "already_running", "mode": mode, "type": type_key,
                         "limit": limit, "run_id": run_id}
        # One active run per lane/type — never two concurrent runs on the same lane.
        for rid, th in list(ANNOTATION_THREADS.items()):
            if th.is_alive() and th.name == lane_thread_name:
                return 200, {"status": "already_running", "mode": mode, "type": type_key,
                             "limit": limit, "run_id": rid,
                             "reason": "a run for this lane is already active"}
        action_payload = _annotation_action_payload(
            type_key=type_key,
            mode=mode,
            run_id=run_id,
            limit=limit,
            row_ids=row_ids,
            save_as_version=save_as_version,
            target_version=target_version,
            budget_usd=budget_usd,
        )
        lock_scope = _annotation_action_lock_scope(type_key)
        try:
            queue_result = action_queue.produce_event(
                action_type="annotation.run",
                lane=type_key,
                payload=action_payload,
                idempotency_key=f"annotation.run:{type_key}:{run_id}",
                lock_scope=lock_scope,
            )
        except Exception as exc:  # noqa: BLE001 - do not start paid work if durable action logging fails.
            return 503, {"status": "blocked", "type": type_key, "run_id": run_id,
                         "reason": "action queue write failed; annotation was not started",
                         "error": str(exc)[:1000]}
        if queue_result.get("status") == "duplicate":
            return 200, {"status": "already_queued", "mode": mode, "type": type_key,
                         "limit": limit, "run_id": run_id,
                         "queue": _compact_queue_delivery(queue_result),
                         "reason": "duplicate annotation run idempotency key; no paid work started"}
        action_id = str(queue_result.get("action_id") or "")
        thread = threading.Thread(
            target=_annotation_run_worker,
            args=(type_key, limit, mode, run_id, row_ids, save_as_version, action_id, budget_usd),
            daemon=True,
            name=lane_thread_name,
        )
        ANNOTATION_THREADS[run_id] = thread
        thread.start()
    return 202, {"status": "started", "mode": mode, "type": type_key,
                 "limit": limit, "run_id": run_id,
                 "target_mode": "row_ids" if row_ids else "pending",
                 "row_ids": row_ids[:50],
                 "row_ids_preview_count": min(len(row_ids), 50),
                 "row_ids_truncated": len(row_ids) > 50,
                 "row_count": len(row_ids),
                 "target_version": target_version,
                 "budget_usd": round(float(budget_usd or 0.0), 6),
                 "save_as_version": save_as_version,
                 "queue": _compact_queue_delivery(queue_result)}


def annotation_cancel_post(body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """Ask an active run to stop AFTER its current item (no in-flight interruption)."""
    run_id = str(body.get("run_id") or "").strip()
    if not run_id:
        return 400, {"error": "run_id is required"}
    ann.request_cancel(run_id)
    return 200, {"status": "cancel_requested", "run_id": run_id,
                 "note": "run will stop after the current item finishes"}


def annotation_spend_config_post(body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    try:
        cap_usd = float(body.get("cap_usd"))
    except (TypeError, ValueError):
        return 400, {"error": "cap_usd must be a positive number"}
    actor = str(body.get("actor") or "operator")
    try:
        config = ann.update_spend_config(cap_usd=cap_usd, actor=actor)
    except ValueError as exc:
        return 400, {"error": str(exc)}
    summary = ann.ledger_summary()
    return 200, {
        "status": "saved",
        "spend_config": config,
        "spend_summary": summary,
        "note": "This is the local annotation safety cap, not the OpenRouter provider wallet balance.",
    }


def annotation_spend_history_payload(params: dict[str, list[str]]) -> tuple[int, dict[str, Any]]:
    raw_limit = max(1, _int_param(params, "limit", 100))
    payload = ann.spend_history(limit=raw_limit)
    payload["spend_config"] = ann.spend_config()
    payload["wallet_endpoint"] = "/api/openrouter/wallet"
    payload["note"] = "Spend ledger is local annotation run spend. Wallet balance comes live from OpenRouter."
    return 200, with_local_source_metadata(
        payload,
        "annotation spend ledger",
        LOCAL_ANNOTATION_LEDGER_SOURCE_LABEL,
        "Local runtime annotation spend ledger; not Palimpsest truth and not the OpenRouter wallet balance.",
    )


def annotation_diagnostics_payload() -> dict[str, Any]:
    started = time.perf_counter()
    with db_connect() as conn:
        payload = ann.diagnostics(conn)
    payload["latency"] = {"total_ms": _elapsed_ms(started), "source": "read_api.annotation_diagnostics_payload"}
    return payload


def confidence_gate_payload(_params: dict[str, list[str]] | None = None) -> dict[str, Any]:
    """Live child/mother/father identity + infra + telemetry truth gate.

    Runs backend/tools/suite_confidence_gate.py in-process so its
    completion_permission/PASS/NO PASS verdict is reachable over HTTP instead
    of only via manual CLI, which is how it stayed unsurfaced and unused
    despite already proving the child<=father identity contract live.

    This scans all 13 child tables plus several self-HTTP probes and measured
    ~60s end to end; callers must go through cached_confidence_gate_payload(),
    not this function directly, or every hit will be a ~60s request.
    """
    started = time.perf_counter()
    try:
        from backend.tools import suite_confidence_gate  # deferred: manager.py imports read_api, so this
        # must load after read_api has finished initializing, not at module import time.

        report = suite_confidence_gate.build_report()
    except Exception as exc:  # noqa: BLE001 - surface as a failed gate, not a 500
        report = {
            "schema_version": "suite-live-confidence-gate-v1",
            "completion_permission": "DENIED",
            "denied_gates": ["confidence_gate_runtime_error"],
            "gates": [],
            "error": str(exc)[:2000],
        }
    report["latency"] = {"total_ms": _elapsed_ms(started), "source": "read_api.confidence_gate_payload"}
    return report


def cached_confidence_gate_payload(params: dict[str, list[str]]) -> dict[str, Any]:
    return runtime_optional.redis_read_through_json(
        route="/api/confidence-gate",
        namespace="read_api.confidence_gate",
        version="suite-live-confidence-gate-v1",
        params=params,
        key_params={},
        ttl_seconds=_redis_route_cache_ttl_seconds("CONFIDENCE_GATE", 120, maximum=300),
        source="live child/mother/father identity + infra + telemetry gate",
        source_label="source: live confidence gate (postgres + api probes)",
        freshness_token=lambda _params: _redis_freshness_token("confidence-gate"),
        live_builder=confidence_gate_payload,
    )


def cached_annotation_telemetry_payload(params: dict[str, list[str]]) -> tuple[int, dict[str, Any]]:
    type_key = (params.get("type") or ["x"])[0]
    if type_key not in ann.LANES:
        return annotation_telemetry_payload(params)
    payload = runtime_optional.redis_read_through_json(
        route="/api/annotation/telemetry",
        namespace="read_api.annotation.telemetry",
        version="suite-annotation-telemetry-v1",
        params=params,
        ttl_seconds=_redis_route_cache_ttl_seconds("ANNOTATION_TELEMETRY", 60, maximum=300),
        source="annotation father telemetry",
        source_label=PRODUCT_SOURCE_LABEL,
        freshness_token=lambda _params: _redis_freshness_token("annotation-telemetry"),
        live_builder=lambda p: annotation_telemetry_payload(p)[1],
    )
    return 200, payload


def annotation_telemetry_payload(params: dict[str, list[str]]) -> tuple[int, dict[str, Any]]:
    started = time.perf_counter()
    type_key = (params.get("type") or ["x"])[0]
    if type_key not in ann.LANES:
        return 400, {"error": "unknown type", "type": type_key}
    raw_limit = max(1, int((params.get("limit") or ["500"])[0]))
    limit = min(5000, raw_limit)
    kind = ann.LANES[type_key]["kind"]
    rows_out: list[dict[str, Any]] = []
    latencies: list[int] = []
    totals = {
        "rows": 0,
        "ok": 0,
        "failed": 0,
        "usd": 0.0,
        "input_tokens": 0,
        "output_tokens": 0,
        "total_tokens": 0,
        "images": 0,
    }
    by_model: Counter[str] = Counter()
    by_run: Counter[str] = Counter()
    seen_event_ids: set[str] = set()
    with db_connect() as conn:
        query_started = time.perf_counter()
        db_rows = conn.execute(
            "SELECT palimpsest_id, title, happened_at, metadata_json, events_json "
            "FROM palimpsest WHERE kind=? AND COALESCE(metadata_json,'') LIKE '%annotation_telemetry%' "
            "ORDER BY updated_at DESC LIMIT ?",
            (kind, limit),
        ).fetchall()
        query_ms = _elapsed_ms(query_started)
    for row in db_rows:
        d = dict(row) if isinstance(row, dict) else {
            "palimpsest_id": row[0], "title": row[1], "happened_at": row[2],
            "metadata_json": row[3], "events_json": row[4],
        }
        meta = _json_payload(d.get("metadata_json"), {})
        telemetry = meta.get("annotation_telemetry") if isinstance(meta, dict) else {}
        telemetry = telemetry if isinstance(telemetry, dict) else {}
        latest = telemetry.get("latest") if isinstance(telemetry.get("latest"), dict) else {}
        cost = latest.get("cost") if isinstance(latest.get("cost"), dict) else {}
        latency = latest.get("latency") if isinstance(latest.get("latency"), dict) else {}
        model_stats = latest.get("model_stats") if isinstance(latest.get("model_stats"), dict) else {}
        status = str(latest.get("status") or "")
        run_id = str(latest.get("run_id") or "")
        event_rows = _json_payload(d.get("events_json"), [])
        annotation_events = [
            item for item in (event_rows if isinstance(event_rows, list) else [])
            if isinstance(item, dict) and str(item.get("event_type") or "").startswith("llm.annotation.")
        ]
        for event in annotation_events:
            event_id = str(event.get("event_id") or "")
            if event_id and event_id in seen_event_ids:
                continue
            if event_id:
                seen_event_ids.add(event_id)
            event_cost = event.get("cost") if isinstance(event.get("cost"), dict) else {}
            event_latency = event.get("latency") if isinstance(event.get("latency"), dict) else {}
            event_status = str(event.get("status") or "")
            event_model_stats = event.get("model_stats") if isinstance(event.get("model_stats"), dict) else {}
            totals["rows"] += 1
            totals["usd"] += float(event_cost.get("usd") or 0.0)
            totals["input_tokens"] += int(event_cost.get("input_tokens") or 0)
            totals["output_tokens"] += int(event_cost.get("output_tokens") or 0)
            totals["total_tokens"] += int(event_cost.get("total_tokens") or 0)
            totals["images"] += int(event_cost.get("images") or 0)
            if event_status == "ok":
                totals["ok"] += 1
            elif event_status == "failed":
                totals["failed"] += 1
            total_ms = int(float(event_latency.get("total_ms") or 0))
            if total_ms:
                latencies.append(total_ms)
            event_model = str(event_cost.get("model") or event_model_stats.get("model") or "")
            if event_model:
                by_model[event_model] += 1
            event_run_id = str((event.get("workflow") or {}).get("run_id") or "")
            if event_run_id:
                by_run[event_run_id] += 1
        rows_out.append({
            "palimpsest_id": d.get("palimpsest_id"),
            "title": d.get("title"),
            "happened_at": d.get("happened_at"),
            "run_id": run_id,
            "status": status,
            "event_type": latest.get("event_type"),
            "occurred_at": latest.get("occurred_at"),
            "cost": cost,
            "latency": latency,
            "model_stats": model_stats,
            "error": latest.get("error") or "",
            "annotation_event_count": len(annotation_events),
        })
    summary = {
        **{key: (round(value, 8) if key == "usd" else value) for key, value in totals.items()},
        "palimpsest_rows": len(rows_out),
        "events": totals["rows"],
        "avg_usd_per_event": round(totals["usd"] / totals["rows"], 8) if totals["rows"] else 0.0,
        "latency_ms": {
            "avg": round(sum(latencies) / len(latencies), 2) if latencies else 0,
            "p50": _percentile(latencies, 50) if latencies else 0,
            "p95": _percentile(latencies, 95) if latencies else 0,
            "max": max(latencies) if latencies else 0,
        },
        "success_rate": round(totals["ok"] / totals["rows"], 4) if totals["rows"] else 0.0,
        "failure_rate": round(totals["failed"] / totals["rows"], 4) if totals["rows"] else 0.0,
        "by_model": dict(by_model.most_common()),
        "by_run": dict(by_run.most_common()),
    }
    payload = {
        "schema_version": "suite-annotation-telemetry-v1",
        "type": type_key,
        "limit": limit,
        "summary": summary,
        "rows": rows_out,
        "latency": {
            "total_ms": _elapsed_ms(started),
            "query_ms": query_ms,
            "source": "read_api.annotation_telemetry_payload",
        },
    }
    return 200, with_product_source_metadata(
        payload,
        "annotation telemetry father rows",
        source_detail="Annotation telemetry is selected from Palimpsest father row metadata and event packets.",
    )


def _annotation_run_worker(
    type_key: str,
    limit: int,
    mode: str,
    run_id: str,
    row_ids: list[str] | None = None,
    save_as_version: bool = False,
    action_id: str = "",
    budget_usd: float = 0.0,
) -> None:
    lock_scope = _annotation_action_lock_scope(type_key)
    try:
        with action_queue.action_lock(lock_scope, blocking=False) as lock:
            if not lock.get("acquired"):
                if action_id:
                    action_queue.mark_event_status(
                        action_id,
                        "dead_letter",
                        error="annotation lane lock busy; run did not start",
                        consumer={"component": "read_api._annotation_run_worker", "run_id": run_id, "lock": lock},
                    )
                ann._append_run_log({  # type: ignore[attr-defined]
                    "ts": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S"),
                    "event": "run_error",
                    "run_id": run_id,
                    "type": type_key,
                    "mode": mode,
                    "error": "annotation lane lock busy; run did not start",
                })
                return
            if action_id:
                action_queue.mark_event_status(
                    action_id,
                    "consumed",
                    consumer={"component": "read_api._annotation_run_worker", "run_id": run_id, "lock": lock},
                )
            with db_connect() as conn:
                ann.annotate(
                    conn,
                    type_key,
                    limit=limit,
                    mode=mode,
                    run_id=run_id,
                    target_ids=row_ids or None,
                    save_as_version=save_as_version,
                    budget_usd=budget_usd,
                )
            if action_id:
                action_queue.record_progress_event(
                    action_id,
                    "action.completed",
                    status="completed",
                    metadata={"component": "read_api._annotation_run_worker", "run_id": run_id},
                )
    except Exception as exc:  # noqa: BLE001 - surface background failures in run-status.
        if action_id:
            try:
                action_queue.mark_event_status(
                    action_id,
                    "dead_letter",
                    error=str(exc)[:1000],
                    consumer={"component": "read_api._annotation_run_worker", "run_id": run_id},
                )
            except Exception:
                pass
        try:
            ann._append_run_log({  # type: ignore[attr-defined]
                "ts": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S"),
                "event": "run_error",
                "run_id": run_id,
                "type": type_key,
                "mode": mode,
                "error": str(exc)[:1000],
            })
        except Exception:
            pass


class _CacheBypass(Exception):
    """Tunnel a non-200 (code, payload) result out of a cache live_builder uncached."""

    def __init__(self, result: tuple[int, dict[str, Any]]) -> None:
        super().__init__("cache bypass")
        self.result = result


# Single source of truth for the remaining UI GET reads served through Redis.
# redis_status_payload() reads this same table for its coverage accounting, so
# the reported cached-route list can never drift from what is actually wired.
REDIS_UI_READ_CACHE_SPECS: dict[str, dict[str, Any]] = {
    "/api/palimpsest/streams": {"namespace": "read_api.palimpsest.streams", "version": "suite-palimpsest-streams-v1", "ttl": ("STREAMS", 60, 300), "source": "palimpsest stream registry"},
    "/api/palimpsest/source-refs": {"namespace": "read_api.palimpsest.source_refs", "version": "suite-palimpsest-source-refs-v1", "ttl": ("SOURCE_REFS", 60, 300), "source": "palimpsest source refs"},
    "/api/palimpsest/calendar": {"namespace": "read_api.palimpsest.calendar", "version": "suite-palimpsest-calendar-v1", "ttl": ("CALENDAR", 120, 300), "source": "palimpsest father calendar projection"},
    "/api/palimpsest/token-stats": {"namespace": "read_api.palimpsest.token_stats", "version": "suite-palimpsest-token-stats-v1", "ttl": ("TOKEN_STATS", 120, 300), "source": "palimpsest father token summary"},
    "/api/palimpsest/ai-usage": {"namespace": "read_api.palimpsest.ai_usage", "version": "suite-palimpsest-ai-usage-v1", "ttl": ("AI_USAGE", 120, 300), "source": "assistant usage source-detail summary"},
    "/api/palimpsest/observability": {"namespace": "read_api.palimpsest.observability", "version": "suite-palimpsest-observability-v1", "ttl": ("OBSERVABILITY", 120, 300), "source": "observability read model"},
    "/api/palimpsest/aichat/recent-threads": {"namespace": "read_api.aichat.recent_threads", "version": "suite-aichat-recent-threads-v1", "ttl": ("AICHAT_RECENT", 120, 300), "source": "aichat child source-detail exception"},
    "/api/palimpsest/aichat/thread": {"namespace": "read_api.aichat.thread", "version": "suite-aichat-thread-v1", "ttl": ("AICHAT_THREAD", 120, 300), "source": "aichat child source-detail exception"},
    "/api/palimpsest/tool": {"namespace": "read_api.palimpsest.tool", "version": "suite-palimpsest-tool-v1", "ttl": ("TOOL_PAGE", 120, 300), "source": "tool child source-detail exception"},
    "/api/palimpsest/meeting": {"namespace": "read_api.palimpsest.meeting", "version": "suite-palimpsest-meeting-v1", "ttl": ("MEETING_DETAIL", 120, 300), "source": "meeting child source-detail exception"},
    "/api/registry": {"namespace": "read_api.registry", "version": "suite-registry-v1", "ttl": ("REGISTRY", 30, 120), "source": "suite registry/control read model"},
    "/api/data/tables": {"namespace": "read_api.data.tables", "version": "suite-data-tables-v1", "ttl": ("DATA_TABLES", 120, 300), "source": "admin/source-detail table list"},
    "/api/data/table": {"namespace": "read_api.data.table", "version": "suite-data-table-v1", "ttl": ("DATA_TABLE", 120, 300), "source": "admin/source-detail table browser"},
    "/api/annotation/preview": {"namespace": "read_api.annotation.preview", "version": "suite-annotation-preview-v1", "ttl": ("ANNOTATION_PREVIEW", 60, 300), "source": "annotation lane profile preview"},
    "/api/annotation/packet-preview": {"namespace": "read_api.annotation.packet_preview", "version": "suite-annotation-packet-preview-v1", "ttl": ("ANNOTATION_PACKET", 30, 120), "source": "annotation packet preview"},
    "/api/annotation/runs": {"namespace": "read_api.annotation.runs", "version": "suite-annotation-runs-v1", "ttl": ("ANNOTATION_RUNS", 60, 300), "source": "local annotation run ledger"},
    "/api/annotation/spend": {"namespace": "read_api.annotation.spend", "version": "suite-annotation-spend-v1", "ttl": ("ANNOTATION_SPEND", 60, 300), "source": "local annotation spend ledger"},
    "/api/switchboard/companies": {"namespace": "read_api.switchboard.companies", "version": "suite-switchboard-companies-v1", "ttl": ("SWITCHBOARD_COMPANIES", 120, 300), "source": "switchboard project-tree source-detail read model"},
    "/api/switchboard/task-ledger": {"namespace": "read_api.switchboard.task_ledger", "version": "suite-switchboard-task-ledger-v1", "ttl": ("SWITCHBOARD_TASK_LEDGER", 120, 300), "source": "palimpsest father switchboard task ledger"},
    "/api/palimpsest/topic": {"namespace": "read_api.palimpsest.topic", "version": "suite-palimpsest-topic-v1", "ttl": ("TOPIC", 60, 300), "source": "palimpsest father topic view"},
    "/api/palimpsest/related": {"namespace": "read_api.palimpsest.related", "version": "suite-palimpsest-related-v1", "ttl": ("RELATED", 60, 300), "source": "palimpsest father relationship view"},
}

# UI GET reads that intentionally stay direct; each needs a reason a human accepts.
REDIS_LIVE_BY_DESIGN: dict[str, str] = {
    "/api/health": "liveness probe must never be served from cache",
    "/api/palimpsest/actions": "live action/pull progress polling; staleness here breaks running-job UX",
    "/api/annotation/run-status": "live paid-run progress polling",
    "/api/openrouter/wallet": "live provider money balance; a cached balance is a lie about funds",
    "/api/openrouter/config": "credential configuration read",
    "/api/infra/status": "live infra probes; caching would report dead services as alive",
}


def cached_ui_read(route: str, params: dict[str, list[str]], builder: Any, *, key_path: str = "") -> tuple[int, dict[str, Any]]:
    spec = REDIS_UI_READ_CACHE_SPECS[route]
    ttl_name, ttl_default, ttl_max = spec["ttl"]
    freshness_paths = _cache_freshness_paths(route, params)

    def live(p: dict[str, list[str]]) -> dict[str, Any]:
        result = builder(p)
        if isinstance(result, tuple):
            code, payload = result
            if code != 200:
                raise _CacheBypass((code, payload))
            return payload
        return result

    try:
        payload = runtime_optional.redis_read_through_json(
            route=route,
            namespace=spec["namespace"],
            version=spec["version"],
            params=params,
            key_params={**params, "_path": [key_path]} if key_path else None,
            ttl_seconds=_redis_route_cache_ttl_seconds(ttl_name, ttl_default, maximum=ttl_max),
            source=spec["source"],
            source_label=spec.get("source_label"),
            freshness_token=lambda _params: _redis_freshness_token(spec["namespace"], *freshness_paths),
            live_builder=live,
        )
    except _CacheBypass as bypass:
        return bypass.result
    return 200, payload


def _rag_collection_dim(collection: str, components: Mapping[str, Any]) -> int:
    if collection == RAG_MEDIA_COLLECTION or collection.endswith("_media"):
        return int(components.get("MEDIA_DIM") or RAG_DEFAULT_MEDIA_DIM)
    return int(components.get("TEXT_DIM") or RAG_DEFAULT_TEXT_DIM)


def _rag_collection(collection: str) -> Any:
    components = _rag_components()
    Collection = components["Collection"]
    return Collection(collection, _rag_collection_dim(collection, components))


def _rag_metadata_rows(collection: str) -> list[dict[str, Any]]:
    path = RAG_ROOT / "collections" / collection / "meta.jsonl"
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    try:
        with path.open(encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if not line.strip():
                    continue
                try:
                    payload = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(payload, dict):
                    rows.append(payload)
    except OSError:
        return rows
    return rows


def _rag_existing_keys(collection: str, key: str = "doc_id") -> set[str]:
    try:
        return _rag_collection(collection).existing_keys(key)
    except Exception:  # noqa: BLE001 - source list should still render setup diagnostics
        pass
    keys: set[str] = set()
    for payload in _rag_metadata_rows(collection):
        value = payload.get(key)
        if value:
            keys.add(str(value))
    return keys


def _rag_collection_count(collection: str) -> int:
    try:
        return int(_rag_collection(collection).count())
    except Exception:  # noqa: BLE001
        pass
    return len(_rag_metadata_rows(collection))


def _rag_collection_info(collection: str) -> dict[str, Any]:
    try:
        return dict(_rag_collection(collection).info())
    except Exception as error:  # noqa: BLE001
        components: dict[str, Any] = {}
        try:
            components = _rag_components()
        except Exception:
            pass
        return {
            "name": collection,
            "backend": "unavailable",
            "backend_error": str(error),
            "vector_backend": False,
            "port": None,
            "persistence_path": str(RAG_ROOT / "collections" / collection / "store.sqlite3"),
            "metadata_path": str(RAG_ROOT / "collections" / collection / "meta.jsonl"),
            "count": len(_rag_metadata_rows(collection)),
            "dim": _rag_collection_dim(collection, components) if components else 0,
            "last_inserted_at": "",
        }


def _rag_backend_info() -> dict[str, Any]:
    info = _rag_collection_info(RAG_TEXT_COLLECTION)
    return {
        "backend": info.get("backend") or "sqlite-vec",
        "backend_version": info.get("backend_version") or "",
        "vector_backend": bool(info.get("vector_backend")),
        "port": info.get("port"),
        "port_note": "no port: sqlite-vec is embedded in the Suite Python process",
        "persistence_root": str(RAG_ROOT / "collections"),
    }


def _rag_collection_last_embed_time(collections: list[dict[str, Any]]) -> str:
    timestamps = [str(item.get("last_inserted_at") or "") for item in collections if item.get("last_inserted_at")]
    return max(timestamps) if timestamps else ""


def _rag_collection_count_total(collections: list[dict[str, Any]]) -> int:
    return int(sum(int(item.get("count") or 0) for item in collections))


def _rag_collection_count_nonempty(collections: list[dict[str, Any]]) -> int:
    return int(sum(1 for item in collections if int(item.get("count") or 0) > 0))


def _rag_collection_count_all(collections: list[dict[str, Any]]) -> int:
    return len(collections)


def _rag_collection_key_counts(collection: str, key: str) -> Counter[str]:
    try:
        return Counter(_rag_collection(collection).key_counts(key))
    except Exception:  # noqa: BLE001
        pass
    counts: Counter[str] = Counter()
    for payload in _rag_metadata_rows(collection):
        if payload.get(key):
            counts[str(payload[key])] += 1
    return counts


def _rag_legacy_collection_count(collection: str) -> int:
    try:
        return len(_rag_metadata_rows(collection))
    except Exception:
        return 0


def _rag_source_contract(surface_kind: str) -> dict[str, Any]:
    return {
        **PRODUCT_READ_CONTRACT,
        "source_label": PRODUCT_SOURCE_LABEL,
        "source_kind": PRODUCT_SOURCE_KIND,
        "surface_kind": surface_kind,
        "rule": "RAG is a consumption lane over the Palimpsest father table only; source list, transfer, and search never read child tables.",
        "transfer_rule": "Child facts must first be projected into palimpsest before they can be embedded or searched by RAG.",
    }


def _rag_components() -> dict[str, Any]:
    if not RAG_ROOT.exists():
        raise RuntimeError(f"RAG root missing: {RAG_ROOT}")
    if str(RAG_ROOT) not in sys.path:
        sys.path.insert(0, str(RAG_ROOT))
    from common import (  # type: ignore
        MEDIA_DIM,
        MULTIMODAL_EMBED_MODEL,
        TEXT_DIM,
        TEXT_EMBED_MODEL,
        embed_image,
        embed_multimodal_texts,
        embed_texts,
        openrouter_key,
        openrouter_key_source,
    )
    from store import Collection  # type: ignore

    return {
        "Collection": Collection,
        "TEXT_EMBED_MODEL": TEXT_EMBED_MODEL,
        "MULTIMODAL_EMBED_MODEL": MULTIMODAL_EMBED_MODEL,
        "MEDIA_DIM": int(MEDIA_DIM or RAG_DEFAULT_MEDIA_DIM),
        "TEXT_DIM": int(TEXT_DIM or RAG_DEFAULT_TEXT_DIM),
        "embed_image": embed_image,
        "embed_multimodal_texts": embed_multimodal_texts,
        "embed_texts": embed_texts,
        "openrouter_key": openrouter_key,
        "openrouter_key_source": openrouter_key_source,
    }


def _rag_key_or_error(components: Mapping[str, Any]) -> tuple[str, str]:
    try:
        key = str(components["openrouter_key"]() or "")
    except SystemExit as error:
        return "", str(error.code or error)
    except Exception as error:  # noqa: BLE001 - API must surface key/config failures as JSON
        return "", str(error)
    if not key:
        return "", "OpenRouter key is empty"
    return key, ""


def _rag_annotation_count(annotation: Any) -> int:
    if isinstance(annotation, dict):
        return sum(1 for value in annotation.values() if value not in ("", None, [], {}))
    if isinstance(annotation, list):
        return len(annotation)
    return 0


def _rag_media_refs(metadata: Any) -> list[dict[str, Any]]:
    meta = metadata if isinstance(metadata, dict) else {}
    refs = meta.get("media_refs") if isinstance(meta.get("media_refs"), list) else []
    return [item for item in refs if isinstance(item, dict)]


def _rag_trim_media_ref(ref: dict[str, Any]) -> dict[str, Any]:
    return {
        "kind": str(ref.get("kind") or ""),
        "storage": str(ref.get("storage") or ""),
        "path": str(ref.get("path") or ""),
        "source_url": str(ref.get("source_url") or ""),
        "poster_url": str(ref.get("poster_url") or ""),
        "exists": bool(ref.get("exists")) if "exists" in ref else bool(str(ref.get("path") or "")),
    }


def _rag_resolve_media_path(path_value: Any) -> Path | None:
    text = str(path_value or "").strip()
    if not text:
        return None
    path = Path(text).expanduser()
    if not path.is_absolute():
        path = ROOT / path
    if path.exists():
        return path
    live = _existing_or_live(path)
    return live if live.exists() else None


def _rag_annotation_state(annotation: Any) -> str:
    return "annotated" if _rag_annotation_count(annotation) else "unannotated"


def _rag_source_url_for_row(row: Mapping[str, Any], metadata: Mapping[str, Any]) -> str:
    for key in ("source_url", "post_url", "url", "canonical_url"):
        value = str(metadata.get(key) or "").strip()
        if value.startswith(("http://", "https://")):
            return value
    source_system = str(row.get("source_system") or "").lower()
    source_record_id = str(row.get("source_record_id") or "").strip()
    if source_system in {"x", "twitter", "twit", "x_scraper"} and source_record_id:
        return f"https://x.com/i/web/status/{source_record_id}"
    return ""


def _rag_metadata_text_parts(metadata: Mapping[str, Any]) -> list[str]:
    parts: list[str] = []
    for key in ("post_text", "comments_text", "body_text", "search_text", "full_text", "thread_text", "content_text", "transcript_text", "ocr_text"):
        value = str(metadata.get(key) or "").strip()
        if value and not value.startswith("<redacted:"):
            parts.append(f"{key}: {value[:4000]}")
    human = metadata.get("human_readable_fields")
    if isinstance(human, dict):
        for key, value in human.items():
            if isinstance(value, str) and value.strip() and not value.strip().startswith("<redacted:"):
                parts.append(f"{key}: {value.strip()[:2000]}")
    refs = metadata.get("external_refs") if isinstance(metadata.get("external_refs"), list) else []
    for ref in refs[:12]:
        if isinstance(ref, dict):
            label = str(ref.get("label") or ref.get("title") or ref.get("content_type") or "external_ref")
            url = str(ref.get("url") or ref.get("source_url") or "")
            if url:
                parts.append(f"{label}: {url}")
    return parts


def _rag_doc_for_palimpsest_row(row: Mapping[str, Any]) -> dict[str, Any]:
    metadata = _json_payload(row.get("metadata_json"), {})
    metadata = metadata if isinstance(metadata, dict) else {}
    annotation = _json_payload(row.get("annotation_json"), {})
    annotation = annotation if isinstance(annotation, dict) else {}
    media_refs = [_rag_trim_media_ref(ref) for ref in _rag_media_refs(metadata)]
    text_parts = [
        f"Palimpsest ID: {row.get('palimpsest_id')}",
        f"Kind: {row.get('kind')}",
        f"Title: {row.get('title') or ''}",
        f"Summary: {row.get('summary') or ''}",
        f"Happened at: {row.get('happened_at') or ''}",
        f"Source: {row.get('source_system') or ''} {row.get('source_record_id') or ''}",
        "",
        str(row.get("full_text") or row.get("body_text") or row.get("search_text") or row.get("body_preview") or ""),
    ]
    metadata_text = _rag_metadata_text_parts(metadata)
    if metadata_text:
        text_parts.extend(["", "METADATA_TEXT:", *metadata_text])
    thread_text = str(row.get("thread_text") or "").strip()
    if thread_text:
        text_parts.extend(["", "THREAD:", thread_text])
    if annotation:
        text_parts.extend(["", "ANNOTATION_JSON:", json.dumps(annotation, ensure_ascii=False, sort_keys=True)[:5000]])
    if media_refs:
        media_lines = [
            " | ".join(
                part
                for part in (
                    ref.get("kind"),
                    ref.get("storage"),
                    ref.get("path") or ref.get("source_url"),
                )
                if part
            )
            for ref in media_refs[:24]
        ]
        text_parts.extend(["", "ATTACHED_MEDIA:", *media_lines])
    text = "\n".join(part for part in text_parts if part is not None).strip()
    if len(text) > 16000:
        text = text[:16000].rstrip()
    return {
        "doc_id": str(row.get("palimpsest_id") or ""),
        "palimpsest_id": str(row.get("palimpsest_id") or ""),
        "kind": str(row.get("kind") or ""),
        "title": str(row.get("title") or ""),
        "summary": str(row.get("summary") or ""),
        "timestamp": str(row.get("happened_at") or row.get("captured_at") or ""),
        "source_system": str(row.get("source_system") or ""),
        "source_record_id": str(row.get("source_record_id") or ""),
        "source_url": _rag_source_url_for_row(row, metadata),
        "source_path": str(row.get("source_path") or ""),
        "annotation_state": _rag_annotation_state(annotation),
        "annotation_count": _rag_annotation_count(annotation),
        "media_refs": media_refs,
        "image_refs": [ref for ref in media_refs if "image" in str(ref.get("kind") or ref.get("storage") or "").lower()],
        "video_refs": [ref for ref in media_refs if "video" in str(ref.get("kind") or ref.get("storage") or ref.get("path") or "").lower()],
        "text": text,
    }


def _rag_media_docs_for_palimpsest_row(row: Mapping[str, Any], *, max_items: int = 6) -> list[dict[str, Any]]:
    metadata = _json_payload(row.get("metadata_json"), {})
    media_docs: list[dict[str, Any]] = []
    image_suffixes = {".jpg", ".jpeg", ".png", ".webp"}
    for ref in _rag_media_refs(metadata):
        path = _rag_resolve_media_path(ref.get("path"))
        if not path or path.suffix.lower() not in image_suffixes:
            continue
        basis = str(path) or str(ref.get("source_url") or "")
        digest = hashlib.sha1(basis.encode("utf-8")).hexdigest()[:20]
        media_docs.append(
            {
                "doc_id": f"{row.get('palimpsest_id')}:media:{digest}",
                "palimpsest_id": str(row.get("palimpsest_id") or ""),
                "kind": str(row.get("kind") or ""),
                "title": str(row.get("title") or ""),
                "timestamp": str(row.get("happened_at") or row.get("captured_at") or ""),
                "media_kind": str(ref.get("kind") or ""),
                "storage": str(ref.get("storage") or ""),
                "path": str(path),
                "source_url": str(ref.get("source_url") or ""),
                "mime_type": mimetypes.guess_type(path.name)[0] or "image/jpeg",
                "embedding_type": "image",
                "text": "\n".join(
                    part
                    for part in (
                        f"Palimpsest ID: {row.get('palimpsest_id')}",
                        f"Title: {row.get('title') or ''}",
                        f"Summary: {row.get('summary') or ''}",
                        f"Media kind: {ref.get('kind') or ''}",
                        f"Storage: {ref.get('storage') or ''}",
                        f"Path: {path}",
                        f"Source URL: {ref.get('source_url') or ''}",
                    )
                    if part
                ),
            }
        )
        if len(media_docs) >= max_items:
            break
    return media_docs


def _rag_media_metadata_doc_for_palimpsest_row(row: Mapping[str, Any]) -> dict[str, Any] | None:
    doc = _rag_doc_for_palimpsest_row(row)
    media_refs = doc.get("media_refs") or []
    if not media_refs:
        return None
    media_lines = []
    for ref in media_refs[:40]:
        if not isinstance(ref, Mapping):
            continue
        media_lines.append(
            " | ".join(
                part
                for part in (
                    str(ref.get("kind") or ""),
                    str(ref.get("storage") or ""),
                    str(ref.get("path") or ref.get("source_url") or ""),
                    str(ref.get("poster_url") or ""),
                )
                if part
            )
        )
    text = "\n".join(
        part
        for part in (
            f"Palimpsest ID: {doc.get('palimpsest_id')}",
            f"Kind: {doc.get('kind')}",
            f"Title: {doc.get('title')}",
            f"Summary: {doc.get('summary')}",
            f"Timestamp: {doc.get('timestamp')}",
            f"Source: {doc.get('source_system')} {doc.get('source_record_id')}",
            "MEDIA_REFS:",
            *media_lines,
            "FATHER_TEXT:",
            str(doc.get("text") or "")[:6000],
        )
        if part
    )
    return {
        "doc_id": f"{doc.get('palimpsest_id')}:media:metadata",
        "palimpsest_id": str(doc.get("palimpsest_id") or ""),
        "kind": str(doc.get("kind") or ""),
        "title": str(doc.get("title") or ""),
        "summary": str(doc.get("summary") or ""),
        "timestamp": str(doc.get("timestamp") or ""),
        "source_system": str(doc.get("source_system") or ""),
        "source_record_id": str(doc.get("source_record_id") or ""),
        "source_url": str(doc.get("source_url") or ""),
        "media_kind": "metadata",
        "embedding_type": "metadata_text",
        "media_ref_count": len(media_refs),
        "text": text[:12000],
    }


def rag_status_payload(_params: dict[str, list[str]] | None = None) -> dict[str, Any]:
    try:
        components = _rag_components()
        text_model = str(components.get("TEXT_EMBED_MODEL") or "")
        media_model = str(components.get("MULTIMODAL_EMBED_MODEL") or "")
        text_dim = int(components.get("TEXT_DIM") or RAG_DEFAULT_TEXT_DIM)
        media_dim = int(components.get("MEDIA_DIM") or RAG_DEFAULT_MEDIA_DIM)
        configured = True
        key, key_error = _rag_key_or_error(components)
        key_present = bool(key)
        key_source = str(components.get("openrouter_key_source", lambda: "unknown")())
    except Exception as error:  # noqa: BLE001 - status endpoint should explain local setup failures
        text_model = "qwen/qwen3-embedding-8b"
        media_model = "google/gemini-embedding-2"
        text_dim = RAG_DEFAULT_TEXT_DIM
        media_dim = RAG_DEFAULT_MEDIA_DIM
        configured = False
        key_present = False
        setup_error = str(error)
        key_error = setup_error
        key_source = "unknown"
    else:
        setup_error = ""
    collections = [
        {**_rag_collection_info(RAG_TEXT_COLLECTION), "kind": "father_text", "active": True, "model": text_model},
        {**_rag_collection_info(RAG_MEDIA_COLLECTION), "kind": "father_media_multimodal", "active": True, "model": media_model},
        {**_rag_collection_info("x_text"), "kind": "legacy_x_text_direct", "active": False, "model": text_model},
        {**_rag_collection_info("x_media"), "kind": "legacy_x_media_direct", "active": False, "model": media_model},
    ]
    active_collections = [item for item in collections if item.get("active")]
    backend_info = _rag_backend_info()
    with db_connect() as conn:
        by_kind = [
            {"kind": str(row["kind"] or ""), "count": int(row["c"] or 0)}
            for row in conn.execute(
                "SELECT kind, COUNT(*) AS c FROM palimpsest WHERE status='active' GROUP BY kind ORDER BY c DESC"
            ).fetchall()
        ]
        father_total = int(sum(item["count"] for item in by_kind))
    return {
        "schema_version": "suite-rag-status-v1",
        "source_contract": _rag_source_contract("rag status/source/search/transfer"),
        **backend_info,
        "status": "ok" if configured and key_present and backend_info.get("vector_backend") else "setup_error",
        "model": text_model,
        "text_model": text_model,
        "media_model": media_model,
        "text_dim": text_dim,
        "media_dim": media_dim,
        "openrouter_key_present": key_present,
        "gemini_key_present": False,
        "key_source": key_source,
        "configured": configured and key_present,
        "key_error": key_error,
        "setup_error": setup_error,
        "keyword_fallback_enabled": False,
        "search_access_method": "sqlite_vec_vector",
        "collection_count": _rag_collection_count_all(active_collections),
        "nonempty_collection_count": _rag_collection_count_nonempty(active_collections),
        "index_count": _rag_collection_count_total(active_collections),
        "total_collection_count_including_legacy": _rag_collection_count_all(collections),
        "total_index_count_including_legacy": _rag_collection_count_total(collections),
        "last_embed_time": _rag_collection_last_embed_time(collections),
        "collections": collections,
        "father": {"total": father_total, "by_kind": by_kind},
        "source_count": father_total,
        "rag_root": str(RAG_ROOT),
        "source_label": PRODUCT_SOURCE_LABEL,
    }


def rag_sources_payload(params: dict[str, list[str]]) -> dict[str, Any]:
    limit = min(max(_int_param(params, "limit", 80), 1), 300)
    kind = str((params.get("kind") or [""])[0] or "").strip()
    query = str((params.get("q") or [""])[0] or "").strip()
    where = ["status='active'"]
    values: list[Any] = []
    if kind:
        where.append("kind = ?")
        values.append(kind)
    if query:
        needle = f"%{query}%"
        where.append(
            "(title LIKE ? OR summary LIKE ? OR COALESCE(search_text,'') LIKE ? "
            "OR COALESCE(body_text,'') LIKE ? OR COALESCE(full_text,'') LIKE ? "
            "OR COALESCE(annotation_json,'') LIKE ? OR COALESCE(metadata_json,'') LIKE ?)"
        )
        values.extend([needle] * 7)
    text_keys = _rag_existing_keys(RAG_TEXT_COLLECTION)
    media_key_counts = _rag_collection_key_counts(RAG_MEDIA_COLLECTION, "palimpsest_id")
    sql = (
        "SELECT palimpsest_id, kind, title, summary, status, source_system, source_record_id, source_path, "
        "happened_at, captured_at, privacy_level, body_preview, body_text, search_text, full_text, thread_text, "
        "metadata_json, annotation_json, word_count "
        "FROM palimpsest WHERE "
        + " AND ".join(where)
        + " ORDER BY COALESCE(captured_at, happened_at, updated_at, created_at) DESC LIMIT ?"
    )
    rows: list[dict[str, Any]] = []
    with db_connect() as conn:
        for row in conn.execute(sql, (*values, limit)).fetchall():
            item = dict(row)
            metadata = _json_payload(item.get("metadata_json"), {})
            annotation = _json_payload(item.get("annotation_json"), {})
            refs = _rag_media_refs(metadata)
            annotation_count = _rag_annotation_count(annotation)
            palimpsest_id = str(item.get("palimpsest_id") or "")
            rows.append(
                {
                    "palimpsest_id": palimpsest_id,
                    "kind": str(item.get("kind") or ""),
                    "title": str(item.get("title") or ""),
                    "summary": str(item.get("summary") or item.get("body_preview") or ""),
                    "date": str(item.get("happened_at") or item.get("captured_at") or ""),
                    "source_system": str(item.get("source_system") or ""),
                    "source_record_id": str(item.get("source_record_id") or ""),
                    "privacy_level": str(item.get("privacy_level") or ""),
                    "word_count": int(item.get("word_count") or 0),
                    "text_chars": len(str(item.get("full_text") or item.get("body_text") or item.get("search_text") or item.get("body_preview") or "")),
                    "annotation_state": _rag_annotation_state(annotation),
                    "annotation_count": annotation_count,
                    "media_count": len(refs),
                    "image_count": sum(1 for ref in refs if "image" in str(ref.get("kind") or ref.get("storage") or "").lower()),
                    "video_count": sum(1 for ref in refs if "video" in str(ref.get("kind") or ref.get("storage") or ref.get("path") or "").lower()),
                    "indexed": palimpsest_id in text_keys,
                    "indexed_text": palimpsest_id in text_keys,
                    "indexed_media_count": int(media_key_counts.get(palimpsest_id, 0)),
                }
            )
    return {
        "schema_version": "suite-rag-sources-v1",
        "source_label": PRODUCT_SOURCE_LABEL,
        "source_kind": PRODUCT_SOURCE_KIND,
        "source_contract": _rag_source_contract("rag source list"),
        "limit": limit,
        "kind": kind,
        "q": query,
        "rows": rows,
    }


def _rag_ids_from_body(body: Mapping[str, Any]) -> list[str]:
    raw = body.get("palimpsest_ids")
    if raw is None:
        raw = body.get("ids")
    if isinstance(raw, str):
        raw_items = [item.strip() for item in raw.split(",")]
    elif isinstance(raw, list):
        raw_items = [str(item or "").strip() for item in raw]
    else:
        raw_items = []
    return list(dict.fromkeys(item for item in raw_items if item))


def rag_transfer_post(body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    ids = _rag_ids_from_body(body)
    if not ids:
        return 400, {"error": "palimpsest_ids required", "accepted_fields": ["palimpsest_ids", "ids"]}
    if len(ids) > 200:
        return 400, {"error": "too many ids", "max": 200}
    try:
        # explicit 0 must mean "text only" - `or 24` would swallow it
        raw_media_limit = body.get("media_limit")
        media_limit = min(max(int(24 if raw_media_limit is None else raw_media_limit), 0), 500)
    except (TypeError, ValueError):
        return 400, {"error": "media_limit must be an integer"}
    placeholders = ",".join("?" for _ in ids)
    sql = (
        "SELECT palimpsest_id, kind, title, summary, status, source_system, source_record_id, source_path, "
        "happened_at, captured_at, privacy_level, body_preview, body_text, search_text, full_text, thread_text, "
        "metadata_json, annotation_json, word_count FROM palimpsest "
        f"WHERE status='active' AND palimpsest_id IN ({placeholders})"
    )
    with db_connect() as conn:
        rows_by_id = {str(row["palimpsest_id"]): dict(row) for row in conn.execute(sql, tuple(ids)).fetchall()}
    rows = [rows_by_id[item] for item in ids if item in rows_by_id]
    if not rows:
        return 404, {"error": "no active father rows found", "ids": ids}
    try:
        components = _rag_components()
    except Exception as error:  # noqa: BLE001
        return 503, {"error": "rag config error", "detail": str(error), "source_contract": _rag_source_contract("rag transfer")}
    key, key_error = _rag_key_or_error(components)
    if not key:
        return 503, {"error": "OpenRouter key not configured", "detail": key_error, "source_contract": _rag_source_contract("rag transfer")}
    Collection = components["Collection"]
    text_collection = Collection(RAG_TEXT_COLLECTION, int(components["TEXT_DIM"]))
    media_collection = Collection(RAG_MEDIA_COLLECTION, int(components["MEDIA_DIM"]))
    text_existing = _rag_existing_keys(RAG_TEXT_COLLECTION)
    media_existing = _rag_existing_keys(RAG_MEDIA_COLLECTION)
    text_docs = [_rag_doc_for_palimpsest_row(row) for row in rows]
    new_text_docs = [doc for doc in text_docs if doc["doc_id"] and doc["doc_id"] not in text_existing]
    if new_text_docs:
        try:
            vectors = components["embed_texts"]([doc["text"] or " " for doc in new_text_docs], key)
        except Exception as error:  # noqa: BLE001
            return 503, {
                "schema_version": "suite-rag-transfer-v1",
                "status": "error",
                "error": f"text embedding failed: {str(error)[:220]}",
                "access_method": "sqlite_vec_insert",
                "backend": "sqlite-vec",
                "vector_backend": True,
                "fallback": False,
                "keyword_fallback": False,
                "source_label": PRODUCT_SOURCE_LABEL,
                "source_contract": _rag_source_contract("rag transfer"),
                "model": str(components.get("TEXT_EMBED_MODEL") or ""),
                "text_model": str(components.get("TEXT_EMBED_MODEL") or ""),
                "media_model": str(components.get("MULTIMODAL_EMBED_MODEL") or ""),
                "key_source": str(components.get("openrouter_key_source", lambda: "unknown")()),
                "requested": len(ids),
                "found": len(rows),
                "inserted_text": 0,
                "skipped_text": len(text_docs) - len(new_text_docs),
            }
        text_collection.insert(vectors, new_text_docs)
    media_docs: list[dict[str, Any]] = []
    media_text_docs: list[dict[str, Any]] = []
    seen_media_doc_ids = set(media_existing)
    video_refs_attached = 0
    total_media_candidates = 0
    for row in rows:
        doc = _rag_doc_for_palimpsest_row(row)
        video_refs_attached += len(doc.get("video_refs") or [])
        media_meta_doc = _rag_media_metadata_doc_for_palimpsest_row(row) if media_limit > 0 else None
        if media_meta_doc and media_meta_doc["doc_id"] not in seen_media_doc_ids:
            media_text_docs.append(media_meta_doc)
            seen_media_doc_ids.add(media_meta_doc["doc_id"])
        if media_limit > 0:
            row_media = _rag_media_docs_for_palimpsest_row(row)
            total_media_candidates += len(row_media)
            for media_doc in row_media:
                if media_doc["doc_id"] not in seen_media_doc_ids:
                    media_docs.append(media_doc)
                    seen_media_doc_ids.add(media_doc["doc_id"])
                if len(media_docs) >= media_limit:
                    break
            if len(media_docs) >= media_limit:
                break
    inserted_media_text = 0
    failed_media_text = ""
    if media_text_docs:
        try:
            vectors = components["embed_multimodal_texts"]([doc.get("text") or " " for doc in media_text_docs], key)
            media_collection.insert(vectors, media_text_docs)
            inserted_media_text = len(media_text_docs)
        except Exception as error:  # noqa: BLE001
            failed_media_text = str(error)[:180]
    inserted_media = 0
    failed_media: list[dict[str, str]] = []
    for media_doc in media_docs:
        path = Path(str(media_doc.get("path") or ""))
        try:
            vector = components["embed_image"](path.read_bytes(), str(media_doc.get("mime_type") or "image/jpeg"), key)
            media_collection.insert([vector], [media_doc])
            inserted_media += 1
        except Exception as error:  # noqa: BLE001 - a single missing/bad image must not fail text transfer
            failed_media.append({"path": str(path), "error": str(error)[:180]})
    return 200, {
        "schema_version": "suite-rag-transfer-v1",
        "status": "ok",
        "access_method": "sqlite_vec_insert",
        "backend": "sqlite-vec",
        "vector_backend": True,
        "fallback": False,
        "keyword_fallback": False,
        "source_label": PRODUCT_SOURCE_LABEL,
        "source_contract": _rag_source_contract("rag transfer"),
        "model": str(components.get("TEXT_EMBED_MODEL") or ""),
        "text_model": str(components.get("TEXT_EMBED_MODEL") or ""),
        "media_model": str(components.get("MULTIMODAL_EMBED_MODEL") or ""),
        "key_source": str(components.get("openrouter_key_source", lambda: "unknown")()),
        "palimpsest_ids": [str(row.get("palimpsest_id") or "") for row in rows],
        "requested": len(ids),
        "found": len(rows),
        "inserted_text": len(new_text_docs),
        "skipped_text": len(text_docs) - len(new_text_docs),
        "inserted_media": inserted_media + inserted_media_text,
        "inserted_media_images": inserted_media,
        "inserted_media_metadata": inserted_media_text,
        "skipped_media": max(0, total_media_candidates - len(media_docs)),
        "failed_media": failed_media,
        "failed_media_metadata": failed_media_text,
        "video_refs_attached": video_refs_attached,
        "collections": {
            RAG_TEXT_COLLECTION: _rag_collection_count(RAG_TEXT_COLLECTION),
            RAG_MEDIA_COLLECTION: _rag_collection_count(RAG_MEDIA_COLLECTION),
        },
    }


def rag_search_payload(params: dict[str, list[str]]) -> tuple[int, dict[str, Any]]:
    query = str((params.get("q") or params.get("query") or [""])[0] or "").strip()
    if not query:
        return 400, {"error": "q is required", "source_contract": _rag_source_contract("rag search")}
    limit = min(max(_int_param(params, "limit", _int_param(params, "k", 8)), 1), 50)
    kind = str((params.get("kind") or [""])[0] or "").strip()
    collection_scope = str((params.get("collection") or ["all"])[0] or "all").strip().lower()
    try:
        components = _rag_components()
    except Exception as error:  # noqa: BLE001
        return 503, {
            "schema_version": "suite-rag-search-v1",
            "status": "error",
            "error": f"rag config error: {error}",
            "q": query,
            "kind": kind,
            "limit": limit,
            "access_method": "sqlite_vec_vector_unavailable",
            "vector_backend": False,
            "fallback": False,
            "keyword_fallback": False,
            "source_label": PRODUCT_SOURCE_LABEL,
            "source_contract": _rag_source_contract("rag search"),
            "results": [],
        }
    Collection = components["Collection"]
    text_collection = Collection(RAG_TEXT_COLLECTION, int(components["TEXT_DIM"]))
    media_collection = Collection(RAG_MEDIA_COLLECTION, int(components["MEDIA_DIM"]))
    text_collection_count = text_collection.count()
    media_collection_count = media_collection.count()
    collection_count = text_collection_count + media_collection_count
    if not collection_count:
        return 200, {
            "schema_version": "suite-rag-search-v1",
            "status": "empty",
            "q": query,
            "kind": kind,
            "limit": limit,
            "collection": collection_scope,
            "collection_count": 0,
            "text_collection_count": text_collection_count,
            "media_collection_count": media_collection_count,
            "access_method": "sqlite_vec_vector",
            "backend": "sqlite-vec",
            "vector_backend": True,
            "fallback": False,
            "keyword_fallback": False,
            "empty_reason": "palimpsest_text and palimpsest_media are empty; use /api/rag/transfer first",
            "source_label": PRODUCT_SOURCE_LABEL,
            "source_contract": _rag_source_contract("rag search"),
            "results": [],
        }
    key, key_error = _rag_key_or_error(components)
    if not key:
        return 503, {
            "schema_version": "suite-rag-search-v1",
            "status": "error",
            "error": f"OpenRouter key not configured: {key_error}",
            "q": query,
            "kind": kind,
            "limit": limit,
            "collection_count": collection_count,
            "text_collection_count": text_collection_count,
            "media_collection_count": media_collection_count,
            "access_method": "sqlite_vec_vector",
            "backend": "sqlite-vec",
            "vector_backend": True,
            "fallback": False,
            "keyword_fallback": False,
            "source_label": PRODUCT_SOURCE_LABEL,
            "source_contract": _rag_source_contract("rag search"),
            "results": [],
        }
    hits: list[dict[str, Any]] = []
    search_top_k = max(limit * 8, 64)
    if collection_scope in {"all", "text", RAG_TEXT_COLLECTION} and text_collection_count:
        try:
            text_vector = components["embed_texts"]([query], key)[0]
        except Exception as error:  # noqa: BLE001
            return 503, {
                "schema_version": "suite-rag-search-v1",
                "status": "error",
                "error": f"OpenRouter text embedding failed: {str(error)[:180]}",
                "q": query,
                "kind": kind,
                "limit": limit,
                "collection": collection_scope,
                "collection_count": collection_count,
                "text_collection_count": text_collection_count,
                "media_collection_count": media_collection_count,
                "access_method": "sqlite_vec_vector",
                "backend": "sqlite-vec",
                "vector_backend": True,
                "fallback": False,
                "keyword_fallback": False,
                "source_label": PRODUCT_SOURCE_LABEL,
                "source_contract": _rag_source_contract("rag search"),
                "results": [],
            }
        hits.extend(text_collection.search(text_vector, top_k=search_top_k))
    if collection_scope in {"all", "media", RAG_MEDIA_COLLECTION} and media_collection_count:
        try:
            media_vector = components["embed_multimodal_texts"]([query], key)[0]
        except Exception as error:  # noqa: BLE001
            return 503, {
                "schema_version": "suite-rag-search-v1",
                "status": "error",
                "error": f"OpenRouter multimodal text embedding failed: {str(error)[:180]}",
                "q": query,
                "kind": kind,
                "limit": limit,
                "collection": collection_scope,
                "collection_count": collection_count,
                "text_collection_count": text_collection_count,
                "media_collection_count": media_collection_count,
                "access_method": "sqlite_vec_vector",
                "backend": "sqlite-vec",
                "vector_backend": True,
                "fallback": False,
                "keyword_fallback": False,
                "source_label": PRODUCT_SOURCE_LABEL,
                "source_contract": _rag_source_contract("rag search"),
                "results": [],
            }
        hits.extend(media_collection.search(media_vector, top_k=search_top_k))
    hits.sort(key=lambda hit: float(hit.get("score") or 0.0), reverse=True)
    palimpsest_ids = [str(hit.get("palimpsest_id") or hit.get("doc_id") or "") for hit in hits]
    palimpsest_ids = list(dict.fromkeys(pid for pid in palimpsest_ids if pid))
    placeholders = ",".join("?" for _ in palimpsest_ids)
    father_rows: dict[str, dict[str, Any]] = {}
    if placeholders:
        sql = (
            "SELECT palimpsest_id, kind, title, summary, status, source_system, source_record_id, source_path, "
            "happened_at, captured_at, privacy_level, body_preview, body_text, search_text, full_text, thread_text, "
            "metadata_json, annotation_json, word_count FROM palimpsest "
            f"WHERE status='active' AND palimpsest_id IN ({placeholders})"
        )
        with db_connect() as conn:
            father_rows = {str(row["palimpsest_id"]): dict(row) for row in conn.execute(sql, tuple(palimpsest_ids)).fetchall()}
    results: list[dict[str, Any]] = []
    for hit in hits:
        palimpsest_id = str(hit.get("palimpsest_id") or hit.get("doc_id") or "")
        row = father_rows.get(palimpsest_id)
        if not row:
            continue
        if kind and str(row.get("kind") or "") != kind:
            continue
        doc = _rag_doc_for_palimpsest_row(row)
        text = str(doc.get("text") or hit.get("text") or "")
        collection_name = str(hit.get("collection") or RAG_TEXT_COLLECTION)
        if collection_name == RAG_MEDIA_COLLECTION:
            text = str(hit.get("text") or text)
        results.append(
            {
                "palimpsest_id": palimpsest_id,
                "score": float(hit.get("score") or 0.0),
                "distance": float(hit.get("distance") or 0.0),
                "collection": collection_name,
                "backend": str(hit.get("backend") or "sqlite-vec"),
                "vector_backend": True,
                "embedding_type": str(hit.get("embedding_type") or ("media" if collection_name == RAG_MEDIA_COLLECTION else "text")),
                "kind": str(doc.get("kind") or ""),
                "title": str(doc.get("title") or ""),
                "summary": str(doc.get("summary") or ""),
                "timestamp": str(doc.get("timestamp") or ""),
                "source_system": str(doc.get("source_system") or ""),
                "source_record_id": str(doc.get("source_record_id") or ""),
                "source_url": str(doc.get("source_url") or ""),
                "snippet": _plain_snippet(text, query, 180),
                "media_refs": doc.get("media_refs") or [],
                "image_refs": doc.get("image_refs") or [],
                "video_refs": doc.get("video_refs") or [],
                "media_kind": str(hit.get("media_kind") or ""),
                "media_path": str(hit.get("path") or ""),
                "annotation_state": str(doc.get("annotation_state") or ""),
            }
        )
        if len(results) >= limit:
            break
    if not results:
        return 200, {
            "schema_version": "suite-rag-search-v1",
            "status": "empty",
            "q": query,
            "kind": kind,
            "limit": limit,
            "collection": collection_scope,
            "collection_count": collection_count,
            "text_collection_count": text_collection_count,
            "media_collection_count": media_collection_count,
            "model": str(components.get("TEXT_EMBED_MODEL") or ""),
            "text_model": str(components.get("TEXT_EMBED_MODEL") or ""),
            "media_model": str(components.get("MULTIMODAL_EMBED_MODEL") or ""),
            "access_method": "sqlite_vec_vector",
            "backend": "sqlite-vec",
            "vector_backend": True,
            "fallback": False,
            "keyword_fallback": False,
            "empty_reason": "vector search returned no active father rows for the requested filters",
            "source_label": PRODUCT_SOURCE_LABEL,
            "source_contract": _rag_source_contract("rag search"),
            "results": [],
        }
    return 200, {
        "schema_version": "suite-rag-search-v1",
        "status": "ok",
        "q": query,
        "kind": kind,
        "limit": limit,
        "collection": collection_scope,
        "collection_count": collection_count,
        "text_collection_count": text_collection_count,
        "media_collection_count": media_collection_count,
        "access_method": "sqlite_vec_vector",
        "backend": "sqlite-vec",
        "vector_backend": True,
        "fallback": False,
        "keyword_fallback": False,
        "model": str(components.get("TEXT_EMBED_MODEL") or ""),
        "text_model": str(components.get("TEXT_EMBED_MODEL") or ""),
        "media_model": str(components.get("MULTIMODAL_EMBED_MODEL") or ""),
        "key_source": str(components.get("openrouter_key_source", lambda: "unknown")()),
        "source_label": PRODUCT_SOURCE_LABEL,
        "source_contract": _rag_source_contract("rag search"),
        "results": results,
    }


def build_response(path: str, params: dict[str, list[str]] | None = None) -> tuple[int, dict[str, Any]]:
    params = params or {}
    if path in {"/api", "/api/health"}:
        return 200, health_payload()
    if path == "/api/annotation/overview":
        return 200, cached_annotation_overview_payload(params)
    if path == "/api/annotation/preview":
        return cached_ui_read(path, params, annotation_preview_payload)
    if path == "/api/annotation/packet-preview":
        return cached_ui_read(path, params, annotation_packet_preview_payload)
    if path == "/api/annotation/rows":
        return cached_annotation_rows_payload(params)
    if path == "/api/annotation/run-status":
        return annotation_run_status_payload(params)
    if path == "/api/annotation/reannotation-candidates":
        return annotation_reannotation_candidates_payload(params)
    if path == "/api/annotation/runs":
        return cached_ui_read(path, params, annotation_runs_payload)
    if path == "/api/annotation/diagnostics":
        return 200, annotation_diagnostics_payload()
    if path == "/api/confidence-gate":
        return 200, cached_confidence_gate_payload(params)
    if path == "/api/annotation/spend":
        return cached_ui_read(path, params, annotation_spend_history_payload)
    if path == "/api/annotation/spend-history":
        return annotation_spend_history_payload(params)
    if path == "/api/annotation/telemetry":
        return cached_annotation_telemetry_payload(params)
    if path == "/api/openrouter/config":
        return 200, openrouter_config_payload()
    if path == "/api/gemini/config":
        return 200, ann.gemini_config_payload()
    if path == "/api/openrouter/wallet":
        return 200, openrouter_wallet_payload()
    if path == "/api/local-llm/status":
        return 200, local_llm_status_payload()
    if path == "/api/status":
        return 200, cached_status_payload(params)
    if path == "/api/data-model":
        return 200, data_model_api_payload(params)
    if path == "/api/infra/status":
        return 200, infra_status_payload()
    if path == "/api/telemetry/global-ledger":
        return 200, cached_global_telemetry_ledger_payload(params)
    if path == "/api/read-contract":
        return 200, child_read_contract_audit()
    if path == "/api/rag/status":
        return 200, rag_status_payload(params)
    if path == "/api/rag/sources":
        return 200, rag_sources_payload(params)
    if path == "/api/rag/search":
        return rag_search_payload(params)
    if path == "/api/registry":
        return cached_ui_read(path, params, registry_api_payload)
    if path == "/api/tools":
        return 200, cached_tools_registry_api_payload(params)
    if path == "/api/search":
        return 200, cached_search_payload(params)
    if path == "/api/items":
        return 200, cached_items_payload(params)
    if path == "/api/search/items":
        return 200, cached_item_search_payload(params)
    if path == "/api/searchability":
        return 200, searchability_payload(params)
    if path == "/api/data/relationships":
        return data_relationships_payload()
    if path == "/api/data/tables":
        return cached_ui_read(path, params, data_tables_payload)
    if path == "/api/data/table":
        return cached_ui_read(path, params, data_table_payload)
    if path == "/api/search/signals":
        return 200, signals_payload(params)
    if path == "/api/search/newspaper":
        return 200, newspaper_payload(params)
    if path == "/api/code-lines":
        return 200, code_lines_payload()
    if path == "/api/data-lines":
        return 200, data_lines_payload()
    if path == "/api/node":
        return 200, node_payload()
    if path == "/api/lanes":
        return 200, lanes_payload()
    if path == "/api/agent-ops/files":
        return 200, agent_ops_files_payload()
    if path.startswith("/api/lanes/"):
        parts = path.strip("/").split("/")
        if len(parts) == 3:
            return lanes_for_root_payload(parts[2])
        if len(parts) == 4:
            return lane_payload(parts[2], parts[3])
    if path == "/api/suite-data-gate":
        return 200, node_payload()
    if path == "/api/switchboard/companies":
        return cached_ui_read(path, params, lambda _p: switchboard_companies_payload())
    if path == "/api/switchboard/bric-board":
        return 410, {"error": "removed", "replacement": "/api/switchboard/task-ledger"}
    if path == "/api/switchboard/task-ledger":
        return cached_ui_read(path, params, lambda _p: switchboard_task_ledger_payload())
    if path == "/api/palimpsest/topic":
        return cached_ui_read(path, params, topic_payload)
    if path == "/api/palimpsest/related":
        return cached_ui_read(path, params, related_payload)
    if path == "/api/palimpsest/streams":
        return cached_ui_read(path, params, lambda _p: streams_payload())
    if path == "/api/palimpsest/fast-home":
        return 200, cached_palimpsest_fast_home_payload(params)
    if path == "/api/palimpsest/assistant-source-inventory":
        with db_connect() as conn:
            return 200, {"schema_version": "suite-palimpsest-assistant-source-inventory-v1", "sources": source_inventory_payload(conn)}
    if path == "/api/palimpsest/source-refs":
        return cached_ui_read(path, params, lambda _p: source_refs_payload())
    if path == "/api/palimpsest/activities":
        return 200, cached_activities_payload(params)
    if path == "/api/palimpsest/activity-index":
        return 200, cached_activity_index_payload(params)
    if path == "/api/palimpsest/calendar":
        return cached_ui_read(path, params, calendar_payload)
    if path == "/api/palimpsest/token-stats":
        return cached_ui_read(path, params, token_stats_payload)
    if path == "/api/palimpsest/ai-usage":
        return cached_ui_read(path, params, ai_period_usage_payload)
    if path == "/api/palimpsest/aichat/recent-threads":
        return cached_ui_read(path, params, aichat_recent_threads_payload)
    if path.startswith("/api/palimpsest/aichat/thread/"):
        return cached_ui_read("/api/palimpsest/aichat/thread", params, lambda p: aichat_thread_payload(path.rsplit("/", 1)[-1], p), key_path=path)
    if path == "/api/palimpsest/observability":
        return cached_ui_read(path, params, observability_payload)
    if path.startswith("/api/palimpsest/tool/"):
        return cached_ui_read("/api/palimpsest/tool", params, lambda p: tool_payload(path.rsplit("/", 1)[-1], p), key_path=path)
    if path.startswith("/api/palimpsest/meeting/"):
        return cached_ui_read("/api/palimpsest/meeting", params, lambda _p: meeting_detail_payload(path.rsplit("/", 1)[-1]), key_path=path)
    if path == "/api/palimpsest/actions":
        return 200, action_status_payload(params)
    if path == "/api/palimpsest/finance/downloads-scan":
        return finance_downloads_scan_payload(params)
    return 404, {"error": "not found", "path": path}


READ_API_LOG = ROOT / "runtime" / "logs" / "read-api.log"


def _log_request(method: str, path: str, seconds: float) -> None:
    """#17: one line per request with compute time + which engine served it. Simple,
    append-only, never raises into the request path."""
    duration_ms = int(seconds * 1000)
    try:
        READ_API_LOG.parent.mkdir(parents=True, exist_ok=True)
        with READ_API_LOG.open("a") as fh:
            fh.write(f"{datetime.now(UTC).isoformat()} {method} {path} {duration_ms:.0f}ms engine={suite_db.engine()}\n")
    except Exception:
        pass
    try:
        runtime_optional.record_api_request(method, path, duration_ms=duration_ms, engine=suite_db.engine())
    except Exception:
        pass


class SuiteReadApiHandler(BaseHTTPRequestHandler):
    server_version = "SuiteReadAPI/1.0"

    def do_GET(self) -> None:
        _t0 = time.perf_counter()
        try:
            self._route_get()
        except Exception:
            logger.error("unhandled GET %s", self.path, exc_info=True)
            self._safe_write_error()
        finally:
            _log_request("GET", self.path, time.perf_counter() - _t0)

    def _route_get(self) -> None:
        parsed = urlparse(self.path)
        params = parse_qs(parsed.query)
        if parsed.path == "/palimpsest-fast":
            self._write_html_file(PALIMPSEST_FAST_HTML)
            return
        if parsed.path == "/api/palimpsest/media":
            self._write_media(parsed.query)
            return
        if parsed.path == "/annotation/live":
            self._write_html(200, annotation_live_page_html(params))
            return
        if parsed.path == "/annotation/review":
            self._write_html(200, annotation_review_page_html(params))
            return
        if parsed.path == "/annotation/packet":
            self._write_html(200, annotation_packet_page_html(params))
            return
        if parsed.path == "/annotation/failures":
            self._write_html(200, annotation_failures_page_html(params))
            return
        if parsed.path in {"/", "/status"}:
            self._write_html(200, status_page_html())
            return
        if parsed.path == "/switchboard":
            self._write_html(200, switchboard_page_html())
            return
        if parsed.path == "/switchboard/ledger":
            self._write_html(200, switchboard_explain_page_html())
            return
        if parsed.path == "/data":
            self._write_html(200, data_browser_page_html())
            return
        status, payload = build_response(parsed.path, params)
        self._write_json(status, payload)

    def do_POST(self) -> None:
        _t0 = time.perf_counter()
        try:
            self._route_post()
        except Exception:
            logger.error("unhandled POST %s", self.path, exc_info=True)
            self._safe_write_error()
        finally:
            _log_request("POST", self.path, time.perf_counter() - _t0)

    def _safe_write_error(self) -> None:
        """Best-effort 500 response. Headers may already be partially sent by
        the failing handler, in which case this just gives up quietly rather
        than raising a second exception on top of the first."""
        try:
            self._write_json(500, {"error": "internal_error", "detail": "see runtime/logs/read-api-errors.log"})
        except Exception:
            pass

    def _route_post(self) -> None:
        parsed = urlparse(self.path)
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        if parsed.path == "/annotation/cancel":
            form = parse_qs(raw.decode("utf-8", "ignore"))
            run_id = str((form.get("run_id") or [""])[0]).strip()
            if not run_id:
                self._write_html(400, _annotation_html_shell("Annotation cancel", "<div class='card pad bad'>run_id is required</div>"))
                return
            ann.request_cancel(run_id)
            self.send_response(303)
            self.send_header("Location", f"/annotation/live?run_id={quote(run_id)}")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        try:
            body = json.loads(raw.decode("utf-8") or "{}")
        except json.JSONDecodeError:
            self._write_json(400, {"error": "invalid json"})
            return
        status, payload = action_post_payload(parsed.path, body if isinstance(body, dict) else {})
        self._write_json(status, payload)

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self._write_headers()
        self.end_headers()

    def log_message(self, fmt: str, *args: Any) -> None:
        return

    def _write_json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
        self.send_response(status)
        self._write_headers()
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _write_html(self, status: int, body: str) -> None:
        encoded = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def _write_html_file(self, path: Path) -> None:
        if not path.exists():
            self._write_html(404, "<!doctype html><title>Missing</title><p>Palimpsest fast UI file is missing.</p>")
            return
        self._write_html(200, path.read_text(encoding="utf-8"))

    def _write_media(self, query: str) -> None:
        params = parse_qs(query)
        raw_path = unquote((params.get("path") or [""])[0])
        view = str((params.get("view") or [""])[0])
        try:
            path = _resolve_meeting_path(raw_path).expanduser().resolve()
            # Read-only serving roots: meeting library artifacts + the media-table store
            # (data/children/media/runtime) so the media tool can render real thumbnails. No writes.
            allowed_roots = [
                (MEETING_EXTRACTOR_ROOT / "library").resolve(),
                MEDIA_ROOT.resolve(),
                (COMMUNICATIONS_ROOT / "media").resolve(),
                # Proof screenshots are first-class media rows (ingested with
                # Palimpsest fathers); without this root every proof thumbnail
                # 403s and Chrome reports ERR_BLOCKED_BY_ORB in the media tool.
                (ROOT / "agent-ops" / "proof").resolve(),
                (DATA_ROOT / "children" / "x" / "runtime" / "screenshots").resolve(),
                (DATA_ROOT / "children" / "x" / "runtime" / "media").resolve(),
                (PRATIKR_PUBLIC_DATA_ROOT / "maps").resolve(),
                (PRATIKR_PUBLIC_DATA_ROOT / "charts").resolve(),
                *[root.resolve() for root in DOWNLOADS_MEDIA_ROOTS if root.exists()],
            ]
            if not any(root == path or root in path.parents for root in allowed_roots):
                raise ValueError("outside allowed media roots")
        except (OSError, ValueError):
            self.send_error(403, "media path is outside the allowed media roots")
            return
        if not path.exists() or not path.is_file():
            self.send_error(404, "media file not found")
            return
        content_type = _media_content_type(path)
        x_screenshot_root = (DATA_ROOT / "children" / "x" / "runtime" / "screenshots").resolve()
        if view == "x-post-left" and content_type.startswith("image/") and (path == x_screenshot_root or x_screenshot_root in path.parents):
            cropped = _x_post_left_crop(path)
            if cropped:
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(cropped)))
                self.end_headers()
                self.wfile.write(cropped)
                return
        size = path.stat().st_size
        range_header = self.headers.get("Range", "")
        start = 0
        end = size - 1
        status = 200
        if range_header.startswith("bytes="):
            spec = range_header.removeprefix("bytes=").split(",", 1)[0]
            first, _, last = spec.partition("-")
            try:
                if first:
                    start = int(first)
                if last:
                    end = int(last)
                if start < 0 or end < start or start >= size:
                    raise ValueError
                end = min(end, size - 1)
                status = 206
            except ValueError:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.end_headers()
                return
        length = end - start + 1
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        with path.open("rb") as handle:
            handle.seek(start)
            remaining = length
            while remaining > 0:
                chunk = handle.read(min(1024 * 1024, remaining))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)

    def _write_headers(self) -> None:
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")


def _media_content_type(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in {".mp4", ".m4v"}:
        return "video/mp4"
    if suffix == ".mov":
        return "video/quicktime"
    if suffix == ".m4a":
        return "audio/mp4"
    if suffix == ".wav":
        return "audio/wav"
    if suffix in {".jpg", ".jpeg"}:
        return "image/jpeg"
    if suffix == ".png":
        return "image/png"
    if suffix == ".webp":
        return "image/webp"
    if suffix == ".gif":
        return "image/gif"
    if suffix == ".vtt":
        return "text/vtt; charset=utf-8"
    if suffix == ".txt":
        return "text/plain; charset=utf-8"
    return "application/octet-stream"


def _x_post_left_crop(path: Path) -> bytes:
    try:
        from PIL import Image

        with Image.open(path) as image:
            rgb = image.convert("RGB")
            width, height = rgb.size
            crop_width = width if width < 700 else max(240, int(width * 0.27))
            crop = rgb.crop((0, 0, min(width, crop_width), height))
            out = io.BytesIO()
            crop.save(out, format="PNG")
            return out.getvalue()
    except Exception:
        return b""


def _with_node_meta(conn: sqlite3.Connection, payload: dict[str, Any], row: dict[str, Any]) -> dict[str, Any]:
    return {**_node_meta(conn, row), **payload, "freshness": row["freshness"]}


def _node_meta(conn: sqlite3.Connection, row: dict[str, Any]) -> dict[str, Any]:
    m = meta(conn)
    return {
        "node_type": m.get("node_type", NODE_TYPE),
        "node_id": m.get("node_id", node_id_value()),
        "privacy_default": m.get("privacy_default", PRIVACY_DEFAULT),
        "storage": active_storage_info(),
        "generated_at": row.get("generated_at") or m.get("generated_at"),
    }


def _root_labels(cfg: dict[str, Any]) -> dict[str, str]:
    return {key: str(value.get("label") or key) for key, value in (cfg.get("root_items", {}) or {}).items()}


def _payload_generated_at_from_data(payload: Any) -> str | None:
    if isinstance(payload, dict):
        return payload.get("generated_at") or payload.get("generated")
    return None


def _held_actions(action_ids: list[str]) -> list[dict[str, str]]:
    return [{"action_id": action_id, "state": "hold"} for action_id in action_ids]


def _actions(action_ids: list[str]) -> list[dict[str, str]]:
    return [{"action_id": action_id, "state": "live"} for action_id in action_ids]


def _meeting_metrics(conn: sqlite3.Connection | None = None) -> list[dict[str, Any]]:
    if conn is None:
        return []
    try:
        row = conn.execute(
            """
            SELECT
                SUM(CASE WHEN COALESCE(full_text, '') <> '' THEN 1 ELSE 0 END) AS transcript_rows,
                SUM(CASE WHEN full_text_source LIKE '%/speaker_diarization/%' THEN 1 ELSE 0 END) AS speaker_rows,
                SUM(LENGTH(COALESCE(full_text, ''))) AS transcript_chars,
                MAX(happened_at) AS latest_meeting
            FROM palimpsest
            WHERE kind = 'meeting' AND status = 'active'
            """
        ).fetchone()
        if not row:
            return []
        return [
            {"label": "Transcript rows", "value": int(row["transcript_rows"] or 0)},
            {"label": "Speaker rows", "value": int(row["speaker_rows"] or 0)},
            {"label": "Transcript chars", "value": int(row["transcript_chars"] or 0)},
            {"label": "Latest", "value": _human_datetime(str(row["latest_meeting"] or "")) or "none"},
        ]
    except suite_db.db_errors():
        return []


def _twit_metrics(conn: sqlite3.Connection | None = None) -> list[dict[str, Any]]:
    stats = _twit_counts(conn)
    return [
        {"label": "Posts", "value": stats["posts"]},
        {"label": "Post text rows", "value": stats["post_text_rows"]},
        {"label": "Comment text rows", "value": stats["comment_text_rows"]},
        {"label": "Screenshot rows", "value": stats["screenshot_rows"]},
        {"label": "Latest", "value": _human_datetime(stats["latest_post_timestamp"]) or "none"},
    ]


def _twit_counts(conn: sqlite3.Connection | None = None) -> dict[str, Any]:
    stats = {"posts": 0, "post_text_rows": 0, "comment_text_rows": 0, "screenshot_rows": 0, "latest_post_timestamp": ""}
    if conn is not None:
        try:
            row = conn.execute(
                """
                SELECT COUNT(*) AS posts,
                       SUM(CASE WHEN COALESCE(full_text, '') <> '' THEN 1 ELSE 0 END) AS post_text_rows,
                       SUM(CASE WHEN COALESCE(thread_text, '') <> '' THEN 1 ELSE 0 END) AS comment_text_rows,
                       MAX(happened_at) AS latest_post_timestamp
                FROM palimpsest
                WHERE kind = 'tweet' AND status = 'active'
                """
            ).fetchone()
            if row:
                return {
                    "posts": int(row["posts"] or 0),
                    "post_text_rows": int(row["post_text_rows"] or 0),
                    "comment_text_rows": int(row["comment_text_rows"] or 0),
                    "screenshot_rows": sum(
                        1
                        for item in conn.execute("SELECT metadata_json FROM palimpsest WHERE kind = 'tweet' AND status = 'active'")
                        if _json_payload(item["metadata_json"], {}).get("media_refs")
                    ),
                    "latest_post_timestamp": str(row["latest_post_timestamp"] or ""),
                }
        except suite_db.db_errors():
            pass
    db_path = TWIT_DB
    if db_path.exists():
        try:
            with sqlite3.connect(db_path, factory=ClosingConnection) as conn:
                stats["posts"] = conn.execute("SELECT COUNT(*) FROM posts").fetchone()[0]
                stats["post_text_rows"] = stats["posts"]
                stats["comment_text_rows"] = conn.execute("SELECT COUNT(DISTINCT parent_post_id) FROM comments").fetchone()[0]
                try:
                    stats["screenshot_rows"] = conn.execute("SELECT COUNT(DISTINCT post_id) FROM post_screenshots").fetchone()[0]
                except sqlite3.Error:
                    stats["screenshot_rows"] = 0
                latest = conn.execute(
                    "SELECT latest_post_timestamp FROM posts WHERE latest_post_timestamp IS NOT NULL ORDER BY latest_post_timestamp DESC LIMIT 1"
                ).fetchone()
                stats["latest_post_timestamp"] = latest[0] if latest else ""
        except sqlite3.Error:
            pass
    return stats


def _notes_metrics(conn: sqlite3.Connection | None = None) -> list[dict[str, Any]]:
    if conn is None:
        return []
    try:
        row = conn.execute(
            """
            SELECT COUNT(*) AS rows,
                   SUM(CASE WHEN COALESCE(ocr_text, '') <> '' THEN 1 ELSE 0 END) AS text_rows,
                   SUM(COALESCE(ocr_char_count, 0)) AS ocr_chars,
                   MAX(captured_at) AS latest
            FROM notes
            """
        ).fetchone()
        if not row:
            return []
        return [
            {"label": "Live note rows", "value": int(row["rows"] or 0)},
            {"label": "OCR text rows", "value": int(row["text_rows"] or 0)},
            {"label": "OCR chars", "value": int(row["ocr_chars"] or 0)},
            {"label": "Latest", "value": _human_datetime(str(row["latest"] or "")) or "none"},
        ]
    except suite_db.db_errors():
        return []


def _ai_chat_count_summary() -> dict[str, int]:
    if ASSISTANT_USAGE_LATEST.exists():
        try:
            payload = json.loads(ASSISTANT_USAGE_LATEST.read_text(encoding="utf-8"))
            return {"records": int(payload.get("row_count") or 0)}
        except (OSError, ValueError, TypeError):
            pass
    if ASSISTANT_LATEST_MANIFEST.exists():
        try:
            payload = json.loads(ASSISTANT_LATEST_MANIFEST.read_text(encoding="utf-8"))
            return {"records": int(payload.get("chunk_count") or 0)}
        except (OSError, ValueError, TypeError):
            pass
    if ASSISTANT_TIMELINE_RECORDS.exists():
        try:
            with ASSISTANT_TIMELINE_RECORDS.open(encoding="utf-8") as handle:
                return {"records": sum(1 for line in handle if line.strip())}
        except OSError:
            pass
    return {"records": 0}


def _ai_chat_metrics(conn: sqlite3.Connection | None = None) -> list[dict[str, Any]]:
    if conn is not None:
        db_stats = _ai_chat_db_stats(conn)
        return [
            {"label": "Rows", "value": db_stats["rows"]},
            {"label": "Text rows", "value": db_stats["text_rows"]},
            {"label": "Messages", "value": db_stats["messages"]},
            {"label": "Token receipts", "value": db_stats["token_receipts"]},
            {"label": "Provider tokens", "value": db_stats["provider_tokens"]},
            {"label": "Source families", "value": db_stats["source_families"]},
        ]
    if ASSISTANT_USAGE_LATEST.exists():
        try:
            payload = json.loads(ASSISTANT_USAGE_LATEST.read_text(encoding="utf-8"))
            sources = {item["source"]: item["records"] for item in payload.get("sources", []) or []}
            db_stats = _ai_chat_db_stats(conn)
            return [
                {"label": "Last pull rows", "value": int(payload.get("row_count") or 0)},
                {"label": "Token receipts", "value": db_stats["token_receipts"]},
                {"label": "Provider tokens", "value": db_stats["provider_tokens"]},
                {"label": "Source families", "value": len([value for value in sources.values() if int(value or 0)])},
            ]
        except (OSError, ValueError, TypeError):
            pass
    if ASSISTANT_LATEST_MANIFEST.exists():
        try:
            payload = json.loads(ASSISTANT_LATEST_MANIFEST.read_text(encoding="utf-8"))
            brics = payload.get("assistant_bric_manifests", {}) or {}
            gpt = brics.get("palimpsest-ai-ingest-gpt-openai", {}).get("counts", {}).get("ingested_records", 0)
            claude = brics.get("palimpsest-ai-ingest-claude", {}).get("counts", {}).get("ingested_records", 0)
            return [
                {"label": "GPT/OpenAI records", "value": int(gpt or 0)},
                {"label": "Claude records", "value": int(claude or 0)},
                {"label": "Total chunks", "value": int(payload.get("chunk_count") or 0)},
            ]
        except (OSError, ValueError, TypeError):
            pass
    return [{"label": "Status", "value": "ready for local pull"}]


def _ai_chat_db_stats(conn: sqlite3.Connection | None = None) -> dict[str, int]:
    close_conn = False
    if conn is None:
        conn = db_connect()
        close_conn = True
    try:
        row = conn.execute(
            """
            SELECT
                COUNT(*) AS rows,
                SUM(CASE WHEN COALESCE(content_text, conversation_text, '') <> '' THEN 1 ELSE 0 END) AS text_rows,
                SUM(CASE WHEN row_type = 'message' THEN 1 ELSE 0 END) AS messages,
                SUM(CASE WHEN row_type = 'token_receipt' THEN 1 ELSE 0 END) AS token_receipts,
                SUM(CASE WHEN row_type = 'model_usage' THEN COALESCE(total_tokens, 0) ELSE 0 END) AS provider_tokens,
                COUNT(DISTINCT NULLIF(source_provider, '')) AS source_types,
                COUNT(DISTINCT NULLIF(source_lane_id, '')) AS source_families,
                COUNT(DISTINCT COALESCE(
                    NULLIF(source_chat_id, ''),
                    NULLIF(aichat_chat_id, ''),
                    NULLIF(source_thread_id, ''),
                    NULLIF(source_conversation_id, ''),
                    NULLIF(source_session_id, '')
                )) AS source_sessions
            FROM aichats
            """
        ).fetchone()
        return {
            "rows": int(row["rows"] or 0) if row else 0,
            "text_rows": int(row["text_rows"] or 0) if row else 0,
            "messages": int(row["messages"] or 0) if row else 0,
            "token_receipts": int(row["token_receipts"] or 0) if row else 0,
            "provider_tokens": int(row["provider_tokens"] or 0) if row else 0,
            "source_types": int(row["source_types"] or 0) if row else 0,
            "source_families": int(row["source_families"] or 0) if row else 0,
            "source_sessions": int(row["source_sessions"] or 0) if row else 0,
        }
    finally:
        if close_conn:
            conn.close()


def _ai_chat_compact_stats(conn: sqlite3.Connection | None = None) -> dict[str, Any]:
    """Cheap exact counts for first-paint AI chat UI.

    This intentionally avoids distinct-thread scans, per-day grouping, model
    rollups, and token sums. Those are available from detail endpoints, but they
    are too expensive for default page/status loads.
    """
    close_conn = False
    if conn is None:
        conn = db_connect()
        close_conn = True
    try:
        rows = int(conn.execute("SELECT COUNT(*) AS c FROM aichats").fetchone()["c"] or 0)
        row_types = {
            str(row["row_type"] or ""): int(row["c"] or 0)
            for row in conn.execute("SELECT row_type, COUNT(*) AS c FROM aichats GROUP BY row_type").fetchall()
        }
        latest_action = _latest_ai_chat_pull_output()
        progress = latest_action.get("progress") if isinstance(latest_action.get("progress"), dict) else {}
        pull_stats = latest_action.get("pull_stats") if isinstance(latest_action.get("pull_stats"), dict) else {}
        if not pull_stats:
            pull_stats = _parse_ai_chat_pull_output(str(latest_action.get("stdout_tail") or ""))
        latest_day = ""
        updated_at = str(progress.get("updated_at") or latest_action.get("updated_at") or latest_action.get("created_at") or "")
        if updated_at:
            latest_day = updated_at[:10]
        return {
            "rows": rows,
            "text_rows": 0,
            "messages": int(row_types.get("message", 0)),
            "token_receipts": int(row_types.get("token_receipt", 0)),
            "tool_calls": int(row_types.get("tool_call", 0)),
            "model_usage": int(row_types.get("model_usage", 0)),
            "provider_tokens": 0,
            "source_types": 0,
            "source_families": 0,
            "source_sessions": int(row_types.get("chat", 0)),
            "row_types": row_types,
            "latest_action_id": str(latest_action.get("action_id") or ""),
            "latest_action_result": str(latest_action.get("result") or latest_action.get("status") or ""),
            "latest_action_stage": str(progress.get("stage") or ""),
            "latest_day": latest_day,
            "latest_pull_inserted": int(pull_stats.get("sync_inserted") or pull_stats.get("inserted") or 0),
            "latest_pull_updated": int(pull_stats.get("sync_updated") or pull_stats.get("updated") or 0),
            "cost_detail_deferred": True,
            "token_detail_deferred": True,
        }
    except Exception:
        return {
            "rows": 0,
            "text_rows": 0,
            "messages": 0,
            "token_receipts": 0,
            "tool_calls": 0,
            "model_usage": 0,
            "provider_tokens": 0,
            "source_types": 0,
            "source_families": 0,
            "source_sessions": 0,
            "row_types": {},
            "latest_day": "",
        }
    finally:
        if close_conn:
            conn.close()


def _ai_chat_source_family(source_type: str) -> str:
    if source_type == "chatgpt_web_export":
        return "ChatGPT web export"
    if source_type == "claude_web_export":
        return "Claude web export"
    if source_type == "claude_code_jsonl":
        return "Claude local"
    if source_type in {"codex_session_jsonl", "codex_session", "codex_usage_event"}:
        return "Codex local"
    return source_type


# Lane registry — the one place lanes are defined. Add a lane (or a new model company)
# by adding a row here; the API and UI both read from it. Numbers are still read live
# from the DB; this only carries the lane's identity, owning company, and how it is fed.
#   kind=local  -> fixed on-disk source, not user-editable
#   kind=web    -> account export folder, user-editable in the UI
AI_CHAT_LANES = {
    "codex_local":  {"family": "Codex local",        "company": "OpenAI",    "kind": "local", "default_path": "~/.codex/sessions",  "captures": "Codex CLI local sessions — conversations, messages, tool calls and token receipts."},
    "claude_local": {"family": "Claude local",       "company": "Anthropic", "kind": "local", "default_path": "~/.claude/projects", "captures": "Claude Code local sessions — conversations, messages, tool calls and token receipts."},
    "chatgpt_web":  {"family": "ChatGPT web export", "company": "OpenAI",    "kind": "web",   "default_path": "~/Downloads",        "captures": "ChatGPT account export folder — conversations and messages (export carries no token usage)."},
    "claude_web":   {"family": "Claude web export",  "company": "Anthropic", "kind": "web",   "default_path": "~/Downloads",        "captures": "Claude account export folder — conversations and messages (export carries no token usage)."},
    "llm_enrichment": {"family": "LLM enrichment",   "company": "Mixed",     "kind": "local", "default_path": "data/children/aichats/runtime", "captures": "Specialist transcription, OCR, extraction, and RAG-answer model usage rows, with refreshable estimated cost fields."},
}


AI_CHAT_INSULT_TERMS = (
    "fuck",
    "wtf",
    "cunt",
    "motherfucker",
    "bullshit",
    "dumb",
    "stupid",
    "idiot",
    "garbage",
    "slop",
)


def _ai_chat_source_deltas() -> dict[str, int]:
    """Per-source rows added by the last pull = newest pull source_counts minus the
    one before it. Real, from the pull snapshots already on disk; never raises."""
    try:
        latest = _latest_ai_chat_pull_output()
        prev = _previous_ai_chat_pull_output(exclude_action_id=str(latest.get("action_id") or ""))
        cur = _parse_ai_chat_pull_output(latest.get("stdout_tail") or "").get("source_counts") or {}
        old = _parse_ai_chat_pull_output(prev.get("stdout_tail") or "").get("source_counts") or {}
        if not cur or not old:
            return {}
        return {key: int(cur.get(key, 0) or 0) - int(old.get(key, 0) or 0) for key in cur}
    except Exception:
        return {}


def _ai_chat_model_deltas(conn: sqlite3.Connection | None, latest_action: dict[str, Any]) -> dict[str, dict[str, int]]:
    """Rows/tokens added by the latest pull, grouped by the same model label used
    by the per-model breakdown. This reads DB rows created during that action;
    it does not infer from UI totals."""
    if conn is None:
        return {}
    created_at = str(latest_action.get("created_at") or "").strip()
    if not created_at:
        return {}
    try:
        rows = conn.execute(
            """
            SELECT model,
                   COUNT(*) AS records,
                   COUNT(DISTINCT COALESCE(NULLIF(source_chat_id,''), NULLIF(aichat_chat_id,''), source_record_id)) AS chats,
                   COALESCE(SUM(total_tokens), 0) AS tokens
            FROM aichats
            WHERE created_at >= ?
              AND COALESCE(total_tokens, 0) > 0
              AND COALESCE(model, '') <> ''
            GROUP BY model
            """,
            (created_at,),
        ).fetchall()
    except Exception:
        return {}
    deltas: dict[str, dict[str, int]] = {}
    for row in rows:
        name = (str(row["model"] or "").split(",")[0].strip()) or "(unknown)"
        slot = deltas.setdefault(name, {"tokens": 0, "records": 0, "chats": 0})
        slot["tokens"] += int(row["tokens"] or 0)
        slot["records"] += int(row["records"] or 0)
        slot["chats"] += int(row["chats"] or 0)
    return deltas


def _ai_chat_insultbench_counter(conn: sqlite3.Connection | None) -> dict[str, Any]:
    """Small live counter for the aichats tool. It intentionally counts only totals
    from current user-message rows so it updates after each local pull without
    running the full insultbench scanner."""
    if conn is None:
        return {}
    text_expr = "LOWER(COALESCE(content_text, '') || ' ' || COALESCE(conversation_text, ''))"
    match_sql = " OR ".join(f"{text_expr} LIKE ?" for _ in AI_CHAT_INSULT_TERMS)
    params = tuple(f"%{term}%" for term in AI_CHAT_INSULT_TERMS)
    try:
        scanned = conn.execute(
            """
            SELECT COUNT(*) AS c
            FROM aichats
            WHERE row_type = 'message'
              AND LOWER(COALESCE(role, '')) IN ('user', 'human')
            """
        ).fetchone()
        matched = conn.execute(
            f"""
            SELECT COUNT(*) AS messages,
                   COUNT(DISTINCT COALESCE(NULLIF(source_chat_id,''), NULLIF(aichat_chat_id,''), source_record_id)) AS threads
            FROM aichats
            WHERE row_type = 'message'
              AND LOWER(COALESCE(role, '')) IN ('user', 'human')
              AND ({match_sql})
            """,
            params,
        ).fetchone()
    except Exception:
        return {}
    return {
        "matched_messages": int(matched["messages"] or 0) if matched else 0,
        "matched_threads": int(matched["threads"] or 0) if matched else 0,
        "scanned_user_messages": int(scanned["c"] or 0) if scanned else 0,
        "source": "live_aichats_user_message_terms",
        "terms": list(AI_CHAT_INSULT_TERMS),
    }


def _parse_x_pull_output(text: str) -> dict[str, Any]:
    payload = _json_tail_object(text)
    if not payload:
        return {}
    collect = payload.get("collect") if isinstance(payload.get("collect"), dict) else payload
    sync = payload.get("sync") if isinstance(payload.get("sync"), dict) else {}
    recapture = payload.get("recapture") if isinstance(payload.get("recapture"), dict) else {}
    media = payload.get("media") if isinstance(payload.get("media"), dict) else {}
    run = collect.get("run") if isinstance(collect.get("run"), dict) else {}
    stats = collect.get("stats") if isinstance(collect.get("stats"), dict) else {}
    inserted = sync.get("inserted")
    recapture_summary = recapture.get("summary") if isinstance(recapture.get("summary"), dict) else {}
    media_summary = media.get("summary") if isinstance(media.get("summary"), dict) else {}
    discovery = payload.get("discovery") if isinstance(payload.get("discovery"), dict) else {}
    discovery_summary = discovery.get("summary") if isinstance(discovery.get("summary"), dict) else {}
    return {
        "status": str(payload.get("status") or collect.get("status") or run.get("status") or ""),
        "mode": str(payload.get("mode") or ""),
        "browser_discovery": bool(payload.get("browser_discovery")),
        "posts_saved": _intish(discovery_summary.get("new") or collect.get("posts_saved") or run.get("completed_items")),
        "duplicates": _intish(collect.get("duplicates") or run.get("duplicate_items")),
        "failures": _intish(discovery_summary.get("failed") or collect.get("failures") or run.get("failed_items")),
        "discovery_seen": _intish(discovery_summary.get("seen")),
        "discovery_new": _intish(discovery_summary.get("new")),
        "discovery_duplicates": _intish(discovery_summary.get("duplicates")),
        "discovery_enriched": _intish(discovery_summary.get("enriched")),
        "discovery_ids": str(discovery_summary.get("ids") or ""),
        "recapture_failed": _intish(recapture_summary.get("failed")),
        "recapture_done": _intish(recapture_summary.get("done")),
        "media_saved": _intish(media_summary.get("saved")),
        "media_skipped": _intish(media_summary.get("skipped")),
        "media_failed": _intish(media_summary.get("failed")),
        "sync_status": str(sync.get("status") or ""),
        "replies_saved": _intish(collect.get("replies_saved") or run.get("comments_saved")),
        "latest_post_timestamp": str(stats.get("latest_post_timestamp") or ""),
        "sync_inserted": _intish(inserted) if inserted is not None else None,
        "sync_updated": _intish(sync.get("updated")),
        "sync_skipped": _intish(sync.get("skipped")),
        "db_rows_after": _intish(sync.get("db_rows_after")),
    }


def _x_latest_pull_batch(limit: int = 120) -> dict[str, Any]:
    """Return status IDs newly added by the latest X pull action.

    Recapture/media enrichment touches old posts and must not populate the
    "recent pull" card. New tweet membership is defined by posts first seen
    during the latest x-collect-fresh action.
    """
    if not TWIT_DB.exists():
        return {}
    pulls = sorted(
        (_action_status(path) for path in ACTIONS_DIR.glob("x-collect-fresh-*.json")),
        key=lambda action: str(action.get("updated_at") or action.get("created_at") or ""),
        reverse=True,
    )
    if not pulls:
        return {}
    latest = pulls[0]
    stats = latest.get("x_pull_stats") if isinstance(latest.get("x_pull_stats"), dict) else {}
    if not stats:
        stats = _parse_x_pull_output(str(latest.get("stdout_tail") or ""))
    started_at = str(latest.get("created_at") or "")
    finished_at = str(latest.get("updated_at") or started_at)
    posts_saved = int(stats.get("posts_saved") or 0)
    discovery_ids = [part.strip() for part in str(stats.get("discovery_ids") or "").split(",") if part.strip()]
    if discovery_ids and started_at:
        try:
            with sqlite3.connect(TWIT_DB, factory=ClosingConnection) as x_conn:
                x_conn.row_factory = sqlite3.Row
                placeholders = ",".join("?" for _ in discovery_ids)
                rows = x_conn.execute(
                    f"""
                    SELECT p.status_id AS status_id,
                           p.first_seen_at AS observed_at
                    FROM posts p
                    WHERE COALESCE(p.status_id, '') IN ({placeholders})
                    """,
                    discovery_ids,
                ).fetchall()
        except sqlite3.Error:
            return {}
        observed_by_id = {str(row["status_id"] or ""): str(row["observed_at"] or "") for row in rows if row["status_id"]}
        ordered_ids = [status_id for status_id in discovery_ids if status_id in observed_by_id]
        return {
            "source": "x_http_discovery",
            "observed_date": finished_at[:10],
            "latest_observed_at": max(observed_by_id.values(), default=finished_at),
            "total": int(stats.get("posts_saved") or len(ordered_ids)),
            "ordered_ids": ordered_ids[: int(limit)],
            "observed_by_id": observed_by_id,
            "action_id": str(latest.get("action_id") or ""),
            "basis": "latest_action_new_posts",
        }
    if posts_saved <= 0 or not started_at:
        return {
            "source": "twit",
            "observed_date": finished_at[:10],
            "latest_observed_at": finished_at,
            "total": 0,
            "ordered_ids": [],
            "observed_by_id": {},
            "action_id": str(latest.get("action_id") or ""),
            "basis": "latest_action_new_posts",
        }
    try:
        with sqlite3.connect(TWIT_DB, factory=ClosingConnection) as x_conn:
            x_conn.row_factory = sqlite3.Row
            total_row = x_conn.execute(
                """
                SELECT COUNT(DISTINCT p.status_id) AS total,
                       MAX(p.first_seen_at) AS latest_observed_at
                FROM posts p
                WHERE COALESCE(p.status_id, '') <> ''
                  AND p.first_seen_at >= ?
                  AND p.first_seen_at <= ?
                  AND EXISTS (
                    SELECT 1 FROM post_versions pv
                    WHERE pv.post_id = p.id AND pv.source IN ('twit', 'x_http_discovery')
                  )
                """,
                (started_at, finished_at),
            ).fetchone()
            rows = x_conn.execute(
                """
                SELECT p.status_id AS status_id,
                       p.first_seen_at AS observed_at
                FROM posts p
                WHERE COALESCE(p.status_id, '') <> ''
                  AND p.first_seen_at >= ?
                  AND p.first_seen_at <= ?
                  AND EXISTS (
                    SELECT 1 FROM post_versions pv
                    WHERE pv.post_id = p.id AND pv.source IN ('twit', 'x_http_discovery')
                  )
                ORDER BY p.first_seen_at ASC, p.id ASC
                LIMIT ?
                """,
                (started_at, finished_at, int(limit)),
            ).fetchall()
    except sqlite3.Error:
        return {}
    ordered_ids = [str(row["status_id"] or "") for row in rows if row["status_id"]]
    observed_by_id = {str(row["status_id"] or ""): str(row["observed_at"] or "") for row in rows if row["status_id"]}
    total = int(total_row["total"] or 0) if total_row else 0
    latest_observed_at = str(total_row["latest_observed_at"] or "") if total_row else ""
    return {
        "source": "twit",
        "observed_date": finished_at[:10],
        "latest_observed_at": latest_observed_at or finished_at,
        "total": total,
        "ordered_ids": ordered_ids,
        "observed_by_id": observed_by_id,
        "action_id": str(latest.get("action_id") or ""),
        "basis": "latest_action_new_posts",
    }


def _x_breakdown(conn: sqlite3.Connection | None = None) -> dict[str, Any]:
    """X/Twitter view: total posts, how many the latest collection pulled (the green
    'new' number, parallel to AI chats), and that latest-collection batch of posts for
    the 'last pulled only' viewer. Pull batch membership comes from the X source
    DB's latest observed batch, then resolves through Palimpsest father rows."""
    close_conn = False
    if conn is None:
        conn = db_connect()
        close_conn = True
    try:
        total = int(conn.execute("SELECT COUNT(*) AS c FROM palimpsest WHERE kind = 'tweet'").fetchone()["c"] or 0)
        latest = conn.execute(
            "SELECT substr(captured_at,1,10) AS d, COUNT(*) AS c FROM palimpsest WHERE kind = 'tweet' "
            "GROUP BY substr(captured_at,1,10) ORDER BY d DESC LIMIT 1"
        ).fetchone()
        latest_date = str(latest["d"]) if latest and latest["d"] else ""
        new_count = int(latest["c"] or 0) if latest else 0
        posts = []
        latest_posts_limit = 120
        latest_posts_basis = "palimpsest_captured_at"
        latest_pull_batch = _x_latest_pull_batch(latest_posts_limit)
        latest_pull_ids = latest_pull_batch.get("ordered_ids") if latest_pull_batch else []
        if latest_pull_batch:
            latest_posts_basis = "latest_action_new_posts"
            latest_date = str(latest_pull_batch.get("observed_date") or latest_date)
            new_count = int(latest_pull_batch.get("total") or len(latest_pull_ids))
            observed_by_id = latest_pull_batch.get("observed_by_id") if isinstance(latest_pull_batch.get("observed_by_id"), dict) else {}
            if latest_pull_ids:
                placeholders = ",".join("?" for _ in latest_pull_ids)
                rows = conn.execute(
                    f"""
                    SELECT title, summary, body_text, happened_at, source_record_id, metadata_json
                    FROM palimpsest
                    WHERE kind = 'tweet'
                      AND source_record_id IN ({placeholders})
                    """,
                    tuple(latest_pull_ids),
                ).fetchall()
                by_source = {str(row["source_record_id"] or ""): row for row in rows}
                ordered_rows = [by_source[status_id] for status_id in latest_pull_ids if status_id in by_source]
            else:
                ordered_rows = []
        elif latest_date:
            ordered_rows = conn.execute(
                "SELECT title, summary, body_text, happened_at, source_record_id, metadata_json FROM palimpsest "
                "WHERE kind = 'tweet' AND substr(captured_at,1,10) = ? ORDER BY happened_at DESC LIMIT ?",
                (latest_date, latest_posts_limit),
            ).fetchall()
            observed_by_id = {}
        else:
            ordered_rows = []
            observed_by_id = {}
        for row in ordered_rows:
                source_id = str(row["source_record_id"] or "")
                text = str(row["body_text"] or "") or _clean_x_post_text(_x_post_text(source_id, ""))
                metadata = _json_payload(row["metadata_json"], {})
                metadata = metadata if isinstance(metadata, dict) else {}
                posts.append({
                    "title": str(row["title"] or ""),
                    "text": (text or str(row["summary"] or ""))[:400],
                    "date": str(row["happened_at"] or ""),
                    "post_date": str(row["happened_at"] or ""),
                    "pulled_at": str(observed_by_id.get(source_id) or ""),
                    "id": source_id,
                    "media_refs": metadata.get("media_refs", []),
                    "content_types": metadata.get("content_types", []),
                    "domains": metadata.get("domains", []),
                    "github_repos": metadata.get("github_repos", []),
                    "links": [],
                })
        if posts:
            by_id = {str(item["id"]): item for item in posts if item.get("id")}
            placeholders = ",".join("?" for _ in by_id)
            for row in conn.execute(
                f"""
                SELECT p.source_record_id AS status_id, x.row_type, x.metadata_json
                FROM x
                JOIN palimpsest p ON p.palimpsest_id = x.palimpsest_id
                WHERE p.kind = 'tweet'
                  AND p.source_record_id IN ({placeholders})
                  AND x.row_type IN ('media_ref', 'screenshot')
                """,
                tuple(by_id),
            ).fetchall():
                post = by_id.get(str(row["status_id"] or ""))
                if not post:
                    continue
                meta = _json_payload(row["metadata_json"], {})
                if not isinstance(meta, dict):
                    continue
                if str(row["row_type"] or "") == "screenshot" and isinstance(meta.get("media_ref"), dict):
                    refs = post.setdefault("media_refs", [])
                    if not any(str(item.get("path") or "") == str(meta["media_ref"].get("path") or "") for item in refs if isinstance(item, dict)):
                        refs.append(meta["media_ref"])
                url = str(meta.get("url") or "").strip()
                if url:
                    links = post.setdefault("links", [])
                    if not any(item.get("url") == url for item in links):
                        links.append({
                            "url": url,
                            "domain": str(meta.get("domain") or ""),
                            "content_type": str(meta.get("content_type") or "link"),
                        })
        # The actual last pull (action), separate from when the latest content was captured.
        # last_pull_new = posts captured after the previous pull = what this pull actually added.
        pulls = sorted(
            (_action_status(path) for path in ACTIONS_DIR.glob("x-collect-fresh-*.json")),
            key=lambda a: str(a.get("updated_at") or ""),
            reverse=True,
        )
        last_pull_date = str(pulls[0].get("updated_at") or "")[:10] if pulls else ""
        latest_pull_stats = pulls[0].get("x_pull_stats") if pulls and isinstance(pulls[0].get("x_pull_stats"), dict) else {}
        prev_ts = str(pulls[1].get("updated_at") or "") if len(pulls) > 1 else ""
        last_pull_new = 0
        if latest_pull_stats.get("posts_saved") is not None:
            last_pull_new = int(latest_pull_stats.get("posts_saved") or 0)
        elif latest_pull_stats.get("sync_inserted") is not None:
            last_pull_new = int(latest_pull_stats.get("sync_inserted") or 0)
        elif prev_ts:
            last_pull_new = int(conn.execute(
                "SELECT COUNT(*) AS c FROM palimpsest WHERE kind = 'tweet' AND captured_at > ?",
                (prev_ts,),
            ).fetchone()["c"] or 0)
        return {
            "table": "palimpsest",
            "total": total,
            "latest_date": latest_date,
            "new_count": new_count,
            "latest_posts_total": new_count,
            "latest_posts_shown": len(posts),
            "latest_posts_limit": latest_posts_limit,
            "latest_posts_has_more": bool(new_count > len(posts)),
            "latest_posts_basis": latest_posts_basis,
            "latest_pull_observed_date": str(latest_pull_batch.get("observed_date") or "") if latest_pull_batch else "",
            "latest_pull_observed_at": str(latest_pull_batch.get("latest_observed_at") or "") if latest_pull_batch else "",
            "latest_pull_source": str(latest_pull_batch.get("source") or "") if latest_pull_batch else "",
            "last_pull_date": last_pull_date,
            "last_pull_new": last_pull_new,
            "last_pull": latest_pull_stats,
            "latest_posts": posts,
        }
    except Exception:
        return {}
    finally:
        if close_conn:
            conn.close()


def _ai_chat_breakdown(conn: sqlite3.Connection | None = None, *, detail: bool = False) -> dict[str, Any]:
    """Father-grain composition for the AI chats view: totals, per-source, per-model — all
    read live from the `aichats` child table. Uses only plain GROUP BY scans (the FILTER
    form planned into multi-second seq-scans); token authority is the `model_usage` rollup —
    one row per chat — so receipts are never double-counted. Provenance (the upstream source
    provider) and the table name come straight from the rows, nothing hardcoded. Returns {}
    if the typed columns are absent (e.g. a stale sqlite snapshot) and the view falls back."""
    close_conn = False
    if conn is None:
        conn = db_connect()
        close_conn = True
    try:
        if suite_db.is_postgres() and not detail:
            stats = _ai_chat_father_compact_stats(conn)
            return {
                "count": int(stats.get("rows") or 0),
                "chats": int(stats.get("source_sessions") or 0),
                "responses": int(stats.get("messages") or 0),
                "tokens": int(stats.get("provider_tokens") or 0),
                "by_source": [],
                "models": [],
                "latest_day": stats.get("latest_day") or "",
                "source": stats.get("source"),
                "detail_deferred": True,
                "detail_endpoint": "/api/palimpsest/tool/aichat?detail=1",
                "source_note": "Compact first-paint values come from Palimpsest father metadata. detail=1 scans aichats child rows.",
            }
        kind_counts = {
            str(row["row_type"] or ""): int(row["c"] or 0)
            for row in conn.execute(
                "SELECT row_type, COUNT(*) AS c FROM aichats GROUP BY row_type"
            ).fetchall()
        }
        # per source: counts by row_type (pivoted in Python) — one cheap grouped scan.
        sources: dict[str, dict[str, Any]] = {}
        for row in conn.execute(
            "SELECT source_lane_id AS lane, row_type, COUNT(*) AS c FROM aichats GROUP BY source_lane_id, row_type"
        ).fetchall():
            lane = str(row["lane"] or "")
            rt = str(row["row_type"] or "")
            count = int(row["c"] or 0)
            entry = sources.setdefault(lane, {"lane": lane, "chats": 0, "responses": 0, "count": 0, "tokens": 0, "cost_usd": 0.0, "priced_rows": 0})
            entry["count"] += count
            if rt == "chat":
                entry["chats"] += count
            elif rt == "message":
                entry["responses"] += count
        # model_usage is the provider-token authority. Use grouped aggregation by
        # lane/model so the default tool page does not stream every receipt row.
        provider_tokens = 0
        estimated_cost_usd = 0.0
        priced_rows = 0
        missing_cost_rows = 0
        models: dict[str, dict[str, Any]] = {}
        if suite_db.is_postgres():
            model_usage_sql = """
            SELECT source_lane_id AS lane,
                   COALESCE(NULLIF(model,''), '(unknown)') AS model,
                   COUNT(*) AS rows,
                   COALESCE(SUM(total_tokens), 0) AS tokens,
                   COALESCE(SUM(CASE
                        WHEN (COALESCE(cost_confidence,'') = 'openrouter_catalog_estimate' OR COALESCE(CAST(estimated_cost_usd AS TEXT),'') <> '')
                         AND CAST(estimated_cost_usd AS TEXT) ~ '^[0-9]+(\\.[0-9]+)?$'
                        THEN CAST(estimated_cost_usd AS double precision)
                        ELSE 0.0 END), 0.0) AS cost_usd,
                   SUM(CASE WHEN COALESCE(cost_confidence,'') = 'openrouter_catalog_estimate' OR COALESCE(CAST(estimated_cost_usd AS TEXT),'') <> '' THEN 1 ELSE 0 END) AS priced_rows,
                   SUM(CASE WHEN COALESCE(cost_confidence,'') = 'openrouter_catalog_estimate' OR COALESCE(CAST(estimated_cost_usd AS TEXT),'') <> '' THEN 0 ELSE 1 END) AS missing_cost_rows
            FROM aichats
            WHERE row_type = 'model_usage' AND COALESCE(total_tokens, 0) > 0
            GROUP BY source_lane_id, COALESCE(NULLIF(model,''), '(unknown)')
            """
        else:
            model_usage_sql = """
            SELECT source_lane_id AS lane,
                   COALESCE(NULLIF(model,''), '(unknown)') AS model,
                   COUNT(*) AS rows,
                   COALESCE(SUM(total_tokens), 0) AS tokens,
                   COALESCE(SUM(CASE WHEN COALESCE(cost_confidence,'') = 'openrouter_catalog_estimate' OR COALESCE(CAST(estimated_cost_usd AS TEXT),'') <> '' THEN CAST(estimated_cost_usd AS REAL) ELSE 0 END), 0) AS cost_usd,
                   SUM(CASE WHEN COALESCE(cost_confidence,'') = 'openrouter_catalog_estimate' OR COALESCE(CAST(estimated_cost_usd AS TEXT),'') <> '' THEN 1 ELSE 0 END) AS priced_rows,
                   SUM(CASE WHEN COALESCE(cost_confidence,'') = 'openrouter_catalog_estimate' OR COALESCE(CAST(estimated_cost_usd AS TEXT),'') <> '' THEN 0 ELSE 1 END) AS missing_cost_rows
            FROM aichats
            WHERE row_type = 'model_usage' AND COALESCE(total_tokens, 0) > 0
            GROUP BY source_lane_id, COALESCE(NULLIF(model,''), '(unknown)')
            """
        for row in conn.execute(model_usage_sql).fetchall():
            lane = str(row["lane"] or "")
            tok = int(row["tokens"] or 0)
            provider_tokens += tok
            source_slot = sources.setdefault(lane, {"lane": lane, "chats": 0, "responses": 0, "count": 0, "tokens": 0, "cost_usd": 0.0, "priced_rows": 0})
            source_slot["tokens"] = int(source_slot.get("tokens", 0)) + tok
            cost = _positive_float(row["cost_usd"])
            row_priced = int(row["priced_rows"] or 0)
            row_missing = int(row["missing_cost_rows"] or 0)
            estimated_cost_usd += cost
            priced_rows += row_priced
            missing_cost_rows += row_missing
            source_slot["cost_usd"] = float(source_slot.get("cost_usd", 0.0)) + cost
            source_slot["priced_rows"] = int(source_slot.get("priced_rows", 0)) + row_priced
            name = (str(row["model"] or "").split(",")[0].strip()) or "(unknown)"
            model_slot = models.setdefault(name, {"model": name, "tokens": 0, "chats": 0, "cost_usd": 0.0, "priced_rows": 0, "missing_cost_rows": 0})
            model_slot["tokens"] += tok
            model_slot["chats"] += int(row["rows"] or 0)
            model_slot["cost_usd"] += cost
            model_slot["priced_rows"] += row_priced
            model_slot["missing_cost_rows"] += row_missing
        # dominant upstream provider per lane — live, the real source_provider on the rows.
        # Read from the 'chat' rows only (a few thousand) so it stays fast.
        provider_by_lane: dict[str, str] = {}
        for row in conn.execute(
            "SELECT source_lane_id AS lane, source_provider AS prov, COUNT(*) AS c FROM aichats WHERE row_type = 'chat' GROUP BY source_lane_id, source_provider ORDER BY c DESC"
        ).fetchall():
            lane = str(row["lane"] or "")
            if lane not in provider_by_lane and row["prov"]:
                provider_by_lane[lane] = str(row["prov"])
        by_source = []
        for lane, entry in sources.items():
            meta = AI_CHAT_LANES.get(lane, {})
            by_source.append({
                "family": meta.get("family", lane or "other"),
                "lane": lane,
                "company": meta.get("company", ""),
                "kind": meta.get("kind", "local"),
                "editable": meta.get("kind") == "web",
                "default_path": meta.get("default_path", ""),
                "captures": meta.get("captures", ""),
                "chats": int(entry.get("chats", 0)),
                "responses": int(entry.get("responses", 0)),
                "tokens": int(entry.get("tokens", 0)),
                "cost_usd": round(float(entry.get("cost_usd", 0.0)), 6),
                "priced_rows": int(entry.get("priced_rows", 0)),
                "count": int(entry.get("count", 0)),
                "provider": provider_by_lane.get(lane, ""),
                "table": "aichats",
            })
        by_source.sort(key=lambda item: -item["count"])
        by_model = []
        for item in sorted(models.values(), key=lambda row: -int(row["tokens"]))[:14]:
            item["cost_usd"] = round(float(item.get("cost_usd", 0.0)), 6)
            by_model.append(item)
        latest_day_row = conn.execute(
            "SELECT substr(event_at, 1, 10) AS day FROM aichats WHERE COALESCE(event_at, '') <> '' ORDER BY event_at DESC LIMIT 1"
        ).fetchone()
        db_latest_day = str(latest_day_row["day"] or "") if latest_day_row else ""
        fast_db_stats = {
            "provider_tokens": provider_tokens,
            "token_receipts": kind_counts.get("token_receipt", 0),
            "messages": kind_counts.get("message", 0),
            "source_sessions": kind_counts.get("chat", 0),
        }
        insultbench = _ai_chat_insultbench_counter(conn) if detail else {"deferred": True, "detail_endpoint": "/api/palimpsest/tool/aichat?detail=1"}
        return {
            "table": "aichats",
            "parent_table": "palimpsest",
            "totals": {
                "conversations": kind_counts.get("chat", 0),
                "responses": kind_counts.get("message", 0),
                "tool_calls": kind_counts.get("tool_call", 0),
                "provider_tokens": provider_tokens,
                "models": len(models),
                "estimated_cost_usd": round(estimated_cost_usd, 6),
                "priced_model_usage_rows": priced_rows,
                "missing_cost_rows": missing_cost_rows,
                "cost_source": "openrouter_catalog_estimate",
                "insult_messages": int(insultbench.get("matched_messages") or 0),
            },
            "insultbench": insultbench,
            "by_source": by_source,
            "by_model": by_model,
            "source_deltas": _ai_chat_source_deltas() if detail else {},
            "last_pull": _ai_chat_pull_stats(conn, fast_db_stats, detail=detail),
            "db_daily_usage": [],
            "db_latest_day": db_latest_day,
            "fallback_used": not bool(kind_counts),
            "fallback_reason": "" if kind_counts else "no DB-backed aichat rows",
            "detail_deferred": not detail,
        }
    except Exception:
        return {}
    finally:
        if close_conn:
            conn.close()


def _ai_chat_pull_stats(conn: sqlite3.Connection | None = None, db_stats: dict[str, int] | None = None, *, detail: bool = False) -> dict[str, Any]:
    latest = _latest_ai_chat_pull_output()
    stats = latest.get("pull_stats") if isinstance(latest.get("pull_stats"), dict) else _parse_ai_chat_pull_output(latest.get("stdout_tail") or "")
    db_stats = db_stats or _ai_chat_db_stats(conn)
    model_deltas = _ai_chat_model_deltas(conn, latest) if detail else {}
    previous = _previous_ai_chat_pull_output(exclude_action_id=str(latest.get("action_id") or ""))
    previous_stats = previous.get("pull_stats") if isinstance(previous.get("pull_stats"), dict) else _parse_ai_chat_pull_output(previous.get("stdout_tail") or "")
    current_rows = int(stats.get("row_count") or 0)
    previous_rows = int(previous_stats.get("row_count") or 0)
    current_sources = stats.get("source_counts") or {}
    previous_sources = previous_stats.get("source_counts") or {}
    source_deltas = (
        {
            str(key): int(current_sources.get(key, 0) or 0) - int(previous_sources.get(key, 0) or 0)
            for key in current_sources
        }
        if current_sources and previous_sources
        else {}
    )
    latency = stats.get("latency") if isinstance(stats.get("latency"), dict) else {}
    duration = latency.get("total_seconds") or _duration_seconds(latest.get("created_at"), latest.get("updated_at"))
    stats.update(
        {
            "action_id": latest.get("action_id", ""),
            "status": latest.get("status", ""),
            "result": latest.get("result", ""),
            "progress": latest.get("progress") if isinstance(latest.get("progress"), dict) else {},
            "created_at": latest.get("created_at", ""),
            "updated_at": latest.get("updated_at", ""),
            "duration_seconds": duration,
            "new_rows_since_previous_pull": current_rows - previous_rows if previous_rows else None,
            "previous_row_count": previous_rows,
            "source_deltas": source_deltas,
            "model_deltas": model_deltas,
            "changed_rows": int(stats.get("sync_inserted") or 0) + int(stats.get("sync_updated") or 0),
            "provider_tokens": db_stats["provider_tokens"],
            "token_receipts": db_stats["token_receipts"],
            "message_rows": db_stats["messages"],
            "source_sessions": db_stats["source_sessions"],
        }
    )
    return stats


def _latest_ai_chat_pull_output() -> dict[str, Any]:
    actions = [
        _action_status(path)
        for path in ACTIONS_DIR.glob("aichat-local-pull-*.json")
        if not path.name.endswith(".progress.json")
    ]
    return sorted(actions, key=lambda item: str(item.get("updated_at") or ""), reverse=True)[0] if actions else {}


def _previous_ai_chat_pull_output(*, exclude_action_id: str) -> dict[str, Any]:
    actions = [
        _action_status(path)
        for path in ACTIONS_DIR.glob("aichat-local-pull-*.json")
        if path.stem != exclude_action_id and not path.name.endswith(".progress.json")
    ]
    return sorted(actions, key=lambda item: str(item.get("updated_at") or ""), reverse=True)[0] if actions else {}


def _parse_ai_chat_pull_output(text: str) -> dict[str, Any]:
    if not text.strip():
        return {}
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"(\{.*\})\s*$", text, re.DOTALL)
        if not match:
            return {}
        try:
            payload = json.loads(match.group(1))
        except json.JSONDecodeError:
            return {}
    index_payload = payload.get("index") if isinstance(payload.get("index"), dict) else payload
    child_sync = payload.get("child_sync") if isinstance(payload.get("child_sync"), dict) else {}
    sync_payload = payload.get("sync") if isinstance(payload.get("sync"), dict) else child_sync
    write_counts = child_sync.get("write_counts") if isinstance(child_sync.get("write_counts"), dict) else {}
    latency_payload = payload.get("latency") if isinstance(payload.get("latency"), dict) else {}
    quality = index_payload.get("quality") if isinstance(index_payload.get("quality"), dict) else {}
    runtime_ready = child_sync.get("runtime_ready") if isinstance(child_sync.get("runtime_ready"), dict) else {}
    child_stderr_tail = str(payload.get("child_stderr_tail") or "")
    stderr_tail = str(payload.get("stderr_tail") or "")
    failure_text = "\n".join(part for part in (child_stderr_tail, stderr_tail) if part)
    legacy_backfill_required = (
        _intish(runtime_ready.get("legacy_backfill_required_rows"))
        or _ai_chat_legacy_backfill_required(failure_text)
    )
    error_summary = (
        str(payload.get("error_summary") or child_sync.get("error_summary") or "")
        or _ai_chat_failure_line(failure_text)
    )
    source_counts = (
        quality.get("source_counts")
        or index_payload.get("source_counts")
        or {item.get("source"): item.get("records") for item in index_payload.get("sources", []) or [] if isinstance(item, dict)}
    )
    record_kind_counts = quality.get("record_kind_counts") or index_payload.get("record_kind_counts") or {}
    return {
        "ok": bool(
            (payload.get("status") == "ok" or index_payload.get("ok"))
            and quality.get("ok", True)
            and int(payload.get("child_returncode") or 0) == 0
            and int(payload.get("index_returncode") or 0) == 0
        ),
        "written": bool(index_payload.get("written")),
        "row_count": int(index_payload.get("row_count") or quality.get("row_count") or 0),
        "source_counts": source_counts,
        "record_kind_counts": record_kind_counts,
        "raw_payload_field_count": int(quality.get("raw_payload_field_count") or index_payload.get("raw_payload_field_count") or 0),
        "missing_model_token_rows": int(quality.get("missing_model_token_rows") or index_payload.get("missing_model_token_rows") or 0),
        "input_hash": str(quality.get("input_hash") or index_payload.get("input_hash") or ""),
        "sync_inserted": int(sync_payload.get("inserted") or write_counts.get("insert_candidates") or 0),
        "sync_updated": int(sync_payload.get("updated") or write_counts.get("update_candidates") or 0),
        "sync_skipped": int(sync_payload.get("skipped") or write_counts.get("skipped_unchanged") or 0),
        "sync_source_rows_seen": int(sync_payload.get("source_rows_seen") or write_counts.get("deduped_rows_seen") or 0),
        "sync_db_rows_before": int(sync_payload.get("db_rows_before") or (child_sync.get("before") or {}).get("aichats") or 0),
        "sync_db_rows_after": int(sync_payload.get("db_rows_after") or (child_sync.get("after") or {}).get("aichats") or 0),
        "sync_status": str(sync_payload.get("status") or ""),
        "child_returncode": _intish(payload.get("child_returncode")),
        "index_returncode": _intish(payload.get("index_returncode")),
        "legacy_backfill_required_rows": legacy_backfill_required,
        "error_summary": error_summary[:500],
        "failure_detail": error_summary[:500],
        "child_stderr_tail": child_stderr_tail,
        "child_sync": child_sync,
        "write_counts": write_counts,
        "latency": latency_payload,
    }


def _ai_chat_pull_failure_detail(stats: dict[str, Any]) -> str:
    child_sync = stats.get("child_sync") if isinstance(stats.get("child_sync"), dict) else {}
    child_status = str(child_sync.get("status") or stats.get("sync_status") or "")
    if stats.get("error_summary"):
        return str(stats.get("error_summary"))[:500]
    if int(stats.get("legacy_backfill_required_rows") or 0):
        return f"{int(stats.get('legacy_backfill_required_rows') or 0)} existing aichats rows need legacy backfill before normal pull"
    if child_status and child_status not in {"ok", "completed", "success"}:
        return f"child sync failed: {child_status}"
    if int(stats.get("sync_db_rows_after") or 0) < int(stats.get("sync_db_rows_before") or 0):
        return "child sync row count regressed"
    if not stats.get("written") and int(stats.get("row_count") or 0) <= 0:
        return "assistant usage index did not write rows"
    return "assistant pull completed with failed checks"


def _duration_seconds(start: Any, end: Any) -> int | None:
    start_dt = _parse_datetime(start)
    end_dt = _parse_datetime(end)
    if not start_dt or not end_dt:
        return None
    return max(0, int((end_dt - start_dt).total_seconds()))


def _start_ai_chat_action(web_export_root: Path) -> tuple[int, dict[str, Any]]:
    # Explicit write path: rebuild the v2 assistant-usage index, then sync it into
    # Postgres aichats through the universal backend sync manager.
    return _start_action(
        "aichat-local-pull",
        [
            str(SUITE_PYTHON if SUITE_PYTHON.exists() else "python3"),
            str(SUITE_DATA_SYNC),
            "aichat-pull-sync",
            "--web-export-dir",
            str(web_export_root),
            "--index-root",
            str(ASSISTANT_USAGE_INDEX_ROOT),
            "--json",
        ],
        ROOT,
        {"web_export_dir": str(web_export_root), "index_root": str(ASSISTANT_USAGE_INDEX_ROOT), "dot47": "blocked"},
    )


def _twit_env() -> dict[str, str]:
    return {
        "PYTHONPATH": str(TWIT_ROOT / "backend" / "src"),
        "TWIT_RUNTIME_DIR": str(TWIT_RUNTIME_DIR),
        "TWIT_EXPORT_DIR": str(TWIT_EXPORT_DIR),
        "TWIT_LEGACY_SOURCE_DIR": str(XSCRAPIN_ROOT / "data" / "manual-scroll"),
    }


def _start_action(
    action_type: str,
    cmd: list[str],
    cwd: Path,
    metadata: dict[str, Any],
    env: dict[str, str] | None = None,
) -> tuple[int, dict[str, Any]]:
    missing = [part for part in (cmd[0],) if not Path(part).exists() and "/" in part]
    if missing:
        return 400, {"error": "missing executable", "missing": missing, "command": cmd}
    ACTIONS_DIR.mkdir(parents=True, exist_ok=True)
    action_id = f"{action_type}-{uuid.uuid4().hex[:10]}"
    out_path = ACTIONS_DIR / f"{action_id}.out.log"
    err_path = ACTIONS_DIR / f"{action_id}.err.log"
    now = datetime.now(UTC).isoformat()
    lane = _action_lane_for_type(action_type, metadata)
    queue_summary: dict[str, Any] = {}
    queue_action_id = ""
    try:
        queue_result = action_queue.produce_event(
            action_type=action_type,
            lane=lane,
            payload={
                "direct_action_id": action_id,
                "source": metadata.get("source") or metadata.get("web_export_dir") or metadata.get("tool_root") or "",
                "metadata": metadata,
                "command_preview": cmd[:4],
                "cwd": str(cwd),
                "notes": "Direct process launch records an orchestration event; execution is still performed by read_api._start_action.",
            },
            idempotency_key=f"direct-action:{action_id}",
            lock_scope=action_queue.default_lock_scope(action_type, lane, action_id),
        )
        queue_summary = _compact_queue_delivery(queue_result)
        queue_action_id = str(queue_result.get("action_id") or "")
    except Exception as exc:  # noqa: BLE001 - action JSON remains the progress fallback.
        queue_summary = {
            "status": "queue_write_failed",
            "error_summary": str(exc)[:500],
            "note": "Direct action launch continued with action JSON progress only.",
        }
    process_env = os.environ.copy()
    progress_path = ACTIONS_DIR / f"{action_id}.progress.json"
    resource_path = _action_resource_sample_path(action_id)
    process_env["SUITE_ACTION_ID"] = action_id
    process_env["SUITE_ACTION_TYPE"] = action_type
    process_env["SUITE_ACTION_LANE"] = lane
    if queue_action_id:
        process_env["SUITE_QUEUE_ACTION_ID"] = queue_action_id
    process_env["SUITE_ACTION_PROGRESS"] = str(progress_path)
    process_env["SUITE_ACTION_RESOURCE_SAMPLES"] = str(resource_path)
    if env:
        process_env.update(env)
    with out_path.open("ab") as stdout, err_path.open("ab") as stderr:
        proc = subprocess.Popen(cmd, cwd=str(cwd), env=process_env, stdout=stdout, stderr=stderr, start_new_session=True)
    if queue_action_id:
        try:
            action_queue.mark_event_status(
                queue_action_id,
                "consumed",
                consumer={
                    "component": "read_api._start_action",
                    "pid": proc.pid,
                    "mode": "direct_process_launcher",
                    "note": "Partial orchestration: queue event recorded and process launched directly; no external Kafka executor is asserted.",
                },
                result={"direct_action_id": action_id, "process_started": True},
            )
        except Exception as exc:  # noqa: BLE001 - keep the launched action visible even if lifecycle update fails.
            queue_summary["status_update_error"] = str(exc)[:500]
    payload = {
        "action_id": action_id,
        "action_type": action_type,
        "status": "running",
        "pid": proc.pid,
        "command": cmd,
        "cwd": str(cwd),
        "created_at": now,
        "updated_at": now,
        "stdout": str(out_path),
        "stderr": str(err_path),
        "progress_path": str(progress_path),
        "resource_samples_path": str(resource_path),
        "metadata": metadata,
        "queue": queue_summary,
    }
    _append_action_resource_sample(
        action_id=action_id,
        action_type=action_type,
        pid=proc.pid,
        phase="start",
        status="running",
        force=True,
    )
    _write_action(payload)
    if _action_mutates_read_models(action_type):
        _touch_read_model_mutation_marker("action_started", lane=lane, action_id=action_id)
    return 202, payload


def _record_sync_action(
    action_type: str,
    cmd: list[str],
    cwd: Path,
    metadata: dict[str, Any],
    *,
    stdout_text: str = "",
    stderr_text: str = "",
    ok: bool,
    result_detail: str = "",
    progress: dict[str, Any] | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    ACTIONS_DIR.mkdir(parents=True, exist_ok=True)
    action_id = f"{action_type}-{uuid.uuid4().hex[:10]}"
    out_path = ACTIONS_DIR / f"{action_id}.out.log"
    err_path = ACTIONS_DIR / f"{action_id}.err.log"
    out_path.write_text(stdout_text or "", encoding="utf-8")
    err_path.write_text(stderr_text or "", encoding="utf-8")
    now = datetime.now(UTC).isoformat()
    payload = {
        "action_id": action_id,
        "action_type": action_type,
        "status": "finished",
        "result": "ok" if ok else "failed",
        "result_detail": result_detail,
        "command": cmd,
        "cwd": str(cwd),
        "created_at": now,
        "updated_at": now,
        "stdout": str(out_path),
        "stderr": str(err_path),
        "metadata": metadata,
        "progress": progress or {"stage": "complete" if ok else "failed", "percent": 100 if ok else 0},
    }
    if extra:
        payload.update(extra)
    _write_action(payload)
    if _action_mutates_read_models(action_type):
        _touch_read_model_mutation_marker("sync_action_recorded", lane=_action_lane_for_type(action_type, metadata), action_id=action_id)
    return payload


def _write_action(payload: dict[str, Any]) -> None:
    ACTIONS_DIR.mkdir(parents=True, exist_ok=True)
    (ACTIONS_DIR / f"{payload['action_id']}.json").write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _action_status(
    path: Path,
    *,
    detail: bool = False,
    queue_progress: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"action_id": path.stem, "status": "unreadable", "updated_at": ""}
    pid = payload.get("pid")
    stale_update = _stale_running_action_update(payload)
    if stale_update:
        payload.update(stale_update)
        _write_action(payload)
    created = _parse_datetime(payload.get("created_at"))
    updated = _parse_datetime(payload.get("updated_at"))
    payload["age_seconds"] = int((datetime.now(UTC) - created).total_seconds()) if created else None
    payload["updated_seconds_ago"] = int((datetime.now(UTC) - updated).total_seconds()) if updated else None
    payload["display_name"] = _action_display_name(str(payload.get("action_type") or payload.get("action_id") or "action"))
    action_type = str(payload.get("action_type") or "")
    action_id = str(payload.get("action_id") or path.stem)
    current_status = str(payload.get("status") or "")
    sample_enabled = _action_resource_sampling_enabled(payload, action_id)
    if sample_enabled and current_status == "running":
        _append_action_resource_sample(
            action_id=action_id,
            action_type=action_type,
            pid=int(pid) if pid else None,
            phase="poll",
            status=current_status,
        )
    elif sample_enabled and current_status == "finished":
        _append_action_resource_sample(
            action_id=action_id,
            action_type=action_type,
            pid=int(pid) if pid else None,
            phase="end",
            status=current_status,
            force=not any(str(row.get("phase") or "") == "end" for row in _read_action_resource_samples(action_id, limit=20)),
        )
    resource_samples = _read_action_resource_samples(action_id, limit=200)
    payload["resource_summary"] = _action_resource_summary(resource_samples)
    if detail:
        payload["resource_samples"] = resource_samples[-50:]
    is_meeting = action_type.startswith("meeting")
    wants_full_stdout = detail and (is_meeting or action_type in {"aichat-local-pull", "x-collect-fresh"})
    if detail:
        for key in ("stdout", "stderr"):
            log_path = Path(str(payload.get(key) or ""))
            if log_path.exists():
                try:
                    log_text = log_path.read_text(encoding="utf-8", errors="replace")
                    payload[f"{key}_tail"] = log_text[-4000:]
                    if key == "stdout" and wants_full_stdout:
                        payload["_stdout_full_for_enrichment"] = log_text
                except OSError:
                    payload[f"{key}_tail"] = ""
    if payload.get("status") == "finished":
        for key in ("stdout", "stderr"):
            tail_key = f"{key}_tail"
            if payload.get(tail_key):
                continue
            log_path = Path(str(payload.get(key) or ""))
            if log_path.exists():
                try:
                    payload[tail_key] = log_path.read_text(encoding="utf-8", errors="replace")[-4000:]
                except OSError:
                    payload[tail_key] = ""
    if is_meeting:
        if detail:
            payload.update(_meeting_action_outputs(payload))
        else:
            meeting_id = str(payload.get("meeting_id") or "") or _meeting_id_from_action_source(payload)
            if meeting_id:
                payload["meeting_id"] = meeting_id
        payload.pop("_stdout_full_for_enrichment", None)
        progress = _meeting_progress(str(payload.get("meeting_id") or ""))
        if progress:
            payload["progress"] = progress
            # The action JSON only flips running->finished when the pid dies, so a
            # run whose transcription/extraction was blocked would be mislabelled
            # "finished". Surface the real pipeline outcome from the manifest.
            if payload.get("status") in ("finished", "running") and progress.get("blocked_stages"):
                payload["result"] = "completed_with_warnings"
                payload["result_detail"] = progress.get("manifest_status") or "some stages blocked"
            elif payload.get("status") == "finished":
                payload["result"] = "ok"
    if action_type == "aichat-local-pull":
        progress_path = Path(str(payload.get("progress_path") or ACTIONS_DIR / f"{payload.get('action_id')}.progress.json"))
        if progress_path.exists():
            try:
                progress = json.loads(progress_path.read_text(encoding="utf-8"))
                if isinstance(progress, dict):
                    payload["progress"] = progress
            except (OSError, json.JSONDecodeError):
                pass
        stats = _parse_ai_chat_pull_output(payload.get("_stdout_full_for_enrichment") or payload.get("stdout_tail") or "")
        payload.pop("_stdout_full_for_enrichment", None)
        if not stats and isinstance(payload.get("pull_stats"), dict):
            stats = payload["pull_stats"]
        if stats:
            payload["pull_stats"] = stats
            if stats.get("ok"):
                payload["result"] = "ok"
                payload["result_detail"] = ""
            elif payload.get("status") == "finished":
                payload["result"] = "failed"
                payload["result_detail"] = _ai_chat_pull_failure_detail(stats)
        elif payload.get("status") == "finished" and payload.get("result") in (None, "", "ok"):
            payload["result"] = "failed"
            payload["result_detail"] = "terminated before assistant pull completed"
    if action_type == "x-collect-fresh":
        x_stdout = payload.get("_stdout_full_for_enrichment") or payload.get("stdout_tail") or ""
        if not payload.get("_stdout_full_for_enrichment"):
            log_path = Path(str(payload.get("stdout") or ""))
            if log_path.exists():
                try:
                    x_stdout = log_path.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    pass
        stats = _parse_x_pull_output(x_stdout)
        payload.pop("_stdout_full_for_enrichment", None)
        if not stats and isinstance(payload.get("x_pull_stats"), dict):
            stats = payload["x_pull_stats"]
        if stats:
            payload["x_pull_stats"] = stats
            new_tweets = int(stats.get("posts_saved") or 0)
            summary_bits = [f"{new_tweets} new tweet{'s' if new_tweets != 1 else ''}"]
            if stats.get("sync_status"):
                summary_bits.append(f"sync {stats.get('sync_status')}")
            if stats.get("status") in {"completed", "ok", "success", "done"} and not int(stats.get("failures") or 0):
                payload["result"] = "ok"
                payload["result_detail"] = "; ".join(summary_bits)
            elif stats.get("status") == "ok_with_warnings" and stats.get("sync_status") == "ok":
                payload["result"] = "completed_with_warnings"
                warnings = []
                if int(stats.get("recapture_failed") or 0):
                    warnings.append(f"{int(stats.get('recapture_failed') or 0)} recapture failure(s)")
                if int(stats.get("media_failed") or 0):
                    warnings.append(f"{int(stats.get('media_failed') or 0)} media failure(s)")
                payload["result_detail"] = "; ".join([*summary_bits, *warnings]) or "completed with warnings"
    # --- generic enrichment for EVERY action type (not just meeting) ---
    # Non-stagnant activity timestamp: logs keep moving while the JSON updated_at is
    # frozen, so surface the freshest of {updated_at, stdout/stderr mtime}.
    log_times = []
    for key in ("stdout", "stderr"):
        lp = Path(str(payload.get(key) or ""))
        if lp.exists():
            try:
                log_times.append(datetime.fromtimestamp(lp.stat().st_mtime, UTC))
            except OSError:
                pass
    live = max([t for t in (updated, *log_times) if t], default=updated)
    if live:
        payload["live_updated_at"] = live.isoformat()
        payload["live_updated_seconds_ago"] = int((datetime.now(UTC) - live).total_seconds())
    # Terminal state + failure reason always visible once a run ends.
    if payload.get("status") == "finished" and payload.get("result") not in {"ok", "completed_with_warnings"}:
        reason = _detect_action_failure(str(payload.get("stderr_tail") or ""), str(payload.get("stdout_tail") or ""))
        if reason:
            payload["result"] = "failed"
            payload["result_detail"] = reason
        elif "result" not in payload:
            payload["result"] = "ok"
    if payload.get("status") == "finished" and payload.get("result") in {"ok", "completed_with_warnings"}:
        progress = payload.get("progress") if isinstance(payload.get("progress"), dict) else {}
        progress = dict(progress)
        progress.update({"stage": "done", "phase": "done", "status": "finished", "percent": 100, "current_item": "complete"})
        if str(progress.get("failures") or "").startswith("stale running"):
            progress["failures"] = {"count": 0, "items": [], "summary": ""}
        if isinstance(progress.get("failures"), dict) and "stale" in str(progress.get("failures", {}).get("summary") or "").lower():
            progress["failures"] = {"count": 0, "items": [], "summary": ""}
        progress.pop("blocked_stages", None)
        payload["progress"] = progress
        payload["stale_running"] = False
        payload["stale_reason"] = ""
        payload["auto_refresh"] = False
    # Generic live progress for any still-running action.
    if payload.get("status") == "running" and "progress" not in payload:
        last_line = next((ln for ln in str(payload.get("stdout_tail") or "").splitlines()[::-1] if ln.strip()), "")
        payload["progress"] = {"stage": "running", "percent": None, "last_log_line": last_line[:160]}
    # Durability: persist terminal result/progress back into the action file so the
    # history is correct even without read-time enrichment (one-time, only on change).
    if payload.get("status") == "finished":
        if _action_mutates_read_models(action_type) and not payload.get("cache_invalidated_at"):
            payload["cache_invalidated_at"] = datetime.now(UTC).isoformat()
            _touch_read_model_mutation_marker("action_finished", lane=_action_lane_for_type(action_type, payload.get("metadata") if isinstance(payload.get("metadata"), dict) else {}), action_id=str(payload.get("action_id") or path.stem))
        _persist_action_durable(str(payload.get("action_id") or path.stem), {
            key: payload[key]
            for key in ("result", "result_detail", "progress", "meeting_id", "output_video", "pull_stats", "x_pull_stats", "cache_invalidated_at", "stale_running", "auto_refresh", "stale_reason")
            if key in payload
        })
        queue_summary = payload.get("queue") if isinstance(payload.get("queue"), dict) else {}
        queue_action_id = str(queue_summary.get("action_id") or "")
        if queue_action_id:
            result = str(payload.get("result") or "")
            failed = result == "failed"
            direct_action_id = str(payload.get("action_id") or path.stem)
            action_metadata = payload.get("metadata") if isinstance(payload.get("metadata"), dict) else {}
            terminal_progress = _normal_action_progress(payload, None)
            terminal_counts = terminal_progress.get("counts") if isinstance(terminal_progress.get("counts"), dict) else {}
            progress_payload = payload.get("progress") if isinstance(payload.get("progress"), dict) else {}
            terminal_stage_key = "failed" if failed else "complete"
            terminal_current_item = direct_action_id if failed else "complete"
            try:
                action_events.record_action_event(
                    action_id=queue_action_id,
                    action_type=action_type or str(payload.get("action_type") or "action"),
                    lane=_action_lane_for_type(action_type or str(payload.get("action_type") or ""), action_metadata),
                    event_name="action.failed" if failed else "action.completed",
                    status="failed" if failed else "completed",
                    payload={
                        "direct_action_id": direct_action_id,
                        "completed_count": _intish(terminal_counts.get("completed")),
                        "total_count": _intish(terminal_counts.get("total")),
                        "failed_count": _intish(terminal_counts.get("failures") or terminal_counts.get("failed")),
                    },
                    stage_key=terminal_stage_key,
                    current_item=str(progress_payload.get("current_item") or terminal_current_item) if failed else terminal_current_item,
                    completed_count=_intish(terminal_counts.get("completed")),
                    total_count=_intish(terminal_counts.get("total")),
                    failed_count=_intish(terminal_counts.get("failures") or terminal_counts.get("failed")),
                    latency_ms=(_duration_seconds(payload.get("created_at"), payload.get("updated_at")) or 0) * 1000,
                    error_summary=str(payload.get("result_detail") or "") if failed else "",
                    metadata={
                        "component": "read_api._action_status",
                        "direct_action_id": direct_action_id,
                        "result": result or "ok",
                        "count_source": "direct_action_json",
                    },
                )
            except Exception as exc:  # noqa: BLE001 - read endpoints must not fail while reconciling historical action rows.
                payload["queue_terminal_record_error"] = str(exc)[:500]
    queue_row = (queue_progress or {}).get(str(payload.get("action_id") or path.stem))
    payload["action_progress"] = _normal_action_progress(payload, queue_row)
    return payload


def _persist_action_durable(action_id: str, fields: dict[str, Any]) -> None:
    if not action_id or not fields:
        return
    file_path = ACTIONS_DIR / f"{action_id}.json"
    try:
        stored = json.loads(file_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return
    changed = False
    for key, value in fields.items():
        if stored.get(key) != value:
            stored[key] = value
            changed = True
    if changed:
        try:
            file_path.write_text(json.dumps(stored, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        except OSError:
            pass


def _meeting_action_outputs(payload: dict[str, Any]) -> dict[str, Any]:
    meeting_id = ""
    for text in (
        payload.get("_stdout_full_for_enrichment") or "",
        payload.get("stdout_tail") or "",
        json.dumps(payload.get("metadata") or {}),
    ):
        match = re.search(r"(\d{4}-\d{2}-\d{2}_screen-recording-[A-Za-z0-9_.-]+)", text)
        if match:
            meeting_id = match.group(1)
            break
    if not meeting_id:
        meeting_id = _meeting_id_from_action_source(payload)
    if not meeting_id:
        return {}
    status, detail = meeting_detail_payload(meeting_id)
    if status != 200:
        return {"meeting_id": meeting_id}
    outputs = detail.get("output_targets", [])
    compressed = next((item for item in outputs if item.get("key") == "compressed_proxy"), None)
    return {
        "meeting_id": meeting_id,
        "output_video": compressed.get("path") if compressed else "",
        "output_video_exists": bool(compressed and compressed.get("exists")),
        "output_targets": outputs,
        "artifact_summary": detail.get("artifact_summary", {}),
    }


def _meeting_progress(meeting_id: str) -> dict[str, Any]:
    """Live per-stage progress read straight from the meeting manifest.

    The meeting pipeline writes a rich manifest.json with per-stage status, but the
    action runner never updates the action JSON past "running". This exposes the
    real stage / percent / outcome so the UI poll can show progress instead of a
    frozen "running".
    """
    if not meeting_id:
        return {}
    manifest_path = MEETING_EXTRACTOR_ROOT / "library" / meeting_id / "manifest.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    speaker = _meeting_speaker_summary(meeting_id, manifest.get("artifacts", {}) if isinstance(manifest.get("artifacts"), dict) else {})
    stages = manifest.get("stages", {}) or {}
    stage_order = [
        ("ffprobe_source", "Probe source"),
        ("smoke_compression", "Smoke compress"),
        ("full_compression", "Compress video"),
        ("ffprobe_proxy", "Probe proxy"),
        ("audio_extract", "Extract audio"),
        ("frame_extract_10s", "Extract frames"),
        ("mlx_transcription", "Transcribe (MLX)"),
        ("whisper_transcription", "Transcribe (Whisper)"),
        ("speaker_diarization", "Speaker turns"),
        ("artifact_validation", "Validate artifacts"),
        ("raw_source_delete", "Delete raw source"),
    ]
    steps: list[dict[str, str]] = []
    done = 0
    current = ""
    blocked: list[str] = []
    for key, label in stage_order:
        if key not in stages:
            continue
        stage_status = str(stages[key].get("status") or "")
        steps.append({"stage": key, "label": label, "status": stage_status})
        if stage_status == "ok":
            done += 1
        elif stage_status in ("blocked", "error", "failed"):
            blocked.append(key)
        elif stage_status in ("running", "pending", "started") and not current:
            current = label
    total = len(steps) or 1
    frame_count = stages.get("frame_extract_10s", {}).get("frame_count")
    return {
        "manifest_status": str(manifest.get("status") or ""),
        "stage": current or (steps[-1]["label"] if steps else ""),
        "percent": int(round(100 * done / total)),
        "done": done,
        "total": total,
        "steps": steps,
        "blocked_stages": blocked,
        "frame_count": frame_count,
        "speaker_engine": speaker.get("engine") or "",
        "speaker_turn_count": speaker.get("turn_count"),
        "speaker_count": speaker.get("speaker_count"),
        "speaker_model": str((stages.get("speaker_diarization") or {}).get("model") or ""),
        "speaker_label_policy": speaker.get("speaker_label_policy") or "",
        "updated_at": manifest.get("updated_at_utc") or "",
    }


def _meeting_id_from_action_source(payload: dict[str, Any]) -> str:
    metadata = payload.get("metadata") if isinstance(payload.get("metadata"), dict) else {}
    source = str((metadata or {}).get("source") or "")
    if not source:
        return ""
    source_slug = _slug_text(Path(source).stem)
    date_match = re.search(r"(\d{4})-(\d{2})-(\d{2})", source_slug)
    if not date_match:
        return ""
    date_prefix = "-".join(date_match.groups())
    library = MEETING_EXTRACTOR_ROOT / "library"
    if not library.exists():
        return ""
    candidates = sorted(path.name for path in library.iterdir() if path.is_dir() and path.name.startswith(f"{date_prefix}_"))
    if len(candidates) == 1:
        return candidates[0]
    for candidate in candidates:
        _, _, rest = candidate.partition("_")
        if rest and (rest in source_slug or source_slug in rest):
            return candidate
    source_digits = re.sub(r"\D+", "", source_slug)
    for candidate in candidates:
        if source_digits and source_digits in re.sub(r"\D+", "", candidate):
            return candidate
    return candidates[0] if candidates else ""


def _parse_datetime(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _action_display_name(action_type: str) -> str:
    return {
        "meeting-extract": "Meeting extraction",
        "x-collect-fresh": "X collect fresh",
        "twitter-collect-fresh": "X collect fresh",
        "xscrapin-export-existing": "Legacy X export",
        "aichat-local-pull": "AI chat local pull",
        "finance-sync": "Finance sync",
        "finance-validate-liteparse": "Finance validation",
        "finance-extract": "Finance extract",
        "media-ingest": "Media ingest",
    }.get(action_type, action_type.replace("-", " ").title())


def _clean_title(text: str) -> str:
    cleaned = re.sub(r"[-_]+", " ", text).strip()
    return (cleaned[:48] + "...") if len(cleaned) > 51 else (cleaned or "untitled")


def _slug_text(text: str) -> str:
    normalized = text.lower().replace("\u202f", " ").replace("\xa0", " ")
    normalized = re.sub(r"[^a-z0-9]+", "-", normalized).strip("-")
    return normalized


def _relative(path: Path) -> str:
    try:
        return path.relative_to(ROOT).as_posix()
    except ValueError:
        return str(path)


def _date_param(params: dict[str, list[str]], key: str) -> date | None:
    value = (params.get(key) or [""])[0]
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _int_param(params: dict[str, list[str]], key: str, default: int) -> int:
    value = (params.get(key) or [""])[0]
    try:
        return int(value)
    except ValueError:
        return default


def main() -> None:
    parser = argparse.ArgumentParser(description="Serve Suite redacted read API")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=int(gate_source().get("ports", {}).get("read_api") or PORTS["read_api"]))
    parser.add_argument("--reload", action="store_true", help="Restart the read API worker when local source files change")
    args = parser.parse_args()
    if args.reload:
        run_reload_loop(args.host, args.port)
        return
    ensure_database()
    start_uptime_poller()
    server = ThreadingHTTPServer((args.host, args.port), SuiteReadApiHandler)
    print(f"Suite read API listening on http://{args.host}:{args.port}", flush=True)
    server.serve_forever()


def reload_watch_paths() -> list[Path]:
    return [
        ROOT / "backend" / "api" / "read_api.py",
        ROOT / "suite-data-gate.json",
        PALIMPSEST_FAST_HTML,
    ]


def reload_signature(paths: list[Path]) -> tuple[tuple[str, int, int], ...]:
    signature = []
    for path in paths:
        try:
            stat = path.stat()
        except OSError:
            signature.append((str(path), 0, 0))
            continue
        signature.append((str(path), int(stat.st_mtime_ns), int(stat.st_size)))
    return tuple(signature)


def run_reload_loop(host: str, port: int) -> None:
    paths = reload_watch_paths()
    child: subprocess.Popen[bytes] | None = None
    stopping = False

    def stop_child() -> None:
        nonlocal child
        if child is None or child.poll() is not None:
            child = None
            return
        child.terminate()
        try:
            child.wait(timeout=10)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait(timeout=5)
        child = None

    def handle_stop(signum: int, _frame: object) -> None:
        nonlocal stopping
        stopping = True
        stop_child()
        raise SystemExit(128 + signum)

    signal.signal(signal.SIGTERM, handle_stop)
    signal.signal(signal.SIGINT, handle_stop)

    last_signature = reload_signature(paths)
    print(f"Suite read API reload supervisor watching {len(paths)} files", flush=True)
    while not stopping:
        if child is None or child.poll() is not None:
            child = subprocess.Popen(
                [sys.executable, str(ROOT / "backend" / "api" / "read_api.py"), "--host", host, "--port", str(port)],
                cwd=str(ROOT),
                env=os.environ.copy(),
            )
            print(f"Suite read API worker PID {child.pid}", flush=True)
        time.sleep(1)
        current_signature = reload_signature(paths)
        if current_signature != last_signature:
            print("Suite read API source changed; reloading worker", flush=True)
            stop_child()
            last_signature = current_signature


if __name__ == "__main__":
    main()
