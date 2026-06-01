"""Hook-injector-only prompt context contract for Switchboard v2."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any, Iterable, Mapping


SCHEMA_VERSION = "suite-hook-injection-packet-v1"
ACTIVE_PROVIDERS = frozenset({"claude", "codex"})
PROVIDER_ALIASES = {"claude-code": "claude", "anthropic": "claude"}
RAW_KEYS = frozenset({"raw_text", "text", "body", "content", "transcript", "raw_transcript", "prompt", "messages", "conversation"})
DISABLED_CAPABILITIES = {
    "ingest_enabled": False,
    "storage_enabled": False,
    "network_enabled": False,
    "rag_enabled": False,
}


class HookInjectorError(ValueError):
    pass


@dataclass(frozen=True)
class ProviderGate:
    provider: str
    normalized_provider: str
    active: bool
    reason: str

    def to_mapping(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "normalized_provider": self.normalized_provider,
            "active": self.active,
            "reason": self.reason,
            "active_providers": sorted(ACTIVE_PROVIDERS),
        }


def validate_provider(provider: str) -> ProviderGate:
    original = str(provider or "").strip().lower()
    normalized = PROVIDER_ALIASES.get(original, original)
    if normalized in ACTIVE_PROVIDERS:
        return ProviderGate(provider=original, normalized_provider=normalized, active=True, reason="active_provider")
    reason = "provider_archived_until_explicit_gate"
    if normalized in {"gpt", "openai", "chatgpt"}:
        reason = "gpt_openai_archived_for_now_palimpsest_ingests_conversations"
    return ProviderGate(provider=original, normalized_provider=normalized, active=False, reason=reason)


def build_hook_injection_packet(
    *,
    provider: str,
    context_packet: Mapping[str, Any],
    context_items: Iterable[Mapping[str, Any]] = (),
    max_body_items: int = 12,
) -> dict[str, Any]:
    gate = validate_provider(provider)
    if not gate.active:
        raise HookInjectorError(gate.reason)
    if max_body_items <= 0:
        raise HookInjectorError("max_body_items must be positive")

    packet = _clean_packet(context_packet)
    refs = _source_refs(packet)[:max_body_items]
    items = _context_items(context_items, max_body_items)
    body_lines = _body_lines(packet, refs, items)
    result = {
        "schema_version": SCHEMA_VERSION,
        "provider_gate": gate.to_mapping(),
        "capabilities": dict(DISABLED_CAPABILITIES),
        "mode": "hook_injector_only",
        "privacy": {
            "redacted": True,
            "raw_conversation_stored": False,
            "raw_payload_included": False,
            "reference_only": True,
        },
        "context_packet": {
            "schema_version": str(packet.get("schema_version") or ""),
            "project_id": str(packet.get("project_id") or ""),
            "bric_id": str(packet.get("bric_id") or ""),
            "source_count": len(packet.get("source_refs", ())),
            "omitted_count": len(packet.get("omitted_sources", ())),
            "input_fingerprint": str(packet.get("generated", {}).get("input_fingerprint") or ""),
        },
        "metadata": {
            "source_refs": refs,
            "context_items": items,
            "complaint_pattern_refs": _pattern_refs(packet.get("complaint_patterns", ())),
            "mistake_guardrail_refs": _refs(packet.get("mistake_guardrail_refs", ())),
        },
        "body": "\n".join(body_lines),
    }
    result["generated"] = {
        "generator": "suite.walls.hook_injector.injector",
        "deterministic": True,
        "input_fingerprint": _fingerprint(result),
        "side_effects": "none",
    }
    return result


def build_provider_rejection(provider: str) -> dict[str, Any]:
    gate = validate_provider(provider)
    return {
        "schema_version": SCHEMA_VERSION,
        "provider_gate": gate.to_mapping(),
        "capabilities": dict(DISABLED_CAPABILITIES),
        "mode": "provider_gate_only",
        "accepted": gate.active,
    }


def _body_lines(packet: Mapping[str, Any], refs: list[dict[str, Any]], items: list[dict[str, Any]]) -> list[str]:
    work = dict(packet.get("active_work_item") or {})
    lines = [
        "SWITCHBOARD HOOK CONTEXT",
        f"project: {packet.get('project_id', '')}",
        f"bric: {packet.get('bric_id', '')}",
        f"work_item: {work.get('work_item_id', '')}",
        "scope: inject approved smart context only; no ingest, storage, network, or RAG",
    ]
    for ref in refs:
        lines.append(f"- source {ref['source_ref']} [{ref['redaction_mode']}]: {ref['summary_ref'] or ref['policy_ref']}")
    for item in items:
        lines.append(f"- context {item['ref']} [{item['redaction_mode']}]: content redacted")
    return lines


def _clean_packet(packet: Mapping[str, Any]) -> dict[str, Any]:
    data = _without_raw(dict(packet))
    encoded = json.dumps(data, sort_keys=True, separators=(",", ":"))
    lowered = encoded.lower()
    if any(f'"{key}"' in lowered for key in RAW_KEYS):
        raise HookInjectorError("context packet contains raw payload fields")
    return data


def _without_raw(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(key): _without_raw(item) for key, item in value.items() if str(key) not in RAW_KEYS}
    if isinstance(value, (list, tuple)):
        return [_without_raw(item) for item in value]
    return value


def _source_refs(packet: Mapping[str, Any]) -> list[dict[str, Any]]:
    refs = []
    for row in packet.get("source_refs", ()):
        refs.append(
            {
                "source_ref": str(row.get("source_ref") or "").strip(),
                "summary_ref": str(row.get("summary_ref") or "").strip(),
                "policy_ref": str(row.get("policy_ref") or "").strip(),
                "redaction_mode": str(row.get("redaction_mode") or "reference_only").strip(),
            }
        )
    return [row for row in refs if row["source_ref"]]


def _context_items(items: Iterable[Mapping[str, Any]], limit: int) -> list[dict[str, Any]]:
    rows = []
    for item in sorted((dict(row) for row in items), key=lambda row: str(row.get("ref") or row.get("source_ref") or "")):
        ref = str(item.get("ref") or item.get("source_ref") or item.get("id") or "").strip()
        if not ref:
            raise HookInjectorError("context item missing ref")
        raw_value = str(item.get("content") or item.get("body") or item.get("text") or "")
        rows.append({"ref": ref, "redaction_mode": str(item.get("redaction_mode") or "redacted").strip(), "content_sha256": _sha(raw_value) if raw_value else ""})
        if len(rows) >= limit:
            break
    return rows


def _pattern_refs(patterns: Iterable[Mapping[str, Any]]) -> list[str]:
    return _refs(row.get("summary_ref") or row.get("pattern_id") for row in patterns)


def _refs(value: Any) -> list[str]:
    if value is None:
        return []
    items = (value,) if isinstance(value, str) else tuple(value)
    return list(dict.fromkeys(str(item).strip() for item in items if str(item).strip()))


def _sha(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]


def _fingerprint(packet: Mapping[str, Any]) -> str:
    payload = json.dumps(packet, sort_keys=True, separators=(",", ":"))
    return _sha(payload)
