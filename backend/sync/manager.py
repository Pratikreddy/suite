#!/usr/bin/env python3
"""Explicit source -> Postgres sync manager for Suite child tables.

This file is intentionally the only backend entrypoint for child-table syncs.
Read routes must not import or call it.
"""

from __future__ import annotations

import argparse
import fcntl
import gzip
import hashlib
import json
import logging
import os
import re
import shlex
import shutil
import sqlite3
import socket
import subprocess
import sys
import time
import uuid
from collections import Counter
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping
from urllib.request import Request, urlopen
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "backend" / "father") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend" / "father"))

_LOG_DIR = ROOT / "runtime" / "logs"
_LOG_DIR.mkdir(parents=True, exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    handlers=[logging.FileHandler(_LOG_DIR / "sync-manager-errors.log")],
)
logger = logging.getLogger("suite.sync_manager")

from backend.api import db as suite_db
from backend.api import read_api as R
from backend.children.shared import all_child_specs
from backend.mother.schema import CHILD_TABLE_ID_COLUMNS, CHILD_TABLE_NAMES
from backend.sync import action_events, action_queue
from backend.sync.palimpsest_projection import build_aichat_projection_map, build_x_compressed_projection, json_text as projection_json_text


CHILD_TABLES = (
    "aichats",
    "x",
    "meetings",
    "switchboard",
    "agentops",
    "maps",
    "charts",
    "articles",
    "youtube",
    "notes",
    "media",
    "communications",
    "google",
    "gmail",
    "finances",
)

PARENT_KIND = {
    "aichats": "agent_session",
    "x": "tweet",
    "meetings": "meeting",
    "switchboard": "task",
    "agentops": "agentops_note",
    "maps": "map",
    "charts": "chart",
    "articles": "article",
    "youtube": "youtube",
    "notes": "note",
    "media": "media",
    "communications": "communication",
    "google": "google",
    "gmail": "gmail",
    "finances": "finance",
}

DEFAULT_ROW_TYPE = {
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
    "google": "service_item",
    "gmail": "message",
    "finances": "transaction",
}

DEFAULT_SOURCE_LANE = {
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
    "google": "google_oauth_inventory",
    "gmail": "gmail_api",
    "finances": "unionbank_liteparse",
}

DEFAULT_CONSUMPTION_LANE = {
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
    "google": "source_inventory",
    "gmail": "mail_browser",
    "finances": "finance_tool",
}

AI_SOURCE_TO_LANE = {
    "Codex local": "codex_local",
    "Claude local": "claude_local",
    "ChatGPT web export": "chatgpt_web",
    "Claude web export": "claude_web",
    "LLM enrichment": "llm_enrichment",
}

AI_PROVIDER_TO_LANE = {
    "codex_session_jsonl": "codex_local",
    "codex_session": "codex_local",
    "codex_usage_event": "codex_local",
    "claude_code_jsonl": "claude_local",
    "chatgpt_web_export": "chatgpt_web",
    "claude_web_export": "claude_web",
    "llm_enrichment_event": "llm_enrichment",
    "openrouter_usage_event": "llm_enrichment",
    "deepseek_openrouter": "llm_enrichment",
}

X_URL_TRAILING_CHARS = "`'\".,;:)]}?…"
X_URL_RE = re.compile(r"https?://[^\s)\]>]+", re.IGNORECASE)
X_LOOSE_URL_RE = re.compile(
    r"(?:https?://\s*)?(?:www\.)?[a-z0-9](?:[a-z0-9-]*\.)+"
    r"(?:com|org|net|io|ai|dev|co|app|site|ly|gg|gle|me|in|so|xyz|cloud|run)"
    r"(?:/[^\s]*)?",
    re.IGNORECASE,
)
X_GITHUB_RE = re.compile(
    r"(?:https?://)?(?:www\.)?github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)",
    re.IGNORECASE,
)
X_GITHUB_DISPLAY_RE = re.compile(
    r"github\.com\s*/\s*([A-Za-z0-9_.-]+)\s*/\s*([A-Za-z0-9_.-]+)",
    re.IGNORECASE,
)
X_GITHUB_CARD_RE = re.compile(
    r"GitHub\s*-\s*([A-Za-z0-9_.-]+)\s*/\s*([A-Za-z0-9_.-]+)",
    re.IGNORECASE,
)
X_VIDEO_TIME_RE = re.compile(r"\b\d{1,2}:\d{2}\s*/\s*\d{1,2}:\d{2}\b")

X_CONTENT_TYPE_IDS = {
    "plain_text": "x_type_plain_text",
    "self_thread": "x_type_self_thread",
    "link": "x_type_link",
    "github_repo": "x_type_github_repo",
    "image": "x_type_image",
    "video_presence": "x_type_video_presence",
}
X_MEDIA_ROOT = ROOT / "data" / "children" / "x" / "runtime" / "media"
X_MEDIA_MAX_BYTES = 8 * 1024 * 1024
X_VIDEO_MAX_BYTES = 8 * 1024 * 1024
X_SYNC_DOWNLOAD_MISSING_MEDIA_ENV = "SUITE_X_SYNC_DOWNLOAD_MISSING_MEDIA"
X_REQUIRED_ROW_TYPES = (
    "post",
    "comment",
    "thread_context",
    "image",
    "video",
    "github_repo",
    "repo_snapshot",
    "external_page",
    "page_snapshot",
    "screenshot",
    "metric",
)
X_TYPED_PACKET_ROW_TYPES = {
    "thread_context",
    "image",
    "video",
    "github_repo",
    "repo_snapshot",
    "external_page",
    "page_snapshot",
}
X_PRUNABLE_ROW_TYPES = {
    "media_ref",
    "screenshot",
    "thread_context",
    "image",
    "video",
    "github_repo",
    "repo_snapshot",
    "external_page",
    "page_snapshot",
    "metric",
}
X_SCREENSHOT_BAD_HEIGHT = 1200
X_ENRICHMENT_DIR = ROOT / "data" / "children" / "x" / "runtime" / "enrichment"
X_CANDIDATES_JSONL = X_ENRICHMENT_DIR / "candidates.jsonl"
X_CANDIDATES_SUMMARY = X_ENRICHMENT_DIR / "summary.json"
X_LINK_SNAPSHOTS = X_ENRICHMENT_DIR / "link-snapshots.json"
X_PACKET_PROOFS_JSON = X_ENRICHMENT_DIR / "packet-proofs.json"
X_PACKET_PROOF_IMAGE = ROOT / "agent-ops" / "proof" / "2026-06-28-x-pre-annotation-packet-proof.png"

REQUIRED_CHILD_COLUMNS = (
    "palimpsest_id",
    "row_type",
    "source_lane_id",
    "source_record_id",
    "event_at",
    "metadata_json",
)

SOURCE_PATHS = {
    "aichats": (R.ASSISTANT_USAGE_LATEST,),
    "x": (R.TWIT_DB,),
    "meetings": (R.MEETING_INDEX_PATH,),
    "switchboard": (R.SWITCHBOARD_TASKS_COMPLETED_MD,),
    "agentops": (
        ROOT / "agent-ops" / "canonical-edits" / "suite-edit-log.jsonl",
        ROOT / "agent-ops" / "proof" / "talk-to-agent.jsonl",
        ROOT / "agent-ops" / "proof" / "talk-to-chrome.jsonl",
        ROOT / "agent-ops" / "generated" / "agent-timestamps.jsonl",
    ),
    "maps": (R.PRATIKR_PUBLIC_DATA_ROOT / "maps-annotations.json",),
    "charts": (R.PRATIKR_PUBLIC_DATA_ROOT / "charts-annotations.json",),
    "articles": (R.PRATIKR_ARTICLES_PATH, R.PRATIKR_PUBLIC_DATA_ROOT / "public-suite-feed.json"),
    "youtube": (R.PRATIKR_PUBLIC_DATA_ROOT / "youtube-videos.json",),
    "notes": (),
    "media": (R.MEDIA_INDEX,),
    "communications": (R.MATRIX_EVENTS_INDEX,),
    "google": (ROOT / "data" / "children" / "google" / "runtime" / "google-api-inventory.json",),
    "gmail": (
        ROOT / "data" / "children" / "google" / "runtime" / "gmail" / "gmail-message-ids.jsonl.gz",
        ROOT / "data" / "children" / "google" / "runtime" / "gmail" / "gmail-messages.jsonl.gz",
    ),
    "finances": (R.FINANCE_PROVIDER_DB,),
}

OPENROUTER_MODELS_URL = "https://openrouter.ai/api/v1/models"
AICHAT_COST_SNAPSHOT = ROOT / "data" / "children" / "aichats" / "runtime" / "openrouter-model-prices.json"
SYNC_EVENTS_LOG = ROOT / "runtime" / "events" / "sync-events.jsonl"
SYNC_EVENTS_LOCK = ROOT / "runtime" / "locks" / "sync-events.lock"
READ_MODEL_MUTATION_MARKER = ROOT / "runtime" / "read-model-mutated-at.json"
SYNC_FINALIZATION_LOCK = ROOT / "runtime" / "locks" / "sync-finalization.lock"
SYNC_FINALIZATION_LOCK_KEY = "suite.sync.heavy_db_finalization.v1"
SYNC_EVENT_TOPIC = "suite.sync.events"
KAFKA_PRODUCER_TIMEOUT_SECONDS = 3


class SyncBlocked(RuntimeError):
    """Raised when one adapter cannot safely sync its source."""


def json_text(value: Any) -> str:
    return json.dumps(value if value is not None else {}, sort_keys=True, ensure_ascii=False, default=str)


def sha_text(value: Any) -> str:
    return hashlib.sha256(str(value or "").encode("utf-8")).hexdigest()


def short_hash(value: Any) -> str:
    return sha_text(value)[:24]


def stable_item_id(*parts: object) -> str:
    raw = "|".join(str(part or "") for part in parts)
    return f"item:{uuid.uuid5(uuid.NAMESPACE_URL, raw).hex}"


def utc_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _advisory_lock_pair(name: str) -> tuple[int, int]:
    raw = hashlib.sha256(name.encode("utf-8")).digest()
    return (
        int.from_bytes(raw[:4], "big", signed=False) - (2**31),
        int.from_bytes(raw[4:8], "big", signed=False) - (2**31),
    )


def _split_host_port(value: str, default_port: int = 9092) -> tuple[str, int]:
    first = str(value or "").split(",", 1)[0].strip() or f"127.0.0.1:{default_port}"
    if "://" in first:
        first = first.split("://", 1)[1]
    if ":" not in first:
        return first, default_port
    host, port_text = first.rsplit(":", 1)
    try:
        port = int(port_text)
    except ValueError:
        port = default_port
    return host or "127.0.0.1", port


def kafka_bootstrap_servers() -> str:
    return (
        os.environ.get("SUITE_KAFKA_BOOTSTRAP_SERVERS")
        or os.environ.get("KAFKA_BOOTSTRAP_SERVERS")
        or os.environ.get("REDPANDA_BROKERS")
        or os.environ.get("KAFKA_BROKERS")
        or "127.0.0.1:9092"
    ).strip()


def _tcp_reachable(host: str, port: int, timeout: float = 0.25) -> tuple[bool, str]:
    started = time.perf_counter()
    try:
        with socket.create_connection((host, port), timeout=timeout):
            elapsed = round((time.perf_counter() - started) * 1000, 2)
            return True, f"tcp reachable in {elapsed}ms"
    except OSError as exc:
        return False, str(exc)[:180]


def _kafka_producer_command(brokers: str, topic: str) -> tuple[list[str], str]:
    override = os.environ.get("SUITE_KAFKA_PRODUCER_CMD", "").strip()
    if override:
        return [*shlex.split(override), topic], "SUITE_KAFKA_PRODUCER_CMD"
    rpk = shutil.which("rpk")
    if rpk:
        return [rpk, "topic", "produce", topic, "--brokers", brokers], "rpk"
    kcat = shutil.which("kcat") or shutil.which("kafkacat")
    if kcat:
        return [kcat, "-P", "-b", brokers, "-t", topic], "kcat"
    console = shutil.which("kafka-console-producer")
    if console:
        return [console, "--bootstrap-server", brokers, "--topic", topic], "kafka-console-producer"
    docker = shutil.which("docker")
    compose_file = ROOT / "docker-compose.infra.yml"
    if docker and compose_file.exists():
        return [
            docker,
            "compose",
            "-p",
            "suite-infra",
            "-f",
            str(compose_file),
            "exec",
            "-T",
            "redpanda",
            "rpk",
            "topic",
            "produce",
            topic,
            "--brokers",
            "127.0.0.1:19092",
        ], "docker-compose-rpk"
    return [], ""


def _kafka_create_topic_if_needed(topic: str) -> dict[str, Any]:
    docker = shutil.which("docker")
    compose_file = ROOT / "docker-compose.infra.yml"
    if not docker or not compose_file.exists():
        return {"status": "skipped", "reason": "docker_compose_unavailable"}
    cmd = [
        docker,
        "compose",
        "-p",
        "suite-infra",
        "-f",
        str(compose_file),
        "exec",
        "-T",
        "redpanda",
        "rpk",
        "topic",
        "create",
        topic,
        "--brokers",
        "127.0.0.1:19092",
    ]
    proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, timeout=KAFKA_PRODUCER_TIMEOUT_SECONDS)
    if proc.returncode == 0:
        return {"status": "ok", "producer": "docker-compose-rpk", "stdout_tail": proc.stdout[-300:]}
    combined = f"{proc.stdout}\n{proc.stderr}".lower()
    if "already exists" in combined or "topic_already_exists" in combined:
        return {"status": "already_exists", "producer": "docker-compose-rpk"}
    return {"status": "error", "producer": "docker-compose-rpk", "returncode": proc.returncode, "stderr_tail": proc.stderr[-500:]}


def _try_kafka_emit(event: Mapping[str, Any]) -> dict[str, Any]:
    topic = os.environ.get("SUITE_SYNC_EVENT_TOPIC", SYNC_EVENT_TOPIC).strip() or SYNC_EVENT_TOPIC
    brokers = kafka_bootstrap_servers()
    host, port = _split_host_port(brokers)
    reachable, detail = _tcp_reachable(host, port)
    if not reachable:
        return {
            "status": "disabled",
            "reason": "broker_unreachable",
            "bootstrap_servers": brokers,
            "topic": topic,
            "detail": detail,
        }
    cmd, producer = _kafka_producer_command(brokers, topic)
    if not cmd:
        return {
            "status": "disabled",
            "reason": "no_local_cli_producer",
            "bootstrap_servers": brokers,
            "topic": topic,
            "detail": "install rpk, kcat, kafka-console-producer, or set SUITE_KAFKA_PRODUCER_CMD",
        }
    topic_create = _kafka_create_topic_if_needed(topic) if producer == "docker-compose-rpk" else {"status": "not_needed"}
    if topic_create.get("status") == "error":
        return {
            "status": "error",
            "reason": "topic_create_failed",
            "producer": producer,
            "bootstrap_servers": brokers,
            "topic": topic,
            "topic_create": topic_create,
        }
    try:
        proc = subprocess.run(
            cmd,
            input=json.dumps(event, sort_keys=True, ensure_ascii=False) + "\n",
            text=True,
            capture_output=True,
            timeout=KAFKA_PRODUCER_TIMEOUT_SECONDS,
            cwd=str(ROOT),
        )
    except Exception as exc:  # noqa: BLE001
        return {
            "status": "error",
            "reason": "producer_exception",
            "producer": producer,
            "bootstrap_servers": brokers,
            "topic": topic,
            "detail": str(exc)[:300],
        }
    if proc.returncode != 0:
        return {
            "status": "error",
            "reason": "producer_returncode",
            "producer": producer,
            "returncode": proc.returncode,
            "bootstrap_servers": brokers,
            "topic": topic,
            "stderr_tail": proc.stderr[-500:],
        }
    return {
        "status": "producer_acknowledged",
        "producer": producer,
        "bootstrap_servers": brokers,
        "topic": topic,
        "topic_create": topic_create,
        "note": "producer accepted event; consumer delivery is not asserted",
    }


def _append_event_jsonl(event: Mapping[str, Any]) -> dict[str, Any]:
    SYNC_EVENTS_LOG.parent.mkdir(parents=True, exist_ok=True)
    SYNC_EVENTS_LOCK.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(event, ensure_ascii=False, sort_keys=True, default=str) + "\n"
    with SYNC_EVENTS_LOCK.open("a+", encoding="utf-8") as lock_handle:
        fcntl.flock(lock_handle.fileno(), fcntl.LOCK_EX)
        try:
            with SYNC_EVENTS_LOG.open("a", encoding="utf-8") as handle:
                handle.write(line)
                handle.flush()
                os.fsync(handle.fileno())
        finally:
            fcntl.flock(lock_handle.fileno(), fcntl.LOCK_UN)
    return {"status": "written", "path": str(SYNC_EVENTS_LOG.relative_to(ROOT))}


def emit_sync_event(event_type: str, **fields: Any) -> dict[str, Any]:
    event: dict[str, Any] = {
        "schema": "suite_sync_event_v1",
        "event_id": uuid.uuid4().hex,
        "event_type": event_type,
        "created_at": utc_now(),
        "pid": os.getpid(),
        "engine": suite_db.engine(),
        **fields,
    }
    kafka_delivery = _try_kafka_emit(event)
    event["delivery"] = {
        "kafka": kafka_delivery,
        "local_jsonl": {"status": "written", "path": str(SYNC_EVENTS_LOG.relative_to(ROOT))},
    }
    try:
        local_delivery = _append_event_jsonl(event)
    except Exception as exc:  # noqa: BLE001
        local_delivery = {"status": "error", "error_summary": str(exc)[:300]}
    event["delivery"]["local_jsonl"] = local_delivery
    return event["delivery"]


def touch_read_model_mutation_marker(reason: str, *, table: str = "") -> None:
    READ_MODEL_MUTATION_MARKER.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": "suite-read-model-mutation-marker-v1",
        "updated_at": utc_now(),
        "reason": reason,
        "table": table,
        "source": "backend.sync.manager",
    }
    READ_MODEL_MUTATION_MARKER.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


@contextmanager
def db_finalization_lock(conn: Any, *, action: str, table: str = ""):
    started = time.perf_counter()
    if suite_db.is_postgres():
        key1, key2 = _advisory_lock_pair(SYNC_FINALIZATION_LOCK_KEY)
        conn.execute("SELECT pg_advisory_lock(?, ?)", (key1, key2)).fetchone()
        try:
            yield {
                "backend": "postgres_advisory_lock",
                "key": SYNC_FINALIZATION_LOCK_KEY,
                "action": action,
                "table": table,
                "wait_ms": round((time.perf_counter() - started) * 1000, 2),
                "release": "context_exit",
            }
        finally:
            try:
                conn.execute("SELECT pg_advisory_unlock(?, ?)", (key1, key2)).fetchone()
            except Exception:
                pass
        return
    SYNC_FINALIZATION_LOCK.parent.mkdir(parents=True, exist_ok=True)
    with SYNC_FINALIZATION_LOCK.open("a+", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield {
                "backend": "local_fcntl_lock_file",
                "path": str(SYNC_FINALIZATION_LOCK.relative_to(ROOT)),
                "action": action,
                "table": table,
                "wait_ms": round((time.perf_counter() - started) * 1000, 2),
                "release": "context_exit",
            }
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def action_progress(stage: str, percent: int, **extra: Any) -> None:
    path = os.environ.get("SUITE_ACTION_PROGRESS", "")
    queue_action_id = os.environ.get("SUITE_QUEUE_ACTION_ID", "")
    direct_action_id = os.environ.get("SUITE_ACTION_ID", "")
    action_type = os.environ.get("SUITE_ACTION_TYPE", "")
    lane = os.environ.get("SUITE_ACTION_LANE", "") or str(extra.get("lane") or "")
    payload = {
        "stage": stage,
        "percent": max(0, min(100, int(percent))),
        "updated_at": utc_now(),
        **extra,
    }
    if path:
        try:
            Path(path).write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        except OSError:
            pass
    try:
        emit_sync_event("action_progress", progress=payload, progress_path=path)
    except Exception:
        pass
    if queue_action_id:
        try:
            action_events.record_action_event(
                action_id=queue_action_id,
                action_type=action_type or str(extra.get("action_type") or "sync"),
                lane=lane,
                event_name="action.heartbeat",
                status="running",
                payload={
                    "direct_action_id": direct_action_id,
                    "progress_path": path,
                    "completed_count": _aichat_int(extra.get("done") or extra.get("completed")),
                    "total_count": _aichat_int(extra.get("total")),
                    "failed_count": _aichat_int(extra.get("failed")),
                },
                stage_key=stage,
                current_item=str(extra.get("current_item") or direct_action_id),
                completed_count=_aichat_int(extra.get("done") or extra.get("completed")),
                total_count=_aichat_int(extra.get("total")),
                failed_count=_aichat_int(extra.get("failed")),
                metadata={
                    "component": "backend.sync.manager.action_progress",
                    "direct_action_id": direct_action_id,
                    "progress_path": path,
                },
            )
        except Exception:
            pass


def smoke_serialization() -> dict[str, Any]:
    with db_connect() as conn:
        with db_finalization_lock(conn, action="smoke_serialization", table="") as lock_info:
            pass
        if suite_db.is_postgres():
            try:
                conn.rollback()
            except Exception:
                pass
    delivery = emit_sync_event("sync.serialization.smoke", lock=lock_info)
    return {
        "status": "ok",
        "engine": suite_db.engine(),
        "generated_at": utc_now(),
        "lock": lock_info,
        "event_delivery": delivery,
        "event_log": str(SYNC_EVENTS_LOG.relative_to(ROOT)),
        "kafka_note": "producer success only means the event was accepted by the local producer; consumer delivery is not asserted",
    }


def emit_sync_completion(table: str, result: Mapping[str, Any], *, dry_run: bool, lock: Mapping[str, Any] | None = None) -> None:
    try:
        emit_sync_event(
            "sync.table.completed",
            table=table,
            dry_run=dry_run,
            status=result.get("status"),
            source_rows_seen=result.get("source_rows_seen"),
            inserted=result.get("inserted"),
            updated=result.get("updated"),
            skipped=result.get("skipped"),
            pruned=result.get("pruned"),
            db_rows_before=result.get("db_rows_before"),
            db_rows_after=result.get("db_rows_after"),
            lock=lock or {},
        )
    except Exception:
        pass


def db_connect():
    if suite_db.is_postgres():
        return suite_db.connect_postgres()
    conn = sqlite3.connect(ROOT / "runtime" / "db" / "suite-v1.5.sqlite3")
    conn.row_factory = sqlite3.Row
    return conn


def quote_ident(name: str) -> str:
    if name not in {"palimpsest", "suite_data_registry", *CHILD_TABLE_NAMES}:
        raise ValueError(f"unknown table: {name}")
    return '"' + name.replace('"', '""') + '"'


def table_columns(conn: Any, table: str) -> set[str]:
    return {str(row["name"]) for row in conn.execute(f"PRAGMA table_info({quote_ident(table)})")}


def db_count(conn: Any, table: str) -> int:
    return int(conn.execute(f"SELECT COUNT(*) AS n FROM {quote_ident(table)}").fetchone()["n"] or 0)


def ensure_child_sync_lookup_index(conn: Any, table: str) -> None:
    if table not in CHILD_TABLES:
        return
    conn.execute(
        f"""
        CREATE INDEX IF NOT EXISTS ix_{table}_source_record_row_type
        ON {quote_ident(table)}(source_record_id,row_type,updated_at DESC)
        """
    )


def max_event(conn: Any, table: str) -> str:
    row = conn.execute(
        f"""
        SELECT MAX(COALESCE(NULLIF(event_at,''), NULLIF(happened_at,''))) AS m
        FROM {quote_ident(table)}
        """
    ).fetchone()
    return str(row["m"] or "") if row else ""


def source_info(path: Path) -> dict[str, Any]:
    exists = path.exists()
    info = {
        "path": str(path),
        "exists": exists,
        "size_bytes": path.stat().st_size if exists else 0,
        "mtime": datetime.fromtimestamp(path.stat().st_mtime, UTC).isoformat() if exists else "",
    }
    return info


def source_inventory_for(table: str) -> list[dict[str, Any]]:
    return [source_info(path) for path in SOURCE_PATHS.get(table, ())]


def stable_registry_id(
    level: str,
    child_table: str = "",
    row_type: str = "",
    source_lane_id: str = "",
    consumption_lane_id: str = "",
    id_field_name: str = "",
    id_level: str = "",
) -> str:
    raw = "|".join(
        str(part or "")
        for part in (level, child_table, row_type, source_lane_id, consumption_lane_id, id_field_name, id_level)
    )
    return "reg_" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def child_spec_row_types() -> dict[str, set[str]]:
    row_types: dict[str, set[str]] = {table: set() for table in CHILD_TABLES}
    try:
        specs = all_child_specs()
    except Exception:
        specs = []
    for spec in specs:
        table = str(spec.get("table") or "")
        if table not in row_types:
            continue
        for row_type in spec.get("row_types", ()) or ():
            text = str(row_type or "").strip()
            if text:
                row_types[table].add(text)
    for table, row_type in DEFAULT_ROW_TYPE.items():
        if table in row_types and row_type:
            row_types[table].add(row_type)
    for row_type in X_REQUIRED_ROW_TYPES:
        row_types["x"].add(row_type)
    return row_types


def registry_payload_for_row_type(table: str, row_type: str) -> dict[str, Any]:
    pk = CHILD_TABLE_ID_COLUMNS[table]
    row_type = row_type or DEFAULT_ROW_TYPE[table]
    return {
        "registry_id": stable_registry_id("row_type", table, row_type),
        "registry_level": "row_type",
        "parent_table": "palimpsest",
        "child_table": table,
        "row_type": row_type,
        "source_lane_id": "",
        "source_family": "",
        "source_provider": "",
        "consumption_lane_id": "",
        "consumption_family": "",
        "id_field_name": "",
        "id_prefix": "",
        "id_level": "",
        "required_fields_json": json_text([pk, "palimpsest_id", "row_type", "source_lane_id", "source_record_id", "metadata_json"]),
        "indexed_fields_json": json_text(["row_type", "source_lane_id", "source_record_id", "event_at"]),
        "allowed_child_table": table,
        "palimpsest_required": 1,
        "machine_accessible": 1,
        "privacy_level": "private",
        "status": "active",
        "cardinality": "one_to_many",
        "parent_link_rule": "palimpsest_parent_required",
        "row_scope": row_type,
        "description": f"{table}.{row_type} typed row",
        "metadata_json": json_text({"schema": "suite_row_type_registry_v1", "managed_by": "backend.sync.manager"}),
    }


def mother_registry_payload(table: str, row_type: str) -> dict[str, str]:
    registry_id = stable_registry_id("row_type", table, row_type or DEFAULT_ROW_TYPE[table])
    return {
        "registry_id": registry_id,
        "registry_level": "row_type",
        "child_table": table,
        "row_type": row_type or DEFAULT_ROW_TYPE[table],
    }


def ensure_row_type_registry(conn: Any, table: str, row_type: str) -> dict[str, str]:
    if table not in CHILD_TABLES:
        raise ValueError(f"unknown child table: {table}")
    payload = registry_payload_for_row_type(table, row_type)
    conn.execute(
        """
        INSERT INTO suite_data_registry(
            registry_id,registry_level,parent_table,child_table,row_type,source_lane_id,source_family,source_provider,
            consumption_lane_id,consumption_family,id_field_name,id_prefix,id_level,required_fields_json,indexed_fields_json,
            allowed_child_table,palimpsest_required,machine_accessible,privacy_level,status,cardinality,parent_link_rule,row_scope,
            description,metadata_json
        )
        VALUES(
            :registry_id,:registry_level,:parent_table,:child_table,:row_type,:source_lane_id,:source_family,:source_provider,
            :consumption_lane_id,:consumption_family,:id_field_name,:id_prefix,:id_level,:required_fields_json,:indexed_fields_json,
            :allowed_child_table,:palimpsest_required,:machine_accessible,:privacy_level,:status,:cardinality,:parent_link_rule,:row_scope,
            :description,:metadata_json
        )
        ON CONFLICT(registry_id) DO UPDATE SET
            registry_level=excluded.registry_level,
            parent_table=excluded.parent_table,
            child_table=excluded.child_table,
            row_type=excluded.row_type,
            required_fields_json=excluded.required_fields_json,
            indexed_fields_json=excluded.indexed_fields_json,
            allowed_child_table=excluded.allowed_child_table,
            palimpsest_required=excluded.palimpsest_required,
            machine_accessible=excluded.machine_accessible,
            privacy_level=excluded.privacy_level,
            status=excluded.status,
            cardinality=excluded.cardinality,
            parent_link_rule=excluded.parent_link_rule,
            row_scope=excluded.row_scope,
            description=excluded.description,
            updated_at=CURRENT_TIMESTAMP
        """,
        payload,
    )
    return mother_registry_payload(table, str(payload["row_type"]))


def ensure_lane_registry(conn: Any, table: str, *, lane_level: str, lane_id: str, provider: str = "") -> dict[str, str]:
    if table not in CHILD_TABLES:
        raise ValueError(f"unknown child table: {table}")
    lane_id = str(lane_id or "").strip()
    if not lane_id:
        return {"registry_id": "", "registry_level": lane_level}
    if lane_level not in {"source_lane", "consumption_lane"}:
        raise ValueError(f"unknown lane registry level: {lane_level}")
    registry_id = stable_registry_id(lane_level, table, lane_id)
    is_source = lane_level == "source_lane"
    payload = {
        "registry_id": registry_id,
        "registry_level": lane_level,
        "parent_table": "palimpsest",
        "child_table": table,
        "row_type": "",
        "source_lane_id": lane_id if is_source else "",
        "source_family": table if is_source else "",
        "source_provider": str(provider or "") if is_source else "",
        "consumption_lane_id": "" if is_source else lane_id,
        "consumption_family": "" if is_source else table,
        "id_field_name": "source_record_id" if is_source else "",
        "id_prefix": lane_id,
        "id_level": lane_level,
        "required_fields_json": json_text(["palimpsest_id", "row_type", "source_lane_id", "source_record_id"] if is_source else ["palimpsest_id", "consumption_lane_id"]),
        "indexed_fields_json": json_text(["source_lane_id", "source_record_id", "event_at"] if is_source else ["consumption_lane_id", "event_at"]),
        "allowed_child_table": table,
        "palimpsest_required": 1,
        "machine_accessible": 1,
        "privacy_level": "private",
        "status": "active",
        "cardinality": "one_to_many",
        "parent_link_rule": "palimpsest_parent_required",
        "row_scope": lane_id,
        "description": f"{table}.{lane_id} {lane_level}",
        "metadata_json": json_text({"schema": "suite_lane_registry_v1", "managed_by": "backend.sync.manager"}),
    }
    conn.execute(
        """
        INSERT INTO suite_data_registry(
            registry_id,registry_level,parent_table,child_table,row_type,source_lane_id,source_family,source_provider,
            consumption_lane_id,consumption_family,id_field_name,id_prefix,id_level,required_fields_json,indexed_fields_json,
            allowed_child_table,palimpsest_required,machine_accessible,privacy_level,status,cardinality,parent_link_rule,row_scope,
            description,metadata_json
        )
        VALUES(
            :registry_id,:registry_level,:parent_table,:child_table,:row_type,:source_lane_id,:source_family,:source_provider,
            :consumption_lane_id,:consumption_family,:id_field_name,:id_prefix,:id_level,:required_fields_json,:indexed_fields_json,
            :allowed_child_table,:palimpsest_required,:machine_accessible,:privacy_level,:status,:cardinality,:parent_link_rule,:row_scope,
            :description,:metadata_json
        )
        ON CONFLICT(registry_id) DO UPDATE SET
            registry_level=excluded.registry_level,
            child_table=excluded.child_table,
            source_lane_id=excluded.source_lane_id,
            source_provider=excluded.source_provider,
            consumption_lane_id=excluded.consumption_lane_id,
            required_fields_json=excluded.required_fields_json,
            indexed_fields_json=excluded.indexed_fields_json,
            status=excluded.status,
            description=excluded.description,
            metadata_json=excluded.metadata_json,
            updated_at=CURRENT_TIMESTAMP
        """,
        payload,
    )
    return {"registry_id": registry_id, "registry_level": lane_level}


def ensure_registry_row(
    conn: Any,
    *,
    registry_level: str,
    registry_id: str,
    child_table: str = "",
    row_type: str = "",
    id_field_name: str = "",
    row_scope: str = "",
    description: str = "",
    metadata: dict[str, Any] | None = None,
) -> dict[str, str]:
    """General-purpose mother-registry writer for id kinds beyond row_type.

    Pratik's contract: no id should exist outside the mother registry. This is
    the one insert path for anything that is not a per-row unique id (those
    correctly stay on the row itself) but IS a type-level id meant to be
    consistent and findable across many rows -- content-type ids (x_type_image,
    x_type_github_repo, ...) and annotation-version ids both use this.
    """
    payload = {
        "registry_id": registry_id,
        "registry_level": registry_level,
        "parent_table": "palimpsest",
        "child_table": child_table,
        "row_type": row_type,
        "source_lane_id": "",
        "source_family": "",
        "source_provider": "",
        "consumption_lane_id": "",
        "consumption_family": "",
        "id_field_name": id_field_name,
        "id_prefix": "",
        "id_level": "",
        "required_fields_json": json_text([]),
        "indexed_fields_json": json_text([]),
        "allowed_child_table": child_table,
        "palimpsest_required": 0,
        "machine_accessible": 1,
        "privacy_level": "private",
        "status": "active",
        "cardinality": "many_to_one" if registry_level == "content_type" else "one_to_one",
        "parent_link_rule": "",
        "row_scope": row_scope,
        "description": description,
        "metadata_json": json_text(metadata or {"schema": "suite_general_registry_v1", "managed_by": "backend.sync.manager"}),
    }
    conn.execute(
        """
        INSERT INTO suite_data_registry(
            registry_id,registry_level,parent_table,child_table,row_type,source_lane_id,source_family,source_provider,
            consumption_lane_id,consumption_family,id_field_name,id_prefix,id_level,required_fields_json,indexed_fields_json,
            allowed_child_table,palimpsest_required,machine_accessible,privacy_level,status,cardinality,parent_link_rule,row_scope,
            description,metadata_json
        )
        VALUES(
            :registry_id,:registry_level,:parent_table,:child_table,:row_type,:source_lane_id,:source_family,:source_provider,
            :consumption_lane_id,:consumption_family,:id_field_name,:id_prefix,:id_level,:required_fields_json,:indexed_fields_json,
            :allowed_child_table,:palimpsest_required,:machine_accessible,:privacy_level,:status,:cardinality,:parent_link_rule,:row_scope,
            :description,:metadata_json
        )
        ON CONFLICT(registry_id) DO UPDATE SET
            description=excluded.description,
            metadata_json=excluded.metadata_json,
            updated_at=CURRENT_TIMESTAMP
        """,
        payload,
    )
    return {"registry_id": registry_id, "registry_level": registry_level}


def ensure_content_type_registry(conn: Any) -> dict[str, Any]:
    """Register every X_CONTENT_TYPE_IDS value as a real mother row. Idempotent."""
    registered = []
    for content_type, mother_type_id in X_CONTENT_TYPE_IDS.items():
        ensure_registry_row(
            conn,
            registry_level="content_type",
            registry_id=mother_type_id,
            child_table="x",
            id_field_name=content_type,
            row_scope=content_type,
            description=f"x post content-type id for '{content_type}' (multiple can apply to one post)",
        )
        registered.append(mother_type_id)
    conn.commit()
    return {"status": "ok", "registered": registered}


def ensure_annotation_version_registry(conn: Any, *, type_key: str, palimpsest_id: str, version_id: str, annotation_version: str) -> dict[str, Any]:
    """Register a newly-written annotation version id in mother. Best-effort:
    caller must not let this raise into a live paid annotation write path."""
    ensure_registry_row(
        conn,
        registry_level="annotation_version",
        registry_id=version_id,
        child_table=type_key,
        id_field_name=version_id,
        row_scope=palimpsest_id,
        description=f"annotation version for {type_key}/{palimpsest_id} (schema {annotation_version})",
        metadata={"schema": "suite_annotation_version_registry_v1", "annotation_version": annotation_version, "palimpsest_id": palimpsest_id},
    )
    return {"status": "ok", "registry_id": version_id}


def ensure_all_row_type_registries(conn: Any, table: str | None = None) -> dict[str, Any]:
    tables = [table] if table else list(CHILD_TABLES)
    wanted = child_spec_row_types()
    inserted_or_updated = 0
    row_types_by_table: dict[str, list[str]] = {}
    for child_table in tables:
        if child_table not in CHILD_TABLES:
            raise ValueError(f"unknown child table: {child_table}")
        row_types = set(wanted.get(child_table, set()))
        try:
            for row in conn.execute(
                f"SELECT DISTINCT row_type FROM {quote_ident(child_table)} WHERE COALESCE(row_type,'')<>''"
            ).fetchall():
                row_type = str(row["row_type"] if isinstance(row, Mapping) else row[0]).strip()
                if row_type:
                    row_types.add(row_type)
        except Exception:
            try:
                conn.rollback()
            except Exception:
                pass
        for row_type in sorted(row_types):
            ensure_row_type_registry(conn, child_table, row_type)
            inserted_or_updated += 1
        row_types_by_table[child_table] = sorted(row_types)
    try:
        conn.commit()
    except Exception:
        pass
    return {
        "status": "ok",
        "tables": {child_table: {"row_types": values, "count": len(values)} for child_table, values in row_types_by_table.items()},
        "row_type_registry_rows_touched": inserted_or_updated,
    }


def child_metadata_with_mother(record: Mapping[str, Any], palimpsest_id: str, child_id: str, registry: Mapping[str, str]) -> str:
    metadata = x_json(record.get("metadata_json"), {}) if isinstance(record.get("metadata_json"), str) else dict(record.get("metadata_json") or {})
    if not isinstance(metadata, dict):
        metadata = {}
    registry_id = str(registry["registry_id"])
    source_lane_id = str(record.get("source_lane_id") or "")
    consumption_lane_id = str(record.get("consumption_lane_id") or "")
    source_lane_registry_id = stable_registry_id("source_lane", str(record.get("table") or ""), source_lane_id) if source_lane_id else ""
    consumption_lane_registry_id = stable_registry_id("consumption_lane", str(record.get("table") or ""), consumption_lane_id) if consumption_lane_id else ""
    metadata.update(
        {
            "row_type_registry_id": registry_id,
            "mother_row_type_registry_id": registry_id,
            "source_lane_registry_id": source_lane_registry_id,
            "mother_source_lane_registry_id": source_lane_registry_id,
            "consumption_lane_registry_id": consumption_lane_registry_id,
            "mother_consumption_lane_registry_id": consumption_lane_registry_id,
            "mother_registry": {
                "registry_id": registry_id,
                "registry_level": str(registry["registry_level"]),
                "child_table": str(registry["child_table"]),
                "row_type": str(registry["row_type"]),
            },
            "mother_source_lane": {
                "registry_id": source_lane_registry_id,
                "registry_level": "source_lane",
                "child_table": str(record.get("table") or ""),
                "source_lane_id": source_lane_id,
            },
            "mother_consumption_lane": {
                "registry_id": consumption_lane_registry_id,
                "registry_level": "consumption_lane",
                "child_table": str(record.get("table") or ""),
                "consumption_lane_id": consumption_lane_id,
            },
            "parent_palimpsest_id": palimpsest_id,
            "source_fact_id": str(record.get("source_event_id") or record.get("source_record_id") or child_id),
        }
    )
    return json_text(metadata)


def metadata_has_mother(metadata_json: Any, registry_id: str = "") -> bool:
    metadata = x_json(metadata_json, {}) if isinstance(metadata_json, str) else metadata_json
    if not isinstance(metadata, Mapping):
        return False
    mother = metadata.get("mother_registry")
    if not isinstance(mother, Mapping):
        return False
    required = (
        "row_type_registry_id",
        "mother_row_type_registry_id",
        "source_lane_registry_id",
        "mother_source_lane_registry_id",
        "consumption_lane_registry_id",
        "mother_consumption_lane_registry_id",
        "parent_palimpsest_id",
        "source_fact_id",
    )
    if any(not str(metadata.get(key) or "").strip() for key in required):
        return False
    mother_required = ("registry_id", "registry_level", "child_table", "row_type")
    if any(not str(mother.get(key) or "").strip() for key in mother_required):
        return False
    if registry_id and str(metadata.get("row_type_registry_id") or "") != registry_id:
        return False
    return True


def proof_for_table(conn: Any, table: str) -> dict[str, int]:
    pk = CHILD_TABLE_ID_COLUMNS[table]
    qtable = quote_ident(table)
    qpk = '"' + pk.replace('"', '""') + '"'
    dup = conn.execute(
        f'SELECT COUNT(*) AS n FROM (SELECT {qpk} FROM {qtable} GROUP BY {qpk} HAVING COUNT(*)>1) d'
    ).fetchone()["n"]
    missing = conn.execute(
        f"""
        SELECT COUNT(*) AS n
        FROM {qtable}
        WHERE COALESCE({qpk},'')=''
           OR COALESCE(row_type,'')=''
           OR COALESCE(source_lane_id,'')=''
           OR COALESCE(source_record_id,'')=''
        """
    ).fetchone()["n"]
    orphan = conn.execute(
        f"""
        SELECT COUNT(*) AS n
        FROM {qtable} c
        LEFT JOIN palimpsest p ON p.palimpsest_id=c.palimpsest_id
        WHERE p.palimpsest_id IS NULL
        """
    ).fetchone()["n"]
    return {"duplicate_id_groups": int(dup or 0), "missing_required": int(missing or 0), "orphans": int(orphan or 0)}


def status() -> dict[str, Any]:
    with db_connect() as conn:
        tables = {}
        for table in CHILD_TABLES:
            tables[table] = {
                "rows": db_count(conn, table),
                "max_event_at": max_event(conn, table),
                "proof": proof_for_table(conn, table),
            }
        return {
            "status": "ok",
            "engine": suite_db.engine(),
            "generated_at": utc_now(),
            "palimpsest_rows": db_count(conn, "palimpsest"),
            "suite_data_registry_rows": db_count(conn, "suite_data_registry"),
            "tables": tables,
        }


def inventory() -> dict[str, Any]:
    with db_connect() as conn:
        tables = {}
        for table in CHILD_TABLES:
            adapter = ADAPTERS[table]
            try:
                records = adapter()
                tables[table] = {
                    "status": "ok" if records else "blocked_no_source_rows",
                    "source_rows_seen": len(records),
                    "source_lanes": sorted({str(row.get("source_lane_id") or "") for row in records if row.get("source_lane_id")}),
                    "source_paths": source_inventory_for(table),
                    "db_rows": db_count(conn, table),
                    "db_max_event_at": max_event(conn, table),
                }
            except SyncBlocked as exc:
                tables[table] = {
                    "status": "blocked",
                    "blocker": str(exc),
                    "source_rows_seen": 0,
                    "source_lanes": [],
                    "source_paths": source_inventory_for(table),
                    "db_rows": db_count(conn, table),
                    "db_max_event_at": max_event(conn, table),
                }
            except Exception as exc:  # noqa: BLE001
                tables[table] = {
                    "status": "error",
                    "error_summary": str(exc)[:500],
                    "source_rows_seen": 0,
                    "source_lanes": [],
                    "source_paths": source_inventory_for(table),
                    "db_rows": db_count(conn, table),
                    "db_max_event_at": max_event(conn, table),
                }
        return {"status": "ok", "generated_at": utc_now(), "tables": tables}


def safe_dt(value: Any, fallback_date: str = "") -> str:
    text = str(value or "").strip()
    if not text and fallback_date:
        text = f"{fallback_date}T00:00:00+00:00"
    return R._canonical_dt(text) if text else ""


def safe_metadata(value: Mapping[str, Any]) -> dict[str, Any]:
    blocked = {
        "body",
        "text",
        "content",
        "formatted_body",
        "transcript_text",
        "conversation_text",
        "raw_text",
        "messages",
        "chat_messages",
        "mapping",
    }
    out: dict[str, Any] = {}
    for key, item in value.items():
        if key in blocked:
            continue
        if isinstance(item, dict):
            out[key] = safe_metadata(item)
        elif isinstance(item, list):
            out[key] = [
                safe_metadata(part) if isinstance(part, Mapping) else part
                for part in item
                if not isinstance(part, str) or len(part) <= 240
            ]
        elif isinstance(item, str):
            out[key] = item if len(item) <= 500 else f"<redacted:{len(item)} chars>"
        else:
            out[key] = item
    return out


def child_id_for(table: str, *parts: object) -> str:
    return stable_item_id(table, *parts)


def base_record(
    table: str,
    *,
    source_record_id: str,
    title: str,
    summary: str,
    source_system: str,
    source_table: str,
    source_path: str,
    event_at: str = "",
    captured_at: str = "",
    row_type: str = "",
    source_lane_id: str = "",
    source_provider: str = "",
    source_event_id: str = "",
    metadata: Mapping[str, Any] | None = None,
    parent_source_record_id: str = "",
    parent_title: str = "",
    parent_summary: str = "",
    content_hash: str = "",
    parent_metadata: Mapping[str, Any] | None = None,
    parent_content_hash: str = "",
    child_id: str = "",
    child_extra: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    parent_kind = PARENT_KIND[table]
    row_type = row_type or DEFAULT_ROW_TYPE[table]
    source_lane_id = source_lane_id or DEFAULT_SOURCE_LANE[table]
    provider = source_provider or source_system
    event_at = safe_dt(event_at)
    captured_at = safe_dt(captured_at) or event_at
    metadata = safe_metadata(metadata or {})
    content_hash = content_hash or short_hash({"table": table, "source_record_id": source_record_id, "metadata": metadata})
    record = {
        "table": table,
        "child_id": child_id,
        "palimpsest_id": "",
        "parent_kind": parent_kind,
        "parent_source_record_id": parent_source_record_id or source_record_id,
        "parent_title": (parent_title or title or source_record_id)[:240],
        "parent_summary": (parent_summary or summary or "")[:1000],
        "kind": row_type,
        "title": (title or source_record_id or table)[:240],
        "summary": (summary or "")[:1000],
        "source_system": source_system,
        "source_table": source_table,
        "source_record_id": source_record_id,
        "source_path": source_path,
        "happened_at": event_at,
        "captured_at": captured_at,
        "privacy_level": "private",
        "metadata_json": json_text(metadata),
        "row_type": row_type,
        "source_lane_id": source_lane_id,
        "source_family": table if table != "aichats" else "ai_chat",
        "source_provider": provider,
        "source_artifact_id": stable_item_id(f"{table}:artifact", source_path or source_system),
        "source_artifact_path": source_path,
        "source_event_id": source_event_id or source_record_id,
        "event_at": event_at,
        "content_hash": content_hash,
        "parent_metadata_json": json_text(safe_metadata(parent_metadata or metadata)),
        "parent_content_hash": parent_content_hash or content_hash,
        "sync_status": "synced",
        "parse_status": "parsed",
        "error_summary": "",
        "consumption_lane_id": DEFAULT_CONSUMPTION_LANE[table],
        "machine_accessible": 1,
    }
    record.update(child_extra or {})
    return record


def existing_parent_id(conn: Any, record: Mapping[str, Any]) -> str:
    rows = conn.execute(
        """
        SELECT palimpsest_id, source_table
        FROM palimpsest
        WHERE kind = ? AND source_record_id = ?
        ORDER BY CASE WHEN source_table = ? THEN 0 ELSE 1 END, updated_at DESC
        """,
        (record["parent_kind"], record["parent_source_record_id"], record["source_table"]),
    ).fetchall()
    if not rows:
        return ""
    unique_ids = {str(row["palimpsest_id"]) for row in rows}
    if record["table"] == "meetings" and len(unique_ids) > 1:
        raise SyncBlocked(f"ambiguous meeting parent for {record['parent_source_record_id']}: {sorted(unique_ids)[:5]}")
    return str(rows[0]["palimpsest_id"])


def fallback_parent_id(record: Mapping[str, Any]) -> str:
    if record["table"] == "x":
        return stable_item_id("tweet", record["parent_source_record_id"])
    return stable_item_id(record["parent_kind"], record["source_system"], record["source_table"], record["parent_source_record_id"])


def resolve_child_id(conn: Any, record: Mapping[str, Any], palimpsest_id: str) -> str:
    if record.get("child_id"):
        return str(record["child_id"])
    table = str(record["table"])
    pk = CHILD_TABLE_ID_COLUMNS[table]
    row = conn.execute(
        f"""
        SELECT "{pk}" AS id
        FROM {quote_ident(table)}
        WHERE source_record_id = ? AND row_type = ?
        ORDER BY updated_at DESC
        LIMIT 1
        """,
        (record["source_record_id"], record["row_type"]),
    ).fetchone()
    if row and row["id"]:
        return str(row["id"])
    return child_id_for(table, palimpsest_id, record["row_type"], record["source_record_id"])


CHILD_EXTRA_CHANGE_COLUMNS = {
    "google": (
        "service_name",
        "google_object_type",
        "native_object_id",
        "version_id",
        "credential_profile_id",
        "canonical_child_table",
        "canonical_child_id",
        "canonical_palimpsest_id",
        "permission_state",
        "takeout_export_id",
        "takeout_path",
    ),
    "gmail": (
        "gmail_message_id",
        "gmail_thread_id",
        "gmail_history_id",
        "internal_date_ms",
        "from_email",
        "to_email",
        "subject",
        "label_ids_json",
        "attachment_count",
        "size_estimate",
        "cleanup_state",
    ),
}


def child_extra_columns(table: str) -> list[str]:
    return list(CHILD_EXTRA_CHANGE_COLUMNS.get(table, ()))


def child_extra_unchanged(row: Mapping[str, Any], record: Mapping[str, Any], columns: Iterable[str]) -> bool:
    for column in columns:
        if column not in record:
            continue
        if str(row.get(column) or "") != str(record.get(column) or ""):
            return False
    return True


def child_unchanged(conn: Any, record: Mapping[str, Any]) -> bool:
    table = str(record["table"])
    pk = CHILD_TABLE_ID_COLUMNS[table]
    extra_cols = [column for column in child_extra_columns(table) if column in table_columns(conn, table)]
    extra_select = "".join(f', "{column}"' for column in extra_cols)
    registry_id = stable_registry_id("row_type", table, str(record.get("row_type") or DEFAULT_ROW_TYPE[table]))
    if record.get("child_id"):
        row = conn.execute(
            f"""
            SELECT content_hash, metadata_json, row_type, source_lane_id, source_provider, consumption_lane_id{extra_select}
            FROM {quote_ident(table)}
            WHERE "{pk}" = ? LIMIT 1
            """,
            (str(record["child_id"]),),
        ).fetchone()
    else:
        row = conn.execute(
            f"""
            SELECT content_hash, metadata_json, row_type, source_lane_id, source_provider, consumption_lane_id{extra_select}
            FROM {quote_ident(table)}
            WHERE source_record_id = ? AND row_type = ?
            ORDER BY updated_at DESC
            LIMIT 1
            """,
            (record["source_record_id"], record["row_type"]),
        ).fetchone()
    return bool(
        row
        and str(row["content_hash"] or "") == str(record.get("content_hash") or "")
        and str(row["row_type"] or "") == str(record.get("row_type") or "")
        and str(row["source_lane_id"] or "") == str(record.get("source_lane_id") or "")
        and str(row["source_provider"] or "") == str(record.get("source_provider") or "")
        and str(row["consumption_lane_id"] or "") == str(record.get("consumption_lane_id") or "")
        and metadata_has_mother(row["metadata_json"], registry_id)
        and child_extra_unchanged(row, record, extra_cols)
    )


def load_child_existing_lookup(
    conn: Any,
    table: str,
    extra_cols: list[str],
) -> tuple[dict[tuple[str, str], dict[str, Any]], dict[str, dict[str, Any]]]:
    pk = CHILD_TABLE_ID_COLUMNS[table]
    extra_select = "".join(f', "{column}"' for column in extra_cols)
    by_source: dict[tuple[str, str], dict[str, Any]] = {}
    by_child_id: dict[str, dict[str, Any]] = {}
    rows = conn.execute(
        f"""
        SELECT "{pk}" AS child_id, source_record_id, content_hash, metadata_json,
               row_type, source_lane_id, source_provider, consumption_lane_id{extra_select}
        FROM {quote_ident(table)}
        ORDER BY updated_at DESC
        """
    ).fetchall()
    for existing in rows:
        row = dict(existing)
        child_id = str(row.get("child_id") or "")
        if child_id and child_id not in by_child_id:
            by_child_id[child_id] = row
        key = (str(row.get("source_record_id") or ""), str(row.get("row_type") or ""))
        if key[0] and key[1] and key not in by_source:
            by_source[key] = row
    return by_source, by_child_id


def child_unchanged_cached(
    record: Mapping[str, Any],
    *,
    table: str,
    extra_cols: list[str],
    existing_by_source: Mapping[tuple[str, str], Mapping[str, Any]],
    existing_by_child_id: Mapping[str, Mapping[str, Any]],
) -> bool:
    if record.get("child_id"):
        row = existing_by_child_id.get(str(record["child_id"]))
    else:
        row = existing_by_source.get((str(record.get("source_record_id") or ""), str(record.get("row_type") or "")))
    registry_id = stable_registry_id("row_type", table, str(record.get("row_type") or DEFAULT_ROW_TYPE[table]))
    return bool(
        row
        and str(row["content_hash"] or "") == str(record.get("content_hash") or "")
        and str(row["row_type"] or "") == str(record.get("row_type") or "")
        and str(row["source_lane_id"] or "") == str(record.get("source_lane_id") or "")
        and str(row["source_provider"] or "") == str(record.get("source_provider") or "")
        and str(row["consumption_lane_id"] or "") == str(record.get("consumption_lane_id") or "")
        and metadata_has_mother(row["metadata_json"], registry_id)
        and child_extra_unchanged(row, record, extra_cols)
    )


def resolve_child_id_cached(
    record: Mapping[str, Any],
    palimpsest_id: str,
    *,
    table: str,
    existing_by_source: Mapping[tuple[str, str], Mapping[str, Any]],
) -> str:
    if record.get("child_id"):
        return str(record["child_id"])
    row = existing_by_source.get((str(record.get("source_record_id") or ""), str(record.get("row_type") or "")))
    if row and row.get("child_id"):
        return str(row["child_id"])
    return child_id_for(table, palimpsest_id, record["row_type"], record["source_record_id"])


def prune_stale_x_generated_rows(conn: Any, records: list[dict[str, Any]]) -> int:
    valid = {
        str(record.get("source_record_id") or "")
        for record in records
        if str(record.get("row_type") or "") in X_PRUNABLE_ROW_TYPES
    }
    stale = []
    placeholders = ",".join("?" for _ in X_PRUNABLE_ROW_TYPES)
    for row in conn.execute(
        f"SELECT source_record_id, row_type FROM x WHERE row_type IN ({placeholders})",
        tuple(sorted(X_PRUNABLE_ROW_TYPES)),
    ):
        source_record_id = str(row["source_record_id"] or "")
        if source_record_id not in valid:
            stale.append((source_record_id, str(row["row_type"] or "")))
    # Audit-only for now. The sync manager must not silently delete generated
    # evidence rows as part of a normal lane sync; stale rows need an explicit
    # operator-approved cleanup task with backup/proof.
    return 0


def prune_stale_media_generated_rows(conn: Any, records: list[dict[str, Any]]) -> int:
    """Keep one media child row per media-index source id."""
    desired: dict[str, tuple[str, str, str]] = {}
    for record in records:
        source_record_id = str(record.get("source_record_id") or "").strip()
        if not source_record_id:
            continue
        desired[source_record_id] = (
            str(record.get("row_type") or DEFAULT_ROW_TYPE["media"]),
            str(record.get("source_lane_id") or "media_library"),
            str(record.get("source_provider") or "media_library"),
        )
    pruned = 0
    for source_record_id, expected in desired.items():
        rows = conn.execute(
            """
            SELECT media_id, row_type, source_lane_id, source_provider
            FROM media
            WHERE source_record_id = ?
            """,
            (source_record_id,),
        ).fetchall()
        for row in rows:
            actual = (
                str(row["row_type"] or ""),
                str(row["source_lane_id"] or ""),
                str(row["source_provider"] or ""),
            )
            if actual == expected:
                continue
            conn.execute("DELETE FROM media WHERE media_id = ?", (str(row["media_id"]),))
            pruned += 1
    return pruned


def upsert_parent(conn: Any, record: dict[str, Any], palimpsest_id: str) -> None:
    parent_metadata_json = record.get("parent_metadata_json") or record["metadata_json"]
    parent_content_hash = record.get("parent_content_hash") or record["content_hash"]
    R._insert_item_core(
        conn,
        {
            "item_id": palimpsest_id,
            "item_type": record["parent_kind"],
            "item_title": record["parent_title"],
            "item_summary": record["parent_summary"],
            "item_status": "active",
            "source_name": record["source_system"],
            "source_table": record["source_table"],
            "source_id": record["parent_source_record_id"],
            "source_path": record["source_path"],
            "happened_at": record["happened_at"],
            "captured_at": record["captured_at"],
            "privacy_level": record["privacy_level"],
            "node_id": R.node_id_value(),
            "content_hash": parent_content_hash,
            "metadata_json": parent_metadata_json,
        },
    )


def upsert_child(conn: Any, record: dict[str, Any], palimpsest_id: str, child_id: str) -> str:
    table = record["table"]
    pk = CHILD_TABLE_ID_COLUMNS[table]
    registry = ensure_row_type_registry(conn, table, str(record.get("row_type") or DEFAULT_ROW_TYPE[table]))
    record = dict(record)
    record["metadata_json"] = child_metadata_with_mother(record, palimpsest_id, child_id, registry)
    extra_cols = [column for column in child_extra_columns(table) if column in table_columns(conn, table)]
    extra_select = "".join(f', "{column}"' for column in extra_cols)
    existing = conn.execute(
        f"""
        SELECT content_hash, metadata_json, row_type, source_lane_id, source_provider, consumption_lane_id{extra_select}
        FROM {quote_ident(table)}
        WHERE "{pk}" = ? LIMIT 1
        """,
        (child_id,),
    ).fetchone()
    row = dict(record)
    row["palimpsest_id"] = palimpsest_id
    row[pk] = child_id
    if (
        existing
        and str(existing["content_hash"] or "") == str(row.get("content_hash") or "")
        and str(existing["row_type"] or "") == str(row.get("row_type") or "")
        and str(existing["source_lane_id"] or "") == str(row.get("source_lane_id") or "")
        and str(existing["source_provider"] or "") == str(row.get("source_provider") or "")
        and str(existing["consumption_lane_id"] or "") == str(row.get("consumption_lane_id") or "")
        and metadata_has_mother(existing["metadata_json"], str(registry["registry_id"]))
        and child_extra_unchanged(existing, row, extra_cols)
    ):
        return "skipped"
    cols = table_columns(conn, table)
    insert_cols = [pk]
    for column in (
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
        "row_type",
        "source_lane_id",
        "source_family",
        "source_provider",
        "source_artifact_id",
        "source_artifact_path",
        "source_artifact_sha256",
        "source_artifact_size_bytes",
        "source_artifact_mtime",
        "source_event_id",
        "event_at",
        "content_hash",
        "sync_status",
        "parse_status",
        "error_summary",
        "consumption_lane_id",
        "machine_accessible",
        "aichat_chat_id",
        "source_chat_id",
        "source_conversation_id",
        "source_session_id",
        "source_thread_id",
        "source_message_id",
        "source_parent_message_id",
        "source_turn_id",
        "source_row_number",
        "role",
        "model",
        "content_text",
        "content_json",
        "tool_name",
        "tool_provider",
        "input_tokens",
        "output_tokens",
        "reasoning_tokens",
        "cached_input_tokens",
        "cache_creation_input_tokens",
        "cache_read_input_tokens",
        "tool_tokens",
        "total_tokens",
        "estimated_cost_usd",
        "cost_source",
        "cost_confidence",
        "conversation_id",
        "room_id",
        "event_id",
        "sender",
        "message_type",
        "body_format",
        "media_count",
        "has_media",
        "transcription_status",
        "voice_note_status",
        "statement_id",
        "txn_key",
        "account_id",
        "source_kind",
        "extraction_tool",
        "finance_date",
        "amount_signed_paise",
        "balance_after_paise",
        "currency",
        "bank_ref",
        "description_text",
        "quality_state",
        "canonical_priority",
        "original_path",
        "stored_path",
        "media_type",
        "mime_type",
        "image_sha256",
        "image_width",
        "image_height",
        "original_size_bytes",
        "stored_size_bytes",
        "compressed",
        "service_name",
        "google_object_type",
        "native_object_id",
        "version_id",
        "credential_profile_id",
        "canonical_child_table",
        "canonical_child_id",
        "canonical_palimpsest_id",
        "permission_state",
        "takeout_export_id",
        "takeout_path",
        "gmail_message_id",
        "gmail_thread_id",
        "gmail_history_id",
        "internal_date_ms",
        "from_email",
        "to_email",
        "subject",
        "label_ids_json",
        "attachment_count",
        "size_estimate",
        "cleanup_state",
    ):
        if column in cols and column in row and column not in insert_cols:
            insert_cols.append(column)
    values = {column: row.get(column, "") for column in insert_cols}
    placeholders = ",".join(":" + column for column in insert_cols)
    col_sql = ",".join(f'"{column}"' for column in insert_cols)
    update_cols = [column for column in insert_cols if column != pk]
    updates = ", ".join(f'"{column}"=excluded."{column}"' for column in update_cols)
    conn.execute(
        f"""
        INSERT INTO {quote_ident(table)}({col_sql})
        VALUES({placeholders})
        ON CONFLICT("{pk}") DO UPDATE SET {updates}, updated_at=CURRENT_TIMESTAMP
        """,
        values,
    )
    return "updated" if existing else "inserted"


def sync_table(table: str, *, dry_run: bool = False) -> dict[str, Any]:
    if table not in CHILD_TABLES:
        raise ValueError(f"unknown child table: {table}")
    records = ADAPTERS[table]()
    lock_info: dict[str, Any] | None = None
    with db_connect() as conn:
        missing_cols = sorted(set(REQUIRED_CHILD_COLUMNS) - table_columns(conn, table))
        if missing_cols:
            raise SyncBlocked(f"{table} missing required typed columns: {', '.join(missing_cols)}")
        ensure_child_sync_lookup_index(conn, table)
        extra_cols = [column for column in child_extra_columns(table) if column in table_columns(conn, table)]
        existing_by_source, existing_by_child_id = load_child_existing_lookup(conn, table, extra_cols)
        before = db_count(conn, table)
        inserted = 0
        updated = 0
        skipped = 0
        pruned = 0
        errors: list[str] = []
        if not dry_run:
            with db_finalization_lock(conn, action="sync_table", table=table) as lock_info:
                ensure_all_row_type_registries(conn, table)
                source_lane_providers: dict[str, str] = {}
                consumption_lanes: set[str] = set()
                for record in records:
                    source_lane = str(record.get("source_lane_id") or DEFAULT_SOURCE_LANE[table])
                    if source_lane and source_lane not in source_lane_providers:
                        source_lane_providers[source_lane] = str(record.get("source_provider") or record.get("source_system") or "")
                    consumption_lane = str(record.get("consumption_lane_id") or DEFAULT_CONSUMPTION_LANE[table])
                    if consumption_lane:
                        consumption_lanes.add(consumption_lane)
                for lane_id, provider in source_lane_providers.items():
                    ensure_lane_registry(
                        conn,
                        table,
                        lane_level="source_lane",
                        lane_id=lane_id,
                        provider=provider,
                    )
                for lane_id in consumption_lanes:
                    ensure_lane_registry(
                        conn,
                        table,
                        lane_level="consumption_lane",
                        lane_id=lane_id,
                    )
                for record in records:
                    try:
                        if child_unchanged_cached(
                            record,
                            table=table,
                            extra_cols=extra_cols,
                            existing_by_source=existing_by_source,
                            existing_by_child_id=existing_by_child_id,
                        ):
                            skipped += 1
                            continue
                        palimpsest_id = existing_parent_id(conn, record) or fallback_parent_id(record)
                        upsert_parent(conn, record, palimpsest_id)
                        child_id = resolve_child_id_cached(
                            record,
                            palimpsest_id,
                            table=table,
                            existing_by_source=existing_by_source,
                        )
                        outcome = upsert_child(conn, record, palimpsest_id, child_id)
                        if outcome == "inserted":
                            inserted += 1
                        elif outcome == "updated":
                            updated += 1
                        else:
                            skipped += 1
                    except SyncBlocked:
                        raise
                    except Exception as exc:  # noqa: BLE001
                        errors.append(f"{record.get('source_record_id', '')}: {exc}"[:500])
                        logger.error("sync_table(%s) failed on source_record_id=%s", table, record.get("source_record_id", ""), exc_info=True)
                if table == "x" and not errors:
                    pruned = prune_stale_x_generated_rows(conn, records)
                elif table == "media" and not errors:
                    pruned = prune_stale_media_generated_rows(conn, records)
                try:
                    conn.commit()
                except Exception:
                    pass
        else:
            skipped = len(records)
        after = db_count(conn, table)
        proof = proof_for_table(conn, table)
    status_value = "blocked_no_source_rows" if not records else "ok"
    if errors:
        status_value = "ok_with_errors"
    result = {
        "table": table,
        "source_lanes": sorted({str(row.get("source_lane_id") or "") for row in records if row.get("source_lane_id")}),
        "source_rows_seen": len(records),
        "db_rows_before": before,
        "db_rows_after": after,
        "inserted": inserted,
        "updated": updated,
        "skipped": skipped,
        "pruned": pruned,
        "errors": errors[:20],
        "status": status_value,
        "proof": proof,
    }
    emit_sync_completion(table, result, dry_run=dry_run, lock=lock_info)
    if not dry_run and (inserted or updated or pruned):
        touch_read_model_mutation_marker("sync_table", table=table)
        result["search_text_backfill"] = refresh_father_search_text(table)
    return result


def refresh_father_search_text(table: str) -> dict[str, Any]:
    """Keep palimpsest.search_text compressed from real child content on every
    sync, not just when someone remembers to run the standalone backfill CLI.
    Found live 2026-07-05: father_search_compression regressed for finances and
    communications purely because new rows landed after the last manual run of
    suite_father_search_backfill.py -- this makes that a write-time invariant."""
    try:
        from backend.tools import suite_father_search_backfill as backfill
    except Exception as exc:  # noqa: BLE001 - never let a reporting refresh break a sync
        return {"status": "skipped", "reason": str(exc)}
    if table not in backfill.TABLE_BACKFILLS:
        return {"status": "not_applicable"}
    try:
        return {"status": "ok", **backfill.run_one(table)}
    except Exception as exc:  # noqa: BLE001
        return {"status": "failed", "reason": str(exc)}


def sync_all(*, dry_run: bool = False) -> dict[str, Any]:
    results = {}
    for table in CHILD_TABLES:
        try:
            results[table] = sync_table(table, dry_run=dry_run)
        except SyncBlocked as exc:
            results[table] = {"table": table, "status": "blocked", "blocker": str(exc), "errors": []}
        except Exception as exc:  # noqa: BLE001
            results[table] = {"table": table, "status": "error", "error_summary": str(exc)[:500], "errors": [str(exc)[:500]]}
    status_value = "ok_with_errors" if any(item.get("status") in {"blocked", "error", "ok_with_errors"} for item in results.values()) else "ok"
    return {"status": status_value, "dry_run": dry_run, "generated_at": utc_now(), "tables": results}


def _pg_json_text_expr(column: str, key: str) -> str:
    return f"(NULLIF({column},'')::jsonb ->> '{key}')"


def backfill_mother_metadata(table: str | None = None) -> dict[str, Any]:
    tables = [table] if table else list(CHILD_TABLES)
    lock_info: dict[str, Any] | None = None
    with db_connect() as conn:
        with db_finalization_lock(conn, action="backfill_mother_metadata", table=table or "all") as lock_info:
            ensure_result = ensure_all_row_type_registries(conn, table)
            results: dict[str, Any] = {}
            for child_table in tables:
                if child_table not in CHILD_TABLES:
                    raise ValueError(f"unknown child table: {child_table}")
                pk = CHILD_TABLE_ID_COLUMNS[child_table]
                default_row_type = DEFAULT_ROW_TYPE[child_table]
                if suite_db.is_postgres():
                    updated = conn.execute(
                        f"""
                        UPDATE {quote_ident(child_table)} c
                        SET metadata_json = (
                                COALESCE(NULLIF(c.metadata_json,'')::jsonb, '{{}}'::jsonb)
                                || jsonb_build_object(
                                    'row_type_registry_id', r.registry_id,
                                    'mother_row_type_registry_id', r.registry_id,
                                    'mother_registry', jsonb_build_object(
                                        'registry_id', r.registry_id,
                                        'registry_level', r.registry_level,
                                        'child_table', r.child_table,
                                        'row_type', r.row_type
                                    ),
                                    'parent_palimpsest_id', c.palimpsest_id,
                                    'source_fact_id', COALESCE(NULLIF(c.source_event_id,''), NULLIF(c.source_record_id,''), c."{pk}")
                                )
                            )::text,
                            updated_at = CURRENT_TIMESTAMP
                        FROM suite_data_registry r
                        WHERE r.registry_level='row_type'
                          AND r.child_table=?
                          AND r.row_type=COALESCE(NULLIF(c.row_type,''), ?)
                          AND (
                            COALESCE(NULLIF({ _pg_json_text_expr('c.metadata_json', 'row_type_registry_id') },''),'') <> r.registry_id
                            OR COALESCE(NULLIF({ _pg_json_text_expr('c.metadata_json', 'mother_row_type_registry_id') },''),'') <> r.registry_id
                            OR COALESCE(NULLIF((NULLIF(c.metadata_json,'')::jsonb -> 'mother_registry' ->> 'registry_id'),''),'') <> r.registry_id
                            OR COALESCE(NULLIF((NULLIF(c.metadata_json,'')::jsonb -> 'mother_registry' ->> 'registry_level'),''),'') <> 'row_type'
                            OR COALESCE(NULLIF((NULLIF(c.metadata_json,'')::jsonb -> 'mother_registry' ->> 'child_table'),''),'') <> r.child_table
                            OR COALESCE(NULLIF((NULLIF(c.metadata_json,'')::jsonb -> 'mother_registry' ->> 'row_type'),''),'') <> r.row_type
                            OR COALESCE(NULLIF({ _pg_json_text_expr('c.metadata_json', 'parent_palimpsest_id') },''),'') <> c.palimpsest_id
                            OR COALESCE(NULLIF({ _pg_json_text_expr('c.metadata_json', 'source_fact_id') },''),'') = ''
                          )
                        """,
                        (child_table, default_row_type),
                    ).rowcount
                    results[child_table] = {"updated": int(updated if updated is not None and updated >= 0 else 0)}
                    continue

                rows = conn.execute(
                    f"""
                    SELECT "{pk}" AS child_id, palimpsest_id, row_type, source_record_id, source_event_id, metadata_json
                    FROM {quote_ident(child_table)}
                    """
                ).fetchall()
                updated = 0
                for row in rows:
                    row_type = str(row["row_type"] or default_row_type)
                    registry = ensure_row_type_registry(conn, child_table, row_type)
                    record = {
                        "metadata_json": row["metadata_json"],
                        "source_event_id": row["source_event_id"],
                        "source_record_id": row["source_record_id"],
                    }
                    metadata_json = child_metadata_with_mother(record, str(row["palimpsest_id"]), str(row["child_id"]), registry)
                    if metadata_json != str(row["metadata_json"] or "{}"):
                        conn.execute(
                            f"UPDATE {quote_ident(child_table)} SET metadata_json=?, updated_at=CURRENT_TIMESTAMP WHERE \"{pk}\"=?",
                            (metadata_json, row["child_id"]),
                        )
                        updated += 1
                results[child_table] = {"updated": updated}
            try:
                conn.commit()
            except Exception:
                pass
    verification = verify_mother_metadata(table=table)
    result = {
        "status": "ok" if verification["status"] == "ok" else "ok_with_errors",
        "generated_at": utc_now(),
        "registry": ensure_result,
        "tables": results,
        "verification": verification,
    }
    emit_sync_event(
        "sync.backfill_mother.completed",
        table=table or "all",
        status=result["status"],
        lock=lock_info or {},
        verification_status=verification.get("status"),
    )
    return result


def verify_mother_metadata(table: str | None = None) -> dict[str, Any]:
    tables = [table] if table else list(CHILD_TABLES)
    with db_connect() as conn:
        results: dict[str, Any] = {}
        for child_table in tables:
            if child_table not in CHILD_TABLES:
                raise ValueError(f"unknown child table: {child_table}")
            qtable = quote_ident(child_table)
            if suite_db.is_postgres():
                total = int(conn.execute(f"SELECT COUNT(*) AS n FROM {qtable}").fetchone()["n"] or 0)
                missing_metadata = int(
                    conn.execute(
                        f"""
                        SELECT COUNT(*) AS n
                        FROM {qtable}
                        WHERE COALESCE(NULLIF({ _pg_json_text_expr('metadata_json', 'row_type_registry_id') },''),'')=''
                           OR COALESCE(NULLIF({ _pg_json_text_expr('metadata_json', 'mother_row_type_registry_id') },''),'')=''
                           OR COALESCE(NULLIF((NULLIF(metadata_json,'')::jsonb -> 'mother_registry' ->> 'registry_id'),''),'')=''
                           OR COALESCE(NULLIF((NULLIF(metadata_json,'')::jsonb -> 'mother_registry' ->> 'registry_level'),''),'')=''
                           OR COALESCE(NULLIF((NULLIF(metadata_json,'')::jsonb -> 'mother_registry' ->> 'child_table'),''),'')=''
                           OR COALESCE(NULLIF((NULLIF(metadata_json,'')::jsonb -> 'mother_registry' ->> 'row_type'),''),'')=''
                           OR COALESCE(NULLIF({ _pg_json_text_expr('metadata_json', 'parent_palimpsest_id') },''),'')=''
                           OR COALESCE(NULLIF({ _pg_json_text_expr('metadata_json', 'source_fact_id') },''),'')=''
                        """
                    ).fetchone()["n"]
                    or 0
                )
                missing_registry = int(
                    conn.execute(
                        f"""
                        SELECT COUNT(*) AS n
                        FROM {qtable} c
                        LEFT JOIN suite_data_registry r
                          ON r.registry_id = { _pg_json_text_expr('c.metadata_json', 'row_type_registry_id') }
                         AND r.registry_level='row_type'
                        WHERE r.registry_id IS NULL
                        """
                    ).fetchone()["n"]
                    or 0
                )
                row_types_missing_mother = [
                    dict(row)
                    for row in conn.execute(
                        f"""
                        SELECT c.row_type, COUNT(*) AS rows
                        FROM {qtable} c
                        LEFT JOIN suite_data_registry r
                          ON r.registry_level='row_type'
                         AND r.child_table=?
                         AND r.row_type=COALESCE(NULLIF(c.row_type,''), ?)
                        WHERE r.registry_id IS NULL
                        GROUP BY c.row_type
                        ORDER BY rows DESC, c.row_type
                        """,
                        (child_table, DEFAULT_ROW_TYPE[child_table]),
                    ).fetchall()
                ]
            else:
                rows = conn.execute(f"SELECT row_type, metadata_json FROM {qtable}").fetchall()
                total = len(rows)
                missing_metadata = sum(0 if metadata_has_mother(row["metadata_json"]) else 1 for row in rows)
                missing_registry = 0
                row_types_missing_mother = []
            results[child_table] = {
                "rows": total,
                "missing_mother_metadata": missing_metadata,
                "missing_registry_rows": missing_registry,
                "row_types_missing_registry": row_types_missing_mother,
            }
    bad = [
        table_name
        for table_name, item in results.items()
        if item["missing_mother_metadata"] or item["missing_registry_rows"] or item["row_types_missing_registry"]
    ]
    return {
        "status": "ok" if not bad else "failed",
        "generated_at": utc_now(),
        "tables_checked": len(results),
        "bad_tables": bad,
        "tables": results,
    }


def price_float(value: Any) -> float:
    try:
        return max(0.0, float(value or 0))
    except (TypeError, ValueError):
        return 0.0


def openrouter_api_key() -> str:
    token = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if token:
        return token
    try:
        payload = json.loads(R.OPENROUTER_SECRET_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return ""
    return str(payload.get("api_key") or "").strip() if isinstance(payload, Mapping) else ""


def fetch_openrouter_price_snapshot() -> dict[str, Any]:
    headers = {"User-Agent": "Suite-Palimpsest/1.0"}
    token = openrouter_api_key()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = Request(OPENROUTER_MODELS_URL, headers=headers)
    with urlopen(request, timeout=30) as response:
        payload = json.loads(response.read().decode("utf-8"))
    models = {}
    for item in payload.get("data", []) if isinstance(payload, Mapping) else []:
        if not isinstance(item, Mapping):
            continue
        model_id = str(item.get("id") or item.get("canonical_slug") or "").strip()
        pricing = item.get("pricing") if isinstance(item.get("pricing"), Mapping) else {}
        if model_id and pricing:
            models[model_id.lower()] = {
                "id": model_id,
                "canonical_slug": str(item.get("canonical_slug") or model_id),
                "name": str(item.get("name") or ""),
                "pricing": dict(pricing),
            }
    snapshot = {
        "schema": "openrouter-model-prices-v1",
        "generated_at": utc_now(),
        "source_url": OPENROUTER_MODELS_URL,
        "model_count": len(models),
        "models": models,
    }
    AICHAT_COST_SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
    AICHAT_COST_SNAPSHOT.write_text(json_text(snapshot) + "\n", encoding="utf-8")
    return snapshot


def load_openrouter_price_snapshot(*, fetch: bool = True) -> tuple[dict[str, Any], str]:
    if fetch:
        try:
            return fetch_openrouter_price_snapshot(), "fresh"
        except Exception as exc:  # noqa: BLE001
            if not AICHAT_COST_SNAPSHOT.exists():
                raise SyncBlocked(f"OpenRouter price refresh failed and no local snapshot exists: {exc}") from exc
    try:
        return json.loads(AICHAT_COST_SNAPSHOT.read_text(encoding="utf-8")), "cached"
    except OSError as exc:
        raise SyncBlocked(f"OpenRouter price snapshot unavailable: {exc}") from exc


def openrouter_price_for_model(models: Mapping[str, Any], model: Any) -> tuple[str, Mapping[str, Any] | None]:
    raw = str(model or "").split(",")[0].strip().lower()
    if not raw:
        return "", None
    raw = raw.replace("models/", "").strip()
    if raw in models and isinstance(models[raw], Mapping):
        item = models[raw]
        pricing = item.get("pricing") if isinstance(item.get("pricing"), Mapping) else {}
        return str(item.get("id") or raw), pricing
    if "/" not in raw:
        suffix = f"/{raw}"
        matches = [key for key in models if key.endswith(suffix)]
        if matches:
            key = sorted(matches, key=len)[0]
            item = models[key]
            pricing = item.get("pricing") if isinstance(item.get("pricing"), Mapping) else {}
            return str(item.get("id") or key), pricing
    return raw, None


def estimate_openrouter_cost(row: Mapping[str, Any], pricing: Mapping[str, Any]) -> float:
    prompt = price_float(pricing.get("prompt"))
    completion = price_float(pricing.get("completion"))
    if not prompt and not completion:
        raise ValueError("missing positive prompt/completion price")
    cache_read_price = price_float(pricing.get("input_cache_read")) or prompt
    cache_write_price = price_float(pricing.get("input_cache_write")) or prompt
    reasoning_price = price_float(pricing.get("internal_reasoning")) or completion
    input_tokens = int(row.get("input_tokens") or 0)
    output_tokens = int(row.get("output_tokens") or 0)
    reasoning_tokens = int(row.get("reasoning_tokens") or 0)
    cache_read_tokens = int(row.get("cached_input_tokens") or 0) + int(row.get("cache_read_input_tokens") or 0)
    cache_write_tokens = int(row.get("cache_creation_input_tokens") or 0)
    billable_input = max(0, input_tokens - cache_read_tokens - cache_write_tokens)
    return (
        billable_input * prompt
        + output_tokens * completion
        + reasoning_tokens * reasoning_price
        + cache_read_tokens * cache_read_price
        + cache_write_tokens * cache_write_price
    )


def refresh_aichat_costs(*, fetch: bool = True) -> dict[str, Any]:
    snapshot, snapshot_state = load_openrouter_price_snapshot(fetch=fetch)
    models = snapshot.get("models") if isinstance(snapshot.get("models"), Mapping) else {}
    source_stamp = str(snapshot.get("generated_at") or "")
    lock_info: dict[str, Any] | None = None
    with db_connect() as conn:
        cols = table_columns(conn, "aichats")
        required = {"aichat_id", "row_type", "model", "total_tokens", "estimated_cost_usd", "cost_source", "cost_confidence"}
        missing = sorted(required - cols)
        if missing:
            raise SyncBlocked(f"aichats missing cost columns: {', '.join(missing)}")
        with db_finalization_lock(conn, action="refresh_aichat_costs", table="aichats") as lock_info:
            rows = [
                dict(row)
                for row in conn.execute(
                    """
                    SELECT aichat_id, model, input_tokens, output_tokens, reasoning_tokens,
                           cached_input_tokens, cache_creation_input_tokens, cache_read_input_tokens,
                           tool_tokens, total_tokens
                    FROM aichats
                    WHERE row_type='model_usage' AND COALESCE(total_tokens, 0) > 0
                    """
                ).fetchall()
            ]
            priced = missing_model = missing_price = 0
            total_cost = 0.0
            for row in rows:
                row_id = str(row.get("aichat_id") or "")
                model = str(row.get("model") or "").strip()
                if not row_id:
                    continue
                if not model:
                    missing_model += 1
                    conn.execute(
                        "UPDATE aichats SET estimated_cost_usd='', cost_source=?, cost_confidence='missing_model', updated_at=CURRENT_TIMESTAMP WHERE aichat_id=?",
                        (f"openrouter_models:{source_stamp}", row_id),
                    )
                    continue
                model_id, pricing = openrouter_price_for_model(models, model)
                if not pricing:
                    missing_price += 1
                    conn.execute(
                        "UPDATE aichats SET estimated_cost_usd='', cost_source=?, cost_confidence='missing_openrouter_price', updated_at=CURRENT_TIMESTAMP WHERE aichat_id=?",
                        (f"openrouter_models:{source_stamp}:{model_id}", row_id),
                    )
                    continue
                try:
                    cost = estimate_openrouter_cost(row, pricing)
                except ValueError:
                    missing_price += 1
                    conn.execute(
                        "UPDATE aichats SET estimated_cost_usd='', cost_source=?, cost_confidence='missing_openrouter_price', updated_at=CURRENT_TIMESTAMP WHERE aichat_id=?",
                        (f"openrouter_models:{source_stamp}:{model_id}", row_id),
                    )
                    continue
                total_cost += cost
                priced += 1
                conn.execute(
                    "UPDATE aichats SET estimated_cost_usd=?, cost_source=?, cost_confidence='openrouter_catalog_estimate', updated_at=CURRENT_TIMESTAMP WHERE aichat_id=?",
                    (f"{cost:.10f}".rstrip("0").rstrip(".") or "0", f"openrouter_models:{source_stamp}:{model_id}", row_id),
                )
            try:
                conn.commit()
            except Exception:
                pass
    result = {
        "status": "ok",
        "source": OPENROUTER_MODELS_URL,
        "snapshot": snapshot_state,
        "snapshot_path": str(AICHAT_COST_SNAPSHOT.relative_to(ROOT)),
        "snapshot_generated_at": source_stamp,
        "model_count": int(snapshot.get("model_count") or len(models)),
        "rows_seen": len(rows),
        "rows_priced": priced,
        "missing_model": missing_model,
        "missing_price": missing_price,
        "estimated_cost_usd": round(total_cost, 6),
    }
    emit_sync_event(
        "sync.aichat_cost_refresh.completed",
        table="aichats",
        status=result["status"],
        rows_seen=result["rows_seen"],
        rows_priced=result["rows_priced"],
        lock=lock_info or {},
    )
    return result


def load_json(path: Path, default: Any) -> Any:
    return R.load_json(path, default)


def iter_jsonl(path: Path) -> Iterable[dict[str, Any]]:
    return R._iter_jsonl(path)


def adapter_aichats() -> list[dict[str, Any]]:
    payload = load_json(R.ASSISTANT_USAGE_LATEST, {})
    rows = payload.get("rows", []) if isinstance(payload, dict) else []
    if not rows:
        raise SyncBlocked("assistant usage v2 latest.json has no rows")
    projections = build_aichat_projection_map([row for row in rows if isinstance(row, dict)])
    out = []
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            continue
        provider = str(row.get("internal_source_type") or "")
        source = str(row.get("source") or "")
        lane = AI_PROVIDER_TO_LANE.get(provider) or AI_SOURCE_TO_LANE.get(source) or "ai_chat_ingest"
        record_kind = str(row.get("record_kind") or "")
        if record_kind == "message":
            row_type = "message"
        elif record_kind == "token_receipt":
            row_type = "token_receipt"
        elif record_kind in {"tool_call", "tool", "function"}:
            row_type = "tool_call"
        elif record_kind == "model_usage":
            row_type = "model_usage"
        else:
            row_type = "chat"
        thread_key = str(row.get("thread_key") or row.get("source_record_id") or row.get("event_id") or f"row:{index}")
        projection = projections.get(thread_key) or {}
        event_id = str(row.get("event_id") or f"{thread_key}:{index}")
        event_at = str(row.get("event_at_utc") or "") or f"{row.get('event_date_local')}T00:00:00+00:00"
        source_record_id = str(row.get("source_record_id") or event_id)
        metadata = {
            "schema": "assistant_usage_v2",
            "event_id": event_id,
            "event_date_local": row.get("event_date_local", ""),
            "source": source,
            "internal_source_type": provider,
            "record_kind": record_kind,
            "token_source": row.get("token_source", ""),
            "model_source": row.get("model_source", ""),
            "thread_key": thread_key,
            "agent_kind": row.get("agent_kind", ""),
            "agent_nickname": row.get("agent_nickname", ""),
            "parent_thread_id": row.get("parent_thread_id", ""),
            "provider_total_reported": row.get("provider_total_reported", False),
            "message_count": int(row.get("message_count") or 0),
            "input_messages": int(row.get("input_messages") or 0),
            "output_messages": int(row.get("output_messages") or 0),
        }
        projection_metadata = projection.get("metadata") if isinstance(projection.get("metadata"), Mapping) else metadata
        chat_id = child_id_for("aichat_thread", thread_key)
        out.append(
            base_record(
                "aichats",
                source_record_id=source_record_id,
                parent_source_record_id=thread_key,
                parent_title=str(projection.get("title") or f"{source or lane} thread {thread_key[-8:]}"),
                parent_summary=str(projection.get("summary") or "Assistant usage v2 thread metadata"),
                title=f"{source or lane} {record_kind or row_type}",
                summary="assistant usage v2 metadata row",
                source_system="ai_chat",
                source_table="assistant_usage_v2",
                source_path=str(R.ASSISTANT_USAGE_LATEST.relative_to(ROOT)),
                event_at=event_at,
                captured_at=str(payload.get("generated_at") or ""),
                row_type=row_type,
                source_lane_id=lane,
                source_provider=provider or source,
                source_event_id=event_id,
                metadata=metadata,
                parent_metadata=projection_metadata,
                parent_content_hash=short_hash(projection_metadata),
                content_hash=short_hash({"event_id": event_id, "row": row}),
                child_extra={
                    "kind": f"{provider}:{record_kind}" if provider and record_kind else row_type,
                    "sync_status": "assistant_usage_v2_synced",
                    "aichat_chat_id": chat_id,
                    "source_chat_id": thread_key,
                    "source_thread_id": thread_key,
                    "source_session_id": thread_key,
                    "source_conversation_id": thread_key,
                    "source_message_id": source_record_id if row_type == "message" else "",
                    "source_event_id": event_id,
                    "source_row_number": index,
                    "role": str(row.get("role") or ""),
                    "model": str(row.get("model") or ""),
                    "content_text": "",
                    "content_json": json_text(metadata),
                    "input_tokens": int(row.get("input_tokens") or 0),
                    "output_tokens": int(row.get("output_tokens") or 0),
                    "reasoning_tokens": int(row.get("reasoning_tokens") or 0),
                    "cached_input_tokens": int(row.get("cached_input_tokens") or 0),
                    "cache_creation_input_tokens": int(row.get("cache_creation_input_tokens") or 0),
                    "cache_read_input_tokens": int(row.get("cache_read_input_tokens") or 0),
                    "tool_tokens": int(row.get("tool_tokens") or 0),
                    "total_tokens": int(row.get("provider_total_tokens") or 0),
                    "estimated_cost_usd": str(row.get("estimated_cost_usd") or row.get("cost_usd") or ""),
                    "cost_source": str(row.get("cost_source") or ""),
                    "cost_confidence": str(row.get("cost_confidence") or ""),
                },
            )
        )
    return out


def adapter_meetings() -> list[dict[str, Any]]:
    payload = load_json(R.MEETING_INDEX_PATH, {"meetings": []})
    rows = payload.get("meetings", []) if isinstance(payload, dict) else []
    out = []
    for record in rows:
        if not isinstance(record, dict):
            continue
        meeting_id = str(record.get("meeting_id") or "")
        if len(meeting_id) < 10:
            continue
        manifest_path = Path(str(record.get("manifest") or R.MEETING_EXTRACTOR_ROOT / "library" / meeting_id / "manifest.json"))
        manifest = load_json(manifest_path, {}) if manifest_path.exists() else {}
        counts = manifest.get("counts") or manifest.get("manifest_summary", {}).get("counts") or {} if isinstance(manifest, dict) else {}
        counts = _meeting_counts_from_artifacts(meeting_id, manifest, counts)
        transcript_chars = int(counts.get("transcript_chars") or 0)
        screenshots = int(counts.get("screenshots") or 0)
        frames = int(counts.get("frames_10s") or counts.get("frames") or 0)
        date_part = meeting_id[:10]
        summary = f"transcript {transcript_chars:,} chars · {screenshots} screenshots · {frames} frames"
        out.append(
            base_record(
                "meetings",
                source_record_id=meeting_id,
                title=R._clean_title(meeting_id[11:]) or meeting_id,
                summary=summary,
                source_system="meetings",
                source_table="meetings_index",
                source_path=str(manifest_path),
                event_at=f"{date_part}T00:00:00+00:00",
                captured_at=str(record.get("updated_at_utc") or f"{date_part}T00:00:00+00:00"),
                row_type="meeting",
                source_lane_id="meeting_bric",
                source_provider="meeting_bric",
                metadata={
                    "meeting_id": meeting_id,
                    "status": record.get("status", ""),
                    "manifest": str(manifest_path),
                    "counts": counts,
                },
                content_hash=short_hash({"meeting_id": meeting_id, "counts": counts, "status": record.get("status", "")}),
            )
        )
    return out


def _meeting_counts_from_artifacts(meeting_id: str, manifest: Mapping[str, Any], counts: Mapping[str, Any]) -> dict[str, int]:
    out = {
        "transcript_chars": int(counts.get("transcript_chars") or 0),
        "screenshots": int(counts.get("screenshots") or 0),
        "frames_10s": int(counts.get("frames_10s") or counts.get("frames") or 0),
    }
    artifacts = manifest.get("artifacts") if isinstance(manifest, Mapping) else {}
    if not isinstance(artifacts, Mapping):
        artifacts = {}
    base = R.MEETING_EXTRACTOR_ROOT / "library" / meeting_id

    def path_for(value: Any, fallback: Path) -> Path:
        raw = str(value or "")
        return Path(raw).expanduser() if raw else fallback

    if not out["transcript_chars"]:
        transcript_path = path_for(artifacts.get("speaker_transcript_text") or artifacts.get("transcript_text"), base / "transcripts_whisper" / f"{meeting_id}.audio.txt")
        try:
            out["transcript_chars"] = len(transcript_path.read_text(encoding="utf-8", errors="ignore"))
        except OSError:
            pass
    if not out["screenshots"]:
        index_path = path_for(artifacts.get("screenshots_index"), base / "screenshots_index_mlx.json")
        try:
            payload = json.loads(index_path.read_text(encoding="utf-8"))
            if isinstance(payload, list):
                out["screenshots"] = len(payload)
            elif isinstance(payload, Mapping):
                rows = payload.get("screenshots") or payload.get("items") or payload.get("rows") or []
                out["screenshots"] = len(rows) if isinstance(rows, list) else 0
        except (OSError, json.JSONDecodeError):
            pass
    if not out["frames_10s"]:
        frames_dir = path_for(artifacts.get("frames_10s"), base / "frames_10s")
        try:
            out["frames_10s"] = sum(1 for item in frames_dir.iterdir() if item.is_file())
        except OSError:
            pass
    return out


def x_json(value: Any, default: Any) -> Any:
    if not isinstance(value, str) or not value.strip():
        return default
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return default


def x_preview(text: str, limit: int = 180) -> str:
    lines = [line.strip() for line in str(text or "").splitlines() if line.strip()]
    keep = []
    for line in lines:
        low = line.lower()
        if low in {"you reposted", "quote", "show more", "reply", "repost", "like"}:
            continue
        if line.startswith("@") or line in {"-", "·"}:
            continue
        if re.fullmatch(r"(?:\d+(?:\.\d+)?[KMB]?|[0-9,]+)", line, flags=re.IGNORECASE):
            continue
        keep.append(line)
    compact = re.sub(r"\s+", " ", " ".join(keep or lines)).strip()
    return compact[:limit].rstrip() + ("..." if len(compact) > limit else "")


def _x_repo_url(owner: str, repo: str) -> str:
    owner = owner.strip().strip(X_URL_TRAILING_CHARS)
    repo = "".join(repo.split()).strip().strip(X_URL_TRAILING_CHARS)
    if repo.lower().endswith(".git") or ".gitcd" in repo.lower():
        repo = repo[: repo.lower().find(".git")]
    return f"https://github.com/{owner}/{repo}" if owner and repo and len(repo) > 1 else ""


def x_clean_url(value: Any) -> str:
    url = str(value or "").strip().rstrip(X_URL_TRAILING_CHARS)
    if not url:
        return ""
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    url = url.replace("https:// ", "https://").replace("http:// ", "http://").rstrip(X_URL_TRAILING_CHARS)
    parsed = urlparse(url)
    if not parsed.netloc or any(char in parsed.netloc for char in " )]}`"):
        return ""
    if parsed.netloc.lower() == "github.com":
        parts = [part for part in parsed.path.strip("/").split("/") if part]
        return _x_repo_url(parts[0], parts[1]) if len(parts) >= 2 else ""
    return url


def x_extract_urls(text: str) -> list[str]:
    raw_text = str(text or "")
    compact = re.sub(r"https://\s+", "https://", raw_text, flags=re.IGNORECASE)
    compact = re.sub(r"http://\s+", "http://", compact, flags=re.IGNORECASE)
    urls = X_URL_RE.findall(compact)
    loose = [
        match.group(0)
        for match in X_LOOSE_URL_RE.finditer(raw_text.replace("\n", " "))
        if "." in match.group(0)
    ]
    github_urls = []
    for match in X_GITHUB_DISPLAY_RE.finditer(raw_text):
        url = _x_repo_url(match.group(1), match.group(2))
        if url:
            github_urls.append(url)
    for match in X_GITHUB_CARD_RE.finditer(raw_text):
        url = _x_repo_url(match.group(1), match.group(2))
        if url:
            github_urls.append(url)
    out: list[str] = []
    for url in [*github_urls, *urls, *loose]:
        cleaned = x_clean_url(url)
        if not cleaned:
            continue
        if cleaned not in out:
            out.append(cleaned)
    return out


def x_domain(url: str) -> str:
    try:
        return urlparse(url).netloc.lower()
    except ValueError:
        return ""


def x_github_repos(urls: list[str]) -> list[dict[str, str]]:
    repos: list[dict[str, str]] = []
    seen: set[str] = set()
    for url in urls:
        url = x_clean_url(url)
        match = X_GITHUB_RE.search(url)
        if not match:
            continue
        owner, repo = match.group(1), match.group(2).rstrip(".")
        if len(repo) <= 1:
            continue
        key = x_repo_key(owner, repo)
        if key in seen:
            continue
        seen.add(key)
        item = {"owner": owner, "repo": repo, "repo_url": f"https://github.com/{owner}/{repo}"}
        repos.append(item)
    return repos


def x_raw_urls(raw: Mapping[str, Any]) -> list[str]:
    out: list[str] = []
    links = raw.get("links")
    if isinstance(links, list):
        for link in links:
            if not isinstance(link, Mapping):
                continue
            url = str(link.get("url") or "").strip()
            url = x_clean_url(url)
            if not url:
                continue
            parsed = urlparse(url)
            if parsed.netloc.lower() in {"x.com", "www.x.com", "twitter.com", "www.twitter.com"}:
                continue
            if url not in out:
                out.append(url)
    return out


def x_raw_images(raw: Mapping[str, Any]) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    images = raw.get("images")
    if isinstance(images, list):
        for image in images:
            if not isinstance(image, Mapping):
                continue
            src = str(image.get("src") or image.get("url") or image.get("thumbnail_url") or "").strip()
            if not src or src.startswith("data:") or "profile_images" in src:
                continue
            if src in seen:
                continue
            seen.add(src)
            item = {
                "src": src,
                "alt": str(image.get("alt") or ""),
                "width": str(image.get("width") or ""),
                "height": str(image.get("height") or ""),
            }
            out.append(item)
    return out


def x_raw_videos(raw: Mapping[str, Any]) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    videos = raw.get("videos")
    if isinstance(videos, list):
        for video in videos:
            if not isinstance(video, Mapping):
                continue
            src = str(video.get("src") or video.get("url") or "").strip()
            poster = str(video.get("poster") or video.get("thumbnail_url") or "").strip()
            identity = src or poster
            if not identity or identity in seen:
                continue
            seen.add(identity)
            item = {
                "src": src,
                "poster": poster,
                "aria_label": str(video.get("aria_label") or ""),
                "width": str(video.get("width") or ""),
                "height": str(video.get("height") or ""),
                "duration_seconds": str(video.get("duration_seconds") or video.get("duration") or ""),
            }
            out.append(item)
    return out


def x_unique_images(images: Iterable[dict[str, str]]) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for image in images:
        src = str((image or {}).get("src") or "").strip()
        if not src or src in seen:
            continue
        seen.add(src)
        out.append(image)
    return out


def x_unique_videos(videos: Iterable[dict[str, str]]) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for video in videos:
        src = str((video or {}).get("src") or "").strip()
        poster = str((video or {}).get("poster") or "").strip()
        identity = src or poster
        if not identity or identity in seen:
            continue
        seen.add(identity)
        out.append(video)
    return out


def x_is_x_url(url: str) -> bool:
    return x_domain(url) in {"x.com", "www.x.com", "twitter.com", "www.twitter.com", "mobile.twitter.com"}


def x_load_enrichment_snapshots() -> dict[str, Any]:
    try:
        payload = json.loads(X_LINK_SNAPSHOTS.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"github_repos": {}, "external_pages": {}}
    if not isinstance(payload, dict):
        return {"github_repos": {}, "external_pages": {}}
    payload.setdefault("github_repos", {})
    payload.setdefault("external_pages", {})
    return payload


def x_repo_key(owner: str, repo: str) -> str:
    return f"{owner.strip().lower()}/{repo.strip().lower()}"


class XPageSummaryParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.in_title = False
        self.title_parts: list[str] = []
        self.meta: dict[str, str] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() == "title":
            self.in_title = True
            return
        if tag.lower() != "meta":
            return
        attr = {str(key).lower(): str(value or "") for key, value in attrs}
        name = (attr.get("name") or attr.get("property") or "").lower()
        content = attr.get("content") or ""
        if name and content and name in {"description", "og:description", "twitter:description", "og:title"}:
            self.meta[name] = re.sub(r"\s+", " ", content).strip()[:500]

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "title":
            self.in_title = False

    def handle_data(self, data: str) -> None:
        if self.in_title:
            self.title_parts.append(data)

    def summary(self) -> dict[str, str]:
        title = re.sub(r"\s+", " ", " ".join(self.title_parts)).strip()[:240]
        return {
            "title": title or self.meta.get("og:title", ""),
            "description": self.meta.get("description") or self.meta.get("og:description") or self.meta.get("twitter:description") or "",
        }


def x_fetch_json(url: str, *, timeout: int = 8) -> tuple[int, dict[str, Any], dict[str, str]]:
    req = Request(url, headers={"User-Agent": "Suite-X-PreAnnotation/1.0", "Accept": "application/json"})
    with urlopen(req, timeout=timeout) as response:
        raw = response.read(256 * 1024)
        headers = {key.lower(): value for key, value in response.headers.items()}
        return int(getattr(response, "status", 0) or 0), json.loads(raw.decode("utf-8", errors="replace")), headers


def x_fetch_github_snapshot(repo: Mapping[str, str]) -> dict[str, Any]:
    owner = str(repo.get("owner") or "")
    name = str(repo.get("repo") or "")
    repo_url = str(repo.get("repo_url") or _x_repo_url(owner, name))
    started = time.perf_counter()
    snapshot: dict[str, Any] = {
        "schema": "suite_x_github_repo_snapshot_v1",
        "repo_url": repo_url,
        "owner": owner,
        "repo": name,
        "fetched_at": utc_now(),
        "fetch_ms": 0,
        "fetch_status": "pending",
    }
    try:
        status, payload, _headers = x_fetch_json(f"https://api.github.com/repos/{owner}/{name}")
        snapshot.update(
            {
                "fetch_status": "ok" if 200 <= status < 300 else f"http_{status}",
                "http_status": status,
                "full_name": str(payload.get("full_name") or ""),
                "description": str(payload.get("description") or "")[:500],
                "html_url": str(payload.get("html_url") or repo_url),
                "homepage": str(payload.get("homepage") or ""),
                "default_branch": str(payload.get("default_branch") or ""),
                "language": str(payload.get("language") or ""),
                "stargazers_count": int(payload.get("stargazers_count") or 0),
                "forks_count": int(payload.get("forks_count") or 0),
                "open_issues_count": int(payload.get("open_issues_count") or 0),
                "pushed_at": str(payload.get("pushed_at") or ""),
                "updated_at": str(payload.get("updated_at") or ""),
                "license": (payload.get("license") or {}).get("spdx_id", "") if isinstance(payload.get("license"), Mapping) else "",
                "topics": [str(item)[:80] for item in payload.get("topics", [])[:20]] if isinstance(payload.get("topics"), list) else [],
            }
        )
    except Exception as exc:  # noqa: BLE001
        snapshot.update({"fetch_status": "error", "error_summary": str(exc)[:240]})
    snapshot["fetch_ms"] = round((time.perf_counter() - started) * 1000, 2)
    return snapshot


def x_fetch_page_snapshot(url: str) -> dict[str, Any]:
    started = time.perf_counter()
    snapshot: dict[str, Any] = {
        "schema": "suite_x_external_page_snapshot_v1",
        "url": url,
        "domain": x_domain(url),
        "fetched_at": utc_now(),
        "fetch_ms": 0,
        "fetch_status": "pending",
    }
    try:
        req = Request(url, headers={"User-Agent": "Suite-X-PreAnnotation/1.0", "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"})
        with urlopen(req, timeout=8) as response:
            content = response.read(192 * 1024)
            headers = {key.lower(): value for key, value in response.headers.items()}
            status = int(getattr(response, "status", 0) or 0)
            final_url = str(response.geturl() or url)
        content_type = headers.get("content-type", "")
        snapshot.update(
            {
                "fetch_status": "ok" if 200 <= status < 400 else f"http_{status}",
                "http_status": status,
                "final_url": final_url,
                "content_type": content_type[:160],
                "content_length_header": headers.get("content-length", ""),
            }
        )
        if "html" in content_type.lower() or content.lstrip().startswith((b"<!DOCTYPE", b"<html", b"<HTML")):
            parser = XPageSummaryParser()
            parser.feed(content.decode("utf-8", errors="replace"))
            snapshot.update(parser.summary())
    except Exception as exc:  # noqa: BLE001
        snapshot.update({"fetch_status": "error", "error_summary": str(exc)[:240]})
    snapshot["fetch_ms"] = round((time.perf_counter() - started) * 1000, 2)
    return snapshot


def x_fetch_link_snapshots(candidates: list[dict[str, Any]] | None = None, *, max_workers: int = 8) -> dict[str, Any]:
    candidates = candidates or x_build_enrichment_candidates(write=False)["candidates"]
    repos: dict[str, dict[str, str]] = {}
    pages: dict[str, str] = {}
    for item in candidates:
        for repo in item.get("github_repos", []) if isinstance(item.get("github_repos"), list) else []:
            if isinstance(repo, Mapping):
                key = x_repo_key(str(repo.get("owner") or ""), str(repo.get("repo") or ""))
                if key.strip("/"):
                    repos[key] = {"owner": str(repo.get("owner") or ""), "repo": str(repo.get("repo") or ""), "repo_url": str(repo.get("repo_url") or "")}
        for url in item.get("external_links", []) if isinstance(item.get("external_links"), list) else []:
            url = x_clean_url(url)
            if url and not x_is_x_url(url) and not X_GITHUB_RE.search(url):
                pages[url] = url

    existing = x_load_enrichment_snapshots()
    github_out = dict(existing.get("github_repos", {}) if isinstance(existing.get("github_repos"), Mapping) else {})
    page_out = dict(existing.get("external_pages", {}) if isinstance(existing.get("external_pages"), Mapping) else {})
    repo_jobs = [repo for key, repo in repos.items() if key not in github_out or github_out[key].get("fetch_status") in {"pending", "error"}]
    page_jobs = [url for url in pages if url not in page_out or page_out[url].get("fetch_status") in {"pending", "error"}]

    with ThreadPoolExecutor(max_workers=max(1, min(max_workers, 12))) as executor:
        future_to_key = {executor.submit(x_fetch_github_snapshot, repo): ("repo", x_repo_key(repo["owner"], repo["repo"])) for repo in repo_jobs}
        future_to_key.update({executor.submit(x_fetch_page_snapshot, url): ("page", url) for url in page_jobs})
        for future in as_completed(future_to_key):
            kind, key = future_to_key[future]
            try:
                result = future.result()
            except Exception as exc:  # noqa: BLE001
                result = {"fetch_status": "error", "error_summary": str(exc)[:240], "fetched_at": utc_now()}
            if kind == "repo":
                github_out[key] = result
            else:
                page_out[key] = result

    payload = {
        "schema": "suite_x_pre_annotation_link_snapshots_v1",
        "generated_at": utc_now(),
        "github_repo_count": len(github_out),
        "external_page_count": len(page_out),
        "github_repos": github_out,
        "external_pages": page_out,
    }
    X_ENRICHMENT_DIR.mkdir(parents=True, exist_ok=True)
    X_LINK_SNAPSHOTS.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return payload


X_PBS_MEDIA_HOSTS = {"pbs.twimg.com"}
X_PBS_SIZE_SUFFIX_RE = re.compile(r":(thumb|small|medium|large|orig|900x900|4096x4096)$")


def x_best_quality_url(url: str) -> str:
    """X serves timeline thumbnails (name=small/900x900); the original file is one param away."""
    try:
        parsed = urlparse(url)
    except ValueError:
        return url
    if parsed.hostname not in X_PBS_MEDIA_HOSTS or not parsed.path.startswith(("/media/", "/ext_tw_video_thumb/", "/tweet_video_thumb/", "/amplify_video_thumb/", "/card_img/")):
        return url
    path = X_PBS_SIZE_SUFFIX_RE.sub("", parsed.path)
    query = dict(parse_qsl(parsed.query))
    if not query.get("format"):
        suffix = Path(path).suffix.lstrip(".").lower()
        if suffix in {"jpg", "jpeg", "png", "webp"}:
            query["format"] = "png" if suffix == "png" else suffix
    query["name"] = "orig"
    return urlunparse(parsed._replace(path=path, query=urlencode(query)))


_X_LITE_MEDIA_INDEX: dict[str, str] | None = None


def _x_lite_media_file(url: str) -> Path | None:
    """Reuse files already fetched by the 2026-07-04 lite recapture downloader.

    agent-ops/onetime/x_media_download.py stores orig-quality files as
    <status>.imageN/.videoN/.qimageN/.qvideoN and records url->file in
    media-files-index.jsonl. Matching by URL means the sync never re-downloads
    bytes the lite pass already brought home.
    """
    global _X_LITE_MEDIA_INDEX
    if _X_LITE_MEDIA_INDEX is None:
        _X_LITE_MEDIA_INDEX = {}
        index_path = X_MEDIA_ROOT / "media-files-index.jsonl"
        if index_path.exists():
            for line in index_path.read_text(encoding="utf-8").splitlines():
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                url_key = str(row.get("url") or "")
                name = str(row.get("file") or "")
                if url_key and name:
                    _X_LITE_MEDIA_INDEX[url_key] = name
    name = _X_LITE_MEDIA_INDEX.get(url)
    if not name:
        return None
    path = X_MEDIA_ROOT / name
    return path if path.exists() else None


def x_download_image_refs(status_id: str, images: list[dict[str, str]], *, force_refresh: bool = False, max_images: int = 4) -> list[dict[str, Any]]:
    refs: list[dict[str, Any]] = []
    X_MEDIA_ROOT.mkdir(parents=True, exist_ok=True)
    allow_network_download = force_refresh or os.environ.get(X_SYNC_DOWNLOAD_MISSING_MEDIA_ENV) == "1"
    for image in images[:max_images]:
        url = image.get("src", "")
        if not url.startswith(("http://", "https://")):
            continue
        lite = _x_lite_media_file(url) or _x_lite_media_file(x_best_quality_url(url))
        if lite is not None:
            refs.append(
                {
                    "kind": "image",
                    "path": str(lite),
                    "source_url": url,
                    "fetch_url": url,
                    "quality": "orig",
                    "exists": True,
                    "size_bytes": lite.stat().st_size,
                    "alt": image.get("alt", ""),
                    "width": image.get("width", ""),
                    "height": image.get("height", ""),
                    "storage": "downloaded_image",
                }
            )
            continue
        # digest stays keyed on the scraped URL so existing media_refs paths remain valid
        digest = short_hash(url)
        suffix = Path(urlparse(url).path).suffix.lower()
        if suffix not in {".jpg", ".jpeg", ".png", ".webp"}:
            suffix = ".jpg"
        target = X_MEDIA_ROOT / f"{status_id}-{digest}{suffix}"
        fetch_url = x_best_quality_url(url)
        if not allow_network_download and not target.exists():
            refs.append(
                {
                    "kind": "image",
                    "source_url": url,
                    "fetch_url": fetch_url,
                    "exists": False,
                    "alt": image.get("alt", ""),
                    "width": image.get("width", ""),
                    "height": image.get("height", ""),
                    "storage": "external_pending_download",
                    "download_policy": f"disabled_by_default; set {X_SYNC_DOWNLOAD_MISSING_MEDIA_ENV}=1 or run media-quality-backfill",
                }
            )
            continue
        try:
            existing_bytes = target.stat().st_size if target.exists() else 0
            if not target.exists() or force_refresh:
                content = b""
                for candidate in ([fetch_url, url] if fetch_url != url else [url]):
                    try:
                        req = Request(candidate, headers={"User-Agent": "Mozilla/5.0"})
                        with urlopen(req, timeout=15) as response:
                            content = response.read(X_MEDIA_MAX_BYTES + 1)
                        if content and len(content) <= X_MEDIA_MAX_BYTES:
                            break
                        content = b""
                    except Exception:
                        content = b""
                if not content and not target.exists():
                    raise RuntimeError("all download candidates failed or exceeded size cap")
                # never replace a good file with a smaller/failed refetch
                if content and len(content) > existing_bytes:
                    target.write_bytes(content)
            refs.append(
                {
                    "kind": "image",
                    "path": str(target),
                    "source_url": url,
                    "fetch_url": fetch_url,
                    "quality": "orig" if fetch_url != url else "as_scraped",
                    "exists": target.exists(),
                    "size_bytes": target.stat().st_size if target.exists() else 0,
                    "alt": image.get("alt", ""),
                    "width": image.get("width", ""),
                    "height": image.get("height", ""),
                    "storage": "downloaded_image",
                }
            )
        except Exception:
            refs.append({"kind": "image", "source_url": url, "fetch_url": fetch_url, "exists": False, "storage": "download_failed"})
    return refs


def x_media_quality_backfill(limit: int = 0, sleep_seconds: float = 0.1) -> dict[str, Any]:
    """Re-fetch every already-referenced X media item at the best local quality.

    Image file names stay stable (digest of the scraped URL), only overwriting
    when the original-quality download is strictly larger than what is on disk.
    Videos are downloaded when the scraper captured direct HTTP media URLs and
    the file is within the local size cap.
    """
    source = x_source_snapshot()
    posts = source["rows"]
    comments_by_post = source["comments_by_post"]
    scanned = upgraded = unchanged = failed = 0
    scanned_videos = downloaded_videos = unchanged_videos = failed_videos = oversized_videos = 0
    bytes_before = bytes_after = 0
    for row in posts:
        status_id = str(row["status_id"] or "")
        if not status_id:
            continue
        raw = x_json(row.get("raw_json"), {})
        raw = raw if isinstance(raw, dict) else {}
        media_batches: list[tuple[str, list[dict[str, str]], list[dict[str, str]]]] = [
            (status_id, x_raw_images(raw), x_raw_videos(raw))
        ]
        for comment in comments_by_post.get(int(row["id"] or 0), []):
            comment_raw = x_json(comment.get("raw_json"), {})
            if isinstance(comment_raw, dict):
                comment_id = str(comment.get("id") or comment.get("reply_hash") or short_hash(comment.get("comment_url") or comment.get("text") or ""))
                media_batches.append(
                    (
                        f"{status_id}-c{short_hash(comment_id)[:10]}",
                        x_raw_images(comment_raw),
                        x_raw_videos(comment_raw),
                    )
                )
        if not any(images or videos for _prefix, images, videos in media_batches):
            continue
        for media_prefix, images, videos in media_batches:
            poster_images = [{"src": video.get("poster", ""), "alt": "video poster"} for video in videos if video.get("poster")]
            for image in [*images, *poster_images]:
                url = image.get("src", "")
                if not url.startswith(("http://", "https://")):
                    continue
                digest = short_hash(url)
                suffix = Path(urlparse(url).path).suffix.lower()
                if suffix not in {".jpg", ".jpeg", ".png", ".webp"}:
                    suffix = ".jpg"
                target = X_MEDIA_ROOT / f"{media_prefix}-{digest}{suffix}"
                before = target.stat().st_size if target.exists() else 0
                scanned += 1
                refs = x_download_image_refs(media_prefix, [image], force_refresh=True, max_images=1)
                after = target.stat().st_size if target.exists() else 0
                bytes_before += before
                bytes_after += after
                if refs and refs[0].get("storage") == "download_failed":
                    failed += 1
                elif after > before:
                    upgraded += 1
                else:
                    unchanged += 1
                if sleep_seconds:
                    time.sleep(sleep_seconds)
                if limit and scanned >= limit:
                    break
            if limit and scanned >= limit:
                break
            for video in videos:
                url = video.get("src", "")
                if not url.startswith(("http://", "https://")):
                    continue
                digest = short_hash(url)
                suffix = Path(urlparse(url).path).suffix.lower()
                if suffix not in {".mp4", ".mov", ".m4v", ".webm"}:
                    suffix = ".mp4"
                target = X_MEDIA_ROOT / f"{media_prefix}-{digest}{suffix}"
                before_exists = target.exists()
                scanned_videos += 1
                refs = x_download_video_refs(media_prefix, [video], force_refresh=True)
                ref = refs[0] if refs else {}
                if ref.get("storage") == "downloaded_video" and target.exists() and not before_exists:
                    downloaded_videos += 1
                elif ref.get("storage") == "downloaded_video" and target.exists():
                    unchanged_videos += 1
                elif ref.get("storage") == "external_over_size_cap":
                    oversized_videos += 1
                else:
                    failed_videos += 1
                if sleep_seconds:
                    time.sleep(sleep_seconds)
        if limit and scanned >= limit:
            break
    return {
        "status": "ok",
        "scanned_images": scanned,
        "upgraded": upgraded,
        "unchanged": unchanged,
        "failed": failed,
        "scanned_videos": scanned_videos,
        "downloaded_videos": downloaded_videos,
        "unchanged_videos": unchanged_videos,
        "oversized_videos": oversized_videos,
        "failed_videos": failed_videos,
        "bytes_before": bytes_before,
        "bytes_after": bytes_after,
        "media_root": str(X_MEDIA_ROOT),
    }


def x_video_refs(videos: list[dict[str, str]]) -> list[dict[str, Any]]:
    refs = []
    for video in videos[:4]:
        refs.append(
            {
                "kind": "video",
                "source_url": video.get("src", ""),
                "poster_url": video.get("poster", ""),
                "exists": False,
                "storage": "external_or_blob_pending_size_cap",
                "aria_label": video.get("aria_label", ""),
                "width": video.get("width", ""),
                "height": video.get("height", ""),
                "duration_seconds": video.get("duration_seconds", ""),
            }
        )
    return refs


def x_download_video_refs(status_id: str, videos: list[dict[str, str]], *, force_refresh: bool = False) -> list[dict[str, Any]]:
    refs: list[dict[str, Any]] = []
    X_MEDIA_ROOT.mkdir(parents=True, exist_ok=True)
    allow_network_download = force_refresh or os.environ.get(X_SYNC_DOWNLOAD_MISSING_MEDIA_ENV) == "1"
    for video in videos[:2]:
        url = video.get("src", "")
        if not url.startswith(("http://", "https://")):
            continue
        lite = _x_lite_media_file(url)
        if lite is not None:
            refs.append(
                {
                    "kind": "video",
                    "path": str(lite),
                    "source_url": url,
                    "poster_url": video.get("poster", ""),
                    "exists": True,
                    "size_bytes": lite.stat().st_size,
                    "storage": "downloaded_video",
                    "aria_label": video.get("aria_label", ""),
                    "width": video.get("width", ""),
                    "height": video.get("height", ""),
                    "duration_seconds": video.get("duration_seconds", ""),
                }
            )
            continue
        digest = short_hash(url)
        suffix = Path(urlparse(url).path).suffix.lower()
        if suffix not in {".mp4", ".mov", ".m4v", ".webm"}:
            suffix = ".mp4"
        target = X_MEDIA_ROOT / f"{status_id}-{digest}{suffix}"
        if not allow_network_download and not target.exists():
            refs.append(
                {
                    "kind": "video",
                    "source_url": url,
                    "poster_url": video.get("poster", ""),
                    "exists": False,
                    "size_cap_bytes": X_VIDEO_MAX_BYTES,
                    "storage": "external_pending_download",
                    "aria_label": video.get("aria_label", ""),
                    "width": video.get("width", ""),
                    "height": video.get("height", ""),
                    "duration_seconds": video.get("duration_seconds", ""),
                    "download_policy": f"disabled_by_default; set {X_SYNC_DOWNLOAD_MISSING_MEDIA_ENV}=1 or run x_media_download.py",
                }
            )
            continue
        try:
            if not target.exists() or force_refresh:
                try:
                    head = Request(url, headers={"User-Agent": "Mozilla/5.0"}, method="HEAD")
                    with urlopen(head, timeout=10) as response:
                        length = int(response.headers.get("Content-Length") or 0)
                    if length > X_VIDEO_MAX_BYTES:
                        refs.append(
                            {
                                "kind": "video",
                                "source_url": url,
                                "poster_url": video.get("poster", ""),
                                "exists": False,
                                "size_bytes": length,
                                "size_cap_bytes": X_VIDEO_MAX_BYTES,
                                "storage": "external_over_size_cap",
                                "aria_label": video.get("aria_label", ""),
                                "width": video.get("width", ""),
                                "height": video.get("height", ""),
                                "duration_seconds": video.get("duration_seconds", ""),
                            }
                        )
                        continue
                except Exception:
                    pass
                req = Request(url, headers={"User-Agent": "Mozilla/5.0"})
                with urlopen(req, timeout=20) as response:
                    content = response.read(X_VIDEO_MAX_BYTES + 1)
                if len(content) > X_VIDEO_MAX_BYTES:
                    refs.append(
                        {
                            "kind": "video",
                            "source_url": url,
                            "poster_url": video.get("poster", ""),
                            "exists": False,
                            "size_cap_bytes": X_VIDEO_MAX_BYTES,
                            "storage": "external_over_size_cap",
                            "aria_label": video.get("aria_label", ""),
                            "width": video.get("width", ""),
                            "height": video.get("height", ""),
                            "duration_seconds": video.get("duration_seconds", ""),
                        }
                    )
                    continue
                target.write_bytes(content)
            refs.append(
                {
                    "kind": "video",
                    "path": str(target),
                    "source_url": url,
                    "poster_url": video.get("poster", ""),
                    "exists": target.exists(),
                    "size_bytes": target.stat().st_size if target.exists() else 0,
                    "size_cap_bytes": X_VIDEO_MAX_BYTES,
                    "storage": "downloaded_video",
                    "aria_label": video.get("aria_label", ""),
                    "width": video.get("width", ""),
                    "height": video.get("height", ""),
                    "duration_seconds": video.get("duration_seconds", ""),
                }
            )
        except Exception:
            refs.append(
                {
                    "kind": "video",
                    "source_url": url,
                    "poster_url": video.get("poster", ""),
                    "exists": False,
                    "size_cap_bytes": X_VIDEO_MAX_BYTES,
                    "storage": "download_failed",
                    "aria_label": video.get("aria_label", ""),
                    "width": video.get("width", ""),
                    "height": video.get("height", ""),
                    "duration_seconds": video.get("duration_seconds", ""),
                }
            )
    return refs


def x_image_signal(text: str, raw: Mapping[str, Any], screenshot_count: int) -> dict[str, Any]:
    lowered = str(text or "").lower()
    signals = []
    if "pic.twitter.com" in lowered:
        signals.append("pic_twitter_text")
    if re.search(r"\b(image|photo|screenshot)\b", lowered):
        signals.append("text_word")
    if isinstance(raw.get("images"), list) and raw.get("images"):
        signals.append("raw_images")
    if screenshot_count:
        signals.append("tweet_screenshot_exists")
    return {"present": bool(signals), "signals": sorted(set(signals))}


def x_video_signal(text: str, raw: Mapping[str, Any]) -> dict[str, Any]:
    lowered = str(text or "").lower()
    signals = []
    if X_VIDEO_TIME_RE.search(str(text or "")):
        signals.append("duration_label")
    if re.search(r"\b(video|watch)\b", lowered):
        signals.append("text_word")
    if isinstance(raw.get("videos"), list) and raw.get("videos"):
        signals.append("raw_videos")
    return {"present": bool(signals), "signals": sorted(set(signals))}


def x_screenshot_ref(row: Mapping[str, Any]) -> dict[str, Any]:
    path = Path(str(row.get("image_path") or ""))
    if not path.exists() and path.name:
        migrated = ROOT / "data" / "children" / "x" / "runtime" / "screenshots" / path.name
        if migrated.exists():
            path = migrated
    return {
        "kind": "image",
        "path": str(path),
        "exists": path.exists(),
        "width": int(row.get("image_width") or 0),
        "height": int(row.get("image_height") or 0),
        "size_bytes": int(row.get("image_bytes") or 0),
        "sha256": str(row.get("image_sha256") or ""),
        "captured_at": str(row.get("captured_at") or ""),
    }


def x_resolved_screenshot_path(value: Any) -> Path:
    path = Path(str(value or ""))
    if path.exists():
        return path
    if path.name:
        migrated = ROOT / "data" / "children" / "x" / "runtime" / "screenshots" / path.name
        if migrated.exists():
            return migrated
    return path


def x_image_dimensions(path: Path) -> tuple[int, int]:
    if not path.exists():
        return 0, 0
    try:
        from PIL import Image

        with Image.open(path) as image:
            return int(image.width), int(image.height)
    except Exception:
        return 0, 0


def _x_post_url_handle(row: Mapping[str, Any]) -> str:
    try:
        parts = urlparse(str(row.get("post_url") or "")).path.strip("/").split("/")
    except Exception:
        return ""
    return parts[0].lower() if len(parts) >= 3 and parts[1] == "status" else ""


def _x_dedupe_rows(items: Iterable[dict[str, Any]], *keys: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in items:
        identity = "|".join(str(item.get(key) or "") for key in keys).strip("|")
        if not identity:
            identity = short_hash(item)
        if identity in seen:
            continue
        seen.add(identity)
        out.append(item)
    return out


def x_dedupe_source_posts(
    rows: list[dict[str, Any]],
    comments_by_post: dict[int, list[dict[str, Any]]],
    screenshots_by_post: dict[int, list[dict[str, Any]]],
    thread_chunks_by_post: dict[int, list[dict[str, Any]]],
) -> tuple[list[dict[str, Any]], dict[int, list[dict[str, Any]]], dict[int, list[dict[str, Any]]], dict[int, list[dict[str, Any]]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    passthrough: list[dict[str, Any]] = []
    for row in rows:
        status_id = str(row.get("status_id") or "")
        if not status_id:
            passthrough.append(row)
            continue
        grouped.setdefault(status_id, []).append(row)

    deduped: list[dict[str, Any]] = [*passthrough]
    merged_comments: dict[int, list[dict[str, Any]]] = {}
    merged_screenshots: dict[int, list[dict[str, Any]]] = {}
    merged_thread_chunks: dict[int, list[dict[str, Any]]] = {}

    for status_id, group in grouped.items():
        if len(group) == 1:
            canonical = group[0]
            post_id = int(canonical.get("id") or 0)
            deduped.append(canonical)
            merged_comments[post_id] = comments_by_post.get(post_id, [])
            merged_screenshots[post_id] = screenshots_by_post.get(post_id, [])
            merged_thread_chunks[post_id] = thread_chunks_by_post.get(post_id, [])
            continue

        def score(row: Mapping[str, Any]) -> tuple[int, int, str, int, int]:
            handle = str(row.get("author_handle") or "").strip("@").lower()
            return (
                1 if _x_post_url_handle(row) == handle and handle else 0,
                1 if str(row.get("version_source") or "") == "fx_recapture" else 0,
                str(row.get("first_seen_at") or ""),
                int(row.get("comment_count") or 0),
                int(row.get("id") or 0),
            )

        canonical = dict(max(group, key=score))
        canonical_id = int(canonical.get("id") or 0)
        source_ids = [int(row.get("id") or 0) for row in group]
        all_comments = [comment for post_id in source_ids for comment in comments_by_post.get(post_id, [])]
        all_screenshots = [shot for post_id in source_ids for shot in screenshots_by_post.get(post_id, [])]
        all_chunks = [chunk for post_id in source_ids for chunk in thread_chunks_by_post.get(post_id, [])]
        deduped_comments = _x_dedupe_rows(all_comments, "reply_hash", "comment_url", "text")
        deduped_screenshots = _x_dedupe_rows(all_screenshots, "image_sha256", "image_path")
        deduped_chunks = _x_dedupe_rows(all_chunks, "chunk_hash")
        canonical["duplicate_source_rows"] = [
            {
                "post_id": int(row.get("id") or 0),
                "post_url": str(row.get("post_url") or ""),
                "first_seen_at": str(row.get("first_seen_at") or ""),
                "comment_count": int(row.get("comment_count") or 0),
            }
            for row in group
            if int(row.get("id") or 0) != canonical_id
        ]
        canonical["comment_count"] = len(deduped_comments)
        canonical["self_reply_count"] = sum(
            1
            for item in deduped_comments
            if str(item.get("author_handle") or "") == str(canonical.get("author_handle") or "") and bool(canonical.get("author_handle"))
        )
        canonical["comment_nsfw_count"] = sum(int(item.get("nsfw_candidate") or 0) for item in deduped_comments)
        deduped.append(canonical)
        merged_comments[canonical_id] = deduped_comments
        merged_screenshots[canonical_id] = deduped_screenshots
        merged_thread_chunks[canonical_id] = deduped_chunks

    deduped.sort(key=lambda row: (str(row.get("latest_post_timestamp") or row.get("first_seen_at") or ""), int(row.get("id") or 0)), reverse=True)
    return deduped, merged_comments, merged_screenshots, merged_thread_chunks


def x_source_snapshot() -> dict[str, Any]:
    if not R.TWIT_DB.exists():
        raise SyncBlocked("TWIT_DB missing")
    post_sql = """
        SELECT p.id, p.status_id, p.post_url, p.author_handle, p.author_name,
               p.latest_post_timestamp, p.first_seen_at, p.nsfw_candidate, p.tags_json,
               pv.version_hash, pv.post_timestamp, pv.text, pv.raw_json, pv.source AS version_source,
               COUNT(c.id) AS comment_count,
               SUM(CASE WHEN c.author_handle = p.author_handle
                         AND COALESCE(c.author_handle, '') <> ''
                        THEN 1 ELSE 0 END) AS self_reply_count,
               COALESCE(SUM(c.nsfw_candidate), 0) AS comment_nsfw_count
        FROM posts p
        LEFT JOIN post_versions pv ON pv.post_id = p.id AND pv.version_hash = p.latest_version_hash
        LEFT JOIN comments c ON c.parent_post_id = p.id
        GROUP BY p.id
        ORDER BY COALESCE(p.latest_post_timestamp, p.first_seen_at) DESC, p.id DESC
    """
    comment_sql = """
        SELECT c.id, c.parent_post_id, c.comment_url, c.reply_hash, c.author_handle, c.author_name,
               c.first_seen_at, c.latest_timestamp, c.tags_json, c.nsfw_candidate,
               cv.version_hash, cv.comment_timestamp, cv.text, cv.raw_json
        FROM comments c
        LEFT JOIN comment_versions cv ON cv.comment_id = c.id AND cv.version_hash = c.latest_version_hash
        ORDER BY COALESCE(c.latest_timestamp, c.first_seen_at), c.id
    """
    screenshot_sql = """
        SELECT s.id, s.post_id, s.post_url, s.image_path, s.image_width, s.image_height,
               s.image_bytes, s.image_sha256, s.captured_at
        FROM post_screenshots s
        ORDER BY s.captured_at DESC, s.id DESC
    """
    thread_sql = """
        SELECT id, post_id, chunk_hash, chunk_text, search_text, comment_count, generated_at
        FROM thread_chunks
        ORDER BY id
    """
    with sqlite3.connect(R.TWIT_DB) as x_conn:
        x_conn.row_factory = sqlite3.Row
        rows = [dict(row) for row in x_conn.execute(post_sql).fetchall()]
        comments_by_post: dict[int, list[dict[str, Any]]] = {}
        for row in x_conn.execute(comment_sql).fetchall():
            comments_by_post.setdefault(int(row["parent_post_id"] or 0), []).append(dict(row))
        screenshots_by_post: dict[int, list[dict[str, Any]]] = {}
        for row in x_conn.execute(screenshot_sql).fetchall():
            screenshots_by_post.setdefault(int(row["post_id"] or 0), []).append(dict(row))
        thread_chunks_by_post: dict[int, list[dict[str, Any]]] = {}
        try:
            thread_rows = x_conn.execute(thread_sql).fetchall()
        except sqlite3.Error:
            thread_rows = []
        for row in thread_rows:
            thread_chunks_by_post.setdefault(int(row["post_id"] or 0), []).append(dict(row))
    rows, comments_by_post, screenshots_by_post, thread_chunks_by_post = x_dedupe_source_posts(
        rows,
        comments_by_post,
        screenshots_by_post,
        thread_chunks_by_post,
    )
    return {
        "rows": rows,
        "comments_by_post": comments_by_post,
        "screenshots_by_post": screenshots_by_post,
        "thread_chunks_by_post": thread_chunks_by_post,
    }


def x_post_source_provenance(version_source: object) -> dict[str, str]:
    source = str(version_source or "").strip()
    if source == "fx_recapture":
        return {
            "version_source": source,
            "source_lane_id": "x_fx_recapture",
            "source_provider": "fxtwitter",
            "source_system": "x_fx_recapture",
            "source_table": "twit.post_versions",
        }
    return {
        "version_source": source or "unknown",
        "source_lane_id": "x_scraper",
        "source_provider": "twit_db",
        "source_system": "x_scraper",
        "source_table": "twit.posts",
    }


def x_candidate_material(row: Mapping[str, Any], comments: list[dict[str, Any]]) -> dict[str, Any]:
    post_text = str(row.get("text") or "")
    raw = x_json(row.get("raw_json"), {})
    raw = raw if isinstance(raw, dict) else {}
    self_comments = [
        item
        for item in comments
        if str(item.get("author_handle") or "") == str(row.get("author_handle") or "") and bool(row.get("author_handle"))
    ]
    self_thread_text = "\n".join(str(item.get("text") or "") for item in self_comments if str(item.get("text") or "").strip())
    self_comment_raw = []
    for item in self_comments:
        parsed = x_json(item.get("raw_json"), {})
        if isinstance(parsed, dict):
            self_comment_raw.append(parsed)
    urls: list[str] = []
    for url in [
        *x_raw_urls(raw),
        *x_extract_urls(post_text),
        *[url for item in self_comment_raw for url in x_raw_urls(item)],
        *x_extract_urls(self_thread_text),
    ]:
        if url and not x_is_x_url(url) and url not in urls:
            urls.append(url)
    raw_images = x_unique_images([*x_raw_images(raw), *[image for item in self_comment_raw for image in x_raw_images(item)]])
    raw_videos = x_unique_videos([*x_raw_videos(raw), *[video for item in self_comment_raw for video in x_raw_videos(item)]])
    repos = x_github_repos(urls)
    external_links = [url for url in urls if not X_GITHUB_RE.search(url)]
    return {
        "post_text": post_text,
        "raw": raw,
        "self_comments": self_comments,
        "self_thread_text": self_thread_text,
        "urls": urls,
        "raw_images": raw_images,
        "raw_videos": raw_videos,
        "github_repos": repos,
        "external_links": external_links,
    }


def x_suite_child_counts(conn: Any) -> dict[str, dict[str, int]]:
    counts: dict[str, dict[str, int]] = {}
    rows = conn.execute(
        """
        SELECT p.source_record_id AS status_id, c.row_type, COUNT(*) AS n
        FROM palimpsest p
        LEFT JOIN x c ON c.palimpsest_id=p.palimpsest_id
        WHERE p.kind='tweet'
        GROUP BY p.source_record_id, c.row_type
        """
    ).fetchall()
    for row in rows:
        status_id = str(row["status_id"] or "")
        row_type = str(row["row_type"] or "")
        if not status_id or not row_type:
            continue
        counts.setdefault(status_id, {})[row_type] = int(row["n"] or 0)
    return counts


def x_build_enrichment_candidates(*, write: bool = True) -> dict[str, Any]:
    source = x_source_snapshot()
    with db_connect() as conn:
        suite_counts = x_suite_child_counts(conn)
    candidates: list[dict[str, Any]] = []
    totals = Counter()
    for row in source["rows"]:
        status_id = str(row.get("status_id") or "")
        if not status_id:
            continue
        post_id = int(row.get("id") or 0)
        comments = source["comments_by_post"].get(post_id, [])
        screenshots = source["screenshots_by_post"].get(post_id, [])
        thread_chunks = source["thread_chunks_by_post"].get(post_id, [])
        material = x_candidate_material(row, comments)
        bad_screenshots = []
        for shot in screenshots:
            path = x_resolved_screenshot_path(shot.get("image_path"))
            width = int(shot.get("image_width") or 0)
            height = int(shot.get("image_height") or 0)
            if (not width or not height) and path.exists():
                width, height = x_image_dimensions(path)
            if height > X_SCREENSHOT_BAD_HEIGHT:
                bad_screenshots.append(
                    {
                        "id": shot.get("id"),
                        "path": str(path),
                        "width": width,
                        "height": height,
                        "reason": f"height>{X_SCREENSHOT_BAD_HEIGHT}",
                    }
                )
        current_counts = suite_counts.get(status_id, {})
        planned_steps = []
        if comments or thread_chunks:
            planned_steps.append("materialize_thread_context")
        if material["raw_images"]:
            planned_steps.append("materialize_image_rows")
        if material["raw_videos"]:
            planned_steps.append("materialize_video_rows")
        if material["github_repos"]:
            planned_steps.extend(["materialize_github_repo_rows", "fetch_repo_snapshots"])
        if material["external_links"]:
            planned_steps.extend(["materialize_external_page_rows", "fetch_page_snapshots"])
        if bad_screenshots:
            planned_steps.append("delete_bad_legacy_screenshots")
        item = {
            "schema": "suite_x_pre_annotation_candidate_v1",
            "parent_palimpsest_id": stable_item_id("tweet", status_id),
            "status_id": status_id,
            "post_id": post_id,
            "post_url": row.get("post_url"),
            "event_at": str(row.get("latest_post_timestamp") or row.get("first_seen_at") or ""),
            "current_child_counts": current_counts,
            "comment_count": len(comments),
            "self_reply_count": int(row.get("self_reply_count") or 0),
            "thread_chunk_count": len(thread_chunks),
            "image_count": len(material["raw_images"]),
            "video_count": len(material["raw_videos"]),
            "github_repos": material["github_repos"],
            "external_links": material["external_links"][:40],
            "link_count": len(material["urls"]),
            "screenshot_count": len(screenshots),
            "bad_screenshots": bad_screenshots,
            "planned_enrichment_steps": planned_steps,
            "needs_enrichment": bool(planned_steps),
        }
        candidates.append(item)
        totals["tweets"] += 1
        totals["needs_enrichment"] += 1 if item["needs_enrichment"] else 0
        totals["with_comments_or_thread"] += 1 if comments or thread_chunks else 0
        totals["with_images"] += 1 if item["image_count"] else 0
        totals["with_videos"] += 1 if item["video_count"] else 0
        totals["with_github_repos"] += 1 if item["github_repos"] else 0
        totals["with_external_links"] += 1 if item["external_links"] else 0
        totals["with_bad_screenshots"] += 1 if item["bad_screenshots"] else 0
        totals["bad_screenshot_rows"] += len(item["bad_screenshots"])
    summary = {
        "schema": "suite_x_pre_annotation_candidates_summary_v1",
        "generated_at": utc_now(),
        "source_db": str(R.TWIT_DB),
        "candidate_count": len(candidates),
        "totals": dict(totals),
        "outputs": {
            "candidates_jsonl": str(X_CANDIDATES_JSONL),
            "summary_json": str(X_CANDIDATES_SUMMARY),
        },
    }
    if write:
        X_ENRICHMENT_DIR.mkdir(parents=True, exist_ok=True)
        with X_CANDIDATES_JSONL.open("w", encoding="utf-8") as handle:
            for item in candidates:
                handle.write(json.dumps(item, ensure_ascii=False, sort_keys=True) + "\n")
        X_CANDIDATES_SUMMARY.write_text(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return {"status": "ok", "summary": summary, "candidates": candidates}


def x_safe_screenshot_delete_path(path: Path) -> bool:
    if not path.exists():
        return False
    try:
        resolved = path.resolve()
    except OSError:
        return False
    allowed_roots = [
        (ROOT / "data" / "children" / "x" / "runtime" / "screenshots").resolve(),
        (ROOT / "runtime" / "twitter" / "screenshots").resolve(),
    ]
    return any(str(resolved).startswith(str(root) + os.sep) or resolved == root for root in allowed_roots)


def x_cleanup_bad_screenshots(*, resync: bool = True) -> dict[str, Any]:
    if not R.TWIT_DB.exists():
        raise SyncBlocked("TWIT_DB missing")
    bad: list[dict[str, Any]] = []
    with sqlite3.connect(R.TWIT_DB) as x_conn:
        x_conn.row_factory = sqlite3.Row
        rows = x_conn.execute(
            """
            SELECT p.status_id, s.id, s.post_id, s.image_path, s.image_width, s.image_height,
                   s.image_bytes, s.image_sha256, s.captured_at
            FROM post_screenshots s
            JOIN posts p ON p.id=s.post_id
            ORDER BY s.id
            """
        ).fetchall()
        for row in rows:
            path = x_resolved_screenshot_path(row["image_path"])
            width = int(row["image_width"] or 0)
            height = int(row["image_height"] or 0)
            if (not width or not height) and path.exists():
                width, height = x_image_dimensions(path)
            if height <= X_SCREENSHOT_BAD_HEIGHT:
                continue
            bad.append(
                {
                    "status_id": str(row["status_id"] or ""),
                    "screenshot_id": int(row["id"] or 0),
                    "post_id": int(row["post_id"] or 0),
                    "path": str(path),
                    "width": width,
                    "height": height,
                    "sha256": str(row["image_sha256"] or ""),
                    "reason": f"height>{X_SCREENSHOT_BAD_HEIGHT}",
                }
            )
    skipped_files: list[str] = []
    for item in bad:
        path = Path(item["path"])
        if path.exists() and not x_safe_screenshot_delete_path(path):
            skipped_files.append(str(path))
    sync_result = {
        "status": "skipped",
        "reason": "audit_only_no_delete_or_resync",
        "requested_resync": bool(resync),
    }
    return {
        "status": "ok",
        "generated_at": utc_now(),
        "threshold_height": X_SCREENSHOT_BAD_HEIGHT,
        "bad_screenshot_rows": len(bad),
        "twit_rows_deleted": 0,
        "suite_screenshot_rows_deleted_direct": 0,
        "files_deleted": 0,
        "files_skipped": skipped_files,
        "delete_policy": "disabled_without_explicit_operator_approved_cleanup",
        "candidates": bad[:200],
        "resync": sync_result,
    }


def x_first_packet_parent(
    conn: Any,
    row_type: str,
    extra_where: str = "",
    params: tuple[Any, ...] = (),
    exclude: set[str] | None = None,
) -> str:
    rows = conn.execute(
        f"""
        SELECT c.palimpsest_id
        FROM x c
        JOIN palimpsest p ON p.palimpsest_id=c.palimpsest_id
        WHERE p.kind='tweet' AND c.row_type=? {extra_where}
        ORDER BY p.happened_at DESC, c.updated_at DESC
        LIMIT 50
        """,
        (row_type, *params),
    ).fetchall()
    exclude = exclude or set()
    fallback = ""
    for row in rows:
        palimpsest_id = str(row["palimpsest_id"] or "")
        fallback = fallback or palimpsest_id
        if palimpsest_id and palimpsest_id not in exclude:
            return palimpsest_id
    return fallback


def x_packet_proof_targets(conn: Any) -> dict[str, str]:
    targets: dict[str, str] = {}
    used: set[str] = set()
    for label, row_type, extra in (
        ("image_tweet", "image", ""),
        ("video_tweet", "video", ""),
        ("github_repo_tweet", "github_repo", ""),
        (
            "external_link_tweet",
            "external_page",
            "AND NOT EXISTS (SELECT 1 FROM x gx WHERE gx.palimpsest_id=c.palimpsest_id AND gx.row_type='github_repo')",
        ),
    ):
        selected = x_first_packet_parent(conn, row_type, extra_where=extra, exclude=used)
        targets[label] = selected
        if selected:
            used.add(selected)
    plain_thread = conn.execute(
        """
        SELECT tc.palimpsest_id
        FROM x tc
        JOIN palimpsest p ON p.palimpsest_id=tc.palimpsest_id
        WHERE p.kind='tweet' AND tc.row_type='thread_context'
          AND NOT EXISTS (SELECT 1 FROM x x2 WHERE x2.palimpsest_id=tc.palimpsest_id AND x2.row_type IN ('image','video','github_repo','external_page'))
        ORDER BY p.happened_at DESC, tc.updated_at DESC
        LIMIT 1
        """
    ).fetchone()
    plain_id = str(plain_thread["palimpsest_id"] or "") if plain_thread else ""
    if plain_id in used:
        plain_id = x_first_packet_parent(conn, "thread_context", exclude=used) or x_first_packet_parent(conn, "post", exclude=used)
    targets["thread_or_plain_tweet"] = plain_id
    return targets


def x_packet_summary(label: str, packet: Mapping[str, Any]) -> dict[str, Any]:
    quality = packet.get("packet_quality") if isinstance(packet.get("packet_quality"), Mapping) else {}
    counts = quality.get("child_counts_by_type") if isinstance(quality.get("child_counts_by_type"), Mapping) else {}
    children = packet.get("children") if isinstance(packet.get("children"), Mapping) else {}
    post_rows = children.get("post", []) if isinstance(children.get("post"), list) else []
    first_post = post_rows[0] if post_rows else {}
    return {
        "label": label,
        "palimpsest_id": str(packet.get("palimpsest_id") or ""),
        "title": str(packet.get("header", {}).get("title") if isinstance(packet.get("header"), Mapping) else "")[:120],
        "token_estimate": int(packet.get("token_estimate") or 0),
        "child_counts_by_type": dict(counts),
        "selected_media_paths": list(quality.get("selected_media_paths") or [])[:6] if isinstance(quality.get("selected_media_paths"), list) else [],
        "mother_row_type_ids_present": bool(quality.get("mother_row_type_ids_present")),
        "post_row_type_registry_id": str(first_post.get("row_type_registry_id") or "") if isinstance(first_post, Mapping) else "",
        "omitted_legacy_screenshots": int(quality.get("omitted_legacy_screenshots") or 0),
    }


def x_render_packet_proof_image(summaries: list[dict[str, Any]], path: Path) -> None:
    from PIL import Image, ImageDraw, ImageFont

    path.parent.mkdir(parents=True, exist_ok=True)
    width = 1600
    row_height = 190
    height = 170 + row_height * max(1, len(summaries))
    image = Image.new("RGB", (width, height), "#f8fafc")
    draw = ImageDraw.Draw(image)
    try:
        title_font = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 34)
        head_font = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 22)
        body_font = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial.ttf", 18)
        small_font = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial.ttf", 15)
    except Exception:
        title_font = head_font = body_font = small_font = ImageFont.load_default()
    draw.text((36, 28), "Suite X Pre-Annotation Packet Proof", fill="#0f172a", font=title_font)
    draw.text(
        (38, 78),
        f"Generated {utc_now()} | typed facts, mother row-type ids, selected media, and bad screenshot omission before real annotation",
        fill="#334155",
        font=body_font,
    )
    y = 130
    for summary in summaries:
        draw.rounded_rectangle((30, y, width - 30, y + row_height - 18), radius=8, fill="#ffffff", outline="#cbd5e1")
        draw.text((54, y + 18), str(summary["label"]).replace("_", " ").title(), fill="#0f172a", font=head_font)
        draw.text((54, y + 50), f"palimpsest_id: {summary['palimpsest_id']}", fill="#334155", font=small_font)
        draw.text((54, y + 78), f"mother ids present: {summary['mother_row_type_ids_present']} | post registry: {summary['post_row_type_registry_id']}", fill="#166534", font=small_font)
        draw.text((54, y + 106), f"tokens est: {summary['token_estimate']} | selected media: {len(summary['selected_media_paths'])} | omitted bad screenshots: {summary['omitted_legacy_screenshots']}", fill="#334155", font=small_font)
        counts = ", ".join(f"{key}:{value}" for key, value in summary["child_counts_by_type"].items() if value)
        draw.text((520, y + 50), f"child counts: {counts[:130]}", fill="#334155", font=small_font)
        media = " | ".join(Path(path_text).name for path_text in summary["selected_media_paths"][:4])
        draw.text((520, y + 106), f"media: {media or 'none'}", fill="#334155", font=small_font)
        y += row_height
    image.save(path)


def x_packet_proofs() -> dict[str, Any]:
    from backend.children._shared import annotation as ann

    with db_connect() as conn:
        targets = x_packet_proof_targets(conn)
        proofs: dict[str, Any] = {}
        summaries: list[dict[str, Any]] = []
        for label, palimpsest_id in targets.items():
            if not palimpsest_id:
                proofs[label] = {"status": "missing_target"}
                continue
            packet = ann.build_packet(conn, palimpsest_id, "x")
            summary = x_packet_summary(label, packet)
            proofs[label] = {"status": "ok", "summary": summary, "packet": packet}
            summaries.append(summary)
    X_ENRICHMENT_DIR.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema": "suite_x_pre_annotation_packet_proofs_v1",
        "generated_at": utc_now(),
        "targets": targets,
        "proofs": proofs,
        "proof_image": str(X_PACKET_PROOF_IMAGE),
    }
    X_PACKET_PROOFS_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
    x_render_packet_proof_image(summaries, X_PACKET_PROOF_IMAGE)
    payload["proof_image_exists"] = X_PACKET_PROOF_IMAGE.exists()
    payload["proof_json"] = str(X_PACKET_PROOFS_JSON)
    return payload


def x_preannotation_enrich() -> dict[str, Any]:
    candidate_payload = x_build_enrichment_candidates(write=True)
    snapshot_payload = x_fetch_link_snapshots(candidate_payload["candidates"])
    sync_payload = sync_table("x")
    backfill_payload = backfill_mother_metadata(table="x")
    return {
        "status": "ok" if sync_payload.get("status") in {"ok", "blocked_no_source_rows"} and backfill_payload.get("verification", {}).get("status") == "ok" else "ok_with_errors",
        "generated_at": utc_now(),
        "candidates": candidate_payload["summary"],
        "snapshots": {
            "path": str(X_LINK_SNAPSHOTS),
            "github_repo_count": snapshot_payload.get("github_repo_count", 0),
            "external_page_count": snapshot_payload.get("external_page_count", 0),
        },
        "sync": sync_payload,
        "backfill": backfill_payload,
    }


def adapter_x() -> list[dict[str, Any]]:
    if not R.TWIT_DB.exists():
        raise SyncBlocked("TWIT_DB missing")
    source = x_source_snapshot()
    rows = source["rows"]
    comments_by_post = source["comments_by_post"]
    screenshots_by_post = source["screenshots_by_post"]
    thread_chunks_by_post = source["thread_chunks_by_post"]
    enrichment_snapshots = x_load_enrichment_snapshots()
    repo_snapshots = enrichment_snapshots.get("github_repos") if isinstance(enrichment_snapshots.get("github_repos"), Mapping) else {}
    page_snapshots = enrichment_snapshots.get("external_pages") if isinstance(enrichment_snapshots.get("external_pages"), Mapping) else {}
    out = []
    for row in rows:
        status_id = str(row["status_id"] or "")
        if not status_id:
            continue
        out_start = len(out)
        post_id = int(row["id"] or 0)
        event_at = str(row["latest_post_timestamp"] or row["first_seen_at"] or "")
        post_text = str(row.get("text") or "")
        source_provenance = x_post_source_provenance(row.get("version_source"))
        post_source_lane_id = source_provenance["source_lane_id"]
        post_source_provider = source_provenance["source_provider"]
        post_source_system = source_provenance["source_system"]
        post_source_table = source_provenance["source_table"]
        raw = x_json(row.get("raw_json"), {})
        raw = raw if isinstance(raw, dict) else {}
        comments = comments_by_post.get(post_id, [])
        screenshots = screenshots_by_post.get(post_id, [])
        thread_text = "\n".join(str(item.get("text") or "") for item in comments if str(item.get("text") or "").strip())
        self_comments = [
            item for item in comments
            if str(item.get("author_handle") or "") == str(row.get("author_handle") or "") and bool(row.get("author_handle"))
        ]
        self_thread_text = "\n".join(str(item.get("text") or "") for item in self_comments if str(item.get("text") or "").strip())
        self_comment_raw = []
        for item in self_comments:
            parsed = x_json(item.get("raw_json"), {})
            if isinstance(parsed, dict):
                self_comment_raw.append(parsed)
        urls: list[str] = []
        for url in [
            *x_raw_urls(raw),
            *x_extract_urls(post_text),
            *[url for item in self_comment_raw for url in x_raw_urls(item)],
            *x_extract_urls(self_thread_text),
        ]:
            if url not in urls:
                urls.append(url)
        raw_images = x_unique_images([*x_raw_images(raw), *[image for item in self_comment_raw for image in x_raw_images(item)]])
        raw_videos = x_unique_videos([*x_raw_videos(raw), *[video for item in self_comment_raw for video in x_raw_videos(item)]])
        domains = sorted({domain for url in urls if (domain := x_domain(url))})
        github_repos = x_github_repos(urls)
        signal_raw = {**raw, "images": raw_images, "videos": raw_videos}
        image_signal = x_image_signal(post_text, signal_raw, len(screenshots))
        video_signal = x_video_signal(post_text, signal_raw)
        content_types = []
        if int(row.get("self_reply_count") or 0):
            content_types.append("self_thread")
        if github_repos:
            content_types.append("github_repo")
        if urls:
            content_types.append("link")
        if image_signal["present"]:
            content_types.append("image")
        if video_signal["present"]:
            content_types.append("video_presence")
        if not content_types:
            content_types.append("plain_text")
        image_refs = x_download_image_refs(status_id, raw_images)
        video_poster_refs = x_download_image_refs(
            status_id,
            [{"src": video.get("poster", ""), "alt": "video poster"} for video in raw_videos if video.get("poster")],
        )
        for ref in video_poster_refs:
            ref["kind"] = "video_poster"
            ref["storage"] = "downloaded_video_poster" if ref.get("path") else ref.get("storage", "")
        video_file_refs = x_download_video_refs(status_id, raw_videos)
        video_file_sources = {ref.get("source_url") for ref in video_file_refs if ref.get("source_url")}
        external_video_refs = [ref for ref in x_video_refs(raw_videos) if ref.get("source_url") not in video_file_sources]
        media_refs = [*image_refs, *video_poster_refs, *video_file_refs, *external_video_refs, *[x_screenshot_ref(item) for item in screenshots]]
        metadata = {
            "status_id": status_id,
            "post_url": row["post_url"],
            "author_handle": row["author_handle"],
            "author_name": row["author_name"],
            "comment_count": int(row["comment_count"] or 0),
            "self_reply_count": int(row.get("self_reply_count") or 0),
            "comment_nsfw_count": int(row["comment_nsfw_count"] or 0),
            "nsfw_candidate": int(row["nsfw_candidate"] or 0),
            "tags": R._json_list(row["tags_json"]),
            "post_chars": len(post_text),
            "post_text_sha256": sha_text(post_text) if post_text else "",
            "content_types": content_types,
            "content_type_ids": [X_CONTENT_TYPE_IDS[item] for item in content_types if item in X_CONTENT_TYPE_IDS],
            "domains": domains[:20],
            "link_count": len(urls),
            "links": [
                {
                    "url": url,
                    "domain": x_domain(url),
                    "content_type": "github_repo" if X_GITHUB_RE.search(url) else "link",
                }
                for url in urls[:40]
            ],
            "github_repos": github_repos[:10],
            "screenshot_count": len(screenshots),
            "downloaded_image_count": len([ref for ref in media_refs if ref.get("storage") == "downloaded_image"]),
            "downloaded_video_count": len([ref for ref in media_refs if ref.get("storage") == "downloaded_video"]),
            "video_ref_count": len(raw_videos),
            "media_refs": media_refs,
            "image_signal": image_signal,
            "video_signal": video_signal,
            "version_source": source_provenance["version_source"],
            "source_lane_id": post_source_lane_id,
            "source_provider": post_source_provider,
            "source_provenance": source_provenance,
            "duplicate_source_rows": row.get("duplicate_source_rows", []),
            "source_tool": "x_pull",
            "storage_structure": {
                "twit.posts": ["status_id", "post_url", "author_handle", "latest_post_timestamp"],
                "twit.post_versions": ["text", "raw_json", "version_hash", "source"],
                "twit.comments": ["comment_url", "author_handle", "latest_timestamp"],
                "twit.post_screenshots": ["image_path", "image_sha256", "captured_at"],
                "suite.x": ["row_type", "source_record_id", "metadata_json", "post_text", "comments_text"],
            },
        }
        parent_hash = short_hash({"status_id": status_id, "post_text": sha_text(post_text), "metadata": metadata})
        parent_title = f"{row['author_handle'] or 'X'} post"
        parent_summary = " · ".join(
            part for part in (
                x_preview(post_text, 160),
                f"{int(row['comment_count'] or 0)} replies" if int(row["comment_count"] or 0) else "",
                ", ".join(content_types),
            )
            if part
        )[:1000]
        out.append(
            base_record(
                "x",
                source_record_id=status_id,
                title=parent_title,
                summary=parent_summary,
                source_system=post_source_system,
                source_table=post_source_table,
                source_path=str(R.TWIT_DB),
                event_at=event_at,
                captured_at=str(row["first_seen_at"] or event_at),
                row_type="post",
                source_lane_id=post_source_lane_id,
                source_provider=post_source_provider,
                metadata=metadata,
                content_hash=short_hash({"row_type": "post", "status_id": status_id, "post_text": sha_text(post_text), "metadata": metadata}),
                parent_metadata=metadata,
                parent_content_hash=parent_hash,
                child_extra={"post_text": post_text, "comments_text": thread_text},
            )
        )
        thread_chunks = thread_chunks_by_post.get(post_id, [])
        thread_context_text = "\n\n".join(
            part
            for part in [
                self_thread_text,
                "\n\n".join(str(chunk.get("chunk_text") or "") for chunk in thread_chunks if str(chunk.get("chunk_text") or "").strip()),
                "\n\n".join(
                    f"{str(comment.get('author_handle') or '').strip()}: {str(comment.get('text') or '').strip()}".strip(": ")
                    for comment in comments[:80]
                    if str(comment.get("text") or "").strip()
                ),
            ]
            if part.strip()
        )
        if thread_context_text or comments or thread_chunks:
            thread_metadata = {
                "status_id": status_id,
                "parent_status_id": status_id,
                "comment_count": len(comments),
                "self_reply_count": len(self_comments),
                "thread_chunk_count": len(thread_chunks),
                "thread_text_sha256": sha_text(thread_context_text) if thread_context_text else "",
                "preview": x_preview(thread_context_text, 300),
                "chunk_hashes": [str(chunk.get("chunk_hash") or "") for chunk in thread_chunks[:40]],
                "storage": "twit.comments_and_thread_chunks",
            }
            out.append(
                base_record(
                    "x",
                    source_record_id=f"{status_id}:thread-context",
                    title="X thread context",
                    summary=x_preview(thread_context_text, 240) or f"{len(comments)} comments",
                    source_system="x_scraper",
                    source_table="twit.thread_context",
                    source_path=str(R.TWIT_DB),
                    event_at=event_at,
                    captured_at=str(row["first_seen_at"] or event_at),
                    row_type="thread_context",
                    source_lane_id="x_scraper",
                    source_provider="twit_db",
                    metadata=thread_metadata,
                    parent_source_record_id=status_id,
                    parent_title=parent_title,
                    parent_summary=parent_summary,
                    parent_metadata=metadata,
                    parent_content_hash=parent_hash,
                    content_hash=short_hash({"row_type": "thread_context", "status_id": status_id, "thread_text": sha_text(thread_context_text), "metadata": thread_metadata}),
                    child_extra={"comments_text": thread_context_text[:20000]},
                )
            )
        typed_image_refs = [ref for ref in image_refs if ref.get("source_url") or ref.get("path")]
        if not typed_image_refs and image_signal["present"]:
            typed_image_refs = [
                {
                    "kind": "image",
                    "exists": False,
                    "storage": "image_signal_only",
                    "signals": image_signal["signals"],
                }
            ]
        for index, ref in enumerate(typed_image_refs[:8], start=1):
            source_url = str(ref.get("source_url") or "")
            path_text = str(ref.get("path") or "")
            image_metadata = {
                "status_id": status_id,
                "parent_status_id": status_id,
                "image_index": index,
                "media_ref": ref,
                "source_url": source_url,
                "path": path_text,
                "storage": str(ref.get("storage") or ""),
                "exists": bool(ref.get("exists")),
                "alt": str(ref.get("alt") or ""),
                "width": str(ref.get("width") or ""),
                "height": str(ref.get("height") or ""),
                "source_provenance": source_provenance,
            }
            out.append(
                base_record(
                    "x",
                    source_record_id=f"{status_id}:image:{short_hash(source_url or path_text or index)}",
                    title="X image",
                    summary="downloaded image" if path_text else ", ".join(image_signal["signals"]),
                    source_system=post_source_system,
                    source_table="twit.image_refs",
                    source_path=path_text or str(R.TWIT_DB),
                    event_at=event_at,
                    captured_at=str(row["first_seen_at"] or event_at),
                    row_type="image",
                    source_lane_id=post_source_lane_id,
                    source_provider=post_source_provider,
                    metadata=image_metadata,
                    parent_source_record_id=status_id,
                    parent_title=parent_title,
                    parent_summary=parent_summary,
                    parent_metadata=metadata,
                    parent_content_hash=parent_hash,
                    content_hash=short_hash(image_metadata),
                    child_extra={"source_artifact_path": path_text},
                )
            )
        for index, video in enumerate(raw_videos[:8], start=1):
            video_src = str(video.get("src") or "")
            poster_url = str(video.get("poster") or "")
            related_refs = [
                ref for ref in [*video_poster_refs, *video_file_refs, *external_video_refs]
                if ref.get("source_url") in {video_src, poster_url} or ref.get("poster_url") == poster_url
            ]
            local_paths = [str(ref.get("path") or "") for ref in related_refs if ref.get("path")]
            duration_seconds = str(video.get("duration_seconds") or video.get("duration") or "")
            video_metadata = {
                "status_id": status_id,
                "parent_status_id": status_id,
                "video_index": index,
                "source_url": video_src,
                "poster_url": poster_url,
                "width": str(video.get("width") or ""),
                "height": str(video.get("height") or ""),
                "duration_seconds": duration_seconds,
                "aria_label": str(video.get("aria_label") or ""),
                "refs": related_refs,
                "local_paths": local_paths,
                "size_cap_bytes": X_VIDEO_MAX_BYTES,
                "source_provenance": source_provenance,
            }
            out.append(
                base_record(
                    "x",
                    source_record_id=f"{status_id}:video:{short_hash(video_src or poster_url or index)}",
                    title="X video",
                    summary=" · ".join(part for part in (f"{duration_seconds}s" if duration_seconds else "", str(video.get("width") or ""), str(video.get("height") or "")) if part) or "video metadata",
                    source_system=post_source_system,
                    source_table="twit.video_refs",
                    source_path=local_paths[0] if local_paths else str(R.TWIT_DB),
                    event_at=event_at,
                    captured_at=str(row["first_seen_at"] or event_at),
                    row_type="video",
                    source_lane_id=post_source_lane_id,
                    source_provider=post_source_provider,
                    metadata=video_metadata,
                    parent_source_record_id=status_id,
                    parent_title=parent_title,
                    parent_summary=parent_summary,
                    parent_metadata=metadata,
                    parent_content_hash=parent_hash,
                    content_hash=short_hash(video_metadata),
                    child_extra={"source_artifact_path": local_paths[0] if local_paths else ""},
                )
            )
        for comment in comments:
            comment_text = str(comment.get("text") or "")
            comment_id = str(comment.get("id") or comment.get("reply_hash") or short_hash(comment.get("comment_url") or comment_text))
            is_self_reply = str(comment.get("author_handle") or "") == str(row.get("author_handle") or "") and bool(row.get("author_handle"))
            comment_raw = x_json(comment.get("raw_json"), {})
            comment_raw = comment_raw if isinstance(comment_raw, dict) else {}
            comment_images = x_raw_images(comment_raw)
            comment_videos = x_raw_videos(comment_raw)
            comment_media_refs = (
                x_download_image_refs(f"{status_id}-c{short_hash(comment_id)[:10]}", comment_images)
                if comment_images
                else []
            )
            comment_metadata = {
                "status_id": status_id,
                "parent_status_id": status_id,
                "comment_id": comment_id,
                "comment_url": comment.get("comment_url"),
                "reply_hash": comment.get("reply_hash"),
                "author_handle": comment.get("author_handle"),
                "author_name": comment.get("author_name"),
                "is_self_reply": 1 if is_self_reply else 0,
                "content_type": "self_thread" if is_self_reply else "reply_comment",
                "content_type_id": X_CONTENT_TYPE_IDS["self_thread"] if is_self_reply else "row_type:comment",
                "text_chars": len(comment_text),
                "text_sha256": sha_text(comment_text) if comment_text else "",
                "preview": x_preview(comment_text, 180),
                "nsfw_candidate": int(comment.get("nsfw_candidate") or 0),
                "tags": R._json_list(comment.get("tags_json")),
                "image_count": len(comment_images),
                "video_count": len(comment_videos),
                "media_refs": comment_media_refs,
                "video_refs": x_video_refs(comment_videos) if comment_videos else [],
            }
            out.append(
                base_record(
                    "x",
                    source_record_id=f"{status_id}:comment:{comment_id}",
                    title=f"{comment.get('author_handle') or 'X'} reply",
                    summary=x_preview(comment_text, 220) or "X reply",
                    source_system="x_scraper",
                    source_table="twit.comments",
                    source_path=str(R.TWIT_DB),
                    event_at=str(comment.get("latest_timestamp") or comment.get("first_seen_at") or event_at),
                    captured_at=str(comment.get("first_seen_at") or event_at),
                    row_type="comment",
                    source_lane_id="x_scraper",
                    source_provider="twit_db",
                    source_event_id=str(comment.get("reply_hash") or comment_id),
                    metadata=comment_metadata,
                    parent_source_record_id=status_id,
                    parent_title=parent_title,
                    parent_summary=parent_summary,
                    parent_metadata=metadata,
                    parent_content_hash=parent_hash,
                    content_hash=short_hash({"row_type": "comment", "comment_id": comment_id, "text": sha_text(comment_text), "metadata": comment_metadata}),
                    child_extra={"comments_text": comment_text},
                )
            )
            for ref in comment_media_refs:
                if not ref.get("path"):
                    continue
                comment_image_metadata = {
                    "status_id": status_id,
                    "parent_status_id": status_id,
                    "comment_id": comment_id,
                    "comment_author": comment.get("author_handle"),
                    "media_ref": ref,
                    "source_url": str(ref.get("source_url") or ""),
                    "path": str(ref.get("path") or ""),
                    "storage": str(ref.get("storage") or ""),
                    "exists": bool(ref.get("exists")),
                    "alt": str(ref.get("alt") or ""),
                }
                out.append(
                    base_record(
                        "x",
                        source_record_id=f"{status_id}:comment:{comment_id}:image:{short_hash(ref.get('source_url') or ref.get('path'))}",
                        title="X comment image",
                        summary=f"image in reply by {comment.get('author_handle') or 'unknown'}",
                        source_system="x_scraper",
                        source_table="twit.comment_versions",
                        source_path=str(ref.get("path") or R.TWIT_DB),
                        event_at=str(comment.get("latest_timestamp") or comment.get("first_seen_at") or event_at),
                        captured_at=str(comment.get("first_seen_at") or event_at),
                        row_type="image",
                        source_lane_id="x_scraper",
                        source_provider="twit_db",
                        metadata=comment_image_metadata,
                        parent_source_record_id=status_id,
                        parent_title=parent_title,
                        parent_summary=parent_summary,
                        parent_metadata=metadata,
                        parent_content_hash=parent_hash,
                        content_hash=short_hash(comment_image_metadata),
                        child_extra={"source_artifact_path": str(ref.get("path") or "")},
                    )
                )
        for shot in screenshots:
            ref = x_screenshot_ref(shot)
            shot_id = str(shot.get("id") or ref.get("sha256") or short_hash(ref.get("path")))
            shot_metadata = {
                "status_id": status_id,
                "parent_status_id": status_id,
                "content_type": "image",
                "content_type_id": X_CONTENT_TYPE_IDS["image"],
                "media_ref": ref,
                "storage_status": "present" if ref["exists"] else "path_missing",
            }
            out.append(
                base_record(
                    "x",
                    source_record_id=f"{status_id}:screenshot:{shot_id}",
                    title="X screenshot",
                    summary=f"{ref['width']}x{ref['height']} image" if ref["width"] else "X screenshot",
                    source_system="x_scraper",
                    source_table="twit.post_screenshots",
                    source_path=str(ref["path"] or R.TWIT_DB),
                    event_at=str(shot.get("captured_at") or event_at),
                    captured_at=str(shot.get("captured_at") or event_at),
                    row_type="screenshot",
                    source_lane_id="x_scraper",
                    source_provider="twit_db",
                    metadata=shot_metadata,
                    parent_source_record_id=status_id,
                    parent_title=parent_title,
                    parent_summary=parent_summary,
                    parent_metadata=metadata,
                    parent_content_hash=parent_hash,
                    content_hash=short_hash({"row_type": "screenshot", "shot": ref}),
                )
            )
        emitted_repo_keys: set[str] = set()
        for url in urls[:40]:
            if x_is_x_url(url):
                continue
            domain = x_domain(url)
            repo_match = X_GITHUB_RE.search(url)
            content_type = "github_repo" if repo_match else "link"
            link_metadata = {
                "status_id": status_id,
                "parent_status_id": status_id,
                "content_type": content_type,
                "content_type_id": X_CONTENT_TYPE_IDS[content_type],
                "url": url,
                "domain": domain,
            }
            if repo_match:
                link_metadata.update({"github_owner": repo_match.group(1), "github_repo": repo_match.group(2).rstrip(".")})
            out.append(
                base_record(
                    "x",
                    source_record_id=f"{status_id}:link:{short_hash(url)}",
                    title=f"{content_type.replace('_', ' ')} · {domain or 'link'}",
                    summary=url[:300],
                    source_system="x_scraper",
                    source_table="twit.link_refs",
                    source_path=str(R.TWIT_DB),
                    event_at=event_at,
                    captured_at=str(row["first_seen_at"] or event_at),
                    row_type="media_ref",
                    source_lane_id="x_scraper",
                    source_provider="twit_db",
                    metadata=link_metadata,
                    parent_source_record_id=status_id,
                    parent_title=parent_title,
                    parent_summary=parent_summary,
                    parent_metadata=metadata,
                    parent_content_hash=parent_hash,
                    content_hash=short_hash(link_metadata),
                )
            )
            if repo_match:
                owner = repo_match.group(1)
                repo_name = repo_match.group(2).rstrip(".")
                repo_url = _x_repo_url(owner, repo_name)
                repo_key = x_repo_key(owner, repo_name)
                if repo_key in emitted_repo_keys:
                    continue
                emitted_repo_keys.add(repo_key)
                snapshot = repo_snapshots.get(repo_key, {}) if isinstance(repo_snapshots, Mapping) else {}
                repo_metadata = {
                    "status_id": status_id,
                    "parent_status_id": status_id,
                    "url": repo_url,
                    "domain": domain,
                    "owner": owner,
                    "repo": repo_name,
                    "repo_key": repo_key,
                }
                out.append(
                    base_record(
                        "x",
                        source_record_id=f"{status_id}:github-repo:{short_hash(repo_url)}",
                        title=f"GitHub repo · {owner}/{repo_name}",
                        summary=repo_url,
                        source_system="x_scraper",
                        source_table="twit.github_repo_refs",
                        source_path=str(R.TWIT_DB),
                        event_at=event_at,
                        captured_at=str(row["first_seen_at"] or event_at),
                        row_type="github_repo",
                        source_lane_id="x_scraper",
                        source_provider="twit_db",
                        metadata=repo_metadata,
                        parent_source_record_id=status_id,
                        parent_title=parent_title,
                        parent_summary=parent_summary,
                        parent_metadata=metadata,
                        parent_content_hash=parent_hash,
                        content_hash=short_hash(repo_metadata),
                    )
                )
                snapshot_metadata = {
                    "status_id": status_id,
                    "parent_status_id": status_id,
                    "url": repo_url,
                    "repo_key": repo_key,
                    "snapshot": snapshot if snapshot else {"fetch_status": "pending_fetch", "repo_url": repo_url},
                    "snapshot_source": str(X_LINK_SNAPSHOTS if snapshot else R.TWIT_DB),
                }
                out.append(
                    base_record(
                        "x",
                        source_record_id=f"{status_id}:repo-snapshot:{short_hash(repo_url)}",
                        title=f"Repo snapshot · {owner}/{repo_name}",
                        summary=str(snapshot.get("description") or snapshot.get("fetch_status") or repo_url)[:500] if isinstance(snapshot, Mapping) else repo_url,
                        source_system="x_scraper",
                        source_table="x.enrichment.github_repo_snapshot",
                        source_path=str(X_LINK_SNAPSHOTS if snapshot else R.TWIT_DB),
                        event_at=event_at,
                        captured_at=str(snapshot.get("fetched_at") or row["first_seen_at"] or event_at) if isinstance(snapshot, Mapping) else str(row["first_seen_at"] or event_at),
                        row_type="repo_snapshot",
                        source_lane_id="x_scraper",
                        source_provider="github_api_or_http",
                        metadata=snapshot_metadata,
                        parent_source_record_id=status_id,
                        parent_title=parent_title,
                        parent_summary=parent_summary,
                        parent_metadata=metadata,
                        parent_content_hash=parent_hash,
                        content_hash=short_hash(snapshot_metadata),
                    )
                )
            else:
                snapshot = page_snapshots.get(url, {}) if isinstance(page_snapshots, Mapping) else {}
                page_metadata = {
                    "status_id": status_id,
                    "parent_status_id": status_id,
                    "url": url,
                    "domain": domain,
                }
                out.append(
                    base_record(
                        "x",
                        source_record_id=f"{status_id}:external-page:{short_hash(url)}",
                        title=f"External page · {domain or 'link'}",
                        summary=url[:300],
                        source_system="x_scraper",
                        source_table="twit.external_page_refs",
                        source_path=str(R.TWIT_DB),
                        event_at=event_at,
                        captured_at=str(row["first_seen_at"] or event_at),
                        row_type="external_page",
                        source_lane_id="x_scraper",
                        source_provider="twit_db",
                        metadata=page_metadata,
                        parent_source_record_id=status_id,
                        parent_title=parent_title,
                        parent_summary=parent_summary,
                        parent_metadata=metadata,
                        parent_content_hash=parent_hash,
                        content_hash=short_hash(page_metadata),
                    )
                )
                snapshot_metadata = {
                    "status_id": status_id,
                    "parent_status_id": status_id,
                    "url": url,
                    "domain": domain,
                    "snapshot": snapshot if snapshot else {"fetch_status": "pending_fetch", "url": url},
                    "snapshot_source": str(X_LINK_SNAPSHOTS if snapshot else R.TWIT_DB),
                }
                out.append(
                    base_record(
                        "x",
                        source_record_id=f"{status_id}:page-snapshot:{short_hash(url)}",
                        title=f"Page snapshot · {domain or 'link'}",
                        summary=str(snapshot.get("title") or snapshot.get("description") or snapshot.get("fetch_status") or url)[:500] if isinstance(snapshot, Mapping) else url[:300],
                        source_system="x_scraper",
                        source_table="x.enrichment.page_snapshot",
                        source_path=str(X_LINK_SNAPSHOTS if snapshot else R.TWIT_DB),
                        event_at=event_at,
                        captured_at=str(snapshot.get("fetched_at") or row["first_seen_at"] or event_at) if isinstance(snapshot, Mapping) else str(row["first_seen_at"] or event_at),
                        row_type="page_snapshot",
                        source_lane_id="x_scraper",
                        source_provider="http_metadata",
                        metadata=snapshot_metadata,
                        parent_source_record_id=status_id,
                        parent_title=parent_title,
                        parent_summary=parent_summary,
                        parent_metadata=metadata,
                        parent_content_hash=parent_hash,
                        content_hash=short_hash(snapshot_metadata),
                    )
                )
        if image_signal["present"] and not screenshots:
            signal_metadata = {
                "status_id": status_id,
                "parent_status_id": status_id,
                "content_type": "image",
                "content_type_id": X_CONTENT_TYPE_IDS["image"],
                "signals": image_signal["signals"],
                "capture_status": "needs_dom_image_download",
            }
            out.append(
                base_record(
                    "x",
                    source_record_id=f"{status_id}:image-signal",
                    title="X image signal",
                    summary=", ".join(image_signal["signals"]),
                    source_system="x_scraper",
                    source_table="twit.image_signals",
                    source_path=str(R.TWIT_DB),
                    event_at=event_at,
                    captured_at=str(row["first_seen_at"] or event_at),
                    row_type="media_ref",
                    source_lane_id="x_scraper",
                    source_provider="twit_db",
                    metadata=signal_metadata,
                    parent_source_record_id=status_id,
                    parent_title=parent_title,
                    parent_summary=parent_summary,
                    parent_metadata=metadata,
                    parent_content_hash=parent_hash,
                    content_hash=short_hash(signal_metadata),
                )
            )
        if video_signal["present"]:
            video_metadata = {
                "status_id": status_id,
                "parent_status_id": status_id,
                "content_type": "video_presence",
                "content_type_id": X_CONTENT_TYPE_IDS["video_presence"],
                "signals": video_signal["signals"],
                "capture_status": "needs_video_size_cap_policy",
            }
            out.append(
                base_record(
                    "x",
                    source_record_id=f"{status_id}:video-presence",
                    title="X video presence",
                    summary=", ".join(video_signal["signals"]),
                    source_system="x_scraper",
                    source_table="twit.video_signals",
                    source_path=str(R.TWIT_DB),
                    event_at=event_at,
                    captured_at=str(row["first_seen_at"] or event_at),
                    row_type="media_ref",
                    source_lane_id="x_scraper",
                    source_provider="twit_db",
                    metadata=video_metadata,
                    parent_source_record_id=status_id,
                    parent_title=parent_title,
                    parent_summary=parent_summary,
                    parent_metadata=metadata,
                    parent_content_hash=parent_hash,
                    content_hash=short_hash(video_metadata),
                )
            )
        metric_metadata = {
            "status_id": status_id,
            "parent_status_id": status_id,
            "content_type": "local_metrics",
            "post_chars": len(post_text),
            "comment_count": int(row["comment_count"] or 0),
            "self_reply_count": int(row.get("self_reply_count") or 0),
            "link_count": len(urls),
            "github_repo_count": len(github_repos),
            "screenshot_count": len(screenshots),
            "downloaded_image_count": len([ref for ref in media_refs if ref.get("storage") == "downloaded_image"]),
            "video_ref_count": len(raw_videos),
            "has_image_signal": 1 if image_signal["present"] else 0,
            "has_video_signal": 1 if video_signal["present"] else 0,
        }
        projection = build_x_compressed_projection(
            status_id=status_id,
            post_text=post_text,
            author_handle=str(row.get("author_handle") or ""),
            author_name=str(row.get("author_name") or ""),
            post_url=str(row.get("post_url") or ""),
            posted_at=event_at,
            captured_at=str(row["first_seen_at"] or event_at),
            comments=comments,
            media_refs=media_refs,
            urls=urls,
            github_repos=github_repos,
            domains=domains,
            metrics=metric_metadata,
            content_types=content_types,
        )
        projection_metadata = projection.get("metadata") if isinstance(projection.get("metadata"), Mapping) else metadata
        projection_metadata = {
            **dict(projection_metadata),
            "version_source": source_provenance["version_source"],
            "source_lane_id": post_source_lane_id,
            "source_provider": post_source_provider,
            "source_provenance": source_provenance,
        }
        projection_title = str(projection.get("title") or parent_title)
        projection_summary = str(projection.get("summary") or parent_summary)
        projection_hash = short_hash(projection_metadata)
        projection_metadata_json = projection_json_text(projection_metadata)
        for pending in out[out_start:]:
            if pending.get("table") == "x" and pending.get("parent_source_record_id") == status_id:
                pending["parent_title"] = projection_title
                pending["parent_summary"] = projection_summary
                pending["parent_metadata_json"] = projection_metadata_json
                pending["parent_content_hash"] = projection_hash
        out.append(
            base_record(
                "x",
                source_record_id=f"{status_id}:metric:local",
                title="X local metrics",
                summary=f"{metric_metadata['comment_count']} replies · {metric_metadata['link_count']} links · {metric_metadata['screenshot_count']} screenshots",
                source_system="x_scraper",
                source_table="twit.local_metrics",
                source_path=str(R.TWIT_DB),
                event_at=event_at,
                captured_at=str(row["first_seen_at"] or event_at),
                row_type="metric",
                source_lane_id="x_scraper",
                source_provider="twit_db",
                metadata=metric_metadata,
                parent_source_record_id=status_id,
                parent_title=projection_title,
                parent_summary=projection_summary,
                parent_metadata=projection_metadata,
                parent_content_hash=projection_hash,
                content_hash=short_hash(metric_metadata),
            )
        )
    return out


def adapter_switchboard() -> list[dict[str, Any]]:
    rows = R._switchboard_markdown_task_sections(R.SWITCHBOARD_TASKS_COMPLETED_MD)
    out = []
    for index, row in enumerate(rows):
        source_id = str(row.get("source_id") or f"tasks-completed:{index + 1}")
        body = R._clean_text(row.get("body"))
        summary = R._clean_text(row.get("summary")) or body[:1000]
        metadata = {k: v for k, v in row.items() if k != "body"}
        if body:
            metadata["body_snippet"] = body[:4000]
        metadata["product_projection_exists"] = True
        metadata["projection_contract"] = "switchboard_task_to_palimpsest_father"
        out.append(
            base_record(
                "switchboard",
                source_record_id=source_id,
                title=str(row.get("title") or "Switchboard task ledger section"),
                summary=summary,
                source_system="switchboard_task_ledger",
                source_table="tasks-completed.md",
                source_path=str(R.SWITCHBOARD_TASKS_COMPLETED_MD),
                event_at=str(row.get("timestamp") or ""),
                row_type="task",
                source_lane_id="switchboard_task_ledger",
                source_provider="tasks-completed.md",
                metadata=metadata,
            )
        )
    return out


def adapter_agentops() -> list[dict[str, Any]]:
    docs = []
    docs.extend(R._agent_ops_manager_search_documents())
    docs.extend(R._agent_ops_canonical_search_documents())
    docs.extend(R._agent_ops_proof_search_documents())
    docs.extend(R._agent_ops_timestamp_search_documents())
    out = []
    for doc in docs:
        source_id = str(doc.get("source_record_id") or doc.get("doc_id") or doc.get("title") or "")
        if not source_id:
            continue
        metadata = safe_metadata(doc.get("metadata", {}) if isinstance(doc.get("metadata"), Mapping) else doc)
        out.append(
            base_record(
                "agentops",
                source_record_id=source_id,
                title=str(doc.get("title") or source_id),
                summary=str(doc.get("summary") or ""),
                source_system="agent_ops",
                source_table=str(doc.get("source_ref") or "agent_ops_metadata"),
                source_path=str(doc.get("source_path") or ""),
                event_at=str(doc.get("event_at") or doc.get("event_date") or ""),
                row_type=str(doc.get("kind") or "note"),
                source_lane_id=str(doc.get("lane_key") or "canonical_editor"),
                source_provider="agent_ops",
                metadata=metadata,
            )
        )
    return out


def adapter_maps() -> list[dict[str, Any]]:
    path = R.PRATIKR_PUBLIC_DATA_ROOT / "maps-annotations.json"
    payload = load_json(path, {})
    rows = payload.get("items", []) if isinstance(payload, dict) else []
    out = []
    for index, item in enumerate(rows):
        if not isinstance(item, dict):
            continue
        source_id = R._clean_text(item.get("id")) or f"map-{index + 1:03d}"
        public_src = R._clean_text(item.get("publicSrc"))
        summary = R._clean_text(item.get("subject")) or R._clean_text(item.get("notes")) or "Collected map signal."
        out.append(
            base_record(
                "maps",
                source_record_id=source_id,
                title=R._clean_text(item.get("title")) or f"Map visual reference {index + 1}",
                summary=summary,
                source_system="pratikr_public_data",
                source_table="maps-annotations.json",
                source_path=str(path),
                event_at=R._date_from_slug(R._clean_text(item.get("filename")) or public_src),
                row_type="map",
                source_lane_id="pratikr_public_data",
                source_provider="maps-annotations.json",
                metadata=item,
            )
        )
    return out


def adapter_charts() -> list[dict[str, Any]]:
    path = R.PRATIKR_PUBLIC_DATA_ROOT / "charts-annotations.json"
    payload = load_json(path, {})
    rows = payload.get("items", []) if isinstance(payload, dict) else []
    out = []
    for index, item in enumerate(rows):
        if not isinstance(item, dict):
            continue
        source_id = R._clean_text(item.get("id")) or f"chart-{index + 1:03d}"
        out.append(
            base_record(
                "charts",
                source_record_id=source_id,
                title=R._clean_text(item.get("title")) or R._clean_text(item.get("fileName")) or f"Chart visual reference {index + 1}",
                summary=R._clean_text(item.get("summary")) or "Collected chart signal.",
                source_system="pratikr_public_data",
                source_table="charts-annotations.json",
                source_path=str(path),
                event_at=R._clean_text(item.get("capturedAt")) or R._date_from_slug(R._clean_text(item.get("fileName")) or R._clean_text(item.get("publicSrc"))),
                row_type="chart",
                source_lane_id="pratikr_public_data",
                source_provider="charts-annotations.json",
                metadata=item,
            )
        )
    return out


def adapter_articles() -> list[dict[str, Any]]:
    out = []
    for index, item in enumerate(R._parse_pratikr_articles()):
        source_id = R._clean_text(item.get("url")) or R._clean_text(item.get("title")) or f"article-{index + 1:03d}"
        out.append(
            base_record(
                "articles",
                source_record_id=source_id,
                title=R._clean_text(item.get("title")) or f"Article {index + 1}",
                summary=R._clean_text(item.get("excerpt")) or "Article metadata.",
                source_system="pratikr_public_data",
                source_table="articles.ts",
                source_path=str(R.PRATIKR_ARTICLES_PATH),
                event_at=R._clean_text(item.get("date")),
                row_type="article",
                source_lane_id="pratikr_public_data",
                source_provider="articles.ts",
                metadata=item,
            )
        )
    feed_path = R.PRATIKR_PUBLIC_DATA_ROOT / "public-suite-feed.json"
    payload = load_json(feed_path, {})
    if isinstance(payload, dict):
        section_specs = {
            "timeline": "date",
            "education": "year",
            "proofItems": "year",
            "resumeHighlights": "year",
            "lifeTracks": "",
            "suiteLanes": "",
            "projects": "date",
        }
        for section, date_key in section_specs.items():
            rows = payload.get(section, [])
            if not isinstance(rows, list):
                continue
            for index, item in enumerate(rows):
                if not isinstance(item, dict):
                    continue
                source_id = f"{section}:{R._clean_text(item.get('id')) or index + 1}"
                event_at = R._clean_text(item.get(date_key)) if date_key else ""
                if event_at and len(event_at) == 4 and event_at.isdigit():
                    event_at = f"{event_at}-01-01"
                out.append(
                    base_record(
                        "articles",
                        source_record_id=source_id,
                        title=R._clean_text(item.get("title") or item.get("name")) or source_id,
                        summary=R._clean_text(item.get("publicSummary") or item.get("summary") or item.get("detail")) or "Public Suite feed item.",
                        source_system="pratikr_public_data",
                        source_table="public-suite-feed.json",
                        source_path=str(feed_path),
                        event_at=event_at,
                        row_type="article",
                        source_lane_id="pratikr_public_data",
                        source_provider="public-suite-feed.json",
                        metadata={"section": section, **item},
                    )
                )
    return out


def adapter_youtube() -> list[dict[str, Any]]:
    path = R.PRATIKR_PUBLIC_DATA_ROOT / "youtube-videos.json"
    payload = load_json(path, {})
    rows = payload.get("items", []) if isinstance(payload, dict) else []
    out = []
    for index, item in enumerate(rows):
        if not isinstance(item, dict):
            continue
        source_id = R._clean_text(item.get("id")) or f"youtube-{index + 1:03d}"
        out.append(
            base_record(
                "youtube",
                source_record_id=source_id,
                title=R._clean_text(item.get("title")) or f"YouTube video {index + 1}",
                summary=R._clean_text(item.get("annotation")) or "YouTube video metadata.",
                source_system="pratikr_public_data",
                source_table="youtube-videos.json",
                source_path=str(path),
                event_at=R._date_from_public_text(R._clean_text(item.get("publishedText"))),
                row_type="video",
                source_lane_id="youtube",
                source_provider="youtube-videos.json",
                metadata=item,
            )
        )
    return out


def _gzip_jsonl_rows(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    try:
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            for line in handle:
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(row, dict):
                    rows.append(row)
    except EOFError:
        return rows
    return rows


def _gmail_internal_date(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        return datetime.fromtimestamp(int(text) / 1000, UTC).isoformat()
    except (TypeError, ValueError, OSError):
        return ""


def adapter_google() -> list[dict[str, Any]]:
    path = ROOT / "data" / "children" / "google" / "runtime" / "google-api-inventory.json"
    payload = load_json(path, {})
    if not isinstance(payload, dict) or not payload:
        raise SyncBlocked("blocked_no_source_rows: google-api-inventory.json not found")
    out: list[dict[str, Any]] = []
    collected_at = str(payload.get("collected_at") or payload.get("generated_at") or utc_now())
    calls = payload.get("calls") if isinstance(payload.get("calls"), Mapping) else {}
    for call_name, call_payload in calls.items():
        call = call_payload if isinstance(call_payload, Mapping) else {}
        data = call.get("data") if isinstance(call.get("data"), Mapping) else {}
        service_name = str(call_name).split("_", 1)[0] or "google"
        items = data.get("items") if isinstance(data.get("items"), list) else []
        native_id = str(data.get("id") or data.get("emailAddress") or data.get("resourceName") or call_name)
        metadata = {
            "schema": "suite_google_inventory_receipt_v1",
            "service": service_name,
            "call_name": str(call_name),
            "ok": bool(call.get("ok")),
            "status": call.get("status"),
            "item_count": len(items),
            "scopes_requested": payload.get("scopes_requested") or [],
            "service_payload": safe_metadata(dict(data)),
        }
        source_record_id = f"google:{service_name}:inventory:{call_name}:{native_id}"
        out.append(
            base_record(
                "google",
                source_record_id=source_record_id,
                title=f"Google {call_name} inventory",
                summary=f"{service_name} API receipt: {len(items)} sampled items" if items else f"{service_name} API receipt",
                source_system="google",
                source_table="google-api-inventory.json",
                source_path=str(path),
                event_at=collected_at,
                captured_at=collected_at,
                row_type="service_item" if call.get("ok") else "sync_run",
                source_lane_id=f"{service_name}_api",
                source_provider="googleapis",
                metadata=metadata,
                child_extra={
                    "service_name": str(service_name),
                    "google_object_type": str(call_name),
                    "native_object_id": native_id,
                    "version_id": short_hash(metadata),
                    "credential_profile_id": "",
                    "canonical_child_table": "",
                    "canonical_child_id": "",
                    "canonical_palimpsest_id": "",
                    "permission_state": "oauth_readonly" if call.get("ok") else "error",
                    "takeout_export_id": "",
                    "takeout_path": "",
                },
            )
        )
    out.append(
        base_record(
            "google",
            source_record_id="google:inventory:summary",
            title="Google API inventory",
            summary="Google source inventory receipt",
            source_system="google",
            source_table="google-api-inventory.json",
            source_path=str(path),
            event_at=collected_at,
            captured_at=collected_at,
            row_type="sync_run",
            source_lane_id="google_oauth_inventory",
            source_provider="googleapis",
            metadata=safe_metadata(payload),
            child_extra={
                "service_name": "google",
                "google_object_type": "sync_run",
                "native_object_id": "summary",
                "version_id": short_hash(payload),
                "permission_state": "oauth_readonly",
            },
        )
    )
    return out


def adapter_gmail() -> list[dict[str, Any]]:
    path = ROOT / "data" / "children" / "google" / "runtime" / "gmail" / "gmail-messages.jsonl.gz"
    rows = _gzip_jsonl_rows(path)
    if not rows:
        raise SyncBlocked("blocked_no_source_rows: gmail-messages.jsonl.gz has no pulled message rows")
    out: list[dict[str, Any]] = []
    for index, item in enumerate(rows):
        msg_id = str(item.get("id") or "").strip()
        if not msg_id:
            continue
        headers = item.get("headers") if isinstance(item.get("headers"), Mapping) else {}
        subject = str(headers.get("Subject") or "").strip()
        from_email = str(headers.get("From") or "").strip()
        to_email = str(headers.get("To") or "").strip()
        event_at = _gmail_internal_date(item.get("internalDate")) or str(headers.get("Date") or "")
        labels = item.get("labelIds") if isinstance(item.get("labelIds"), list) else []
        snippet = str(item.get("snippet") or "")
        metadata = {
            "schema": "suite_gmail_message_child_v1",
            "gmail": {
                "id": msg_id,
                "threadId": str(item.get("threadId") or ""),
                "historyId": str(item.get("historyId") or ""),
                "labelIds": labels,
                "headers": safe_metadata(dict(headers)),
                "attachment_count": int(item.get("attachment_count") or 0),
                "attachments": safe_metadata({"items": item.get("attachments") or []}).get("items", []),
                "snippet": snippet,
            },
            "google_cross_child": {
                "source_child_table": "google",
                "source_lane_id": "gmail_api",
                "source_record_id": f"google:gmail:gmail_api:{msg_id}",
            },
        }
        out.append(
            base_record(
                "gmail",
                source_record_id=f"gmail:{msg_id}",
                title=subject or f"Gmail message {index + 1}",
                summary=snippet or f"From {from_email}",
                source_system="google",
                source_table="gmail-messages.jsonl.gz",
                source_path=str(path),
                event_at=event_at,
                captured_at=utc_now(),
                row_type="message",
                source_lane_id="gmail_api",
                source_provider="gmail.googleapis.com",
                metadata=metadata,
                child_extra={
                    "gmail_message_id": msg_id,
                    "gmail_thread_id": str(item.get("threadId") or ""),
                    "gmail_history_id": str(item.get("historyId") or ""),
                    "internal_date_ms": str(item.get("internalDate") or ""),
                    "from_email": from_email[:500],
                    "to_email": to_email[:500],
                    "subject": subject[:500],
                    "label_ids_json": json_text(labels),
                    "attachment_count": int(item.get("attachment_count") or 0),
                    "size_estimate": int(item.get("sizeEstimate") or 0),
                    "cleanup_state": "unreviewed",
                },
            )
        )
    return out


def adapter_notes() -> list[dict[str, Any]]:
    raise SyncBlocked("blocked_no_source_rows: no notes OCR source rows found")


def adapter_media() -> list[dict[str, Any]]:
    rows = list(iter_jsonl(R.MEDIA_INDEX))
    out = []
    for entry in rows:
        media_id = str(entry.get("id") or "")
        if not media_id:
            continue
        metadata = safe_metadata(entry)
        out.append(
            base_record(
                "media",
                source_record_id=media_id,
                title=str(entry.get("title") or f"media {media_id}"),
                summary=f"{entry.get('media_type', 'image')} {entry.get('image_width', 0)}x{entry.get('image_height', 0)}",
                source_system="media_library",
                source_table="media-index.jsonl",
                source_path=str(R.MEDIA_INDEX),
                event_at=str(entry.get("happened_at") or ""),
                captured_at=str(entry.get("captured_at") or ""),
                row_type=str(entry.get("row_type") or entry.get("media_type") or "media"),
                source_lane_id=str(entry.get("source_lane_id") or "media_library"),
                source_provider=str(entry.get("source_provider") or "media-index.jsonl"),
                metadata=metadata,
                child_extra={
                    "original_path": str(entry.get("original_path") or ""),
                    "stored_path": str(entry.get("stored_path") or ""),
                    "media_type": str(entry.get("media_type") or ""),
                    "mime_type": str(entry.get("mime_type") or ""),
                    "image_sha256": str(entry.get("image_sha256") or ""),
                    "image_width": int(entry.get("image_width") or 0),
                    "image_height": int(entry.get("image_height") or 0),
                    "original_size_bytes": int(entry.get("original_size_bytes") or 0),
                    "stored_size_bytes": int(entry.get("stored_size_bytes") or 0),
                    "compressed": int(bool(entry.get("compressed"))),
                },
            )
        )
    return out


def adapter_communications() -> list[dict[str, Any]]:
    rows = list(iter_jsonl(R.MATRIX_EVENTS_INDEX))
    out = []
    for entry in rows:
        source_id = str(entry.get("id") or entry.get("event_id") or entry.get("eventId") or "").strip()
        if not source_id:
            continue
        message_type = str(entry.get("message_type") or entry.get("msgtype") or entry.get("event_type") or "m.room.message")
        media_items = entry.get("media_items") if isinstance(entry.get("media_items"), list) else []
        media_count = int(entry.get("media_count") or len(media_items) or 0)
        body_text = str(entry.get("transcript_text") or entry.get("body") or entry.get("formatted_body") or entry.get("summary") or "").strip()
        summary = body_text[:1000] if body_text else f"{message_type} event"
        metadata = safe_metadata(
            {
                **entry,
                "source_ref_id": "source_palimpsest_matrix_element_001",
                "source_tool": "matrix_element",
                "event_id": source_id,
                "body": entry.get("body") or body_text,
                "formatted_body": entry.get("formatted_body") or "",
                "transcript_text": entry.get("transcript_text") or "",
                "media_count": media_count,
            }
        )
        out.append(
            base_record(
                "communications",
                source_record_id=source_id,
                title=" · ".join(part for part in (str(entry.get("sender") or ""), message_type, source_id[-8:]) if part),
                summary=summary,
                source_system="matrix_element",
                source_table="matrix-events.jsonl",
                source_path=str(R.MATRIX_EVENTS_INDEX),
                event_at=str(entry.get("happened_at") or entry.get("origin_server_ts_iso") or entry.get("sent_at") or ""),
                captured_at=str(entry.get("captured_at") or ""),
                row_type="message",
                source_lane_id="matrix_element",
                source_provider="matrix-events.jsonl",
                metadata=metadata,
                content_hash=short_hash({"source_id": source_id, "summary": summary, "body_text": body_text, "media_count": media_count, "summary_strategy": "body_or_transcript_v1"}),
                child_extra={
                    "conversation_id": str(entry.get("conversation_id") or entry.get("room_id") or entry.get("roomId") or ""),
                    "room_id": str(entry.get("room_id") or entry.get("roomId") or ""),
                    "event_id": source_id,
                    "sender": str(entry.get("sender") or entry.get("from") or ""),
                    "message_type": message_type,
                    "body_format": str(entry.get("body_format") or entry.get("format") or "plain"),
                    "media_count": media_count,
                    "has_media": 1 if media_count else 0,
                    "transcription_status": str(entry.get("transcription_status") or "not_applicable"),
                    "voice_note_status": str(entry.get("voice_note_status") or "not_applicable"),
                },
            )
        )
    return out


def money_to_paise(value: Any) -> int:
    if value in (None, ""):
        return 0
    try:
        return int(round(float(value) * 100))
    except (TypeError, ValueError):
        return 0


def json_dict(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if not value:
        return {}
    try:
        payload = json.loads(str(value))
    except json.JSONDecodeError:
        return {}
    return payload if isinstance(payload, dict) else {}


def finance_event_at(finance_date: str, raw: Mapping[str, Any]) -> str:
    time_text = str(raw.get("time_text") or "").strip()
    if not time_text:
        return finance_date
    date_text = str(raw.get("date_text") or finance_date[:10] or "").strip()
    candidates = [
        ("%b %d, %Y %I:%M %p", f"{date_text} {time_text}"),
        ("%Y-%m-%d %I:%M %p", f"{finance_date[:10]} {time_text}"),
        ("%d-%m-%Y %I:%M %p", f"{date_text} {time_text}"),
    ]
    for fmt, value in candidates:
        try:
            parsed = datetime.strptime(value, fmt)
        except ValueError:
            continue
        return parsed.replace(tzinfo=R.LOCAL_TZ).isoformat()
    return finance_date


def finance_source_lane(source_kind: str, extraction_tool: str) -> str:
    source = source_kind.lower()
    tool = extraction_tool.lower()
    if tool == "liteparse_v2":
        return "phonepe_liteparse" if "phonepe" in source else "unionbank_liteparse"
    if "unionbank" in source:
        return "unionbank_backfill"
    return f"{source or 'finance'}_backfill"


def adapter_finances() -> list[dict[str, Any]]:
    if not R.FINANCE_PROVIDER_DB.exists():
        raise SyncBlocked("finance provider DB missing")
    sql = """
        SELECT
            t.txn_id,
            t.user_id,
            t.account_id,
            t.statement_id,
            t.txn_date,
            t.value_date,
            t.description,
            t.debit,
            t.credit,
            t.balance,
            t.currency,
            t.ref,
            t.source_page,
            t.source_row_idx,
            t.raw,
            t.txn_key,
            t.signed_amount,
            COALESCE(t.source_kind, s.source_kind, '') AS source_kind,
            COALESCE(t.extraction_tool, s.extraction_tool, '') AS extraction_tool,
            s.filename AS statement_filename,
            s.storage_relpath,
            s.created_at AS statement_created_at
        FROM transactions t
        LEFT JOIN statements s ON s.statement_id = t.statement_id
        ORDER BY COALESCE(t.txn_date, t.value_date, s.created_at, ''), t.statement_id, t.source_row_idx, t.txn_id
    """
    with sqlite3.connect(f"file:{R.FINANCE_PROVIDER_DB.resolve()}?mode=ro", uri=True) as finance_conn:
        finance_conn.row_factory = sqlite3.Row
        rows = finance_conn.execute(sql).fetchall()
    out = []
    for row in rows:
        txn_id = str(row["txn_id"] or "")
        statement_id = str(row["statement_id"] or "")
        if not txn_id or not statement_id:
            continue
        source_kind = str(row["source_kind"] or "")
        extraction_tool = str(row["extraction_tool"] or "stored_backfill")
        lane = finance_source_lane(source_kind, extraction_tool)
        amount = row["signed_amount"]
        if amount in (None, ""):
            amount = float(row["credit"] or 0) - float(row["debit"] or 0)
        amount_paise = money_to_paise(amount)
        balance_paise = money_to_paise(row["balance"])
        finance_date = str(row["txn_date"] or row["value_date"] or row["statement_created_at"] or "")
        raw = json_dict(row["raw"])
        event_at = finance_event_at(finance_date, raw)
        description = str(row["description"] or "").strip()
        ref = str(row["ref"] or "").strip()
        source_record_id = f"finance:transaction:{statement_id}:{txn_id}"
        metadata = {
            "provider_db": str(R.FINANCE_PROVIDER_DB),
            "statement_filename": str(row["statement_filename"] or ""),
            "storage_relpath": str(row["storage_relpath"] or ""),
            "source_page": int(row["source_page"] or 0),
            "source_row_idx": int(row["source_row_idx"] or 0),
            "value_date": str(row["value_date"] or ""),
            "date_text": str(raw.get("date_text") or ""),
            "time_text": str(raw.get("time_text") or ""),
            "transaction_id": str(raw.get("transaction_id") or ""),
            "utr": str(raw.get("utr") or ""),
            "direction": str(raw.get("direction") or ""),
            "debit": row["debit"],
            "credit": row["credit"],
            "backfill_only": extraction_tool != "liteparse_v2",
        }
        summary_parts = [
            finance_date[:10],
            f"{amount_paise / 100:.2f} {str(row['currency'] or 'INR')}",
            description[:160],
        ]
        if ref:
            summary_parts.append(f"ref {ref[:80]}")
        out.append(
            base_record(
                "finances",
                source_record_id=source_record_id,
                parent_source_record_id=source_record_id,
                parent_title=f"Finance transaction {finance_date[:10] or txn_id[-8:]}",
                parent_summary=" · ".join(part for part in summary_parts if part),
                title=description[:120] or f"Finance transaction {txn_id[-8:]}",
                summary=" · ".join(part for part in summary_parts if part),
                source_system="finance_liteparse" if extraction_tool == "liteparse_v2" else "finance_backfill",
                source_table="unionbank_service.transactions",
                source_path=str(R.FINANCE_PROVIDER_DB),
                event_at=event_at,
                captured_at=str(row["statement_created_at"] or ""),
                row_type="transaction",
                source_lane_id=lane,
                source_provider=extraction_tool,
                source_event_id=source_record_id,
                metadata=metadata,
                content_hash=short_hash({"txn_id": txn_id, "statement_id": statement_id, "event_at": event_at, "amount": amount_paise, "balance": balance_paise, "description": description, "ref": ref, "source_kind": source_kind, "extraction_tool": extraction_tool}),
                child_id=child_id_for("finances", source_record_id),
                child_extra={
                    "kind": "transaction",
                    "statement_id": statement_id,
                    "txn_key": str(row["txn_key"] or ""),
                    "account_id": str(row["account_id"] or ""),
                    "source_kind": source_kind,
                    "extraction_tool": extraction_tool,
                    "finance_date": finance_date[:10],
                    "amount_signed_paise": amount_paise,
                    "balance_after_paise": balance_paise,
                    "currency": str(row["currency"] or "INR"),
                    "bank_ref": ref,
                    "description_text": description,
                    "quality_state": "parsed",
                    "canonical_priority": 1 if extraction_tool == "liteparse_v2" else 0,
                },
            )
        )
    return out


ADAPTERS: dict[str, Callable[[], list[dict[str, Any]]]] = {
    "aichats": adapter_aichats,
    "x": adapter_x,
    "meetings": adapter_meetings,
    "switchboard": adapter_switchboard,
    "agentops": adapter_agentops,
    "maps": adapter_maps,
    "charts": adapter_charts,
    "articles": adapter_articles,
    "youtube": adapter_youtube,
    "google": adapter_google,
    "gmail": adapter_gmail,
    "notes": adapter_notes,
    "media": adapter_media,
    "communications": adapter_communications,
    "finances": adapter_finances,
}


def _aichat_int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _aichat_failure_line(text: str) -> str:
    for line in reversed([ln.strip() for ln in text.splitlines() if ln.strip()]):
        if line.startswith(("RuntimeError:", "ValueError:", "ERROR:", "Error:")):
            return line[:500]
    return ""


def _aichat_legacy_backfill_required(text: str) -> int:
    match = re.search(r"(\d+)\s+existing aichats rows still need broad legacy backfill", text)
    return int(match.group(1)) if match else 0


def _aichat_child_progress(child_payload: Mapping[str, Any], *, stderr_tail: str = "", returncode: int = 0) -> dict[str, Any]:
    write_counts = child_payload.get("write_counts") if isinstance(child_payload.get("write_counts"), Mapping) else {}
    runtime_ready = child_payload.get("runtime_ready") if isinstance(child_payload.get("runtime_ready"), Mapping) else {}
    before = child_payload.get("before") if isinstance(child_payload.get("before"), Mapping) else {}
    after = child_payload.get("after") if isinstance(child_payload.get("after"), Mapping) else {}
    inserted = _aichat_int(child_payload.get("inserted") or write_counts.get("insert_candidates"))
    updated = _aichat_int(child_payload.get("updated") or write_counts.get("update_candidates"))
    skipped = _aichat_int(child_payload.get("skipped") or write_counts.get("skipped_unchanged"))
    source_rows_seen = _aichat_int(child_payload.get("source_rows_seen") or write_counts.get("deduped_rows_seen"))
    legacy_backfill_required = (
        _aichat_int(runtime_ready.get("legacy_backfill_required_rows"))
        or _aichat_legacy_backfill_required(stderr_tail)
    )
    done = inserted + updated + skipped if source_rows_seen else 0
    total = source_rows_seen or legacy_backfill_required or 0
    out: dict[str, Any] = {
        "child_returncode": returncode,
        "sync_inserted": inserted,
        "sync_updated": updated,
        "sync_skipped": skipped,
        "sync_source_rows_seen": source_rows_seen,
        "sync_db_rows_before": _aichat_int(before.get("aichats")),
        "sync_db_rows_after": _aichat_int(after.get("aichats")),
        "legacy_backfill_required_rows": legacy_backfill_required,
        "done": done,
        "total": total,
    }
    error_summary = _aichat_failure_line(stderr_tail)
    if error_summary:
        out["error_summary"] = error_summary
        out["failed"] = 1
    elif returncode:
        out["error_summary"] = f"child sync exited {returncode}"
        out["failed"] = 1
    if isinstance(child_payload.get("parsed_counts"), Mapping):
        out["parsed_counts"] = dict(child_payload["parsed_counts"])
    return out


def aichat_pull_sync(web_export_dir: str, index_root: str) -> dict[str, Any]:
    started = time.perf_counter()
    python = ROOT / "runtime" / "venv" / "bin" / "python"
    child_cmd = [
        str(python if python.exists() else sys.executable),
        str(ROOT / "backend" / "children" / "aichats" / "sync.py"),
        "--web-export-dir",
        web_export_dir,
        "--json",
    ]
    cmd = [
        str(python if python.exists() else sys.executable),
        str(R.ASSISTANT_USAGE_BUILD),
            "append",
        "--web-export-dir",
        web_export_dir,
        "--index-root",
        index_root,
        "--write-private",
        "--verify",
        "--json",
    ]
    action_progress("sync child aichats", 15, lane="aichats", tool="aichats_pull")
    child_started = time.perf_counter()
    child_proc = subprocess.run(child_cmd, cwd=str(ROOT), capture_output=True, text=True)
    child_seconds = round(time.perf_counter() - child_started, 3)
    try:
        child_payload = json.loads(child_proc.stdout or "{}")
    except json.JSONDecodeError:
        child_payload = {"stdout_tail": child_proc.stdout[-2000:]}
    child_progress = _aichat_child_progress(
        child_payload if isinstance(child_payload, Mapping) else {},
        stderr_tail=child_proc.stderr[-4000:],
        returncode=child_proc.returncode,
    )
    result = {
        "status": "ok" if child_proc.returncode == 0 else "child_sync_failed",
        "child_command": child_cmd,
        "child_returncode": child_proc.returncode,
        "child_sync": child_payload,
        "child_sync_summary": child_progress,
        "latency": {
            "child_sync_seconds": child_seconds,
            "index_append_seconds": 0,
            "cost_refresh_seconds": 0,
            "total_seconds": 0,
        },
        "child_stderr_tail": child_proc.stderr[-2000:],
    }
    if child_proc.returncode != 0:
        result["latency"]["total_seconds"] = round(time.perf_counter() - started, 3)
        result.update({key: value for key, value in child_progress.items() if key not in {"done", "total"}})
        action_progress("child sync failed", 35, lane="aichats", tool="aichats_pull", **child_progress, **result["latency"])
        return result

    action_progress("index append", 65, lane="aichats", tool="aichats_pull", **child_progress, child_sync_seconds=child_seconds)
    index_started = time.perf_counter()
    proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True)
    index_seconds = round(time.perf_counter() - index_started, 3)
    try:
        index_payload = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError:
        index_payload = {"stdout_tail": proc.stdout[-2000:]}
    if isinstance(index_payload, dict):
        quality = index_payload.get("quality") if isinstance(index_payload.get("quality"), dict) else {}
        index_payload = {
            "ok": bool(index_payload.get("ok", proc.returncode == 0)),
            "written": bool(index_payload.get("written")),
            "row_count": int(index_payload.get("row_count") or quality.get("row_count") or 0),
            "generated_at": str(index_payload.get("generated_at") or ""),
            "source_counts": quality.get("source_counts") or {},
            "record_kind_counts": quality.get("record_kind_counts") or {},
            "raw_payload_field_count": int(quality.get("raw_payload_field_count") or 0),
            "input_hash": str(quality.get("input_hash") or ""),
        }
    result.update({
        "status": "ok" if proc.returncode == 0 else "index_failed",
        "index_command": cmd,
        "index_returncode": proc.returncode,
        "index": index_payload,
        "stderr_tail": proc.stderr[-2000:],
    })
    result["latency"]["index_append_seconds"] = index_seconds
    index_progress = {
        "index_row_count": _aichat_int(index_payload.get("row_count")) if isinstance(index_payload, Mapping) else 0,
        "index_raw_payload_field_count": _aichat_int(index_payload.get("raw_payload_field_count")) if isinstance(index_payload, Mapping) else 0,
    }
    if proc.returncode == 0:
        action_progress("cost refresh", 88, lane="aichats", tool="aichats_pull", **child_progress, **index_progress, child_sync_seconds=child_seconds, index_append_seconds=index_seconds)
        cost_started = time.perf_counter()
        try:
            result["cost_refresh"] = refresh_aichat_costs(fetch=True)
        except Exception as exc:  # noqa: BLE001
            result["cost_refresh"] = {"status": "error", "error_summary": str(exc)[:500]}
        result["latency"]["cost_refresh_seconds"] = round(time.perf_counter() - cost_started, 3)
    result["latency"]["total_seconds"] = round(time.perf_counter() - started, 3)
    action_progress("complete" if proc.returncode == 0 else "index failed", 100 if proc.returncode == 0 else 35, lane="aichats", tool="aichats_pull", **child_progress, **index_progress, **result["latency"])
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command")
    for name in ("status", "inventory"):
        p = sub.add_parser(name)
        p.add_argument("--json", action="store_true")
    smoke = sub.add_parser("smoke-serialization")
    smoke.add_argument("--json", action="store_true")
    dry = sub.add_parser("dry-run")
    dry.add_argument("--all", action="store_true")
    dry.add_argument("--table", choices=CHILD_TABLES)
    dry.add_argument("--json", action="store_true")
    sync = sub.add_parser("sync")
    sync.add_argument("--all", action="store_true")
    sync.add_argument("--table", choices=CHILD_TABLES)
    sync.add_argument("--json", action="store_true")
    backfill = sub.add_parser("backfill-mother")
    backfill.add_argument("--table", choices=CHILD_TABLES)
    backfill.add_argument("--json", action="store_true")
    verify = sub.add_parser("verify-mother")
    verify.add_argument("--table", choices=CHILD_TABLES)
    verify.add_argument("--json", action="store_true")
    x_candidates = sub.add_parser("x-enrichment-candidates")
    x_candidates.add_argument("--json", action="store_true")
    x_enrich = sub.add_parser("x-enrich-preannotation")
    x_enrich.add_argument("--json", action="store_true")
    x_clean = sub.add_parser("x-clean-screenshots")
    x_clean.add_argument("--no-resync", action="store_true")
    x_clean.add_argument("--json", action="store_true")
    x_proofs = sub.add_parser("x-packet-proofs")
    x_proofs.add_argument("--json", action="store_true")
    pull = sub.add_parser("aichat-pull-sync")
    pull.add_argument("--web-export-dir", default=str(Path.home() / "Downloads"))
    pull.add_argument("--index-root", default=str(R.ASSISTANT_USAGE_INDEX_ROOT))
    pull.add_argument("--json", action="store_true")
    costs = sub.add_parser("aichat-cost-refresh")
    costs.add_argument("--no-fetch", action="store_true", help="Use the cached OpenRouter price snapshot instead of refreshing it")
    costs.add_argument("--json", action="store_true")
    queue_status = sub.add_parser("action-queue-status")
    queue_status.add_argument("--json", action="store_true")
    queue_drain = sub.add_parser("action-queue-drain")
    queue_drain.add_argument("--limit", type=int, default=10)
    queue_drain.add_argument("--json", action="store_true")
    queue_produce = sub.add_parser("action-queue-produce")
    queue_produce.add_argument("--action-type", required=True)
    queue_produce.add_argument("--lane", required=True)
    queue_produce.add_argument("--idempotency-key", default="")
    queue_produce.add_argument("--lock-scope", default="")
    queue_produce.add_argument("--payload-json", default="{}")
    queue_produce.add_argument("--no-kafka", action="store_true")
    queue_produce.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    command = args.command or "status"
    if command == "status":
        result = status()
    elif command == "inventory":
        result = inventory()
    elif command == "smoke-serialization":
        result = smoke_serialization()
    elif command == "dry-run":
        if args.all:
            result = sync_all(dry_run=True)
        elif args.table:
            result = sync_table(args.table, dry_run=True)
        else:
            result = {"status": "error", "error_summary": "dry-run requires --all or --table"}
    elif command == "sync":
        if args.all:
            result = sync_all(dry_run=False)
        elif args.table:
            result = sync_table(args.table, dry_run=False)
        else:
            result = {"status": "error", "error_summary": "sync requires --all or --table"}
    elif command == "backfill-mother":
        result = backfill_mother_metadata(table=args.table)
    elif command == "verify-mother":
        result = verify_mother_metadata(table=args.table)
    elif command == "x-enrichment-candidates":
        result = x_build_enrichment_candidates(write=True)
        result = {"status": result["status"], "summary": result["summary"]}
    elif command == "x-enrich-preannotation":
        result = x_preannotation_enrich()
    elif command == "x-clean-screenshots":
        result = x_cleanup_bad_screenshots(resync=not args.no_resync)
    elif command == "x-packet-proofs":
        result = x_packet_proofs()
    elif command == "aichat-pull-sync":
        result = aichat_pull_sync(args.web_export_dir, args.index_root)
    elif command == "aichat-cost-refresh":
        result = refresh_aichat_costs(fetch=not args.no_fetch)
    elif command == "action-queue-status":
        result = action_queue.queue_status()
    elif command == "action-queue-drain":
        result = action_queue.drain_local(limit=args.limit)
    elif command == "action-queue-produce":
        try:
            payload = json.loads(args.payload_json or "{}")
        except json.JSONDecodeError as exc:
            payload = {"_invalid_payload_json": str(exc)}
        if not isinstance(payload, dict) or "_invalid_payload_json" in payload:
            result = {"status": "error", "error_summary": "--payload-json must be a JSON object", "detail": payload}
        else:
            result = action_queue.produce_event(
                action_type=args.action_type,
                lane=args.lane,
                payload=payload,
                idempotency_key=args.idempotency_key,
                lock_scope=args.lock_scope,
                emit_kafka=not args.no_kafka,
            )
    else:
        result = {"status": "error", "error_summary": f"unknown command {command}"}
    print(json.dumps(result, indent=2, sort_keys=True))
    return 1 if result.get("status") == "error" else 0


if __name__ == "__main__":
    raise SystemExit(main())
