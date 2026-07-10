"""Strict transport schemas; unknown or coerced fields are rejected."""

from __future__ import annotations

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
