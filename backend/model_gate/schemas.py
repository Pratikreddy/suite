"""Allowlisted normalized output schemas for product projection."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

from .contracts import (
    MAX_OUTPUT_BYTES,
    ModelGateRunRequest,
    ModelGateValidationError,
    canonical_size,
    require_json_object,
    require_text,
    sha256_json,
)


FATHER_PROJECTION_SCHEMA_ID = "suite.father_projection"
FATHER_PROJECTION_SCHEMA_VERSION = 1
FATHER_PROJECTION_SCHEMA_V1: dict[str, Any] = {
    "$id": "suite.father_projection.v1",
    "type": "object",
    "additionalProperties": False,
    "required": ["title", "summary", "body_text", "tags", "links", "metadata", "annotation"],
    "properties": {
        "title": {"type": "string", "maxLength": 300},
        "summary": {"type": "string", "maxLength": 4000},
        "body_text": {"type": "string", "maxLength": 131072},
        "tags": {"type": "array", "maxItems": 100, "items": {"type": "string"}},
        "links": {"type": "array", "maxItems": 100, "items": {"type": "object"}},
        "metadata": {"type": "object"},
        "annotation": {"type": "object"},
    },
}


class OutputSchemaFailure(ModelGateValidationError):
    pass


@dataclass(frozen=True)
class FatherOutput:
    title: str
    summary: str
    body_text: str
    tags: tuple[str, ...]
    links: tuple[Mapping[str, Any], ...]
    metadata: Mapping[str, Any]
    annotation: Mapping[str, Any]
    output_hash: str


def validate_schema_contract(request: ModelGateRunRequest) -> None:
    validate_schema_identity(
        request.output_schema_id,
        request.output_schema_version,
        request.output_schema,
        request.output_schema_hash,
    )


def validate_schema_identity(
    schema_id: str,
    schema_version: int,
    schema: Mapping[str, Any],
    schema_hash: str,
) -> None:
    if schema_id != FATHER_PROJECTION_SCHEMA_ID:
        raise OutputSchemaFailure(
            f"unsupported output_schema_id: {schema_id}"
        )
    if schema_version != FATHER_PROJECTION_SCHEMA_VERSION:
        raise OutputSchemaFailure(
            f"unsupported output_schema_version: {schema_version}"
        )
    expected_hash = sha256_json(FATHER_PROJECTION_SCHEMA_V1)
    if schema_hash != expected_hash or dict(schema) != FATHER_PROJECTION_SCHEMA_V1:
        raise OutputSchemaFailure(
            "output_schema must exactly match the allowlisted suite.father_projection.v1 contract"
        )


def validate_normalized_output(
    request: ModelGateRunRequest,
    value: Mapping[str, Any],
) -> FatherOutput:
    return validate_stored_normalized_output(
        request.output_schema_id,
        request.output_schema_version,
        request.output_schema,
        request.output_schema_hash,
        value,
    )


def validate_stored_normalized_output(
    schema_id: str,
    schema_version: int,
    schema: Mapping[str, Any],
    schema_hash: str,
    value: Mapping[str, Any],
) -> FatherOutput:
    validate_schema_identity(schema_id, schema_version, schema, schema_hash)
    output = require_json_object(value, "normalized_output", limit=MAX_OUTPUT_BYTES)
    expected_keys = {"title", "summary", "body_text", "tags", "links", "metadata", "annotation"}
    if set(output) != expected_keys:
        missing = sorted(expected_keys - set(output))
        extra = sorted(set(output) - expected_keys)
        raise OutputSchemaFailure(
            f"normalized_output keys mismatch; missing={missing}, extra={extra}"
        )
    title = require_text(output["title"], "normalized_output.title", limit=300)
    summary = output["summary"]
    body_text = output["body_text"]
    if not isinstance(summary, str) or len(summary) > 4000:
        raise OutputSchemaFailure("normalized_output.summary must be a string up to 4000 characters")
    if not isinstance(body_text, str) or len(body_text) > 131_072:
        raise OutputSchemaFailure("normalized_output.body_text must be a string up to 131072 characters")
    tags = output["tags"]
    if not isinstance(tags, list) or len(tags) > 100:
        raise OutputSchemaFailure("normalized_output.tags must be an array of at most 100 strings")
    normalized_tags: list[str] = []
    for index, tag in enumerate(tags):
        normalized_tags.append(require_text(tag, f"normalized_output.tags[{index}]", limit=80))
    if len(set(normalized_tags)) != len(normalized_tags):
        raise OutputSchemaFailure("normalized_output.tags cannot contain duplicates")
    links = output["links"]
    if not isinstance(links, list) or len(links) > 100 or any(not isinstance(item, Mapping) for item in links):
        raise OutputSchemaFailure("normalized_output.links must contain at most 100 objects")
    metadata = require_json_object(output["metadata"], "normalized_output.metadata", limit=65_536)
    annotation = require_json_object(
        output["annotation"],
        "normalized_output.annotation",
        limit=65_536,
    )
    if "_suite_projection" in metadata or "model_gate" in metadata:
        raise OutputSchemaFailure("normalized_output.metadata contains a reserved key")
    if canonical_size(output) > MAX_OUTPUT_BYTES:
        raise OutputSchemaFailure("normalized_output exceeds its canonical byte bound")
    return FatherOutput(
        title=title,
        summary=summary,
        body_text=body_text,
        tags=tuple(normalized_tags),
        links=tuple(dict(item) for item in links),
        metadata=metadata,
        annotation=annotation,
        output_hash=sha256_json(output),
    )
