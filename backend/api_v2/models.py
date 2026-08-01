"""Strict transport schemas; unknown or coerced fields are rejected."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class EmptyBody(StrictModel):
    pass


class RagRequest(StrictModel):
    query: str = Field(min_length=1, max_length=500)
    limit: int = Field(default=10, ge=1, le=50)
    privacy_levels: list[Literal["private", "internal", "public_safe"]] = Field(
        default_factory=lambda: ["private", "internal", "public_safe"]
    )
    source_systems: list[str] = Field(default_factory=list, max_length=50)
    kinds: list[str] = Field(default_factory=list, max_length=50)
    event_from: str | None = Field(default=None, max_length=64)
    event_to: str | None = Field(default=None, max_length=64)


class AgentOpsWriteRequest(StrictModel):
    logical_key: str = Field(min_length=2, max_length=240)
    idempotency_key: str = Field(min_length=8, max_length=200)
    entry_type: str = Field(min_length=2, max_length=80)
    title: str = Field(min_length=1, max_length=300)
    content_markdown: str = Field(min_length=1, max_length=500_000)
    instructions_markdown: str = Field(default="", max_length=500_000)
    decision_markdown: str = Field(default="", max_length=500_000)
    decision_rationale_markdown: str = Field(default="", max_length=500_000)
    status: str = Field(default="active", min_length=2, max_length=40)
    owner_id: str = Field(min_length=1, max_length=160)
    privacy_level: Literal["private", "internal", "public_safe"] = "internal"
    effective_at: str = Field(min_length=20, max_length=64)
    proofs: list[dict[str, Any]] = Field(default_factory=list, max_length=100)
    relationships: list[dict[str, Any]] = Field(default_factory=list, max_length=100)
    tags: list[str] = Field(default_factory=list, max_length=100)
    metadata: dict[str, Any] = Field(default_factory=dict)
    expected_previous_agentops_id: str = Field(default="", max_length=64)


class CollectorRunRequest(StrictModel):
    source_lane_id: str = Field(min_length=1, max_length=120)
    mode: Literal["preflight", "run"] = "run"
    limit: int = Field(default=100, ge=1, le=10_000)


class DesktopMediaIngestRequest(StrictModel):
    """Explicit, local-only Desktop image intake confirmation."""

    confirmation: Literal["ingest_desktop_media"]
    clear_source: bool = False
    selection: Literal["all_images", "screenshots"] = "all_images"
    offset: int = Field(default=0, ge=0, le=99)
    limit: int = Field(default=3, ge=1, le=3)


class RepositoryMentionRequest(StrictModel):
    raw_url: str = Field(min_length=8, max_length=2048)
    source_kind: str = Field(min_length=2, max_length=80)
    source_record_id: str = Field(min_length=1, max_length=300)
    source_palimpsest_id: str = Field(min_length=36, max_length=36)
    source_parent_type: str = Field(default="", max_length=80)
    source_parent_id: str = Field(default="", max_length=300)
    source_author: str = Field(default="", max_length=300)
    candidate_text: str = Field(default="", max_length=100_000)
    mentioned_at: str | None = Field(default=None, max_length=64)
    privacy_level: Literal["private", "internal", "public_safe"] = "internal"
    metadata: dict[str, Any] = Field(default_factory=dict)


class ModelGatePayload(StrictModel):
    payload: dict[str, Any]


class JobPayload(StrictModel):
    payload: dict[str, Any]


class JobCancelRequest(StrictModel):
    reason: str = Field(min_length=2, max_length=500)


class JobReplayRequest(StrictModel):
    replay_key: str = Field(min_length=8, max_length=200)


class LogoutRequest(StrictModel):
    reason: str = Field(default="user_logout", min_length=2, max_length=200)


class ObsidianExportRequest(StrictModel):
    include_media: bool = False


class PratikrBundleRequest(StrictModel):
    kinds: list[Literal["articles", "charts", "maps", "youtube"]] = Field(
        min_length=1,
        max_length=4,
    )
    include_media: bool = False

    @field_validator("kinds")
    @classmethod
    def unique_kinds(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValueError("kinds must be unique")
        return value


class PratikrEventPullRequest(StrictModel):
    limit: int = Field(default=100, ge=1, le=500)


class AIChatHistoricalImportRequest(StrictModel):
    source_label: str = Field(min_length=3, max_length=120, pattern=r"^[a-z][a-z0-9._-]+$")


class MeetingSourceActionRequest(StrictModel):
    action: Literal["scan_desktop", "start_from_path"]
    relative_path: str = Field(default="", max_length=500)
    transcription_mode: Literal["local", "paid"] = "paid"
    provider_model_id: str = Field(default="", max_length=240)

    @field_validator("relative_path")
    @classmethod
    def safe_relative_path(cls, value: str) -> str:
        cleaned = value.strip()
        if Path(cleaned).is_absolute():
            from backend.path_policy import DESKTOP_ROOT, MEETING_INBOX, ROOT

            selected = Path(cleaned).expanduser().resolve()
            roots = (DESKTOP_ROOT.resolve(), MEETING_INBOX.resolve(), ROOT.resolve())
            if not any(selected.is_relative_to(root) for root in roots):
                raise ValueError("path must be inside an approved Meeting source root")
            return str(selected)
        if cleaned.startswith(("~", "\\")) or ".." in cleaned.split("/"):
            raise ValueError("path must be relative to an approved Meeting source root")
        return cleaned


class XSourceActionRequest(StrictModel):
    action: Literal["collect_fresh", "backfill_latest_media"] = "collect_fresh"
    max_posts: int = Field(default=100, ge=1, le=100)


class FinanceTagRequest(StrictModel):
    palimpsest_id: str = Field(min_length=36, max_length=36)
    source_record_id: str = Field(min_length=1, max_length=300)
    tag: str = Field(default="", max_length=80)
    action: Literal["add", "clear"] = "add"


class FinanceDocumentRequest(StrictModel):
    relative_path: str = Field(min_length=5, max_length=500)

    @field_validator("relative_path")
    @classmethod
    def safe_finance_path(cls, value: str) -> str:
        cleaned = value.strip()
        if cleaned.startswith(("/", "~", "\\")) or ".." in cleaned.split("/"):
            raise ValueError("path must be relative to the approved Finance input folder")
        return cleaned


class MeetingPaidTranscriptRequest(StrictModel):
    provider_model_id: str = Field(min_length=3, max_length=240, pattern=r"^[^\s]+/[^\s]+$")


class MeetingPersonRequest(StrictModel):
    display_name: str = Field(min_length=1, max_length=160)
    self_label: str = Field(default="", max_length=80)
    aliases: list[str] = Field(default_factory=list, max_length=20)


class MeetingSpeakerAssignmentRequest(StrictModel):
    speaker_label: str = Field(min_length=1, max_length=80)
    suite_person_id: str = Field(min_length=36, max_length=36)


class AnnotationRunRequest(StrictModel):
    type: str = Field(min_length=1, max_length=80, pattern=r"^[a-z][a-z0-9_.-]*$")
    mode: Literal["real"] = "real"
    limit: int = Field(default=1, ge=1, le=50)
    run_id: str = Field(default="", max_length=160)
    target_version: Literal["v1", "v2", "v3"] = "v3"
    select: Literal["pending", "stale"] = "pending"
    save_as_version: bool = True
    validate_only: bool = False
    budget_usd: float = Field(default=0.25, ge=0, le=5)
    row_ids: list[str] = Field(default_factory=list, max_length=50)


class AnnotationCampaignRequest(StrictModel):
    type: Literal["x"] = "x"
    target_version: Literal["v3"] = "v3"
    quote_job_id: str = Field(min_length=36, max_length=36)
    quote_id: str = Field(min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$")
    expected_pending: int = Field(ge=1, le=100_000)
    expected_cost_usd: float = Field(gt=0, le=100_000)
    confirmation: Literal["queue_all_pending_x_one_by_one"]


class AnnotationXPacketOptions(StrictModel):
    include_comments: bool = True
    include_same_author_thread: bool = True
    include_media: bool = True
    include_repositories: bool = True


class AnnotationQuoteRequest(StrictModel):
    type: Literal["x"] = "x"
    target_version: Literal["v3"] = "v3"
    max_rows: int = Field(default=100_000, ge=1, le=100_000)
    wallet_limit_usd: float = Field(default=0, ge=0, le=100_000)
    packet_options: AnnotationXPacketOptions = Field(default_factory=AnnotationXPacketOptions)
    confirmation: Literal["prepare_all_pending_x_quote"]


class AnnotationPromptUpdateRequest(StrictModel):
    lane: str = Field(min_length=1, max_length=80, pattern=r"^[a-z][a-z0-9_.-]*$")
    version_key: Literal["v1", "v2", "v3"]
    system_prompt: str = Field(min_length=40, max_length=100_000)
    general_prompt: str = Field(min_length=40, max_length=100_000)
    lane_prompt: str = Field(min_length=40, max_length=100_000)
    change_note: str = Field(default="User-edited from Annotation page", max_length=500)


class OpenRouterWalletUpdateRequest(StrictModel):
    action: Literal["save", "clear", "save_management", "clear_management"] = "save"
    api_key: str = Field(default="", max_length=500)

    @field_validator("api_key")
    @classmethod
    def valid_wallet_key(cls, value: str) -> str:
        cleaned = value.strip()
        if cleaned and (len(cleaned) < 20 or any(ch.isspace() for ch in cleaned)):
            raise ValueError("OpenRouter key is invalid")
        return cleaned


class ModelAssignmentUpdateRequest(StrictModel):
    gate_key: Literal["annotation_text", "annotation_visual"]
    provider_model_id: str = Field(default="", max_length=240)
    assignment_role: Literal["primary", "backup"] = "primary"
    priority: int = Field(default=0, ge=0, le=100)
    action: Literal["set", "clear"] = "set"

    @field_validator("provider_model_id")
    @classmethod
    def valid_assignment_model(cls, value: str) -> str:
        cleaned = value.strip()
        if cleaned and ("/" not in cleaned or any(ch.isspace() for ch in cleaned)):
            raise ValueError("provider model id is invalid")
        return cleaned


class ModelMakerApprovalUpdateRequest(StrictModel):
    model_maker: str = Field(min_length=1, max_length=160)
    action: Literal["approve", "revoke"]

    @field_validator("model_maker")
    @classmethod
    def valid_model_maker(cls, value: str) -> str:
        cleaned = " ".join(value.strip().split())
        if not cleaned or any(ch in cleaned for ch in "\x00\r\n"):
            raise ValueError("model maker is invalid")
        return cleaned


class OpenRouterCatalogueRefreshRequest(StrictModel):
    confirmation: Literal["refresh_openrouter_vlm_catalogue"]


class AnnotationModelChoiceUpdateRequest(StrictModel):
    lane_key: str = Field(min_length=1, max_length=80)
    version_key: Literal["v1", "v2", "v3"]
    content_mode: Literal["text", "visual"]
    primary_model_id: str = Field(min_length=1, max_length=240)
    backup_model_id: str = Field(default="", max_length=240)

    @field_validator("lane_key")
    @classmethod
    def valid_lane_key(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if not re.fullmatch(r"[a-z][a-z0-9_.-]{0,79}", cleaned):
            raise ValueError("lane key is invalid")
        return cleaned

    @field_validator("primary_model_id", "backup_model_id")
    @classmethod
    def valid_model_id(cls, value: str) -> str:
        cleaned = value.strip()
        if cleaned and ("/" not in cleaned or any(ch.isspace() for ch in cleaned)):
            raise ValueError("provider model id is invalid")
        return cleaned
